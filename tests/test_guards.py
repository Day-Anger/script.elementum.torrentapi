# tests/test_guards.py
"""Static guards for the hot path.

The addon runs one process per search on devices with a single-core CPU, so the
per-item cost is what a weak box pays. These checks hold the rules in place:

- regex patterns are compiled at module level, never inside a function;
- the contract dict is JSON-serializable, because Elementum serializes the
  results and POSTs them back (`json.dumps(results)` in elementum.provider);
- nothing beyond stdlib and Kodi-native modules is imported — checked by where the
  module resolves, not by a list of banned names — and a module that is used only for
  one call is not imported at module level;
- a call at a dropped log level does not build the message;
- no name that the Kodi Python API removed is used, in the code or in the mocks;
- the two style rules that a reviewer would otherwise have to remember: the first
  line of a file is its path, and every function in `src/` is annotated.

Run with: py -3 tests/run_all.py
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import unittest
from typing import ClassVar

import helpers

import jsonparser

SRC_DIR = helpers.SRC_DIR


def _tree(path):
    return ast.parse(helpers.read_source(path), filename=path)


class RegexGuardTest(unittest.TestCase):
    # calls that go through the re cache on every invocation
    RUNTIME_CALLS: ClassVar[set[str]] = {
        "search", "match", "fullmatch", "split", "findall", "finditer",
        "sub", "subn",
    }

    def test_no_regex_call_inside_a_function(self):
        """Patterns are compiled once.

        Matching inside a function means a per-item cache lookup.
        """
        offenders = {}
        for path in helpers.source_files():
            name = os.path.basename(path)
            tree = _tree(path)
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for call in ast.walk(node):
                    if not isinstance(call, ast.Call):
                        continue
                    func = call.func
                    if (isinstance(func, ast.Attribute)
                            and isinstance(func.value, ast.Name)
                            and func.value.id == "re"
                            and func.attr in self.RUNTIME_CALLS):
                        offenders.setdefault(name, []).append(
                            f"{node.name}(): re.{func.attr}"
                        )
        self.assertEqual(offenders, {})

    def test_pattern_tables_are_compiled(self):
        import core

        self.assertTrue(core._RESOLUTIONS_RE and core._RELEASE_TYPES_RE)
        for entry in core._RESOLUTIONS_RE + core._RELEASE_TYPES_RE:
            self.assertEqual(len(entry), 2)
            self.assertTrue(entry[1] is None or hasattr(entry[1], "search"))


class SerializableContractTest(unittest.TestCase):
    def test_contract_dict_survives_json_dumps(self):
        """Elementum serializes whatever the callback returns."""
        item = {
            "Tracker": "rutracker",
            "Title": "Some Show (2007) S01E03 720p WEB-DL",
            "Size": 700000000,
            "Seeders": 3,
            "Peers": 1,
            "MagnetUri": "magnet:?xt=urn:btih:" + "0" * 40,
        }
        results = jsonparser.parse_results({"Results": [item]}, "/icon.png")
        self.assertEqual(len(results), 1)
        json.dumps(tuple(results))

    def test_no_value_in_the_contract_is_non_serializable(self):
        item = {"Tracker": "x", "Title": "Some Show S01E02 1080p WEB-DL",
                "Size": 1, "Seeders": 1, "InfoHash": "a" * 40}
        result = jsonparser.parse_item(item, "/icon.png")
        for key, value in result.items():
            self.assertIsInstance(value, (str, int, float, type(None)),
                                  f"{key} is {type(value).__name__}")


class NoThirdPartyImportsTest(unittest.TestCase):
    # `elementum` is the host addon's module: Elementum provides it at runtime and
    # addon.xml declares the dependency. It is not something the addon bundles.
    HOST: ClassVar[set[str]] = {"elementum"}

    def test_only_stdlib_and_kodi_modules_are_imported(self):
        """Checked by where the module resolves, not by a list of banned names.

        A deny-list only catches the names someone thought of: `import orjson` passes
        it. Here an import is allowed if it is a Kodi module, the host module that
        addon.xml declares, one of the addon's own files, or something that resolves
        inside the standard library.
        """
        stdlib_dir = os.path.dirname(os.__file__)
        # site-packages sits under the stdlib directory, so it has to be excluded
        # explicitly: otherwise a third-party package resolves "inside the standard
        # library" and the guard passes.
        site_packages = os.path.join(stdlib_dir, "site-packages")

        def in_stdlib(name):
            try:
                spec = importlib.util.find_spec(name)
            except ImportError:
                return False
            origin = getattr(spec, "origin", None) if spec else None
            if origin in ("built-in", "frozen"):
                return True
            resolved = os.path.abspath(origin or "")
            return (resolved.startswith(stdlib_dir)
                    and not resolved.startswith(site_packages))

        own = {os.path.splitext(os.path.basename(path))[0]
               for path in helpers.source_files()}
        offenders = {}
        for path in helpers.source_files():
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module.split(".")[0]] if node.module else []
                else:
                    continue
                for name in names:
                    if name.startswith("xbmc") or name in self.HOST or name in own:
                        continue
                    if not in_stdlib(name):
                        offenders.setdefault(os.path.basename(path), set()).add(name)
        self.assertEqual(offenders, {})

    def test_host_and_key_are_not_hardcoded_in_the_source(self):
        """The host and the API key are settings.

        A literal here would ship a default server.
        """
        offenders = {}
        test_values = (helpers.ENV.get("JACKETT_HOST", ""),
                       helpers.ENV.get("JACKETT_API_KEY", ""))
        for path in helpers.source_files():
            name = os.path.basename(path)
            tree = _tree(path)
            for node in ast.walk(tree):
                if (not isinstance(node, ast.Constant)
                        or not isinstance(node.value, str)):
                    continue
                value = node.value
                if value.startswith(("http://", "https://")) or value in test_values:
                    offenders.setdefault(name, set()).add(value)
        self.assertEqual(offenders, {})


class NoDeprecatedKodiApiTest(unittest.TestCase):
    """Names removed from the Kodi Python API, by the version they went away in.

    The mock modules are scanned too: a mock that still defines a removed name
    lets the code pass tests while failing on a real Kodi.
    """

    REMOVED: ClassVar[dict[str, str]] = {
        "translatePath": "removed in v20, use xbmcvfs.translatePath",
        "makeLegalFilename": "removed, use xbmcvfs",
        "validatePath": "removed, use xbmcvfs",
        "getResolution": "removed in v18",
        "setCoordinateResolution": "removed in v18",
        "setIconImage": "removed",
        "setThumbnailImage": "removed",
        "DialogBusy": "removed in v19, use ActivateWindow(busydialognocancel)",
        "onDatabaseUpdated": "removed in v19, use Monitor().abortRequested()",
        "onDatabaseScanStarted": "removed in v19, use Monitor().abortRequested()",
        "onAbortRequested": "removed in v19, use Monitor().abortRequested()",
        "LOGNOTICE": "removed in v19",
        "LOGSEVERE": "removed in v19",
        "xrange": "Python 2",
        "iteritems": "Python 2",
        "itervalues": "Python 2",
        "iterkeys": "Python 2",
    }

    def test_no_removed_api_name_is_used(self):
        """Checked on identifiers, not on text: a docstring may name the old API."""
        offenders = {}
        for directory in (SRC_DIR, helpers.MOCK_DIR):
            for path in helpers.python_files(directory):
                used = set()
                for node in ast.walk(_tree(path)):
                    if isinstance(node, ast.Attribute):
                        used.add(node.attr)
                    elif isinstance(node, ast.Name):
                        used.add(node.id)
                hits = sorted(used & set(self.REMOVED))
                if hits:
                    offenders[os.path.basename(path)] = [
                        f"{token} ({self.REMOVED[token]})" for token in hits
                    ]
        self.assertEqual(offenders, {})

    # Positional arguments the current API accepts. Passing more is the removed
    # line2/line3 of Dialog and DialogProgress (v19).
    MAX_ARGS: ClassVar[dict[tuple[str, str], int]] = {
        ("Dialog", "ok"): 2,
        ("Dialog", "yesno"): 2,
        ("Dialog", "yesnocustom"): 3,
        ("Dialog", "select"): 2,
        ("Dialog", "input"): 3,
        ("Dialog", "notification"): 5,
        ("DialogProgress", "create"): 2,
        ("DialogProgress", "update"): 2,
        ("DialogProgressBG", "create"): 2,
        ("DialogProgressBG", "update"): 3,
    }

    def test_dialog_calls_take_the_current_number_of_arguments(self):
        offenders = {}
        for path in helpers.source_files():
            name = os.path.basename(path)
            for node in ast.walk(_tree(path)):
                if (not isinstance(node, ast.Call)
                        or not isinstance(node.func, ast.Attribute)):
                    continue
                creator = node.func.value
                if (not isinstance(creator, ast.Call)
                        or not isinstance(creator.func, ast.Attribute)
                        or not isinstance(creator.func.value, ast.Name)
                        or creator.func.value.id != "xbmcgui"):
                    continue
                key = (creator.func.attr, node.func.attr)
                limit = self.MAX_ARGS.get(key)
                if limit is not None and len(node.args) > limit:
                    offenders.setdefault(name, []).append(
                        f"xbmcgui.{key[0]}().{key[1]}: {limit} args allowed, "
                        f"got {len(node.args)}"
                    )
        self.assertEqual(offenders, {})

    def test_logger_uses_warning_not_warn(self):
        """`Logger.warn` is deprecated since Python 3.13."""
        offenders = {}
        for path in helpers.source_files():
            name = os.path.basename(path)
            for node in ast.walk(_tree(path)):
                if (isinstance(node, ast.Attribute)
                        and isinstance(node.value, ast.Name)
                        and node.value.id == "log"
                        and node.attr == "warn"):
                    offenders.setdefault(name, []).append("log.warn")
        self.assertEqual(offenders, {})

class ImportFloorTest(unittest.TestCase):
    """What is imported at module level is what a weak device pays per search.

    Elementum starts a new process for every search, so the import cost is paid on
    every search. Measured on a cold process: `logging` 54 modules / 35 ms,
    `traceback` 49 modules / 30 ms. Both are used for one thing — a level map, and
    `format_exc()` in one handler — so neither belongs at module level.
    """

    FORBIDDEN_AT_MODULE_LEVEL: ClassVar[set[str]] = {"logging", "traceback"}

    def test_heavy_modules_are_not_imported_at_module_level(self):
        offenders = {}
        for path in helpers.source_files():
            for stmt in _tree(path).body:
                if isinstance(stmt, ast.Import):
                    names = [alias.name.split(".")[0] for alias in stmt.names]
                elif isinstance(stmt, ast.ImportFrom):
                    names = [stmt.module.split(".")[0]] if stmt.module else []
                else:
                    continue
                for name in names:
                    if name in self.FORBIDDEN_AT_MODULE_LEVEL:
                        offenders.setdefault(os.path.basename(path), set()).add(name)
        self.assertEqual(offenders, {})


class LazyLogCallTest(unittest.TestCase):
    """A call at a dropped level must not build the message.

    Measured: 0.08 us per call when the level is off, against 4.8 us when the caller
    builds the string with an f-string — on a 1200-item search 0.1 ms against 5.7 ms.
    The format and the arguments are passed separately, so formatting happens only in
    `_emit`. Arguments are still evaluated by the caller; that is the most this guard
    can hold.
    """

    GATED: ClassVar[tuple[str, str]] = ("debug", "info")

    def test_first_argument_is_not_an_f_string(self):
        offenders = {}
        for path in helpers.source_files():
            for node in ast.walk(_tree(path)):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if (not isinstance(func, ast.Attribute)
                        or not isinstance(func.value, ast.Name)
                        or func.value.id != "log"
                        or func.attr not in self.GATED):
                    continue
                if node.args and isinstance(node.args[0], ast.JoinedStr):
                    offenders.setdefault(os.path.basename(path), []).append(
                        f"line {node.lineno}: log.{func.attr}(f\"...\")"
                    )
        self.assertEqual(offenders, {})


class StyleGuardTest(unittest.TestCase):
    """Two rules from AGENTS.md that a reviewer would otherwise have to remember.

    - the first line of every python file is its path;
    - every function has a return annotation and annotated parameters.
    """

    def test_first_line_is_the_file_path(self):
        offenders = {}
        for directory in (SRC_DIR, helpers.TESTS_DIR, helpers.MOCK_DIR):
            for path in helpers.python_files(directory):
                rel = os.path.relpath(path, helpers.REPO_ROOT).replace(os.sep, "/")
                lines = helpers.read_source(path).splitlines()
                # An empty file has no first line: report it as an offender instead of
                # raising IndexError, which would hide which file is empty.
                first = lines[0] if lines else "<empty file>"
                if first != "# " + rel:
                    offenders[rel] = first
        self.assertEqual(offenders, {})

    def test_every_function_is_annotated(self):
        offenders = {}
        for path in helpers.source_files():
            name = os.path.basename(path)
            for node in ast.walk(_tree(path)):
                if not isinstance(node, ast.FunctionDef):
                    continue
                missing = []
                if node.returns is None:
                    missing.append("return")
                for arg in node.args.args:
                    if arg.arg != "self" and arg.annotation is None:
                        missing.append(arg.arg)
                if missing:
                    offenders.setdefault(name, []).append(
                        f"{node.name}: {', '.join(missing)}"
                    )
        self.assertEqual(offenders, {})


if __name__ == "__main__":
    unittest.main()
