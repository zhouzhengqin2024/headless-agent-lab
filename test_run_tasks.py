"""Test task scheduling with a mocked Codex subprocess."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from run_tasks import run_tasks


class RunTasksTests(unittest.TestCase):
    def test_runs_in_order_and_keeps_results_separate_after_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            tasks = [
                {"id": "first", "prompt": "统计 Python 文件"},
                {"id": "second", "prompt": "统计测试文件"},
            ]
            (root / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
            output_dirs = []

            def fake_run(command, *, cwd, stdin, stdout, stderr, timeout, check):
                index = len(output_dirs)
                task = tasks[index]
                self.assertEqual(cwd, root)
                self.assertEqual(timeout, 1000)
                self.assertEqual(command[1:6], [
                    "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json",
                ])
                self.assertTrue(command[-1].endswith(task["prompt"]))
                answer = Path(command[command.index("--output-last-message") + 1])
                self.assertEqual(answer.parent.name, task["id"])
                output_dirs.append(answer.parent)
                stdout.write((json.dumps({"id": task["id"]}) + "\n").encode())
                if index == 0:
                    stderr.write(b"simulated failure\n")
                    return subprocess.CompletedProcess(command, 7)
                answer.write_text("2\n", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0)

            with (
                patch("run_agent.shutil.which", return_value="/mock/codex"),
                patch("run_agent.subprocess.run", side_effect=fake_run) as mocked,
            ):
                self.assertEqual(run_tasks(root), 1)

            self.assertEqual(mocked.call_count, 2)
            first, second = output_dirs
            self.assertNotEqual(first, second)
            for task, output in zip(tasks, output_dirs):
                self.assertEqual(json.loads((output / "events.jsonl").read_text()),
                                 {"id": task["id"]})
            self.assertEqual(json.loads((first / "status.json").read_text()), {
                "success": False, "returncode": 7, "error": "Codex 退出码为 7",
            })
            self.assertIn("simulated failure", (first / "stderr.txt").read_text())
            self.assertEqual((first / "result.txt").read_text(), "")
            self.assertTrue(json.loads((second / "status.json").read_text())["success"])
            self.assertEqual((second / "result.txt").read_text(), "2\n")


if __name__ == "__main__":
    unittest.main()
