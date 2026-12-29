"""Design-intent checks: is the built part the size the document asked for?

A document may carry an optional ``spec`` block next to ``objects``:

    "spec": {"bbox": [120, 60, 24], "bbox_tol": 0.5,
             "volume": 237018.4, "volume_tol": 5,
             "min_thickness": 2.0}

Every key is optional and every number is in the document's own units. The check
runs on the first solid the build produced, after the files are written: a
mismatch is a design failure, not a build failure, so the report still lists the
files while ``ok`` turns false and ``delivery_ready`` with it.

What this proves and what it does not: it proves the part matches the numbers
written down in the same document. It cannot prove those numbers were the right
ones, and it is not a substitute for a geometry kernel audit.
"""

from __future__ import annotations

DEFAULT_BBOX_TOL = 0.5
DEFAULT_VOLUME_TOL_RATIO = 1e-4


def _mesh(report):
    for part in report.stats.get("parts") or []:
        mesh = part.get("mesh") if isinstance(part, dict) else None
        if isinstance(mesh, dict) and "bbox" in mesh:
            return mesh
    return None


def _number(spec, key, fallback):
    value = spec.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else fallback


def check(document, report):
    """Compare the build result with document["spec"]. Returns the result or None."""
    spec = document.raw.get("spec")
    if not isinstance(spec, dict) or not spec:
        return None
    if document.kind != "solid":
        report.warn("SPEC.UNSUPPORTED", "spec is only checked on solid documents",
                    hint="remove spec, or put it on a solid document")
        return None
    mesh = _mesh(report)
    if mesh is None:
        report.warn("SPEC.NO_GEOMETRY", "spec is set but the build produced no solid",
                    hint="fix the build errors first; the spec could not be checked")
        return None

    scale = document.scale()
    result = {"checked": [], "failed": [], "actual": {}}
    if not any(key in spec for key in ("bbox", "volume", "min_thickness")):
        report.warn("SPEC.EMPTY", "spec has none of bbox, volume or min_thickness",
                    hint="add at least one expected value, or remove spec")
        return None

    lo = mesh["bbox"]["min"]
    hi = mesh["bbox"]["max"]
    actual_bbox = [round(hi[i] - lo[i], 6) for i in range(3)]
    result["actual"]["bbox"] = [round(v / scale, 4) for v in actual_bbox]

    expected = spec.get("bbox")
    if isinstance(expected, list) and len(expected) == 3:
        tol = _number(spec, "bbox_tol", DEFAULT_BBOX_TOL) * scale
        want = [float(v) * scale for v in expected]
        bad = [i for i in range(3) if abs(actual_bbox[i] - want[i]) > tol + 1e-9]
        result["checked"].append("bbox")
        if bad:
            result["failed"].append("bbox")
            report.error(
                "SPEC.BBOX_MISMATCH",
                "bounding box is %s, spec says %s (tolerance %g %s)" % (
                    [round(v / scale, 3) for v in actual_bbox],
                    [round(v, 3) for v in expected], tol / scale, document.units),
                hint="change the geometry, or change the spec",
                data={"actual": result["actual"]["bbox"], "expected": expected,
                      "axes": bad, "tol": tol / scale})

    expected = spec.get("volume")
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        fallback = max(1e-3, abs(float(expected)) * DEFAULT_VOLUME_TOL_RATIO)
        tol = _number(spec, "volume_tol", fallback) * (scale ** 3)
        actual = float(mesh.get("volume") or 0.0)
        want = float(expected) * (scale ** 3)
        result["checked"].append("volume")
        result["actual"]["volume"] = round(actual / (scale ** 3), 4)
        if abs(actual - want) > tol + 1e-9:
            result["failed"].append("volume")
            report.error(
                "SPEC.VOLUME_MISMATCH",
                "volume is %s, spec says %s (tolerance %g %s^3)" % (
                    round(actual / (scale ** 3), 3), round(float(expected), 3),
                    tol / (scale ** 3), document.units),
                hint="change the geometry, or change the spec",
                data={"actual": result["actual"]["volume"], "expected": float(expected),
                      "tol": tol / (scale ** 3)})

    expected = spec.get("min_thickness")
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        volume = float(mesh.get("volume") or 0.0)
        area = float(mesh.get("surface_area") or 0.0)
        equivalent = (2.0 * volume / area) if area > 0.0 else 0.0
        result["checked"].append("min_thickness")
        result["actual"]["min_thickness"] = round(equivalent / scale, 4)
        if equivalent < float(expected) * scale:
            result["failed"].append("min_thickness")
            report.error(
                "SPEC.THIN_WALL",
                "equivalent wall thickness is %g %s, spec asks for %g %s" % (
                    equivalent / scale, document.units, float(expected), document.units),
                hint="thicken the part, or lower min_thickness",
                data={"actual": result["actual"]["min_thickness"], "expected": float(expected)})

    result["ok"] = not result["failed"]
    report.stats["spec"] = result
    return result
