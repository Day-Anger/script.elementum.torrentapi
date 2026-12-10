# src/nativeparser.py
"""JacRed Native JSON response -> the normalized contract.

The Native API (`/api/v1.0/torrents`) returns a flat array with lowercase field names,
which is a different shape from the Jackett-compatible JSON, so it needs its own map.
The contract itself is `jsonparser`'s: this module has its own field map and hands the
items and that map to `jsonparser.collect()`, so the shape is written once.

`languages` is an array here, while the contract carries one value. jsonparser takes the
first, which is the main language.
"""
from __future__ import annotations

from typing import Any

import jsonparser
from core import Result

FIELD_MAP: dict[str, tuple[str, ...]] = {
    "name": ("title",),
    "provider": ("tracker",),
    "size": ("size",),
    # Native has no MagnetUri field: the magnet is in `magnet`, and `url` is the
    # tracker page. A result with neither has nothing to hand to Elementum.
    "uri": ("magnet", "url"),
    "seeds": ("seeders",),
    "peers": ("peers",),
    "info_hash": ("infohash", "hash"),
    "language": ("languages",),
}


def parse(items: list[dict[str, Any]], icon_path: str = "") -> list[Result]:
    """Parse a Native response (a flat array) into normalized results."""
    return jsonparser.collect(items, FIELD_MAP, icon_path)
