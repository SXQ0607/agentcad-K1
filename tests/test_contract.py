
"""Contract tests: the promises the CLI makes to a machine caller."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest

from agentcad.cli import main
from agentcad.domains import solid
from agentcad.model import Document


class TestValidationContract(unittest.TestCase):
    def test_nan_and_inf_are_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "x",
                            "objects": [{"id": "b", "type": "box",
                                         "size": [value, 10, 10]}]})
            solid.validate(doc)
            codes = [e["code"] for e in doc.report.errors]
            self.assertFalse(doc.report.ok)
            self.assertIn("OBJ.FIELD_RANGE", codes)

    def test_scalar_nan_is_rejected_too(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "x",
                        "objects": [{"id": "c", "type": "cylinder",
                                     "radius": float("inf"), "height": 10}]})
        solid.validate(doc)
        self.assertIn("OBJ.FIELD_RANGE", [e["code"] for e in doc.report.errors])

    def test_misspelt_field_warns_with_the_intended_name(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "x",
                        "objects": [{"id": "c", "type": "cone", "radius": 20,
                                     "height": 30, "raduis_top": 6}]})
        hits = [w for w in doc.report.warnings if w["code"] == "OBJ.FIELD_UNKNOWN"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["data"]["known"], "radius_top")
        self.assertIn("raduis_top", hits[0]["message"])

    def test_a_correct_field_is_not_flagged(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "x",
                        "objects": [{"id": "c", "type": "cone", "radius": 20,
                                     "height": 30, "radius_top": 6}]})
        self.assertEqual([w for w in doc.report.warnings
                          if w["code"] == "OBJ.FIELD_UNKNOWN"], [])


class TestCliContract(unittest.TestCase):
    def _run(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(argv)
        return code, json.loads(buffer.getvalue())

    def test_schema_command_exists_and_is_json(self):
        code, payload = self._run(["schema"])
        self.assertEqual(code, 0)
        self.assertEqual(payload["schema"], "agentcad/1")
        self.assertIn("$defs", payload["json_schema"])
        self.assertIn("solid", payload["json_schema"]["$defs"])
        self.assertIn("ecad", payload["json_schema"]["$defs"])
        self.assertIn("draft", payload["json_schema"]["$defs"])

    def test_bad_revolve_is_a_json_error_not_a_traceback(self):
        raw = {"schema": "agentcad/1", "kind": "solid", "name": "bad",
               "objects": [{"id": "r", "type": "revolve",
                            "profile": [[0, 0], [0, 10]]}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
            code, payload = self._run(["build", path, "-o", os.path.join(tmp, "out")])
        self.assertEqual(code, 1)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload.get("errors") or payload.get("error"))

    def test_describe_lists_sheet_and_dimension_fields(self):
        code, payload = self._run(["describe"])
        self.assertEqual(code, 0)
        ecad = payload["kinds"]["ecad"]
        self.assertIn("sheet", ecad["device"]["optional"])
        self.assertIn("sheet", ecad["terminal"]["optional"])
        dims = payload["kinds"]["draft"]["dim"]["optional"]
        for key in ("kind", "target", "center", "tol"):
            self.assertIn(key, dims)
