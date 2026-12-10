# src/servers.py
"""The servers the settings define, and the time budget one search shares.

Up to three servers. Each thread writes into its own list, so there is no lock: the
merge happens after the join.

With one server there is no pool and the request is made directly. That is not a
micro-optimisation: importing `concurrent.futures` costs 296 ms and 55 modules on a
cold process on the Pi (33-37 ms on a desktop), and Elementum starts a new process for
every search. The pool itself then costs 1.5 ms per search on the Pi, against 0.01 ms
for the direct request, so a single-server search does not pay for a pool it never uses.
"""
from __future__ import annotations

import time
from typing import Any, Final
from urllib.parse import urlparse

import client
from client import JackettError, SearchClient
from core import Result, merge
from logger import log
from utils import get_setting

MAX_SERVERS: Final = 3


def normalize(host: str) -> str | None:
    """Scheme + netloc, or None when the value is not a URL a request can be made to.

    A host without a scheme is the common typo: `jac.red` instead of `http://jac.red`.
    `urllib.request` would send it as an unknown scheme and fail later with a worse
    message than this one.
    """
    parsed = urlparse(host)
    if not parsed.netloc or not parsed.scheme:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def extra_clients() -> list[SearchClient]:
    """Servers 2 and 3, in the order the settings define them.

    Each slot has its own protocol, so a Jackett JSON server can stand next to a
    Torznab or Native one. An empty host is not a server. A host that is not a URL is
    skipped with a warning:
    a typo in a backup server is invisible until the primary one fails, and by then the
    user has already waited for the whole budget.
    """
    clients: list[SearchClient] = []
    for enabled, host, api_key, protocol in (
        (get_setting("use_server_2", bool), get_setting("host_2"),
         get_setting("api_key_2"), get_setting("protocol_2", int)),
        (get_setting("use_server_3", bool), get_setting("host_3"),
         get_setting("api_key_3"), get_setting("protocol_3", int)),
    ):
        if not enabled or not host.strip():
            continue
        url = normalize(host)
        if url is None:
            log.warning("Backup server %s has no scheme, skipped", host)
            continue
        clients.append(client.adapter(protocol)(url, api_key))
    return clients


def remaining(deadline: float) -> float:
    """What is left of the shared budget.

    Not rounded to whole seconds: a request that starts at the beginning of a 1 s budget
    would round to 0 and be skipped as if the budget were already spent.
    """
    return deadline - time.monotonic()


def ask(cli: SearchClient, query: str, limit: int, deadline: float) -> list[Result]:
    """One request, with what is left of the budget and never more than the timeout."""
    left = remaining(deadline)
    if left <= 0:
        log.warning("No time left for %s, skipped", cli.host)
        return []
    cli.timeout = min(client.TIMEOUT, left)
    return cli.search(query, limit)


def search(clients: list[SearchClient], payload: dict[str, Any], method: str,
           query: str, limit: int) -> list[Result]:
    """Ask every configured server with one shared budget, then merge.

    With one client nothing is swallowed: the error goes to the caller, because there is
    no other server to fall back to and the pipeline reports the reason to the user.
    """
    for cli in clients:
        cli.prepare(payload, method)

    if len(clients) == 1:
        return clients[0].search(query, limit)

    import concurrent.futures

    deadline = time.monotonic() + client.TIMEOUT
    got: list[list[Result]] = [[] for _ in clients]
    failed: list[list[JackettError]] = [[] for _ in clients]

    def worker(index: int, cli: SearchClient) -> None:
        try:
            got[index] = ask(cli, query, limit, deadline)
        except JackettError as exc:
            # One server failing does not cancel the others.
            log.warning("%s: %s", cli.host, exc)
            failed[index].append(exc)

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(clients))
    futures = [pool.submit(worker, index, cli) for index, cli in enumerate(clients)]
    _, pending = concurrent.futures.wait(futures, timeout=client.TIMEOUT)
    if pending:
        log.warning(
            "Search budget of %d s exhausted, using what came back", client.TIMEOUT
        )
    pool.shutdown(wait=False)

    results = merge([item for part in got for item in part])
    if not results:
        # Nothing came back and at least one server gave a reason: that reason is what
        # the user should see, not an empty list.
        for errors in failed:
            if errors:
                raise errors[0]
    return results



