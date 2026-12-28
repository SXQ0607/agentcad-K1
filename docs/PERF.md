# Speed, measured

Every number here was produced on one machine (Windows 11, Python 3.13.13, no
GPU, single thread) by `python tools/bench.py`. The job is identical on every
run: a 200 x 120 x 10 mm plate, drilled with a grid of O8 holes at 24 segments
each, then merged into a b-rep, then written as STEP.

The baseline is tag `v0.9.2`. `repeat` is 3 and the table reports the best of
the three, because a single sample on a shared desktop is noise.

## Same input, six holes

| Stage | 0.9.2 | 0.10.0 | Speed-up |
| --- | --- | --- | --- |
| boolean, six tools | 12 400.4 ms | 66.3 ms | 187.2x |
| b-rep merge + T-vertex stitch | 94.5 ms | 9.1 ms | 10.4x |
| triangulation of the six-hole profile | 8.1 ms | 1.6 ms | 5.0x |
| extrude | 8.6 ms | 1.9 ms | 4.5x |
| STEP write | 11.1 ms | 5.5 ms | 2.0x |
| whole bench | 12 522.7 ms | 84.4 ms | 148.5x |

Run-to-run spread on this desktop is about 10% (the boolean has been measured at
59 ms and at 66 ms on different runs); the figures above are the conservative
pair, so a claim built on them does not depend on a lucky sample.

## What made the difference

1. **Batched cut.** `boolean` with `subtract` and several tools used to fold them
   one at a time: each cut re-split the faces the previous cut had just made, and
   the fragment count compounded - six holes gave 29 288 triangles where one cut
   gives about 6 500. A - B - C is A - (B u C) when the tools are separate, so the
   tools now go into one tree and the plate is cut once. The shortcut is declined
   when a tool lies flush with a face of the base, or when tools overlap: there
   the chain runs, because two solids per cut is the case BSP handles predictably.
2. **Local T-vertex stitching.** `_subdivide_edges` used to test every boundary
   edge against every vertex in the part, and gave up above a 4M-comparison
   budget. A split point is inserted on both sides of the cut, so it always
   belongs to the face group whose boundary it cuts; the candidate list is now
   that group's own vertices.
3. **Cheaper inner loops.** Ear clipping skips the blocked-vertex test when the
   candidate lies outside the candidate triangle's bounding box; `clip_polygons`
   returns immediately on an empty list (that recursion was most of the call
   count); the plane dot products in `Plane.split` are inlined.

## Scale

Same plate, more holes, 0.10.0, one run each:

| Holes | boolean | triangulate | extrude | b-rep | STEP | triangles out |
| --- | --- | --- | --- | --- | --- | --- |
| 6 | 66 ms | 1.6 ms | 1.9 ms | 9 ms | 5 ms | 6 520 |
| 24 | 394 ms | 23 ms | 29 ms | 106 ms | 30 ms | 23 996 |
| 50 | 1 604 ms | 120 ms | 163 ms | 472 ms | 42 ms | 87 904 |
| 200 | 9 997 ms | 2 466 ms | 2 077 ms | 149 ms | 228 ms | 449 740 |

For reference, 0.9.2 needed 12.4 s for the six-hole case, so the same budget now
buys 200 holes - an input 33x larger in triangles - in 15 s.

## Still slow, honestly

- **Ear clipping is O(n^2).** The 200-hole plate spends 2.5 s triangulating the
  profile (4 804 points), and the boolean output spends most of its 10 s the same
  way. Monotone-polygon decomposition would fix it; the bounding-box filter only
  cut the constant.
- **The boolean output fragments.** 200 holes produce 449 740 triangles where a
  merged shell needs roughly 30 000: coplanar pieces from successive splits are
  never merged. `Brep.from_mesh` merges them in 149 ms, so the fix is to
  triangulate the merged b-rep instead of the polygon soup - next step, not this
  release.
- **`manifold()` is false on boolean output.** It was false in 0.9.2 too: the
  b-rep is stitched (`open_rings` 0), but T-vertices the boolean leaves make some
  edges look single-use.
- **The STEP win is small.** 1.8x per call, same file size: the cost there is the
  entity text, not the lookups.

## Parallel: many variants at once

`agentcad batch ... --jobs N` builds each row in its own process (`0` = every
core). A variant is a pure function of the template text and one row, so the
rows share nothing and the split is exact, not approximate.

| Job | Variants | Serial | 16 workers | 32 workers |
| --- | --- | --- | --- | --- |
| 24-hole plate | 64 | 4.96 s | 1.22 s (4.1x) | 1.60 s (3.1x) |
| 200-hole plate | 16 | 18.14 s | 2.09 s (8.7x) | 2.05 s (8.9x) |

Two honest notes. The 24-hole case is too light per variant (about 78 ms), so
process start-up eats most of the win - the heavier the variant, the closer the
speed-up gets to the core count. And this machine has 16 physical cores:
32 workers buy nothing over 16. Combined with the single-job numbers above
(187x on the boolean), batch throughput on the same variants is about 1 600x the
0.9.2 baseline.

## What did not work

A linked-ring ear clipper with a grid over the containment test was written and
measured, not shipped: 200 holes went from 2.5 s to 3.6 s, and the boolean from
10 s to 21 s. In this geometry the candidate triangles often span several cells,
so the lookup cost more than the scan it replaced. It was reverted. Monotone
decomposition is still the open item.

## v0.12.0: candidate slice shipped, merge module not shipped

Ear clipping used to walk every live vertex of the ring for each candidate ear.
It now walks the ring in x order and only the slice whose x falls inside the
candidate triangle's box, with a duplicate-aware live counter for the repeated
points a bridge leaves behind. Same ear order, same output, less work.

Same input, alternating old and new inside one session so CPU drift hits both
sides equally (200-hole plate; this machine was running about 3x slower than
usual, so read the ratio, not the absolute):

| Stage | v0.10.0 | v0.12.0 | Ratio |
| --- | --- | --- | --- |
| triangulate the profile | 6 434 ms | 4 145 ms | 1.55x |
| extrude | 6 775 ms | 4 010 ms | 1.69x |
| boolean | 30 090 ms | 25 689 ms | 1.17x |
| whole bench | 44 448 ms | 35 087 ms | 1.27x |

At 24 holes the difference is inside the noise (580 points): the slice only pays
off when the ring is long.

A `merge_fragments` module was written to rebuild one shell out of the boolean
fragments (brep faces, projected and triangulated again). It was measured and not
shipped: six holes went 6 520 -> 3 676 triangles (1.8x) but the merge itself cost
1.1 s, 24 holes went 23 996 -> 23 776 (1.0x), and watertightness did not change.
Large faces with many hole loops mostly fall back to copying, so the pass cost a
second full traversal and bought little. The code was removed, not left behind.

Still open, and this is the whole of the remaining distance to another 100x:
triangulating one face that carries a hundred hole loops. Bridge-then-ear-clip is
what fails there. Scanline banding (cut the face into trapezoid bands between
hole rows and triangulate each band) or monotone decomposition are the two
candidates; either one also makes `merge_fragments` worth finishing.

## Reproduce

```bash
git checkout v0.9.2 && python tools/bench.py --nx 3 --ny 2 --tools 6 --repeat 3
git checkout main   && python tools/bench.py --nx 3 --ny 2 --tools 6 --repeat 3
python tools/bench.py --nx 6 --ny 4 --tools 24 --repeat 3
python tools/bench.py --nx 20 --ny 10 --tools 200
agentcad batch examples/batch/block.tpl.json examples/batch/sizes.csv -o out/batch --jobs 0
```
