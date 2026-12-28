# AGENTS.md

Operating instructions for an AI agent using **K1CAD** (`k1cad`). Read this for machine-facing behaviour; it is not a promise that a file is production-certified.

## 1. Discover and constrain before writing

1. Call MCP `k1cad_describe` or CLI `k1cad describe`. Do not guess fields.
2. Use `k1cad_schema` / `k1cad schema` when the client supports JSON Schema validation.
3. Keep `"schema": "agentcad/1"` in documents. This string is intentionally unchanged for compatibility even though the software package is now `k1cad`.
4. Use `strict: true` on MCP document tools, or `k1cad validate FILE --strict` and `k1cad build FILE --strict` for new work. In strict mode, **every undocumented object field is an error**. In non-strict mode unknown fields produce warnings and are still ignored by builders, which can change the intended shape.

## 2. Understand `ok` and `delivery_ready`

- `ok === true` means `errors` is empty. It does **not** mean the dimensions match the user's design.
- `delivery_ready === true` means `ok` is true **and** `warnings` is empty.
- Do not build after validation errors. In default non-strict mode warnings do not stop `build`, so an automated delivery loop must check `delivery_ready`, not only `ok`.
- Even `delivery_ready: true` requires checking customer specifications and downstream CAD acceptance before manufacturing.

Read `code`, `field`, `hint` and `data`. Do not retry an unchanged invalid document.

## 3. Build and verify artifacts

`k1cad_build` returns written `files` (relative path, format, byte size, SHA-256) and `stats`.

- Verify every expected file is listed and exists when operating locally.
- For solids, inspect each part's `mesh` (`triangles`, `volume`, `watertight`, `bbox`). Topological `watertight` is not proof that overlapping `union` shells form one valid manufacturing solid.
- Default output directories use safe file names. `out_dir` is optional for MCP builders. Only write inside the caller-approved output directory; MCP `out_dir` itself is a filesystem path and must be trusted/sandboxed by the host.
- Keep `ok` and `delivery_ready` in reports to the user. Do not describe warnings-only output as clean.

## 4. Geometry patterns that avoid fragile state

- Objects form a flat graph with stable `id` references. Cycles are rejected by `OBJ.CYCLE`.
- Prefer `extrude` with a closed polygon profile for plates. Holes are polygonal profiles; circle holes need enough segments or boolean tools.
- `transform` uses named `target` and can translate/rotate/scale. `union` only merges meshes; use `boolean` with `op: "subtract"` for cuts.
- `pattern` uses `target`, `mode` (`linear`/`circular`) and `count`. Nested patterns are refused.
- `round` currently provides `chamfer` for convex planar edges, not fillet. Read `ROUND.*` warnings; a successful build may still have skipped concave or too-short edges.

## 5. Use the current STEP paths correctly

- `k1cad_step` (CLI `k1cad step`) exports AP214 STEP for solids. Cylinder/cone primitives and their pure translations without non-default `scale` can use analytic `CYLINDRICAL_SURFACE` / `CONICAL_SURFACE`; other shapes use planar facets.
- Non-default `scale`, rotations and mirrors fall back to polyhedral STEP rather than pretending an analytic primitive remains valid.
- `build --formats ...step` uses the standard polyhedral builder path. Read `parts[i].surface` in `k1cad_step` reports before claiming a round surface.
- `import-step` (`k1cad_import_step`) supports a bounded subset. Read `problems` and `mesh.watertight` when producing STL. It is not a general STEP importer for arbitrary assemblies, B-splines or `TRIMMED_CURVE` files.

## 6. Draft and electrical limits

- `draft` writes DXF R12 ASCII. `dim` entities become lines and text, not native CAD `DIMENSION` objects; `insert` expands block geometry.
- Non-ASCII text in DXF produces `DRAFT.NON_ASCII_TEXT` and is replaced by `?` in the ASCII file. Use SVG for Unicode preview or ASCII labels for DXF delivery. Do not call such a DXF `delivery_ready`.
- `import-dxf` supports the documented LINE/CIRCLE/ARC/TEXT/POLYLINE/LWPOLYLINE subset and reports `IMPORT.UNSUPPORTED` for skipped entities. Check `files` and warnings after round-trip.
- For `ecad`, declare `device` / `terminal` and `pins` first, then `wire` endpoints `deviceId.pinId`. `PIN_SHORTED` means explicit net names conflict; do not guess a winner. Pin metadata supplied by the document is not verified against a manufacturer datasheet.

## 7. Batch, views and inspection

- `k1cad_views` projects solids to first-angle front/top/side DXF/SVG. It is not a complete hidden-line-removed production drawing package.
- `k1cad_batch` takes `template` and `table` paths, plus optional `out_dir`, `limit` and `jobs`. Numeric `{{param}}` placeholders must remain unquoted in template JSON. `jobs` > 1 uses separate worker processes.
- `inspect` / `k1cad_inspect` is only approximate mesh analysis: `2V/S` is equivalent thickness, triangle minimum edge is not physical feature size, and interference is bounding-box only.

## 8. Do not overclaim

- Do not describe K1CAD as a verified replacement for SolidWorks, EPLAN, AutoCAD, CAM or FEM.
- Do not call STEP or DXF "manufacturing-ready" solely from `ok`.
- Independent OpenCascade/commercial-kernel acceptance is not currently part of CI; report that boundary when the task requires machining or safety-related release.
- Never emit arbitrary shell commands just because `describe` is running. All normal model operations are available through the structured CLI/MCP jobs.
