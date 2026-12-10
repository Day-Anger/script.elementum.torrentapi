# tests/test_caps.py
"""Caps parsing and the cache.

What is under test is the part the XML adapter depends on: which parameters the server
advertises, and that a cached document is read back without a request. The cache rules
are the ones in the plan — keyed by host and key, invalid on a settings change, TTL as a
safety net, a corrupt file is a miss, no locks.

Run with: py -3 tests/run_all.py
"""
import os
import tempfile
import time
import unittest

import helpers
import xbmcaddon
import xbmcvfs

import caps

CAPS = (
    b'<?xml version="1.0" encoding="utf-8"?>\n<caps>\n'
    b'  <searching>\n'
    b'    <search available="yes" supportedParams="q"/>\n'
    b'    <tv-search available="yes" supportedParams="q,season,ep,imdbid"/>\n'
    b'    <movie-search available="yes" supportedParams="q,imdbid,year"/>\n'
    b'  </searching>\n'
    b'  <categories>\n'
    b'    <category id="2000" name="Movies"/>\n'
    b'    <category id="5000" name="TV"/>\n'
    b'  </categories>\n'
    b'</caps>'
)

HOST = "http://jacred.example"
KEY = "testkey"


class ParseTest(unittest.TestCase):
    def test_supported_params_are_read(self):
        data = caps.parse(CAPS)
        self.assertTrue(caps.supports(data, "tvsearch", "season"))
        self.assertTrue(caps.supports(data, "moviesearch", "imdbid"))
        # `year` is advertised for movie-search only, so a TV request must not send it.
        self.assertFalse(caps.supports(data, "tvsearch", "year"))

    def test_unavailable_type_is_not_supported(self):
        body = (
            b'<caps><searching>'
            b'<tv-search available="no" supportedParams="q,season"/>'
            b'</searching></caps>'
        )
        data = caps.parse(body)
        self.assertFalse(caps.supports(data, "tvsearch", "season"))

    def test_a_non_caps_document_is_not_an_entry(self):
        self.assertIsNone(caps.parse(b"<html>502 Bad Gateway</html>"))
        self.assertIsNone(caps.parse(b"<result><item/></result>"))

    def test_search_type_follows_what_the_server_advertises(self):
        data = caps.parse(CAPS)
        self.assertEqual(caps.search_type(data, "movie"), "moviesearch")
        self.assertEqual(caps.search_type(data, "episode"), "tvsearch")
        # Without caps there is nothing to advertise, and `t=search` is the only
        # thing every Torznab server guarantees.
        self.assertEqual(caps.search_type(None, "episode"), "search")
        self.assertEqual(caps.search_type(data, "general"), "search")


class CacheTest(helpers.AddonTestCase):
    def setUp(self):
        super().setUp()
        # The mock profile is empty by default; a cache test needs a writable directory
        # that does not touch the real profile.
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        xbmcaddon._set_addon_info("profile", self._tmp.name)

    def test_a_written_entry_is_read_back_without_a_request(self):
        caps.store(CAPS, HOST, KEY)
        data = caps.read(HOST, KEY)
        self.assertIsNotNone(data)
        self.assertTrue(caps.supports(data, "tvsearch", "ep"))

    def test_the_key_is_part_of_the_entry(self):
        """A settings change is a different key, so the old entry is not read again."""
        caps.store(CAPS, HOST, KEY)
        self.assertIsNone(caps.read(HOST, "another key"))
        self.assertIsNone(caps.read("http://other.example", KEY))

    def test_a_corrupt_file_is_a_miss_not_a_result(self):
        caps.store(CAPS, HOST, KEY)
        with open(caps.cache_path(HOST, KEY), "w", encoding="utf-8") as fh:
            fh.write('{"searching": ')
        self.assertIsNone(caps.read(HOST, KEY))

    def test_an_entry_without_the_shape_is_a_miss(self):
        with open(caps.cache_path(HOST, KEY), "w", encoding="utf-8") as fh:
            fh.write(f'{{"fetched_at": {int(time.time())}}}')
        self.assertIsNone(caps.read(HOST, KEY))

    def test_an_entry_older_than_the_ttl_is_a_miss(self):
        caps.store(CAPS, HOST, KEY)
        data = caps.read(HOST, KEY)
        data["fetched_at"] = int(time.time()) - caps.TTL - 1
        caps.write(data, HOST, KEY)
        self.assertIsNone(caps.read(HOST, KEY))

    def test_a_missing_directory_is_a_miss_not_a_crash(self):
        self.assertIsNone(caps.read(HOST, KEY))

    def test_a_special_profile_path_is_translated_before_writing(self):
        """Kodi 22 on LibreELEC returns special://profile/... from
        getAddonInfo("profile"); opening that string directly failed with a read-only
        filesystem error, so the caps cache was never written."""
        original = xbmcvfs.translatePath

        def translate(path):
            self.assertTrue(path.startswith("special://profile/"))
            return path.replace("special://profile", self._tmp.name)

        xbmcvfs.translatePath = translate
        self.addCleanup(setattr, xbmcvfs, "translatePath", original)
        xbmcaddon._set_addon_info(
            "profile",
            "special://profile/addon_data/script.elementum.torrentapi/")
        caps.store(CAPS, HOST, KEY)
        self.assertTrue(os.path.exists(caps.cache_path(HOST, KEY)))
        self.assertIsNotNone(caps.read(HOST, KEY))


if __name__ == "__main__":
    unittest.main()
