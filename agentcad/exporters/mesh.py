"""Mesh exporters: binary STL and Wavefront OBJ.

Binary STL is the lingua franca of slicers, CNC tools and every CAD package
that accepts a mesh. It is 50 bytes per triangle and needs no external library.
"""

from __future__ import annotations

import struct

from ..geom import v_cross, v_normalize, v_sub


def _facet_normal(mesh, tri):
    a, b, c = mesh.verts[tri[0]], mesh.verts[tri[1]], mesh.verts[tri[2]]
    return v_normalize(v_cross(v_sub(b, a), v_sub(c, a)))


def write_stl_binary(path, mesh, name="agentcad"):
    """Write a binary STL. Returns the number of triangles written."""
    with open(path, "wb") as fh:
        header = (name.encode("ascii", "replace") + b"" + b" " * 80)[:80]
        fh.write(header)
        fh.write(struct.pack("<I", len(mesh.tris)))
        for tri in mesh.tris:
            n = _facet_normal(mesh, tri)
            fh.write(struct.pack("<3f", n[0], n[1], n[2]))
            for idx in tri:
                v = mesh.verts[idx]
                fh.write(struct.pack("<3f", v[0], v[1], v[2]))
            fh.write(struct.pack("<H", 0))
    return len(mesh.tris)


def write_obj(path, mesh, name="agentcad"):
    """Write a Wavefront OBJ with normals. Returns (verts, faces)."""
    lines = ["# agentcad export", "o " + name]
    for v in mesh.verts:
        lines.append("v %.6f %.6f %.6f" % (v[0], v[1], v[2]))
    for tri in mesh.tris:
        n = _facet_normal(mesh, tri)
        lines.append("vn %.6f %.6f %.6f" % (n[0], n[1], n[2]))
    for i, tri in enumerate(mesh.tris):
        a, b, c = tri[0] + 1, tri[1] + 1, tri[2] + 1
        lines.append("f %d//%d %d//%d %d//%d" % (a, i + 1, b, i + 1, c, i + 1))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return len(mesh.verts), len(mesh.tris)
