# src/core.py
"""Pure helpers: no Kodi, no third-party imports.

Split out of utils.py so the parser can be tested outside Kodi.
Regex tables and behaviour are identical to script.elementum.jackett.
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from typing import Any, Callable, Dict, Final

UNKNOWN: Final = "unknown"

# The normalized result shape. filter.py, the sorting and the Elementum callback
# depend only on this shape, so it is the contract of the addon.
# Dict[...], not dict[...]: Kodi 21 on Windows embeds Python 3.8, where an evaluated
# dict[str, Any] raises TypeError at import time.
Result = Dict[str, Any]

resolutions: Final = OrderedDict([
    ("4k", [r"4k", r"2160[p]", r"uhd", r"4k", r"hd4k"]),
    ("2k", [r"1440[p]", r"2k"]),
    ("1080p", [
        r"1080[ip]", r"1920x1080", r"hd1080p?", r"fullhd", r"fhd",
        r"blu\W*ray", r"bd\W*remux",
    ]),
    ("720p", [
        r"720[p]", r"1280x720", r"hd720p?", r"hd\-?rip", r"b[rd]rip",
        r"xvid", r"dvd", r"dvdrip", r"hdtv", r"web\-(dl)?rip", r"iptv",
    ]),
    ("480p", [r"480[p]", r"sat\-?rip", r"tv\-?rip"]),
    ("240p", [r"240[p]", r"vhs\-?rip"]),
    (UNKNOWN, []),
])

_release_types: Final = OrderedDict([
    ("brrip", [r"brrip", r"bd\-?rip", r"blu\-?ray", r"bd\-?remux"]),
    ("webdl", [r"web", r"web_?\-?dl", r"web\-?rip", r"dl\-?rip", r"yts"]),
    ("hdrip", [r"hd\-?rip"]),
    ("hdtv", [r"hd\-?tv"]),
    ("dvd", [r"dvd", r"dvd\-?rip", r"vcd\-?rip", r"divx", r"xvid"]),
    ("dvdscr", [r"dvd\-?scr(eener)?"]),
    ("screener", [r"screener", r"scr"]),
    ("3d", [r"3d"]),
    ("telesync", [r"telesync", r"ts", r"tc"]),
    ("cam", [r"cam(\-rip)?", r"hd\-?cam"]),
    ("tvrip", [r"tv\-?rip", r"sat\-?rip", r"dvb"]),
    ("vhsrip", [r"vhs\-?rip"]),
    ("iptvrip", [r"iptv\-?rip"]),
    ("trailer", [r"trailer"]),
    ("workprint", [r"workprint"]),
    ("line", [r"line"]),
    ("h26x", [r"x26[45]"]),
    (UNKNOWN, []),
])

_BTIH: Final = re.compile(r"btih[:=]([0-9a-fA-F]{40}|[A-Za-z2-7]{32})")
_HEX40: Final = re.compile(r"^[0-9a-fA-F]{40}$")
_BASE32: Final = re.compile(r"^[A-Za-z2-7]{32}$")
_BASE32_ALPHABET: Final = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def _compile_table(
    table: OrderedDict[str, list[str]],
) -> list[tuple[str, re.Pattern[str] | None]]:
    """Compile every entry of a pattern table once, at import.

    Building the alternation per item is the hot path of the parser: on a
    single-core box the string join and the re cache lookup cost more than the
    match itself. The tables themselves stay the source of truth for the names.
    """
    compiled = []
    for name, keys in table.items():
        pattern = None
        if keys:
            pattern = re.compile(r"\W+(" + "|".join(keys) + r")\W*", re.IGNORECASE)
        compiled.append((name, pattern))
    return compiled


_RESOLUTIONS_RE: Final = _compile_table(resolutions)
_RELEASE_TYPES_RE: Final = _compile_table(_release_types)


def _search_re_keys(
    name: str,
    compiled_table: list[tuple[str, re.Pattern[str] | None]],
    default: str = "",
) -> str:
    for result, pattern in compiled_table:
        if pattern is not None and pattern.search(name):
            return result
    return default


def get_resolution(name: str) -> str:
    return _search_re_keys(name, _RESOLUTIONS_RE, UNKNOWN)


def get_release_type(name: str) -> str:
    return _search_re_keys(name, _RELEASE_TYPES_RE, UNKNOWN)


def human_size(nbytes: float) -> str:
    suffixes = ["B", "KB", "MB", "GB", "TB", "PB"]
    i = 0
    while nbytes >= 1024 and i < len(suffixes) - 1:
        nbytes /= 1024.0
        i += 1
    f = f"{nbytes:.2f}".rstrip("0").rstrip(".")
    return f"{f} {suffixes[i]}"


def get_provider_color(provider_name: str) -> str:
    """Colour for a provider name, derived from its hash.

    Called once per name, not per item: the hash is the expensive part.
    """
    digest = hashlib.sha256(provider_name.encode("utf")).hexdigest()
    colors = []
    spec = 10
    for i in range(3):
        offset = spec * i
        rounded = round(
            int(digest[offset:offset + spec], 16) / int("F" * spec, 16) * 255
        )
        colors.append(int(max(rounded, 50)))

    while (sum(colors) / 3) < 50:
        for i in range(3):
            colors[i] += 10

    return "FF" + "".join(f"{c:02x}" for c in colors).upper()


def check_season_name(title: str, season_name: str = "") -> str:
    # Season name must be unique (not equal to the title or "season"),
    # otherwise filtering false-positives.
    season_name = season_name.lower()
    if season_name in title or "season" in season_name:
        return ""
    return season_name


def is_english(s: str) -> bool:
    try:
        s.encode(encoding="utf-8").decode("ascii")
    except UnicodeDecodeError:
        return False
    return True


def normalize_info_hash(value: object) -> str:
    """Return a 40-char hex info hash, or "" when the value is not one."""
    if not value:
        return ""
    value = str(value)
    if _HEX40.match(value):
        return value.lower()
    if _BASE32.match(value):
        bits = "".join(
            format(_BASE32_ALPHABET.index(ch), "05b") for ch in value.upper()
        )
        return "".join(format(int(bits[i:i + 8], 2), "02x") for i in range(0, 40, 8))
    return ""


def get_info_hash(uri: str) -> str:
    """Extract the info hash from a magnet URI."""
    if not uri:
        return ""
    match = _BTIH.search(uri)
    if not match:
        return ""
    return normalize_info_hash(match.group(1))


def build_magnet(info_hash: str) -> str | None:
    info_hash = normalize_info_hash(info_hash)
    if not info_hash:
        return None
    return f"magnet:?xt=urn:btih:{info_hash}"


def build_query(
    title: str,
    year: int | None = None,
    season: int | None = None,
    ep: int | None = None,
) -> str:
    """Build the free-text query.

    The JSON API has no season/ep parameters, so they go into the query.
    """
    query = title
    if year is not None:
        query += f" {year}"
    if season is not None:
        query += f" S{season:0>2}"
        if ep is not None:
            query += f"E{ep:0>2}"
    return query


def merge(results: list[Result]) -> list[Result]:
    """Merge results from several servers, keeping the first occurrence.

    The same torrent can be indexed by two servers; the info hash is the only key that
    identifies it across them. A result without a hash is keyed by its name, which is
    what jsonparser.parse_results() already does inside one response.
    """
    merged: dict[str, Result] = {}
    for result in results:
        key = result["info_hash"] or result["name"]
        if key in merged:
            continue
        merged[key] = result
    return list(merged.values())


SORT_KEYS: dict[int, Callable[[Result], Any]] = {
    0: lambda r: r["resolution"],
    1: lambda r: r["seeds"],
    2: lambda r: r["_size_bytes"],
}


def sort_results(results: list[Result], sort_by: int) -> list[Result]:
    """Sort by the settings enum: 0 resolution, 1 seeds, 2 size, 3 balanced.

    Size sorts by `_size_bytes`, not by the display string.
    """
    key = SORT_KEYS.get(sort_by, lambda r: r["seeds"] * 3 * r["resolution"])
    return sorted(results, key=key, reverse=True)
