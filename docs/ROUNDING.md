# 3D fillets and chamfers: the plan

Status: stage A (chamfer) is implemented in `agentcad/rounding.py`; stages B and C
are design only. What follows is the order the work should happen in and what
each stage can honestly claim.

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

## 6. Detailed technical difficulties

Five things break a fillet that a boolean never has to face. Each one is listed
as symptom - test - treatment, because the symptom is what a user reports and
the test is what tells you which of the five you are looking at.

### 6.1 Edge chains

A rounded box corner is one visual edge but two or three topological edges, and
the chain has to be found before any geometry moves.

- **Symptom**: the fillet stops in the middle of a straight edge.
- **Test**: walk the edge graph from a vertex; two edges belong to one chain when
  the dihedral angle between their faces is under 0.5 degrees and they share a
  vertex of degree 2. A vertex of degree 3 or more ends the chain.
- **Treatment**: fillet whole chains, never single edges. If a chain will not
  close, refuse with `ROUND.CHAIN_OPEN` rather than produce a half-round edge.

### 6.2 Offset surfaces and the wedge section

The tool has to sit exactly R from both faces. For two planes meeting at an
interior angle theta, the fillet centre lies on the bisector at distance

```
d = R / sin(theta / 2)      # from the edge, measured in the bisector plane
```

| theta | d / R | notes |
| --- | --- | --- |
| 90 deg | 1.414 | the familiar R*sqrt(2) |
| 60 deg | 2.000 | the tool reaches twice as far as a right corner |
| 120 deg | 1.155 | shallow corner, tool must be small |

- **Symptom**: a step left in the fillet on shallow corners, or a gouge on sharp
  ones.
- **Test**: compare the removal volume against the analytic value
  `R^2 * (1/tan(theta/2) - (pi - theta)/2)` per unit length.
- **Treatment**: build the section from theta every time. A hard-coded 45 degree
  section is correct only at 90 degrees.

### 6.3 Vertex blends

Three filleted edges meeting at one vertex leave a triangular hole. On a convex
corner the patch is a spherical triangle; on a concave one it is a saddle.

- **Symptom**: every edge used twice except near corners - the mesh looks closed
  but `Brep.manifold()` returns False.
- **Test**: find the centre as the intersection of the three offset planes
  (distance R from each face). If that point exists and is at distance R from the
  vertex, the corner is blendable.
- **Treatment**: a sphere of radius R at that centre, trimmed by the three faces.
  For a faceted pipeline, an 8x8 patch is enough at R < 10 mm.
- **Failure case**: the offset planes do not meet (parallel faces) - report
  `ROUND.CORNER_UNRESOLVED` and leave the corner sharp instead of guessing.

### 6.4 Tool ends

A flat-ended wedge cuts into the neighbouring face where the edge stops.

- **Symptom**: a notch R deep beyond the end of the edge.
- **Test**: subtract the tool from the part and check the volume against the
  expected removal, end effects included.
- **Treatment**: shorten the tool by R at both ends and close each end with a
  quarter sphere of radius R. Two extra booleans per edge, and the only way the
  corner stays clean.

### 6.5 Short edges and neighbouring fillets

When the edge is shorter than the section needs, two fillets eat each other.

- **Symptom**: a lens-shaped sliver, or a fillet that vanished.
- **Test**: the section needs `2 * R / tan(theta / 2)` of edge length. If the
  edge is shorter, the two fillets overlap by construction.
- **Treatment**: either refuse with `ROUND.EDGE_TOO_SHORT` (honest, cheap) or
  blend the two arcs into one variable-radius arc (a later milestone). Do not
  silently clamp the radius: that is how drawings stop matching parts.

### 6.6 Numerical degeneration

- **Tangent faces** (theta near 180 deg): the wedge becomes a sliver thinner than
  the 1e-7 mm boolean tolerance, and the boolean loses the face.
- **Test**: section area < 1e-6 mm2, or theta outside [15, 165] deg.
- **Treatment**: reject with `ROUND.DEGENERATE`, and keep the minimum radius at
  0.05 mm so the tool is never thinner than the tolerance.

### 6.7 Order of operations

Two adjacent fillets must be cut with both tools at once.

- **Symptom**: the second cut shaves the arc the first one just made.
- **Test**: run the two orders and compare volumes; a difference above 0.5%
  means the operations do not commute and the batch form is required.
- **Treatment**: union all tools first, then a single subtract. That is also the
  performance trick: N edges cost two booleans, not 2N.
