"""Run the installed Codex CLI and retain its output using only the standard library."""

import json
from pathlib import Path
import shutil
import subprocess
import sys


PROJECT_DIR = Path(__file__).resolve().parent
TIMEOUT_SECONDS = 1000
PROMPT = "请只回答：我是通过 Python 自动调用的 Codex。"


def run_agent(
    project_dir: Path = PROJECT_DIR,
    *,
    prompt: str = PROMPT,
    results_dir: Path | None = None,
    repair: bool = False,
    timeout_seconds: int | None = None,
) -> int:
    timeout = TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    if timeout <= 0:
        raise ValueError("timeout_seconds 必须大于零")
    project_dir = Path(project_dir).resolve()
    results = results_dir if results_dir is not None else project_dir / "results"
    results.mkdir(exist_ok=True)
    answer = results / "result.txt"
    # Clear the previous answer so it cannot be mistaken for this run's result.
    answer.write_text("", encoding="utf-8")
    status = {"success": False, "returncode": None, "error": None}
    exit_code = 1

    # Stream directly to files: retain complete stdout even on failure/timeout.
    with (results / "events.jsonl").open("wb") as stdout, (
        results / "stderr.txt"
    ).open("wb") as stderr:
        try:
            codex = shutil.which("codex")
            if codex is None:
                raise FileNotFoundError("PATH 中未找到 codex")
            mode = "workspace-write" if repair else "read-only"
            prefix = [codex]
            if repair:
                prefix += [
                    "-a", "never",
                    "-c", "sandbox_workspace_write.writable_roots=[]",
                    "-c", "sandbox_workspace_write.network_access=false",
                    "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                    "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
                ]
            repair_options = ["--ephemeral", "--ignore-user-config"] if repair else []
            completed = subprocess.run(
                [
                    *prefix, "exec", "--skip-git-repo-check",
                    "--sandbox", mode, "--json", *repair_options,
                    "--output-last-message", str(answer), "--", prompt,
                ],
                cwd=project_dir,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                timeout=timeout,
                check=False,
            )
            status["returncode"] = completed.returncode
            if completed.returncode != 0:
                status["error"] = f"Codex 退出码为 {completed.returncode}"
                exit_code = completed.returncode if completed.returncode > 0 else 1
            elif not answer.is_file() or not answer.read_text(encoding="utf-8").strip():
                status["error"] = "Codex 退出码为 0，但最终回答文件不存在或为空"
            else:
                status["success"] = True
                exit_code = 0
        except subprocess.TimeoutExpired:
            status["error"] = f"Codex 超过 {timeout} 秒，已终止"
            exit_code = 124
        except (OSError, UnicodeError) as exc:
            status["error"] = f"{type(exc).__name__}: {exc}"

        if status["error"]:
            stderr.write(("\n" + status["error"] + "\n").encode("utf-8"))

    (results / "status.json").write_text(
        json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("成功：结果已保存到 " + str(results) if status["success"] else
          "失败：" + status["error"] + "；详情见 " + str(results / "stderr.txt"))
    return exit_code


def main() -> int:
    prompt = sys.argv[1] if len(sys.argv) > 1 else PROMPT
    return run_agent(prompt=prompt)


if __name__ == "__main__":
    sys.exit(main())
