# src/jackett.py
"""Provider logic: build the query, request results, filter, sort."""
from __future__ import annotations

import sys
import time
from typing import Any

import xbmc

import addon
import core
import filter
import servers
import utils
from client import JackettError, SearchClient, adapter
from core import Result
from logger import log
from pdialoghelper import PDialog
from utils import get_setting


def get_client() -> SearchClient | None:
    """The client for the first configured server, on the selected protocol."""
    if get_setting("use_server") == "false":
        # The first slot is switched off in the settings. A backup slot may still
        # answer; the search pipeline decides what to do with an empty list.
        # Only the stored "false" disables the slot: an absent value is the
        # default (enabled), like profiles created before the switch existed.
        return None
    host = servers.normalize(get_setting("host"))
    if host is None:
        log.warning("Host %s is invalid. Can't return anything", get_setting("host"))
        utils.notify(utils.translation(32600), image=utils.get_icon_path())
        return None

    api_key = get_setting("api_key")
    if not api_key:
        utils.notify(utils.translation(32601), image=utils.get_icon_path())
        return None

    log.debug("jackett host: %s", host)
    log.debug("jackett api_key: %s", api_key[:2] + "*" * max(0, len(api_key) - 2))
    return adapter(get_setting("protocol", int))(host, api_key)


def validate_client() -> None:
    """Check the settings through the adapter the selected protocol defines.

    Each adapter validates against an endpoint its own API implements, so a Torznab
    server is checked with `t=caps` and a Native instance with `/api/v1.0/conf`;
    checking a Native-only instance through the JSON endpoint would report a failure for
    a server that is fine. When the first slot is switched off, the first enabled
    backup slot is checked instead of doing nothing.
    """
    cli = get_client()
    if cli is None:
        if get_setting("use_server") != "false":
            # get_client() already notified the user about the invalid first slot
            return
        clients = servers.extra_clients()
        if not clients:
            utils.notify(utils.translation(32603), image=utils.get_icon_path())
            return
        cli = clients[0]

    try:
        try:
            count = cli.validate()
            log.info("Settings valid, %d indexers", count)
            utils.notify(utils.translation(32006), image=utils.get_icon_path())
        except JackettError as exc:
            log.error("Validation failed: %s", exc)
            utils.set_setting("settings_validated", str(exc))
            utils.notify(utils.translation(32009), image=utils.get_icon_path())
    finally:
        addon.ADDON.openSettings()


def register_provider() -> None:
    """Register the four Elementum callbacks for the addon entry point."""
    # Imported here so the entry point stays small and the provider protocol is
    # loaded only when Elementum actually starts the addon.
    from elementum.provider import register

    register(
        lambda q: search(q),
        lambda q: search(q, "movie"),
        lambda q: search(q, "episode"),
        lambda q: search(q, "season"),
    )


def main(argv: list[str]) -> None:
    """Dispatch the addon entry point: validate, register, or explain the misuse."""
    if not argv:
        import xbmcgui

        log.error("Elementum Torrent API provider must be run through Elementum")
        xbmcgui.Dialog().ok(
            "Elementum [COLOR FF89D644]Torrent API[/COLOR]",
            utils.translation(32800),
        )
        sys.exit(1)

    if argv[0] == "validate_settings":
        validate_client()
    else:
        register_provider()


def parse_payload(method: str, payload: dict[str, Any] | str) -> dict[str, Any]:
    if method == "general":
        if "query" in payload:
            payload["title"] = payload["query"]
            payload["titles"] = {"source": payload["query"]}
        else:
            payload = {"title": payload, "titles": {"source": payload}}

    payload["titles"] = {k.lower(): v for k, v in payload["titles"].items()}

    if get_setting("kodi_language", bool):
        kodi_language = xbmc.getLanguage(xbmc.ISO_639_1)
        if not kodi_language:
            log.warning("Kodi returned empty language code...")
        elif kodi_language not in payload.get("titles", {}):
            log.info("No '%s' translation available...", kodi_language)
        else:
            payload["search_title"] = payload["titles"][kodi_language]

    if "search_title" not in payload:
        log.warning("Could not determine search language for title")
        if core.is_english(payload["title"]):
            log.info("falling back to original_en title: %s", payload["title"])
            payload["search_title"] = payload["title"]
        elif "en" in payload["titles"]:
            log.info(
                "falling back to not original english title: %s",
                payload["titles"]["en"],
            )
            payload["search_title"] = payload["titles"]["en"]
        else:
            log.warning("no original english title found. Using: %s", payload["title"])
            payload["search_title"] = payload["title"]

    payload["season_name"] = core.check_season_name(
        payload["search_title"], payload.get("season_name", "")
    )

    return payload


def filter_results(
    method: str,
    results: list[Result],
    season: int,
    season_name: str,
    episode: int,
    global_ep: int,
    ep_year: int,
    season_year: int = 0,
    start_year: int = 0,
) -> list[Result]:
    log.debug("before filter: %d results", len(results))

    if get_setting("filter_keywords_enabled", bool):
        log.info("%d ... filtering keywords", len(results))
        results = filter.keywords(results)

    if get_setting("filter_size_enabled", bool):
        log.info("%d ... filtering size", len(results))
        results = filter.size(method, results)

    if get_setting("filter_include_resolution_enabled", bool):
        log.info("%d ... filtering resolution", len(results))
        results = filter.resolution(results)

    if get_setting("filter_include_release", bool):
        log.info("%d ... filtering release type", len(results))
        results = filter.release_type(results)

    if get_setting("filter_exclude_no_seed", bool):
        log.info("%d ... filtering no seeds", len(results))
        results = filter.seed(results)

    if method == "episode" and get_setting("use_smart_show_filter", bool):
        log.info("%d ... smart-filtering show torrents", len(results))
        results = filter.tv_season_episode(
            results, season, season_name, episode, global_ep, ep_year,
            season_year, start_year,
        )

    log.debug("Resulted in %d results", len(results))
    return results


def search(payload: dict[str, Any] | str, method: str = "general") -> list[Result]:
    results: list[Result] = []
    p_dialog = None
    try:
        log.info("got req from elementum: %s", payload)
        payload = parse_payload(method, payload)
        p_dialog = PDialog(utils.translation(32602))

        cli = get_client()
        clients = servers.extra_clients()
        if cli is not None:
            clients.insert(0, cli)
        if not clients:
            utils.notify(utils.translation(32603), image=utils.get_icon_path())
            return results

        p_dialog.update(5, utils.translation(32604))
        query = core.build_query(
            payload["search_title"], payload.get("year"),
            payload.get("season"), payload.get("episode"),
        )

        # The structured values are handed to the adapter, not folded into the query:
        # an API that accepts `season` and `ep` as parameters should get them as
        # parameters, and one that does not gets the query string instead. The servers
        # are asked in parallel with one shared budget, so a server that does not answer
        # cannot make the search outlive what Elementum is willing to wait for.

        started = time.monotonic()
        results = servers.search(
            clients, payload, method, query, get_setting("max_results", int)
        )
        log.info(
            "%d torrents from %d server(s) in %.2fs for %r",
            len(results), len(clients), time.monotonic() - started, query,
        )
        if not results:
            return results

        p_dialog.update(50, utils.translation(32750))
        results = filter_results(
            method, results, payload.get("season"), payload.get("season_name", ""),
            payload.get("episode"), payload.get("absolute_number"), payload.get("year"),
            payload.get("season_year"), payload.get("show_year"),
        )

        p_dialog.update(90, utils.translation(32753))
        results = core.sort_results(results, get_setting("sort_by", int))

        p_dialog.update(100)
        return results[:get_setting("max_results", int)]
    except JackettError as exc:
        # The user gets the reason, not a generic "connection error": on a weak
        # device the log is not what the user reads.
        log.error("Jackett request failed: %s", exc)
        utils.notify(utils.translation(32700).format(exc),
                    image=utils.get_icon_path())
        results = []
    except Exception:  # noqa: BLE001
        # Boundary of the Elementum callback: `register()` requires a list, so an
        # unexpected error must be reported to the user and logged, not propagated
        # into the RPC as silence. Narrowing this catch would turn real bugs into a
        # silent empty result, which the contract test forbids.
        utils.notify(utils.translation(32703), image=utils.get_icon_path())
        # `traceback` pulls 46 modules and 26.8 ms on a desktop, 250 ms on the Pi, on a
        # cold process, and Elementum starts a new process for every search. It is
        # only needed when something failed, so it is imported here, not at the top.
        import traceback

        log.error("Got exception: %s", traceback.format_exc())
        results = []
    finally:
        if p_dialog is not None:
            p_dialog.close()

    return results
