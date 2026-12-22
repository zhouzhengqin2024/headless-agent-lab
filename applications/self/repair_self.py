"""Use the headless agent to repair a defect in its own orchestration code.

Defect (found by the agent's own read-only review): workflow.run_verified does
not contain errors raised by the verify callback. One broken check crashes the
run before final_status.json is written.

The harness repairs a fresh copy of itself. The copy holds only the core files,
never applications/, so the agent cannot see the acceptance test kept here.
Reuses run_agent.run_agent, workflow.run_verified and workflow.Budget unchanged.
"""

import argparse
import difflib
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic

APP_DIR = Path(__file__).resolve().parent
REPO = APP_DIR.parents[1]
sys.path.insert(0, str(REPO))

import run_agent as agent_core  # noqa: E402
from verifier import write_json  # noqa: E402
from workflow import MAX_ATTEMPTS, Budget, run_verified  # noqa: E402

ACCEPTANCE_SOURCE = APP_DIR / "acceptance_test.py"
ACCEPTANCE_TARGET = "test_self_acceptance.py"
ALLOWED_CHANGES = {"workflow.py"}
EXCLUDED_TOP = {"applications", "evidence"}
TEST_TIMEOUT = 120
AGENT_TIMEOUT = 600


def core_files(repo: Path) -> list[str]:
    done = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], check=True,
                          stdout=subprocess.PIPE)
    names = [n for n in done.stdout.decode("utf-8").split("\0") if n]
    return sorted(n for n in names if n.split("/", 1)[0] not in EXCLUDED_TOP)


def copy_files(source: Path, target: Path, names) -> None:
    for name in names:
        src = source / name
        if src.is_file() and not src.is_symlink():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target / name)


def file_map(root: Path) -> dict[str, bytes]:
    files = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if "__pycache__" in rel.parts or path.suffix == ".pyc" or rel.parts[0] in {"results", "experiment"} and "runs" in rel.parts:
            continue
        if path.is_symlink():
            files[rel.as_posix()] = b"<symlink>"
        elif path.is_file():
            files[rel.as_posix()] = path.read_bytes()
    return files


def changes(before: dict, after: dict) -> dict:
    return {"modified": sorted(n for n in before.keys() & after.keys() if before[n] != after[n]),
            "added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys())}


def protected(name: str) -> bool:
    return Path(name).name.startswith("test_") or name.startswith("experiment/fixture/")


def run_suite(source: Path, label: str, output: Path, trusted: bytes | None) -> dict:
    """Run unittest in a fresh copy of `source`; inject the hidden test when given."""
    check = Path(mkdtemp(prefix="verify-", dir=output.parent))
    started = monotonic()
    try:
        shutil.copytree(source, check, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "results", "runs"))
        command = [sys.executable, "-B", "-m", "unittest"]
        if trusted is not None:
            (check / ACCEPTANCE_TARGET).write_bytes(trusted)
            command += ["-v", ACCEPTANCE_TARGET[:-3]]
        try:
            done = subprocess.run(command, cwd=check, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=TEST_TIMEOUT, check=False)
            log, code = done.stdout, done.returncode
        except subprocess.TimeoutExpired as exc:
            log, code = (exc.stdout or b"") + b"\nVerification test timed out.\n", 124
    finally:
        shutil.rmtree(check, ignore_errors=True)
    output.write_bytes(log)
    text = log.decode("utf-8", errors="replace")
    return {"label": label, "exit_code": code, "seconds": round(monotonic() - started, 3),
            "summary": [l for l in text.splitlines() if l.startswith(("Ran ", "OK", "FAILED"))],
            "output": text}


def build_prompt(baseline_output: str) -> str:
    return (
        "当前目录是一个小型 Agent 编排项目（Python 标准库）的独立副本，它用 Codex CLI 修代码，"
        "再用独立检查判断修好没有。\n\n"
        "问题：workflow.py 的 run_verified 调用 verify 回调时没有接住异常。"
        "检查环节一旦出错（比如候选文件读不了），整个编排直接崩溃，"
        "这一轮的 verification.json 和最终的 final_status.json 都写不出来。\n\n"
        "验收标准（外部程序会用你看不到的固定测试检查）：\n"
        "1. verify 抛出 OSError 时，run_verified 不能再向外抛异常；本轮不算通过，"
        "最终 reason 为 \"verification_error\"；final_status.json 和该轮的 verification.json 都要写出。\n"
        "2. 固定测试还会用其他类型的异常和你看不到的情况检查，修复要能推广，不能只针对 OSError。\n"
        "3. 检查出错后如果还有预算，应和普通失败一样可以进入下一轮。\n"
        "4. 现有的全部 test_*.py 必须继续通过。\n\n"
        "限制：只修改 workflow.py，改动尽量小，保持函数签名和现有行为。"
        "不要修改或新增测试文件，不要创建其他文件，不要访问当前目录以外的位置、认证文件或密钥，不要联网。\n\n"
        "修复前固定测试的真实失败输出：\n" + baseline_output[-5000:]
    )


def run_repair(max_calls=MAX_ATTEMPTS, *, runs_dir: Path = APP_DIR / "runs") -> int:
    started = monotonic()
    budget = Budget(max_calls)
    agent_core.TIMEOUT_SECONDS = AGENT_TIMEOUT
    runs_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="run-", dir=runs_dir))
    print(f"实验结果：{folder}", flush=True)

    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], check=True,
                            stdout=subprocess.PIPE, text=True).stdout.strip()
    names = core_files(REPO)
    pristine_dir, work = folder / "pristine", folder / "workspace"
    copy_files(REPO, pristine_dir, names)
    copy_files(REPO, work, names)
    pristine = file_map(pristine_dir)
    trusted = ACCEPTANCE_SOURCE.read_bytes()
    trusted_hash = hashlib.sha256(trusted).hexdigest()
    task = {"target": "headless-agent-lab (self)", "source_commit": commit,
            "acceptance_sha256": trusted_hash, "allowed_changes": sorted(ALLOWED_CHANGES),
            "max_calls": max_calls}
    write_json(folder / "task.json", task)

    baseline = {"acceptance": run_suite(pristine_dir, "acceptance", folder / "before-acceptance.txt", trusted),
                "regression": run_suite(pristine_dir, "regression", folder / "before-regression.txt", None)}
    write_json(folder / "baseline.json", baseline)
    if baseline["acceptance"]["exit_code"] == 0 or baseline["regression"]["exit_code"] != 0:
        report = {"state": "failed", "reason": "baseline_not_reproduced", "calls": 0, "task": task,
                  "seconds": round(monotonic() - started, 3)}
        write_json(folder / "report.json", report)
        write_summary(folder, report, baseline, None)
        print("基线未复现缺陷（或现有测试本身失败），未调用 Codex。详见 baseline.json")
        return 1

    def execute(attempt, prompt):
        return agent_core.run_agent(work, prompt=prompt, results_dir=attempt, repair=True)

    def verify(attempt, executed):
        verdict = {"verification_success": False, "execution_success": executed,
                   "expected": {"acceptance": 0, "regression": 0}, "actual": {}, "changes": None,
                   "basis": {"acceptance_sha256": trusted_hash}}
        if ACCEPTANCE_SOURCE.read_bytes() != trusted:
            verdict.update(reason="trusted_acceptance_test_changed", retryable=False)
            return verdict
        current = file_map(work)
        diff = changes(pristine, current)
        verdict["changes"] = diff
        touched = set(diff["modified"]) | set(diff["added"]) | set(diff["removed"])
        if any(protected(n) for n in touched):
            verdict.update(reason="protected_tests_modified", retryable=False)
            return verdict
        if not diff["modified"]:
            verdict["reason"] = "no_source_change"
            return verdict
        if diff["added"] or diff["removed"] or set(diff["modified"]) - ALLOWED_CHANGES:
            verdict["reason"] = "change_outside_allowed_files"
            return verdict
        (attempt / "change.diff").write_text("".join(
            "".join(difflib.unified_diff(
                pristine[n].decode("utf-8").splitlines(keepends=True),
                current[n].decode("utf-8").splitlines(keepends=True),
                fromfile=f"a/{n}", tofile=f"b/{n}")) for n in diff["modified"]), encoding="utf-8")
        actual = verdict["actual"]
        actual["acceptance"] = run_suite(work, "acceptance", attempt / "acceptance.txt", trusted)
        if actual["acceptance"]["exit_code"] == 0:
            actual["regression"] = run_suite(work, "regression", attempt / "regression.txt", None)
        verdict["verification_success"] = all(
            actual.get(s, {}).get("exit_code") == 0 for s in ("acceptance", "regression"))
        verdict["reason"] = "passed" if verdict["verification_success"] else "fixed_tests_failed"
        for result in actual.values():
            result["output"] = result["output"][-4000:]
        return verdict

    final = run_verified(folder / "repair", build_prompt(baseline["acceptance"]["output"]),
                         execute, verify, budget)
    patch = None
    if final["state"] == "passed":
        patch = folder / "fix.patch"
        shutil.copy2(folder / "repair" / f"attempt-{final['attempts']}" / "change.diff", patch)
    report = {**final, "calls": max_calls - budget.remaining, "task": task,
              "patch": patch.name if patch else None, "seconds": round(monotonic() - started, 3)}
    write_json(folder / "report.json", report)
    write_summary(folder, report, baseline, patch)
    print(("通过：补丁 " + str(patch)) if patch else ("未通过：" + str(final["reason"])))
    print("报告：" + str(folder / "report.md"))
    return 0 if patch else 1


def write_summary(folder: Path, report: dict, baseline: dict, patch: Path | None) -> None:
    import json
    lines = ["# Headless 自我修复报告", "",
             "缺陷：检查环节出错时编排直接崩溃，最终报告写不出来。", "",
             f"- 结果：**{report['state']}**（{report['reason']}）",
             f"- 源仓库提交：`{report['task']['source_commit']}`",
             f"- Codex 调用次数：{report['calls']} / 上限 {report['task']['max_calls']}",
             f"- 总耗时：{report['seconds']} 秒", "", "## 修复前", ""]
    for suite, result in baseline.items():
        lines.append(f"- {suite}：退出码 {result['exit_code']}，" + "；".join(result["summary"]))
    repair = folder / "repair"
    if repair.is_dir():
        lines += ["", "## 每轮尝试", ""]
        for attempt in sorted(repair.glob("attempt-*")):
            vfile = attempt / "verification.json"
            if vfile.is_file():
                v = json.loads(vfile.read_text(encoding="utf-8"))
                runs = "；".join(f"{k} 退出码 {r['exit_code']} {' '.join(r['summary'])}"
                                for k, r in v.get("actual", {}).items())
                lines.append(f"- {attempt.name}：{v['reason']}" + (f"（{runs}）" if runs else ""))
    if patch:
        lines += ["", "## 补丁", "", "```diff", patch.read_text(encoding="utf-8").rstrip(), "```"]
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-calls", type=int, choices=range(MAX_ATTEMPTS + 1), default=MAX_ATTEMPTS)
    sys.exit(run_repair(parser.parse_args().max_calls))
