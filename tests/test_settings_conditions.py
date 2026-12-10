# tests/test_settings_conditions.py
"""Conditions in resources/settings.xml, and the protocol select.

`test_settings.py` holds the ids and the offsets. This holds the two things that only
show up when a condition depends on the protocol:

- `visible` and `enable` count settings inside one category, so a condition that points
  before the start of its category never fires. Kodi does not report it: the setting is
  simply always hidden or always shown. That is why a protocol-dependent setting needs a
  hidden copy of the select in its own category.
- the order of the protocol options is the order the code maps them to adapters. A
  settings file that lists them in a different order sends a Torznab server to the JSON
  adapter, and the user sees a protocol they did not choose.

Run with: py -3 tests/run_all.py
"""
import os
import re
import unittest

import helpers

import client

RESOURCES = os.path.join(helpers.REPO_ROOT, "resources")
SETTINGS = os.path.join(RESOURCES, "settings.xml")
PO = os.path.join(RESOURCES, "language", "resource.language.en_gb",
                  "strings.po")
SELECT = helpers.PREFIX + "protocol"
CONDITION = re.compile(r"eq\((-?\d+),[^)]*\)")


def _categories():
    """[(category label, [setting attributes])], as Kodi reads it: the offsets are
    counted inside one category, not across the file."""
    with open(SETTINGS, encoding="utf-8") as fh:
        text = fh.read()
    out = []
    pattern = re.compile(r'<category label="(\d+)">(.*?)</category>', re.DOTALL)
    for label, block in pattern.findall(text):
        settings = [dict(re.findall(r'(\w+)="([^"]*)"', tag))
                    for tag in re.findall(r"<setting[^>]*/>", block)]
        out.append((label, settings))
    return out


def _settings_of(category):
    for label, settings in _categories():
        if label == category:
            return settings
    return []


class ConditionTest(unittest.TestCase):
    def test_every_condition_points_inside_its_own_category(self):
        offenders = []
        for label, settings in _categories():
            for index, setting in enumerate(settings):
                condition = setting.get("visible", "") or setting.get("enable", "")
                match = CONDITION.fullmatch(condition)
                if not match:
                    continue
                target = index + int(match.group(1))
                if not 0 <= target < len(settings):
                    name = setting.get("id") or setting.get("label")
                    offenders.append(f"category {label}: {name} points outside it")
        self.assertEqual(offenders, [])

    def test_a_condition_on_the_protocol_select_stays_in_the_select_category(self):
        """Nothing in the agreed scope depends on the protocol, so no category needs a
        hidden copy of the select. If a protocol-dependent setting is added, this is the
        test that says it has to be in the same category as the select."""
        offenders = []
        for label, settings in _categories():
            for index, setting in enumerate(settings):
                match = CONDITION.fullmatch(setting.get("visible", "")
                                           or setting.get("enable", ""))
                if not match:
                    continue
                target = settings[index + int(match.group(1))]
                if target.get("id") == SELECT and label != "32000":
                    offenders.append(f"category {label}: {setting.get('id')}")
        self.assertEqual(offenders, [])
        self.assertTrue(_settings_of("32000"), "the protocol category must exist")
        self.assertTrue(
            any(setting.get("id") == SELECT for setting in _settings_of("32000")),
            "the protocol select must exist",
        )


class ProtocolSelectTest(unittest.TestCase):
    def test_the_select_default_is_inside_its_options(self):
        for _, settings in _categories():
            for setting in settings:
                if setting.get("type") != "select":
                    continue
                options = setting.get("lvalues", "").split("|")
                self.assertTrue(options)
                self.assertIn(int(setting.get("default", "0")), range(len(options)))

    def test_the_options_are_the_adapters_in_the_order_the_code_maps_them(self):
        """The settings store a position and the code resolves the position to an
        adapter, so the two lists have to be the same list in the same order."""
        strings = helpers.po_entries(PO)
        selects = [setting for setting in _settings_of("32000")
                   if setting.get("type") == "select"]
        self.assertEqual(
            {setting.get("id") for setting in selects},
            {SELECT, SELECT + "_2", SELECT + "_3"},
        )
        for select in selects:
            names = [strings[option][0] for option in select["lvalues"].split("|")]
            self.assertEqual(names, list(client.PROTOCOLS))
        self.assertEqual(len(client.ADAPTERS), len(client.PROTOCOLS))

    def test_the_default_option_is_the_json_adapter(self):
        """The existing contract test asserts `get_client()` returns the JSON adapter,
        so the shipped default has to be the first option."""
        for setting in _settings_of("32000"):
            if setting.get("type") != "select":
                continue
            self.assertEqual(int(setting.get("default", "0")), 0)
        self.assertIs(client.ADAPTERS[0], client.JackettJSONClient)

    def test_the_default_servers_are_the_two_https_instances(self):
        by_id = {setting["id"]: setting for setting in _settings_of("32000")
                 if setting.get("id")}
        prefix = helpers.PREFIX
        self.assertEqual(by_id[prefix + "host"]["default"], "https://jac.red")
        self.assertEqual(by_id[prefix + "host_2"]["default"],
                         "https://jr.maxvol.pro")
        self.assertEqual(by_id[prefix + "host_3"]["default"], "")

    def test_each_server_group_has_an_enable_switch(self):
        by_id = {setting["id"]: setting for setting in _settings_of("32000")
                 if setting.get("id")}
        prefix = helpers.PREFIX
        self.assertEqual(by_id[prefix + "use_server"]["type"], "bool")
        self.assertEqual(by_id[prefix + "use_server"]["default"], "true")
        self.assertEqual(by_id[prefix + "use_server_2"]["type"], "bool")
        self.assertEqual(by_id[prefix + "use_server_2"]["default"], "true")
        self.assertEqual(by_id[prefix + "use_server_3"]["type"], "bool")
        self.assertEqual(by_id[prefix + "use_server_3"]["default"], "false")


SWITCH_OF = {
    "protocol": "use_server",
    "host": "use_server",
    "api_key": "use_server",
    "protocol_2": "use_server_2",
    "host_2": "use_server_2",
    "api_key_2": "use_server_2",
    "protocol_3": "use_server_3",
    "host_3": "use_server_3",
    "api_key_3": "use_server_3",
    "keywords_block": "filter_keywords_enabled",
    "keywords_require": "filter_keywords_enabled",
    "size_include_unknown": "filter_size_enabled",
    "size_min": "filter_size_enabled",
    "size_max": "filter_size_enabled",
    "size_movie_min": "filter_size_enabled",
    "size_movie_max": "filter_size_enabled",
    "size_season_min": "filter_size_enabled",
    "size_season_max": "filter_size_enabled",
    "size_episode_min": "filter_size_enabled",
    "size_episode_max": "filter_size_enabled",
    "include_resolution_4k": "filter_include_resolution_enabled",
    "include_resolution_2k": "filter_include_resolution_enabled",
    "include_resolution_1080p": "filter_include_resolution_enabled",
    "include_resolution_720p": "filter_include_resolution_enabled",
    "include_resolution_480p": "filter_include_resolution_enabled",
    "include_resolution_240p": "filter_include_resolution_enabled",
    "include_resolution_unknown": "filter_include_resolution_enabled",
    "include_release_brrip": "filter_include_release",
    "include_release_webdl": "filter_include_release",
    "include_release_hdrip": "filter_include_release",
    "include_release_hdtv": "filter_include_release",
    "include_release_dvd": "filter_include_release",
    "include_release_h26x": "filter_include_release",
    "include_release_dvdscr": "filter_include_release",
    "include_release_screener": "filter_include_release",
    "include_release_3d": "filter_include_release",
    "include_release_telesync": "filter_include_release",
    "include_release_cam": "filter_include_release",
    "include_release_tvrip": "filter_include_release",
    "include_release_iptvrip": "filter_include_release",
    "include_release_vhsrip": "filter_include_release",
    "include_release_trailer": "filter_include_release",
    "include_release_workprint": "filter_include_release",
    "include_release_line": "filter_include_release",
    "include_release_unknown": "filter_include_release",
}


class DependentRowsTest(unittest.TestCase):
    """Dependent rows are hidden by `visible="eq(-N,true)"` and indented with
    `subsetting="true"`, the same pattern `script.elementum.burst` uses: the row
    follows its toggle in the same group (no separator in between), so the offset
    counts only the toggle and the rows before it."""

    def test_no_setting_is_read_only_by_an_enable_condition(self):
        offenders = []
        for label, settings in _categories():
            for setting in settings:
                if CONDITION.fullmatch(setting.get("enable", "")):
                    name = setting.get("id") or setting.get("label")
                    offenders.append(f"category {label}: {name}")
        self.assertEqual(offenders, [])

    def test_visible_offsets_point_at_a_bool_in_the_same_category(self):
        offenders = []
        for label, settings in _categories():
            for index, setting in enumerate(settings):
                match = re.fullmatch(r"eq\((-?\d+),true\)",
                                     setting.get("visible", ""))
                if not match:
                    continue
                target_index = index + int(match.group(1))
                if not 0 <= target_index < len(settings):
                    offenders.append(
                        f"category {label}: {setting.get('id')} points outside it")
                    continue
                target = settings[target_index]
                if target.get("type") != "bool":
                    offenders.append(
                        f"category {label}: {setting.get('id')} points at "
                        f"{target.get('id') or target.get('label')}, not a bool")
        self.assertEqual(offenders, [])

    def test_server_3_is_separated_from_the_validate_block(self):
        """`Проверить настройки` and the general options are not part of Server 3:
        an anonymous separator has to close the Server 3 group first."""
        settings = _settings_of("32000")
        ids = [setting.get("id") for setting in settings]
        last_server_row = ids.index(helpers.PREFIX + "api_key_3")
        validate_row = ids.index(helpers.PREFIX + "settings_validated")
        between = settings[last_server_row + 1:validate_row + 1]
        self.assertIn("sep", [setting.get("type") for setting in between])

    def test_dependent_rows_are_visible_subsets_of_their_switch(self):
        prefix = helpers.PREFIX
        by_id = {}
        for label, settings in _categories():
            for index, setting in enumerate(settings):
                if setting.get("id"):
                    by_id[setting["id"]] = (settings, index, setting)
        for key, switch in SWITCH_OF.items():
            self.assertIn(prefix + key, by_id, key)
            settings, index, setting = by_id[prefix + key]
            self.assertEqual(setting.get("subsetting"), "true", key)
            match = CONDITION.fullmatch(setting.get("visible", ""))
            self.assertIsNotNone(match, f"{key}: visible={setting.get('visible')}")
            target = settings[index + int(match.group(1))]
            self.assertEqual(target.get("id"), prefix + switch, key)
            self.assertEqual(target.get("type"), "bool", key)


if __name__ == "__main__":
    unittest.main()
