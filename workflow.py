"""Bounded execution and verification shared by counting and repair."""

from dataclasses import dataclass
import json
from pathlib import Path
from time import monotonic

from verifier import write_json

MAX_ATTEMPTS = 3
MAX_CALLS = 5
APP_SERVER_DENIED = "failed to initialize in-process app-server client: Operation not permitted"


def startup_blocked(stderr: Path) -> bool:
    try:
        with stderr.open(encoding="utf-8", errors="replace") as stream:
            return any(line.strip().startswith(f"Error: {APP_SERVER_DENIED}") for line in stream)
    except FileNotFoundError:
        return False


@dataclass
class Budget:
    remaining: int = MAX_CALLS
    blocked: bool = False

    def __post_init__(self):
        if not 0 <= self.remaining <= MAX_CALLS:
            raise ValueError(f"调用预算必须在 0 到 {MAX_CALLS} 之间")

    def take(self) -> bool:
        if self.remaining == 0 or self.blocked:
            return False
        self.remaining -= 1
        return True


def model_usage(events: Path) -> dict | None:
    if not events.is_file():
        return None
    with events.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "turn.completed":
                return event.get("usage")
    return None


def run_verified(folder, prompt, execute, verify, budget: Budget, *, max_attempts=MAX_ATTEMPTS):
    """Execute, independently verify, and feed the actual failure into the next attempt."""
    if not 1 <= max_attempts <= MAX_ATTEMPTS:
        raise ValueError("每个任务最多运行三轮")
    folder.mkdir()
    final = {"state": "failed", "attempts": 0, "reason": "budget_exhausted",
             "execution_success": None, "verification_success": None}
    feedback = None
    for number in range(1, max_attempts + 1):
        if not budget.take():
            final["state"] = "skipped" if number == 1 else "failed"
            final["reason"] = "environment_blocked" if budget.blocked else "budget_exhausted"
            break
        attempt = folder / f"attempt-{number}"
        attempt.mkdir()
        write_json(attempt / "request.json", {"attempt": number, "feedback": feedback})
        request = prompt if feedback is None else f"{prompt}\n\n上一轮独立验证失败：\n{feedback}"
        started = monotonic()
        try:
            code = execute(attempt, request)
        except OSError as exc:
            code = 1
            (attempt / "stderr.txt").write_text(str(exc), encoding="utf-8")
            write_json(attempt / "status.json", {"success": False, "returncode": None,
                                                "error": str(exc)})
        verdict = verify(attempt, code == 0)
        write_json(attempt / "verification.json", verdict)
        success = code == 0 and verdict["verification_success"]
        write_json(attempt / "attempt.json", {
            "seconds": round(monotonic() - started, 3), "exit_code": code,
            "usage": model_usage(attempt / "events.jsonl"),
        })
        final.update(state="passed" if success else "failed", attempts=number,
                     reason="verified" if success else ("execution_failed" if code else "verification_failed"),
                     execution_success=code == 0, verification_success=verdict["verification_success"])
        if success:
            break
        if code != 0 and startup_blocked(attempt / "stderr.txt"):
            budget.blocked = True
            final.update(state="blocked", reason="environment_blocked")
            break
        if not verdict.get("retryable", True):
            final["reason"] = verdict["reason"]
            break
        feedback = json.dumps(verdict, ensure_ascii=False)
    write_json(folder / "final_status.json", final)
    return final
