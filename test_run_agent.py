"""Mocked tests: never launch Codex or make network requests."""

from functools import partial
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import run_agent


class RunAgentTests(unittest.TestCase):
    def test_repair_command_keeps_sandbox_and_uses_experiment_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root / "workspace"
            work.mkdir()
            with (
                patch("run_agent.shutil.which", return_value="/mock/codex"),
                patch("run_agent.subprocess.run", return_value=subprocess.CompletedProcess([], 9)) as cli,
            ):
                self.assertEqual(run_agent.run_agent(work, results_dir=root / "logs", repair=True), 9)
            args, kwargs = cli.call_args
            command = args[0]
            self.assertEqual(command[command.index("--sandbox") + 1], "workspace-write")
            self.assertEqual(command[command.index("-a") + 1], "never")
            self.assertIn("--ignore-user-config", command)
            self.assertIn("--ephemeral", command)
            self.assertEqual(kwargs["cwd"], work)
            self.assertEqual(kwargs["timeout"], 1000)

    def simulate(self, returncode=0, answer="项目包含 Python 脚本。", timeout=False,
                 task=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        results = root / "results"
        results.mkdir()
        (results / "result.txt").write_text("旧回答", encoding="utf-8")
        events = b'{"type":"thread.started"}\n{"type":"turn.completed"}\n'

        def fake_run(command, **kwargs):
            self.assertEqual(command[1:7], [
                "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json",
                "--output-last-message",
            ])
            self.assertEqual(kwargs["timeout"], 1000)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["cwd"], root)
            self.assertFalse(kwargs["check"])
            self.assertEqual(Path(command[7]), results / "result.txt")
            self.assertEqual(command[8:], ["--", run_agent.PROMPT if task is None else task])
            kwargs["stdout"].write(events)
            kwargs["stderr"].write(b"simulated stderr\n")
            if timeout:
                raise subprocess.TimeoutExpired(command, 1000)
            if answer is not None:
                Path(command[7]).write_text(answer, encoding="utf-8")
            return subprocess.CompletedProcess(command, returncode)

        argv = ["run_agent.py"] if task is None else ["run_agent.py", task]
        run_in_temp_dir = partial(run_agent.run_agent, root)
        with (
            patch("run_agent.sys.argv", argv),
            patch("run_agent.run_agent", run_in_temp_dir),
            patch("run_agent.shutil.which", return_value="/mock/codex"),
            patch("run_agent.subprocess.run", side_effect=fake_run) as mocked,
        ):
            code = run_agent.main()
        mocked.assert_called_once()
        self.assertEqual((results / "events.jsonl").read_bytes(), events)
        status = json.loads((results / "status.json").read_text(encoding="utf-8"))
        return code, results, status

    def test_success(self):
        code, results, status = self.simulate()
        self.assertEqual(code, 0)
        self.assertTrue(status["success"])
        self.assertEqual(status["returncode"], 0)
        self.assertEqual((results / "result.txt").read_text(encoding="utf-8"),
                         "项目包含 Python 脚本。")

    def test_custom_task_is_passed_as_one_argument(self):
        code, _, status = self.simulate(task="检查当前项目结构 并简要说明")
        self.assertEqual(code, 0)
        self.assertTrue(status["success"])

    def test_nonzero_exit_is_failure_even_with_answer(self):
        code, results, status = self.simulate(returncode=7)
        self.assertEqual(code, 7)
        self.assertFalse(status["success"])
        self.assertEqual(status["returncode"], 7)
        self.assertIn("7", (results / "stderr.txt").read_text())

    def test_missing_answer_cannot_reuse_old_result(self):
        code, results, status = self.simulate(answer=None)
        self.assertNotEqual(code, 0)
        self.assertFalse(status["success"])
        self.assertEqual((results / "result.txt").read_text(), "")

    def test_timeout_retains_output_and_reports_failure(self):
        code, results, status = self.simulate(timeout=True)
        self.assertEqual(code, 124)
        self.assertFalse(status["success"])
        self.assertIsNone(status["returncode"])
        self.assertIn("1000", (results / "stderr.txt").read_text())

    def test_per_call_timeout_does_not_change_default_and_keeps_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            def timeout(command, **kwargs):
                self.assertEqual(kwargs["timeout"], 37)
                kwargs["stdout"].write(b"before timeout\n")
                raise subprocess.TimeoutExpired(command, 37)

            with patch("run_agent.shutil.which", return_value="/mock/codex"), \
                    patch("run_agent.subprocess.run", side_effect=timeout):
                self.assertEqual(run_agent.run_agent(Path(tmp), timeout_seconds=37), 124)
            self.assertEqual(run_agent.TIMEOUT_SECONDS, 1000)
            results = Path(tmp) / "results"
            self.assertIn("37 秒", (results / "stderr.txt").read_text())
            self.assertEqual((results / "events.jsonl").read_bytes(), b"before timeout\n")


if __name__ == "__main__":
    unittest.main()
