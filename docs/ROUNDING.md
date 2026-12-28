# Chamfer and fillet: implemented scope

## Current implementation

K1CAD currently implements **stage A only**: an all-convex-edge chamfer requested with a `round` object.

```json
{"id": "chamfered", "type": "round", "target": "block", "distance": 3, "mode": "chamfer"}
```

- `mode` defaults to `chamfer`. `distance` must be positive.
- The implementation in `k1cad/rounding.py` builds cutting wedges on convex edges and applies them using the mesh boolean machinery.
- Concave edges are skipped and reported in warning `ROUND.EDGE_NOT_CONVEX`.
- Edges that are too short for the requested distance (and degenerate cutting cases) are skipped and reported with the corresponding `ROUND.*` warning. The successful object build therefore does **not** mean every edge was chamfered. Inspect warnings and `delivery_ready`.
- `mode: "fillet"` is **refused** with `ROUND.INVALID`. It is not approximated silently.

Because it runs on the polyhedral/mesh pipeline, chamfered geometry remains mesh geometry and non-default transforms or downstream STEP export follow the same polyhedral rules documented in [STEP.md](STEP.md).

## Not implemented: fillets and analytic blends

Two stages remain design goals only:

- **Fillet stage:** requires offset tools with an exact radius, correct handling of tangent/contiguous edge chains and a non-sliver surface at segment ends. `mode: "fillet"` currently errors.
- **Analytic / vertex-blend stage:** requires consistent corner patches where multiple rounded edges meet, toroidal/spherical or general blend surfaces and correct trimming of adjacent faces. It cannot be represented reliably by assuming each edge is independent.

Do not create the impression that setting a field such as `radius` turns `round` into a fillet. Current documented field is `distance` with chamfer mode.

## Why "all edges" is harder than a box

A cube looks like chamfering is just three-axis scaling, but general solids introduce cases that this stage deliberately warns and skips rather than guessing:

1. **Edge chains and vertices:** several edges meet at one vertex; wedges trimmed independently can leave gaps or overlaps.
2. **Concave corners:** adding a convex-edge wedge rule to a concave edge cuts on the wrong side.
3. **Short or nearly tangent edges:** a bevel that consumes a whole adjacent face leaves a degenerate or non-manifold result.
4. **Non-planar neighbouring faces:** offset distance is not a simple planar displacement once curved faces participate.
5. **Repeated boolean operations:** mesh booleans split faces into many triangles, increasing coplanarity, T-junction and tolerance cases.

## Rules for extending this code

- A skipped edge must always be reported and must make `delivery_ready` false through warnings.
- Compare results with analytic or independent-kernel volumes only with a documented tolerance; do not rely on a single bounding box.
- Tests must cover concave edges, short edges, nested chamfers and interaction with existing boolean cuts — not only a cube.
- Do not expose `mode: "fillet"` in `describe` or `SKILL.md` until there is an implementation plus tests.
