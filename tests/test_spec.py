"""Design intent: the built part has to match the numbers the document states."""

import tempfile
import unittest

from k1cad.build import build
from k1cad.diagnostics import CODES
from k1cad.model import Document, document_schema
from k1cad.spec_check import check as check_spec


def box_doc(spec=None, units="mm"):
    raw = {
        "schema": "agentcad/1",
        "kind": "solid",
        "name": "block",
        "units": units,
        "objects": [{"id": "part", "type": "box", "size": [100, 60, 10], "center": False}],
    }
    if spec is not None:
        raw["spec"] = spec
    return raw


class TestSpecCheck(unittest.TestCase):
    def build(self, raw, strict=False):
        doc = Document(raw, strict=strict)
        with tempfile.TemporaryDirectory() as tmp:
            report = build(doc, out_dir=tmp, formats=("stl",))
        return report

    def test_matching_spec_passes(self):
        report = self.build(box_doc({"bbox": [100, 60, 10], "volume": 60000}))
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.stats["spec"]["failed"], [])
        self.assertIn("bbox", report.stats["spec"]["checked"])
        self.assertIn("volume", report.stats["spec"]["checked"])

    def test_bbox_mismatch_is_an_error(self):
        report = self.build(box_doc({"bbox": [100, 60, 12], "bbox_tol": 0.1}))
        self.assertFalse(report.ok)
        self.assertIn("SPEC.BBOX_MISMATCH", [e["code"] for e in report.errors])

    def test_volume_mismatch_is_an_error(self):
        report = self.build(box_doc({"volume": 50000}))
        self.assertFalse(report.ok)
        self.assertIn("SPEC.VOLUME_MISMATCH", [e["code"] for e in report.errors])

    def test_thin_wall_is_an_error(self):
        report = self.build(box_doc({"min_thickness": 50}))
        self.assertFalse(report.ok)
        self.assertIn("SPEC.THIN_WALL", [e["code"] for e in report.errors])

    def test_units_are_respected(self):
        # 10 cm is 100 mm: the spec is written in the document's units, the
        # mesh is measured in millimetres, and the check converts.
        raw = box_doc({"bbox": [10, 6, 1], "bbox_tol": 0.01}, units="cm")
        raw["objects"][0]["size"] = [10, 6, 1]
        report = self.build(raw)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.stats["spec"]["actual"]["bbox"], [10.0, 6.0, 1.0])

    def test_unknown_spec_field_warns_then_errors(self):
        raw = box_doc({"volume": 60000, "tolerence": 1})
        self.assertIn("DOC.SPEC_UNKNOWN",
                      [w["code"] for w in Document(raw).report.warnings])
        strict = Document(raw, strict=True)
        self.assertIn("DOC.SPEC_UNKNOWN", [e["code"] for e in strict.report.errors])

    def test_spec_on_other_kinds_warns(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "d",
                        "units": "mm", "objects": [], "spec": {"volume": 1}})
        result = check_spec(doc, doc.report)
        self.assertIsNone(result)
        self.assertIn("SPEC.UNSUPPORTED", [w["code"] for w in doc.report.warnings])

    def test_spec_without_buildable_geometry_warns(self):
        raw = box_doc({"bbox": [1, 1, 1]})
        raw["objects"][0]["size"] = [0, 0, 0]
        report = self.build(raw)
        self.assertFalse(report.ok)
        self.assertIn("SPEC.NO_GEOMETRY", [w["code"] for w in report.warnings])

    def test_every_spec_code_is_documented(self):
        for code in ("DOC.SPEC_TYPE", "DOC.SPEC_UNKNOWN", "DOC.SPEC_RANGE",
                     "SPEC.BBOX_MISMATCH", "SPEC.VOLUME_MISMATCH", "SPEC.THIN_WALL",
                     "SPEC.EMPTY", "SPEC.UNSUPPORTED", "SPEC.NO_GEOMETRY"):
            self.assertIn(code, CODES)

    def test_schema_carries_spec(self):
        props = document_schema(strict=True)["json_schema"]["oneOf"][0]["properties"]
        self.assertIn("spec", props)
        self.assertIn("min_thickness", props["spec"]["properties"])


if __name__ == "__main__":
    unittest.main()
