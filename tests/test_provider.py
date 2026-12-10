# tests/test_provider.py
"""Tests for the settings boundary and the search pipeline through the mocks.

The transport is replaced with a recording client, so these tests cover the
query building, filtering and sorting integration without network.
"""

import unittest

import helpers
import xbmcaddon
import xbmcgui

import client
import jackett
import jsonparser


class RecordingClient(client.JackettJSONClient):
    def __init__(self, items):
        super().__init__(helpers.ENV["JACKETT_HOST"], helpers.ENV["JACKETT_API_KEY"])
        self.items = items
        self.query = None
        self.limit = None

    def search(self, query, limit):
        self.query = query
        self.limit = limit
        return jsonparser.parse_results({"Results": self.items}, "/icon.png")


def item(title, info_hash, seeds, size):
    return {
        "Tracker": "rutracker",
        "Title": title,
        "Size": size,
        "Seeders": seeds,
        "Peers": 0,
        "MagnetUri": f"magnet:?xt=urn:btih:{info_hash}",
    }


EPISODE_PAYLOAD = {
    "title": "Some Show",
    "titles": {"source": "Some Show"},
    "year": 2007,
    "season": 1,
    "episode": 3,
    "absolute_number": 3,
    "season_year": 2007,
    "show_year": 2007,
    "season_name": "",
}

ITEMS = [
    item("Some Show (2007) S01E03 720p WEB-DL", "a" * 40, 5, 700000000),
    item("Some Show (2007) S01E03 1080p WEB-DL", "b" * 40, 2, 1500000000),
    # wrong season
    item("Some Show (2007) S02E03 720p WEB-DL", "c" * 40, 10, 700000000),
    # no seeds
    item("Some Show (2007) S01E03 720p WEB-DL", "d" * 40, 0, 700000000),
]


class SettingsTest(unittest.TestCase):
    def setUp(self):
        helpers.setup_syspath()
        xbmcaddon._reset_all()
        xbmcgui._reset_all()
        xbmcaddon._set_settings(helpers.DEFAULT_SETTINGS)

    def test_rejects_host_without_scheme(self):
        xbmcaddon._set_settings({helpers.PREFIX + "host": "jac.red"})
        self.assertIsNone(jackett.get_client())
        self.assertTrue(xbmcgui.notifications, "the user must be notified")

    def test_rejects_empty_api_key(self):
        xbmcaddon._set_settings({helpers.PREFIX + "api_key": ""})
        self.assertIsNone(jackett.get_client())
        self.assertTrue(xbmcgui.notifications)

    def test_builds_client_from_settings(self):
        cli = jackett.get_client()
        self.assertIsInstance(cli, client.JackettJSONClient)
        self.assertEqual(cli.host, helpers.ENV["JACKETT_HOST"].rstrip("/"))
        self.assertEqual(cli.api_key, helpers.ENV["JACKETT_API_KEY"])

    def test_validate_client_survives_a_none_client(self):
        # The original crash: 'NoneType' object has no attribute 'close_session'.
        xbmcaddon._set_settings({helpers.PREFIX + "host": ""})
        jackett.validate_client()
        self.assertTrue(xbmcgui.notifications)


class PipelineTest(unittest.TestCase):
    def setUp(self):
        helpers.setup_syspath()
        xbmcaddon._reset_all()
        xbmcgui._reset_all()
        xbmcaddon._set_settings(helpers.DEFAULT_SETTINGS)
        self.recorder = RecordingClient(ITEMS)
        self._original_get_client = jackett.get_client
        jackett.get_client = lambda: self.recorder

    def tearDown(self):
        jackett.get_client = self._original_get_client

    def test_season_and_episode_go_into_the_query(self):
        results = jackett.search(dict(EPISODE_PAYLOAD), "episode")
        self.assertEqual(self.recorder.query, "Some Show 2007 S01E03")
        self.assertEqual(self.recorder.limit, 20)
        # wrong season and no-seed items are filtered out; balanced sort keeps
        # 720p/5 seeds first
        self.assertEqual([r["info_hash"] for r in results], ["a" * 40, "b" * 40])

    def test_max_results_limits_the_output(self):
        xbmcaddon._set_settings({helpers.PREFIX + "max_results": "1"})
        self.assertEqual(len(jackett.search(dict(EPISODE_PAYLOAD), "episode")), 1)

    def test_transport_failure_is_not_silently_empty(self):
        class FailingClient(RecordingClient):
            def search(self, query, limit):
                raise client.JackettError("HTTP 429 Too Many Requests")

        jackett.get_client = lambda: FailingClient(ITEMS)
        self.assertEqual(jackett.search(dict(EPISODE_PAYLOAD), "episode"), [])
        self.assertTrue(
            xbmcgui.notifications, "a failure must be reported, not swallowed"
        )

    def test_transport_failure_reports_the_reason(self):
        """A generic "connection error" tells the user nothing when the server
        returned 429 or the key is wrong."""

        class FailingClient(RecordingClient):
            def search(self, query, limit):
                raise client.JackettError("HTTP 429 Too Many Requests")

        jackett.get_client = lambda: FailingClient(ITEMS)
        jackett.search(dict(EPISODE_PAYLOAD), "episode")
        messages = [message for _, message in xbmcgui.notifications]
        self.assertTrue(any("429" in message for message in messages),
                        f"the notification must carry the reason, got {messages}")


if __name__ == "__main__":
    unittest.main()
