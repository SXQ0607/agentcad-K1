# Migration to K1CAD 0.13 (local patch)

This document describes changes in the local repair branch. Nothing in this patch publishes a package, creates a Git tag or changes the remote repository settings.

## Identity changes

| Item | 0.12.x | This patch |
|---|---|---|
| Python import package | `agentcad` | `k1cad` |
| PyPI distribution name | `agentcad-ai` (unpublished) | `k1cad` (unpublished in this patch) |
| CLI command | `agentcad` | `k1cad` |
| Python module CLI | `python -m agentcad.cli` | `python -m k1cad.cli` |
| MCP `serverInfo.name` | `agentcad` | `k1cad` |
| MCP tool prefix | `agentcad_*` | `k1cad_*` |
| Agent Skill name and directory | `agentcad` | `k1cad` |
| Document `schema` value | `agentcad/1` | **`agentcad/1` (unchanged intentionally)** |
| Minimum Python | 3.9 in metadata | **3.11+** |

PyPI's existing `agentcad` belongs to another project and uses the same `agentcad/` import directory and `agentcad` console script. Renaming only the PyPI distribution to `agentcad-ai` did not prevent file collisions. This patch moves all software namespaces to `k1cad` (`schema: "agentcad/1"` is a document format identifier, not an importable Python namespace).

Before publishing, verify the chosen name on PyPI and with a trademark search in your target jurisdictions. The repository owner may optionally rename the GitHub repository to `k1cad`; the README's `git clone ... k1cad` command explicitly selects a local directory and works either way.

## CLI changes for scripts

Replace:

```bash
agentcad validate input.json
python -m agentcad.cli build input.json -o out
```

with:

```bash
k1cad validate input.json
python -m k1cad.cli build input.json -o out
```

New options and result fields:

- `k1cad validate FILE --strict` and `k1cad build FILE --strict` reject all unknown object fields.
- `k1cad schema --strict` rejects unknown object properties.
- `Report.to_dict()` now includes `delivery_ready`, defined as `ok and not warnings`.
- Default output directories derive from `safe_name(doc.name)` rather than raw `doc.name`.
- `k1cad skill --dir DIR [--force]` installs the wheel-bundled `SKILL.md` without overwriting different content by accident.

## MCP changes

Tool names changed from `agentcad_*` to `k1cad_*`. Newly exposed tools are `k1cad_schema`, `k1cad_batch` and `k1cad_import_dxf`, giving 11 tools for the 11 non-transport CLI document jobs. `k1cad_step` now works when `out_dir` is omitted.

`initialize` always responds with the server's supported protocol version `2025-06-18` instead of echoing an arbitrary client string. Invalid JSON-RPC `params` or `arguments` types return JSON-RPC errors rather than escaping `handle()`.

## Behaviour changes to expect

- Non-strict documents still only warn on unknown fields, but **all** unknown fields now warn (not just those close to a known field).
- `delivery_ready` is false whenever warnings exist. For example, non-ASCII labels in DXF R12 now emit `DRAFT.NON_ASCII_TEXT`, and a misspelt field emits `OBJ.FIELD_UNKNOWN`.
- A transformed cylinder/cone with non-default `scale` falls back to the polyhedral STEP path instead of silently exporting an unscaled analytic primitive.
- Official `assembly.solid.json` no longer contains the unused `center` key on `cylinder`; dimension `angle/radius/start/end` fields are now declared in `SPECS`.

## Before merging or publishing

1. Apply this patch and run `python -m unittest discover -s tests -v` with Python 3.11+.
2. Install `jsonschema==4.26.0` and rerun the tests so the external schema suite executes instead of being skipped.
3. Confirm the wheel installs into an isolated environment without an existing `agentcad` package and runs `k1cad` outside the source directory.
4. Optionally rename the GitHub repository and update `pyproject.toml` `project.urls.Homepage` and both README clone URLs if you do so.
5. Publish a GitHub Release and a PyPI package only after CI is green on the exact release commit. Publish `k1cad` first only if it remains available; never upload over another project's namespace.
6. For customer manufacturing claims, add OpenCascade `BRepCheck_Analyzer` and real downstream CAD import tests to CI.
