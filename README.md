# K1CAD

**Declarative engineering files for AI agents and batch workflows.** JSON in, structured diagnostics and ordinary engineering files out — without GUI automation or screenshots.

> **Status:** this patch changes the software identity to `k1cad` for namespace hygiene. It is an **unreleased 0.13.0 development version**; `k1cad` is **not yet published on PyPI**. The document schema string remains `agentcad/1` for compatibility.
>
> K1CAD is not a drop-in replacement for SolidWorks, EPLAN or AutoCAD. Its strengths are lightweight headless execution, declarative documents, structured errors and parameter-table batch generation. Manufacturing and electrical production release still require domain rules, external kernel checks and human sign-off.

## What it does

| Domain | Representative input | Outputs and scope |
|---|---|---|
| `solid` | `box`, `cylinder`, `extrude`, `revolve`, `transform`, `union`, `boolean`, `round` (chamfer), `sphere`, `torus`, `prism`, `cone`, `pattern` | STL/OBJ by default; STEP via `step` or `build --formats ...step`. Mesh geometry, not a general NURBS kernel. |
| `ecad` | `device`, `terminal`, `wire`, `note`, `sheet` metadata | SVG schematic, `netlist.json`, `bom.csv`, `connections.csv`; derives nets from pin connectivity. Does not replace component libraries or full ERC. |
| `draft` | lines, polylines, circles, arcs, text, several `dim` kinds, `leader`, `spline`, `hatch`, `blocks`/`insert`, `frame`, `pattern` | DXF R12, SVG preview and `bounds.json`. Dimensions are lines/text, not native `DIMENSION` entities. |

Cross-cutting operations include first-angle `views`, CSV/template `batch` (optionally parallel with `--jobs`), mesh `inspect` indicators, DXF import, a bounded STEP reader and an MCP stdio server.

## Install from this repository

Requires **Python 3.11+**. Runtime code uses only the Python standard library.

```bash
git clone https://github.com/SXQ0607/agentcad-K1.git k1cad
cd k1cad
python -m pip install -e .
k1cad --version
```

The explicit clone directory avoids any dependence on the GitHub repository name. This package's distribution name, Python import package and CLI command are all **`k1cad`**, so they do not overwrite the unrelated PyPI package named `agentcad`.

Do not run `pip install k1cad` until the project owner has actually published the release. For local runs without installation:

```bash
python -m k1cad.cli --version
```

### Install the agent Skill

The wheel includes `k1cad/skill/SKILL.md`. Install it into a skills root directory with:

```bash
k1cad skill --dir ./skills
# writes ./skills/k1cad/SKILL.md; use --force only to replace different content
```

## Quick start

```bash
k1cad describe
k1cad schema
k1cad validate examples/bracket.solid.json --strict
k1cad build examples/bracket.solid.json -o out/bracket --strict
k1cad build examples/boolean.solid.json -o out/cut --formats stl,obj,step
k1cad step examples/bracket.solid.json -o out/step
k1cad build examples/control-panel.ecad.json -o out/panel
k1cad build examples/plate.draft.json -o out/plate
```

All normal CLI commands emit one JSON object and use exit codes `0` (no errors), `1` (diagnostic errors or failed operation) or `2` (usage error). `argparse --help` / `--version` remain standard human CLI output. Unexpected internal exceptions are caught by `main()` and returned as JSON with code `CLI.INTERNAL`.

## Design intent checks

A solid document can state the numbers it expects, next to the objects:

    "spec": {"bbox": [100, 60, 10], "bbox_tol": 0.1,
             "volume": 60000, "volume_tol": 1, "min_thickness": 2}

`k1cad build` writes the files as usual and then measures them: bounding box,
volume and the equivalent wall thickness 2V/S, in the document's own units. A
mismatch is a design failure, not a build failure - the report keeps the file
list, sets `ok` and `delivery_ready` to false and names the code
(`SPEC.BBOX_MISMATCH`, `SPEC.VOLUME_MISMATCH`, `SPEC.THIN_WALL`). Only the first
solid is checked. Details in `docs/SPEC.md`; the honest limit is that it proves
the part matches the numbers you wrote, not that the numbers were right.

## The result contract: `ok` vs `delivery_ready`

Every `Report`-based result contains both fields:

- **`ok`**: there are no diagnostic errors. It is **not** proof that dimensions match user intent.
- **`delivery_ready`**: `ok` is true **and** `warnings` is empty. This is a conservative automation gate, not a substitute for engineering verification.

Example: in default non-strict mode a misspelt field produces `OBJ.FIELD_UNKNOWN` as a warning, so `ok` can remain true while `delivery_ready` is false. With `--strict`, or `Document(raw, strict=True)`, every unknown object field becomes an error.

Even with `delivery_ready: true`, verify the actual design specification and downstream acceptance before manufacturing.

## Strict input and `describe` / `schema`

- `k1cad describe` reports the same `SPECS` fields, units, diagnostic codes and CLI list used by validation, plus `product: "k1cad"`.
- `k1cad schema` returns JSON Schema 2020-12 (`schema: "agentcad/1"`, content in `json_schema`).
- Schema branches are selected by `kind`, so a `solid` document cannot contain draft-only objects. The unit enum comes from the runtime `FACTORS` table, including `ft`, `um` and `mil`.
- `k1cad schema --strict` disallows unknown object properties; strict Python/CLI validation likewise rejects them.
- Units are converted to millimetres internally; units are not tracked as a dimensional type system.

`SPECS` is shared by `describe`, schema generation and strict field checking. The CI `contracts` job validates every example with the external `jsonschema` package in both modes.

## MCP stdio integration

The server uses newline-delimited JSON-RPC over stdio and speaks protocol version `2025-06-18` (it reports this supported version rather than echoing an arbitrary client version).

```json
{
  "mcpServers": {
    "k1cad": {
      "command": "k1cad",
      "args": ["mcp"]
    }
  }
}
```

If installed only in a particular virtual environment, use that environment's Python executable with `args: ["-m", "k1cad.cli", "mcp"]`.

### Tools (all 11 non-transport CLI document jobs)

| CLI job | MCP tool |
|---|---|
| `describe` | `k1cad_describe` |
| `schema` | `k1cad_schema` |
| `validate` | `k1cad_validate` |
| `build` | `k1cad_build` |
| `info` | `k1cad_info` |
| `views` | `k1cad_views` |
| `batch` | `k1cad_batch` |
| `inspect` | `k1cad_inspect` |
| `import-dxf` | `k1cad_import_dxf` |
| `import-step` | `k1cad_import_step` |
| `step` | `k1cad_step` |

Tests derive the CLI job set from the CLI parser and require it to equal `CLI_TO_MCP` and the MCP tool table. `mcp` itself is the transport and `skill` is a local packaging utility, so neither is an MCP modeling tool.

Document-based tools accept inline `document` or a `path` to a document file. `k1cad_batch` takes `template` and `table` file paths plus optional `out_dir`, `limit` and `jobs`. `out_dir` is optional for `k1cad_step` and other builders. Malformed JSON-RPC shapes receive JSON-RPC errors without terminating the stdio loop.

> **Local file access:** like other local stdio MCP servers, file tools read/write on the machine running the server. Run them in a controlled workspace and never expose untrusted multi-user documents without an external sandbox, path policy, quotas and timeouts.

## Batches, patterns, views and inspection

Interference between parts is decided by triangle tests, not by boxes: a pin
inside a clearance hole is no longer a clash, and a pair budget falls back to
the box answer with `"method": "mixed"` rather than pretending. `tools/audit.py`
measures the project's own weak spots (crashes on bad input, contract drift,
open meshes) and `docs/AUDIT.md` records what is fixed and what is not.

```bash
k1cad batch examples/batch/block.tpl.json examples/batch/sizes.csv -o out/batch --jobs 2
k1cad views examples/bracket.solid.json -o out/views
k1cad inspect examples/bracket.solid.json -o out/inspect
k1cad import-dxf old.dxf -o old.draft.json --build
k1cad import-step model.step --mesh out/model.stl
```

Batch placeholders such as `{{length}}` are substituted into template text; numeric placeholders must not be quoted. A `name` column names variants (safe directory names are used for storage). `--jobs 0` uses all CPU cores via separate processes.

`inspect` reports **approximate mesh indicators**: `2V/S` is labelled equivalent thickness and is not local wall thickness, and minimum triangle edges are not manufacturing feature sizes. Interference is bounding-box based. Do not use this report alone as a printability or machinability certificate.

## Geometry and format boundaries (read before commercial use)

- **No general B-rep kernel.** Mesh `union` only merges triangle meshes and can retain overlapping shells. `boolean` performs BSP-tree mesh CSG, but results remain polyhedral.
- **STEP is partial.** `k1cad step` writes analytic cylinders/cones (and pure translation without non-default scale); non-default `scale` falls back to the polyhedral path. Booleans, extrusions and other shapes use planar facets. `build --formats ...step` uses the standard polyhedral builder path. `import-step` reads the documented subset first; it is not a general AP214/AP242 reader. No IGES, Parasolid or NURBS support.
- **Independent CAD-kernel validation is not yet part of CI.** Structural and internal round-trip tests are not proof that SolidWorks, FreeCAD or OpenCascade accepts every file. Before a commercial release, add OpenCascade `BRepCheck_Analyzer` checks and import tests in your customers' actual CAD packages, including STEP generated by external tools.
- **DXF is R12 ASCII.** `dim` output is line and text geometry rather than native `DIMENSION` entities; `insert` expands block geometry rather than writing native `BLOCK`/`INSERT` objects. Non-ASCII text is replaced in ASCII DXF and now produces `DRAFT.NON_ASCII_TEXT`, making `delivery_ready` false; SVG retains Unicode text. `import-dxf` warns on unsupported entities rather than pretending they were preserved.
- **ECAD is connectivity-first.** Netlist, BOM and drawing are derived from one source so they agree with each other, but declared `part`/`pins` are not checked against manufacturer datasheets. There is no full symbol library, ERC, electrical rating or protection coordination engine.

## Tests and CI

Run stdlib-only unit tests:

```bash
python -m unittest discover -s tests -v
```

For the full external-schema contract tests:

```bash
python -m pip install "jsonschema==4.26.0"
python -m unittest discover -s tests -v
```

GitHub Actions runs on `ubuntu-24.04` with Python 3.11, 3.12 and 3.13. It also checks standard-library-only package imports, runs external `jsonschema` contracts, builds the wheel, checks wheel namespaces and packaged Skill, and installs the wheel into a fresh venv to run CLI and Skill installation outside the source tree.

## License and migration

MIT. See [LICENSE](LICENSE). For changes from the old `agentcad` package/CLI and `0.12.x`, see [MIGRATION-0.13.md](MIGRATION-0.13.md).
