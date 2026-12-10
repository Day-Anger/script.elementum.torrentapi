# tests/test_addon_metadata.py
"""addon.xml metadata is shown in Kodi's UI in the user's language.

The summary and description live in addon.xml, not in strings.po: Kodi picks the
`<summary>` and `<description>` entries by their `lang` attribute. English and Russian
must both be present and non-empty, otherwise the Russian UI silently falls back to
English.

Run with: py -3 tests/run_all.py
"""
import os
import unittest
import xml.etree.ElementTree as ET

import helpers

ADDON_XML = os.path.join(helpers.REPO_ROOT, "addon.xml")


def _metadata(lang):
    root = ET.parse(ADDON_XML).getroot()
    extension = root.find("extension[@point='xbmc.addon.metadata']")
    return {
        tag: [element.text or "" for element in
              extension.findall(f"{tag}[@lang='{lang}']")]
        for tag in ("summary", "description")
    }


class AddonMetadataTest(unittest.TestCase):
    def test_summary_and_description_exist_in_english_and_russian(self):
        for lang in ("en", "ru"):
            metadata = _metadata(lang)
            for tag in ("summary", "description"):
                self.assertEqual(len(metadata[tag]), 1, f"{lang} {tag}")
                self.assertTrue(metadata[tag][0].strip(), f"{lang} {tag} is empty")


if __name__ == "__main__":
    unittest.main()
