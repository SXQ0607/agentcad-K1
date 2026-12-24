"""ecad domain: electrical schematics, netlists and BOMs.

An Eplan project is a database behind a GUI. Here the same information is a
flat list of devices, pins and wires; connectivity is derived by union-find
instead of being clicked into place, so a netlist can never disagree with the
drawing - they are generated from the same source.
"""

from __future__ import annotations

import os

from ..build_util import register_file, safe_name
from ..exporters.svg import SvgCanvas
from ..exporters.tables import write_csv, write_json

DEFAULT_SIZE = (26.0, 32.0)
STUB = 6.0


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def _pins(report, obj, oid):
    pins = obj.get("pins")
    if not isinstance(pins, list) or not pins:
        report.error("OBJ.FIELD_TYPE", "%s.pins must be a non-empty list" % oid,
                     obj=oid, field="pins")
        return None
    out = []
    for i, pin in enumerate(pins):
        if isinstance(pin, str):
            out.append({"id": pin, "name": pin, "side": "left"})
        elif isinstance(pin, dict) and pin.get("id"):
            out.append({
                "id": str(pin["id"]),
                "name": str(pin.get("name", pin["id"])),
                "side": "right" if pin.get("side") == "right" else "left",
            })
        else:
            report.error("OBJ.FIELD_TYPE", "%s.pins[%i] needs an id" % (oid, i),
                         obj=oid, field="pins")
            return None
    ids = [p["id"] for p in out]
    if len(set(ids)) != len(ids):
        report.error("OBJ.ID_DUPLICATE", "%s has duplicate pin ids" % oid,
                     obj=oid, field="pins")
        return None
    return out


def _place(report, obj, oid):
    place = obj.get("place", [0.0, 0.0])
    if not isinstance(place, (list, tuple)) or len(place) != 2:
        report.error("OBJ.FIELD_TYPE", "%s.place must be [x, y]" % oid, obj=oid, field="place")
        return [0.0, 0.0]
    return [float(place[0]), float(place[1])]


def _size(report, obj, oid):
    size = obj.get("size", list(DEFAULT_SIZE))
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        report.error("OBJ.FIELD_TYPE", "%s.size must be [w, h]" % oid, obj=oid, field="size")
        return list(DEFAULT_SIZE)
    return [float(size[0]), float(size[1])]


def _split_endpoint(text):
    """'U1.1' -> ('U1', '1'); 'U1.A1' -> ('U1', 'A1')."""
    if not isinstance(text, str) or "." not in text:
        return None
    dev, _, pin = text.partition(".")
    if not dev or not pin:
        return None
    return dev, pin


def validate(doc):
    rep = doc.report
    devices = {}
    for obj in doc.objects:
        oid = obj.get("id")
        t = obj.get("type")
        if t in ("device", "terminal"):
            part = obj.get("part")
            if not part or not isinstance(part, str):
                rep.error("ECAD.PART_MISSING", "%s needs a part number" % oid, obj=oid, field="part")
            pins = _pins(rep, obj, oid)
            _place(rep, obj, oid)
            _size(rep, obj, oid)
            if pins is not None:
                devices[oid] = {p["id"]: p for p in pins}
        elif t == "note":
            if not obj.get("text"):
                rep.error("DRAFT.TEXT_EMPTY", "%s.text must not be empty" % oid, obj=oid, field="text")
        elif t == "wire":
            a = _split_endpoint(obj.get("from"))
            b = _split_endpoint(obj.get("to"))
            if a is None or b is None:
                rep.error("OBJ.FIELD_TYPE",
                          "%s needs from and to as deviceId.pinId" % oid,
                          obj=oid, field="from", hint='example: "U1.1"')
                continue
            if a == b:
                rep.error("ECAD.WIRE_SELF", "%s connects a pin to itself" % oid, obj=oid)
                continue
            for label, ep in (("from", a), ("to", b)):
                if ep[0] not in devices:
                    rep.error("ECAD.PIN_UNKNOWN",
                              "%s.%s names unknown device %r" % (oid, label, ep[0]),
                              obj=oid, field=label,
                              hint="known devices: %s" % (", ".join(sorted(devices)) or "none"))
                elif ep[1] not in devices[ep[0]]:
                    rep.error("ECAD.PIN_UNKNOWN",
                              "%s.%s names unknown pin %r on %s" % (oid, label, ep[1], ep[0]),
                              obj=oid, field=label,
                              hint="available pins: %s" % ", ".join(sorted(devices[ep[0]])))

    seen = {}
    for obj in doc.objects:
        if obj.get("type") != "wire":
            continue
        key = tuple(sorted([obj.get("from", ""), obj.get("to", "")]))
        if key in seen:
            rep.error("ECAD.WIRE_DUPLICATE",
                      "%s duplicates the connection made by %s" % (obj.get("id"), seen[key]),
                      obj=obj.get("id"))
        else:
            seen[key] = obj.get("id")

    connected = set()
    for obj in doc.objects:
        if obj.get("type") == "wire":
            connected.add(obj.get("from"))
            connected.add(obj.get("to"))
    for oid, pins in devices.items():
        floating = [p for p in pins if (oid + "." + p) not in connected]
        if floating:
            rep.warn("ECAD.PIN_FLOATING",
                     "%s has %i unconnected pin(s): %s" % (oid, len(floating), ", ".join(floating)),
                     obj=oid)

    _nets, conflicts = netlist(doc)
    for conflict in conflicts:
        rep.error("ECAD.PIN_SHORTED",
                  "nets %s are joined through pins %s" % (
                      ", ".join(conflict["nets"]), ", ".join(conflict["pins"])),
                  hint="two different explicit net names must not share a pin")
    return rep


# ---------------------------------------------------------------------------
# connectivity
# ---------------------------------------------------------------------------

class _UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra
        return ra


def netlist(doc):
    """Return (nets, conflicts). Nets are derived, never stored."""
    uf = _UnionFind()
    names = {}
    for obj in doc.objects:
        if obj.get("type") != "wire":
            continue
        a, b = obj.get("from"), obj.get("to")
        if _split_endpoint(a) and _split_endpoint(b):
            uf.union(a, b)
        net = obj.get("net")
        if net:
            names.setdefault(net, []).append((a, b))

    conflicts = []
    # every pin carrying the same explicit net name is the same net
    for net, pairs in names.items():
        first = pairs[0][0]
        for pair in pairs:
            for pin in pair:
                uf.union(first, pin)

    groups = {}
    for obj in doc.objects:
        if obj.get("type") not in ("device", "terminal"):
            continue
        for pin in obj.get("pins") or []:
            pid = pin if isinstance(pin, str) else (pin.get("id") if isinstance(pin, dict) else None)
            if pid:
                uf.find(obj.get("id") + "." + str(pid))

    for pin_ref in list(uf.parent):
        groups.setdefault(uf.find(pin_ref), []).append(pin_ref)

    net_name = {}
    for net, pairs in names.items():
        net_name.setdefault(uf.find(pairs[0][0]), set()).add(net)

    nets = []
    counter = 0
    for root, members in groups.items():
        labels = net_name.get(root, set())
        if len(labels) > 1:
            conflicts.append({
                "pins": sorted(members),
                "nets": sorted(labels),
            })
        if labels:
            name = sorted(labels)[0]
        else:
            counter += 1
            name = "N%i" % counter
        nets.append({"name": name, "pins": sorted(members)})
    nets.sort(key=lambda n: n["name"])
    return nets, conflicts


# ---------------------------------------------------------------------------
# drawing
# ---------------------------------------------------------------------------

def _pin_positions(dev, place, size):
    x, y = place
    w, h = size
    pins = []
    for pin in dev.get("pins") or []:
        if isinstance(pin, str):
            pins.append({"id": pin, "name": pin, "side": "left"})
        else:
            pins.append({"id": str(pin.get("id")), "name": str(pin.get("name", pin.get("id"))),
                         "side": "right" if pin.get("side") == "right" else "left"})
    pos = {}
    for side, px in (("left", x), ("right", x + w)):
        group = [p for p in pins if p["side"] == side]
        n = len(group)
        for i, pin in enumerate(group):
            pos[pin["id"]] = (px, y + h * (i + 1.0) / (n + 1.0))
    return pos


def _wire_points(p1, side1, p2, side2):
    stub = STUB
    a = (p1[0] + (stub if side1 == "right" else -stub), p1[1])
    b = (p2[0] + (stub if side2 == "right" else -stub), p2[1])
    midx = (a[0] + b[0]) / 2.0
    return [p1, a, (midx, a[1]), (midx, b[1]), b, p2]


def build(doc, out_dir, formats=("svg", "netlist", "bom", "connections")):
    rep = validate(doc)
    if not rep.ok:
        return rep
    os.makedirs(out_dir, exist_ok=True)

    devices = [o for o in doc.objects if o.get("type") in ("device", "terminal")]
    layout = {}
    minx = miny = 1e18
    maxx = maxy = -1e18
    for dev in devices:
        oid = dev["id"]
        place = _place(rep, dev, oid)
        size = _size(rep, dev, oid)
        pos = _pin_positions(dev, place, size)
        layout[oid] = {"place": place, "size": size, "pins": pos, "obj": dev}
        minx = min(minx, place[0])
        maxx = max(maxx, place[0] + size[0])
        miny = min(miny, place[1])
        maxy = max(maxy, place[1] + size[1])
    labels = {}
    terminal_i = 0
    for dev in devices:
        label = dev.get("label")
        if not label and dev.get("type") == "terminal":
            terminal_i += 1
            label = "X%d" % terminal_i
        labels[dev["id"]] = label or dev["id"]
    sheet_of = {dev["id"]: str(dev.get("sheet", "") or "") for dev in devices}
    if not devices:
        minx, miny, maxx, maxy = 0.0, 0.0, 120.0, 80.0

    nets, conflicts = netlist(doc)

    net_of_pin = {}
    for net in nets:
        for pin in net["pins"]:
            net_of_pin[pin] = net["name"]

    if "svg" in formats:
        canvas = SvgCanvas(minx - 20.0, miny - 20.0, maxx + 40.0, maxy + 20.0,
                           margin=6.0, scale=4.0, background="#ffffff")
        for dev in devices:
            oid = dev["id"]
            info = layout[oid]
            place, size = info["place"], info["size"]
            canvas.rect(place, size[0], size[1], color="#1b1b1b", width=0.5, fill="#fbfbfb")
            canvas.text((place[0] + 1.5, place[1] + size[1] - 5.0),
                        labels.get(oid, oid), height=3.2, color="#1b1b1b")
            if sheet_of.get(oid):
                canvas.text((place[0] + size[0] - 1.5, place[1] + size[1] - 5.0),
                            "S" + sheet_of[oid], height=2.2, color="#666666", anchor="end")
            canvas.text((place[0] + 1.5, place[1] + 2.0),
                        dev.get("part", ""), height=2.2, color="#555555")
            for pin, pt in info["pins"].items():
                side = "right" if pt[0] > place[0] + size[0] - 1e-6 else "left"
                tip = (pt[0] + (STUB * 0.6 if side == "right" else -STUB * 0.6), pt[1])
                canvas.line(pt, tip, color="#1b1b1b", width=0.5)
                label_x = pt[0] + (2.2 if side == "left" else -2.2)
                canvas.text((label_x, pt[1] + 0.9), pin, height=2.0, color="#333333",
                            anchor="start" if side == "left" else "end")
        for wire_i, obj in enumerate(doc.of_type("wire")):
            a = _split_endpoint(obj.get("from"))
            b = _split_endpoint(obj.get("to"))
            if not a or not b or a[0] not in layout or b[0] not in layout:
                continue
            p1 = layout[a[0]]["pins"].get(a[1])
            p2 = layout[b[0]]["pins"].get(b[1])
            if p1 is None or p2 is None:
                continue
            side1 = "right" if p1[0] > layout[a[0]]["place"][0] else "left"
            side2 = "right" if p2[0] > layout[b[0]]["place"][0] else "left"
            pts = _wire_points(p1, side1, p2, side2)
            canvas.polyline(pts, color="#0b6bcb", width=0.7)
            midx2 = pts[2][0]
            midy = max(pts[2][1], pts[3][1])
            lift = 1.6 + (wire_i % 3) * 1.6
            label = obj.get("net") or net_of_pin.get(obj.get("from"), "")
            f_dev = (obj.get("from") or "").partition(".")[0]
            t_dev = (obj.get("to") or "").partition(".")[0]
            sf, st = sheet_of.get(f_dev, ""), sheet_of.get(t_dev, "")
            cross = sf and st and sf != st
            if cross:
                label = "%s >%s" % (label, st) if label else ">%s" % st
            if label:
                canvas.text((midx2 + 1.0, midy + lift), label, height=2.0,
                            color="#b3261e" if cross else "#0b6bcb")
        for note in doc.of_type("note"):
            place = _place(rep, note, note["id"])
            canvas.text(place, note.get("text"), height=3.0, color="#444444")
        path = os.path.join(out_dir, safe_name(doc.name) + "_schematic.svg")
        canvas.save(path)
        register_file(rep, path, out_dir, "svg")

    if "netlist" in formats:
        path = os.path.join(out_dir, "netlist.json")
        write_json(path, {"name": doc.name, "nets": nets, "conflicts": conflicts})
        register_file(rep, path, out_dir, "json")

    if "bom" in formats:
        rows = []
        parts = {}
        for dev in devices:
            part = dev.get("part", "")
            entry = parts.setdefault(part, {"part": part, "refs": [], "labels": []})
            entry["refs"].append(dev["id"])
            if dev.get("label"):
                entry["labels"].append(dev["label"])
        for part in sorted(parts):
            entry = parts[part]
            rows.append([part, len(entry["refs"]), ";".join(sorted(entry["refs"]))])
        path = os.path.join(out_dir, "bom.csv")
        write_csv(path, ["part", "qty", "references"], rows)
        register_file(rep, path, out_dir, "csv")

    if "connections" in formats:
        rows = []
        for i, obj in enumerate(doc.of_type("wire")):
            tag = obj.get("tag") or ("W%d" % (i + 1))
            f_dev = (obj.get("from") or "").partition(".")[0]
            t_dev = (obj.get("to") or "").partition(".")[0]
            rows.append([tag, obj.get("id"), obj.get("from"), obj.get("to"),
                         obj.get("net") or net_of_pin.get(obj.get("from"), ""),
                         sheet_of.get(f_dev, ""), sheet_of.get(t_dev, "")])
        path = os.path.join(out_dir, "connections.csv")
        write_csv(path, ["tag", "wire", "from", "to", "net", "from_sheet", "to_sheet"], rows)
        register_file(rep, path, out_dir, "csv")

    rep.stats.update({
        "kind": "ecad",
        "name": doc.name,
        "devices": len(devices),
        "wires": len(doc.of_type("wire")),
        "nets": [{"name": n["name"], "pins": n["pins"]} for n in nets],
        "floating_pins": sum(1 for w in rep.warnings if w["code"] == "ECAD.PIN_FLOATING"),
    })
    return rep
