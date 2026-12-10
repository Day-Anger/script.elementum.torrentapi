# src/caps.py
"""Torznab caps: requested once, cached on disk.

Caps decide which structured parameters a server accepts (`t=tvsearch` with `season`
and `ep`, `imdbid`, `year`) and which categories it has. Without them the XML adapter
degrades to `t=search&q=`, which is the only thing every Torznab server guarantees, so
the cache is what makes structured search possible at all.

The cache lives in the addon profile, keyed by host and API key: changing either
setting is a different key, so the old entry is simply never read again. The TTL is only
a safety net — caps change when the server is reconfigured, not on a schedule.

No locks. Elementum starts one process per search, and a torn or unreadable file is
treated as a cache miss rather than as a result.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Final

import addon
import xmlparser
from logger import log

# Caps change when the server is reconfigured, so the TTL is a safety net, not the
# invalidation rule. 24 h is one day of use before a stale document is refetched.
TTL: Final = 24 * 3600

# `t` values and the element names the caps document uses for the same thing.
CAPS_ELEMENT: Final = {
    "search": "search",
    "tvsearch": "tv-search",
    "moviesearch": "movie-search",
}


def parse(body: bytes) -> dict[str, Any] | None:
    """A caps document -> {searching: {...}, categories: [...]} or None if not XML."""
    element_tree = xmlparser.tree()
    try:
        root = element_tree.fromstring(body)
    except element_tree.ParseError:
        return None

    # A caps document is either the root or a child of it, depending on the server.
    document = root if root.tag == "caps" else root.find("caps")
    if document is None:
        return None

    searching: dict[str, Any] = {}
    node = document.find("searching")
    if node is not None:
        for entry in node:
            params = sorted(
                part for part in (entry.get("supportedParams") or "").lower().split(",")
                if part
            )
            searching[entry.tag] = {
                "available": entry.get("available") == "yes",
                "params": params,
            }

    categories = sorted(
        child.get("id")
        for child in (document.find("categories") or ())
        if child.get("id")
    )
    return {"searching": searching, "categories": categories}


def cache_path(host: str, api_key: str) -> str:
    """The cache file for one host + key pair in the addon's writable data folder.

    Kodi may return `special://profile/...` from `getAddonInfo("profile")`; the real
    path comes from `addon.profile_path()` so the file can be opened on every platform.
    """
    key = hashlib.sha256((host + "\n" + api_key).encode("utf")).hexdigest()[:16]
    return os.path.join(addon.profile_path(), key + ".json")


def read(host: str, api_key: str) -> dict[str, Any] | None:
    """The cached caps, or None on a miss.

    A miss is: no file, unreadable file, wrong shape, or an entry older than the TTL.
    """
    path = cache_path(host, api_key)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("searching"), dict):
        return None
    fetched_at = data.get("fetched_at")
    if not isinstance(fetched_at, int) or time.time() - fetched_at > TTL:
        return None
    return data


def write(data: dict[str, Any], host: str, api_key: str) -> None:
    """Store the caps. A device where the profile is not writable is not an error:
    the next search reads the caps again."""
    path = cache_path(host, api_key)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    except OSError as exc:
        log.warning("Could not write the caps cache: %s", exc)


def store(body: bytes, host: str, api_key: str) -> dict[str, Any] | None:
    """Parse a caps document and cache it. None when the body is not a caps document."""
    data = parse(body)
    if data is None:
        return None
    data["fetched_at"] = int(time.time())
    write(data, host, api_key)
    return data


def supports(caps: dict[str, Any] | None, search_type: str, param: str) -> bool:
    """Whether the server advertises `param` for `search_type`."""
    if not caps:
        return False
    entry = caps.get("searching", {}).get(CAPS_ELEMENT.get(search_type, search_type))
    if not entry or not entry.get("available"):
        return False
    return param in entry.get("params", [])


def search_type(caps: dict[str, Any] | None, method: str) -> str:
    """Which `t` the server actually accepts for this request.

    A server that does not advertise tv-search still answers `t=search`, so an
    unsupported type falls back to it rather than to an empty result.
    """
    if method == "movie" and supports(caps, "movie-search", "q"):
        return "moviesearch"
    if method in ("episode", "season") and supports(caps, "tv-search", "q"):
        return "tvsearch"
    return "search"
