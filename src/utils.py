# src/utils.py
"""Kodi glue only. Pure helpers live in core.py.

No third-party modules: Kodi-native `xbmc*` and stdlib only.
"""
from __future__ import annotations

import os
from typing import Any

import xbmcgui

import addon

_plugin_setting_prefix: str = "elementum.torrentapi."


def get_icon_path(icon: str = "icon.png") -> str:
    return os.path.join(addon.PATH, "resources", "images", icon)


def translation(id_value: int) -> str:
    return addon.ADDON.getLocalizedString(id_value)


def notify(message: str, image: str | None = None) -> None:
    xbmcgui.Dialog().notification(
        addon.NAME, message, icon=image, sound=False, time=5000
    )


def get_setting(
    key: str,
    converter: type = str,
    choices: list[str] | None = None,
) -> Any:
    """Read this addon's setting (prefixed).

    Supports str, bool, int, float and enum choices.
    """
    value = addon.ADDON.getSetting(_plugin_setting_prefix + key)
    if isinstance(choices, (list, tuple)):
        return choices[int(value or 0)]
    if converter is bool:
        return value == "true"
    if converter is int:
        return int(value or 0)
    if converter is float:
        return float(value or 0.0)
    if converter is str:
        return value
    raise TypeError(f"Unsupported converter {converter!r}")


def set_setting(key: str, value: Any) -> None:
    addon.ADDON.setSetting(_plugin_setting_prefix + key, str(value))
