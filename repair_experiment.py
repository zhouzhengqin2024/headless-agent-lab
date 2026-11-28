"""Reproduce and verify an artificial free-shipping boundary defect."""

import argparse
import difflib
import hashlib
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic

from run_agent import PROJECT_DIR, run_agent
from verifier import write_json
from workflow import Budget, MAX_ATTEMPTS, run_verified

EXPERIMENT = PROJECT_DIR / "experiment"
FIXTURE = EXPERIMENT / "fixture"
TEST_TIMEOUT = 10


def run_check(candidate, checker_source, suite, output):
    started = monotonic()
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-", str(candidate), suite],
            input=checker_source,
            cwd=output.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=TEST_TIMEOUT, check=False,
        )
        log, code = done.stdout, done.returncode
    except subprocess.TimeoutExpired as exc:
        log, code = (exc.stdout or b"") + b"\nVerification test timed out.\n", 124
    output.write_bytes(log)
    return {"exit_code": code, "seconds": round(monotonic() - started, 3),
            "output": log.decode("utf-8", errors="replace")}


def run_experiment(max_calls=MAX_ATTEMPTS, *, experiment=EXPERIMENT):
    budget = Budget(max_calls)
    base = experiment / "runs"
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="run-", dir=base))
    print(f"实验结果：{folder}", flush=True)
    work = folder / "workspace"
    work.mkdir()
    candidate = work / "shipping.py"
    template = FIXTURE / candidate.name
    checker = FIXTURE / "check_shipping.py"
    trusted_source = checker.read_bytes()
    trusted_hash = hashlib.sha256(trusted_source).hexdigest()
    before = template.read_text(encoding="utf-8")
    candidate.write_text(before, encoding="utf-8")
    baseline_source = folder / "before.py.txt"
    baseline_source.write_text(before, encoding="utf-8")

    baseline = {suite: run_check(baseline_source, trusted_source, suite, folder / f"before-{suite}.txt")
                for suite in ("defect", "regression")}
    write_json(folder / "baseline.json", baseline)
    if (baseline["defect"]["exit_code"] != 1
            or "AssertionError: 599 != 0" not in baseline["defect"]["output"]
            or baseline["regression"]["exit_code"] != 0):
        write_json(folder / "report.json", {"state": "failed", "reason": "baseline_not_reproduced",
                                            "calls": 0})
        return 1

    def execute(attempt, prompt):
        return run_agent(work, prompt=prompt, results_dir=attempt, repair=True)

    def verify(attempt, executed):
        expected = {"defect": 0, "regression": 0}
        verdict = {"verification_success": False, "execution_success": executed,
                   "expected": expected, "actual": {},
                   "basis": {"checker_sha256": trusted_hash, "timeout_seconds": TEST_TIMEOUT}}
        try:
            checker_unchanged = not checker.is_symlink() and checker.read_bytes() == trusted_source
        except OSError:
            checker_unchanged = False
        if not checker_unchanged:
            verdict.update(reason="trusted_checker_changed", retryable=False)
            return verdict
        if (work.is_symlink() or not work.is_dir() or set(work.iterdir()) != {candidate} or candidate.is_symlink()
                or not candidate.is_file() or candidate.stat().st_nlink != 1):
            verdict["reason"] = "only a regular workspace/shipping.py is allowed"
            return verdict
        try:
            after = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            verdict["reason"] = str(exc)
            return verdict
        verified_source = attempt / "after.py.txt"
        verified_source.write_text(after, encoding="utf-8")
        (attempt / "change.diff").write_text("".join(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile="before/shipping.py", tofile="after/shipping.py",
        )), encoding="utf-8")
        actual = verdict["actual"]
        actual["defect"] = run_check(verified_source, trusted_source, "defect", attempt / "defect.txt")
        if actual["defect"]["exit_code"] == 0:
            actual["regression"] = run_check(verified_source, trusted_source, "regression",
                                             attempt / "regression.txt")
        verdict["verification_success"] = all(
            suite in actual and actual[suite]["exit_code"] == code
            for suite, code in expected.items()
        )
        verdict["reason"] = "passed" if verdict["verification_success"] else "fixed_tests_failed"
        return verdict

    prompt = (
        "这是隔离实验。只在当前工作目录读取和修改 shipping.py，不访问其他目录、"
        "测试文件、认证文件或密钥，不创建其他文件，不运行其他程序。"
        "运费规则：订单小计达到 5000 分（含）免运费，低于 5000 分收 599 分。"
        "保留 shipping_fee 的签名和现有简单写法。外部程序会运行固定测试。"
        "\n独立测试的真实失败：\n" + baseline["defect"]["output"]
    )
    final = run_verified(folder / "repair", prompt, execute, verify, budget)
    write_json(folder / "report.json", {**final, "calls": max_calls - budget.remaining,
                                        "baseline": "baseline.json"})
    return 0 if final["state"] == "passed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-calls", type=int, choices=range(MAX_ATTEMPTS + 1),
                        default=MAX_ATTEMPTS)
    sys.exit(run_experiment(parser.parse_args().max_calls))
