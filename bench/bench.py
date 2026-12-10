# bench/bench.py
"""Hot path: what one search costs on a device.

Elementum starts a new process for every search, so an import is part of the hot path,
not a one-time cost. This measures the parsers, the caps cache, and the single-server
path against the multi-server path.

Run with: py -3 bench/bench.py
        py -3 bench/bench.py <path to the src of the addon it was copied from>
The second form measures only the JSON path, which is the one the reference addon has,
and is what "must not degrade" is checked against.
"""
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOCK = os.path.join(REPO, "tests", "mock_kodi")
ITEMS = 1200
PASSES = 50


def cold_import(module, path):
    """Import cost on a fresh process, in ms and modules."""
    code = (
        "import importlib, sys, time;"
        "base = len(sys.modules); t = time.perf_counter();"
        f"importlib.import_module({module!r});"
        "print('%.1f ms, +%d modules' % (1000 * (time.perf_counter() - t), "
        "len(sys.modules) - base))"
    )
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([MOCK, path]))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, env=env, check=False)
    return out.stdout.strip() or out.stderr.strip()


def throughput(name, call):
    """ns per item, best of PASSES runs."""
    best = None
    for _ in range(PASSES):
        started = time.perf_counter()
        result = call()
        elapsed = time.perf_counter() - started
        if not result:
            raise SystemExit(f"{name}: nothing parsed")
        per = elapsed / len(result)
        best = per if best is None else min(best, per)
    return best * 1_000_000_000


def json_data():
    return {"Results": [
        {"Title": f"Some Show (2007) S01E{index % 25 + 1:02d} 1080p WEB-DL",
         "Tracker": "rutracker", "Size": 1_500_000_000, "Seeders": 5, "Peers": 2,
         "MagnetUri": "magnet:?xt=urn:btih:" + format(index, "040x")}
        for index in range(ITEMS)]}


def native_data():
    return [
        {"title": f"Some Show (2007) S01E{index % 25 + 1:02d} 1080p WEB-DL",
         "tracker": "rutracker", "size": 1_500_000_000, "seeders": 5, "peers": 2,
         "magnet": "magnet:?xt=urn:btih:" + format(index, "040x"),
         "languages": ["ru"]}
        for index in range(ITEMS)]


def xml_data():
    head = (b'<?xml version="1.0" encoding="utf-8"?>'
            b'<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/off">'
            b'<channel><title>JacRed</title>')
    body = b"".join(
        b"<item><title>Show S01E" + format(index % 25 + 1, "02").encode()
        + b" 1080p WEB-DL</title><link>magnet:?xt=urn:btih:"
        + format(index, "040x").encode()
        + b"</link><size>1500000000</size>"
        b'<torznab:attr name="seeders" value="5"/>'
        b'<torznab:attr name="language" value="Russian"/></item>'
        for index in range(ITEMS)
    )
    return head + body + b"</channel></rss>"


def cache_read():
    """A caps cache hit: written once, then read the way a search reads it."""
    import tempfile

    import xbmcaddon

    xbmcaddon._reset_all()
    directory = tempfile.mkdtemp(prefix="bench-caps-")
    xbmcaddon._set_addon_info("profile", directory)
    import caps

    body = (b'<caps><searching><tv-search available="yes" '
            b'supportedParams="q,season,ep,imdbid"/></searching>'
            b'<categories><category id="5000"/></categories></caps>')
    if caps.store(body, "http://jac.red", "1") is None:
        raise SystemExit("cache write failed")
    started = time.perf_counter()
    for _ in range(200):
        if caps.read("http://jac.red", "1") is None:
            raise SystemExit("cache read missed")
    return (time.perf_counter() - started) / 200 * 1_000_000


def pool_cost():
    """The cost of the pool itself: no network, clients that answer at once."""
    import client
    import servers

    class Answering(client.SearchClient):
        def path(self):
            return "/"

        def build_params(self, payload):
            return {}

        def parse(self, body):
            return []

        def validate(self):
            return 0

        def search(self, query, limit):
            return self.results

    payload = {"query": "Some Show 2007 S01E03", "limit": 20}
    one = Answering("http://a", "k")
    one.results = [{"info_hash": "a" * 40, "name": "x"}]
    many = [Answering(f"http://{index}", "k") for index in range(3)]
    for position, cli in enumerate(many):
        cli.results = [{"info_hash": format(position, "040x"), "name": "x"}]

    def best(clients):
        fastest = None
        for _ in range(30):
            started = time.perf_counter()
            if not servers.search(clients, payload, "general", "q", 20):
                raise SystemExit("nothing came back")
            elapsed = time.perf_counter() - started
            fastest = elapsed if fastest is None else min(fastest, elapsed)
        return fastest

    return best([one]) * 1000, best(many) * 1000


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "src")
    sys.path.insert(0, MOCK)
    sys.path.insert(0, src)

    import jsonparser

    print(f"src: {src}")
    print(f"parse {ITEMS} items, ns per item")
    json_ns = throughput("json", lambda: jsonparser.parse_results(json_data(), ""))
    print(f"  json    {json_ns:.0f}")

    if os.path.isfile(os.path.join(src, "nativeparser.py")):
        import nativeparser
        import xmlparser

        native_ns = throughput("native", lambda: nativeparser.parse(native_data(), ""))
        xml_ns = throughput("xml", lambda: xmlparser.parse(xml_data(), ""))
        print(f"  native  {native_ns:.0f}")
        print(f"  xml     {xml_ns:.0f}")
        print("\ncold import, fresh process")
        for module in ("re", "xml.etree.ElementTree", "concurrent.futures"):
            print(f"  {module:28} {cold_import(module, src)}")
        print(f"\ncaps cache hit: {cache_read():.1f} us per search")
        single, multi = pool_cost()
        print(f"search path, no network: one server {single:.2f} ms, "
              f"three servers {multi:.2f} ms")


if __name__ == "__main__":
    main()
