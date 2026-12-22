"""考题：检查环节出错时，编排不能崩溃，必须写出最终报告。

这个文件由编排器保管，不放进代理的工作目录。每次验证时才把它复制到
候选副本的根目录，以 test_self_acceptance.py 的名字运行。
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workflow import Budget, run_verified


def codex_ok(attempt, prompt):
    """假装 Codex 正常结束（退出码 0）。"""
    return 0


def broken_checker(attempt, executed):
    """假装检查环节自己出了错，比如候选文件读不了。"""
    raise OSError("候选文件无法读取")


class VerifierErrorTests(unittest.TestCase):
    def test_checker_error_still_writes_final_report(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "task"
            # 1. 运行一次：Codex 正常，但检查环节报错。这里不应该抛出异常。
            final = run_verified(folder, "修 bug", codex_ok, broken_checker, Budget(1),
                                 max_attempts=1)
            # 2. 不能算通过，原因要写清楚是检查出错。
            self.assertNotEqual(final["state"], "passed")
            self.assertEqual(final["reason"], "verification_error")
            # 3. 最终报告和这一轮的检查记录都必须写到磁盘上。
            saved = json.loads((folder / "final_status.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["reason"], "verification_error")
            self.assertTrue((folder / "attempt-1" / "verification.json").is_file())


class HeldOutVerifierErrorTests(unittest.TestCase):
    """代理在任务说明里看不到这些情况：修复要能推广，不能只接住 OSError。"""

    def test_other_checker_errors_are_also_contained(self):
        def bad_value(attempt, executed):
            raise ValueError("测试输出无法解析")

        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "task"
            final = run_verified(folder, "修 bug", codex_ok, bad_value, Budget(1),
                                 max_attempts=1)
            self.assertEqual(final["reason"], "verification_error")
            self.assertTrue((folder / "final_status.json").is_file())

    def test_checker_error_then_success_uses_the_retry(self):
        outcomes = iter([OSError("暂时读不到"), None])

        def flaky(attempt, executed):
            error = next(outcomes)
            if error:
                raise error
            return {"verification_success": True, "reason": "passed"}

        with TemporaryDirectory() as tmp:
            final = run_verified(Path(tmp) / "task", "修 bug", codex_ok, flaky, Budget(2))
            self.assertEqual((final["state"], final["attempts"]), ("passed", 2))


if __name__ == "__main__":
    unittest.main()
