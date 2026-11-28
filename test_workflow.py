import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from run_tasks import run_tasks
from workflow import APP_SERVER_DENIED


class WorkflowTests(unittest.TestCase):
    def test_real_verifier_drives_mocked_retry_and_dependency(self):
        self.exercise(["9", "0", "0"], ["a", "a", "b"], expected_code=0)

    def test_retry_limit_blocks_dependent_but_not_independent(self):
        self.exercise(["9", "9", "9", "0"], ["a", "a", "a", "c"], expected_code=1,
                      independent=True)

    def test_shared_budget_stops_retry(self):
        self.exercise(["9"], ["a"], expected_code=1, budget=1)

    def test_startup_denial_does_not_spend_remaining_calls(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = [{"id": task_id, "prompt": "count", "verify": "python"}
                     for task_id in ("first", "second")]
            (root / "tasks.json").write_text(json.dumps(tasks))

            def blocked(project_dir, *, prompt, results_dir):
                (results_dir / "stderr.txt").write_text(f"Error: {APP_SERVER_DENIED} (os error 1)\n")
                return 1

            with patch("run_tasks.run_agent", side_effect=blocked) as cli:
                self.assertEqual(run_tasks(root), 1)
                cli.assert_called_once()
            batch, = (root / "results/tasks").iterdir()
            self.assertEqual(json.loads((batch / "summary.json").read_text())["calls"], 1)
            for task, state in [("first", "blocked"), ("second", "skipped")]:
                final = json.loads((batch / task / "final_status.json").read_text())
                self.assertEqual((final["state"], final["reason"]), (state, "environment_blocked"))

    def exercise(self, answers, expected_calls, *, expected_code, independent=False, budget=5):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = [{"id": "a", "prompt": "count_a", "verify": "python"},
                     {"id": "b", "prompt": "count_b", "verify": "python", "depends_on": ["a"]}]
            if independent:
                tasks.append({"id": "c", "prompt": "count_c", "verify": "python"})
            (root / "tasks.json").write_text(json.dumps(tasks))
            calls = []

            def execute(project_dir, *, prompt, results_dir):
                index = len(calls)
                task_id = results_dir.parent.name
                calls.append(task_id)
                if task_id == "a" and index > 0:
                    self.assertIn('"actual": 9', prompt)
                    self.assertIn('"expected": 0', prompt)
                (results_dir / "result.txt").write_text(answers[index])
                return 0

            with patch("run_tasks.run_agent", side_effect=execute):
                self.assertEqual(run_tasks(root, max_calls=budget), expected_code)
            self.assertEqual(calls, expected_calls)
            batch, = (root / "results" / "tasks").iterdir()
            for path in batch.glob("*/attempt-*"):
                self.assertTrue((path / "verification.json").is_file())
                self.assertTrue((path / "request.json").is_file())
            first = json.loads((batch / "a/attempt-1/verification.json").read_text())
            self.assertEqual(first["reason"], "incorrect")
            dependent = json.loads((batch / "b/final_status.json").read_text())
            self.assertEqual(dependent["state"], "skipped" if expected_code else "passed")
