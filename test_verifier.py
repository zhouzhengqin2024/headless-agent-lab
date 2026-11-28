import tempfile
from pathlib import Path
import unittest

from verifier import snapshot, verify_count


class VerifierTests(unittest.TestCase):
    def test_answer_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "example.py").touch()
            baseline = snapshot(root, "python")
            result = root / "result.txt"
            for answer, reason in [
                (None, "missing"), ("", "missing"), ("1", "correct"),
                ("9", "incorrect"), ("there is one", "unparseable"),
            ]:
                with self.subTest(answer=answer):
                    if answer is not None:
                        result.write_text(answer)
                    evidence = verify_count(root, "python", result, baseline, True)
                    self.assertEqual(evidence["reason"], reason)
                    self.assertEqual(evidence["verification_success"], reason == "correct")
                    self.assertEqual(evidence["expected"], 1)
            result.write_text("1")
            evidence = verify_count(root, "python", result, baseline, False)
            self.assertTrue(evidence["verification_success"])
            self.assertFalse(evidence["execution_success"])

    def test_changed_or_unknown_snapshot_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "old.py").touch()
            baseline = snapshot(root, "python")
            (root / "old.py").rename(root / "new.py")
            result = root / "result.txt"
            result.write_text("1")
            for evidence_base in (baseline, None):
                evidence = verify_count(root, "python", result, evidence_base, True)
                self.assertEqual(evidence["reason"], "stale")
                self.assertFalse(evidence["verification_success"])
