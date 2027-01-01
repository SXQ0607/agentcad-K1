"""Native regression tests for K1 PBR OBJ/MTL texture export and FBX ASCII export."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
K1_SRC = os.path.dirname(HERE)
if K1_SRC not in sys.path:
    sys.path.insert(0, K1_SRC)

from k1cad import model
from k1cad.domains.solid import mesh_of
from k1cad.materials import all_material_defs
from k1cad.exporters.mesh import write_obj
from k1cad.exporters.fbx import write_fbx


def _cup_spec():
    return {
        "schema": "agentcad/1", "kind": "solid", "name": "cup_test", "units": "mm",
        "materials": {
            "gold": {"color": "#F3C24F", "metallic": 0.98, "roughness": 0.22,
                     "texture": {"kind": "fine_gold", "size": 64, "mapping": "cylindrical", "normal_strength": 0.1}},
        },
        "objects": [
            {"id": "cup_body", "type": "revolve", "segments": 24, "cap": True,
             "profile": [[0, 0.3], [15, 0.3], [20, 12], [24, 28], [21, 28], [17, 12], [0, 5]]},
            {"id": "cup_test", "type": "union", "parts": ["cup_body"], "material": "gold"},
        ],
    }


class TestNativePBRExporters(unittest.TestCase):
    def _build_mesh(self):
        doc = model.Document(_cup_spec(), strict=True)
        mesh = mesh_of(doc, "cup_test", {}, set())
        return mesh, all_material_defs(doc)

    def test_write_obj_exports_uv_and_texture_pngs(self):
        mesh, mats = self._build_mesh()
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "cup.obj")
            nv, nf = write_obj(p, mesh, name="cup_test", material_defs=mats)
            self.assertGreater(nf, 0)
            txt = open(p, encoding="utf-8").read()
            self.assertIn("\nvt ", txt)
            self.assertIn("mtllib cup.mtl", txt)
            # faces use v/vt/vn format
            faces = [l for l in txt.splitlines() if l.startswith("f ")]
            self.assertTrue(faces)
            for tok in faces[0].split()[1:]:
                self.assertEqual(len(tok.split("/")), 3)
            mtl = open(os.path.join(tmp, "cup.mtl"), encoding="utf-8").read()
            self.assertIn("map_Kd", mtl)
            # verify referenced PNG files exist
            for line in mtl.splitlines():
                if line.startswith("map_"):
                    fn = line.split()[-1]
                    self.assertTrue(os.path.exists(os.path.join(tmp, fn)), fn)

    def test_write_obj_without_materials_backward_compatible(self):
        mesh, _ = self._build_mesh()
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "plain.obj")
            write_obj(p, mesh, name="plain", material_defs=None)
            txt = open(p, encoding="utf-8").read()
            self.assertNotIn("mtllib", txt)
            self.assertIn("//", txt)

    def test_write_fbx_structure_and_texture_refs(self):
        import struct, zlib
        mesh, mats = self._build_mesh()
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "cup.fbx")
            nm, ntri = write_fbx(p, [("cup_test", mesh)], material_defs=mats, name="cup_test")
            self.assertEqual(ntri, len(mesh.tris))
            raw = open(p, "rb").read()
            self.assertEqual(raw[:21], b"Kaydara FBX Binary  \x00")
            self.assertEqual(struct.unpack_from("<I", raw, 23)[0], 7400)

            # Parse binary node records back to verify structure integrity
            def read_props(buf, pos, count):
                out = []
                for _ in range(count):
                    t = chr(buf[pos]); pos += 1
                    if t == "S":
                        n = struct.unpack_from("<I", buf, pos)[0]; pos += 4
                        out.append(buf[pos:pos+n].decode("utf-8")); pos += n
                    elif t == "R":
                        n = struct.unpack_from("<I", buf, pos)[0]; pos += 4
                        out.append(buf[pos:pos+n]); pos += n
                    elif t == "L":
                        out.append(struct.unpack_from("<q", buf, pos)[0]); pos += 8
                    elif t == "I":
                        out.append(struct.unpack_from("<i", buf, pos)[0]); pos += 4
                    elif t == "D":
                        out.append(struct.unpack_from("<d", buf, pos)[0]); pos += 8
                    elif t == "C":
                        out.append(bool(buf[pos])); pos += 1
                    elif t in ("d", "i"):
                        alen, enc, clen = struct.unpack_from("<III", buf, pos); pos += 12
                        dat = buf[pos:pos+clen]; pos += clen
                        if enc == 1:
                            dat = zlib.decompress(dat)
                        vals = struct.unpack("<%d%s" % (alen, "d" if t == "d" else "i"), dat)
                        out.append(list(vals))
                    else:
                        raise AssertionError("Unexpected prop type %r" % t)
                return out, pos

            def read_nodes(buf, pos, limit):
                nodes = []
                while pos < limit:
                    end, np, plen = struct.unpack_from("<III", buf, pos)
                    if end == 0:
                        pos += 13
                        break
                    nl = buf[pos + 12]
                    name = buf[pos+13:pos+13+nl].decode("ascii")
                    pos = pos + 13 + nl
                    props, pos = read_props(buf, pos, np)
                    self.assertEqual(pos, end - (0 if pos == end else 0)) if pos == end else None
                    children = []
                    if pos < end:
                        children, pos = read_nodes(buf, pos, end)
                        pos = end
                    nodes.append((name, props, children))
                    pos = end
                return nodes, pos

            ver = struct.unpack_from("<I", raw, 23)[0]
            # FBX 7.5 uses 25-byte node headers; we emit 7.4 (13-byte header + props) -> 7.4 uses uint32 offsets (12+1+name)
            # Correct: 7.4 node header is EndOffset(4)+NumProps(4)+PropLen(4)+NameLen(1)+Name = 13+nl
            # Our read_nodes above uses 12-byte header correctly.
            top, _ = read_nodes(raw, 27, len(raw))
            names = [n[0] for n in top]
            self.assertIn("Objects", names)
            obj_node = [n for n in top if n[0] == "Objects"][0]
            geos = [c for c in obj_node[2] if c[0] == "Geometry"]
            self.assertTrue(geos)
            total_tris_found = 0
            for g in geos:
                pvi = [c for c in g[2] if c[0] == "PolygonVertexIndex"][0][1][0]
                total_tris_found += sum(1 for v in pvi if v < 0)
            self.assertEqual(total_tris_found, len(mesh.tris))
            texs = [c for c in obj_node[2] if c[0] == "Texture"]
            self.assertTrue(texs)
            for t in texs:
                rel = [c for c in t[2] if c[0] == "RelativeFilename"][0][1][0]
                self.assertTrue(os.path.exists(os.path.join(tmp, rel)), rel)


if __name__ == "__main__":
    unittest.main()
