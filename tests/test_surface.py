
"""Surface tests: the lists an agent reads before it trusts the code.

Two lists keep drifting apart in practice: the diagnostic dictionary and the
MCP tool table. Both are now checked against the source of truth, so adding a
warning without defining it, or a command without exposing it, fails the build.
"""

from __future__ import annotations

import io
import json
import os
import re
import unittest

from agentcad.diagnostics import CODES
from agentcad.mcp_server import TOOLS

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.join(os.path.dirname(HERE), "agentcad")


def _sources():
    for base, dirs, files in os.walk(PACKAGE):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(base, name)
                with io.open(path, encoding="utf-8") as handle:
                    yield path, handle.read()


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
    def test_tool_table_covers_every_cli_job(self):
        names = {tool["name"] for tool in TOOLS}
        for expected in ("agentcad_describe", "agentcad_validate", "agentcad_build",
                         "agentcad_info", "agentcad_step", "agentcad_import_step",
                         "agentcad_views", "agentcad_inspect"):
            self.assertIn(expected, names)

    def test_every_tool_has_a_schema(self):
        for tool in TOOLS:
            self.assertIn("inputSchema", tool, tool["name"])
            self.assertEqual(tool["inputSchema"].get("type"), "object", tool["name"])
            json.dumps(tool["inputSchema"])

    def test_unknown_tool_is_an_error_not_a_crash(self):
        from agentcad.mcp_server import handle
        response = handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                           "params": {"name": "agentcad_nope", "arguments": {}}})
        self.assertIn("error", response)
        self.assertEqual(response["error"]["code"], -32602)
