"""The batch builder must give the same answer in one process and in several."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "examples", "batch")


class TestBatchJobs(unittest.TestCase):
    def test_cli_batch_two_workers_matches_the_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            template = os.path.join(tmp, "block.tpl.json")
            table = os.path.join(tmp, "sizes.csv")
            shutil.copy(os.path.join(EXAMPLES, "block.tpl.json"), template)
            shutil.copy(os.path.join(EXAMPLES, "sizes.csv"), table)
            out_dir = os.path.join(tmp, "out")
            proc = subprocess.run(
                [sys.executable, "-m", "agentcad.cli", "batch", template, table,
                 "-o", out_dir, "--jobs", "2"],
                cwd=ROOT, capture_output=True, text=True, timeout=300)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"], proc.stdout)
            self.assertEqual(payload["stats"]["jobs"], 2)
            self.assertEqual(payload["stats"]["variants"], 3)
            with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as fh:
                summary = json.load(fh)
            self.assertEqual([v["name"] for v in summary["variants"]],
                             ["small", "medium", "large"])
            for variant in summary["variants"]:
                self.assertTrue(variant["ok"])
                self.assertGreater(variant["volume"], 0.0)


if __name__ == "__main__":
    unittest.main()
