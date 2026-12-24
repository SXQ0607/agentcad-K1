# STEP import and assembly: the plan

Status: milestone 1 is implemented (`agentcad/step_import.py` plus
`step_mesh.py` for triangulation); assemblies, arcs and B-splines are design only.

## 1. What an import has to produce

Three consumers, one parse:

| Consumer | Wants | Path |
| --- | --- | --- |
| a boolean or a mesh job | triangle mesh | b-rep -> triangulate with a chord tolerance |
| a drawing job | edges and faces | b-rep -> project (views) or explode (draft) |
| another export | b-rep, unchanged | b-rep -> write, so a round trip does not degrade |

Keeping the b-rep as the intermediate is the whole point. Going straight from
STEP to a triangle list would throw away the circles, and a re-export would then
carry facets where the original had a cylinder - the exact failure this project
already documents for its own writer.

## 2. Entity subset

Supported in the first milestone, matching what this project writes:

- `CARTESIAN_POINT`, `DIRECTION`, `VECTOR`, `AXIS2_PLACEMENT_3D`, `VERTEX_POINT`
- `LINE`, `CIRCLE`, `EDGE_CURVE`, `ORIENTED_EDGE`, `EDGE_LOOP`
- `FACE_OUTER_BOUND`, `FACE_BOUND`, `ADVANCED_FACE`
- `PLANE`, `CYLINDRICAL_SURFACE`, `CONICAL_SURFACE`
- `CLOSED_SHELL`, `MANIFOLD_SOLID_BREP`, `ADVANCED_BREP_SHAPE_REPRESENTATION`
- assembly: `PRODUCT`, `PRODUCT_DEFINITION`, `NEXT_ASSEMBLY_USAGE_OCCURRENCE`,
  `CONTEXT_DEPENDENT_SHAPE_REPRESENTATION`

Explicitly out of scope for now: `B_SPLINE_SURFACE` and friends, `TRIMMED_CURVE`
with parameter bounds, sewing (`SEWING`, `SHELL_BASED_SURFACE_MODEL`), colours.
Anything outside the subset becomes `IMPORT.UNSUPPORTED` with the entity id kept
in the diagnostics, so a caller can point a human at the exact line.

## 3. Parse in two passes

1. Split the DATA section on `;`. Each statement becomes `(id, name, arguments)`.
2. Build an id table only - no interpretation. STEP does not promise that an
   entity is defined before it is referenced, and most exporters write points
   last, so a single pass over the text would fail on real files.
3. Resolve references lazily with a memo: `resolve(id)` parses that statement
   and caches the result. Cycles raise `IMPORT.CYCLE` rather than recursing.
4. Convert curves first (LINE, CIRCLE), then edges (EDGE_CURVE needs its curve),
   then loops (ORIENTED_EDGE needs its vertex and edge), then bounds, then faces.
5. Faces become a Brep with a `surface` field per face: plane, cylinder, cone.
6. Group faces by their shell reference; a shell with every edge used twice is a
   solid, otherwise it is a surface model and gets `IMPORT.NOT_CLOSED`.
7. Hand the Brep to the caller; triangulation is a separate, optional step.

## 4. Recovering geometry

| STEP entity | agentcad representation |
| --- | --- |
| `PLANE` with placement (o, axis, ref) | normal = axis, point = o |
| `CYLINDRICAL_SURFACE` (placement, r) | axis = placement axis, origin on that axis, radius = r |
| `CONICAL_SURFACE` (placement, r, angle) | as cylinder plus semi_angle |
| `CIRCLE` (placement, r) | full circle, centre = o, axis = axis, ref = ref |
| `LINE` (point, vector) | direction + through point |

A circle edge whose start and end vertex are the same point is a full circle.
Two different vertices mean an arc; without `TRIMMED_CURVE` the arc is ambiguous,
so the reader takes the short way round and warns `IMPORT.ARC_ASSUMPTION`. That is
honest and wrong in the rare case where the exporter meant the long way.

Triangulation of a curved face uses the chord tolerance the caller passes
(default 0.05 mm), which gives `n = ceil(pi / acos(1 - tol / r))` segments per
half turn. The same number is reported back, so a caller can see what it paid.

## 5. Assembly structure

STEP expresses an assembly as a tree of `NEXT_ASSEMBLY_USAGE_OCCURRENCE` records,
each pointing at a child `PRODUCT_DEFINITION` and carrying its placement through
a `CONTEXT_DEPENDENT_SHAPE_REPRESENTATION`. Two things matter: the tree is not the
geometry, and one part can appear many times.

Proposed mapping on this side - a new `assembly` object, additive so nothing
existing changes shape:

```json
{ "schema": "agentcad/1", "kind": "solid", "name": "gearbox", "units": "mm",
  "objects": [
    { "id": "housing", "type": "extrude", "height": 40,
      "profile": { "outer": [[0,0],[180,0],[180,120],[0,120]] } },
    { "id": "cover", "type": "extrude", "height": 8,
      "profile": { "outer": [[0,0],[180,0],[180,120],[0,120]] } },
    { "id": "housing_at", "type": "transform", "target": "housing" },
    { "id": "cover_at", "type": "transform", "target": "cover",
      "translate": [0, 0, 40] },
    { "id": "asm", "type": "assembly", "children": ["housing_at", "cover_at"] }
  ] }
```

Export then writes: one PRODUCT/PRODUCT_DEFINITION per distinct child part, one
NAUO per placement, one shape representation per part, and a shared
representation context. Import reads it back into the same object list, with the
transform on each child rather than baked into geometry - so the same part placed
twice stays one part.

Milestones, in order:

| Step | Deliverable | Acceptance |
| --- | --- | --- |
| 1 | reader for the subset above, single solid | round trip: write -> read -> write, same face count and surface types |
| 2 | arcs, inner bounds (holes) | a plate with a bore keeps one outer and one inner loop |
| 3 | assembly tree + placements | three-part file reads back as three parts, two placements of one part share a definition |
| 4 | mesh and drawing bridges | import-step writes a .solid.json the existing pipeline can build |

## 6. Acceptance for a round trip

Not "it opens" - numbers:

- face count equal, surface kinds equal per face
- volume within 1e-3 relative
- every edge used exactly twice
- units preserved (millimetre in, millimetre out)
- a 48-facet cylinder written by another tool reads as a cylinder only if it says
  CYLINDRICAL_SURFACE; facets stay facets, and the reader must not invent a
  surface it cannot see

## 7. Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| exporters that write `TRIMMED_CURVE` | arcs unreadable | milestone 2, or chord approximation with `IMPORT.APPROXIMATED` |
| `B_SPLINE_SURFACE` | face unreadable | skip the face, keep the rest, report it |
| open shells | no manifold solid | build a surface model, warn, still allow mesh export |
| duplicate PRODUCT for one part | assembly tree looks wrong | dedupe by name + geometry hash, report the merge |
| units other than mm | silent 25.4x error | read LENGTH_UNIT, convert, never assume |
