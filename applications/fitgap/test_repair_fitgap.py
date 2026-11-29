"""Offline tests for the FitGap adapter: Codex is mocked, FitGap tests really run.

Needs a FitGap checkout (FITGAP_DIR, default ../FitGap next to this repo) and its
requirements installed; otherwise the tests are skipped.
"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import repair_fitgap as adapter

FITGAP = Path(os.environ.get("FITGAP_DIR", adapter.APP_DIR.parents[2] / "FitGap"))
try:
    import django  # noqa: F401
    READY = (FITGAP / "manage.py").is_file()
except ImportError:
    READY = False

# Test double only: stands in for an agent edit so the pipeline can be checked offline.
MOCK_FIX = ("    if term.upper() not in GENERIC_ACRONYMS:",
            "    if term.upper() not in GENERIC_ACRONYMS | {'ABOUT', 'US', 'KEY', 'REQUIREMENTS', "
            "'UK', 'WHAT', 'WE', 'OFFER', 'THE', 'ROLE', 'WHO', 'YOU', 'ARE', 'QUALIFICATIONS', "
            "'EU', 'BENEFITS'}:")


def edit(work, name, old, new):
    path = work / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


@unittest.skipUnless(READY, "需要 FitGap 仓库和其依赖")
@patch.object(adapter, "REGRESSION_LABEL", "analysis.tests.ExtractSkillsTests")  # fast subset
class AdapterTests(unittest.TestCase):
    def run_with(self, side_effects, max_calls=3):
        calls = []

        def fake_agent(work, *, prompt, results_dir, repair):
            calls.append(prompt)
            side_effects[len(calls) - 1](Path(work))
            (results_dir / "result.txt").write_text("done", encoding="utf-8")
            return 0

        self.tmp = TemporaryDirectory()
        runs = Path(self.tmp.name)
        with patch.object(adapter.agent_core, "run_agent", side_effect=fake_agent):
            code = adapter.run_repair(FITGAP, max_calls, runs_dir=runs, test_timeout=120)
        folder, = runs.iterdir()
        return code, calls, folder, json.loads((folder / "report.json").read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def test_retry_with_feedback_then_pass_and_emit_patch(self):
        noop = lambda work: None  # noqa: E731
        fix = lambda work: edit(work, "analysis/skill_candidates.py", *MOCK_FIX)  # noqa: E731
        code, calls, folder, report = self.run_with([noop, fix])
        self.assertEqual(code, 0)
        self.assertEqual((report["state"], report["attempts"], report["calls"]), ("passed", 2, 2))
        self.assertIn("REQUIREMENTS", calls[0])
        self.assertIn("no_source_change", calls[1])
        self.assertIn("+++ b/analysis/skill_candidates.py", (folder / "fix.patch").read_text())
        self.assertIn("passed", (folder / "report.md").read_text())
        self.assertNotIn("test_heading_acceptance", "".join(adapter.file_map(folder / "workspace")))

    def test_editing_existing_tests_fails_closed(self):
        cheat = lambda work: edit(work, "analysis/tests.py", "import", "import  ")  # noqa: E731
        code, calls, _, report = self.run_with([cheat])
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["reason"], "protected_tests_modified")

    def test_change_outside_allowed_files_is_rejected(self):
        stray = lambda work: edit(work, "analysis/views.py", "import", "import  ")  # noqa: E731
        code, _, folder, report = self.run_with([stray], max_calls=1)
        self.assertEqual(code, 1)
        verdict = json.loads((folder / "repair/attempt-1/verification.json").read_text())
        self.assertEqual(verdict["reason"], "change_outside_allowed_files")
        self.assertIsNone(report["patch"])


if __name__ == "__main__":
    unittest.main()
