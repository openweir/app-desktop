"""The built-in provider list (models/provider/directory.py, docs/accounts.md §7.3): what a list
must hold, as the router's plugin reads it; GitHub first, then jsDelivr's CDNs, from the source
that answered last, remembered across runs; a reply that is no list moves on to the next source;
no redirect is followed and no more than 64 KiB is read. Logos come from the providers' sites
and are kept when the window can draw them. A fake GET stands in for the network, a server on
127.0.0.1 for GET itself."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from openweir.models import svg
from openweir.models.provider.directory import (
    MAX_BYTES,
    MAX_PROVIDERS,
    SOURCES,
    Listed,
    ProviderDirectory,
    ProviderListError,
    logo_type,
    network_get,
    parse,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
LOGO_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#4f46e5"/></svg>'  # noqa: E501
LOGO = "https://panel.example.com/api/v1/app/logos/site/logo"


def body(*providers: dict[str, Any]) -> bytes:
    return json.dumps({"providers": list(providers)}).encode()


LIST = body(
    {"name": "示例云", "url": "https://panel.example.com", "logo": LOGO},
    {"name": "示例服务商 A", "url": "https://a.example.net"},
)


class FakeGet:
    """Answers each URL with what ``replies`` gives its host (or the whole URL), a failure for
    one it lacks, and records the URLs asked for with their limits."""

    def __init__(self, replies: dict[str, bytes | Exception]) -> None:
        self.replies = replies
        self.asked: list[tuple[str, int]] = []

    async def __call__(self, url: str, limit: int) -> bytes:
        self.asked.append((url, limit))
        reply = self.replies.get(url, self.replies.get(url.split("/")[2], OSError("unreachable")))
        if isinstance(reply, Exception):
            raise reply
        return reply

    def hosts(self) -> list[str]:
        return [url.split("/")[2] for url, _ in self.asked]


def test_the_sources_are_github_then_the_cdns() -> None:
    assert SOURCES == (
        "https://raw.githubusercontent.com/openweir/assets/main/providers.json",
        "https://cdn.jsdmirror.com/gh/openweir/assets@main/providers.json",
        "https://cdn.jsdmirror.cn/gh/openweir/assets@main/providers.json",
        "https://fastly.jsdelivr.net/gh/openweir/assets@main/providers.json",
        "https://gcore.jsdelivr.net/gh/openweir/assets@main/providers.json",
        "https://cdn.jsdelivr.net/gh/openweir/assets@main/providers.json",
    )
    # No GitHub accelerator: the list says where passwords go.
    assert all("ghfast" not in url and "ghproxy" not in url for url in SOURCES)


def test_a_list_names_each_provider_by_origin() -> None:
    assert parse(
        body(
            {"name": "  示例云  ", "url": "https://Panel.Example.com/", "logo": LOGO},
            {"name": "示例服务商 A", "url": "https://a.example.net:8443"},
            {"name": "Example", "url": "https://example.org:443", "logo": None},
            # A logo that is no https URL is left out, not the provider.
            {
                "name": "示例服务商 B",
                "url": "https://b.example.net",
                "logo": "http://b.example.net/l.png",
            },
            {
                "name": "示例服务商 C",
                "url": "https://c.example.net",
                "logo": "https://" + "c" * 600,
            },
            # The same origin again is the first one.
            {"name": "示例云 2", "url": "https://panel.example.com"},
        )
    ) == (
        Listed("示例云", "https://panel.example.com", LOGO),
        Listed("示例服务商 A", "https://a.example.net:8443", ""),
        Listed("Example", "https://example.org", ""),
        Listed("示例服务商 B", "https://b.example.net", ""),
        Listed("示例服务商 C", "https://c.example.net", ""),
    )


@pytest.mark.parametrize(
    "reply",
    [
        b"",
        b"<html>blocked</html>",
        b"[]",
        b'{"providers": {}}',
        body(),
        body(*({"name": f"P{i}", "url": f"https://p{i}.example.com"} for i in range(65))),
        b"[" * 100_000,
        body({"url": "https://a.example.net"}),
        body({"name": "   ", "url": "https://a.example.net"}),
        body({"name": "x" * 65, "url": "https://a.example.net"}),
        body({"name": "示例\u0000", "url": "https://a.example.net"}),
        body({"name": "示例​", "url": "https://a.example.net"}),
        body({"name": 1, "url": "https://a.example.net"}),
        body({"name": "示例", "url": "http://a.example.net"}),
        body({"name": "示例", "url": "https://a.example.net/login"}),
        body({"name": "示例", "url": "https://a.example.net/?x=1"}),
        body({"name": "示例", "url": "https://a.example.net/#x"}),
        body({"name": "示例", "url": "https://user:pass@a.example.net"}),
        body({"name": "示例", "url": "https://a.example.net:99999"}),
        body({"name": "示例", "url": "https://"}),
        body({"name": "示例", "url": "https://" + "a" * 250 + ".net"}),
        body({"name": "示例", "url": "https://a.example.net", "logo": 5}),
        body("a provider"),  # type: ignore[arg-type]
    ],
    ids=[
        "empty",
        "a web page",
        "an array",
        "providers not an array",
        "no providers",
        "too many",
        "nested too deep",
        "no name",
        "a blank name",
        "a long name",
        "a control character",
        "a format character",
        "a name that is no text",
        "http",
        "a path",
        "a query",
        "a fragment",
        "a user name",
        "a bad port",
        "no host",
        "a long URL",
        "a logo that is no text",
        "a provider that is no object",
    ],
)
def test_a_reply_that_is_no_list_is_refused(reply: bytes) -> None:
    with pytest.raises(ProviderListError):
        parse(reply)


def test_a_list_takes_as_many_providers_as_the_router() -> None:
    providers = [{"name": f"P{i}", "url": f"https://p{i}.example.com"} for i in range(64)]
    assert len(parse(body(*providers))) == MAX_PROVIDERS


def test_bad_replies_and_failures_move_on_to_the_next_source(tmp_path: Path) -> None:
    get = FakeGet(
        {
            "raw.githubusercontent.com": OSError("timed out"),
            "cdn.jsdmirror.com": b"<html>captive portal</html>",
            "cdn.jsdmirror.cn": body({"name": "示例", "url": "http://a.example.net"}),
            "fastly.jsdelivr.net": LIST,
        }
    )
    directory = ProviderDirectory(get, tmp_path)
    assert asyncio.run(directory.providers()) == parse(LIST)
    assert get.hosts() == [
        "raw.githubusercontent.com",
        "cdn.jsdmirror.com",
        "cdn.jsdmirror.cn",
        "fastly.jsdelivr.net",
    ]
    assert {limit for _, limit in get.asked} == {MAX_BYTES}
    # The next fetch starts with the source that answered, in this run and the next.
    get.asked.clear()
    asyncio.run(directory.providers())
    assert get.hosts() == ["fastly.jsdelivr.net"]
    get.asked.clear()
    asyncio.run(ProviderDirectory(get, tmp_path).providers())
    assert get.hosts() == ["fastly.jsdelivr.net"]
    # It fails now: the rest are tried in turn, GitHub again among them.
    get.replies["fastly.jsdelivr.net"] = OSError("reset")
    get.replies["raw.githubusercontent.com"] = LIST
    get.asked.clear()
    asyncio.run(directory.providers())
    assert get.hosts() == [
        "fastly.jsdelivr.net",
        "gcore.jsdelivr.net",
        "cdn.jsdelivr.net",
        "raw.githubusercontent.com",
    ]
    asyncio.run(ProviderDirectory(get, tmp_path).providers())
    assert get.hosts()[-1] == "raw.githubusercontent.com"


def test_no_source_is_no_list(tmp_path: Path) -> None:
    get = FakeGet({})
    with pytest.raises(ProviderListError):
        asyncio.run(ProviderDirectory(get, tmp_path).providers())
    assert len(get.asked) == len(SOURCES)
    with pytest.raises(ProviderListError):
        asyncio.run(ProviderDirectory(None, tmp_path).providers())
    # A remembered source that is none of them starts from GitHub.
    (tmp_path / "source").write_text("https://ghfast.top/x", "utf-8")
    get.replies["cdn.jsdelivr.net"] = LIST
    get.asked.clear()
    asyncio.run(ProviderDirectory(get, tmp_path).providers())
    assert get.hosts()[0] == "raw.githubusercontent.com"


def test_logos_the_window_can_draw() -> None:
    assert logo_type(PNG) == "png"
    assert logo_type(b"RIFF\x10\x00\x00\x00WEBPVP8 ") == "webp"
    assert logo_type(LOGO_SVG) == "svg"
    assert logo_type(LOGO_SVG.replace(b"</svg>", b"<script>x()</script></svg>")) is None
    assert logo_type(LOGO_SVG.replace(b"</svg>", b"<style>*{}</style></svg>")) is None
    assert logo_type(b"\x00\x00\x01\x00") is None  # an icon file: not drawn in packaged builds
    assert logo_type(b"<html/>") is None
    assert not svg.drawable(LOGO_SVG, len(LOGO_SVG) - 1)


def test_a_logo_is_fetched_once_a_run_and_kept(tmp_path: Path) -> None:
    get = FakeGet({LOGO: PNG})
    directory = ProviderDirectory(get, tmp_path)
    path = asyncio.run(directory.logo(LOGO))
    assert path is not None
    assert path.parent == tmp_path / "logos"
    assert path.suffix == ".png"
    assert path.read_bytes() == PNG
    assert asyncio.run(directory.logo(LOGO)) == path
    assert len(get.asked) == 1
    # The next run fetches it again; the site now has an SVG, which replaces it.
    get.replies[LOGO] = LOGO_SVG
    again = asyncio.run(ProviderDirectory(get, tmp_path).logo(LOGO))
    assert again is not None
    assert again.suffix == ".svg"
    assert [p.name for p in (tmp_path / "logos").iterdir()] == [again.name]
    # The site cannot be reached, or sends what cannot be drawn: the one kept stays.
    get.replies[LOGO] = OSError("unreachable")
    assert asyncio.run(ProviderDirectory(get, tmp_path).logo(LOGO)) == again
    get.replies[LOGO] = b"<html/>"
    assert asyncio.run(ProviderDirectory(get, tmp_path).logo(LOGO)) == again
    # None ever came: there is none.
    assert asyncio.run(ProviderDirectory(get, tmp_path).logo(LOGO + "?v=2")) is None
    assert asyncio.run(ProviderDirectory(None, tmp_path / "none").logo(LOGO)) is None


class _Server:
    """Answers GETs on 127.0.0.1 by path: a list, a redirect to it, one byte too many, a 404."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                server.paths.append(self.path)
                if self.path == "/list":
                    self._send(200, LIST)
                elif self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/list")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif self.path == "/large":
                    self._send(200, b" " * (MAX_BYTES + 1))
                elif self.path == "/partial":
                    self._send(203, LIST)
                else:
                    self._send(404, b"Not Found")

            def _send(self, status: int, payload: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        ).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Server]:
    monkeypatch.setenv("no_proxy", "*")
    made = _Server()
    yield made
    made.close()


def test_get_takes_a_200_within_the_limit_and_follows_no_redirect(server: _Server) -> None:
    get = network_get()
    assert asyncio.run(get(f"{server.base}/list", MAX_BYTES)) == LIST
    for path, why in (
        ("/redirect", "302"),
        ("/large", "too large"),
        ("/partial", "HTTP 203"),
        ("/missing", "404"),
    ):
        with pytest.raises(OSError, match=why):
            asyncio.run(get(f"{server.base}{path}", MAX_BYTES))
    assert server.paths == ["/list", "/redirect", "/large", "/partial", "/missing"]
