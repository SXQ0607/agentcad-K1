#!/usr/bin/env python3
"""Micro-benchmark for the hot paths of the kernel.

Four timed stages, each with the same input on every run:

    triangulate   a rectangular plate with a grid of circular holes
    extrude       the same profile turned into a solid
    brep          coplanar merge + T-vertex stitching of that mesh
    boolean       the plate minus every hole as a cylinder tool
    step          the b-rep written as AP214

Every stage prints milliseconds plus the size it had to chew through, so a
speed claim can be read against the work actually done. Nothing here is
imported by the package; it is a measuring stick, not a feature.
"""

import argparse
import json
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentcad import brep, csg, geom
from agentcad.exporters import step as step_writer


def plate(nx, ny, sx=200.0, sy=120.0, radius=4.0, sectors=24):
    outer = [(0.0, 0.0), (sx, 0.0), (sx, sy), (0.0, sy)]
    holes = []
    for i in range(nx):
        for j in range(ny):
            cx = sx * (i + 1) / (nx + 1)
            cy = sy * (j + 1) / (ny + 1)
            holes.append([(cx + radius * math.cos(2 * math.pi * k / sectors),
                           cy + radius * math.sin(2 * math.pi * k / sectors))
                          for k in range(sectors)])
    return outer, holes


def timed(fn):
    start = time.perf_counter()
    value = fn()
    return value, (time.perf_counter() - start) * 1000.0


def run(nx, ny, sectors, tools, repeat):
    outer, holes = plate(nx, ny, sectors=sectors)
    report = {"holes": len(holes), "sectors": sectors, "tools": tools, "repeat": repeat,
              "stages": {}}

    def best(name, fn):
        samples = []
        value = None
        for _ in range(repeat):
            value, ms = timed(fn)
            samples.append(ms)
        report["stages"][name] = {"ms": round(min(samples), 2),
                                  "all_ms": [round(s, 2) for s in samples]}
        return value

    tri = best("triangulate", lambda: geom.triangulate(outer, holes))
    report["stages"]["triangulate"]["points"] = len(tri[0])
    report["stages"]["triangulate"]["triangles"] = len(tri[1])
    report["stages"]["triangulate"]["complete"] = tri[3]

    mesh = best("extrude", lambda: geom.extrude(outer, holes, 10.0)[0])
    report["stages"]["extrude"]["vertices"] = len(mesh.verts)
    report["stages"]["extrude"]["triangles"] = len(mesh.tris)

    face = best("brep", lambda: brep.Brep.from_mesh(mesh))
    stats = face.stats()
    report["stages"]["brep"].update({"faces": stats["faces"], "edges": stats["edges"],
                                     "open_rings": stats["open_rings"]})

    def cut():
        solid = geom.extrude(outer, holes, 10.0)[0]
        drills = []
        for i in range(nx):
            for j in range(ny):
                cx = 200.0 * (i + 1) / (nx + 1)
                cy = 120.0 * (j + 1) / (ny + 1)
                drills.append(geom.cylinder(4.0, 12.0, sectors,
                                            z0=-1.0).transform(
                    geom.mat_translate(cx, cy, 0.0)))
        return csg.boolean([solid] + drills[:tools], "subtract")

    cut_mesh = best("boolean", cut)
    report["stages"]["boolean"].update({
        "vertices": len(cut_mesh.verts), "triangles": len(cut_mesh.tris),
        "volume": round(cut_mesh.signed_volume(), 3)})

    def write():
        out = os.path.join(tempfile.gettempdir(), "agentcad-bench-%d.step" % os.getpid())
        info = step_writer.write_step(out, face, name="bench", version="bench")
        size = os.path.getsize(out)
        os.remove(out)
        return info, size

    info, size = best("step", write)
    report["stages"]["step"].update({"faces": info["faces"], "entities": info["entities"],
                                     "bytes": size})

    total = sum(stage["ms"] for stage in report["stages"].values())
    report["total_ms"] = round(total, 2)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--nx", type=int, default=3)
    parser.add_argument("--ny", type=int, default=2)
    parser.add_argument("--sectors", type=int, default=24)
    parser.add_argument("--tools", type=int, default=6)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = run(args.nx, args.ny, args.sectors, args.tools, args.repeat)
    print(json.dumps(report, indent=2 if args.json else None, sort_keys=True))


if __name__ == "__main__":
    main()
