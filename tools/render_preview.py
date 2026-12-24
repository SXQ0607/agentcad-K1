"""Pure-python software renderer for agentcad solids.

Isometric projection, z-buffer rasterisation, two-light flat shading,
silhouette and crease edges, 2x supersampling. No OpenGL, no matplotlib.

    python tools/render_preview.py --doc examples/bracket.solid.json --out preview.png
"""

from __future__ import annotations

import argparse
import math
import os
import struct
import sys
import time
import zlib
from array import array

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agentcad.domains import solid  # noqa: E402
from agentcad.model import load  # noqa: E402

COS30 = math.cos(math.radians(30.0))
SIN30 = 0.5
VIEW = (1.0 / math.sqrt(3.0),) * 3


def normalize(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


L1 = normalize((-0.42, 0.18, 0.89))
L2 = normalize((0.72, -0.58, 0.16))


def project(p):
    x, y, z = p
    return (x - y) * COS30, (x + y) * SIN30 - z, (x + y + z)


def write_png(path, w, h, buf):
    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    stride = w * 3
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += buf[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)


def face_normal(verts, tri):
    a, b, c = verts[tri[0]], verts[tri[1]], verts[tri[2]]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    return normalize((uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx))


def render(mesh, path, width=1000, height=720, base=(0.74, 0.79, 0.85),
           bg=(0.955, 0.965, 0.975)):
    ss = 2
    W, H = width * ss, height * ss
    t0 = time.time()

    verts, tris = mesh.verts, mesh.tris
    proj = [project(v) for v in verts]
    us = [p[0] for p in proj]
    vs = [p[1] for p in proj]
    pad = 0.10 * min(W, H)
    scale = min((W - 2 * pad) / max(max(us) - min(us), 1e-6),
                (H - 2 * pad) / max(max(vs) - min(vs), 1e-6))
    cu = (min(us) + max(us)) / 2.0
    cv = (min(vs) + max(vs)) / 2.0

    sx = [(u - cu) * scale + W / 2.0 for (u, v, d) in proj]
    sy = [H / 2.0 - (v - cv) * scale for (u, v, d) in proj]

    zbuf = array("f", [-1e30]) * (W * H)
    buf = bytearray(W * H * 3)
    for y in range(H):
        f = y / (H - 1)
        rr = int((bg[0] - 0.045 * (1.0 - f)) * 255)
        gg = int((bg[1] - 0.045 * (1.0 - f)) * 255)
        bb = int((bg[2] - 0.040 * (1.0 - f)) * 255)
        start = y * W * 3
        buf[start:start + W * 3] = bytes((rr, gg, bb)) * W

    normals = [face_normal(verts, t) for t in tris]
    facing = [(n[0] * VIEW[0] + n[1] * VIEW[1] + n[2] * VIEW[2] > 0.0) for n in normals]

    for ti, tri in enumerate(tris):
        if not facing[ti]:
            continue
        i0, i1, i2 = tri
        x0, y0, x1, y1, x2, y2 = sx[i0], sy[i0], sx[i1], sy[i1], sx[i2], sy[i2]
        d0, d1, d2 = proj[i0][2], proj[i1][2], proj[i2][2]
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(area) < 1e-9:
            continue
        inv = 1.0 / area
        minx = max(0, int(math.floor(min(x0, x1, x2))))
        maxx = min(W - 1, int(math.ceil(max(x0, x1, x2))))
        miny = max(0, int(math.floor(min(y0, y1, y2))))
        maxy = min(H - 1, int(math.ceil(max(y0, y1, y2))))
        n = normals[ti]
        lam = max(0.0, n[0] * L1[0] + n[1] * L1[1] + n[2] * L1[2])
        rim = max(0.0, n[0] * L2[0] + n[1] * L2[1] + n[2] * L2[2])
        inten = 0.30 + 0.72 * lam + 0.18 * rim
        rr = int(min(1.0, base[0] * inten) * 255)
        gg = int(min(1.0, base[1] * inten) * 255)
        bb = int(min(1.0, base[2] * inten) * 255)
        for py in range(miny, maxy + 1):
            yy = py + 0.5
            rowbase = py * W
            for px in range(minx, maxx + 1):
                xx = px + 0.5
                w0 = ((x1 - xx) * (y2 - yy) - (x2 - xx) * (y1 - yy)) * inv
                if w0 < 0.0:
                    continue
                w1 = ((x2 - xx) * (y0 - yy) - (x0 - xx) * (y2 - yy)) * inv
                if w1 < 0.0:
                    continue
                w2 = 1.0 - w0 - w1
                if w2 < 0.0:
                    continue
                d = w0 * d0 + w1 * d1 + w2 * d2
                idx = rowbase + px
                if d > zbuf[idx]:
                    zbuf[idx] = d
                    o = idx * 3
                    buf[o], buf[o + 1], buf[o + 2] = rr, gg, bb

    edge_faces = {}
    for ti, tri in enumerate(tris):
        for (a, b) in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            edge_faces.setdefault((a, b) if a < b else (b, a), []).append(ti)

    line_col = (38, 44, 52)

    def draw_line(i0, i1):
        ax, ay, ad = sx[i0], sy[i0], proj[i0][2]
        bx, by, bd = sx[i1], sy[i1], proj[i1][2]
        dx, dy = bx - ax, by - ay
        steps = int(max(abs(dx), abs(dy))) + 1
        if steps <= 0 or steps > 6000:
            return
        for s in range(steps + 1):
            f = s / steps
            x, y = int(round(ax + dx * f)), int(round(ay + dy * f))
            if not (0 <= x < W and 0 <= y < H):
                continue
            d = ad + (bd - ad) * f
            for xx in (x, x + 1):
                if xx >= W:
                    continue
                idx = y * W + xx
                if zbuf[idx] - 1e-6 <= d:
                    o = idx * 3
                    buf[o], buf[o + 1], buf[o + 2] = line_col

    for (a, b), faces in edge_faces.items():
        draw = len(faces) == 1
        if len(faces) == 2:
            f0, f1 = faces
            if facing[f0] != facing[f1]:
                draw = True
            else:
                n0, n1 = normals[f0], normals[f1]
                if n0[0] * n1[0] + n0[1] * n1[1] + n0[2] * n1[2] < 0.93:
                    draw = True
        if draw:
            draw_line(a, b)

    out = bytearray(width * height * 3)
    for y in range(height):
        for x in range(width):
            r = g = b = 0
            for dy in (0, 1):
                for dx in (0, 1):
                    idx = ((y * 2 + dy) * W + (x * 2 + dx)) * 3
                    r += buf[idx]
                    g += buf[idx + 1]
                    b += buf[idx + 2]
            o = (y * width + x) * 3
            out[o], out[o + 1], out[o + 2] = r // 4, g // 4, b // 4

    write_png(path, width, height, out)
    return time.time() - t0


def main(argv=None):
    parser = argparse.ArgumentParser(description="render an agentcad solid to PNG")
    parser.add_argument("--doc", required=True, help="solid document (json)")
    parser.add_argument("--out", required=True, help="output png path")
    parser.add_argument("--width", type=int, default=1000)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--part", default=None, help="object id to render, default: first root")
    parser.add_argument("--color", default="0.74,0.79,0.85", help="base colour r,g,b in 0..1")
    args = parser.parse_args(argv)

    doc = load(args.doc)
    solid.validate(doc)
    if not doc.ok:
        for err in doc.report.errors:
            print("%s: %s" % (err["code"], err["message"]), file=sys.stderr)
        return 1
    oid = args.part or doc.roots()[0]["id"]
    mesh = solid.mesh_of(doc, oid, {}, set())
    if mesh is None or not mesh.tris:
        print("nothing to render for %s" % oid, file=sys.stderr)
        return 1
    mesh.compact()
    base = tuple(float(c) for c in args.color.split(","))
    secs = render(mesh, args.out, args.width, args.height, base=base)
    print("rendered %s -> %s  %.1fs  tris=%d  bytes=%d"
          % (oid, args.out, secs, len(mesh.tris), os.path.getsize(args.out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
