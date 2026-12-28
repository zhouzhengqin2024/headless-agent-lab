"""Trusted unittest observer. Human-readable output is never completion evidence.

Run before importing a candidate. It records framework callbacks and publishes a
report only after the test command has returned. This is instrumentation, not an
OS security boundary against arbitrary Python code in the same process.
"""

import json
from pathlib import Path
import runpy
import sys
import unittest


def main():
    source, report, script, *args = sys.argv[1:]
    events = {key: [] for key in ("started", "stopped", "successes", "failures", "errors",
                                  "skips", "expected_failures", "unexpected_successes")}
    methods = {"startTest": "started", "stopTest": "stopped", "addSuccess": "successes",
               "addFailure": "failures", "addError": "errors", "addSkip": "skips",
               "addExpectedFailure": "expected_failures", "addUnexpectedSuccess": "unexpected_successes"}
    for method, event in methods.items():
        original = getattr(unittest.TestResult, method)

        def observe(self, test, *values, original=original, event=event):
            events[event].append(test.id())
            return original(self, test, *values)

        setattr(unittest.TestResult, method, observe)
    original_subtest = unittest.TestResult.addSubTest

    def subtest(self, test, subtest, err):
        if err is not None:
            events["failures"].append(test.id())
        return original_subtest(self, test, subtest, err)

    unittest.TestResult.addSubTest = subtest
    runs = []
    original_run = unittest.TextTestRunner.run

    def run(self, suite):
        result = original_run(self, suite)
        runs.append({"tests_run": result.testsRun, "successful": result.wasSuccessful()})
        return result

    unittest.TextTestRunner.run = run
    sys.path.insert(0, source)
    sys.argv = [script, *args]
    code = 0
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    # An uncaught exception or os._exit leaves no complete report (fail closed).
    Path(report).write_text(json.dumps({"events": events, "runs": runs, "exit_code": code}),
                            encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
