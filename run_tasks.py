"""Run the tasks in tasks.json sequentially using the existing Codex runner."""

import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from run_agent import PROJECT_DIR, run_agent
from verifier import PATTERNS, snapshot, verify_count, write_json
from workflow import Budget, MAX_CALLS, run_verified, startup_blocked


READ_ONLY_INSTRUCTIONS = (
    "只检查当前项目目录，不访问其他项目，不读取密钥或认证文件，不修改任何文件。"
)


def load_tasks(path: Path) -> list[dict]:
    tasks = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("tasks.json 必须是非空任务数组")

    seen_ids = set()
    for index, task in enumerate(tasks, start=1):
        if not isinstance(task, dict):
            raise ValueError(f"第 {index} 个任务必须是对象")
        task_id = task.get("id")
        if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
            raise ValueError(f"第 {index} 个任务的 id 只能包含英文字母、数字、下划线或连字符")
        if task_id.casefold() in seen_ids:
            raise ValueError(f"任务 id 重复：{task_id}")
        prompt = task.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"任务 {task_id} 的 prompt 必须是非空文字")
        kind = task.get("verify")
        if kind is not None and kind not in tuple(PATTERNS):
            raise ValueError(f"任务 {task_id} 的 verify 必须是 python 或 tests")
        dependencies = task.get("depends_on", [])
        if not isinstance(dependencies, list) or any(
            not isinstance(dep, str) or dep.casefold() not in seen_ids for dep in dependencies
        ):
            raise ValueError(f"任务 {task_id} 的依赖必须是列表，且只能引用前面的任务")
        seen_ids.add(task_id.casefold())
    return tasks


def run_tasks(project_dir: Path = PROJECT_DIR, *, max_calls: int = MAX_CALLS) -> int:
    budget = Budget(max_calls)
    project_dir = project_dir.resolve()
    try:
        tasks = load_tasks(project_dir / "tasks.json")
        results = project_dir / "results" / "tasks"
        results.mkdir(parents=True, exist_ok=True)
        batch_dir = Path(mkdtemp(prefix="run-", dir=results))
    except (OSError, ValueError) as exc:
        print(f"无法启动任务批次：{exc}", file=sys.stderr)
        return 1

    print(f"批次结果：{batch_dir}", flush=True)
    completed = {}
    for task in tasks:
        task_id = task["id"]
        folder = batch_dir / task_id
        blocked = [dep for dep in task.get("depends_on", []) if not completed[dep.casefold()]]
        prompt = f"{READ_ONLY_INSTRUCTIONS}\n{task['prompt']}"
        if blocked:
            folder.mkdir()
            final = {"state": "skipped", "reason": "dependency_failed", "blocked_by": blocked}
        elif task.get("verify") is not None:
            kind = task["verify"]
            baseline = snapshot(project_dir, kind)
            final = run_verified(
                folder, prompt,
                lambda attempt, request: run_agent(project_dir, prompt=request, results_dir=attempt),
                lambda attempt, executed: verify_count(project_dir, kind, attempt / "result.txt",
                                                       baseline, executed),
                budget,
            )
        elif budget.take():
            # Preserve the output layout for older, execution-only task definitions.
            folder.mkdir()
            try:
                code = run_agent(project_dir, prompt=prompt, results_dir=folder)
                error = None
            except OSError as exc:
                code, error = 1, str(exc)
            final = {"state": "passed" if code == 0 else "failed",
                     "execution_success": code == 0, "verification_success": None, "error": error}
            if code != 0 and startup_blocked(folder / "stderr.txt"):
                budget.blocked = True
                final.update(state="blocked", reason="environment_blocked")
        else:
            folder.mkdir()
            final = {"state": "skipped",
                     "reason": "environment_blocked" if budget.blocked else "budget_exhausted"}
        if not (folder / "final_status.json").exists():
            write_json(folder / "final_status.json", final)
        completed[task_id.casefold()] = final["state"] == "passed"
    write_json(batch_dir / "summary.json", {"tasks_passed": completed, "calls": max_calls - budget.remaining})
    return 0 if all(completed.values()) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-calls", type=int, choices=range(MAX_CALLS + 1), default=MAX_CALLS)
    sys.exit(run_tasks(max_calls=parser.parse_args().max_calls))
