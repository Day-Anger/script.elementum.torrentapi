# src/xmlparser.py
"""Torznab RSS response -> the normalized contract.

The contract itself is `jsonparser`'s: this module reads the XML and hands the fields
and its own field map to `jsonparser.collect()`, so the shape is written once.

ElementTree is imported on first use, not at module level. On a cold process on the Pi
the import costs 104.0 ms and 36 modules, and only the XML protocol needs it: a user on
the JSON protocol should not pay for a parser they never call. Parsing is the smaller
part - 1200 items take 7.8-8.4 ms on a desktop. ElementTree is kept over a regex reader
because attribute order, namespace prefixes and escapes are the server's choice.
"""
from __future__ import annotations

from typing import Any

import jsonparser
from core import Result

# Element name or torznab:attr name -> contract key.
FIELD_MAP: dict[str, tuple[str, ...]] = {
    "name": ("title",),
    # The Torznab standard has no provider element. `indexer` and `tracker` are what
    # some servers add; otherwise the channel title is the only name the document has.
    "provider": ("indexer", "tracker"),
    "size": ("size",),
    "uri": ("link",),
    "seeds": ("seeders",),
    "peers": ("peers", "leechers"),
    "info_hash": ("infohash",),
    "language": ("language",),
}

_TREE: Any = None


def tree() -> Any:
    """ElementTree, imported the first time an XML answer is parsed."""
    global _TREE
    if _TREE is None:
        import xml.etree.ElementTree as element_tree

        _TREE = element_tree
    return _TREE


def item_fields(item: Any, default_provider: str = "") -> dict[str, str]:
    """One `<item>` element -> its fields, keyed by the name the server used.

    Namespaced attribute elements (`<torznab:attr name=".." value=".."/>`) are read by
    the namespace-agnostic local name, so a server that uses a different prefix or a
    different namespace URI still resolves. The first occurrence of a repeated name
    wins, which is what the language attribute needs: the first one is the main
    language.

    The Torznab standard has no provider element. When the item carries neither
    `indexer` nor `tracker`, the channel title is put under `indexer`, which is the name
    the field map looks for first.
    """
    fields: dict[str, str] = {}
    for child in item:
        tag = child.tag
        if "}" in tag:
            name = child.get("name")
            if not name or name in fields:
                continue
            fields[name] = child.get("value", "")
        elif child.text:
            fields[tag] = child.text
    if default_provider and not fields.get("indexer") and not fields.get("tracker"):
        fields["indexer"] = default_provider
    return fields


def parse(body: bytes, icon_path: str = "") -> list[Result] | None:
    """Parse a Torznab RSS document into normalized results.

    None means the body is not XML, which the caller reports as a transport error.
    """
    element_tree = tree()
    try:
        root = element_tree.fromstring(body)
    except element_tree.ParseError:
        return None

    channel = root.find("channel")
    if channel is None:
        return None

    default_provider = (channel.findtext("title") or "").strip()
    return jsonparser.collect(
        (item_fields(item, default_provider) for item in channel.findall("item")),
        FIELD_MAP,
        icon_path,
    )
