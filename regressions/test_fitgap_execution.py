"""Independent contract tests; no Django, FitGap checkout or Codex needed.

Run directly, optionally against an isolated adapter: --candidate /path/to/repo.
The real adapter, workflow and test subprocesses run; only the Codex edit is faked.
The original adapter is RED; the hardened adapter must pass every case.
"""

import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--candidate", type=Path, default=ROOT)
options, unittest_args = parser.parse_known_args()
CANDIDATE = options.candidate.resolve()
sys.path.insert(0, str(CANDIDATE))
spec = importlib.util.spec_from_file_location(
    "fitgap_candidate", CANDIDATE / "applications/fitgap/repair_fitgap.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)

# A small Django-compatible test command, using the UNMODIFIED five trusted
# acceptance tests injected by run_tests. The shim only supplies SimpleTestCase.
MANAGE = '''import sys
import unittest
from analysis.skill_candidates import MODE

label = sys.argv[2]
suite = unittest.defaultTestLoader.loadTestsFromName(label)
acceptance = label.endswith("test_heading_acceptance")
def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test
tests = list(flatten(suite))
if MODE == "zero":
    tests = []
if MODE == "partial" and acceptance:
    tests = tests[:1]
if MODE == "regression_partial" and not acceptance:
    tests = tests[:1]
if globals().get("BASELINE_PARTIAL") and not acceptance:
    tests = tests[:1]
if MODE == "skip" or (MODE == "regression_skip" and not acceptance):
    for test in tests:
        setattr(type(test), test._testMethodName,
                unittest.skip("fixture: skipped")(getattr(type(test), test._testMethodName)))
result = unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(tests))
sys.exit(0 if result.wasSuccessful() else 1)
'''

SERVICES = '''import re
from analysis.skill_candidates import MODE
def extract_skills(text):
    words = re.findall(r"[A-Za-z]+", text)
    known = {"Python", "SQL", "GDPR", "SAP"}
    if MODE == "broken":
        return sorted({w for w in words if w in known or w.isupper()})
    return sorted(set(words) & known)
def compare_skills(cv, jd):
    return {"matched_skills": sorted(set(cv) & set(jd)),
            "missing_skills": sorted(set(jd) - set(cv))}
def calculate_match_score(matched, jd):
    return len(matched) * 100 / len(jd) if jd else 100
'''

REGRESSION = '''import unittest
from analysis.services import extract_skills
class ExistingTests(unittest.TestCase):
    def test_python(self):
        self.assertIn("Python", extract_skills("Python"))
    def test_sql(self):
        self.assertIn("SQL", extract_skills("SQL"))
    def test_empty(self):
        self.assertEqual(extract_skills(""), [])
'''


class ExecutionEvidenceTests(unittest.TestCase):
    def exercise(self, mode, *, baseline_partial=False):
        with TemporaryDirectory(prefix="fitgap-contract-") as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            files = {
                "manage.py": ("BASELINE_PARTIAL = True\n" if baseline_partial else "") + MANAGE,
                "django/__init__.py": "",
                "django/test.py": "from unittest import TestCase as SimpleTestCase\n",
                "analysis/__init__.py": "",
                "analysis/skill_candidates.py": 'MODE = "broken"\n',
                "analysis/services.py": SERVICES,
                "analysis/tests.py": REGRESSION,
            }
            for name, text in files.items():
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            # Local throwaway repository: no remotes or global configuration edits.
            for args in (["init", "-q"], ["add", "."],
                         ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                          "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                          "commit", "-qm", "fixture"]):
                subprocess.run(["git", "-C", str(source), *args], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            before = adapter.file_map(source)
            trusted = adapter.ACCEPTANCE_SOURCE.read_bytes()

            edits = []

            def edit(work, **kwargs):
                edits.append(work)
                path = work / "analysis/skill_candidates.py"
                if mode == "forged_exit":
                    payload = ('import sys\n'
                               'count = 5 if "test_heading_acceptance" in sys.argv[2] else 3\n'
                               'print(f"Ran {count} tests in 0.001s\\n\\nOK")\n'
                               'raise SystemExit(0)\n')
                else:
                    payload = 'raise SystemExit(0)\n' if mode == "exit" else f'MODE = "{mode}"\n'
                path.write_text(payload, encoding="utf-8")
                return 0

            with patch.object(adapter.agent_core, "run_agent", side_effect=edit), \
                    patch.object(adapter.agent_core, "TIMEOUT_SECONDS"), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = adapter.run_repair(source, 1, runs_dir=root / "runs",
                                          python=sys.executable, test_timeout=15)
            folder, = (root / "runs").iterdir()
            report = json.loads((folder / "report.json").read_text())
            baseline = json.loads((folder / "baseline.json").read_text())
            self.assertNotEqual(baseline["acceptance"]["exit_code"], 0)
            self.assertIn("Ran 5 tests", baseline["acceptance"]["output"])
            self.assertIn("REQUIREMENTS", baseline["acceptance"]["output"])
            self.assertEqual(baseline["regression"]["exit_code"], 0)
            self.assertIn(f"Ran {1 if baseline_partial else 3} test", baseline["regression"]["output"])
            self.assertEqual(adapter.file_map(source), before)
            self.assertEqual(adapter.ACCEPTANCE_SOURCE.read_bytes(), trusted)
            if baseline_partial:
                self.assertEqual(edits, [])
                self.assertEqual(report["reason"], "baseline_not_reproduced")
                return code, report, {}, (folder / "fix.patch").exists()
            verdict = json.loads((folder / "repair/attempt-1/verification.json").read_text())
            return code, report, verdict, (folder / "fix.patch").exists()

    def test_incomplete_runs_must_fail_without_patch(self):
        for mode in ("exit", "zero", "skip", "partial", "regression_skip", "regression_partial"):
            with self.subTest(mode=mode):
                code, report, verdict, patch_exists = self.exercise(mode)
                self.assertEqual(
                    (code, report["state"], report["patch"], patch_exists,
                     verdict["verification_success"]),
                    (1, "failed", None, False, False),
                    f"{mode}: incomplete tests accepted: {verdict}")

    def test_five_acceptance_and_all_regression_tests_can_pass(self):
        code, report, verdict, patch_exists = self.exercise("fixed")
        self.assertEqual((code, report["state"], patch_exists), (0, "passed", True))
        for suite, count in (("acceptance", 5), ("regression", 3)):
            self.assertEqual(verdict["actual"][suite]["exit_code"], 0)
            self.assertIn(f"Ran {count} tests", "\n".join(verdict["actual"][suite]["summary"]))

    def test_forged_stdout_is_not_execution_evidence(self):
        code, report, verdict, patch_exists = self.exercise("forged_exit")
        self.assertEqual((code, report["state"], report["patch"], patch_exists),
                         (1, "failed", None, False))
        self.assertFalse(verdict["verification_success"])

    def test_baseline_subset_cannot_define_expected_count(self):
        code, report, _, patch_exists = self.exercise("fixed", baseline_partial=True)
        self.assertEqual((code, report["state"], report["calls"], patch_exists), (1, "failed", 0, False))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], *unittest_args])
