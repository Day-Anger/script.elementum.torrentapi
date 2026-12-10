# tests/test_servers.py
"""The multi-server path: which servers are configured, how the shared time budget is
split, and how the answers are merged.

The rules these tests hold:

- a slot with an empty host is not a server, and a slot with a host that is not a URL
  is skipped with a warning rather than sent as an unknown scheme;
- one server does not pay for a pool: the request is made directly on the calling
  thread, and `concurrent.futures` is not imported at module level;
- a request gets what is left of the budget, never more than the timeout, and a request
  that would start after the deadline is skipped;
- a server that fails does not cancel the others, and the merge keeps the first
  occurrence of an info hash.

Run with: py -3 tests/run_all.py
"""
import ast
import io
import os
import threading
import time
import unittest
import urllib.request
from typing import ClassVar

import helpers
import xbmc
import xbmcaddon
import xbmcgui

import client
import jackett
import servers
import utils

# helpers is imported for its side effect: it puts tests/mock_kodi first on sys.path,
# so `import client` resolves against the mocks.
helpers.setup_syspath()

HOST = "http://jacred.example"
KEY = "testkey"
PAYLOAD = {"query": "Some Show 2007 S01E03", "limit": 20}


def result(info_hash, name="title"):
    return {"info_hash": info_hash, "name": name}


class FakeClient(client.SearchClient):
    """A client that answers without a network and records what it was given."""

    def __init__(self, host=HOST, api_key=KEY, results=(), sleep=0.0):
        super().__init__(host, api_key)
        self.results = list(results)
        self.sleep = sleep
        self.timeout_at_call = None
        self.ran_on = None

    def path(self):
        return "/"

    def build_params(self, payload):
        return {}

    def parse(self, body):
        return []

    def validate(self):
        return 0

    def search(self, query, limit):
        self.timeout_at_call = self.timeout
        self.ran_on = threading.current_thread()
        if self.sleep:
            time.sleep(self.sleep)
        return self.results


class SlotsTest(helpers.AddonTestCase):
    def test_an_empty_slot_is_not_a_server_and_is_not_reported_as_bad(self):
        """An unconfigured slot is not a configuration error, so it must not produce a
        warning: without the empty check the code would log a line for every unused slot
        on every search."""
        self.assertEqual(servers.extra_clients(), [])
        self.assertFalse(
            any("no scheme" in message for _, message in xbmc.log_lines),
            "an empty slot must be skipped silently",
        )

    def test_configured_slots_are_clients_in_settings_order(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server_2": "true",
            helpers.PREFIX + "host_2": "http://backup.example",
            helpers.PREFIX + "api_key_2": "key2",
        })
        clients = servers.extra_clients()
        self.assertEqual([cli.host for cli in clients], ["http://backup.example"])
        self.assertEqual([cli.api_key for cli in clients], ["key2"])

    def test_a_slot_without_a_scheme_is_skipped_with_a_warning(self):
        """`jac.red` is the common typo; urllib would send it as an unknown scheme."""
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server_2": "true",
            helpers.PREFIX + "host_2": "jac.red",
        })
        self.assertEqual(servers.extra_clients(), [])
        self.assertTrue(
            any("no scheme" in message for _, message in xbmc.log_lines),
            "the dropped slot must be visible in the log",
        )

    def test_a_backup_slot_without_a_key_is_still_a_server(self):
        """The public JacRed instances answer without a key, so an empty key here is a
        working server, not a missing setting. The empty value is not sent as apikey."""
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server_2": "true",
            helpers.PREFIX + "host_2": "http://backup.example",
        })
        clients = servers.extra_clients()
        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].api_key, "")

    def test_a_disabled_slot_is_not_a_server(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server_2": "false",
            helpers.PREFIX + "host_2": "http://backup.example",
        })
        self.assertEqual(servers.extra_clients(), [])

    def test_a_disabled_first_slot_is_not_a_server(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server": "false",
            helpers.PREFIX + "host": "http://first.example",
            helpers.PREFIX + "api_key": "key",
            helpers.PREFIX + "use_server_2": "false",
            helpers.PREFIX + "host_2": "http://backup.example",
        })
        self.assertIsNone(jackett.get_client())
        self.assertEqual(servers.extra_clients(), [])

    def test_a_missing_enable_switch_means_the_default_enabled(self):
        """Profiles written before the switch existed carry no stored value; the
        shipped default is enabled, so an absent value must not turn the first
        server off."""
        xbmcaddon._set_settings({
            helpers.PREFIX + "host": "http://first.example",
            helpers.PREFIX + "api_key": "key",
        })
        self.assertIsNotNone(jackett.get_client())

    def test_the_backup_slot_uses_its_own_protocol(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server_2": "true",
            helpers.PREFIX + "protocol_2": "2",
            helpers.PREFIX + "host_2": "http://backup.example",
        })
        self.assertIsInstance(servers.extra_clients()[0], client.JacRedNativeClient)

    def test_each_slot_has_an_independent_protocol(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server_2": "true",
            helpers.PREFIX + "host_2": "http://jackett.example",
            helpers.PREFIX + "protocol_2": "0",
            helpers.PREFIX + "use_server_3": "true",
            helpers.PREFIX + "host_3": "http://native.example",
            helpers.PREFIX + "protocol_3": "2",
        })
        first, second = servers.extra_clients()
        self.assertIsInstance(first, client.JackettJSONClient)
        self.assertIsInstance(second, client.JacRedNativeClient)

    def test_an_out_of_range_protocol_falls_back_to_the_first(self):
        self.assertIs(client.adapter(9), client.JackettJSONClient)
        self.assertTrue(
            any("Unknown protocol" in message for _, message in xbmc.log_lines)
        )


class ValidateTest(helpers.AddonTestCase):
    def test_validate_checks_the_first_enabled_backup_when_slot_one_is_off(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server": "false",
            helpers.PREFIX + "host": "http://first.example",
            helpers.PREFIX + "api_key": "key",
        })
        fake = FakeClient()
        validated = []
        fake.validate = lambda: validated.append(True) or 3
        original = servers.extra_clients
        servers.extra_clients = lambda: [fake]
        self.addCleanup(setattr, servers, "extra_clients", original)

        jackett.validate_client()

        self.assertEqual(validated, [True])

    def test_validate_with_every_slot_off_says_so_instead_of_silence(self):
        xbmcaddon._set_settings({
            helpers.PREFIX + "use_server": "false",
            helpers.PREFIX + "use_server_2": "false",
        })
        original = servers.extra_clients
        servers.extra_clients = list
        self.addCleanup(setattr, servers, "extra_clients", original)

        jackett.validate_client()

        messages = [message for _, message in xbmcgui.notifications]
        self.assertIn(utils.translation(32603), messages)


class SingleServerTest(helpers.AddonTestCase):
    def test_one_server_is_asked_directly_on_the_calling_thread(self):
        cli = FakeClient(results=[result("a" * 40)])
        results = servers.search([cli], PAYLOAD, "general", "query", 20)
        self.assertIs(cli.ran_on, threading.main_thread())
        self.assertEqual(results, [result("a" * 40)])

    def test_the_pool_is_not_imported_at_module_level(self):
        """Importing `concurrent.futures` costs 293 ms and 56 modules on a cold process
        on the Pi, against 61 ms on a desktop, and Elementum starts a new process for
        every search."""
        tree = ast.parse(
            helpers.read_source(os.path.join(helpers.SRC_DIR, "servers.py")),
            filename="servers.py",
        )
        for statement in tree.body:
            if isinstance(statement, ast.Import):
                names = [alias.name.split(".")[0] for alias in statement.names]
            elif isinstance(statement, ast.ImportFrom):
                names = [statement.module.split(".")[0]] if statement.module else []
            else:
                continue
            self.assertNotIn("concurrent", names)

    def test_the_failure_of_the_only_server_is_not_swallowed(self):
        """There is nothing to fall back to, so the reason must reach the caller."""
        cli = FakeClient()
        cli.search = lambda query, limit: (_ for _ in ()).throw(
            client.JackettError("HTTP 429 Too Many Requests")
        )
        with self.assertRaises(client.JackettError):
            servers.search([cli], PAYLOAD, "general", "query", 20)


class BudgetTest(helpers.AddonTestCase):
    def test_a_request_gets_what_is_left_of_the_budget(self):
        deadline = time.monotonic() + 10
        self.assertLessEqual(servers.remaining(deadline), 10)
        self.assertGreater(servers.remaining(deadline), 8)

    def test_a_request_that_would_start_after_the_deadline_is_skipped(self):
        cli = FakeClient(results=[result("a" * 40)])
        self.assertEqual(servers.ask(cli, "query", 20, time.monotonic() - 1), [])
        self.assertTrue(
            any("No time left" in message for _, message in xbmc.log_lines),
            "a skipped server must be visible in the log",
        )

    def test_the_timeout_is_never_more_than_the_budget(self):
        cli = FakeClient()
        servers.ask(cli, "query", 20, time.monotonic() + client.TIMEOUT + 5)
        self.assertEqual(cli.timeout_at_call, client.TIMEOUT)

    def test_a_server_that_hangs_past_the_budget_does_not_cancel_the_others(self):
        original = client.TIMEOUT
        client.TIMEOUT = 1
        try:
            hanging = FakeClient(results=[result("a" * 40)], sleep=2.0)
            quick = FakeClient(results=[result("b" * 40)])
            results = servers.search([hanging, quick], PAYLOAD, "general", "query", 20)
            self.assertEqual([item["info_hash"] for item in results], ["b" * 40])
        finally:
            client.TIMEOUT = original


class MergeTest(helpers.AddonTestCase):
    def test_the_same_hash_from_two_servers_is_kept_once(self):
        first = FakeClient(results=[result("a" * 40, "from the first server")])
        second = FakeClient(results=[result("a" * 40, "duplicate"), result("b" * 40)])
        results = servers.search([first, second], PAYLOAD, "general", "query", 20)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["name"], "from the first server")

    def test_one_failing_server_does_not_cancel_the_other(self):
        failing = FakeClient()
        failing.search = lambda query, limit: (_ for _ in ()).throw(
            client.JackettError("HTTP 502 Bad Gateway")
        )
        working = FakeClient(results=[result("b" * 40)])
        results = servers.search([failing, working], PAYLOAD, "general", "query", 20)
        self.assertEqual([item["info_hash"] for item in results], ["b" * 40])

    def test_when_every_server_fails_the_reason_is_reported(self):
        def boom(query, limit):
            raise client.JackettError("HTTP 502 Bad Gateway")

        first, second = FakeClient(), FakeClient()
        first.search = boom
        second.search = boom
        with self.assertRaises(client.JackettError):
            servers.search([first, second], PAYLOAD, "general", "query", 20)


class KeyTest(helpers.AddonTestCase):
    def test_an_empty_key_is_not_sent_as_an_empty_parameter(self):
        """A public instance that needs no key answers without the parameter; `apikey=`
        empty is what some servers reject. A key that is set is still sent."""

        class Response(io.BytesIO):
            headers: ClassVar[dict] = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

        urls = []
        real = urllib.request.urlopen
        urllib.request.urlopen = lambda request, timeout=None: (
            urls.append(request.full_url) or Response(b"[]")
        )
        try:
            FakeClient("http://backup.example", "").fetch("/", {})
            FakeClient("http://backup.example", "key2").fetch("/", {})
        finally:
            urllib.request.urlopen = real

        self.assertNotIn("apikey=", urls[0])
        self.assertIn("apikey=key2", urls[1])


if __name__ == "__main__":
    unittest.main()
