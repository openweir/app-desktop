import asyncio
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from openweir.models.profiles import ProfileError, Usage
from openweir.models.subscription import (
    USER_AGENT,
    UrlFetcher,
    decode_config,
    parse_userinfo,
    read_config_file,
    suggested_name,
)
from tests.support.simulated import SAMPLE_CONFIG


@pytest.mark.parametrize(
    ("header", "usage"),
    [
        (
            "upload=455727941; download=6174315083; total=1073741824000; expire=1671815872",
            Usage(455727941, 6174315083, 1073741824000, 1671815872),
        ),
        ("upload=1;download=2;total=3", Usage(1, 2, 3, 0)),
        ("Upload = 1.5e3; expire=", Usage(1500, 0, 0, 0)),
        ("download=-5; total=nan; color=blue", Usage(0, 0, 0, 0)),
        ("color=blue", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_userinfo(header: str | None, usage: Usage | None) -> None:
    assert parse_userinfo(header) == usage


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ('attachment; filename="My Sub.yaml"', "My Sub"),
        ("attachment; filename*=UTF-8''%E7%A4%BA%E4%BE%8B%E8%AE%A2%E9%98%85", "示例订阅"),
        ('attachment; filename="../../etc/x.yml"', "x"),
        ("inline", None),
        (None, None),
    ],
)
def test_suggested_name(header: str | None, name: str | None) -> None:
    assert suggested_name(header) == name


def test_decode_config() -> None:
    assert decode_config("﻿proxies: []".encode()) == "proxies: []"
    for body, code in ((b"\xff\xfe", "not_text"), (b" \n", "empty_config")):
        with pytest.raises(ProfileError) as raised:
            decode_config(body)
        assert raised.value.code == code


def test_read_config_file(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_bytes(SAMPLE_CONFIG.encode())  # write_text would turn \n into \r\n on Windows
    assert read_config_file(path) == SAMPLE_CONFIG
    with pytest.raises(ProfileError) as raised:
        read_config_file(tmp_path / "missing.yaml")
    assert raised.value.code == "file_unreadable"


class _Handler(BaseHTTPRequestHandler):
    agents: ClassVar[list[str]] = []
    usage_headers: ClassVar[dict[str, str]] = {
        "Subscription-Userinfo": "upload=1; download=2; total=10; expire=99",
    }

    def do_GET(self) -> None:
        self.agents.append(self.headers.get("User-Agent", ""))
        if self.path == "/missing":
            self.send_error(404)
            return
        if self.path == "/to-ftp":
            self.send_response(302)
            self.send_header("Location", "ftp://127.0.0.1/sub.yaml")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = SAMPLE_CONFIG.encode() if self.path != "/big" else b"x" * 4096
        self.send_response(200)
        self.send_header("Content-Type", "text/yaml; charset=utf-8")
        for name, value in self.usage_headers.items():
            self.send_header(name, value)
        self.send_header("Content-Disposition", 'attachment; filename="Local Sub.yaml"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    # Reach the loopback server directly even if the machine has a proxy configured.
    monkeypatch.setenv("no_proxy", "*")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_url_fetcher_downloads_with_usage(server: str) -> None:
    download = asyncio.run(UrlFetcher().fetch(server + "/sub"))
    assert download.body.decode() == SAMPLE_CONFIG
    assert download.usage == Usage(1, 2, 10, 99)
    assert download.filename == "Local Sub"
    assert _Handler.agents[-1] == USER_AGENT
    # OpenWeir panels serve their template to a leading OpenWeir/<version>; others match clash.meta
    assert re.fullmatch(r"OpenWeir/\S+ \((Windows|macOS|Linux)\) clash\.meta", USER_AGENT)


@pytest.mark.parametrize(
    "header",
    [
        "sUbScRiPtIoN-uSeRiNfO",
        "X-Amz-Meta-Subscription-Userinfo",
        "x-amz-meta-subscription-userinfo",
        "X-Obs-Meta-Subscription-Userinfo",
        "x-obs-meta-subscription-userinfo",
        "X-Cos-Meta-Subscription-Userinfo",
        "x-cos-meta-subscription-userinfo",
    ],
)
def test_url_fetcher_reads_usage_metadata(
    server: str, monkeypatch: pytest.MonkeyPatch, header: str
) -> None:
    monkeypatch.setattr(
        _Handler, "usage_headers", {header: "upload=1; download=2; total=10; expire=99"}
    )
    download = asyncio.run(UrlFetcher().fetch(server + "/sub"))
    assert download.usage == Usage(1, 2, 10, 99)
    assert download.body.decode() == SAMPLE_CONFIG
    assert download.filename == "Local Sub"


@pytest.mark.parametrize(
    ("headers", "usage"),
    [
        (
            {
                "X-Cos-Meta-Subscription-Userinfo": "upload=4",
                "X-Obs-Meta-Subscription-Userinfo": "upload=3",
                "X-Amz-Meta-Subscription-Userinfo": "upload=2",
                "subscription-userinfo": "upload=1",
            },
            Usage(1, 0, 0, 0),
        ),
        (
            {
                "X-Cos-Meta-Subscription-Userinfo": "upload=4",
                "X-Obs-Meta-Subscription-Userinfo": "upload=3",
                "X-Amz-Meta-Subscription-Userinfo": "upload=2",
            },
            Usage(2, 0, 0, 0),
        ),
        (
            {
                "X-Cos-Meta-Subscription-Userinfo": "upload=4",
                "X-Obs-Meta-Subscription-Userinfo": "upload=3",
            },
            Usage(3, 0, 0, 0),
        ),
        ({"X-Amz-Meta-Subscription-Userinfo": "upload=2", "Subscription-Userinfo": ""}, None),
        (
            {"X-Amz-Meta-Subscription-Userinfo": "upload=2", "Subscription-Userinfo": "color=blue"},
            None,
        ),
        (
            {"X-Amz-Meta-Subscription-Userinfo": "download=-5; total=nan; expire=99"},
            Usage(0, 0, 0, 99),
        ),
        ({"X-Amz-Meta-Subscription-Userinfo": "color=blue"}, None),
        ({}, None),
        (
            {
                "Not-Subscription-Userinfo": "upload=1",
                "X-Amz-Meta-Subscription-Userinfo-Extra": "upload=2",
                "X-Amz-MetaSubscription-Userinfo": "upload=3",
            },
            None,
        ),
    ],
)
def test_url_fetcher_selects_usage_without_merging_headers(
    server: str,
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
    usage: Usage | None,
) -> None:
    monkeypatch.setattr(_Handler, "usage_headers", headers)
    download = asyncio.run(UrlFetcher().fetch(server + "/sub"))
    assert download.usage == usage


@pytest.mark.parametrize(
    ("path", "code"),
    [("/missing", "http_error"), ("/big", "too_large")],
)
def test_url_fetcher_failures(server: str, path: str, code: str) -> None:
    with pytest.raises(ProfileError) as raised:
        asyncio.run(UrlFetcher(max_bytes=1024).fetch(server + path))
    assert raised.value.code == code


def test_url_fetcher_rejects_other_schemes_and_dead_hosts(server: str) -> None:
    fetcher = UrlFetcher(timeout_s=2)
    for url in ("file:///etc/passwd", "sub.example.com", "https://"):
        with pytest.raises(ProfileError) as raised:
            asyncio.run(fetcher.fetch(url))
        assert raised.value.code == "invalid_url"
    closed = server.rsplit(":", 1)[0] + ":1"
    with pytest.raises(ProfileError) as raised:
        asyncio.run(fetcher.fetch(closed))
    assert raised.value.code == "download_failed"


def test_a_redirect_leaves_http_for_nothing(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A subscription's link carries its token: urllib would follow it to FTP, in the clear."""
    opened: list[str] = []

    def ftp_open(handler: object, request: urllib.request.Request) -> None:
        opened.append(request.full_url)
        raise urllib.error.URLError("no FTP here")

    monkeypatch.setattr(urllib.request.FTPHandler, "ftp_open", ftp_open)
    with pytest.raises(ProfileError) as raised:
        asyncio.run(UrlFetcher().fetch(server + "/to-ftp"))
    assert raised.value.code == "http_error"
    assert opened == []
