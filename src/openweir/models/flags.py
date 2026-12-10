"""Round region flags: circle-flags 2.9.0 (MIT, github.com/HatScripts/circle-flags), fetched the
first time a region shows and kept on disk, so each is fetched once per machine. The app ships
none (DESIGN.md "地区旗帜", PRIVACY.md).

A flag comes from jsDelivr and its mirrors, then GitHub, starting with the host that answered
last. A reply is kept only if it is a small SVG that draws shapes and nothing else.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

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

# What a flag must not hold: anything that runs, embeds or reaches out. The flags are shapes
# with fills and a mask, and refer only to their own parts ("url(#a)").
_REFUSED = re.compile(
    r"<\s*(?:script|foreignobject|image|iframe|object|embed|style|!)"
    r"|\son[a-z]+\s*="
    r"|href\s*+=\s*+[\"']?+\s*+(?!#)"
    r"|url\(\s*+[\"']?+\s*+(?!#)",
    re.IGNORECASE,
)


def urls(code: str) -> list[str]:
    """Where the flag of ``code`` can be fetched, jsDelivr's hosts first, then GitHub."""
    name = code.lower()
    path = f"/gh/HatScripts/circle-flags@{VERSION}/flags/{name}.svg"
    return [f"https://{host}{path}" for host in HOSTS] + [GITHUB.format(code=name)]


def acceptable(body: bytes) -> bool:
    """Whether ``body`` is a flag to keep: a small SVG with no script, embedded document,
    image, event handler or link outside itself."""
    if not body or len(body) > MAX_BYTES:
        return False
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return text.lstrip().startswith("<svg") and _REFUSED.search(text) is None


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
        self._first = 0  # the source that answered last; the next flag tries it first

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
        sources = urls(code)
        for step in range(len(sources)):
            at = (self._first + step) % len(sources)
            try:
                body = await self._fetch(sources[at])
            except Exception:  # whatever went wrong, the next host may answer
                continue
            if not acceptable(body):
                continue
            self._first = at
            await asyncio.to_thread(self._write, path, body)
            return path
        return None

    @staticmethod
    def _valid(path: Path) -> bool:
        try:
            with path.open("rb") as file:
                return acceptable(file.read(MAX_BYTES + 1))
        except OSError:
            return False

    @staticmethod
    def _write(path: Path, body: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
        try:
            partial.write_bytes(body)
            partial.replace(path)
        finally:
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)
