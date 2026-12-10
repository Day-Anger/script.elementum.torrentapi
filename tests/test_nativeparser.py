# tests/test_nativeparser.py
"""JacRed Native JSON -> the contract.

The Native API returns a flat array with lowercase field names, so the reading is
different from the Jackett-compatible JSON, but the result must be the same dict. These
tests assert the mapping and the two things that are specific to this API: `languages`
is an array, and there is no MagnetUri field — the magnet is a plain field or nothing.

Run with: py -3 tests/run_all.py
"""
import unittest

import helpers

import jsonparser
import nativeparser

# helpers is imported for its side effect: it puts tests/mock_kodi first on sys.path,
# so `import jsonparser` resolves against the mocks.
helpers.setup_syspath()

CONTRACT_KEYS = set(jsonparser.CONTRACT_KEYS)

HASH = "0123456789abcdef0123456789abcdef01234567"

ITEM = {
    "title": "Матрица / The Matrix (1999) BDRip 1080p",
    "sid": "12345678",
    "tracker": "rutracker",
    "magnet": "magnet:?xt=urn:btih:" + HASH,
    "url": "https://rutracker.org/forum/viewtopic.php?t=12345678",
    "size": 10995116277760,
    "seeders": 50,
    "peers": 10,
    "year": 1999,
    "languages": ["ru", "en"],
}


class NativeParserTest(unittest.TestCase):
    def test_shape_is_the_same_contract(self):
        results = nativeparser.parse([ITEM])
        self.assertEqual(len(results), 1)
        self.assertEqual(set(results[0]), CONTRACT_KEYS)

    def test_lowercase_fields_map_to_the_contract(self):
        result = nativeparser.parse([ITEM])[0]
        self.assertEqual(result["name"], ITEM["title"])
        self.assertIn("rutracker", result["provider"])
        self.assertEqual(result["seeds"], 50)
        self.assertEqual(result["peers"], 10)
        self.assertEqual(result["_size_bytes"], 10995116277760)
        self.assertEqual(result["info_hash"], HASH)
        self.assertEqual(result["_resolution"], "1080p")
        self.assertEqual(result["release_type"], "brrip")

    def test_the_first_language_of_the_array_is_the_main_one(self):
        self.assertEqual(nativeparser.parse([ITEM])[0]["language"], "ru")

    def test_an_empty_language_array_stays_empty(self):
        item = dict(ITEM, languages=[])
        self.assertIsNone(nativeparser.parse([item])[0]["language"])

    def test_the_tracker_page_is_used_when_there_is_no_magnet(self):
        item = {k: v for k, v in ITEM.items() if k != "magnet"}
        result = nativeparser.parse([item])[0]
        self.assertEqual(result["uri"], ITEM["url"])

    def test_an_item_without_name_or_link_is_skipped(self):
        self.assertEqual(nativeparser.parse([{"size": 10, "seeders": 1}]), [])

    def test_results_are_deduplicated_by_info_hash(self):
        duplicate = dict(ITEM, title="Duplicate of the same torrent")
        results = nativeparser.parse([ITEM, duplicate])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], ITEM["title"])

    def test_an_empty_payload(self):
        self.assertEqual(nativeparser.parse([]), [])
        self.assertEqual(nativeparser.parse([{}]), [])


if __name__ == "__main__":
    unittest.main()
