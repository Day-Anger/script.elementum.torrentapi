# tests/test_settings.py
"""resources/settings.xml must be valid for Kodi and must match the code.

What this catches:

- a numeric setting with a minimum and no maximum: `CSettingInt::CheckValidity`
  compares the value against `m_max`, which is 0, so every value the user enters is
  rejected and the setting silently keeps its default;
- `visible="eq(N,true)"` counts settings, separators included, so inserting one line
  shifts every offset below it and a setting becomes visible at the wrong time;
- an enum default outside its `lvalues`;
- a setting the code never reads, or a key the code reads that the file does not
  define. This is how `size_movies_min` in the file against `size_movie_min` in the
  code was found: the user could set a per-type limit the filter never looked at.

Run with: py -3 tests/run_all.py
"""
import ast
import os
import re
import unittest

import helpers

import core

RESOURCES = os.path.join(helpers.REPO_ROOT, "resources")
PREFIX = helpers.PREFIX

# The functions that read settings, and the value sets for the keys they build at
# runtime. The sets come from the code itself, so the test does not invent names.
SETTING_FUNCTIONS = {"get_setting", "set_setting", "_keywords"}
DYNAMIC = {
    "size_": {"values": ("movie", "season", "episode")},
    "include_resolution_": {"values": list(core.resolutions)},
    "include_release_": {"values": list(core._release_types)},
    "size_include_": {"values": [core.UNKNOWN]},
}


def _settings():
    with open(os.path.join(RESOURCES, "settings.xml"), encoding="utf-8") as fh:
        text = fh.read()
    return [dict(re.findall(r'(\w+)="([^"]*)"', tag))
            for tag in re.findall(r"<setting[^>]*/>", text)]


def _string_parts(node):
    """The literal pieces of `"size_" + method + "_min"`."""
    if isinstance(node, ast.Constant):
        return [node.value]
    if isinstance(node, ast.BinOp):
        return _string_parts(node.left) + _string_parts(node.right)
    return []


def _code_keys():
    keys = set()
    for path in helpers.python_files(helpers.SRC_DIR):
        tree = ast.parse(helpers.read_source(path), filename=path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(
                func, "id", "")
            if called not in SETTING_FUNCTIONS:
                continue
            parts = [part for part in _string_parts(node.args[0])
                     if isinstance(part, str)]
            if not parts:
                continue
            prefix = parts[0]
            rule = DYNAMIC.get(prefix)
            if not rule:
                keys.add(prefix)
                continue
            tail = "".join(parts[1:])
            for value in rule["values"]:
                keys.add(prefix + value + tail)
    return keys


class SettingsTest(unittest.TestCase):
    def test_numeric_settings_have_both_bounds(self):
        offenders = []
        for setting in _settings():
            if setting.get("type") not in ("number", "slider"):
                continue
            if len(setting.get("range", "").split(",")) != 3:
                offenders.append(setting.get("id"))
        self.assertEqual(offenders, [])

    def test_visible_offsets_point_at_a_bool_setting(self):
        settings = _settings()
        offenders = []
        for index, setting in enumerate(settings):
            match = re.fullmatch(r"eq\((-?\d+),true\)", setting.get("visible", ""))
            if not match:
                continue
            target = settings[index + int(match.group(1))]
            if target.get("type") != "bool":
                offenders.append(
                    f"{setting.get('id')}: eq({match.group(1)}) points at "
                    f"{target.get('id') or target.get('label')}, which is not a bool"
                )
        self.assertEqual(offenders, [])

    def test_enum_defaults_are_inside_their_options(self):
        offenders = []
        for setting in _settings():
            if setting.get("type") != "enum":
                continue
            options = setting.get("lvalues", "").split("|")
            if not options or int(setting.get("default", "0")) >= len(options):
                offenders.append(setting.get("id"))
        self.assertEqual(offenders, [])

    def test_settings_and_code_read_the_same_keys(self):
        defined = {setting["id"] for setting in _settings() if setting.get("id")}
        read = {PREFIX + key for key in _code_keys()}
        offenders = {}
        if read - defined:
            offenders["not in settings.xml"] = sorted(read - defined)
        if defined - read:
            offenders["never read by the code"] = sorted(defined - read)
        self.assertEqual(offenders, {})


if __name__ == "__main__":
    unittest.main()
