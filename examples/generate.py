"""Regenerate the example documents.

The examples are checked in as plain JSON so they can be read and edited by hand,
but the hole circles are generated here so the coordinates stay exact.

    python examples/generate.py
"""

from __future__ import annotations

import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def circle_poly(cx, cy, r, n=32):
    pts = []
    for i in range(n):
        ang = 2.0 * math.pi * i / n
        pts.append([round(cx + r * math.cos(ang), 4), round(cy + r * math.sin(ang), 4)])
    return pts


def bracket():
    return {
        "schema": "agentcad/1",
        "kind": "solid",
        "name": "bracket",
        "units": "mm",
        "meta": {
            "description": "120 x 60 x 6 mounting bracket with four M6 clearance holes "
                           "and a central boss with a 12 mm bore",
            "material": "6061-T6",
        },
        "objects": [
            {
                "id": "plate",
                "type": "extrude",
                "height": 6,
                "profile": {
                    "outer": [[0, 0], [120, 0], [120, 60], [0, 60]],
                    "holes": [
                        circle_poly(15, 15, 3.2),
                        circle_poly(105, 15, 3.2),
                        circle_poly(105, 45, 3.2),
                        circle_poly(15, 45, 3.2),
                    ],
                },
            },
            {
                "id": "boss",
                "type": "cylinder",
                "radius": 15,
                "height": 18,
                "inner_radius": 6,
                "segments": 64,
            },
            {
                "id": "boss_placed",
                "type": "transform",
                "target": "boss",
                "translate": [60, 30, 6],
            },
            {
                "id": "bracket",
                "type": "union",
                "parts": ["plate", "boss_placed"],
            },
        ],
    }


def flange():
    return {
        "schema": "agentcad/1",
        "kind": "solid",
        "name": "flange",
        "units": "mm",
        "meta": {
            "description": "Turned flange: 120 mm disc, 12 mm thick, with a 40 mm hub",
        },
        "objects": [
            {
                "id": "flange",
                "type": "revolve",
                "segments": 96,
                "profile": [[0, 0], [60, 0], [60, 12], [22, 12], [22, 40], [0, 40]],
            }
        ],
    }


def control_panel():
    def dev(oid, part, label, pins, place, size=(30, 36)):
        return {
            "id": oid,
            "type": "device",
            "part": part,
            "label": label,
            "place": place,
            "size": list(size),
            "pins": pins,
        }

    return {
        "schema": "agentcad/1",
        "kind": "ecad",
        "name": "control-panel",
        "units": "mm",
        "meta": {"description": "24 V control circuit: breaker, start button, relay, contactor"},
        "objects": [
            dev("PS1", "DR-120-24", "PSU 24V", [
                {"id": "V+", "name": "+24V", "side": "right"},
                {"id": "V-", "name": "0V", "side": "right"},
            ], [20, 90], (34, 34)),
            dev("QF1", "NXB-63 C6", "QF1", [
                {"id": "1", "name": "1", "side": "left"},
                {"id": "2", "name": "2", "side": "right"},
            ], [90, 92]),
            dev("SB1", "XB2-BA31", "SB1 START", [
                {"id": "13", "name": "13", "side": "left"},
                {"id": "14", "name": "14", "side": "right"},
            ], [150, 92]),
            dev("KA1", "MY2N-J", "KA1", [
                {"id": "A1", "name": "A1", "side": "left"},
                {"id": "A2", "name": "A2", "side": "right"},
                {"id": "13", "name": "13", "side": "left"},
                {"id": "14", "name": "14", "side": "right"},
            ], [210, 88]),
            dev("KM1", "LC1D09", "KM1", [
                {"id": "A1", "name": "A1", "side": "left"},
                {"id": "A2", "name": "A2", "side": "right"},
            ], [270, 92]),
            {"id": "W1", "type": "wire", "from": "PS1.V+", "to": "QF1.1", "net": "+24V"},
            {"id": "W2", "type": "wire", "from": "QF1.2", "to": "SB1.13", "net": "CTRL"},
            {"id": "W3", "type": "wire", "from": "SB1.14", "to": "KA1.A1", "net": "START"},
            {"id": "W4", "type": "wire", "from": "KA1.A2", "to": "PS1.V-", "net": "0V"},
            {"id": "W5", "type": "wire", "from": "PS1.V+", "to": "KA1.14", "net": "+24V"},
            {"id": "W6", "type": "wire", "from": "KA1.13", "to": "KM1.A1", "net": "KM_COIL"},
            {"id": "W7", "type": "wire", "from": "KM1.A2", "to": "PS1.V-", "net": "0V"},
            {"id": "N1", "type": "note", "text": "24 VDC control circuit", "place": [20, 140]},
        ],
    }


def plate():
    return {
        "schema": "agentcad/1",
        "kind": "draft",
        "name": "plate",
        "units": "mm",
        "meta": {"description": "2D shop drawing for the bracket plate"},
        "layers": [
            {"id": "0", "name": "0", "color": "white"},
            {"id": "outline", "name": "OUTLINE", "color": "black"},
            {"id": "holes", "name": "HOLES", "color": "red"},
            {"id": "dims", "name": "DIMS", "color": "blue"},
        ],
        "objects": [
            {"id": "L1", "type": "polyline", "layer": "outline", "closed": True,
             "points": [[0, 0], [120, 0], [120, 60], [0, 60]]},
            {"id": "C1", "type": "circle", "layer": "holes", "c": [15, 15], "r": 3.2},
            {"id": "C2", "type": "circle", "layer": "holes", "c": [105, 15], "r": 3.2},
            {"id": "C3", "type": "circle", "layer": "holes", "c": [105, 45], "r": 3.2},
            {"id": "C4", "type": "circle", "layer": "holes", "c": [15, 45], "r": 3.2},
            {"id": "D1", "type": "dim", "layer": "dims", "a": [0, 0], "b": [120, 0], "offset": -14},
            {"id": "D2", "type": "dim", "layer": "dims", "a": [0, 0], "b": [0, 60], "offset": -14},
            {"id": "T1", "type": "text", "layer": "outline", "at": [0, 70],
             "text": "PLATE 120x60x6 - 4x M6", "height": 5},
            {"id": "T2", "type": "text", "layer": "dims", "at": [15, -22],
             "text": "4x D6.4 THRU", "height": 3.2},
        ],
    }


def main():
    for name, doc in (("bracket.solid.json", bracket()),
                      ("flange.solid.json", flange()),
                      ("control-panel.ecad.json", control_panel()),
                      ("plate.draft.json", plate())):
        path = os.path.join(HERE, name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(doc, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print("wrote", path)


if __name__ == "__main__":
    main()
