# STEP export and import: current scope and verification

This document describes the code in the local K1CAD 0.13 repair branch.

## Export paths

There are two routes that both write AP214 text files, but they do **not** choose geometry identically:

1. **`k1cad step FILE` / MCP `k1cad_step`** calls `steper.build`:
   - `surface="auto"` (default): cylinder and cone primitives, and `transform` wrappers containing only pure translation with no non-default `scale`/rotation/mirror, are written with analytic `CYLINDRICAL_SURFACE` or `CONICAL_SURFACE` plus plane caps and `CIRCLE`/`LINE` edges.
   - Non-default `scale` is **not** supported by the analytic primitive path and falls back to polyhedral STEP. This is deliberate: the polyhedral mesh already contains the scaled geometry, whereas ignoring `scale` would write an incorrectly sized exact-looking primitive.
   - Other roots and `--surface faceted` use the planar-facet writer.
   - `surface="analytic"` is accepted for interface compatibility; roots that cannot use an analytic primitive still fall back to polyhedral and report `parts[i].surface: "polyhedral"`. Read that field before making claims.
   - A non-default `scale` on a cylinder (`scale: [2,2,2]` for example) therefore exports a correctly scaled polyhedral STEP, not an unscaled analytic STEP.
2. **`k1cad build --formats ...step`** calls the regular `solid.build` exporter, which uses `Brep.from_mesh` and the planar-facet writer for roots. Use `k1cad step` when you want automatic analytic primitives.

Both paths report STEP files in `report.files` and `check_step` runs in `steper.build` to check file structure.

## Planar-facet writer

`Brep.from_mesh` / `Brep.from_solid` merges coplanar triangles, welds vertices on a small coordinate grid and subdivides boundary edges to stitch T-vertices before chaining loops. The STEP writer then emits `CLOSED_SHELL`, `MANIFOLD_SOLID_BREP` and `ADVANCED_FACE` entities with `PLANE` surfaces for faceted geometry.

Consequences:

- A 48-segment cylinder that is not on the analytic path has 48 planar side faces; it is not an exact cylinder surface.
- A `boolean` result is polyhedral. Holes cut by a faceted boolean tool remain faceted in STEP.
- A topological mesh `watertight` check is different from a downstream kernel's solid validity check.

## Assembly export

`k1cad step FILE --assembly` (MCP `k1cad_step` with `"assembly": true`) writes every root
into **one** `.step` instead of one file per part:

- one `PRODUCT` / `PRODUCT_DEFINITION` / `ADVANCED_BREP_SHAPE_REPRESENTATION` per part,
  named after the object id, so a reader shows a tree with names;
- one assembly `PRODUCT` plus a `SHAPE_REPRESENTATION`;
- one `NEXT_ASSEMBLY_USAGE_OCCURRENCE` per part, from the assembly definition to the
  part definition;
- one `CONTEXT_DEPENDENT_SHAPE_REPRESENTATION` per part, holding
  `REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION` and
  `ITEM_DEFINED_TRANSFORMATION`.

Boundaries - read these before claiming more than a named tree:

- geometry is written in world coordinates and every placement is the identity, so the
  file records names and usage, **not** per-part transforms. Real transforms are the
  next step.
- every part is faceted. `--surface analytic` applies to single-part export only; an
  assembly reports `STEP.ASSEMBLY_FACETED`.
- a single root with `--assembly` still writes one part file; a tree of one is noise.
- the edge and point caches are keyed by coordinates, not by vertex indices, because an
  assembly switches the active b-rep between parts. `ORIENTED_EDGE` orientation comes
  from the direction the curve was written in, not from index order.
- `check_step` now counts `NEXT_ASSEMBLY_USAGE_OCCURRENCE` and
  `CONTEXT_DEPENDENT_SHAPE_REPRESENTATION`, so a missing tree is visible. It still
  proves structure only; the release gate below is unchanged.
- `import-step` reads the first `MANIFOLD_SOLID_BREP`. It does not rebuild the tree.

## STEP import and triangulation

`import-step` (`step_import.py`) is a bounded reader for the documented AP214 subset used by this project first, not a general industrial STEP importer. It supports the entities listed in `agentcad/step_import.py` and CLI/MCP output `problems`.

- `to_document` only reconstructs a primitive when it is unambiguous (currently the supported single cylinder/cone cases). It returns `None` for general faceted shapes instead of inventing a primitive.
- `import-step --mesh` triangulates what the reader parsed into STL. Check the reported `mesh.watertight` and `problems` before using it downstream.

## What verification currently proves

Current unit tests check:

- internal entity references, headers and closed-manifold metadata from the project's own checker (`check_step`),
- selected round-trips written by this project and read back by this project,
- volumes and bounding behaviour for selected primitives and regression cases,
- the non-default `scale` regression to ensure geometry is not silently unscaled.

## What it does not prove

`check_step` checks structure and references; it is **not** a solid-kernel validity proof. As of this patch:

- OpenCascade (`OCP` / `cadquery-ocp`) `BRepCheck_Analyzer` and `STEPControl_Reader` acceptance are **not** in CI.
- FreeCAD and commercial CAD importers are **not** in CI.
- Round-trip of arbitrary STEP files produced by external tools is not fully covered.

## Required release gate for manufacturing claims

Before describing K1CAD STEP as manufacturing-interchange-ready, add an optional CI job with `cadquery-ocp` (without its unrelated visualization stack where packaging permits) that:

1. Imports every exported `.step` with `STEPControl_Reader`.
2. Runs `BRepCheck_Analyzer` on resulting shapes and requires valid solids where solids are intended.
3. Compares volume, bounding box, face count and analytic surface types against expected values within explicit tolerances.
4. Tests `import-step` on STEP fixtures produced by OpenCascade/FreeCAD — not only files from `write_step` — and records unsupported entity types honestly.
5. Runs import checks in the customer's target CAD software (for example FreeCAD, SolidWorks, Creo, NX or Onshape as relevant) on a representative acceptance corpus.

Do not mark that gate complete merely because `check_step` returns `ok: true`.
