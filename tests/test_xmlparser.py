# tests/test_xmlparser.py
"""Torznab RSS -> the contract.

The shape is the same contract the JSON parser defines, so these tests assert that an
XML answer produces the identical dict. What is specific to XML is the reading: escaped
entities, a namespace prefix we did not expect, attribute order, repeated language
attributes, and the provider name, which the Torznab standard does not carry.

Run with: py -3 tests/run_all.py
"""
import unittest

import helpers

import jsonparser
import xmlparser

# helpers is imported for its side effect: it puts tests/mock_kodi first on sys.path,
# so `import jsonparser` resolves against the mocks.
helpers.setup_syspath()

CONTRACT_KEYS = set(jsonparser.CONTRACT_KEYS)
HASH = "0123456789abcdef0123456789abcdef01234567"
MAGNET = b"magnet:?xt=urn:btih:" + HASH.encode()
URI = "http://torznab.com/schemas/2015/off"

DOC = (
    b'<?xml version="1.0" encoding="utf-8"?>\n'
    b'<rss version="2.0" xmlns:torznab="' + URI.encode() + b'">\n'
    b'<channel>\n<title>JacRed</title>\n'
    b'<item>\n'
    b'  <title>' + "Боливууд / The Matrix (1999) 1080p BDRip".encode() + b'</title>\n'
    b'  <guid>https://rutracker.net/forum/viewtopic.php?t=1</guid>\n'
    b'  <link>' + MAGNET + b'</link>\n'
    b'  <size>1073741824</size>\n'
    b'  <torznab:attr name="seeders" value="12"/>\n'
    b'  <torznab:attr name="peers" value="3"/>\n'
    b'  <torznab:attr name="infohash" value="' + HASH.encode() + b'"/>\n'
    b'  <torznab:attr name="language" value="Russian"/>\n'
    b'  <torznab:attr name="language" value="English"/>\n'
    b'</item>\n</channel>\n</rss>'
)


def document(items: bytes, prefix: str = "torznab", namespace: str = URI) -> bytes:
    head = (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<rss version="2.0" xmlns:' + prefix.encode() + b'="'
        + namespace.encode() + b'">\n<channel>\n<title>JacRed</title>\n'
    )
    return head + items + b"\n</channel>\n</rss>"


def item(*parts: bytes) -> bytes:
    return b"<item>" + b"".join(parts) + b"</item>"


class XmlParserTest(unittest.TestCase):
    def test_shape_is_the_same_contract(self):
        results = xmlparser.parse(DOC)
        self.assertEqual(len(results), 1)
        self.assertEqual(set(results[0]), CONTRACT_KEYS)

    def test_fields_map_to_the_contract(self):
        result = xmlparser.parse(DOC)[0]
        self.assertEqual(result["name"], "Боливууд / The Matrix (1999) 1080p BDRip")
        self.assertEqual(result["seeds"], 12)
        self.assertEqual(result["peers"], 3)
        self.assertEqual(result["_size_bytes"], 1073741824)
        self.assertEqual(result["info_hash"], HASH)
        self.assertEqual(result["uri"], "magnet:?xt=urn:btih:" + HASH)
        self.assertEqual(result["_resolution"], "1080p")
        self.assertEqual(result["release_type"], "brrip")

    def test_escaped_entities_are_decoded(self):
        """A server writes the title as XML entities; the contract gets the text."""
        body = document(item(
            b"<title>The Matrix &amp; Co</title>",
            b"<link>" + MAGNET + b"</link>",
        ))
        self.assertEqual(xmlparser.parse(body)[0]["name"], "The Matrix & Co")

    def test_the_first_language_attribute_is_the_main_one(self):
        self.assertEqual(xmlparser.parse(DOC)[0]["language"], "Russian")

    def test_provider_falls_back_to_the_channel_title(self):
        """The Torznab standard has no provider element; the document title is all it
        has, so that is what the contract gets."""
        self.assertIn("JacRed", xmlparser.parse(DOC)[0]["provider"])

    def test_an_expected_namespace_prefix_is_used_when_the_server_provides_one(self):
        body = document(item(
            b"<title>Show S01E01 720p WEB-DL</title>",
            b"<link>" + MAGNET + b"</link>",
            b'<torznab:attr name="indexer" value="rutracker"/>',
        ))
        self.assertIn("rutracker", xmlparser.parse(body)[0]["provider"])

    def test_an_unexpected_namespace_prefix_still_resolves(self):
        """The local name is what matters, not the prefix or the namespace URI."""
        body = document(
            item(
                b"<title>Show S01E01 720p WEB-DL</title>",
                b"<link>" + MAGNET + b"</link>",
                b'<t:attr name="seeders" value="7"/>',
            ),
            prefix="t",
            namespace="http://torznab.example/schemas",
        )
        self.assertEqual(xmlparser.parse(body)[0]["seeds"], 7)

    def test_attribute_order_does_not_change_the_reading(self):
        body = document(item(
            b"<title>Show S01E01 720p WEB-DL</title>",
            b"<link>" + MAGNET + b"</link>",
            b'<torznab:attr value="9" name="seeders"/>',
        ))
        self.assertEqual(xmlparser.parse(body)[0]["seeds"], 9)

    def test_magnet_is_built_from_the_info_hash_when_there_is_no_link(self):
        body = document(item(
            b"<title>Show S01E01 720p WEB-DL</title>",
            b'<torznab:attr name="infohash" value="' + HASH.encode() + b'"/>',
        ))
        self.assertEqual(
            xmlparser.parse(body)[0]["uri"], "magnet:?xt=urn:btih:" + HASH
        )

    def test_an_item_without_name_or_link_is_skipped(self):
        self.assertEqual(xmlparser.parse(document(item(
            b'<torznab:attr name="seeders" value="1"/>'
        ))), [])

    def test_results_are_deduplicated_by_info_hash(self):
        first = item(b"<title>First</title>", b"<link>" + MAGNET + b"</link>")
        second = item(b"<title>Duplicate</title>", b"<link>" + MAGNET + b"</link>")
        results = xmlparser.parse(document(first + second))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "First")

    def test_a_non_xml_body_is_reported_as_none(self):
        self.assertIsNone(xmlparser.parse(b"<html>502 Bad Gateway</html>"))

    def test_a_document_without_a_channel_is_none(self):
        self.assertIsNone(xmlparser.parse(b"<rss><title>JacRed</title></rss>"))


if __name__ == "__main__":
    unittest.main()
