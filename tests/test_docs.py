"""Prevent release notes and agent instructions from drifting behind code."""

from pathlib import Path
import unittest

from k1cad import __version__

ROOT = Path(__file__).resolve().parent.parent


class TestDocsConsistency(unittest.TestCase):
    def test_skill_repo_and_wheel_resource_are_identical(self):
        repo_skill = (ROOT / "skills" / "k1cad" / "SKILL.md").read_text(encoding="utf-8")
        pkg_skill = (ROOT / "k1cad" / "skill" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(repo_skill, pkg_skill)
        self.assertIn("name: k1cad", repo_skill)

    def test_no_known_stale_contract_phrases_in_agent_and_readme_docs(self):
        stale = [
            "24 项测试", "24 tests", "不导 STEP", "三维只出 STL/OBJ",
            "unknown field is ignored", "未知字段会被忽略", "four tools", "四个工具",
            "python -m agentcad.cli", "-m agentcad.cli", "mcp_server.py     stdio JSON-RPC 2.0, four tools",
        ]
        for rel in ("README.md", "README.zh-CN.md", "AGENTS.md", "skills/k1cad/SKILL.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            for phrase in stale:
                with self.subTest(file=rel, phrase=phrase):
                    self.assertNotIn(phrase, text)

    def test_version_and_identity_are_consistent(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "k1cad"', pyproject)
        self.assertIn('version = "%s"' % __version__, pyproject)
        self.assertIn('k1cad = "k1cad.cli:main"', pyproject)
        self.assertIn('requires-python = ">=3.11"', pyproject)
        for rel in ("README.md", "README.zh-CN.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("k1cad", text)
            self.assertIn("delivery_ready", text)
            self.assertIn("agentcad/1", text)


if __name__ == "__main__":
    unittest.main()
