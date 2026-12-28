"""Parent-side test manifests and validation, independent of candidate output."""

import ast


def test_manifest(source: bytes, module: str, selected_class: str | None = None) -> list[str]:
    """Static manifest for this project's explicit unittest classes; fail closed.

    Never import candidate dependencies to determine the expected suite. Dynamic
    load_tests/factories and unknown test bases need an explicitly reviewed
    manifest implementation rather than silently accepting fewer tests.
    """
    tree = ast.parse(source)
    if any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "load_tests"
           for node in ast.walk(tree)):
        raise ValueError("dynamic_load_tests_not_supported")
    classes = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        methods = set()
        recognised = False
        for base in node.bases:
            name = base.id if isinstance(base, ast.Name) else (
                base.attr if isinstance(base, ast.Attribute) else "")
            if name in {"TestCase", "SimpleTestCase", "TransactionTestCase"}:
                recognised = True
            elif name in classes:
                methods.update(classes[name])
                recognised = True
        own = {item.name for item in node.body if isinstance(item, ast.FunctionDef)
               and item.name.startswith("test")}
        if own and not recognised:
            raise ValueError(f"unsupported_test_base: {node.name}")
        if recognised:
            classes[node.name] = methods | own
    ids = sorted(f"{module}.{name}.{method}" for name, methods in classes.items()
                 if selected_class is None or selected_class == name for method in methods)
    if not ids:
        raise ValueError("empty_test_manifest")
    return ids


def completed(result: dict, expected: list[str], *, allow_failures=False) -> bool:
    """Require every trusted test identity to start AND stop, exactly once."""
    evidence = result.get("execution")
    if not isinstance(evidence, dict) or not expected or len(set(expected)) != len(expected):
        return False
    try:
        events, runs = evidence["events"], evidence["runs"]
        if (len(runs) != 1 or runs[0]["tests_run"] != len(expected)
                or sorted(events["started"]) != sorted(expected)
                or sorted(events["stopped"]) != sorted(expected)
                or any(events[k] for k in ("errors", "skips", "expected_failures", "unexpected_successes"))):
            return False
        if allow_failures:
            return (result["exit_code"] == evidence["exit_code"] == 1
                    and runs[0]["successful"] is False and bool(events["failures"])
                    and set(events["successes"] + events["failures"]) == set(expected))
        return (result["exit_code"] == evidence["exit_code"] == 0
                and runs[0]["successful"] is True and not events["failures"]
                and sorted(events["successes"]) == sorted(expected))
    except (KeyError, TypeError):
        return False
