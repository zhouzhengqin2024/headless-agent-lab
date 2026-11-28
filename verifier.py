"""Deterministic verification for project file counts."""

import json
from pathlib import Path
import re

PATTERNS = {"python": "*.py", "tests": "test_*.py"}


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snapshot(root: Path, kind: str) -> list[str]:
    """Count only ordinary files at the project root, without following links."""
    return sorted(p.name for p in root.glob(PATTERNS[kind])
                  if not p.is_symlink() and p.is_file())


def verify_count(root: Path, kind: str, result: Path, baseline: list[str] | None,
                 execution_success: bool) -> dict:
    current = snapshot(root, kind)
    expected = len(baseline) if baseline is not None else None
    raw = actual = None
    try:
        raw = result.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        reason = "missing"
    except (OSError, UnicodeError):
        reason = "unreadable"
    else:
        if re.fullmatch(r"[0-9]{1,18}", raw):
            actual = int(raw)
            reason = "correct" if actual == expected else "incorrect"
        else:
            reason = "unparseable" if raw else "missing"
    if baseline is None or current != baseline:
        reason = "stale"
    return {
        "execution_success": execution_success,
        "verification_success": reason == "correct",
        "reason": reason,
        "expected": expected,
        "actual": actual,
        "actual_text": raw,
        "basis": {"pattern": PATTERNS[kind], "baseline_files": baseline,
                  "current_files": current, "current_count": len(current)},
    }
