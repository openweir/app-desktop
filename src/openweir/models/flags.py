"""Round region flags: circle-flags 2.9.0 (MIT, github.com/HatScripts/circle-flags), fetched the
first time a region shows and kept on disk, so each is fetched once per machine. The app ships
none (DESIGN.md "地区旗帜", PRIVACY.md).

A flag comes from jsDelivr and its mirrors, then GitHub, starting with the host that answered
last (models/mirror.py). A reply is kept only if it is a small SVG that draws shapes and
nothing else, and not many of them (models/svg.py).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from openweir.models import mirror, svg
from openweir.models.regions import CODES, OTHER
from openweir.models.subscription import UrlFetcher

VERSION = "2.9.0"
HOSTS = (
    "cdn.jsdmirror.com",
    "fastly.jsdelivr.net",
    "testingcf.jsdelivr.net",
    "gcore.jsdelivr.net",
    "cdn.jsdelivr.net",
)
GITHUB = f"https://raw.githubusercontent.com/HatScripts/circle-flags/v{VERSION}/flags/{{code}}.svg"
MAX_BYTES = 16 * 1024
TIMEOUT_S = 10.0
FLAG_CODES = frozenset(code for code in CODES if code != OTHER)  # the regions with a flag

type Fetch = Callable[[str], Awaitable[bytes]]


def urls(code: str) -> list[str]:
    """Where the flag of ``code`` can be fetched, jsDelivr's hosts first, then GitHub."""
    path = f"flags/{code.lower()}.svg"
    return [mirror.jsdelivr(host, "HatScripts/circle-flags", VERSION, path) for host in HOSTS] + [
        GITHUB.format(code=code.lower())
    ]


def acceptable(body: bytes) -> bool:
    """Whether ``body`` is a flag to keep: a small SVG with no script, embedded document,
    image, event handler or link outside itself."""
    return svg.drawable(body, MAX_BYTES)


def network_fetch() -> Fetch:
    """Fetch a flag as the app fetches subscriptions: from the UI process, through the system's
    proxy settings, refusing more than MAX_BYTES."""
    fetcher = UrlFetcher(timeout_s=TIMEOUT_S, max_bytes=MAX_BYTES)

    async def fetch(url: str) -> bytes:
        return (await fetcher.fetch(url)).body

    return fetch


class FlagCache:
    """The flags on disk under ``directory``, and fetching the ones not there yet with
    ``fetch``; with no ``fetch``, only the flags already cached."""

    def __init__(self, directory: Path, fetch: Fetch | None = None) -> None:
        self.directory = directory
        self._fetch = fetch
        self._sources = mirror.Sources()

    def path(self, code: str) -> Path:
        return self.directory / f"{code.lower()}.svg"

    async def cached(self) -> dict[str, Path]:
        """The flags on disk, by region code."""

        def scan() -> dict[str, Path]:
            return {code: path for code in FLAG_CODES if self._valid(path := self.path(code))}

        return await asyncio.to_thread(scan)

    async def get(self, code: str) -> Path | None:
        """The flag of ``code`` on disk, fetched now if need be; None when it cannot be had."""
        if code not in FLAG_CODES:
            return None
        path = self.path(code)
        if await asyncio.to_thread(self._valid, path):
            return path
        if self._fetch is None:
            return None
        fetch = self._fetch

        async def flag(url: str) -> bytes:
            body = await fetch(url)
            if not acceptable(body):
                raise ValueError("not a flag")
            return body

        body = await self._sources.first_answer(urls(code), flag)
        if body is None:
            return None
        await asyncio.to_thread(mirror.save, path, body)
        return path

    @staticmethod
    def _valid(path: Path) -> bool:
        try:
            with path.open("rb") as file:
                return acceptable(file.read(MAX_BYTES + 1))
        except OSError:
            return False
