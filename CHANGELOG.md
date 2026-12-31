# Changelog

## 0.16.0

- STEP assembly: `k1cad step FILE --assembly` (MCP `k1cad_step` with `"assembly": true`)
  writes every root into one AP214 file with a product per part, named after the object
  id, one `NEXT_ASSEMBLY_USAGE_OCCURRENCE` each, and a
  `CONTEXT_DEPENDENT_SHAPE_REPRESENTATION` carrying the transformation relationship.
  Before this release the exporter could only write one unnamed solid per file, so a
  multi-part design reached other CAD as a pile of files with no structure
- honest boundary: geometry stays in world coordinates and each placement is the
  identity, so the file carries names and usage but not per-part transforms; every part
  is faceted and an assembly of analytic primitives reports `STEP.ASSEMBLY_FACETED`
- writer correctness: edge and point caches are keyed by coordinates rather than vertex
  indices, because an assembly switches the active b-rep between parts;
  `ORIENTED_EDGE` now takes its `.T.`/`.F.` flag from the direction the curve was
  written in. The first attempt used index order and broke a regression test
  (a box triangulated into 5 triangles instead of 12) - the investigation notes are in
  `docs/AUDIT.md`
- `check_step` counts the two assembly entities; `STEP.ASSEMBLY_FACETED` is registered
  in the 79-code dictionary
- version strings in STEP headers are no longer pinned to `0.6.0`; they follow
  `k1cad.__version__`
- tests: 135 total, 4 new (`tests/test_assembly_step.py`)

## 0.15.0

- audit: `tools/audit.py` measures six things instead of guessing at them -
  hygiene, contracts, robustness, geometry, docs, packaging. Before this release
  it found 15 crashes, 3 codes missing from the dictionary and one example that
  was not watertight; `docs/AUDIT.md` keeps the table of what was fixed and what
  is deliberately still open
- robustness: a truncated or invalid JSON file used to raise `JSONDecodeError`
  out of `loads()`; it now comes back as a document with `DOC.JSON_INVALID`.
  `CLI.INTERNAL`, `CLI.USAGE` and `SKILL.EXISTS` were emitted but missing from
  `CODES`: the dictionary is now 78 codes and the audit reports none missing
- geometry: `mesh_repair.repair` inserts the T-junction vertices a boolean leaves
  behind, so `examples/boolean.solid.json` is watertight with the volume unchanged
  (47411.527). A boolean now returns a closed shell instead of a closed-looking one
- inspection: interference is decided by triangle-triangle tests, with the
  bounding box as prefilter and a pair budget that degrades to the box answer and
  says so (`method: "mesh" | "mixed"`). A pin in a clearance hole is no longer
  reported as a clash; `pairs[].bbox_overlap_volume` keeps the old number visible
- tests: 131 total, 10 new (mesh repair 4, interference 6)

## 0.14.0

- design intent: a solid document may carry `spec` (`bbox`, `bbox_tol`,
  `volume`, `volume_tol`, `min_thickness`). `build` measures the result after the
  files are written and reports `SPEC.BBOX_MISMATCH` / `SPEC.VOLUME_MISMATCH` /
  `SPEC.THIN_WALL`; a mismatch keeps the files but turns `ok` and
  `delivery_ready` false - the step from "a file was written" to "the part is
  the size it claims"
- schema and strict mode: `spec` is part of the generated JSON Schema, unknown
  keys warn (error under `--strict`), and `describe` lists the fields and codes
- docs: `docs/SPEC.md`, a section in both READMEs, and `examples/spec.solid.json`
- tests: `tests/test_spec.py`, 10 cases - pass, bbox/volume/thickness mismatch,
  unit conversion, unknown key, non-solid kind, no geometry, code dictionary,
  schema; 121 tests total

## 0.13.0

- **Identity / namespace isolation:** Python package, import namespace, CLI command, MCP server/tool prefix and agent Skill are renamed to `k1cad` to avoid file collisions with the unrelated PyPI package `agentcad`. Distribution name is `k1cad` (not published by this patch). Document format string `schema: "agentcad/1"` is retained for compatibility.
- **Packaging:** minimum Python raised to 3.11 (3.9/3.10 are end-of-life); the wheel now bundles `k1cad/skill/SKILL.md`, and `k1cad skill --dir DIR [--force]` installs it safely.
- **JSON Schema:** schema generation moved to `model.document_schema()` and fixed so `kind` selects the matching domain's object definitions (the previous comprehension emitted only the `draft` branch); units come from `FACTORS`; strict mode adds `additionalProperties: false`. Tests validate all official examples with external `jsonschema` in both normal and strict modes.
- **Validation and result contract:** `Document(..., strict=True)` and CLI `--strict` turn every unknown object field into an error; non-strict mode warns on all unknown fields, not only close spelling matches. `Report.to_dict()` adds `delivery_ready = ok and not warnings`. Missing `SPECS` fields actually used for dimensions (`angle`, `radius`, `start`, `end`) are declared; an unused `cylinder.center` key is removed from the assembly example.
- **MCP:** tools renamed to `k1cad_*`; `k1cad_schema`, `k1cad_batch` and `k1cad_import_dxf` added so all 11 non-transport CLI document jobs have a tool. `CLI_TO_MCP` parity is tested by reading CLI parser subcommands. `k1cad_step` without `out_dir` works. Malformed `params`/`arguments` return JSON-RPC errors without killing the session; `initialize` returns the supported protocol version instead of echoing arbitrary values.
- **CLI contract:** usage errors now emit structured JSON with code `CLI.USAGE` and exit code 2 (`--help` and `--version` retain standard human output). Default output paths sanitize `doc.name`.
- **Geometry regression:** analytic STEP export no longer ignores non-default `scale` on a transform; such objects use the polyhedral path so exported dimensions stay correct.
- **DXF diagnostics:** non-ASCII text that the R12 ASCII writer must replace now emits `DRAFT.NON_ASCII_TEXT`, setting `delivery_ready: false` rather than silently dropping language content.
- **CI and docs:** CI uses Python 3.11/3.12/3.13 on pinned `ubuntu-24.04`, runs external `jsonschema` contracts and performs an isolated venv wheel-install smoke test. English/Chinese READMEs, `AGENTS.md`, Skill, STEP/rounding docs and `MIGRATION-0.13.md` are aligned to current capabilities and explicitly state external CAD-kernel validation is still required.

## 0.12.0

- performance: ear clipping walks the ring in x order and tests only the slice
  that overlaps the candidate triangle's bounding box, with a duplicate-aware
  live counter for bridged points. On a 200-hole plate, alternating old and new
  in one session: triangulation 6 434 -> 4 145 ms (1.55x), extrude
  6 775 -> 4 010 ms (1.69x), whole bench 44 448 -> 35 087 ms (1.27x). At 24 holes
  the change is inside the noise
- not shipped: a `merge_fragments` prototype (rebuild one shell from boolean
  fragments through brep faces) measured 6 520 -> 3 676 triangles for six holes
  but 23 996 -> 23 776 for 24, at 1.1-4.3 s per call. The code was removed and
  the measurement kept in `docs/PERF.md`

## 0.11.0

- batch: `--jobs N` builds variants in separate processes (`0` = every
  core). 16 variants of a 200-hole plate went from 18.1 s to 2.1 s (8.7x) on this
  16-core machine; a light variant set gains less (64 x 24 holes: 4.96 s to
  1.22 s) because process start-up dominates. `stats.jobs` reports what
  actually ran, and a row is a pure function of template plus row, so the split
  is exact
- test: `tests/test_batch_jobs.py` runs the CLI with two workers and checks the
  variants and volumes against the parameter table
- docs: `docs/PERF.md` gains the parallel tables and a "what did not work"
  note: a grid-backed ear clipper was tried, measured slower (200 holes 2.5 s to
  3.6 s), and reverted instead of shipped

## 0.10.0

- performance: a `subtract` with several separate tools now cuts them in one
  tree instead of a chain, so the faces a cut leaves behind are not re-split by
  every later cut. Six O8 holes in a 200x120x10 plate went from 12 400 ms to
  66 ms (187x); the whole bench for the same input from 12 523 ms to 84 ms
  (148x). Declined when a tool lies flush with a face of the base or when the
  tools overlap - both fall back to the chain
- performance: T-vertex stitching walks the face group's own vertices instead of
  every vertex in the part; the six-hole b-rep went from 94 ms to 9 ms (10x)
- performance: ear clipping prefilters the blocked-vertex test by bounding box,
  the clip step returns early on an empty polygon list, and `Plane.split` inlines
  its dot products; six-hole triangulation went from 8.1 ms to 1.6 ms
- perf harness: `tools/bench.py` (five timed stages, JSON out) and
  `tests/test_perf.py` (batched cut checked against the chain by volume, plus a
  loose regression budget), so none of the numbers above is a claim
- docs: `docs/PERF.md` - method, before/after, scale table, and what is still
  slow (ear clipping is O(n^2), the boolean output carries 15x more triangles
  than a merged shell)

## 0.9.2

- docs: every repository URL now points at `SXQ0607/agentcad-K1` - the repository
  was renamed, while the clone commands and the packaging homepage still said K1
- release: first tagged release, so downloads have a release page and notes instead of
  a bare file list

## 0.9.1

- diagnostics: the dictionary covered 55 of the 62 emitted codes; the missing
  seven (ROUND.*, SOLID.BOOLEAN_FAILED, SOLID.GEOMETRY_FAILED,
  SOLID.PROFILE_DEGENERATE, STEP.*) are now defined, and a test walks the source
  to keep it that way
- mcp: tools went from 4 to 8 - @@agentcad_step@@, @@agentcad_import_step@@,
  @@agentcad_views@@ and @@agentcad_inspect@@ were missing entirely, so an agent
  connected over MCP could not reach any of the 0.5-0.8 work
- ci: GitHub Actions on Python 3.9 / 3.11 / 3.13, plus a check that the package
  imports nothing outside the standard library
- docs: README explains that the repository name (K1) and the package name
  (agentcad) differ on purpose
- tests 83 -> 84

## 0.9.0

- validation: NaN and infinity are rejected with `OBJ.FIELD_RANGE` (scalars and
  vectors alike); previously a NaN size passed with `ok: true`
- validation: a misspelt field is reported as `OBJ.FIELD_UNKNOWN` with the
  intended name ("raduis_top ... did you mean radius_top?"), instead of silently
  falling back to a default
- solid: a revolve that cannot be built becomes `SOLID.GEOMETRY_FAILED` /
  `SOLID.EMPTY_MESH` instead of a Python traceback
- cli: `schema` subcommand now exists as documented, emitting one JSON Schema
  built from the same SPECS the validator uses
- cli: a last-resort handler turns any escaped exception into
  `{"ok": false, "error": {"code": "CLI.INTERNAL"}}` - the JSON promise holds
- describe: `sheet` on device and terminal, full `dim` fields
  (kind / a / b / target / center / offset / text / tol / layer)
- packaging: distribution name is `agentcad-ai`; the PyPI name `agentcad`
  belongs to another project, and `pip install agentcad` would fetch that one
- docs: Boundaries rewritten to match 0.8 reality (STEP exists, boolean exists,
  DXF dimensions are not native DIMENSION entities), no more self-contradiction
- tests 76 -> 83, new `tests/test_contract.py` for the promises above

## 0.8.0

- step: `step_mesh` triangulates a b-rep - ear clipping for planes with holes,
  swept facets for cylinders and cones, chord tolerance 0.05 mm, watertight
  output; `import-step --mesh` writes an STL straight from a STEP file
- solid: `round` object, `mode: chamfer` - stage A of docs/ROUNDING.md. Every
  convex edge, one wedge per edge, tools unioned first then a single subtract;
  concave and too-short edges are reported, never silently dropped
- model: `refs_of` recognises `round` targets, so the block no longer builds
  as a second root
- docs: ROUNDING and STEP-IMPORT status lines now match what exists
- tests 71 -> 76

## 0.7.0

- step-import: reader for the subset this project writes - two-pass id table,
  lazy resolution, b-rep kept intact (no flattening to triangles)
- step-import: `to_document` rebuilds a cylinder or cone when the b-rep is
  unambiguous; a faceted box returns None instead of inventing a primitive
- cli: `agentcad import-step FILE [-o out.solid.json]`, reports counts, curves,
  surfaces and problems
- docs/ROUNDING.md: section 6, seven detailed difficulties (edge chains, offset
  section, vertex blends, tool ends, short edges, degeneration, ordering)
- README: install-and-run section in both languages, four ways in
- tests 67 -> 71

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

