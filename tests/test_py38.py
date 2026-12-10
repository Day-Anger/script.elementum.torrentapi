# tests/test_py38.py
"""Static guard for Python 3.8 compatibility of the shipped code.

Kodi builds ship different Python engines, and end users update Kodi on top of
an old install: the interpreter can end up reading a stale 3.8 stdlib tree on a
box that reports a newer version. A single 3.9+ API in shipped code breaks the
addon on those boxes and not on the machine it was developed on, so nothing but
an AST check catches it. Run with: py -3 tests/run_all.py
"""

import ast
import os
import unittest

import helpers

# attribute calls added in 3.9+ (extend on sight)
BANNED_ATTRS = frozenset({
    "removeprefix", "removesuffix",  # 3.9 (str)
    "cache",  # 3.9 (functools)
    "lcm",  # 3.9 (math)
})

# whole modules added in 3.9+
BANNED_MODULES = frozenset({
    "zoneinfo", "graphlib",  # 3.9
})


class Py38CompatTest(unittest.TestCase):
    def test_all_files_parse_under_38_grammar(self):
        # No try/except: ast.parse takes the filename, and SyntaxError reports it
        # together with the line, which is exactly what this test has to say.
        for path in helpers.source_files():
            ast.parse(helpers.read_source(path), filename=path,
                      feature_version=(3, 8))

    def test_no_banned_39_apis(self):
        offenders = []
        for path in helpers.source_files():
            tree = ast.parse(helpers.read_source(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        if root in BANNED_MODULES:
                            offenders.append(
                                f"{os.path.basename(path)}: import {alias.name}"
                            )
                elif isinstance(node, ast.ImportFrom):
                    root = (node.module or "").split(".")[0]
                    if root in BANNED_MODULES:
                        offenders.append(
                            f"{os.path.basename(path)}: from {node.module} import ..."
                        )
                elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRS:
                    offenders.append(f"{os.path.basename(path)}: .{node.attr}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
