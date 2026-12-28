"""Prepare/run review issue #1 in a disposable copy; never apply the result."""

import argparse
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import run_agent
from verifier import write_json
from workflow import Budget, MAX_ATTEMPTS, run_verified
from applications.fitgap.execution_evidence import completed, test_manifest

TARGET = "applications/fitgap/repair_fitgap.py"
CHECKER = ROOT / "regressions/test_fitgap_execution.py"
INPUTS = (TARGET, "applications/fitgap/acceptance_test.py", "run_agent.py", "workflow.py",
          "verifier.py", "run_tasks.py", "tasks.json", "test_verifier.py", "test_workflow.py",
          "applications/fitgap/execution_probe.py", "applications/fitgap/execution_evidence.py")
PROMPT = """修复工程审查的第一个问题：FitGap 验收在测试没有实际完整执行时错误通过。
只修改 applications/fitgap/repair_fitgap.py，保持现有入口、接口及输出兼容。
必须验证测试完成证据、实际执行数量与通过状态：固定验收必须完整通过 5 项，
analysis.tests 必须完整通过预期的全部回归测试；预期数量应来自可信基线或可信发现，
不能从待验证候选自行声明。空输出、导入时 SystemExit(0)、零测试、全部跳过、
部分执行及数量不符均应失败且不生成 fix.patch。不要硬编码本任务夹具的 3 项回归数；
不得信任候选打印的 Ran N tests 和 OK；必须验证框架执行记录和独立可信的测试清单。
真实 FitGap 当前有 355 项，独立夹具有 3 项。保留原有失败反馈、预算与重试流程。
只在当前隔离目录工作，不访问其他项目、认证文件或密钥，不联网，不使用 Git。
不得修改验收文件、原有测试、执行器或 workflow；不得削弱检查、伪造日志或绕过测试。
外部编排器运行独立固定测试；正常完整执行的候选仍必须能够成功并产生补丁。
"""


def snapshot(root):
    """Reject links (including directories) before reading any candidate bytes."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("workspace_not_regular")
    result = {}
    for path in root.rglob("*"):
        if path.is_symlink() or (path.is_file() and path.stat().st_nlink != 1):
            raise ValueError("linked_candidate_file")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def materialise(root, files):
    root.mkdir(parents=True)
    for name, data in files.items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def check(candidate, checker, output):
    """Run frozen outer tests, separately from the editable candidate."""
    workflow_script = output / "run_workflow.py"
    workflow_script.write_text(
        'import unittest\nunittest.main(module=None, argv=["workflow", "-v", "test_verifier", "test_workflow"])\n',
        encoding="utf-8")
    manifests = {
        "contract": test_manifest(checker.read_bytes(), "__main__"),
        "workflow": sum((test_manifest((candidate / f"{module}.py").read_bytes(), module)
                         for module in ("test_verifier", "test_workflow")), []),
    }
    scripts = {"contract": (checker, ["--candidate", str(candidate), "-v"]),
               "workflow": (workflow_script, [])}
    results = {}
    for name, (script, args) in scripts.items():
        report = output / f"{name}-execution.json"
        command = [sys.executable, "-I", "-B", str(ROOT / "applications/fitgap/execution_probe.py"),
                   str(candidate), str(report), str(script), *args]
        try:
            done = subprocess.run(command, cwd=output, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=120, check=False)
            log, code = done.stdout, done.returncode
        except subprocess.TimeoutExpired as exc:
            log, code = (exc.stdout or b"") + b"\nOuter verification timed out\n", 124
        (output / f"{name}.txt").write_bytes(log)
        text = log.decode("utf-8", errors="replace")
        evidence = None
        if report.is_file():
            try:
                evidence = json.loads(report.read_text(encoding="utf-8"))
            except (ValueError, UnicodeError):
                pass
        result = {"exit_code": code, "execution": evidence,
                  "expected_test_ids": manifests[name], "output": text[-16000:]}
        result["passed"] = completed(result, manifests[name])
        result["completed_with_failures"] = completed(result, manifests[name], allow_failures=True)
        results[name] = result
    return results


def run(max_calls=0, *, runs_dir=ROOT / "results/fitgap-verification", baseline_target=None):
    budget = Budget(max_calls)
    runs_dir = runs_dir.resolve()
    runs_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="run-", dir=runs_dir))
    print(f"隔离任务：{folder}", flush=True)
    original = {name: (ROOT / name).read_bytes() for name in INPUTS}
    root_original = original.copy()
    if baseline_target is not None:
        original[TARGET] = baseline_target.resolve().read_bytes()
    checker_bytes = CHECKER.read_bytes()
    checker = folder / "trusted/test_fitgap_execution.py"
    materialise(checker.parent, {checker.name: checker_bytes})
    work = folder / "workspace"
    materialise(work, original)
    pristine = folder / "pristine"
    materialise(pristine, original)
    (folder / "prompt.txt").write_text(PROMPT, encoding="utf-8")
    write_json(folder / "task.json", {
        "id": "fitgap-verification-completion", "allowed_changes": [TARGET],
        "max_calls": max_calls, "max_attempts": MAX_ATTEMPTS,
        "inputs_sha256": {n: hashlib.sha256(b).hexdigest() for n, b in original.items()},
        "checker_sha256": hashlib.sha256(checker_bytes).hexdigest(),
    })
    baseline_dir = folder / "baseline"
    baseline_dir.mkdir()
    baseline = check(pristine, checker, baseline_dir)
    write_json(folder / "baseline.json", baseline)
    if all(result["passed"] for result in baseline.values()):
        write_json(folder / "report.json", {"state": "passed", "reason": "already_verified",
                                            "calls": 0, "patch": None})
        print("基线已通过全部检查，无需调用 Codex。", flush=True)
        return 0
    # A failure is repairable only if all trusted outer tests actually finished,
    # including the positive control. Printed text cannot establish this.
    contract = baseline["contract"]
    reproduced = (contract["completed_with_failures"]
                  and "__main__.ExecutionEvidenceTests.test_five_acceptance_and_all_regression_tests_can_pass"
                  in contract["execution"]["events"]["successes"]
                  and baseline["workflow"]["passed"])
    if not reproduced:
        write_json(folder / "report.json", {"state": "failed", "reason": "baseline_not_reproduced",
                                            "calls": 0, "patch": None})
        return 1

    def execute(attempt, prompt):
        return run_agent.run_agent(work, prompt=prompt, results_dir=attempt, repair=True)

    def verify(attempt, executed):
        verdict = {"verification_success": False, "execution_success": executed}
        if checker.read_bytes() != checker_bytes or CHECKER.read_bytes() != checker_bytes or any(
                (ROOT / name).read_bytes() != data for name, data in root_original.items()):
            return {**verdict, "reason": "trusted_input_changed", "retryable": False}
        try:
            current = snapshot(work)
        except ValueError as exc:
            return {**verdict, "reason": str(exc), "retryable": False}
        changed = {n for n in original.keys() | current.keys() if original.get(n) != current.get(n)}
        if changed - {TARGET} or TARGET not in current:
            return {**verdict, "reason": "change_outside_allowed_files", "retryable": False}
        if not changed:
            return {**verdict, "reason": "no_source_change"}
        # Verify frozen bytes and produce the patch from those SAME bytes.
        candidate = attempt / "candidate"
        materialise(candidate, {**original, TARGET: current[TARGET]})
        actual = check(candidate, checker, attempt)
        ok = all(result["passed"] for result in actual.values())
        if ok:
            patch = "".join(difflib.unified_diff(
                original[TARGET].decode().splitlines(keepends=True),
                current[TARGET].decode().splitlines(keepends=True),
                fromfile=f"a/{TARGET}", tofile=f"b/{TARGET}"))
            (attempt / "change.diff").write_text(patch, encoding="utf-8")
        return {**verdict, "verification_success": ok, "reason": "passed" if ok else "fixed_tests_failed",
                "actual": actual}

    final = run_verified(folder / "repair", PROMPT, execute, verify, budget)
    patch_name = None
    if final["state"] == "passed":
        patch_name = "fix.patch"
        (folder / patch_name).write_bytes(
            (folder / "repair" / f"attempt-{final['attempts']}" / "change.diff").read_bytes())
    write_json(folder / "report.json", {**final, "calls": max_calls - budget.remaining, "patch": patch_name})
    print(f"结果：{final['state']}；报告：{folder / 'report.json'}", flush=True)
    return 0 if final["state"] == "passed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-calls", type=int, choices=range(MAX_ATTEMPTS + 1), default=0)
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "results/fitgap-verification")
    parser.add_argument("--baseline-target", type=Path,
                        help="只读载入待修复的旧版 repair_fitgap.py；其他运行依赖和固定测试仍来自本项目")
    args = parser.parse_args()
    sys.exit(run(args.max_calls, runs_dir=args.runs_dir, baseline_target=args.baseline_target))
