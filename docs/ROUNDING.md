# 3D fillets and chamfers: the plan

Status: design only. Not implemented. What follows is the order the work should
happen in and what each stage can honestly claim.

## 1. Why this is the last hard layer

A boolean only needs two closed shells. A fillet needs three things a shell does
not carry:

1. **edge chains** - a rounded corner is one edge, but a rounded box edge is a
   chain of edges meeting at a vertex, and the chain must be found before any
   geometry is touched
2. **offset surfaces** - the tool has to sit exactly R away from two faces at
   once, which fails the moment the faces are not planar or not perpendicular
3. **vertex blends** - where three filleted edges meet, the naive patch leaves a
   triangular hole that has to be closed with a corner patch

Getting 80% of the way is easy and looks wrong: fillets that stop short at
corners are the classic tell.

## 2. Three stages, each usable on its own

| Stage | Name | Geometry | Honest claim |
| --- | --- | --- | --- |
| A | chamfer by wedge cut | planar only | straight bevel on convex edges |
| B | fillet by cylinder cut | planar only | true radius on convex edges, faceted arc |
| C | analytic fillet | b-rep | tangent cylindrical face, exact in STEP |

### Stage A - chamfer

For each selected edge, with adjacent face normals n1 and n2, direction d:

1. build the cutting wedge: two points at distance `c` from the edge along each
   face, a third at the edge itself, extruded along `d` past both ends
2. subtract the wedge from the solid (`boolean`, already shipped)
3. report `ROUND.EDGE_NOT_CONVEX` when the wedge lies outside the material

One boolean per edge. Ten edges is ten booleans - measurable, and fine.

### Stage B - fillet

The tool is a wedge minus a cylinder: take the stage A wedge, subtract a cylinder
of radius R whose axis sits R inside each face, and what remains is the curved
sliver to remove. So:

```
tool = extrude(wedge_profile, d) - cylinder(R, centre, axis=d)
body = boolean_subtract(body, tool)
```

Two booleans per edge, all on facilities that already work. The arc is faceted
(the cylinder segment count), so say so.

### Stage C - analytic

Only after the STEP reader exists: modify the b-rep in place - drop the sharp
edge, insert a CYLINDRICAL_SURFACE face tangent to both neighbours, trim each
neighbour face with a new arc edge. Exact in STEP, but only for planar-planar
convex edges. Curved neighbours need a torus and are a separate milestone.

## 3. Object shape

Additive, so old documents keep working:

```json
{ "id": "r1", "type": "round", "target": "block",
  "mode": "fillet", "radius": 4, "edges": ["e12", "e13", "e14"] }
```

`edges` is optional: omitted means every convex edge of the target. Edge ids come
from `inspect`, which must therefore start reporting stable edge labels
(derived from the two face planes, so a rebuild gives the same ids).

## 4. Acceptance

| Check | Threshold |
| --- | --- |
| radius fidelity on a box | arc sagitta < 0.02 mm at 16 segments |
| volume change | matches the analytic removal volume within 2% |
| corner blend | no hole: every edge used twice after the corner patch |
| non-convex edge | refused with `ROUND.EDGE_NOT_CONVEX`, not silently skipped |
| edge chain | a full box edge rounds continuously; no visible seam |
| determinism | same input, same output bytes |

## 5. Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| tool over-cut at vertices | gouged corner | shorten the tool by R at each end, then patch the corner |
| edge chain split | fillet stops mid-edge | chain detection before geometry, fail loudly |
| radius > half the wall | part disappears | validate against local thickness from `inspect` |
| coincident faces | boolean loses the face | keep the 1e-7 tolerance, test a tangent case explicitly |
| many edges | minutes of booleans | batch the tools into one union, then a single subtract |

The last row is the practical trick: union all tools first, then one subtract.
That turns N booleans into two, at the cost of a bigger tool mesh.
