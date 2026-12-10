# tests/mock_kodi/xbmcvfs.py
"""Mock of the Kodi `xbmcvfs` module: only path translation is used by the addon."""


def translatePath(path):
    return path
