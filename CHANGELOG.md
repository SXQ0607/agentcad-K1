# Changelog

## 0.6.0

- step: analytic writer - `CYLINDRICAL_SURFACE` / `CONICAL_SURFACE` / `CIRCLE`
  edges for cylinder and cone primitives (and pure translations of them);
  `--surface auto|faceted`
- steper: per-root surface choice, `surface` and `counts` in the report
- check_step: counts now include the surface and circle entity types
- docs: `docs/STEP-IMPORT.md` (reader + assembly plan), `docs/ROUNDING.md`
  (chamfer / fillet / analytic fillet plan)
- tests 62 -> 67

## 0.5.0

- solid: `boolean` object with `op: union | subtract | intersect`, BSP-tree CSG,
  1e-7 mm tolerance, real cuts instead of mesh merge (`union` keeps its old meaning
  and is documented as a merge)
- brep: planar b-rep built from a mesh - coplanar merge, T-vertex stitching,
  ring winding, manifold and open-ring reporting
- step: AP214 writer (CLOSED_SHELL + ADVANCED_FACE), structural `check_step`,
  `agentcad step` subcommand and `--formats stl,obj,step`
- examples: `boolean.solid.json` (plate - bore - slot = 47,411.527 mm3)
- docs: `docs/STEP.md` entity mapping, precision budget, gaps; README section on
  what is actually different from a CAD kernel
- tests 55 -> 62

## 0.4.0

- draft: `spline` (Catmull-Rom through points), `hatch` (scanline fill, holes), document-level `blocks` with `insert` (translate / rotate / scale), `frame` (A0-A4 border + title block fields)
- ecad: `sheet` on device and terminal, automatic terminal labels `X1`.., cross-sheet wire labels, `from_sheet` / `to_sheet` columns in connections.csv
- inspect: pairwise bounding-box interference for assemblies, new warning `INSPECT.INTERFERENCE`
- new diagnostics: `DRAFT.BLOCK_UNKNOWN`, `DRAFT.HATCH_INVALID`, `DRAFT.FRAME_INVALID`
- examples: `framed.draft.json`, `assembly.solid.json`; 55 tests

## 0.3.0

- solid: sphere, torus, prism, cone with volume checks
- draft: dim kinds aligned / diameter / radius / angular plus `tol`, new `leader`
- inspect: equivalent wall thickness, smallest feature, overhang share
- import-dxf (R12 subset) and ecad `terminal` with automatic wire numbering

## 0.2.0

- pattern (linear / circular), views (first-angle three views), batch (template + CSV)

## 0.1.0

- first release: solid / ecad / draft, CLI, Python API, stdio MCP server

