# Changelog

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

