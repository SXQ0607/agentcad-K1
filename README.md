# agentcad

**AI-native engineering toolkit.** Three GUI-first disciplines - parametric 3D modelling, electrical schematics, 2D drafting - rebuilt so an agent can drive them without a screen: declarative JSON in, real files out, structured diagnostics all the way.

Pure Python standard library. No 950 MB application install, no GUI automation, no screenshot loop, no brittle vertex indices.

![bracket rendered from JSON](docs/render-bracket.png)

*The part above is rendered by `tools/render_preview.py` straight from the mesh in `examples/bracket.solid.json` - not drawn by hand. Full page with schematic and drawing: [docs/preview.html](docs/preview.html).*

```
pip install -e .
agentcad build examples/bracket.solid.json -o out/bracket
```

---

## Why this exists

Blender, Eplan and AutoCAD are magnificent tools built for a person with a mouse. An agent driving them is doing something they were never designed for:

| What the GUI assumes | What happens to an agent |
|---|---|
| The document lives in a running session | State is invisible; every step needs a screenshot |
| Operations are positional ("select vertex 412") | Generated scripts reference indices that drift and crash |
| Errors arrive as dialogs and tracebacks | Nothing machine-readable to branch on |
| Files are binary blobs | No diff, no review, no merge |
| A human supplies intent continuously | Long tasks lose the constraint set at step 40 |

The headless-Blender route is the usual answer, and it hurts: about 953 MB of install, a `bpy` script API that indexes vertices by integer, and roughly 1.3 s of cold start per invocation while the model retries.

agentcad takes the opposite direction. Instead of automating a GUI, it removes the GUI from the contract:

1. **Declarative** - geometry is parameters and ids, never index positions.
2. **Diagnosable** - every failure is a stable code plus a hint, in JSON.
3. **Protocol-first** - the same surface is a CLI, a Python API, and an MCP server.
4. **Boring formats out** - STL, OBJ, DXF R12, SVG, CSV. Anything can open them.

## Compared with the GUI tools

An honest scoreboard. "Wins" means measurably faster or steadier, "loses" means a real capability gap, not a to-do list entry.

| Dimension | Blender / EPLAN / AutoCAD | agentcad | Verdict |
|---|---|---|---|
| Install | hundreds of MB to several GB, GPU and licence service | 52 KB of text, zero dependencies | **wins** |
| Cold start | about 1.3 s per call for headless Blender | 0.10 s measured, interpreter included | **wins** |
| Driving | mouse, panels, menus, shortcuts | JSON + CLI + MCP, no UI | **wins** |
| Scripting | bpy vertex indices / COM / AutoLISP, drifts between versions | id references, appending never rewrites old geometry | **wins** |
| Failure output | dialogs, tracebacks, log files | stable codes plus hints (DOC/OBJ/SOLID/ECAD/DRAFT) | **wins** |
| Version control | binary project files, no diff | plain JSON, diffable and reviewable | **wins** |
| Batch and parallel | single GUI instance, background processes | stateless calls, parallel by default | **wins** |
| Licence | commercial seats, yearly | MIT | **wins** |
| Geometry | B-rep exact surfaces with tolerance | polygon meshes, faceted | loses |
| Booleans | exact B-rep union / difference / intersect | real cuts (BSP CSG) on polygon meshes, no exact b-rep | loses |
| STEP / IGES | yes, exact b-rep for any shape | AP214 out and back in; analytic surfaces only for cylinders and cones, planar facets elsewhere; no IGES | loses |
| Freeform surfaces | NURBS, sculpting, modifier stacks | none | loses |
| Drawing standards | full GB/ISO annotation, symbol libraries, frames | lines, circles, arcs, text, linear dimensions | loses |
| Electrical depth | symbol libraries, terminal blocks, cross-page refs | devices, pins, wires, netlist, BOM | close |

## Speed, measured

`tools/bench.py` runs the same job on every version: a 200 x 120 x 10 mm plate,
drilled with a grid of O8 holes at 24 segments. Six holes, best of three:

| Stage | 0.9.2 | 0.10.0 | Speed-up |
| --- | --- | --- | --- |
| boolean cut, six tools | 12 400 ms | 66 ms | **187x** |
| b-rep merge + T-vertex stitch | 95 ms | 9 ms | 10x |
| triangulation of the profile | 8.1 ms | 1.6 ms | 5x |
| extrude | 8.6 ms | 1.9 ms | 4x |
| STEP write | 11 ms | 5.5 ms | 2x |
| the whole bench | 12 523 ms | 84 ms | **148x** |

Three changes account for it: a batched cut (one tree for all tools instead of a
chain), T-vertex stitching limited to the face group's own vertices, and an ear
clipping pass that skips most blocked-vertex tests by bounding box. The same
12 seconds now buys 200 holes instead of 6. What is still slow, and by how much,
is in `docs/PERF.md`: the 200-hole profile takes 2.5 s in the ear clipper, and
the boolean output carries about 15x more triangles than a merged shell needs.

`agentcad batch ... --jobs 0` builds variants in parallel: 16 variants of a
200-hole plate take 2.1 s instead of 18.1 s on a 16-core machine; light variants
gain less because process start-up dominates.

## What you get

| Domain | Replaces | Object types | Outputs |
|---|---|---|---|
| `solid` | Blender / SolidWorks modelling | box, cylinder, extrude (with holes), revolve, transform, union | STL (binary), OBJ, manifest |
| `ecad` | Eplan / EPLAN Electric P8 | device, wire, note | SVG schematic, netlist.json, bom.csv, connections.csv |
| `draft` | AutoCAD 2D | line, polyline, circle, arc, text, dim + layers | DXF R12, SVG preview, bounds.json |

Measured on the bundled examples (Windows 11, Python 3.13, no GPU):

- `bracket`: 1052 triangles, 53,103 mm³, watertight, 120 x 60 x 24 mm
- `flange`: 768 triangles, 178,164 mm³, watertight
- `control-panel`: 5 devices, 7 wires, 5 derived nets, clean BOM
- `plate`: 19 DXF entities across 4 layers, 2 dimensions

## Quick start

```bash
pip install -e .                 # or: python -m agentcad.cli ...
agentcad describe                # what exists, with fields and error codes
agentcad validate examples/bracket.solid.json
agentcad build examples/bracket.solid.json -o out/bracket
agentcad build examples/control-panel.ecad.json -o out/panel
agentcad build examples/plate.draft.json -o out/plate
agentcad mcp                     # stdio MCP server
```

Every command prints one JSON object and exits 0 (ok), 1 (errors) or 2 (bad usage). Nothing prompts, nothing colours, nothing waits for a keypress.

## Install and run it yourself

> **Two names, one project.** The repository is `agentcad-K1`, the package it
> ships is `agentcad`, and the PyPI distribution is `agentcad-ai`. Clone
> with the repository name, import with the package name.

> **Distribution name.** The PyPI name `agentcad` belongs to another project.
> This one is packaged as `agentcad-ai` and is not published yet; install it
> from a clone (`pip install -e .`). The command is still `agentcad`.


Zero dependencies, Python 3.9 or newer, nothing to compile. Pick one of four
ways in.

**1. Run it straight from a clone** - no install step at all:

```bash
git clone https://github.com/SXQ0607/agentcad-K1.git
cd K1
python -m agentcad.cli --version
python -m agentcad.cli validate examples/bracket.solid.json
python -m agentcad.cli build examples/bracket.solid.json -o out/bracket
```

**2. Install it as a command** - gives you `agentcad` on PATH:

```bash
cd K1
pip install -e .
agentcad --version
agentcad build examples/boolean.solid.json -o out/cut --formats stl,obj,step
```

**3. Call it from Python** - the same code, no process spawn:

```python
from agentcad import load
from agentcad.build import build

doc = load("examples/bracket.solid.json")
report = build(doc, out_dir="out/bracket")
print(report.ok, [f["path"] for f in report.files])
```

**4. Plug it into an MCP client** - the server speaks stdio, four tools:

```json
{
  "mcpServers": {
    "agentcad": {
      "command": "agentcad",
      "args": ["mcp"]
    }
  }
}
```

On Windows without the console script, use
`{"command": "python", "args": ["-m", "agentcad.cli", "mcp"]}`.

What to check after install:

| Command | Expect |
| --- | --- |
| `agentcad --version` | prints the version, exits 0 |
| `agentcad validate examples/bracket.solid.json` | JSON with `ok: true` |
| `agentcad describe` | the full object and field listing |
| `agentcad schema` | one JSON Schema for the document |

Every command prints one JSON object and uses exit code 0 (ok), 1 (validation
failed) or 2 (usage error). No prompts, no TTY, nothing to click.

## The document

```json
{
  "schema": "agentcad/1",
  "kind": "solid",
  "name": "bracket",
  "units": "mm",
  "objects": [
    { "id": "plate", "type": "extrude", "height": 6,
      "profile": { "outer": [[0,0],[120,0],[120,60],[0,60]],
                   "holes": [[[11.8,15],[18.2,15],[18.2,21.2],[11.8,21.2]]] } },
    { "id": "boss", "type": "cylinder", "radius": 15, "height": 18, "inner_radius": 6 },
    { "id": "boss_placed", "type": "transform", "target": "boss",
      "translate": [60, 30, 6] },
    { "id": "bracket", "type": "union", "parts": ["plate", "boss_placed"] }
  ]
}
```

Objects are a flat list. References are ids, so appending, renaming or reordering one object can never silently rewrite geometry you did not touch. Units are declared once at document level and converted internally to millimetres.

## solid

```bash
agentcad build examples/flange.solid.json -o out/flange
```

```json
{ "id": "flange", "type": "revolve", "segments": 96,
  "profile": [[0,0],[60,0],[60,12],[22,12],[22,40],[0,40]] }
```

The kernel is a small polygon triangulator (ear clipping with hole bridging), an extruder and a lathe, all in `agentcad/geom.py`. Orientation is repaired by signed volume, so a reversed profile still produces a solid rather than an inside-out shell. Non-watertight results are reported, not hidden.

## ecad

```json
{ "id": "QF1", "type": "device", "part": "NXB-63 C6", "label": "QF1",
  "place": [90, 92],
  "pins": [{"id":"1","side":"left"}, {"id":"2","side":"right"}] },
{ "id": "W1", "type": "wire", "from": "PS1.V+", "to": "QF1.1", "net": "+24V" }
```

Connectivity is derived by union-find, never stored. The netlist, the BOM and the drawing are three views of the same source, so they cannot disagree. Two different explicit net names meeting on one pin is a short circuit and fails validation.

## draft

```json
{ "schema": "agentcad/1", "kind": "draft", "name": "plate", "units": "mm",
  "layers": [{"id":"outline","color":"black"}, {"id":"dims","color":"blue"}],
  "objects": [
    { "id":"L1", "type":"polyline", "layer":"outline", "closed":true,
      "points":[[0,0],[120,0],[120,60],[0,60]] },
    { "id":"D1", "type":"dim", "layer":"dims", "a":[0,0], "b":[120,0], "offset":-14 }
  ] }
```

Extents are computed from geometry, so nothing falls outside the frame. DXF is written as AC1009 (R12), the dialect every CAD package still opens.

## Blocks, frames, splines and hatching

Four more 2D objects, so a real drawing can be built without a drafting GUI.

**Blocks and inserts** - define geometry once, stamp it many times:

```json
{ "blocks": { "bolt": [ {"id":"ring","type":"circle","c":[0,0],"r":4} ] },
  "objects": [ { "id":"B1","type":"insert","block":"bolt",
                 "translate":[60,75], "rotate":0, "scale":2 } ] }
```

`translate`, `rotate`, `scale` and `origin` are applied to every member; member ids are rewritten to ```<insert_id>_<n>``` so two inserts of one block never collide. Nested inserts are ignored on purpose - visible recursion is worse than a missing feature.

**Splines** - Catmull-Rom through the given points, `resolution` samples per span, optional `closed`:

```json
{ "id":"S1","type":"spline","points":[[40,160],[70,185],[110,150],[150,180]],"resolution":10 }
```

**Hatching** - scanline fill of a boundary, with holes:

```json
{ "id":"H","type":"hatch","spacing":6,"angle":45,
  "boundary":[[45,65],[155,65],[155,135],[45,135]] }
```

`boundary` is one ring or a list of rings (outer first, then holes); crossings are sorted and paired by the even-odd rule, so a hole stays empty. Output is plain LINE entities - every DXF reader draws them.

**Drawing frames** - A0 to A4, border, and a title block with fields:

```json
{ "id":"F","type":"frame","size":"A4","landscape":true,
  "fields":{"title":"BRACKET PLATE","number":"A-102","material":"6061-T6",
            "scale":"1:1","date":"2026-12-24","author":"SXQ0607"} }
```

Frame margin is 25 mm on the binding edge and 10 mm elsewhere; the title block is 180 x 40 mm in the lower right corner. Measured on `examples/framed.draft.json`: 19 entities on one sheet (frame, border, title table, part outline, 4 bolt inserts, hatch, spline, note).

## Cross-sheet pages and assembly interference

**Sheets in electrical drawings** - `device` and `terminal` take a `sheet` field. Terminals without a `label` are numbered `X1`, `X2`, ... in order of appearance. A wire whose endpoints sit on different sheets is drawn in red and labelled `X1 >2`; the SVG puts the sheet number in the corner of every device. `connections.csv` grew two columns:

```
tag,wire,from,to,net,from_sheet,to_sheet
```

**Interference between parts** - `inspect` used to look at one part. Point it at an assembly and it now checks every root pair:

```bash
agentcad inspect examples/assembly.solid.json -o out/asm
```

Each overlapping pair is reported with the intersecting bounding box and its overlap volume, plus the warning `INSPECT.INTERFERENCE`. Measured on the assembly example: three pairs (16000 / 1536 / 2560 mm3). The method is `bbox` and the report says so - a bounding box overlap is a suspicion to check, not proof of a collision.

## Views, patterns and batch

Three jobs that are tedious in a GUI and one line here.

**Orthographic views from a solid** - project a part into a first-angle three-view drawing without opening a drafting application:

```bash
agentcad views examples/bracket.solid.json -o out/views
# -> bracket_views.dxf (layers FRONT/TOP/SIDE), bracket_views_preview.svg, bracket_views.json
```

Only edges of faces pointing at the viewer are drawn, which is exact for plates and prisms. Measured on the bracket: 272 front segments, 260 top, 272 side, laid out on one sheet with 12 mm gaps and checked against the model bounds (120 x 24, 120 x 60, 60 x 24).

**Patterns** - array anything instead of writing copies by hand:

```json
{ "id": "bosses", "type": "pattern", "target": "boss_at",
  "mode": "circular", "center": [60, 30, 0], "count": 6 }
```

Linear (`axis` + `step`) or circular (`center` + `start` / `sweep`); works on solids and on 2D entities, including arc angles and text rotation. Arrays of arrays are refused on purpose: N x M parts is never what was meant.

**Batch** - one template, a CSV of parameters, N parts:

```bash
agentcad batch examples/batch/block.tpl.json examples/batch/sizes.csv -o out/batch
# -> out/batch/{small,medium,large}/ plus summary.json
```

Placeholders are `{{name}}`. Numeric placeholders sit unquoted so the substituted JSON stays numeric. Measured in one call: three variants, volumes 19,983 / 60,407 / 133,639 mm³, all watertight.

## Annotation, inspection, import

**Dimensions that carry meaning** - five kinds, not just a linear dim:

```json
{ "id": "D3", "type": "dim", "kind": "diameter", "target": "C1", "angle": 45, "tol": [0.1, -0.1] }
```

`linear`, `aligned`, `diameter`, `radius`, `angular`, plus a `leader` object for callouts. Diameter and degree use the AutoCAD control codes `%%c` and `%%d` so they survive DXF; the SVG preview substitutes the real glyphs. Measured on `examples/annotated.draft.json`: 38 entities across 4 layers.

**Inspection before handing a part to a printer**:

```bash
agentcad inspect examples/bracket.solid.json -o out/inspect
```

Reports volume, surface area, watertightness, equivalent wall thickness (2V/S), smallest edge and triangle height, and the share of surface beyond the 45 degree overhang limit, with warnings `INSPECT.THIN_WALL`, `INSPECT.SMALL_FEATURE`, `INSPECT.OVERHANG`. Measured on the bracket: 5.22 mm equivalent thickness, 2.9% overhang.

**Editing someone else's drawing**:

```bash
agentcad import-dxf old.dxf -o old.draft.json --build
```

Reads the R12 subset (LINE, CIRCLE, ARC, TEXT, POLYLINE/VERTEX, LWPOLYLINE) into the same JSON you already know how to edit. Round trip verified on the plate example: every entity comes back.

## What is actually different from a CAD kernel

Not a feature list - a difference in what the program considers real. A GUI CAD
package keeps a live document that a human calibrates with eyes and mouse; this
one keeps a claim on disk that a program can read, check and replay. Everything
below follows from that.

| Dimension | GUI CAD today | agentcad | Verdict |
| --- | --- | --- | --- |
| Geometry | B-rep + NURBS, exact circles and cylinders | polygonal b-rep, planar faces | behind: a cylinder stays a facet ring |
| State | in memory, undo stack, not diffable | JSON on disk, line by line | ahead |
| Driving surface | mouse, viewport, modal dialogs | one JSON, a CLI, an MCP server | ahead for a machine |
| Failure signal | red text in a dialog | stable code + message + hint + data | ahead |
| Batch | macro, add-in, PDM queue | `batch`, N variants in one call | ahead |
| Cold start | seconds to minutes, hundreds of MB | about 0.1 s, zero dependencies | ahead |
| Assembly | mates, constraint solver, 3D interference | parts list + bounding-box interference | behind |
| Drawings | a separate sheet kept in sync by hand | projected from the model, no hidden-line removal | close |
| Interop | STEP, IGES, Parasolid, decades of libraries | STEP out as of 0.5.0, no STEP in yet | behind |
| Catalogues | fasteners, symbols, PDM integration | none, on purpose | out of scope |

The interesting columns are the first two. A CAD file answers "what does this
look like"; these documents answer "what was asked for". That is why the same
part can be rebuilt from a 40-line JSON after a year, why two variants can be
diffed, and why a model can fail with a code instead of a dialog. It is also
why the geometry is the weakest part: NURBS bought exactness at the price of a
kernel nobody can reimplement in a weekend.

## Boolean cuts and STEP export

Two new things in 0.5.0, one old thing made honest.

**Real boolean** - `union` was always a mesh merge, which is wrong the moment
two parts overlap. A `boolean` object now cuts, fuses or intersects:

```json
{ "id":"cut", "type":"boolean", "op":"subtract", "parts":["plate","bore","slot"] }
```

Parts are resolved left to right: plate minus bore minus slot. Measured on
`examples/boolean.solid.json`: 57,600 mm3 of plate becomes 47,411.527 mm3
after a 24 mm bore and an 80 x 14 mm slot. Two boxes of 40 x 40 x 20 sharing a
corner give exactly 60,000 / 28,000 / 4,000 mm3 for fuse / cut / intersection.
The algorithm is BSP-tree CSG; the tolerance is 1e-7 mm.

**STEP out** - `agentcad step FILE -o DIR` writes one AP214 file per root, and
`build --formats stl,obj,step` adds it to a normal build. The file is a real
b-rep: coplanar triangles are merged into faces, T-vertices are stitched, and
the result is a CLOSED_SHELL of ADVANCED_FACEs - not a triangle soup in a STEP
wrapper. See `docs/STEP.md` for the entity mapping, the precision budget and
what is still missing. Measured on the cut bracket: 50 faces, 2,386 entities,
93 KB, and a structural self check that passes.

## Exact surfaces in STEP

0.6.0 closes the largest gap left in the writer. A cylinder is no longer a
64-facet ring: primitives are written with `CYLINDRICAL_SURFACE` and
`CONICAL_SURFACE` plus `CIRCLE` edges, which is what a real kernel produces.

```bash
agentcad step FILE -o out/step                    # auto: exact when possible
agentcad step FILE -o out/step --surface faceted  # force facets
```

| Part | Faces | Surfaces | Edges | Entities |
| --- | --- | --- | --- | --- |
| cylinder D24 x 40 | 3 | 1 cylindrical + 2 plane | 2 circle + 1 seam | 59 |
| cone D40 to D12 x 30 | 3 | 1 conical + 2 plane | 2 circle + 1 seam | 60 |
| cut bracket (boolean) | 50 | all plane | linear | 2,386 |

Booleans stay polyhedral on purpose: a triangle soup does not remember which
triangles used to lie on a cylinder, and inventing a surface there would be a
lie. `--surface faceted` forces the old path when a downstream tool prefers it.

Two design documents accompany this: `docs/STEP-IMPORT.md` (reader and assembly
tree, with the entity subset and round-trip acceptance) and `docs/ROUNDING.md`
(chamfer, fillet, analytic fillet - three stages, each usable alone).

Two more things exist as of 0.8.0: `import-step --mesh` triangulates what the
reader parsed into an STL, and a `round` object chamfers every convex edge of a
part (stage A). A radius is still refused rather than approximated.

## MCP

```json
{
  "mcpServers": {
    "agentcad": { "command": "agentcad", "args": ["mcp"] }
  }
}
```

| Tool | Purpose |
|---|---|
| `agentcad_describe` | kinds, object types, fields, units, output formats, error codes |
| `agentcad_validate` | structured diagnostics for a document |
| `agentcad_build` | validate and export, returns files with size and sha256 |
| `agentcad_info` | object inventory, layers, warnings |

Call `agentcad_describe` first instead of guessing the schema. That is the point of exposing it as a tool.

## Diagnostics

Codes are namespaced by layer, so an agent can branch on the prefix:

| Prefix | Examples |
|---|---|
| `DOC.*` | SCHEMA_MISSING, KIND_UNKNOWN, UNITS_UNKNOWN |
| `OBJ.*` | ID_DUPLICATE, FIELD_RANGE, REF_UNKNOWN, CYCLE |
| `SOLID.*` | PROFILE_DEGENERATE, TRIANGULATE_FAILED, NOT_WATERTIGHT |
| `ECAD.*` | PIN_UNKNOWN, PIN_SHORTED, PIN_FLOATING, WIRE_DUPLICATE |
| `DRAFT.*` | LAYER_UNKNOWN, GEOM_DEGENERATE, TEXT_EMPTY |

Each issue carries `code`, `message`, and where useful `object`, `field`, `hint` and `data`:

```json
{
  "code": "ECAD.PIN_UNKNOWN",
  "message": "w3.to names unknown pin 'A9' on KA1",
  "object": "w3",
  "field": "to",
  "hint": "available pins: 13, 14, A1, A2"
}
```

## Architecture

```
agentcad/
  model.py          document loading, id validation, reference graph, topo order
  diagnostics.py    stable codes and the Report collector
  units.py          unit table, millimetre internals
  geom.py           vectors, matrices, mesh, triangulation, extrude, revolve
  domains/solid.py  object graph -> triangle meshes
  domains/ecad.py   devices/pins/wires -> union-find nets + schematic
  domains/draft.py  entities -> DXF + SVG
  exporters/        stl/obj, dxf, svg, csv/json
  cli.py            describe / validate / build / info / mcp
  mcp_server.py     stdio JSON-RPC 2.0, four tools
  build.py          kind -> builder routing
```

## Boundaries

Honest limits, so nobody is surprised:

- **Two geometry paths.** A cylinder or cone primitive goes out as an exact
  surface (CYLINDRICAL_SURFACE / CONICAL_SURFACE). Booleans, extrusions and
  everything else are planar facets: a 48-segment bore stays 48 faces. Read
  `parts[i].surface` before telling anyone the file has a round hole.
- **`boolean` cuts; `union` only merges.** `boolean` (union / subtract /
  intersect) removes material. `union` fuses triangle meshes and keeps the
  shared volume, so two overlapping parts stay two overlapping shells.
- **STEP out; STEP in only for this project's own subset.** No IGES, no
  Parasolid, no NURBS surfaces.
- **DXF dimensions are lines and text, not native DIMENSION entities.** They
  measure correctly on paper; they are not re-editable parametric dimensions.
- **No G-code, no FEM, no hidden-line removal.** Arcs and circles exist in 2D;
  3D is faceted.
- **Draft is 2D drafting, not a BIM model.**
- **Units are converted, not tracked.** Every length is millimetres internally.
- **Not validated in a commercial kernel.** No OCC/OCP/FreeCAD is installed on
  the build machine, so a STEP file passes a structural self-check, not
  SolidWorks.
- **A green `ok` means the file was written, not that the design is right.**
  Read the warnings: a misspelt field is flagged now, but a wrong number that is
  still a valid number cannot be caught for you.

## Roadmap: closing the gap

The gaps above are real, and all of them sit behind a stable boundary: the three domains are independent modules, so the kernel can be replaced without touching the document format. What follows is the order it would be built in, not a promise.

1. **Exact geometry** - swap the mesh kernel for OpenCascade (OCP / pythonocc): B-rep bodies, real booleans, STEP/IGES export. This is the only honest fix for the top four gaps.
2. **Electrical depth** - import KiCad symbol libraries, add terminal blocks, cross-page references and auto numbering.
3. **Drawing standards** - GD&T annotation library, frame and title block, hatching, section views.

Deliberately out of scope: freeform surfacing, FEM, CAM / G-code. Those are separate products, not features missing here.

## Tests

```bash
python -m unittest discover -s tests -v
```

24 tests cover triangulation with holes, revolve volume against the analytic cylinder, watertightness, orientation repair, reference cycles, net derivation, short-circuit detection, DXF structure, the SVG rect-to-CAD mapping regression and the MCP protocol. No third-party dependency is needed to run them.

## License

MIT. See [LICENSE](LICENSE).
