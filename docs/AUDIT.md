# Self-audit: what this project is weak at

```bash
python tools/audit.py --pretty
```

Six mechanical sections, no opinions: hygiene (docstrings, long functions, bare
excepts, TODOs), contracts (CLI subcommands vs MCP tools vs the diagnostic
dictionary), robustness (15 malformed documents), geometry (every example
builds, closes, has a volume), docs (commands named in the READMEs exist), and
packaging (requires-python, CI matrix, no third-party imports).

Run before this release: **15 crashes, 3 emitted codes missing from the
dictionary, 1 official example not watertight, interference only as boxes.**
After the fixes below: **0 crashes, 0 missing codes, 0 open meshes.**

## Fixed in 0.15.0

| Problem | Evidence | Fix |
| --- | --- | --- |
| A truncated JSON file raised `JSONDecodeError` out of `loads()` | audit case `truncated` was `crash` | `DOC.JSON_INVALID` returned as a document with a structured error |
| `CLI.INTERNAL`, `CLI.USAGE`, `SKILL.EXISTS` were emitted but absent from `CODES` | `emitted_codes_missing` listed all three | dictionary is now 78 codes and the audit reports 0 missing |
| `examples/boolean.solid.json` was not watertight, so `delivery_ready` was false | `open_meshes` listed it | `mesh_repair.repair` inserts the T-junction vertices a cut leaves behind: watertight true, volume 47411.527 unchanged |
| Interference was bounding-box only: a pin in a clearance hole reported a clash | `"method": "bbox"` and the assembly example | triangle-triangle tests with the box as prefilter; a pair budget degrades to the box answer and says so (`method: "mixed"`) |

## Fixed in 0.16.0

| Problem | Evidence | Fix |
| --- | --- | --- |
| STEP had no assembly: one unnamed solid per file | the table row below, carried since 0.12.0 | `write_step_assembly` + `k1cad step --assembly`: a product per part, one `NEXT_ASSEMBLY_USAGE_OCCURRENCE` each, a `CONTEXT_DEPENDENT_SHAPE_REPRESENTATION` with the transformation relationship |
| Caches keyed by vertex index broke when a writer switched b-reps | first attempt at the assembly writer | edge and point caches key by coordinates; `ORIENTED_EDGE` takes `.T.`/`.F.` from the direction the curve was written in |

The first assembly patch passed its own check and still broke two regressions:
`write_step` of a box re-imported as 5 triangles instead of 12, and a scaled
cylinder's volume came out 33 454 instead of 50 265. Both came from one cause -
index-keyed cache entries paired with an index-order orientation flag. It is
recorded here because the structural check (`check_step`) said `ok: true` on the
broken file: structure is not geometry.

Still open after 0.16.0: the assembly tree carries names and usage but every
placement is the identity and every part is faceted. Real transforms and analytic
parts inside a tree are the next step, and `docs/STEP.md` says so.

## Found and left open, deliberately

| Debt | Size | Why it is still open |
| --- | --- | --- |
| Missing docstrings on public functions | 68 (mostly `v_add`-style vector helpers and `cmd_*` entry points) | cosmetic; the CLI help and `describe` already carry the contract |
| Oversized functions | 3: `solid.mesh_of` 171 lines, `ecad.build` 136, `draft.validate` 122 | splitting them is a pure refactor with real regression risk and no behaviour gain |
| No geometry-kernel audit | STEP is checked structurally, not by OpenCascade | no OCC/FreeCAD on this machine; `docs/STEP.md` carries the checklist |
| Boolean output carries about 15x more triangles than a merged shell | 200 holes: 449 740 vs ~30 000 | the ear clipper fails on faces with a hundred hole loops; scanline banding or monotone decomposition is the fix (docs/PERF.md) |
| No PyPI release | 0.14.0 is a tag, not an upload | publishing needs the owner's account and a name decision |

## What the audit is not

It cannot tell you the geometry is right, only that the processes around it hold.
Passing every section still leaves the STEP kernel audit and the size-intent
check as the only two things that say anything about the part itself.
