# tests/mock_kodi/xbmc.py
"""Mock of the Kodi `xbmc` module for standalone unit tests."""

LOGNONE = 0
LOGDEBUG = 1
LOGINFO = 2
LOGWARNING = 3
LOGERROR = 4
LOGFATAL = 5

ISO_639_1 = 0

log_lines = []
_language = "en"


def log(message, level=LOGNONE):
    log_lines.append((level, message))


def getLanguage(flag):
    return _language


def _set_language(value):
    global _language
    _language = value


def _reset_all():
    log_lines.clear()
    global _language
    _language = "en"
