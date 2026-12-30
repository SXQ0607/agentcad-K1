"""Close the T-junctions a boolean leaves behind.

csg.boolean splits a polygon where another polygon crosses it. The split point
is inserted into both sides of the cut, but the neighbouring triangle that
already had the edge keeps its old two vertices, so the result closes
geometrically and fails topologically: the edge count sees a boundary edge and
watertight says false. This pass puts the missing vertex back into the
neighbouring triangle, one split at a time, until every edge has a twin.

    repair(mesh) -> (mesh, splits)     in place, geometry unchanged

Splitting a triangle at a point that lies on one of its edges keeps the area
and the orientation, so volume and normals do not move. The budget is there
because the search is boundary edge x vertex: above it the pass is skipped and
reported by the caller as skipped, never as repaired.
"""

from __future__ import annotations

TOL = 1e-6
ROUNDS = 24
BUDGET = 50_000_000


def boundary_edges(mesh, tol=TOL):
    """Directed edges without an opposite twin, mapped to the triangle using them."""
    index = {}
    for t, tri in enumerate(mesh.tris):
        for i in range(3):
            a = tri[i]
            b = tri[(i + 1) % 3]
            if (b, a) in index:
                del index[(b, a)]
            else:
                index[(a, b)] = t
    return index


def repair(mesh, tol=TOL, rounds=ROUNDS, budget=BUDGET):
    """Insert the vertices that lie on open edges. Returns (mesh, splits, skipped)."""
    splits = 0
    skipped = False
    tol2 = tol * tol
    for _ in range(rounds):
        open_edges = boundary_edges(mesh, tol)
        if not open_edges:
            break
        if len(open_edges) * len(mesh.verts) > budget:
            skipped = True
            break
        progress = False
        for (a, b), tri_index in list(open_edges.items()):
            if tri_index >= len(mesh.tris):
                continue
            tri = mesh.tris[tri_index]
            pos = None
            for i in range(3):
                if tri[i] == a and tri[(i + 1) % 3] == b:
                    pos = i
                    break
            if pos is None:
                continue
            c = tri[(pos + 2) % 3]
            pa = mesh.verts[a]
            pb = mesh.verts[b]
            dx = pb[0] - pa[0]
            dy = pb[1] - pa[1]
            dz = pb[2] - pa[2]
            l2 = dx * dx + dy * dy + dz * dz
            if l2 < 1e-18:
                continue
            best = None
            for w, pw in enumerate(mesh.verts):
                if w == a or w == b or w == c:
                    continue
                ax = pw[0] - pa[0]
                ay = pw[1] - pa[1]
                az = pw[2] - pa[2]
                t = (ax * dx + ay * dy + az * dz) / l2
                if t <= 1e-9 or t >= 1.0 - 1e-9:
                    continue
                ex = ax - dx * t
                ey = ay - dy * t
                ez = az - dz * t
                if ex * ex + ey * ey + ez * ez <= tol2:
                    if best is None or t < best[0]:
                        best = (t, w)
            if best is None:
                continue
            w = best[1]
            mesh.tris[tri_index] = (a, w, c)
            mesh.tris.append((w, b, c))
            splits += 1
            progress = True
        if not progress:
            break
    return mesh, splits, skipped
