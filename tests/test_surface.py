"""Surface tests: agent-facing lists must track the real CLI and code."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import unittest

from k1cad.cli import build_parser
from k1cad.diagnostics import CODES
from k1cad.mcp_server import CLI_TO_MCP, TOOLS

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.join(os.path.dirname(HERE), "k1cad")


def _sources():
    for base, dirs, files in os.walk(PACKAGE):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(base, name)
                with io.open(path, encoding="utf-8") as handle:
                    yield path, handle.read()


def cli_job_names():
    parser = build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            # mcp is the transport itself; skill is a local packaging utility.
            return set(action.choices) - {"mcp", "skill"}
    raise AssertionError("CLI has no subparser action")


class TestDiagnosticDictionary(unittest.TestCase):
    def test_every_emitted_code_is_defined(self):
        pattern = re.compile(r'(?:error|warn)\(\s*"([A-Z][A-Z0-9_.]+)"')
        used = set()
        for path, text in _sources():
            if path.endswith("diagnostics.py"):
                continue
            used.update(pattern.findall(text))
        missing = sorted(used - set(CODES))
        self.assertEqual(missing, [], "codes emitted but not in the dictionary")

    def test_dictionary_entries_have_a_message(self):
        empty = sorted(code for code, text in CODES.items() if not str(text).strip())
        self.assertEqual(empty, [])


class TestMcpSurface(unittest.TestCase):
    def test_mapping_and_tools_exactly_cover_every_cli_job(self):
        self.assertEqual(set(CLI_TO_MCP), cli_job_names())
        self.assertEqual(set(CLI_TO_MCP.values()), {tool["name"] for tool in TOOLS})
        self.assertEqual(len(CLI_TO_MCP), len(TOOLS))

    def test_every_tool_has_a_schema(self):
        for tool in TOOLS:
            self.assertEqual(tool["inputSchema"].get("type"), "object")
            self.assertFalse(tool["inputSchema"].get("additionalProperties"))
            json.dumps(tool["inputSchema"])

    def test_unknown_tool_is_an_error_not_a_crash(self):
        from k1cad.mcp_server import handle
        response = handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                           "params": {"name": "k1cad_nope", "arguments": {}}})
        self.assertIn("error", response)
        self.assertEqual(response["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
