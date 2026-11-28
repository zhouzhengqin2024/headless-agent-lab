"""Fixed checks run by the orchestrator from outside the candidate workspace."""

import ast
from pathlib import Path
import sys
import unittest


ALLOWED_NODES = {
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.If, ast.Compare,
    ast.Name, ast.Load, ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq, ast.NotEq,
    ast.Return, ast.Constant, ast.Expr, ast.IfExp,
}


def load_candidate(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if len(functions) != 1 or functions[0].name != "shipping_fee":
        raise ValueError("candidate must define exactly one shipping_fee function")
    function = functions[0]
    if function.decorator_list or function.returns or function.args.defaults:
        raise ValueError("candidate cannot use decorators, annotations or defaults")
    for node in ast.walk(tree):
        if type(node) not in ALLOWED_NODES:
            raise ValueError(f"unsupported candidate syntax: {type(node).__name__}")
        if isinstance(node, ast.Name) and node.id != "subtotal_cents":
            raise ValueError("candidate may only read subtotal_cents")
    namespace = {"__builtins__": {}}
    exec(compile(tree, "shipping.py", "exec"), namespace)
    return namespace["shipping_fee"]


def main():
    candidate, suite = sys.argv[1:]
    fee = load_candidate(Path(candidate))

    class Defect(unittest.TestCase):
        def test_free_shipping_starts_at_5000_cents(self):
            self.assertEqual(fee(5000), 0)

    class Regression(unittest.TestCase):
        def test_charge_below_threshold(self):
            self.assertEqual(fee(4999), 599)
            self.assertEqual(fee(0), 599)

        def test_free_above_threshold(self):
            self.assertEqual(fee(5001), 0)
            self.assertEqual(fee(12000), 0)

    checks = unittest.defaultTestLoader.loadTestsFromTestCase(
        Defect if suite == "defect" else Regression
    )
    return 0 if unittest.TextTestRunner(verbosity=2).run(checks).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
