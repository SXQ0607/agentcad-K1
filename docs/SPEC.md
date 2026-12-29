# Design intent: the `spec` block

A solid document may state the numbers it expects, next to the objects:

```json
"spec": {
  "bbox": [100, 60, 10],
  "bbox_tol": 0.1,
  "volume": 60000,
  "volume_tol": 1,
  "min_thickness": 2
}
```

Every key is optional, and every number is in the document's own `units`.

| Key | Meaning | Default |
| --- | --- | --- |
| `bbox` | expected bounding box size `[x, y, z]` | not checked |
| `bbox_tol` | absolute tolerance on each axis | `0.5` |
| `volume` | expected volume | not checked |
| `volume_tol` | absolute tolerance on the volume | `max(1e-3, 1e-4 * volume)` |
| `min_thickness` | minimum equivalent wall thickness `2V/S` | not checked |

## What happens on a build

```bash
agentcad build examples/spec.solid.json -o out/spec
```

The files are written first, then the check runs on the first solid in the
document. A mismatch does **not** delete the files - it keeps them in `files`,
turns `ok` and `delivery_ready` false, and names the reason:

| Code | What it means |
| --- | --- |
| `SPEC.BBOX_MISMATCH` | the bounding box is outside `bbox_tol` on at least one axis |
| `SPEC.VOLUME_MISMATCH` | the volume is outside `volume_tol` |
| `SPEC.THIN_WALL` | the equivalent thickness `2V/S` is below `min_thickness` |
| `SPEC.EMPTY` | the block has none of the three checkable values |
| `SPEC.UNSUPPORTED` | the block is on a non-solid document |
| `SPEC.NO_GEOMETRY` | the build produced no solid, nothing could be compared |

The result is also recorded under `stats.spec`:

```json
"stats": {"spec": {
  "checked": ["bbox", "volume", "min_thickness"],
  "failed": [],
  "actual": {"bbox": [100.0, 60.0, 10.0], "volume": 60000.0, "min_thickness": 7.8947},
  "ok": true
}}
```

Structure errors are caught before the build: `DOC.SPEC_TYPE` for a wrong JSON
type, `DOC.SPEC_RANGE` for a number that cannot mean anything (negative
tolerance, zero volume), and `DOC.SPEC_UNKNOWN` for a key that is not in the
table above - a warning normally, an error with `--strict`.

## What the check does not prove

It proves the part matches the numbers written in the same document. It cannot
prove those numbers were the right ones, and it is not a geometry kernel audit:
there is still no OpenCascade `BRepCheck_Analyzer` pass behind it. Treat a
passing check as "the drawing agrees with the model", not as "the part is
manufacturable".
