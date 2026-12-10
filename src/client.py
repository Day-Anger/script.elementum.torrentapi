# src/client.py
"""Transport for the search APIs.

Stdlib only (`urllib.request`), no bundled third-party libs, so the addon works
without `script.elementum.jackett` and without any compiled extension.

`SearchClient` is the shared interface: one server, one API. Only two parts differ per
API — which parameters are sent and how the answer is read. Headers, decompression,
error mapping and the request log are shared.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from typing import Any, Final

import caps
import jsonparser
import nativeparser
import utils
import xmlparser
from core import Result
from logger import log

INDEXERS_PATH: Final = "/api/v2.0/indexers"
RESULTS_PATH: Final = "/api/v2.0/indexers/{indexer}/results"
TORZNAB_PATH: Final = "/torznab/api"
NATIVE_PATH: Final = "/api/v1.0/torrents"
CONF_PATH: Final = "/api/v1.0/conf"
# Public JacRed instances (jac.red, jr.maxvol.pro) answer Russian general queries with
# an empty `{"Results":[],"jacred":true}` for the old Chrome/106 UA string this addon
# inherited from the reference, while the same URL returns results for a current Chrome
# UA. Do not lower this version back to 106.
USER_AGENT: Final = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# The whole search budget. With one server this is the request timeout; with several
# servers each request gets what is left of it, so a server that does not answer cannot
# make the search outlive what Elementum is willing to wait for.
TIMEOUT: Final = 15
# gzip window with the gzip header: 16 + MAX_WBITS. Raw deflate would be MAX_WBITS.
GZIP_WINDOW: Final = 16 + zlib.MAX_WBITS


def _decompress(data: bytes, encoding: str | None) -> bytes:
    """Content-Encoding is not handled by `urllib.request`, so it is handled here.

    zlib rather than the `gzip` module: on a real 1200-item body both decompress at
    the same speed (0.61 vs 0.68 ms), but importing `gzip` costs 4.8 ms on a desktop and
    52.9 ms on the Pi against 0.1 and 4.4 ms for `zlib`. Elementum starts a new process
    for every search, so on a single-core device the import is what is paid on every
    search.

    A gzip body over HTTP is normally one stream; a server may concatenate members, so
    the remainder is consumed too. `zlib.decompress()` alone would stop after the first
    member and return a truncated body without an error.
    """
    if encoding != "gzip":
        return data
    out = bytearray()
    while data:
        decompressor = zlib.decompressobj(GZIP_WINDOW)
        out += decompressor.decompress(data)
        data = decompressor.unused_data
    return bytes(out)


def mask_key(url: str, api_key: str) -> str:
    """Mask only the value of the `apikey` parameter.

    `url.replace(api_key, "*" * len(api_key))` masked every occurrence of the key in
    the URL, so with a one-character key a search for "The Matrix 1999" was logged as
    `query=The+Matrix+*999`. The log is what a user reads on a device without a UI, so
    the rest of the URL has to stay readable.
    """
    return url.replace("apikey=" + api_key, "apikey=" + "*" * len(api_key))


class JackettError(Exception):
    """Transport failure: HTTP error, network error or unparsable response."""


class SearchClient:
    """One server, one API. `search()` is the interface the pipeline uses."""

    def __init__(self, host: str, api_key: str) -> None:
        self.host = host.rstrip("/")
        self.api_key = api_key
        self.indexer = "all"
        self.timeout = TIMEOUT
        self.accept = "application/json"
        self.method = "general"
        self.context: dict[str, Any] = {}
        self.caps: dict[str, Any] | None = None

    def prepare(self, payload: dict[str, Any], method: str,
                caps_dict: dict[str, Any] | None = None) -> None:
        """Store what this API may need beyond the text query.

        `search(query, limit)` stays the interface, so the structured values (season,
        episode, year, imdb id) come here instead of being folded into the query.
        """
        self.context = payload
        self.method = method
        self.caps = caps_dict

    def ensure_caps(self) -> dict[str, Any] | None:
        """The caps the caller did not pass. Only the XML protocol has any."""
        return self.caps

    def path(self) -> str:
        raise NotImplementedError

    def build_params(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The query parameters this API accepts for this request."""
        raise NotImplementedError

    def parse(self, body: bytes) -> list[Result]:
        raise NotImplementedError

    def fetch(self, path: str, params: dict[str, Any],
             timeout: int | None = None) -> tuple[bytes, str]:
        query = dict(params)
        # An empty key is not sent. The public JacRed instances answer without a key,
        # so a slot with no key is a working server, not a missing setting; sending
        # `apikey=` empty is what some servers reject.
        if self.api_key:
            query["apikey"] = self.api_key
        url = f"{self.host}{path}?{urllib.parse.urlencode(query)}"
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": self.accept,
                "Accept-Encoding": "gzip",
            },
        )
        log.info("Requesting %s", mask_key(url, self.api_key))

        started = time.monotonic()
        try:
            with urllib.request.urlopen(
                request, timeout=timeout or self.timeout
            ) as response:
                raw = response.read()
                encoding = response.headers.get("Content-Encoding") or ""
                content_type = response.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as exc:
            detail = f"HTTP {exc.code} {exc.reason}"
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            if retry_after:
                detail += f", Retry-After {retry_after}"
            raise JackettError(detail) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise JackettError(f"connection error: {exc}") from exc

        body = _decompress(raw, encoding)
        log.info(
            "Server answered in %.3fs, %d bytes%s",
            time.monotonic() - started, len(raw),
            f", {len(body)} after decompression" if encoding else "",
        )
        return body, content_type

    def search(self, query: str, limit: int) -> list[Result]:
        payload = dict(self.context)
        payload["query"] = query
        payload["limit"] = limit
        body, _ = self.fetch(self.path(), self.build_params(payload))
        return self.parse(body)

    def validate(self) -> int:
        """Check the key against an endpoint this API actually implements."""
        raise NotImplementedError

    def _json(self, body: bytes) -> Any:
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except json.JSONDecodeError as exc:
            raise JackettError(f"response is not JSON: {body[:200]!r}") from exc

    def _report(self, seen: int, results: list[Result]) -> list[Result]:
        """Log what the parser dropped, so an empty answer is not silent.

        Items are deduplicated by info hash, so this also counts repeated torrents
        from several trackers, not only items with no title or link.
        """
        skipped = seen - len(results)
        if skipped:
            log.warning(
                "Skipped %d of %d items (duplicate or no title/link)",
                skipped, seen,
            )
        return results


class JackettJSONClient(SearchClient):
    """Jackett JSON API: `/api/v2.0/indexers/{indexer}/results`."""

    def path(self) -> str:
        return RESULTS_PATH.format(indexer=self.indexer)

    def build_params(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("imdb_id"):
            # Only the id. Sending `query` together with `imdbid` makes the server
            # apply both, which narrows the answer instead of widening it.
            return {"imdbid": payload["imdb_id"], "limit": payload["limit"]}
        return {"query": payload["query"], "limit": payload["limit"]}

    def parse(self, body: bytes) -> list[Result]:
        payload = self._json(body)
        items = payload if isinstance(payload, list) else (
            payload.get("Results") or payload.get("Items") or []
        )
        return self._report(len(items), jsonparser.parse_results(
            {"Results": items}, utils.get_icon_path()))

    def validate(self) -> int:
        """Check the API key against /api/v2.0/indexers and return the indexer count.

        This endpoint is JSON-only and works on both a real Jackett server and
        JSON-only servers such as JacRed (`/api/v2.0/server/config` is 404 there).
        """
        payload = self._json(self.fetch(INDEXERS_PATH, {})[0])
        indexers = payload if isinstance(payload, list) else (
            payload.get("Indexers") or []
        )
        if not indexers:
            raise JackettError("no configured indexers")

        utils.set_setting("settings_validated", "Success")
        return len(indexers)


class TorznabXMLClient(SearchClient):
    """Torznab XML. Prowlarr Newznab is the same document on another path."""

    def __init__(self, host: str, api_key: str) -> None:
        super().__init__(host, api_key)
        self.accept = "application/xml"

    def path(self) -> str:
        return TORZNAB_PATH

    def ensure_caps(self) -> dict[str, Any] | None:
        """Read the cache; on a miss ask once and store the answer.

        The settings check fills the same cache, so in normal use this is a file read,
        not a request. The first search after a settings change is the one that pays.
        """
        if self.caps is not None:
            return self.caps
        data = caps.read(self.host, self.api_key)
        if data is None:
            data = caps.store(
                self.fetch(TORZNAB_PATH, {"t": "caps"})[0], self.host, self.api_key
            )
        self.caps = data
        return data

    def build_params(self, payload: dict[str, Any]) -> dict[str, Any]:
        advertised = self.ensure_caps()
        search_type = caps.search_type(advertised, self.method)
        params: dict[str, Any] = {
            "t": search_type,
            "q": payload["query"],
            "limit": payload["limit"],
        }
        # Only what the server advertises. A Torznab server that does not list
        # `season` ignores it, and sending it anyway makes the answer look like the
        # server honoured the request when it did not.
        for name, value in (
            ("season", payload.get("season")),
            ("ep", payload.get("episode")),
            ("year", payload.get("year")),
            ("imdbid", payload.get("imdb_id")),
        ):
            if value and caps.supports(advertised, search_type, name):
                params[name] = value
        return params

    def parse(self, body: bytes) -> list[Result]:
        results = xmlparser.parse(body, utils.get_icon_path())
        if results is None:
            raise JackettError(f"response is not XML: {body[:200]!r}")
        return results

    def validate(self) -> int:
        """`t=caps` is what Sonarr and Prowlarr use to test a Torznab server.

        It also fills the cache, so the settings check and the first search share one
        request.
        """
        data = caps.store(
            self.fetch(TORZNAB_PATH, {"t": "caps"})[0], self.host, self.api_key
        )
        if data is None:
            raise JackettError("response is not XML")
        if not data.get("searching"):
            raise JackettError("the server did not advertise any search type")

        utils.set_setting("settings_validated", "Success")
        return len(data.get("categories", []))


class JacRedNativeClient(SearchClient):
    """JacRed Native JSON: `/api/v1.0/torrents`."""

    def path(self) -> str:
        return NATIVE_PATH

    def build_params(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Native resolves an IMDb/KP/TMDB id through `search`, so the id replaces the
        # text query rather than being added to it.
        params: dict[str, Any] = {"search": payload.get("imdb_id") or payload["query"]}
        content = {"movie": "movie", "episode": "serial", "season": "serial"}.get(
            self.method
        )
        if content:
            params["type"] = content
        if payload.get("year"):
            params["year"] = payload["year"]
        if self.method in ("episode", "season") and payload.get("season") is not None:
            params["season"] = payload["season"]
        # The Native API documents no limit parameter, so the number of results is
        # capped by the pipeline (max_results), not by the server.
        return params

    def parse(self, body: bytes) -> list[Result]:
        payload = self._json(body)
        items = payload if isinstance(payload, list) else (
            payload.get("torrents") or []
        )
        results = nativeparser.parse(items, utils.get_icon_path())
        return self._report(len(items), results)

    def validate(self) -> int:
        """`/api/v1.0/conf` is the instance identity probe.

        It is the only Native endpoint that answers 401 for a key that is not accepted,
        so it is what a settings check can use. The number is not the point: reaching it
        with the key is the check.
        """
        payload = self._json(self.fetch(CONF_PATH, {})[0])
        if not isinstance(payload, dict):
            raise JackettError("response is not JSON")

        utils.set_setting("settings_validated", "Success")
        return 1


# The order the settings select defines. The value the settings store is the position in
# this tuple, so `lvalues` in settings.xml and this list are the same list written
# twice; the settings test reads the ids and this is the code side of that check.
PROTOCOLS: Final = ("Jackett JSON", "Torznab XML", "JacRed Native")
ADAPTERS: Final = (JackettJSONClient, TorznabXMLClient, JacRedNativeClient)


def adapter(index: int) -> type[SearchClient]:
    """The adapter for a protocol index.

    A value outside the list is a hand-edited settings file rather than a user choice:
    Kodi clamps a select. Falling back to the first adapter keeps the search working,
    and the warning names the value that was read.
    """
    if 0 <= index < len(ADAPTERS):
        return ADAPTERS[index]
    log.warning("Unknown protocol %d, using %s", index, PROTOCOLS[0])
    return ADAPTERS[0]
