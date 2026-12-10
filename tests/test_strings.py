# tests/test_strings.py
"""The localization files must match what the code and the settings actually use.

Three things this catches:

- a `translation(id)` or a settings `label` pointing at an id that is not defined:
  Kodi shows the raw number;
- the two languages defining different sets of ids: the language that is missing an
  entry falls back to the msgid, so the translation is silently absent;
- ids that are defined and never referenced: dead entries that drift from the code.

Run with: py -3 tests/run_all.py
"""
from __future__ import annotations

import ast
import os
import re
import unittest

import helpers

SRC_DIR = helpers.SRC_DIR
RESOURCES = os.path.join(helpers.REPO_ROOT, "resources")
LANGUAGES = ("resource.language.en_gb", "resource.language.ru_ru")


def _referenced_ids():
    ids = set()
    for path in helpers.source_files():
        tree = ast.parse(helpers.read_source(path), filename=path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_translation = (
                (isinstance(func, ast.Name) and func.id == "translation")
                or (isinstance(func, ast.Attribute) and func.attr == "translation")
            )
            if not is_translation or not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant):
                ids.add(str(first.value))

    with open(os.path.join(RESOURCES, "settings.xml"), encoding="utf-8") as fh:
        settings = fh.read()
    for match in re.finditer(r'label="(\d+)"', settings):
        ids.add(match.group(1))
    for match in re.finditer(r'lvalues="([\d|]+)"', settings):
        ids.update(value for value in match.group(1).split("|") if value)
    return ids


def _defined(language):
    return helpers.po_entries(os.path.join(RESOURCES, "language",
                                          language, "strings.po"))


class StringsTest(unittest.TestCase):
    def test_every_referenced_id_is_defined_in_both_languages(self):
        referenced = _referenced_ids()
        missing = {}
        for language in LANGUAGES:
            for ident in sorted(referenced - set(_defined(language))):
                missing.setdefault(language, []).append(ident)
        self.assertEqual(missing, {})

    def test_languages_define_the_same_ids(self):
        self.assertEqual(set(_defined(LANGUAGES[0])), set(_defined(LANGUAGES[1])))

    def test_no_id_is_defined_and_never_used(self):
        referenced = _referenced_ids()
        dead = {}
        for language in LANGUAGES:
            for ident in sorted(set(_defined(language)) - referenced):
                dead.setdefault(language, []).append(ident)
        self.assertEqual(dead, {})

    def test_translations_are_not_empty(self):
        """English msgstr is empty by design: it is the source language."""
        entries = _defined(LANGUAGES[1])
        empty = [ident for ident, (_, msgstr) in sorted(entries.items()) if not msgstr]
        self.assertEqual(empty, [])

    def test_placeholders_match_between_languages(self):
        """A `{}` in the source must be in the translation too, otherwise the
        code's `.format()` produces a message without the value."""
        english = _defined(LANGUAGES[0])
        russian = _defined(LANGUAGES[1])
        mismatched = []
        for ident, (msgid, _) in sorted(english.items()):
            if msgid.count("{}") != russian[ident][1].count("{}"):
                mismatched.append(ident)
        self.assertEqual(mismatched, [])


if __name__ == "__main__":
    unittest.main()
