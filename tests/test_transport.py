# tests/test_transport.py
"""Transport tests. No network by default.

`urlopen` is replaced with a fake, so the URL building, the response handling and
the error contract are covered on a box with no connection. The live test runs
only when `.env` sets JACKETT_LIVE=1 — the suite must stay runnable offline.

Run with: py -3 tests/run_all.py
"""

import gzip
import io
import unittest
import urllib.error
import urllib.request
import zlib

import helpers
import xbmc

import client
import logger


def make_client():
    return client.JackettJSONClient(
        helpers.ENV["JACKETT_HOST"], helpers.ENV["JACKETT_API_KEY"]
    )


class FakeResponse(io.BytesIO):
    """A response as `urlopen` returns one: body plus headers.

    Real headers are an `email.message.Message`; a dict is enough for the two names
    the client reads, `Content-Encoding` and `Retry-After`.
    """

    def __init__(self, body, headers=None):
        io.BytesIO.__init__(self, body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
        return False


class TransportTest(unittest.TestCase):
    def setUp(self):
        self._real_urlopen = urllib.request.urlopen
        self.requests = []

    def tearDown(self):
        urllib.request.urlopen = self._real_urlopen

    def fake(self, body, code=200, headers=None):
        def urlopen(request, timeout=None):
            self.requests.append((request.full_url, timeout))
            if code >= 400:
                raise urllib.error.HTTPError(
                    request.full_url, code, "Too Many Requests",
                    headers or {}, io.BytesIO(b""),
                )
            return FakeResponse(body, headers)
        urllib.request.urlopen = urlopen

    def test_url_carries_the_key_and_the_query(self):
        cli = make_client()
        fake_body = (
            b'{"Results": [{"Title": "Some Show S01E03 720p WEB-DL", "Size": 1000,'
            b' "Seeders": 1, "Peers": 0, "Tracker": "rutracker",'
            b' "MagnetUri": "magnet:?xt=urn:btih:' + b"a" * 40 + b'"}]}'
        )
        self.fake(fake_body)
        results = cli.search("Some Show 2007 S01E03", 20)
        self.assertEqual(len(results), 1)
        url, timeout = self.requests[0]
        self.assertIn("apikey=" + helpers.ENV["JACKETT_API_KEY"], url)
        self.assertIn("query=Some+Show+2007+S01E03", url)
        self.assertIn("limit=20", url)
        self.assertEqual(
            timeout, client.TIMEOUT, "a request without a timeout is not allowed"
        )

    def test_user_agent_is_sent(self):
        cli = make_client()
        captured = {}

        def urlopen(request, timeout=None):
            # urllib stores header names capitalized ("User-agent"); HTTP names are
            # case-insensitive, so compare them case-insensitively.
            headers = {k.lower(): v for k, v in request.headers.items()}
            captured["ua"] = headers.get("user-agent")
            self.requests.append((request.full_url, timeout))
            return FakeResponse(b'{"Results": []}')

        urllib.request.urlopen = urlopen
        cli.search("x", 5)
        self.assertEqual(captured["ua"], client.USER_AGENT)

    def test_http_error_becomes_a_jackett_error_with_the_status(self):
        cli = make_client()
        self.fake(b"", code=429, headers={"Retry-After": "30"})
        with self.assertRaises(client.JackettError) as ctx:
            cli.search("x", 5)
        self.assertIn("429", str(ctx.exception))
        self.assertIn("Retry-After", str(ctx.exception))

    def test_connection_error_becomes_a_jackett_error(self):
        cli = make_client()

        def urlopen(request, timeout=None):
            raise urllib.error.URLError("no route to host")

        urllib.request.urlopen = urlopen
        with self.assertRaises(client.JackettError):
            cli.search("x", 5)

    def test_non_json_response_is_reported_not_crashed(self):
        cli = make_client()
        self.fake(b"<html>502 Bad Gateway</html>")
        with self.assertRaises(client.JackettError) as ctx:
            cli.search("x", 5)
        self.assertIn("not JSON", str(ctx.exception))

    def test_validate_uses_the_indexers_endpoint(self):
        """The settings check must not use /api/v2.0/server/config.

        JSON-only servers answer 404 there.
        """
        cli = make_client()
        self.fake(b'[{"Name": "rutracker", "ID": "rt", "Configured": true}]')
        self.assertEqual(cli.validate(), 1)
        self.assertIn("/api/v2.0/indexers", self.requests[0][0])
        self.assertNotIn("server/config", self.requests[0][0])

    def test_accept_encoding_is_requested(self):
        """The server compresses when it is asked to.

        On a realistic 1200-item answer that is 300 KB against 80 KB on the wire:
        1.2 s against 0.33 s on a 2 Mbit/s connection, which is an order of magnitude
        more than all the CPU work of a search.
        """
        cli = make_client()
        captured = {}

        def urlopen(request, timeout=None):
            headers = {k.lower(): v for k, v in request.headers.items()}
            captured["encoding"] = headers.get("accept-encoding")
            self.requests.append((request.full_url, timeout))
            return FakeResponse(b'{"Results": []}')

        urllib.request.urlopen = urlopen
        cli.search("x", 5)
        self.assertEqual(captured["encoding"], "gzip")

    def test_gzip_response_is_decompressed_before_parsing(self):
        """`urllib.request` does not handle Content-Encoding, so the client does."""
        cli = make_client()
        body = (
            b'{"Results": [{"Title": "Some Show S01E03 720p WEB-DL", "Size": 1000,'
            b' "Seeders": 1, "Tracker": "rutracker",'
            b' "MagnetUri": "magnet:?xt=urn:btih:' + b"a" * 40 + b'"}]}'
        )
        self.fake(gzip.compress(body), headers={"Content-Encoding": "gzip"})
        results = cli.search("x", 5)
        self.assertEqual(len(results), 1)


class DecompressTest(unittest.TestCase):
    def test_plain_body_is_returned_as_is(self):
        self.assertEqual(client._decompress(b'{"Results": []}', ""), b'{"Results": []}')

    def test_gzip_body_is_decompressed(self):
        body = b'{"Results": []}'
        self.assertEqual(client._decompress(gzip.compress(body), "gzip"), body)

    def test_multi_member_stream_is_read_to_the_end(self):
        """A server may concatenate gzip members.

        `zlib.decompress()` stops after the first member and returns a truncated body
        without an error, so the loop that consumes `unused_data` is what keeps the
        answer complete. The second assertion is the behaviour the guard protects
        against, written out so the reason is visible.
        """
        first, second = b'{"a": 1}', b'{"b": 2}'
        stream = gzip.compress(first) + gzip.compress(second)
        self.assertEqual(client._decompress(stream, "gzip"), first + second)
        self.assertEqual(zlib.decompress(stream, client.GZIP_WINDOW), first)


class LogTest(helpers.AddonTestCase):
    """The key must not appear in the log in full.

    `get_client()` masks it in the debug line; the request line used to print the
    whole URL back, which undid that. A distinctive key is used here because the
    value from `.env` is short and can occur in other log lines.

    The request line is an info line, so it only reaches the log when the debug flag
    is on — that is the normal behaviour, and the test turns the flag on to see it.
    """

    def setUp(self):
        super().setUp()
        self._real_urlopen = urllib.request.urlopen
        logger.log.debug_enabled = True

    def tearDown(self):
        urllib.request.urlopen = self._real_urlopen
        logger.log.debug_enabled = False

    def test_the_key_is_masked_in_the_request_log(self):
        def urlopen(request, timeout=None):
            return FakeResponse(b'{"Results": []}')

        urllib.request.urlopen = urlopen
        key = "testkey1234567890"
        client.JackettJSONClient(helpers.ENV["JACKETT_HOST"], key).search("x", 5)

        logged = " ".join(message for _, message in xbmc.log_lines)
        self.assertIn("Requesting", logged)
        self.assertNotIn(key, logged)
        self.assertIn("*" * len(key), logged)


class LiveTest(unittest.TestCase):
    """Opt-in: JACKETT_LIVE=1 in .env. Skipped otherwise.

    The server answering normally is a precondition, not the thing under test: the
    transport contract is covered offline in TransportTest. Here we only check that a
    real request reaches a real server and the response parses. If the server is
    unreachable or throttles us, the test skips — a failure here then always means the
    code is wrong, not that jac.red is busy.
    """

    def test_one_request_reaches_the_server(self):
        if helpers.ENV.get("JACKETT_LIVE") != "1":
            self.skipTest("JACKETT_LIVE is not set")

        cli = make_client()
        try:
            count = cli.validate()
            results = cli.search("big bang", 5)
        except client.JackettError as exc:
            self.skipTest(f"server did not answer normally: {exc}")

        self.assertGreaterEqual(count, 1)
        self.assertIsInstance(results, list)
        for result in results:
            self.assertTrue(result["info_hash"])
            self.assertTrue(result["uri"].startswith("magnet:"))


if __name__ == "__main__":
    unittest.main()
