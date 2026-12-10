# tests/test_contract.py
"""Contract tests for the normalized result shape and sorting.

The seam is `jsonparser.parse_item()` -> dict and `core.sort_results()`.
Everything downstream (filter.py, Elementum callback) depends only on this shape,
so the tests assert the shape itself, not the transport.
"""

import unittest

import helpers

import core
import jsonparser

# helpers is imported for its side effect: it puts tests/mock_kodi first on sys.path,
# so `import core` resolves against the mocks. Called explicitly so the dependency is
# visible instead of being an import that nothing uses.
helpers.setup_syspath()

CONTRACT_KEYS = {
    "name", "provider", "size", "uri", "seeds", "peers", "info_hash",
    "language", "icon", "_size_bytes", "resolution", "_resolution",
    "release_type",
}

# Live response from http://jac.red/api/v2.0/indexers/status:healthy/results
JACRED_ITEM = {
    "Tracker": "rutracker",
    "Details": "https://rutracker.net/forum/viewtopic.php?t=996687",
    "Title": (
        "Достали / Big Bang (Jeong-woo Park) [2007, Корея, Боевик/Комедия, DVDRip]"
    ),
    "Size": 1524713390,
    "PublishDate": "2017-06-18T18:10:00",
    "Category": [2000],
    "CategoryDesc": "Movies",
    "Seeders": 5,
    "Peers": 0,
    "MagnetUri": "magnet:?xt=urn:btih:bfa7ba8253576f309e92662c25e2b5f72a4bcb59"
                 "&tr=http%3a%2f%2fbt.t-ru.org%2fann%3fmagnet",
    "ffprobe": [{"codec_type": "video", "width": 640, "height": 272}],
    "info": {"quality": 480, "sizeName": "1.42 GB"},
    "jacred": True,
}

# Real Jackett v2 JSON item (TrackerCacheResult): no MagnetUri, hash in InfoHash
JACKETT_ITEM = {
    "Indexer": "torrentlit",
    "Guid": "abc123",
    "Title": "Some Show S01E02 1080p WEB-DL",
    "Size": 700000000,
    "Category": [5000],
    "Seeders": 3,
    "Leechers": 1,
    "InfoHash": "0123456789abcdef0123456789abcdef01234567",
}


class ContractTest(unittest.TestCase):
    def test_shape_is_the_contract(self):
        result = jsonparser.parse_item(JACRED_ITEM)
        self.assertIsNotNone(result)
        self.assertEqual(set(result), CONTRACT_KEYS)

    def test_jacred_fields_map_to_contract(self):
        result = jsonparser.parse_item(JACRED_ITEM)
        self.assertEqual(result["name"], JACRED_ITEM["Title"])
        self.assertIn("rutracker", result["provider"])
        self.assertEqual(result["_size_bytes"], 1524713390)
        self.assertEqual(result["size"], "1.42 GB")
        self.assertEqual(result["seeds"], 5)
        self.assertEqual(result["peers"], 0)
        self.assertEqual(result["uri"], JACRED_ITEM["MagnetUri"])
        self.assertEqual(
            result["info_hash"], "bfa7ba8253576f309e92662c25e2b5f72a4bcb59"
        )
        # DVDRip -> 720p / dvd by the regex tables, unchanged from the reference addon
        self.assertEqual(result["_resolution"], "720p")
        self.assertEqual(result["release_type"], "dvd")

    def test_real_jackett_item_without_magnet_builds_one_from_info_hash(self):
        result = jsonparser.parse_item(JACKETT_ITEM)
        self.assertEqual(
            result["info_hash"], "0123456789abcdef0123456789abcdef01234567"
        )
        self.assertEqual(
            result["uri"],
            "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
        )
        self.assertEqual(result["_resolution"], "1080p")
        self.assertEqual(result["release_type"], "webdl")

    def test_item_without_name_is_skipped(self):
        self.assertIsNone(jsonparser.parse_item({"Size": 10, "Seeders": 1}))

    def test_item_without_any_uri_is_skipped(self):
        self.assertIsNone(jsonparser.parse_item({"Title": "No links here", "Size": 10}))

    def test_dedupes_by_info_hash_keeping_the_first(self):
        first = dict(JACRED_ITEM)
        duplicate = dict(JACRED_ITEM)
        duplicate["Title"] = "Duplicate of the same torrent"
        results = jsonparser.parse_results({"Results": [first, duplicate]})
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], first["Title"])

    def test_empty_payload(self):
        self.assertEqual(jsonparser.parse_results({}), [])
        self.assertEqual(
            jsonparser.parse_results({"Results": [{"Title": "bad", "Size": 1}]}), []
        )

    def test_sort_by_size_compares_bytes_not_display_string(self):
        results = [
            {"name": "small", "size": "900.5 MB", "_size_bytes": 943718400,
             "seeds": 1, "resolution": 3},
            {"name": "large", "size": "1.42 GB", "_size_bytes": 1524713390,
             "seeds": 1, "resolution": 3},
        ]
        self.assertEqual(core.sort_results(results, 2)[0]["name"], "large")

    def test_sort_by_seeds_and_balanced(self):
        results = [
            {"name": "few seeds", "size": "1 GB", "_size_bytes": 1073741824,
             "seeds": 1, "resolution": 3},
            {"name": "many seeds", "size": "1 GB", "_size_bytes": 1073741824,
             "seeds": 50, "resolution": 3},
        ]
        self.assertEqual(core.sort_results(results, 1)[0]["name"], "many seeds")
        self.assertEqual(core.sort_results(results, 3)[0]["name"], "many seeds")

    def test_query_building_keeps_season_zero_and_skips_missing_year(self):
        self.assertEqual(core.build_query("Some Show", None, 0, 3), "Some Show S00E03")
        self.assertEqual(core.build_query("Some Show", 2023), "Some Show 2023")
        self.assertEqual(core.build_query("Some Show"), "Some Show")


if __name__ == "__main__":
    unittest.main()
