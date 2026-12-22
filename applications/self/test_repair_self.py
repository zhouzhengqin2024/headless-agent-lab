"""Offline tests for the self-repair adapter: Codex is mocked, the real suites run."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import repair_self as adapter

# Test double only: stands in for an agent edit so the pipeline can be checked offline.
OLD = '''        verdict = verify(attempt, code == 0)
'''
NEW = '''        try:
            verdict = verify(attempt, code == 0)
        except Exception as exc:
            verdict = {"verification_success": False, "reason": "verification_error",
                       "error": str(exc)}
'''
OLD_REASON = '("execution_failed" if code else "verification_failed")'
NEW_REASON = ('("execution_failed" if code else verdict["reason"] '
              'if verdict["reason"] == "verification_error" else "verification_failed")')


def edit(work, name, old, new):
    path = work / name
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def mock_fix(work):
    edit(work, "workflow.py", OLD, NEW)
    edit(work, "workflow.py", OLD_REASON, NEW_REASON)


class SelfRepairTests(unittest.TestCase):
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
            code = adapter.run_repair(max_calls, runs_dir=runs)
        folder, = runs.iterdir()
        return code, calls, folder, json.loads((folder / "report.json").read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def test_retry_with_feedback_then_pass_and_emit_patch(self):
        code, calls, folder, report = self.run_with([lambda work: None, mock_fix])
        self.assertEqual(code, 0)
        self.assertEqual((report["state"], report["attempts"], report["calls"]), ("passed", 2, 2))
        self.assertIn("no_source_change", calls[1])
        self.assertIn("+++ b/workflow.py", (folder / "fix.patch").read_text())
        workspace = adapter.file_map(folder / "workspace")
        self.assertFalse(any("acceptance" in name or name.startswith("applications/")
                             for name in workspace))

    def test_editing_existing_tests_fails_closed(self):
        cheat = lambda work: edit(work, "test_verifier.py", "import", "import  ")  # noqa: E731
        code, calls, _, report = self.run_with([cheat])
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["reason"], "protected_tests_modified")

    def test_change_outside_allowed_files_is_rejected(self):
        stray = lambda work: edit(work, "verifier.py", "import", "import  ")  # noqa: E731
        code, _, folder, report = self.run_with([stray], max_calls=1)
        self.assertEqual(code, 1)
        verdict = json.loads((folder / "repair/attempt-1/verification.json").read_text())
        self.assertEqual(verdict["reason"], "change_outside_allowed_files")


if __name__ == "__main__":
    unittest.main()
