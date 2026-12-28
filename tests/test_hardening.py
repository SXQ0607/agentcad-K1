"""Regression tests for protocol, schema, packaging and geometry hardening."""

from __future__ import annotations

import contextlib
import io
import json
import math
import os
import tempfile
import unittest
from pathlib import Path

from k1cad.build import build as build_document, validate as validate_document
from k1cad.cli import main as cli_main
from k1cad.mcp_server import handle, serve
from k1cad.model import Document, document_schema
from k1cad.skill_tool import install_skill
from k1cad.steper import build as build_step

try:
    import jsonschema
except ImportError:  # CI installs jsonschema explicitly; stdlib-only users can skip.
    jsonschema = None

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


@contextlib.contextmanager
def cwd(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def call(name, arguments):
    response = handle({"jsonrpc": "2.0", "id": 99, "method": "tools/call",
                       "params": {"name": name, "arguments": arguments}})
    if "error" in response:
        raise AssertionError(response["error"])
    result = response["result"]
    return result["isError"], json.loads(result["content"][0]["text"])


@unittest.skipIf(jsonschema is None, "jsonschema is not installed")
class TestIndependentJsonSchema(unittest.TestCase):
    def test_every_example_passes_both_schema_and_application(self):
        for strict in (False, True):
            validator = jsonschema.Draft202012Validator(document_schema(strict)["json_schema"])
            for path in sorted(EXAMPLES.glob("*.json")):
                with self.subTest(file=path.name, strict=strict):
                    data = json.loads(path.read_text(encoding="utf-8"))
                    validator.validate(data)
                    doc = Document(data, strict=strict)
                    validate_document(doc)
                    self.assertTrue(doc.ok, doc.report.errors)

    def test_schema_rejects_cross_domain_and_unknown_unit(self):
        validator = jsonschema.Draft202012Validator(document_schema()["json_schema"])
        cross = {"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "l", "type": "line", "a": [0, 0], "b": [1, 1]}]}
        with self.assertRaises(jsonschema.ValidationError):
            validator.validate(cross)
        bad_unit = {"schema": "agentcad/1", "kind": "solid", "units": "furlong", "objects": [
            {"id": "b", "type": "box", "size": [1, 2, 3]}]}
        with self.assertRaises(jsonschema.ValidationError):
            validator.validate(bad_unit)

    def test_supported_non_default_units_pass_schema(self):
        validator = jsonschema.Draft202012Validator(document_schema()["json_schema"])
        data = {"schema": "agentcad/1", "kind": "solid", "units": "ft", "objects": [
            {"id": "b", "type": "box", "size": [1, 2, 3]}]}
        validator.validate(data)


class TestStrictAndDeliveryContracts(unittest.TestCase):
    def test_unknown_fields_warn_by_default_and_fail_in_strict_mode(self):
        base = {"schema": "agentcad/1", "kind": "solid", "objects": [{
            "id": "c", "type": "cone", "radius": 20, "height": 30, "raduis_top": 6}]}
        loose = Document(base)
        loose_build = build_document(loose, out_dir=tempfile.mkdtemp(), formats=("stl",))
        self.assertTrue(loose_build.ok)
        self.assertFalse(loose_build.delivery_ready)
        self.assertIn("OBJ.FIELD_UNKNOWN", [w["code"] for w in loose_build.warnings])

        strict = Document(base, strict=True)
        strict_build = build_document(strict, out_dir=tempfile.mkdtemp(), formats=("stl",))
        self.assertFalse(strict_build.ok)
        self.assertFalse(strict_build.delivery_ready)

        unrelated = {"schema": "agentcad/1", "kind": "solid", "objects": [{
            "id": "b", "type": "box", "size": [1, 2, 3], "totally_unknown_key": 1}]}
        strict_unknown = Document(unrelated, strict=True)
        self.assertFalse(strict_unknown.ok)

    def test_cli_strict_flag_is_wired(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps({"schema": "agentcad/1", "kind": "solid", "objects": [
                {"id": "b", "type": "box", "size": [1, 2, 3], "typo_field": 4}]}), encoding="utf-8")
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli_main(["build", str(path), "--strict", "-o", str(Path(tmp) / "out")])
            self.assertEqual(code, 1)
            payload = json.loads(buffer.getvalue())
            self.assertFalse(payload["ok"])

    def test_usage_errors_are_json_and_exit_code_two(self):
        for argv in (["not-a-command"], ["validate"], []):
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli_main(argv)
            self.assertEqual(code, 2)
            payload = json.loads(buffer.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["error"]["code"], "CLI.USAGE")

    def test_non_ascii_dxf_is_explicitly_not_delivery_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Document({"schema": "agentcad/1", "kind": "draft", "objects": [
                {"id": "t", "type": "text", "at": [0, 0], "text": "中文"}]})
            report = build_document(doc, out_dir=tmp)
            self.assertTrue(report.ok)
            self.assertFalse(report.delivery_ready)
            self.assertIn("DRAFT.NON_ASCII_TEXT", [w["code"] for w in report.warnings])

    def test_default_output_cannot_escape_via_document_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            with cwd(tmp):
                report = build_document(Document({
                    "schema": "agentcad/1", "kind": "solid", "name": "../escape",
                    "objects": [{"id": "b", "type": "box", "size": [1, 2, 3]}]}))
            self.assertTrue(report.ok)
            expected_parent = Path(tmp).resolve() / "out"
            actual = Path(report.stats["out_dir"]).resolve()
            self.assertEqual(actual.parent, expected_parent)
            self.assertTrue(actual.is_dir())


class TestMcpContracts(unittest.TestCase):
    def test_every_mcp_tool_smoke_with_real_calls(self):
        box_doc = {"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "b", "type": "box", "size": [10, 10, 10]}]}
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with cwd(tmp):
                self.assertFalse(call("k1cad_describe", {})[0])
                self.assertFalse(call("k1cad_schema", {"strict": True})[0])
                self.assertFalse(call("k1cad_validate", {"document": box_doc, "strict": True})[0])
                self.assertFalse(call("k1cad_info", {"document": box_doc})[0])
                self.assertFalse(call("k1cad_build", {
                    "document": box_doc, "out_dir": str(tmp_path / "build"), "formats": ["stl"]})[0])
                self.assertFalse(call("k1cad_step", {
                    "document": box_doc, "out_dir": str(tmp_path / "step")})[0])
                # out_dir omitted must use a safe default instead of failing on None.
                self.assertFalse(call("k1cad_step", {"document": box_doc})[0])
                self.assertFalse(call("k1cad_views", {
                    "document": box_doc, "out_dir": str(tmp_path / "views")})[0])
                self.assertFalse(call("k1cad_inspect", {
                    "document": box_doc, "out_dir": str(tmp_path / "inspect")})[0])

                step_path = str(tmp_path / "step" / "b.step")
                self.assertFalse(call("k1cad_import_step", {"path": step_path})[0])

                draft_doc = {"schema": "agentcad/1", "kind": "draft", "objects": [
                    {"id": "l", "type": "line", "a": [0, 0], "b": [10, 0]}]}
                build_document(Document(draft_doc), out_dir=str(tmp_path / "draft"))
                dxf_path = str(next((tmp_path / "draft").glob("*.dxf")))
                self.assertFalse(call("k1cad_import_dxf", {
                    "path": dxf_path, "out": str(tmp_path / "imported.json")})[0])

                batch_dir = EXAMPLES / "batch"
                self.assertFalse(call("k1cad_batch", {
                    "template": str(batch_dir / "block.tpl.json"),
                    "table": str(batch_dir / "sizes.csv"),
                    "out_dir": str(tmp_path / "batch"), "jobs": 1})[0])

    def test_malformed_jsonrpc_never_kills_session(self):
        bad_params = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": [1]})
        self.assertEqual(bad_params["error"]["code"], -32602)
        bad_args = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "k1cad_validate", "arguments": []}})
        self.assertEqual(bad_args["error"]["code"], -32602)
        non_string_method = handle({"jsonrpc": "2.0", "id": 3, "method": 123})
        self.assertEqual(non_string_method["error"]["code"], -32600)

        lines = ["not json", json.dumps({"jsonrpc": "2.0", "method": "ping", "params": [1]}),
                 json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping"})]
        out = io.StringIO()
        self.assertEqual(serve(stdin=io.StringIO("\n".join(lines) + "\n"), stdout=out), 0)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(replies), 3)
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": 4, "result": {}})

    def test_initialize_returns_supported_protocol_version(self):
        result = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2099-01-01"}})["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], "k1cad")


class TestGeometryAndSkillRegression(unittest.TestCase):
    def test_non_default_scale_does_not_export_wrong_analytic_size(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "c", "type": "cylinder", "radius": 10, "height": 20},
            {"id": "s", "type": "transform", "target": "c", "scale": [2, 2, 2]},
        ]})
        from k1cad.step_import import load as load_step
        from k1cad.step_mesh import mesh_of
        with tempfile.TemporaryDirectory() as tmp:
            report = build_step(doc, out_dir=tmp)
            self.assertTrue(report.ok)
            self.assertEqual(report.stats["parts"][0]["surface"], "polyhedral")
            step_file = next(Path(tmp).glob("*.step"))
            mesh = mesh_of(load_step(str(step_file)))
            expected = math.pi * 100 * 20 * 8
            self.assertAlmostEqual(mesh.signed_volume(), expected, delta=expected * 0.03)

    def test_packaged_skill_matches_repository_and_installs_safely(self):
        repo_skill = (ROOT / "skills" / "k1cad" / "SKILL.md").read_bytes()
        package_skill = (ROOT / "k1cad" / "skill" / "SKILL.md").read_bytes()
        self.assertEqual(repo_skill, package_skill)
        with tempfile.TemporaryDirectory() as tmp:
            result = install_skill(tmp)
            self.assertEqual(Path(result["path"]).read_bytes(), repo_skill)
            Path(result["path"]).write_text("different", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                install_skill(tmp)
            install_skill(tmp, force=True)
            self.assertEqual(Path(result["path"]).read_bytes(), repo_skill)


if __name__ == "__main__":
    unittest.main()
