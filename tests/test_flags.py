"""The regions' round flags (DESIGN.md "地区旗帜"): fetched from jsDelivr, its mirrors and
GitHub, in order, from the host that answered last; kept on disk only when the reply is a small
SVG of shapes; read again from disk rather than fetched; fetched a few at a time, and only while
the window shows. A fake fetch stands in for the network."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from pytestqt.qtbot import QtBot

from openweir.models.flags import FLAG_CODES, MAX_BYTES, FlagCache, acceptable, urls
from openweir.viewmodels.common.async_runner import AsyncRunner
from openweir.viewmodels.flags import FlagsViewModel

FLAG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><mask id="a"><circle cx="256" cy="256" r="256" fill="#fff"/></mask><g mask="url(#a)"><path fill="#eee" d="M0 0h512v512H0z"/><circle cx="256" cy="256" r="111.3" fill="#d80027"/></g></svg>'  # noqa: E501


class FakeFetch:
    """Answers each URL with what ``replies`` gives its host, a failure for a host it lacks,
    and records the URLs asked for."""

    def __init__(self, replies: dict[str, bytes | Exception]) -> None:
        self.replies = replies
        self.asked: list[str] = []

    async def __call__(self, url: str) -> bytes:
        self.asked.append(url)
        reply = self.replies.get(url.split("/")[2], OSError("unreachable"))
        if isinstance(reply, Exception):
            raise reply
        return reply


def hosts(fetch: FakeFetch) -> list[str]:
    return [url.split("/")[2] for url in fetch.asked]


def test_the_sources_are_the_mirrors_then_github() -> None:
    assert urls("JP") == [
        "https://cdn.jsdmirror.com/gh/HatScripts/circle-flags@2.9.0/flags/jp.svg",
        "https://fastly.jsdelivr.net/gh/HatScripts/circle-flags@2.9.0/flags/jp.svg",
        "https://testingcf.jsdelivr.net/gh/HatScripts/circle-flags@2.9.0/flags/jp.svg",
        "https://gcore.jsdelivr.net/gh/HatScripts/circle-flags@2.9.0/flags/jp.svg",
        "https://cdn.jsdelivr.net/gh/HatScripts/circle-flags@2.9.0/flags/jp.svg",
        "https://raw.githubusercontent.com/HatScripts/circle-flags/v2.9.0/flags/jp.svg",
    ]
    assert len(FLAG_CODES) == 25
    assert "ZZ" not in FLAG_CODES  # 其他地区 has no flag


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"<html><body>blocked</body></html>",
        b'<?xml version="1.0"?>' + FLAG,
        FLAG.replace(b"</svg>", b"<script>alert(1)</script></svg>"),
        FLAG.replace(b"</svg>", b"<foreignObject><p>x</p></foreignObject></svg>"),
        FLAG.replace(b"</svg>", b'<image href="https://example.com/x.png"/></svg>'),
        FLAG.replace(b"<svg ", b'<svg onload="alert(1)" '),
        FLAG.replace(b"</svg>", b'<a xlink:href="https://example.com/"><path d="M0 0"/></a></svg>'),
        FLAG.replace(b'mask="url(#a)"', b'mask="url(https://example.com/m.svg#a)"'),
        FLAG.replace(b"<svg ", b'<!DOCTYPE svg [<!ENTITY x "y">]><svg '),
        FLAG + b" " * MAX_BYTES,
        b"\xff\xfe<svg/>",
    ],
    ids=[
        "empty",
        "a web page",
        "an XML declaration first",
        "script",
        "foreignObject",
        "image",
        "event handler",
        "external link",
        "external mask",
        "entities",
        "too large",
        "not UTF-8",
    ],
)
def test_a_reply_that_is_not_a_plain_flag_is_refused(body: bytes) -> None:
    assert not acceptable(body)


def bomb(levels: int, fan: int) -> bytes:
    """Each part drawn ``fan`` times by the next: small to send, ``fan ** levels`` to draw."""
    parts = [b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><defs>']
    parts.append(b'<g id="a0"><circle cx="256" cy="256" r="200" fill="#f00"/></g>')
    for level in range(1, levels + 1):
        uses = b"".join(b'<use href="#a%d"/>' % (level - 1) for _ in range(fan))
        parts.append(b'<g id="a%d">%s</g>' % (level, uses))
    parts.append(b'</defs><use href="#a%d"/></svg>' % levels)
    return b"".join(parts)


def mask_bomb(levels: int, fan: int, attribute: bytes = b'mask="url(#m%d)"') -> bytes:
    """Each mask applied ``fan`` times by the next: QtSvg draws a mask again for every shape
    it masks."""
    parts = [b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><defs>']
    parts.append(b'<mask id="m0"><circle cx="256" cy="256" r="200" fill="#fff"/></mask>')
    for level in range(1, levels + 1):
        masked = b'<rect width="512" height="512" fill="#fff" %s/>' % (attribute % (level - 1))
        parts.append(b'<mask id="m%d">%s</mask>' % (level, masked * fan))
    parts.append(
        b'</defs><rect width="512" height="512" fill="#f00" %s/></svg>' % (attribute % levels)
    )
    return b"".join(parts)


@pytest.mark.parametrize(
    "body",
    [
        bomb(6, 10),
        mask_bomb(8, 4),
        mask_bomb(8, 4, b'style="mask: url(#m%d)"'),
        FLAG.replace(b"</svg>", b'<g id="b"><use href="#b"/></g></svg>'),
        FLAG.replace(b"</svg>", b'<mask id="b"><rect mask="url(#b)"/></mask></svg>'),
        FLAG.replace(b"</svg>", b"<g>" * 2000 + b"</g>" * 2000 + b"</svg>"),
    ],
    ids=[
        "parts drawn a million times",
        "masks drawn 65,536 times",
        "masks drawn 65,536 times by style",
        "a part that draws itself",
        "a mask that masks itself",
        "nested too deep",
    ],
)
def test_a_flag_that_takes_long_to_draw_is_refused(body: bytes) -> None:
    """Drawn on the GUI thread, it would hold up the window each time the flag shows."""
    assert len(body) <= MAX_BYTES
    assert not acceptable(body)


def test_a_flag_is_accepted() -> None:
    assert acceptable(FLAG)
    # Its own parts, however quoted.
    assert acceptable(FLAG.replace(b"</svg>", b'<use href="#a"/></svg>'))
    assert acceptable(FLAG.replace(b"url(#a)", b"url('#a')"))


def test_a_flag_is_fetched_once_and_then_read_from_disk(tmp_path: Path) -> None:
    fetch = FakeFetch({"cdn.jsdmirror.com": FLAG})
    cache = FlagCache(tmp_path, fetch)
    path = asyncio.run(cache.get("JP"))
    assert path == tmp_path / "jp.svg"
    assert (tmp_path / "jp.svg").read_bytes() == FLAG
    assert hosts(fetch) == ["cdn.jsdmirror.com"]
    # Another run, as after a restart: the disk has it.
    again = FlagCache(tmp_path, fetch)
    assert asyncio.run(again.get("JP")) == path
    assert asyncio.run(again.cached()) == {"JP": path}
    assert len(fetch.asked) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["jp.svg"]  # no partial file left


def test_bad_replies_and_failures_move_on_to_the_next_host(tmp_path: Path) -> None:
    fetch = FakeFetch(
        {
            "cdn.jsdmirror.com": b"<html>captive portal</html>",
            "fastly.jsdelivr.net": OSError("timed out"),
            "testingcf.jsdelivr.net": FLAG.replace(b"</svg>", b"<script/></svg>"),
            "gcore.jsdelivr.net": FLAG,
        }
    )
    cache = FlagCache(tmp_path, fetch)
    assert asyncio.run(cache.get("HK")) == tmp_path / "hk.svg"
    assert hosts(fetch) == [
        "cdn.jsdmirror.com",
        "fastly.jsdelivr.net",
        "testingcf.jsdelivr.net",
        "gcore.jsdelivr.net",
    ]
    # The next flag starts with the host that answered.
    fetch.asked.clear()
    assert asyncio.run(cache.get("JP")) == tmp_path / "jp.svg"
    assert hosts(fetch) == ["gcore.jsdelivr.net"]


def test_a_flag_no_host_gives_is_not_kept(tmp_path: Path) -> None:
    fetch = FakeFetch({"raw.githubusercontent.com": b"404: Not Found"})
    cache = FlagCache(tmp_path, fetch)
    assert asyncio.run(cache.get("US")) is None
    assert len(fetch.asked) == 6
    assert not (tmp_path / "us.svg").exists()
    # A broken file on disk counts as none, and none is fetched without a fetch.
    (tmp_path / "us.svg").write_bytes(b"<html/>")
    assert asyncio.run(FlagCache(tmp_path).get("US")) is None
    assert asyncio.run(FlagCache(tmp_path).cached()) == {}
    assert asyncio.run(cache.get("ZZ")) is None


@pytest.fixture
def runner() -> Iterator[AsyncRunner]:
    runner = AsyncRunner()
    runner.start()
    try:
        yield runner
    finally:
        runner.shutdown()


def test_the_view_model_gives_the_code_tile_until_the_flag_arrives(
    qtbot: QtBot, tmp_path: Path, runner: AsyncRunner
) -> None:
    (tmp_path / "hk.svg").write_bytes(FLAG)  # cached by an earlier run
    fetch = FakeFetch({"cdn.jsdmirror.com": FLAG})
    flags = FlagsViewModel(FlagCache(tmp_path, fetch), runner)
    assert flags.flagUrl("ZZ") == ""
    assert flags.flagUrl("JP") == ""  # asked for; the tile shows the code meanwhile
    assert flags.flagUrl("HK") == ""
    qtbot.waitUntil(lambda: flags.flagUrl("JP") != "")
    assert flags.flagUrl("JP") == QUrl.fromLocalFile(str(tmp_path / "jp.svg")).toString()
    assert flags.flagUrl("HK") == QUrl.fromLocalFile(str(tmp_path / "hk.svg")).toString()
    assert flags.property("revision") >= 1
    assert hosts(fetch) == ["cdn.jsdmirror.com"]  # Hong Kong came from the disk


def test_flags_are_fetched_only_while_the_window_shows(
    qtbot: QtBot, tmp_path: Path, runner: AsyncRunner
) -> None:
    fetch = FakeFetch({"cdn.jsdmirror.com": FLAG})
    flags = FlagsViewModel(FlagCache(tmp_path, fetch), runner)
    flags.set_active(False)
    assert flags.flagUrl("SG") == ""
    qtbot.wait(200)
    assert fetch.asked == []
    flags.set_active(True)
    qtbot.waitUntil(lambda: flags.flagUrl("SG") != "")
    assert len(fetch.asked) == 1


def test_a_few_flags_are_fetched_at_once_and_a_failure_waits(
    qtbot: QtBot, tmp_path: Path, runner: AsyncRunner
) -> None:
    started: list[str] = []
    release = asyncio.Event()

    async def slow(url: str) -> bytes:
        started.append(url)
        await release.wait()
        raise OSError("offline")

    flags = FlagsViewModel(FlagCache(tmp_path, slow), runner)
    for code in ("HK", "JP", "SG", "US", "GB"):
        flags.flagUrl(code)
    qtbot.waitUntil(lambda: len(started) == 3)
    qtbot.wait(100)
    assert len(started) == 3  # three at a time
    runner.loop.call_soon_threadsafe(release.set)
    # Every host failed for each: likely offline, so the other two wait rather than try now.
    qtbot.waitUntil(lambda: len(started) == 3 * 6 and flags._resume.isActive())
    qtbot.wait(200)
    assert len(started) == 3 * 6
    assert flags.flagUrl("HK") == ""
