"""DXF R12 (AC1009) writer.

R12 is the most widely accepted ASCII DXF dialect: AutoCAD, LibreCAD, QCAD,
Fusion, SolidWorks and every CAM package open it without a translator. Each
entity carries its layer name, so a human can still open the result and see a
proper drawing with layers.
"""

from __future__ import annotations

DXF_UNITS_MM = 4

TRUE_COLOR = {
    "black": 0, "red": 1, "yellow": 2, "green": 3, "cyan": 4, "blue": 5,
    "magenta": 6, "white": 7, "gray": 8, "lightgray": 9,
}


def _g(fh, code, value):
    if isinstance(value, float):
        value = "%.6f" % value
    fh.write("%3d\n%s\n" % (code, value))


def _color(name):
    if isinstance(name, int):
        return name
    key = str(name or "white").lower().replace("#", "")
    if key in TRUE_COLOR:
        return TRUE_COLOR[key]
    palette = {"#ffffff": 7, "#000000": 0, "#ff0000": 1, "#00ff00": 3, "#0000ff": 5}
    return palette.get("#" + key, 7)


def write_dxf(path, entities, layers, extents):
    """Write entities and layer table to an ASCII DXF R12 file.

    entities: list of dicts with type LINE / CIRCLE / ARC / TEXT / POLYLINE.
    layers:   list of {id, name, color}.
    extents:  (xmin, ymin, xmax, ymax).
    """
    xmin, ymin, xmax, ymax = extents
    with open(path, "w", encoding="ascii", errors="replace", newline="\n") as fh:
        # -- header --------------------------------------------------------
        _g(fh, 0, "SECTION")
        _g(fh, 2, "HEADER")
        _g(fh, 9, "$ACADVER")
        _g(fh, 1, "AC1009")
        _g(fh, 9, "$INSUNITS")
        _g(fh, 70, DXF_UNITS_MM)
        _g(fh, 9, "$EXTMIN")
        _g(fh, 10, float(xmin))
        _g(fh, 20, float(ymin))
        _g(fh, 30, 0.0)
        _g(fh, 9, "$EXTMAX")
        _g(fh, 10, float(xmax))
        _g(fh, 20, float(ymax))
        _g(fh, 30, 0.0)
        _g(fh, 0, "ENDSEC")

        # -- tables --------------------------------------------------------
        _g(fh, 0, "SECTION")
        _g(fh, 2, "TABLES")

        _g(fh, 0, "TABLE")
        _g(fh, 2, "LTYPE")
        _g(fh, 70, 1)
        _g(fh, 0, "LTYPE")
        _g(fh, 2, "CONTINUOUS")
        _g(fh, 70, 0)
        _g(fh, 3, "Solid line")
        _g(fh, 72, 65)
        _g(fh, 73, 0)
        _g(fh, 40, 0.0)
        _g(fh, 0, "ENDTAB")

        _g(fh, 0, "TABLE")
        _g(fh, 2, "LAYER")
        _g(fh, 70, len(layers) or 1)
        if not layers:
            layers = [{"id": "0", "name": "0", "color": "white"}]
        for layer in layers:
            _g(fh, 0, "LAYER")
            _g(fh, 2, layer.get("name") or layer.get("id") or "0")
            _g(fh, 70, 0)
            _g(fh, 62, _color(layer.get("color", "white")))
            _g(fh, 6, "CONTINUOUS")
        _g(fh, 0, "ENDTAB")

        _g(fh, 0, "ENDSEC")

        # -- entities ------------------------------------------------------
        _g(fh, 0, "SECTION")
        _g(fh, 2, "ENTITIES")
        for ent in entities:
            kind = ent.get("type")
            layer = ent.get("layer") or "0"
            if kind == "LINE":
                a, b = ent["a"], ent["b"]
                _g(fh, 0, "LINE")
                _g(fh, 8, layer)
                _g(fh, 10, float(a[0])); _g(fh, 20, float(a[1])); _g(fh, 30, 0.0)
                _g(fh, 11, float(b[0])); _g(fh, 21, float(b[1])); _g(fh, 31, 0.0)
            elif kind == "CIRCLE":
                c, r = ent["c"], ent["r"]
                _g(fh, 0, "CIRCLE")
                _g(fh, 8, layer)
                _g(fh, 10, float(c[0])); _g(fh, 20, float(c[1])); _g(fh, 30, 0.0)
                _g(fh, 40, float(r))
            elif kind == "ARC":
                c, r = ent["c"], ent["r"]
                _g(fh, 0, "ARC")
                _g(fh, 8, layer)
                _g(fh, 10, float(c[0])); _g(fh, 20, float(c[1])); _g(fh, 30, 0.0)
                _g(fh, 40, float(r))
                _g(fh, 50, float(ent.get("start", 0.0)))
                _g(fh, 51, float(ent.get("end", 360.0)))
            elif kind == "TEXT":
                at = ent["at"]
                _g(fh, 0, "TEXT")
                _g(fh, 8, layer)
                _g(fh, 10, float(at[0])); _g(fh, 20, float(at[1])); _g(fh, 30, 0.0)
                _g(fh, 40, float(ent.get("height", 2.5)))
                _g(fh, 1, ent.get("text", ""))
                if ent.get("rotation"):
                    _g(fh, 50, float(ent["rotation"]))
            elif kind == "POLYLINE":
                pts = ent.get("points") or []
                _g(fh, 0, "POLYLINE")
                _g(fh, 8, layer)
                _g(fh, 66, 1)
                _g(fh, 10, 0.0); _g(fh, 20, 0.0); _g(fh, 30, 0.0)
                _g(fh, 70, 1 if ent.get("closed") else 0)
                for pt in pts:
                    _g(fh, 0, "VERTEX")
                    _g(fh, 8, layer)
                    _g(fh, 10, float(pt[0])); _g(fh, 20, float(pt[1])); _g(fh, 30, 0.0)
                _g(fh, 0, "SEQEND")
                _g(fh, 8, layer)
        _g(fh, 0, "ENDSEC")
        _g(fh, 0, "EOF")
    return len(entities)
