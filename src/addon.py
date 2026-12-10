# src/addon.py
"""The single addon handle. Everything else reads settings through utils."""
import xbmcaddon

ADDON = xbmcaddon.Addon()
ID = ADDON.getAddonInfo("id")
NAME = ADDON.getAddonInfo("name")
PATH = ADDON.getAddonInfo("path")


def profile_path() -> str:
    """The writable addon data folder as a real filesystem path.

    On some Kodi builds (`getAddonInfo("profile")` on LibreELEC / Kodi 22) the value is
    still `special://profile/addon_data/<id>/`, and opening it directly fails with a
    read-only filesystem error. `xbmcvfs` resolves it; the old `xbmc` helper is gone
    since v20.
    """
    path = ADDON.getAddonInfo("profile")
    if path.startswith("special://"):
        from xbmcvfs import translatePath as translate
        return translate(path)
    return path
