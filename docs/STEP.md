# STEP export: how it works, what it does not do

`agentcad step FILE -o DIR` writes one AP214 (AUTOMOTIVE_DESIGN) file per root
object. `build --formats stl,obj,step` does the same inside a normal build.

## 1. File skeleton

The writer emits the smallest entity set a reader needs, in this order:

| Layer | Entities |
| --- | --- |
| product | APPLICATION_CONTEXT, PRODUCT_CONTEXT, PRODUCT, PRODUCT_DEFINITION_FORMATION, PRODUCT_DEFINITION_CONTEXT, PRODUCT_DEFINITION, PRODUCT_DEFINITION_SHAPE |
| units | SI_UNIT millimetre, radian, steradian, UNCERTAINTY_MEASURE_WITH_UNIT (1e-6 mm) |
| context | GEOMETRIC_REPRESENTATION_CONTEXT(3) + GLOBAL_UNIT_ASSIGNED_CONTEXT + GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT |
| geometry | CARTESIAN_POINT, DIRECTION, VECTOR, AXIS2_PLACEMENT_3D, VERTEX_POINT |
| topology | LINE, EDGE_CURVE, ORIENTED_EDGE, EDGE_LOOP, FACE_OUTER_BOUND, FACE_BOUND |
| surface | PLANE, ADVANCED_FACE |
| solid | CLOSED_SHELL, MANIFOLD_SOLID_BREP, ADVANCED_BREP_SHAPE_REPRESENTATION, SHAPE_DEFINITION_REPRESENTATION |

Points, directions, vertices and edge curves are deduplicated by coordinate, so
an edge shared by two faces is written once and referenced twice - which is what
makes the shell closed instead of a pile of disconnected patches.

## 2. Mesh to b-rep, six steps

1. Weld vertices on a 1e-6 mm grid (a boolean leaves duplicate coordinates).
2. Group triangles by plane: quantised normal (1e-3) plus distance (1e-3).
3. For each group, collect directed edges; an edge whose reverse is absent is on
   the face boundary.
4. Insert any vertex that lies inside a boundary edge, so T-junctions from the
   boolean become shared endpoints (`_subdivide_edges`).
5. Chain the boundary edges into rings; the largest ring is the outer loop, the
   rest are holes. Ring winding is fixed against the face normal.
6. Emit one ADVANCED_FACE per ring set, one CLOSED_SHELL, one MANIFOLD_SOLID_BREP.

Step 4 is the difference between "looks closed" and "is closed". Without it the
cut bracket reports boundary edges in the mesh and stays non-manifold in b-rep.

## 3. Why planar faces and not analytic surfaces

A true cylinder in STEP needs CYLINDRICAL_SURFACE plus two circle edges, and a
circle edge needs either a full-circle seam edge or TRIMMED_CURVE with parameter
bounds. Readers differ on how they resolve those, and a wrong `same_sense`
gives an inside-out face that only some kernels reject. Planar facets have none
of that ambiguity: every reader accepts PLANE, LINE and a closed polygon loop.

So a 48-segment cylinder is exported as 48 planar strips. The radius is exact at
each facet vertex; the surface type is PLANE. Analytic surfaces are the next
milestone, not a hidden promise.

## 4. Precision

| Source | Budget |
| --- | --- |
| vertex weld | 1e-6 mm |
| plane grouping | 1e-3 on normal and offset |
| boolean split | 1e-7 mm plane distance |
| chord error of a facet ring | r * (1 - cos(pi / n)), n = segment count |
| file uncertainty | 1e-6 mm |

For a 48-segment bore of radius 12 mm the chord error is 0.013 mm. Raise
`segments` when that matters; the file size grows linearly.

## 5. Verification

`check_step` re-reads the written file and checks six things: the header
marker, the closing marker, a DATA section, balanced parentheses, unique entity
ids, and that every `#id` reference resolves. It also counts ADVANCED_FACE,
EDGE_CURVE, ORIENTED_EDGE, EDGE_LOOP, CLOSED_SHELL and MANIFOLD_SOLID_BREP.

Measured on this machine:

| Case | Faces | Entities | Bytes | Check |
| --- | --- | --- | --- | --- |
| box 30 x 20 x 10 | 6 | 124 | 5,017 | pass |
| cut bracket (bore + slot) | 50 | 2,386 | 93,389 | pass |

What this proves: the file is structurally well formed and internally
consistent. What it does not prove: that a specific commercial kernel imports
it. No CAD kernel is installed on this machine (no OCC/OCP, no FreeCAD), so that
test has not been run and is not claimed.

## 6. Gaps and the route

| Gap | What it needs | Cost |
| --- | --- | --- |
| true cylinders and cones | CYLINDRICAL_SURFACE / CONICAL_SURFACE, CIRCLE edges, TRIMMED_CURVE | one milestone |
| STEP import | an AP214 reader for the subset above, then the same b-rep | one milestone |
| assemblies as STEP structure | one PRODUCT per part, NEXT_ASSEMBLY_USAGE_OCCURRENCE, shared context | half a milestone |
| colours and layers | STYLED_ITEM, PRESENTATION_STYLE_ASSIGNMENT | small |
| NURBS surfaces | B_SPLINE_SURFACE, rational weights, knot vectors | out of scope for a stdlib project |
| boolean robustness | tighter tolerance, coplanar face merging before split | ongoing |

`union` is still a mesh merge. Use `boolean` with `op: subtract` when parts
overlap; use `union` only when they do not.

