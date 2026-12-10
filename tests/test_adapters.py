# tests/test_adapters.py
"""The protocol interface: which parameters each API accepts, and what it answers.

`search(query, limit)` is the entry point the pipeline uses, so it stays. What differs
per API is `build_params()` and `parse()`. These tests hold the two rules the design
depends on:

- a parameter is sent only when the server advertises it, so a server that ignores
  `season` is not asked to pretend it honoured it;
- without caps the XML adapter sends only what every Torznab server guarantees.

Run with: py -3 tests/run_all.py
"""
import unittest

import helpers

import client

# helpers is imported for its side effect: it puts tests/mock_kodi first on sys.path,
# so `import client` resolves against the mocks. Called explicitly so the dependency is
# visible instead of being an import that nothing uses.
helpers.setup_syspath()

HOST = "http://jacred.example"
KEY = "testkey"

CAPS = {
    "searching": {
        "search": {"available": True, "params": ["q"]},
        "tv-search": {"available": True, "params": ["q", "season", "ep", "imdbid"]},
        "movie-search": {"available": True, "params": ["q", "imdbid", "year"]},
    },
    "categories": ["2000", "5000"],
}

PAYLOAD = {
    "query": "Some Show 2007 S01E03",
    "limit": 20,
    "year": 2007,
    "season": 1,
    "episode": 3,
}

WITH_ID = dict(PAYLOAD, imdb_id="tt0133093")


def adapter(cls, payload=PAYLOAD, method="episode", caps_dict=CAPS):
    instance = cls(HOST, KEY)
    instance.prepare(payload, method, caps_dict)
    return instance


class ParamsTest(unittest.TestCase):
    def test_json_sends_the_text_query(self):
        params = adapter(client.JackettJSONClient).build_params(PAYLOAD)
        self.assertEqual(params, {"query": PAYLOAD["query"], "limit": 20})

    def test_json_sends_the_id_alone(self):
        """query + imdbid together narrow the answer instead of widening it."""
        params = adapter(client.JackettJSONClient).build_params(WITH_ID)
        self.assertEqual(params, {"imdbid": "tt0133093", "limit": 20})

    def test_xml_uses_the_type_the_server_advertises(self):
        params = adapter(client.TorznabXMLClient, WITH_ID).build_params(WITH_ID)
        self.assertEqual(params["t"], "tvsearch")
        self.assertEqual(params["season"], 1)
        self.assertEqual(params["ep"], 3)
        self.assertEqual(params["imdbid"], "tt0133093")

    def test_xml_does_not_send_a_parameter_that_is_not_advertised(self):
        """`year` is not in the tv-search list, so a TV request must not carry it."""
        params = adapter(client.TorznabXMLClient, WITH_ID).build_params(WITH_ID)
        self.assertNotIn("year", params)

    def test_xml_without_caps_degrades_to_the_one_guaranteed_form(self):
        """No cache and no server answer: only what every Torznab server guarantees."""

        class NoCapsClient(client.TorznabXMLClient):
            def ensure_caps(self):
                return None

        instance = NoCapsClient(HOST, KEY)
        instance.prepare(PAYLOAD, "episode")
        params = instance.build_params(PAYLOAD)
        self.assertEqual(params, {"t": "search", "q": PAYLOAD["query"], "limit": 20})

    def test_native_replaces_the_query_with_the_id(self):
        params = adapter(client.JacRedNativeClient, WITH_ID).build_params(WITH_ID)
        self.assertEqual(params["search"], "tt0133093")
        self.assertEqual(params["type"], "serial")
        self.assertEqual(params["season"], 1)

    def test_native_does_not_invent_a_limit_parameter(self):
        """The Native API documents no limit; the pipeline caps the results itself."""
        params = adapter(client.JacRedNativeClient).build_params(PAYLOAD)
        self.assertNotIn("limit", params)

    def test_search_still_works_without_prepare(self):
        """The transport tests call search() directly, so the context is optional."""
        instance = client.JackettJSONClient(HOST, KEY)
        self.assertEqual(
            instance.build_params({"query": "x", "limit": 5}),
            {"query": "x", "limit": 5},
        )


class ParseErrorTest(unittest.TestCase):
    def test_a_non_xml_answer_is_reported_not_crashed(self):
        instance = client.TorznabXMLClient(HOST, KEY)
        with self.assertRaises(client.JackettError) as ctx:
            instance.parse(b"<html>502 Bad Gateway</html>")
        self.assertIn("not XML", str(ctx.exception))

    def test_the_accept_header_matches_the_answer_the_adapter_reads(self):
        self.assertEqual(client.JackettJSONClient(HOST, KEY).accept, "application/json")
        self.assertEqual(client.TorznabXMLClient(HOST, KEY).accept, "application/xml")


class UserAgentTest(unittest.TestCase):
    def test_user_agent_is_not_the_blackholed_old_chrome(self):
        """jac.red and jr.maxvol.pro return an empty Results list for Russian queries
        when the User-Agent is the inherited Chrome/106 string; a current Chrome UA
        returns the real results for the same URL. Do not regress to 106."""
        self.assertIn("Mozilla/5.0", client.USER_AGENT)
        self.assertNotIn("Chrome/106", client.USER_AGENT)


if __name__ == "__main__":
    unittest.main()
