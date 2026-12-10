# tests/test_py38_compat.py
"""What runs on Kodi's Python 3.8 at import time.

Kodi 21 on Windows ships Python 3.8 (python3.8.dll next to kodi.exe).
`from __future__ import annotations` defers function and variable annotations, but an
ordinary assignment such as `Result = dict[str, Any]` is evaluated immediately, and on
3.8 it raises `TypeError: 'type' object is not subscriptable` before the provider
registers. This test scans runtime-evaluated positions for subscripted builtins.

Run with: py -3 tests/run_all.py
"""
import ast
import os
import unittest

import helpers

SRC = helpers.SRC_DIR
BUILTINS = {"dict", "list", "tuple", "set", "frozenset", "type"}


def _has_future_annotations(tree):
    for node in ast.walk(tree):
        if (isinstance(node, ast.ImportFrom) and node.module == "__future__"
                and any(alias.name == "annotations" for alias in node.names)):
            return True
    return False


class _RuntimeVisitor(ast.NodeVisitor):
    """Collect builtin generic subscripts that Python 3.8 evaluates at runtime."""

    def __init__(self, future_annotations):
        self.future_annotations = future_annotations
        self.offenders = []

    def _annotation(self, node):
        if node is not None and not self.future_annotations:
            self.visit(node)

    def visit_arg(self, node):
        self._annotation(node.annotation)

    def visit_arguments(self, node):
        for default in node.defaults:
            self.visit(default)
        for default in node.kw_defaults:
            if default is not None:
                self.visit(default)
        for arg in node.posonlyargs + node.args + node.kwonlyargs:
            self._annotation(arg.annotation)
        if node.vararg is not None:
            self._annotation(node.vararg.annotation)
        if node.kwarg is not None:
            self._annotation(node.kwarg.annotation)

    def visit_FunctionDef(self, node):
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.visit(node.args)
        self._annotation(node.returns)
        for stmt in node.body:
            self.visit(stmt)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        self.visit(node.args)
        self.visit(node.body)

    def visit_AnnAssign(self, node):
        self._annotation(node.annotation)
        if node.value is not None:
            self.visit(node.value)

    def visit_Subscript(self, node):
        value = node.value
        if isinstance(value, ast.Name) and value.id in BUILTINS:
            self.offenders.append((node.lineno, value.id))
        self.generic_visit(node)


def _scan(source):
    tree = ast.parse(source)
    visitor = _RuntimeVisitor(_has_future_annotations(tree))
    visitor.visit(tree)
    return visitor.offenders


class Python38RuntimeTest(unittest.TestCase):
    def test_src_has_no_runtime_builtin_generics(self):
        offenders = []
        for name in sorted(os.listdir(SRC)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(SRC, name), encoding="utf-8") as fh:
                source = fh.read()
            for lineno, builtin in _scan(source):
                offenders.append(f"{name}:{lineno}: {builtin}[...] needs Python 3.9+")
        self.assertEqual(offenders, [])

    def test_the_scan_catches_a_module_level_alias(self):
        self.assertEqual(_scan("Result = dict[str, int]\n"), [(1, "dict")])

    def test_future_annotations_keep_annotations_out_of_the_scan(self):
        source = (
            "from __future__ import annotations\n"
            "def f(x: dict[str, int]) -> list[str]:\n"
            "    return []\n"
        )
        self.assertEqual(_scan(source), [])

    def test_without_future_annotations_annotations_are_scanned(self):
        source = "def f(x: dict[str, int]):\n    return x\n"
        self.assertEqual(_scan(source), [(1, "dict")])


if __name__ == "__main__":
    unittest.main()
