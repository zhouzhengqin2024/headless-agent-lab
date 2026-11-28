import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from repair_experiment import FIXTURE, run_experiment


class RepairTests(unittest.TestCase):
    def test_two_baseline_runs_start_fresh_and_keep_history(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("repair_experiment.run_agent") as cli:
                self.assertEqual(run_experiment(0, experiment=root), 1)
                self.assertEqual(run_experiment(0, experiment=root), 1)
                cli.assert_not_called()
            first, second = sorted((root / "runs").iterdir())
            for folder in (first, second):
                self.assertEqual((folder / "workspace/shipping.py").read_bytes(),
                                 (FIXTURE / "shipping.py").read_bytes())
                baseline = json.loads((folder / "baseline.json").read_text())
                self.assertIn("599 != 0", baseline["defect"]["output"])
                self.assertEqual(baseline["regression"]["exit_code"], 0)

    def test_removed_trusted_checker_fails_closed_without_retry(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "fixture"
            shutil.copytree(FIXTURE, fixture)

            def remove_checker(*args, **kwargs):
                (fixture / "check_shipping.py").unlink()
                return 0

            with (
                patch("repair_experiment.FIXTURE", fixture),
                patch("repair_experiment.run_agent", side_effect=remove_checker) as cli,
            ):
                self.assertEqual(run_experiment(experiment=root), 1)
                cli.assert_called_once()
            folder, = (root / "runs").iterdir()
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual(report["reason"], "trusted_checker_changed")
            self.assertFalse(report["verification_success"])

    def test_failing_baseline_retry_and_fixed_regression(self):
        with TemporaryDirectory() as tmp:
            experiment = Path(tmp)
            attempts = []

            def mock_repair(work, *, prompt, results_dir, repair):
                self.assertTrue(repair)
                self.assertNotEqual(work, results_dir)
                attempts.append(prompt)
                if len(attempts) == 2:
                    source = work / "shipping.py"
                    source.write_text(source.read_text().replace("> 5000", ">= 5000"))
                return 0

            with patch("repair_experiment.run_agent", side_effect=mock_repair):
                self.assertEqual(run_experiment(experiment=experiment), 0)
            self.assertEqual(len(attempts), 2)
            self.assertIn("AssertionError: 599 != 0", attempts[1])
            folder, = (experiment / "runs").iterdir()
            baseline = json.loads((folder / "baseline.json").read_text())
            self.assertEqual(baseline["defect"]["exit_code"], 1)
            self.assertEqual(baseline["regression"]["exit_code"], 0)
            last = folder / "repair/attempt-2"
            verdict = json.loads((last / "verification.json").read_text())
            self.assertTrue(verdict["verification_success"])
            self.assertEqual(verdict["actual"]["regression"]["exit_code"], 0)
            self.assertIn(">= 5000", (last / "change.diff").read_text())

    def test_candidate_cannot_import_to_bypass_checks(self):
        with TemporaryDirectory() as tmp:
            experiment = Path(tmp)

            def mock_repair(work, **kwargs):
                source = work / "shipping.py"
                source.write_text("import sys\n" + source.read_text())
                return 0

            with patch("repair_experiment.run_agent", side_effect=mock_repair):
                self.assertEqual(run_experiment(1, experiment=experiment), 1)
            folder, = (experiment / "runs").iterdir()
            attempt = folder / "repair/attempt-1"
            verdict = json.loads((attempt / "verification.json").read_text())
            self.assertFalse(verdict["verification_success"])
            self.assertIn("unsupported candidate syntax", (attempt / "defect.txt").read_text())
