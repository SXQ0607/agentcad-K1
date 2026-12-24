# AGENTS.md

Instructions for an autonomous agent driving agentcad. Read this instead of the
CLI help text; it is written for a machine that cannot ask follow-up questions.

## 1. Discover before you write

Call the `agentcad_describe` tool (or `agentcad describe`). It returns every
kind, object type, required field, unit name, output format and error code with
a one-line meaning. Do not invent field names: an unknown field is ignored, but
an unknown type fails with `OBJ.TYPE_UNKNOWN`.

## 2. Validate before you build

`agentcad_validate` is cheap and never writes files. Run it after every edit.
The response is stable JSON:

- `ok`: boolean, true when `errors` is empty
- `errors[]`: `code`, `message`, optional `object`, `field`, `hint`, `data`
- `warnings[]`: same shape, does not block a build

Fix errors by reading `code` and `hint`. Do not retry the same document
unchanged; nothing about validation is flaky.

## 3. Build once the diagnostics are clean

`agentcad_build` returns the written files with byte sizes and sha256, plus
per-part mesh statistics (triangles, volume, watertight, bounding box). Check:

- `ok === true`
- every expected file is present in `files`
- for solids: `watertight === true` unless overlapping shells were intended

## 4. Patterns that work

Append, do not rewrite. To add a hole, append a new object and reference it;
do not regenerate the whole document.

Prefer `extrude` with a `profile` over stacking boxes when the part is a plate.
Holes are polygons: approximate circles with 24-32 points, or reuse
`examples/generate.py`.

Use `transform` to place a reusable part, and `union` to fuse. Keep the leaf
object untouched so a second placement can reuse it.

For ecad, write `device` objects first, then `wire` objects. Endpoint syntax is
`deviceId.pinId` and must match a declared pin exactly.

For draft, declare `layers` at document level before referencing them.

## 5. Errors that mean "ask a human"

- `SOLID.NOT_WATERTIGHT` together with a lower volume than expected: the profile
  probably self-intersects.
- `SOLID.TRIANGULATE_FAILED`: the polygon is too gnarly for ear clipping.
  Simplify the outline or split it into two objects.
- `ECAD.PIN_SHORTED`: the wiring intent is genuinely ambiguous; do not guess
  which net name wins.

## 6. Do not

- Do not shell out to Blender, Eplan or AutoCAD.
- Do not write files outside `out_dir`.
- Do not treat warnings as errors, but do report them to the user.

## 7. Repeat, do not duplicate

- Need a drawing: `agentcad views FILE -o DIR` (solid only, first-angle three views).
- Need copies: emit one `pattern` object, never N hand-copied objects. Linear is
  `axis` + `step`, circular is `center` + optional `start`/`sweep`.
- Need many specs: `agentcad batch template.json table.csv` with `{{param}}`
  placeholders. Numeric placeholders stay unquoted, or the substituted JSON
  becomes a string and fails with `OBJ.FIELD_TYPE`.

## 8. Annotate, inspect, import

- Dimensions: `kind` is linear | aligned | diameter | radius | angular.
  Diameter and radius reference a circle by `target`; tolerances go in `tol`.
- Before calling a part printable, run `agentcad inspect FILE -o DIR` and read
  `INSPECT.THIN_WALL` / `INSPECT.SMALL_FEATURE` / `INSPECT.OVERHANG`.
- To modify an existing drawing, run `agentcad import-dxf old.dxf -o old.json`,
  edit the JSON, then build. Do not redraw from screenshots.
- Extra solids: `sphere`, `torus`, `prism`, `cone`. Electrical terminals are
  `terminal` objects; wires accept a `tag` for the wire number.

## 9. Cut, then export

- A hole is a boolean, not a union:
  `{"type":"boolean","op":"subtract","parts":["plate","tool"]}`.
  `union` merges meshes and keeps the shared volume; only `boolean` removes it.
- `parts` resolve left to right, so plate minus bore minus slot is one object.
- A boolean result can be cut again, placed with `transform`, or fused into a
  larger `union`.
- STEP: `agentcad step FILE -o DIR` writes one `.step` per root;
  `build --formats stl,obj,step` does it inside a normal build.
- STEP surfaces are planar facets. A 48-segment cylinder stays 48 faces, not a
  CYLINDRICAL_SURFACE. Say that when passing the file to a machinist.
- `STEP.NOT_CLOSED` means the shell could not be stitched: look for a tool that
  is tangent to, or coincident with, a face of the target.

## 10. Exact surfaces, and what is still a plan

- `agentcad step FILE -o DIR --surface auto|analytic|faceted`. `auto` writes
  cylinder and cone primitives as CYLINDRICAL_SURFACE / CONICAL_SURFACE with
  CIRCLE edges; everything else, booleans included, stays planar facets.
- Read `parts[i].surface` before telling anyone the file has a round hole. A
  `polyhedral` part is faceted even if it looks round.
- STEP import, assemblies and fillets are design documents only
  (`docs/STEP-IMPORT.md`, `docs/ROUNDING.md`). Do not promise them as features.

## 11. Reading STEP back

- `agentcad import-step FILE` prints counts and problems. Read `problems`
  before trusting `ok`: a shell that is not closed still returns faces.
- `-o out.json` only succeeds for a single cylinder or cone. A faceted part is
  reported, never converted into a primitive that was not there.
- The reader is a self-check for this project's own writer first, a general CAD
  importer second. TRIMMED_CURVE arcs, B-splines and assemblies are not read yet.
- Round trip worth running after any writer change: write -> import-step ->
  compare `counts.surfaces` and `counts.faces` with the original.

## 12. Chamfers and imported meshes

- `import-step FILE --mesh out.stl` triangulates what was read. Check
  `watertight` in the report before handing the STL downstream.
- A chamfer is `{"type":"round","target":"block","distance":5}`: all convex edges,
  one subtract. `mode: fillet` is refused on purpose - stage B is not written.
- Read the warnings: `ROUND.EDGE_NOT_CONVEX` (concave edge skipped) and
  `ROUND.EDGE_TOO_SHORT` (edge shorter than the bevel needs) mean the part is
  not fully chamfered even though the build succeeded.

