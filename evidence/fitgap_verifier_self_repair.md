# Self-repair experiment: FitGap verification completion

## Problem and outcome

The Headless Agent's read-only self-audit identified a false-positive risk in `applications/fitgap/repair_fitgap.py`: a candidate could be accepted solely because both test processes exited with code 0, even if no tests completed.

| Item | Observed result |
| --- | --- |
| Original regression reproduction | 2 test methods, 6 failing subcases |
| Baseline-only run | `run-87bls1aw`, skipped (0 model calls) |
| Real isolated repair run | `run-8funesbo` |
| State / reason | passed / verified |
| Codex calls / attempts | 1 / 1 |
| Execution / independent verification | true / true |
| Candidate artifact | fix.patch |

The user-provided Mac terminal output is the source of these observations. Raw local reports, test sources and complete test logs were not independently inspected or re-run for this archive.

## Candidate changes

The candidate introduces `ACCEPTANCE_COUNT = 5` and `completed_count(result, baseline_failure=False)`. The latter parses the unittest completion summary, requires a positive test count and plain `OK` with exit code 0 (or a recognized failing baseline), and rejects missing or unexpected summaries. The baseline establishes the expected regression count; both repair test suites must match their expected count before the verifier accepts the patch.

Representative excerpt transcribed from the user's reported patch:

```python
for suite, label, count in (
    ("acceptance", ACCEPTANCE_LABEL, ACCEPTANCE_COUNT),
    ("regression", REGRESSION_LABEL, regression_count),
):
    result = run_tests(python, work, label, attempt / f"{suite}.txt",
                       test_timeout, trusted)
    actual[suite] = result
    if completed_count(result) != count:
        result["verification_error"] = (
            f"Expected Ran {count} tests and plain OK with exit code 0"
        )
        break
else:
    verdict["verification_success"] = True
```

## Delivery status and limitations

- Isolated repair experiment passed on the first call; real retry was not exercised.
- This is an evidence archive, not an application of the candidate patch to the main branch. The original FitGap was not modified.
- The local preparation report noted seven pre-existing test failures involving timeout configuration. Full-suite acceptance remains pending.
- A plausible-looking test summary is not authoritative proof against malicious candidate code; output may be spoofed. A dynamic baseline count can also reflect an incomplete suite. Stronger execution isolation and trusted test inventories remain necessary.
- The separately prepared local regression test and repair entry point must be reviewed and included with the production fix before integration. No raw logs or private local paths are published here.
