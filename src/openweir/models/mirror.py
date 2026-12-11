"""Files on GitHub fetched from whichever source answers: GitHub and jsDelivr's CDNs serve the
same files, and any of them may be blocked or down where the app runs. The region flags
(models/flags.py) and the provider list (models/provider/directory.py) come this way, tried in
order from the source that answered last. What a source sends is checked by the caller, so a
source can make a fetch fail but never change what is kept."""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path


def jsdelivr(host: str, repository: str, ref: str, path: str) -> str:
    """``path`` in ``repository`` (owner/name) at ``ref``, from a jsDelivr host."""
    return f"https://{host}/gh/{repository}@{ref}/{path}"


class Sources:
    """Tries lists of URLs that name their sources in the same order, from the source that
    answered last."""

    def __init__(self, first: int = 0) -> None:
        self.first = first

    async def first_answer[T](
        self, urls: Sequence[str], attempt: Callable[[str], Awaitable[T]]
    ) -> T | None:
        """What ``attempt`` makes of the first URL it does not raise on; None when it raises
        on every one."""
        for step in range(len(urls)):
            at = (self.first + step) % len(urls)
            try:
                result = await attempt(urls[at])
            except Exception:  # whatever went wrong, the next source may answer
                continue
            self.first = at
            return result
        return None


def save(path: Path, body: bytes) -> None:
    """Write ``body`` to ``path`` whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    try:
        partial.write_bytes(body)
        partial.replace(path)
    finally:
        with contextlib.suppress(OSError):
            partial.unlink(missing_ok=True)
