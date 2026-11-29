"""Use the headless agent to repair one real FitGap defect, verified by fixed tests.

Defect: upper-case section headings and location codes in a job description
(ABOUT US, REQUIREMENTS, UK ...) are discovered as "skills", reported as missing
and dilute the match score.

This adapter reuses the published MVP modules unchanged:
run_agent.run_agent (Codex call), workflow.run_verified (attempts, feedback,
retry) and workflow.Budget (call budget). Only the task setup and the
verification rule live here.
"""

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR.parents[1]))

import run_agent as agent_core  # noqa: E402
from verifier import write_json  # noqa: E402
from workflow import MAX_ATTEMPTS, Budget, run_verified  # noqa: E402

ACCEPTANCE_SOURCE = APP_DIR / "acceptance_test.py"
ACCEPTANCE_TARGET = "analysis/test_heading_acceptance.py"
ACCEPTANCE_LABEL = "analysis.test_heading_acceptance"
REGRESSION_LABEL = "analysis.tests"
ALLOWED_CHANGES = {
    "analysis/skill_candidates.py",
    "analysis/skill_normalisation.py",
    "analysis/skill_catalogue.py",
    "analysis/services.py",
}
PROTECTED = {"analysis/tests.py"}
IGNORED_PARTS = {"__pycache__", ".pytest_cache"}
IGNORED_NAMES = {"db.sqlite3", ".DS_Store"}
DEFAULT_TEST_TIMEOUT = 600
DEFAULT_AGENT_TIMEOUT = 600
SCRUBBED_ENV = ("DATABASE_URL", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DJANGO_SECRET_KEY",
                "DJANGO_DEBUG", "DJANGO_ALLOWED_HOSTS", "PYTHONPATH")


def tracked_files(repo: Path) -> list[str]:
    done = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], check=True,
                          stdout=subprocess.PIPE)
    return sorted(name for name in done.stdout.decode("utf-8").split("\0") if name)


def copy_files(source: Path, target: Path, names) -> None:
    for name in names:
        src = source / name
        if src.is_symlink() or not src.is_file():
            continue
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def file_map(root: Path) -> dict[str, bytes]:
    """Every regular file under root except caches, keyed by POSIX relative path."""
    files = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if IGNORED_PARTS & set(rel.parts) or rel.name in IGNORED_NAMES or path.suffix == ".pyc":
            continue
        if path.is_symlink():
            files[rel.as_posix()] = b"<symlink>"
        elif path.is_file():
            files[rel.as_posix()] = path.read_bytes()
    return files


def changes(pristine: dict, current: dict) -> dict:
    return {
        "modified": sorted(n for n in pristine.keys() & current.keys() if pristine[n] != current[n]),
        "added": sorted(current.keys() - pristine.keys()),
        "removed": sorted(pristine.keys() - current.keys()),
    }


def unified_patch(pristine: dict, current: dict, names) -> str:
    chunks = []
    for name in names:
        chunks.extend(difflib.unified_diff(
            pristine[name].decode("utf-8").splitlines(keepends=True),
            current[name].decode("utf-8").splitlines(keepends=True),
            fromfile=f"a/{name}", tofile=f"b/{name}",
        ))
    return "".join(chunks)


def test_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_tests(python: str, source: Path, label: str, output: Path, timeout: int,
              trusted: bytes) -> dict:
    """Run one Django test label in a fresh copy of `source` with the trusted test injected."""
    check = Path(mkdtemp(prefix="verify-", dir=output.parent))
    try:
        shutil.copytree(source, check, dirs_exist_ok=True, symlinks=True,
                        ignore=shutil.ignore_patterns(*IGNORED_PARTS, *IGNORED_NAMES, "*.pyc"))
        (check / ACCEPTANCE_TARGET).write_bytes(trusted)
        started = monotonic()
        try:
            done = subprocess.run(
                [python, "-B", "manage.py", "test", label, "--noinput", "-v", "1"],
                cwd=check, env=test_env(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, check=False,
            )
            log, code = done.stdout, done.returncode
        except subprocess.TimeoutExpired as exc:
            log, code = (exc.stdout or b"") + b"\nVerification test timed out.\n", 124
    finally:
        shutil.rmtree(check, ignore_errors=True)
    output.write_bytes(log)
    text = log.decode("utf-8", errors="replace")
    return {"label": label, "exit_code": code, "seconds": round(monotonic() - started, 3),
            "summary": [line for line in text.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))],
            "output": text}


def build_prompt(baseline_output: str) -> str:
    return (
        "你在维护一个真实的 Django 项目 FitGap（简历与职位描述的技能差距分析）。"
        "当前目录是它的独立副本。\n\n"
        "业务问题：职位描述中的全大写章节标题和地名缩写被识别成了“技能”，"
        "例如 ABOUT US、KEY RESPONSIBILITIES、REQUIREMENTS:、WHAT WE OFFER、UK-based、US travel。这些只是例子：固定测试还会用你看不到的其他常见章节标题和地名缩写来检查，所以修复必须能推广到同类情况，不能只把例子里的词逐个列出来。"
        "这些词随后被当成缺失技能，拉低匹配分：简历含 Python、SQL，职位要求同样只有 Python、SQL，"
        "却只得到很低的分数。\n\n"
        "验收标准（外部程序会用固定测试检查，你看不到该测试文件）：\n"
        "1. 上述标题词和 UK、US 不再出现在 extract_skills 的结果中，Python、SQL 仍被识别；"
        "此时匹配分应为 100，缺失技能为空。\n"
        "2. 真实的缩写技能必须保留：句子里的 GDPR 要被识别；单独一行的 “GDPR, SAP” 也要识别出 GDPR 和 SAP，"
        "所以不能简单丢弃所有全大写的行。\n"
        "3. analysis/tests.py 中现有的全部测试必须继续通过。\n\n"
        "限制：只修改 analysis/skill_candidates.py、analysis/skill_normalisation.py、"
        "analysis/skill_catalogue.py、analysis/services.py 中真正需要的部分，改动尽量小，保持现有函数签名。"
        "不要修改或新增测试文件，不要创建其他文件，不要访问当前目录以外的位置、认证文件或密钥，不要联网。\n\n"
        "修复前固定测试的真实失败输出：\n" + baseline_output[-6000:]
    )


def run_repair(fitgap: Path, max_calls=MAX_ATTEMPTS, *, runs_dir: Path = APP_DIR / "runs",
               python: str = sys.executable, test_timeout=DEFAULT_TEST_TIMEOUT,
               agent_timeout=DEFAULT_AGENT_TIMEOUT) -> int:
    started = monotonic()
    budget = Budget(max_calls)
    agent_core.TIMEOUT_SECONDS = agent_timeout  # read by run_agent at call time; core file unchanged
    runs_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="run-", dir=runs_dir))
    print(f"实验结果：{folder}", flush=True)

    fitgap = fitgap.resolve()
    commit = subprocess.run(["git", "-C", str(fitgap), "rev-parse", "HEAD"], check=True,
                            stdout=subprocess.PIPE, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(fitgap), "status", "--porcelain"], check=True,
                           stdout=subprocess.PIPE, text=True).stdout.strip()
    names = tracked_files(fitgap)
    pristine_dir, work = folder / "pristine", folder / "workspace"
    copy_files(fitgap, pristine_dir, names)
    copy_files(fitgap, work, names)
    pristine = file_map(pristine_dir)
    trusted = ACCEPTANCE_SOURCE.read_bytes()
    trusted_hash = hashlib.sha256(trusted).hexdigest()
    task = {"target": "FitGap", "source_commit": commit, "source_dirty": bool(dirty),
            "acceptance_test": str(ACCEPTANCE_SOURCE.name), "acceptance_sha256": trusted_hash,
            "acceptance_label": ACCEPTANCE_LABEL, "regression_label": REGRESSION_LABEL,
            "allowed_changes": sorted(ALLOWED_CHANGES), "max_calls": max_calls,
            "test_timeout_seconds": test_timeout, "agent_timeout_seconds": agent_timeout}
    write_json(folder / "task.json", task)

    baseline = {
        "acceptance": run_tests(python, pristine_dir, ACCEPTANCE_LABEL, folder / "before-acceptance.txt",
                                test_timeout, trusted),
        "regression": run_tests(python, pristine_dir, REGRESSION_LABEL, folder / "before-regression.txt",
                                test_timeout, trusted),
    }
    write_json(folder / "baseline.json", baseline)
    if baseline["acceptance"]["exit_code"] == 0 or "REQUIREMENTS" not in baseline["acceptance"]["output"] \
            or baseline["regression"]["exit_code"] != 0:
        report = {"state": "failed", "reason": "baseline_not_reproduced", "calls": 0, "task": task,
                  "seconds": round(monotonic() - started, 3)}
        write_json(folder / "report.json", report)
        write_summary(folder, report, baseline, None)
        print("基线未复现缺陷（或现有测试本身失败），未调用 Codex。详见 baseline.json")
        return 1

    def execute(attempt, prompt):
        return agent_core.run_agent(work, prompt=prompt, results_dir=attempt, repair=True)

    def verify(attempt, executed):
        expected = {"acceptance": 0, "regression": 0}
        verdict = {"verification_success": False, "execution_success": executed,
                   "expected": expected, "actual": {}, "changes": None,
                   "basis": {"acceptance_sha256": trusted_hash, "timeout_seconds": test_timeout}}
        if ACCEPTANCE_SOURCE.read_bytes() != trusted:
            verdict.update(reason="trusted_acceptance_test_changed", retryable=False)
            return verdict
        current = file_map(work)
        diff = changes(pristine, current)
        verdict["changes"] = diff
        touched = set(diff["modified"]) | set(diff["added"]) | set(diff["removed"])
        if touched & PROTECTED:
            verdict.update(reason="protected_tests_modified", retryable=False)
            return verdict
        if not diff["modified"]:
            verdict["reason"] = "no_source_change"
            return verdict
        if diff["added"] or diff["removed"] or set(diff["modified"]) - ALLOWED_CHANGES:
            verdict["reason"] = "change_outside_allowed_files"
            return verdict
        try:
            (attempt / "change.diff").write_text(unified_patch(pristine, current, diff["modified"]),
                                                 encoding="utf-8")
        except UnicodeError as exc:
            verdict["reason"] = f"non_utf8_change: {exc}"
            return verdict
        actual = verdict["actual"]
        actual["acceptance"] = run_tests(python, work, ACCEPTANCE_LABEL, attempt / "acceptance.txt",
                                         test_timeout, trusted)
        if actual["acceptance"]["exit_code"] == 0:
            actual["regression"] = run_tests(python, work, REGRESSION_LABEL, attempt / "regression.txt",
                                             test_timeout, trusted)
        verdict["verification_success"] = all(
            suite in actual and actual[suite]["exit_code"] == code for suite, code in expected.items())
        verdict["reason"] = "passed" if verdict["verification_success"] else "fixed_tests_failed"
        for result in actual.values():  # keep feedback short; full logs are on disk
            result["output"] = result["output"][-4000:]
        return verdict

    final = run_verified(folder / "repair", build_prompt(baseline["acceptance"]["output"]),
                         execute, verify, budget)
    patch = None
    if final["state"] == "passed":
        last = folder / "repair" / f"attempt-{final['attempts']}" / "change.diff"
        patch = folder / "fix.patch"
        shutil.copy2(last, patch)
    report = {**final, "calls": max_calls - budget.remaining, "task": task, "baseline": "baseline.json",
              "patch": patch.name if patch else None, "seconds": round(monotonic() - started, 3)}
    write_json(folder / "report.json", report)
    write_summary(folder, report, baseline, patch)
    print(("通过：补丁 " + str(patch)) if patch else ("未通过：" + str(final["reason"])))
    print("报告：" + str(folder / "report.md"))
    return 0 if final["state"] == "passed" else 1


def write_summary(folder: Path, report: dict, baseline: dict, patch: Path | None) -> None:
    lines = [
        "# FitGap 缺陷修复报告", "",
        "缺陷：职位描述中的全大写标题与地名缩写被识别为技能，拉低匹配分。", "",
        f"- 结果：**{report['state']}**（{report['reason']}）",
        f"- 源仓库提交：`{report['task']['source_commit']}`"
        + ("（工作区有未提交改动）" if report["task"]["source_dirty"] else ""),
        f"- Codex 调用次数：{report['calls']} / 上限 {report['task']['max_calls']}",
        f"- 总耗时：{report['seconds']} 秒", "",
        "## 修复前", "",
    ]
    for suite, result in baseline.items():
        lines.append(f"- {suite}（{result['label']}）：退出码 {result['exit_code']}，"
                     + "；".join(result["summary"]))
    repair = folder / "repair"
    if repair.is_dir():
        lines += ["", "## 每轮尝试", ""]
        for attempt in sorted(repair.glob("attempt-*")):
            verdict_file = attempt / "verification.json"
            if verdict_file.is_file():
                verdict = json.loads(verdict_file.read_text(encoding="utf-8"))
                runs = "；".join(f"{k} 退出码 {v['exit_code']} {' '.join(v['summary'])}"
                                for k, v in verdict["actual"].items())
                lines.append(f"- {attempt.name}：{verdict['reason']}" + (f"（{runs}）" if runs else ""))
    if patch:
        lines += ["", "## 补丁", "", "```diff", patch.read_text(encoding="utf-8").rstrip(), "```", "",
                  "应用到 FitGap：`git -C <FitGap 路径> apply " + str(patch) + "`"]
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fitgap", type=Path, required=True, help="FitGap 本地仓库路径（只读取，不修改）")
    parser.add_argument("--max-calls", type=int, choices=range(MAX_ATTEMPTS + 1), default=MAX_ATTEMPTS)
    parser.add_argument("--python", default=sys.executable, help="已安装 FitGap 依赖的 Python")
    parser.add_argument("--test-timeout", type=int, default=DEFAULT_TEST_TIMEOUT)
    parser.add_argument("--agent-timeout", type=int, default=DEFAULT_AGENT_TIMEOUT)
    args = parser.parse_args()
    return run_repair(args.fitgap, args.max_calls, python=args.python,
                      test_timeout=args.test_timeout, agent_timeout=args.agent_timeout)


if __name__ == "__main__":
    sys.exit(main())
