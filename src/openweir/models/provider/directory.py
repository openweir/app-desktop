"""The built-in provider list (docs/accounts.md §7.3): ``providers.json`` in the openweir/assets
repository, which the first sign-in step offers before an address is typed. The router's plugin
reads the same list the same way (openwrt cmd/openweird/providers.go).

The list comes from GitHub, then jsDelivr's CDNs, starting with the source that answered last
(models/mirror.py), which is remembered across runs. Never through a GitHub accelerator: the
list says where a person's password goes, and an accelerator could rewrite it. A source's
reply counts only as an HTTP 200 of at most MAX_BYTES, with no redirect followed, holding 1 to
MAX_PROVIDERS providers, each with a printable name and an https origin; a logo that is no
https URL is left out. Anything else is no list, and the next source is asked.

A logo comes from the provider's own site, the first time the list shows in a run, and is kept
on disk when it is a PNG, a WebP or an SVG that only draws shapes (models/svg.py); the name's
first letter stands in for one that cannot be had."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import SplitResult, urlsplit

from openweir.host.workers import run_blocking
from openweir.models import mirror, svg
from openweir.models.provider.api import USER_AGENT, RefuseRedirects, origin
from openweir.models.provider.types import ProviderError

REPOSITORY = "openweir/assets"
REF = "main"
FILE = "providers.json"
CDNS = (
    "cdn.jsdmirror.com",
    "cdn.jsdmirror.cn",
    "fastly.jsdelivr.net",
    "gcore.jsdelivr.net",
    "cdn.jsdelivr.net",
)
SOURCES = (
    f"https://raw.githubusercontent.com/{REPOSITORY}/{REF}/{FILE}",
    *(mirror.jsdelivr(host, REPOSITORY, REF, FILE) for host in CDNS),
)
TIMEOUT_S = 8.0
MAX_BYTES = 64 * 1024
MAX_PROVIDERS = 64
MAX_NAME = 64  # characters
MAX_URL = 256  # bytes
MAX_LOGO_URL = 512  # bytes
MAX_LOGO_BYTES = 256 * 1024  # as large as a provider's site takes one

# What a GET of a URL answered, at most ``limit`` bytes of it; raises for anything but a 200
# within the limit.
type Get = Callable[[str, int], Awaitable[bytes]]


class ProviderListError(Exception):
    """No source gave a list."""


@dataclass(frozen=True)
class Listed:
    name: str
    origin: str  # https://host[:port], as signing in makes it
    logo: str  # an https URL, or "" for none


def parse(body: bytes) -> tuple[Listed, ...]:
    """The providers ``body`` lists, in its order, each origin once; ProviderListError for a
    body that is no list or names a provider wrongly."""
    try:
        document = json.loads(body)
    except ValueError, RecursionError:
        raise ProviderListError("not JSON") from None
    providers = document.get("providers") if isinstance(document, dict) else None
    if not isinstance(providers, list) or not 1 <= len(providers) <= MAX_PROVIDERS:
        raise ProviderListError("no providers")
    listed: dict[str, Listed] = {}
    for item in providers:
        if not isinstance(item, dict):
            raise ProviderListError("a provider that is no object")
        name, url, logo = (_text(item, key) for key in ("name", "url", "logo"))
        name = name.strip()
        site = _https(url, MAX_URL)
        if (
            site is None
            or site.path not in ("", "/")
            or site.query
            or site.fragment
            or not 0 < len(name) <= MAX_NAME
            or not name.isprintable()
        ):
            raise ProviderListError("a provider named wrongly")
        try:
            address = origin(url)
        except ProviderError:
            raise ProviderListError("a provider named wrongly") from None
        logo = logo if logo and _https(logo, MAX_LOGO_URL) is not None else ""
        listed.setdefault(address, Listed(name, address, logo))
    return tuple(listed.values())


def _text(item: dict[str, object], key: str) -> str:
    value = item.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ProviderListError(f"{key} is no text")
    return value


def _https(value: str, limit: int) -> SplitResult | None:
    """``value`` split, when it is an https URL of at most ``limit`` bytes with a host and no
    user name."""
    if len(value.encode()) > limit or any(
        c.isspace() or c == "\\" or ord(c) < 32 or ord(c) == 127 for c in value
    ):
        return None
    parts = urlsplit(value)
    try:
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname or "@" in parts.netloc:
        return None
    return parts


def logo_type(body: bytes) -> str | None:
    """The file extension of a logo the window can draw; None for anything else."""
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "webp"
    if svg.drawable(body, MAX_LOGO_BYTES):
        return "svg"
    return None


def network_get() -> Get:
    """GET from the UI process, through the system's proxy settings, as provider requests go
    (models/provider/api.py): no redirect followed, MAX_BYTES at most, TIMEOUT_S in all."""

    async def get(url: str, limit: int) -> bytes:
        async with asyncio.timeout(TIMEOUT_S):
            return await run_blocking(partial(_get, url, limit))

    return get


def _get(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(RefuseRedirects())
    with opener.open(request, timeout=TIMEOUT_S) as response:
        if response.status != 200:
            raise OSError(f"HTTP {response.status}")
        body = response.read(limit + 1)
    if len(body) > limit:
        raise OSError("too large")
    return body


class ProviderDirectory:
    """The provider list and its logos, by ``get``; with no ``get``, never a list. The logos
    and the source that answered last are kept under ``directory``."""

    def __init__(self, get: Get | None, directory: Path) -> None:
        self._get = get
        self._directory = directory
        self._sources: mirror.Sources | None = None
        self._logos: dict[str, Path | None] = {}  # fetched this run, by URL

    async def providers(self) -> tuple[Listed, ...]:
        get = self._get
        if get is None:
            raise ProviderListError("no network")
        if self._sources is None:
            self._sources = mirror.Sources(await asyncio.to_thread(self._remembered))
        sources = self._sources
        before = sources.first

        async def attempt(url: str) -> tuple[Listed, ...]:
            return parse(await get(url, MAX_BYTES))

        listed = await sources.first_answer(SOURCES, attempt)
        if listed is None:
            raise ProviderListError("no source gave the list")
        if sources.first != before:
            await asyncio.to_thread(self._remember, SOURCES[sources.first])
        return listed

    def _remembered(self) -> int:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            source = (self._directory / "source").read_text("utf-8").strip()
            if source in SOURCES:
                return SOURCES.index(source)
        return 0

    def _remember(self, source: str) -> None:
        with contextlib.suppress(OSError):
            mirror.save(self._directory / "source", source.encode())

    async def logo(self, url: str) -> Path | None:
        """The logo at ``url`` on disk, fetched once a run; the one kept from an earlier run
        when it cannot be fetched now; None when there is none."""
        if url in self._logos:
            return self._logos[url]
        name = hashlib.sha256(url.encode()).hexdigest()[:32]
        folder = self._directory / "logos"
        path: Path | None = None
        if self._get is not None:
            with contextlib.suppress(Exception):
                body = await self._get(url, MAX_LOGO_BYTES)
                if (kind := logo_type(body)) is not None:
                    path = folder / f"{name}.{kind}"
                    await asyncio.to_thread(self._replace, folder, name, path, body)
        if path is None:
            path = await asyncio.to_thread(self._kept, folder, name)
        self._logos[url] = path
        return path

    @staticmethod
    def _replace(folder: Path, name: str, path: Path, body: bytes) -> None:
        mirror.save(path, body)
        for other in folder.glob(f"{name}.*"):
            if other != path:
                other.unlink(missing_ok=True)

    @staticmethod
    def _kept(folder: Path, name: str) -> Path | None:
        for path in folder.glob(f"{name}.*"):
            with contextlib.suppress(OSError):
                if logo_type(path.read_bytes()[: MAX_LOGO_BYTES + 1]) is not None:
                    return path
        return None
