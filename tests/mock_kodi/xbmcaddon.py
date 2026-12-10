# tests/mock_kodi/xbmcaddon.py
"""Mock of the Kodi `xbmcaddon` module for standalone unit tests.

`Addon()` is the running addon, so it reads the shared `_settings` dict. Tests set
values through `_set_settings(...)` and check writes through `set_setting_calls`.

`getLocalizedString` serves the strings that actually ship: helpers loads the English
templates from resources/language into `_DEFAULT_STRINGS`, so a format placeholder in
the code is tested against the real message rather than against the number.
`_reset_all()` restores them, so nothing leaks between tests.
"""

ADDON_ID = "script.elementum.torrentapi"

_DEFAULT_INFO = {
    "id": ADDON_ID,
    "name": "Elementum Torrent API",
    "version": "1.0.0",
    "path": "special://home/addons/" + ADDON_ID + "/",
    "icon": "icon.png",
    # The writable data folder. A test that writes there sets this to a temp directory,
    # so the cache tests do not touch the real profile.
    "profile": "",
}
ADDON_INFO = dict(_DEFAULT_INFO)
_settings = {}
_default_strings = {}
_localized = {}
set_setting_calls = []


def _set_addon_info(key, value):
    ADDON_INFO[key] = value


def _set_default_strings(mapping):
    _default_strings.update(mapping)
    _localized.clear()
    _localized.update(mapping)


def _set_settings(settings):
    _settings.clear()
    _settings.update(settings)


def _reset_all():
    ADDON_INFO.clear()
    ADDON_INFO.update(_DEFAULT_INFO)
    _settings.clear()
    _localized.clear()
    _localized.update(_default_strings)
    set_setting_calls.clear()


class Addon:
    def __init__(self, id=""):
        self._id = id or ADDON_ID

    def getAddonInfo(self, key):
        return ADDON_INFO.get(key, "")

    def getSetting(self, key):
        return str(_settings.get(key, ""))

    def setSetting(self, key, value):
        _settings[key] = str(value)
        set_setting_calls.append((key, str(value)))

    def getLocalizedString(self, id_value):
        return _localized.get(id_value, str(id_value))

    def openSettings(self):
        pass
