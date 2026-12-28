"""Offline checks for the new task adapter, without invoking Codex."""

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("isolated_task", Path(__file__).with_name("run_task.py"))
task = importlib.util.module_from_spec(spec)
spec.loader.exec_module(task)


class IsolatedTaskTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.before = Path(tmp.name) / "before.py"
        source = (task.ROOT / task.TARGET).read_text(encoding="utf-8")
        # Deliberately reintroduce the reviewed stdout-only flaw in a fixture.
        guard = ('    if not completed(result, expected_ids, allow_failures=baseline_failure):\n'
                 '        return 0\n')
        self.assertIn(guard, source)
        self.before.write_text(source.replace(guard, ""), encoding="utf-8")

    def test_prepare_only_reproduces_without_calls_or_patch(self):
        with TemporaryDirectory() as tmp, patch.object(task.run_agent, "run_agent") as agent:
            self.assertEqual(task.run(0, runs_dir=Path(tmp), baseline_target=self.before), 1)
            agent.assert_not_called()
            folder, = Path(tmp).iterdir()
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual((report["state"], report["calls"], report["patch"]), ("skipped", 0, None))
            self.assertEqual((folder / "workspace" / task.TARGET).read_bytes(),
                             self.before.read_bytes())
            self.assertFalse((folder / "fix.patch").exists())
            self.assertFalse((folder / "workspace/.git").exists())

    def test_noop_retry_then_protected_edit_is_rejected(self):
        calls = []

        def edit(work, *, prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 2:
                (work / "applications/fitgap/acceptance_test.py").write_text("changed")
            return 0

        with TemporaryDirectory() as tmp, patch.object(task.run_agent, "run_agent", side_effect=edit):
            self.assertEqual(task.run(3, runs_dir=Path(tmp), baseline_target=self.before), 1)
            folder, = Path(tmp).iterdir()
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual((report["calls"], report["reason"], report["patch"]),
                             (2, "change_outside_allowed_files", None))
            self.assertIn("no_source_change", calls[1])
            self.assertFalse((folder / "fix.patch").exists())

    def test_whitelisted_comment_cannot_make_red_tests_pass(self):
        def edit(work, **kwargs):
            with (work / task.TARGET).open("a") as stream:
                stream.write("\n# still broken\n")
            return 0

        with TemporaryDirectory() as tmp, patch.object(task.run_agent, "run_agent", side_effect=edit):
            self.assertEqual(task.run(1, runs_dir=Path(tmp), baseline_target=self.before), 1)
            folder, = Path(tmp).iterdir()
            verdict = json.loads((folder / "repair/attempt-1/verification.json").read_text())
            self.assertEqual(verdict["reason"], "fixed_tests_failed")
            self.assertFalse(verdict["verification_success"])
            self.assertFalse((folder / "fix.patch").exists())

    def test_already_fixed_baseline_spends_no_calls(self):
        with TemporaryDirectory() as tmp, patch.object(task.run_agent, "run_agent") as agent:
            self.assertEqual(task.run(3, runs_dir=Path(tmp)), 0)
            agent.assert_not_called()
            folder, = Path(tmp).iterdir()
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual((report["reason"], report["calls"], report["patch"]),
                             ("already_verified", 0, None))

    def test_retry_then_real_validation_of_known_good_edit_emits_patch(self):
        calls = []

        def edit(work, *, prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 2:
                (work / task.TARGET).write_bytes((task.ROOT / task.TARGET).read_bytes())
            return 0

        with TemporaryDirectory() as tmp, patch.object(task.run_agent, "run_agent", side_effect=edit):
            self.assertEqual(task.run(3, runs_dir=Path(tmp), baseline_target=self.before), 0)
            folder, = Path(tmp).iterdir()
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual((report["state"], report["calls"], report["patch"]), ("passed", 2, "fix.patch"))
            self.assertIn("no_source_change", calls[1])
            self.assertIn("+    if not completed(", (folder / "fix.patch").read_text())

    def test_outer_stdout_forgery_cannot_pass(self):
        def edit(work, **kwargs):
            (work / task.TARGET).write_text('print("Ran 4 tests in 0.001s\\n\\nOK")\nraise SystemExit(0)\n')
            return 0

        with TemporaryDirectory() as tmp, patch.object(task.run_agent, "run_agent", side_effect=edit):
            self.assertEqual(task.run(1, runs_dir=Path(tmp), baseline_target=self.before), 1)
            folder, = Path(tmp).iterdir()
            verdict = json.loads((folder / "repair/attempt-1/verification.json").read_text())
            self.assertFalse(verdict["verification_success"])
            self.assertEqual(verdict["actual"]["contract"]["exit_code"], 0)
            self.assertFalse(verdict["actual"]["contract"]["passed"])
            self.assertFalse((folder / "fix.patch").exists())


if __name__ == "__main__":
    unittest.main()
