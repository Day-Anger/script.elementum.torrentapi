# tests/helpers.py
"""Shared test infrastructure for script.elementum.torrentapi.

- Puts `tests/mock_kodi/` FIRST on sys.path (so `import xbmc` etc. resolve to
  the mocks) and `src/` second.
- `AddonTestCase` gives every test a clean mock state and default settings that
  mirror resources/settings.xml, and the mock localized strings that come from
  resources/language.
"""

import os
import re
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
MOCK_DIR = os.path.join(TESTS_DIR, "mock_kodi")
SRC_DIR = os.path.join(REPO_ROOT, "src")

PREFIX = "elementum.torrentapi."


def python_files(directory):
    """Python files under a directory, in a stable order.

    Keeping the walk in one place is what stops the copies from drifting: the guard
    tests read with `utf-8`, the 3.8 test with `utf-8-sig`, and one of them did not
    sort.
    """
    return sorted(os.path.join(directory, name)
                  for name in os.listdir(directory) if name.endswith(".py"))


def source_files():
    return python_files(SRC_DIR)


def read_source(path):
    """Source text as the interpreter sees it.

    `utf-8-sig` strips a BOM; read with plain utf-8 the BOM stays as the first
    character and `ast.parse` reports a SyntaxError for a file that is fine.
    """
    with open(path, encoding="utf-8-sig") as fh:
        return fh.read()


def po_entries(path):
    """Parse a Kodi strings.po into {id: (msgid, msgstr)}.

    Shared by the tests and by the xbmcaddon mock, so the mock serves the strings
    that actually ship: a `{}` placeholder in the code can only be tested against
    the real template.
    """
    entries = {}
    if not os.path.isfile(path):
        return entries
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    for block in text.split('msgctxt "#')[1:]:
        ident, rest = block.split('"', 1)
        msgid = re.search(r'msgid "([^"]*)"', rest)
        msgstr = re.search(r'msgstr "([^"]*)"', rest)
        entries[ident] = (
            msgid.group(1) if msgid else "",
            msgstr.group(1) if msgstr else "",
        )
    return entries


def _read_env_file(path):
    """Minimal KEY=VALUE reader. No third-party dotenv: the addon ships stdlib only."""
    values = {}
    if not os.path.isfile(path):
        return values
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


# Host and key for the tests come from .env (gitignored), falling back to
# .env.example. Nothing here is a value hardcoded in the addon.
ENV = _read_env_file(os.path.join(REPO_ROOT, ".env.example"))
ENV.update(_read_env_file(os.path.join(REPO_ROOT, ".env")))

def _settings_defaults():
    """Defaults are read from resources/settings.xml, not copied by hand.

    The hand-written copy had 30 entries while the file has 48, so the tests ran
    with values a fresh install would not have: every per-type size limit and most
    release types resolved to an empty string, which the settings reader reads as
    false. Deriving them makes drift impossible.
    """
    path = os.path.join(REPO_ROOT, "resources", "settings.xml")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    values = {}
    for tag in re.findall(r"<setting[^>]*>", text):
        ident = re.search(r'id="([^"]+)"', tag)
        if not ident:
            continue
        default = re.search(r'default="([^"]*)"', tag)
        values[ident.group(1)] = default.group(1) if default else ""
    return values


DEFAULT_SETTINGS = _settings_defaults()
# The host and the key come from .env (gitignored), falling back to .env.example:
# the shipped defaults are a public server and a shared key, and a test should not
# depend on either.
DEFAULT_SETTINGS.update({
    PREFIX + "host": ENV.get("JACKETT_HOST", ""),
    PREFIX + "api_key": ENV.get("JACKETT_API_KEY", ""),
    # Tests must not depend on the shipped public backup server: a search in a unit
    # test would otherwise go to the network.
    PREFIX + "host_2": "",
})


def setup_syspath():
    if SRC_DIR not in sys.path:
        sys.path.insert(0, SRC_DIR)
    if MOCK_DIR not in sys.path:
        sys.path.insert(0, MOCK_DIR)


setup_syspath()

import xbmc
import xbmcaddon
import xbmcgui

# The mock serves the strings that actually ship, so a format placeholder in the
# code is tested against the real message instead of against its number.
xbmcaddon._set_default_strings({
    int(ident): msgid
    for ident, (msgid, _) in po_entries(
        os.path.join(REPO_ROOT, "resources", "language",
                     "resource.language.en_gb", "strings.po")
    ).items()
})


class AddonTestCase(unittest.TestCase):
    def setUp(self):
        xbmcaddon._reset_all()
        xbmcgui._reset_all()
        xbmc._reset_all()
        xbmcaddon._set_settings(DEFAULT_SETTINGS)
