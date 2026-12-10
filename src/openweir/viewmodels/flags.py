"""Flags ViewModel: the round flag of a region where the UI shows one (DESIGN.md "地区旗帜").

A region tile asks for its flag with ``flagUrl`` and shows the two-letter code until the flag
is on disk. The flags already cached are read once; the missing ones are fetched a few at a
time, off the UI thread, and only while the window shows: hidden, it has let its pages go, and
nothing asks for a flag."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from functools import partial
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from openweir.models.flags import FLAG_CODES, FlagCache
from openweir.viewmodels.common.async_runner import AsyncRunner

QML_IMPORT_NAME = "OpenWeir"
QML_IMPORT_MAJOR_VERSION = 1

PARALLEL = 3  # flags fetched at once
RETRY_S = 600  # after a flag no host gave, likely offline: the wait before fetching more


@QmlElement
@QmlUncreatable("FlagsViewModel is created in Python and injected into the view.")  # pyright: ignore[reportCallIssue]
class FlagsViewModel(QObject):
    changed = Signal()  # flags arrived

    def __init__(
        self,
        cache: FlagCache,
        runner: AsyncRunner,
        parent: QObject | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self._cache = cache
        self._runner = runner
        self._clock = clock
        self._urls: dict[str, str] = {}
        self._queue: deque[str] = deque()  # the flags asked for and not on disk, in order
        self._running: set[str] = set()
        self._retry_at: dict[str, float] = {}
        self._scan = "due"  # reading the flags on disk: "due", "running" or "done"
        self._active = True
        self._revision = 0
        self._resume = QTimer(self)
        self._resume.setSingleShot(True)
        self._resume.timeout.connect(self._pump)

    @Property(int, notify=changed)
    def revision(self) -> int:
        """Counts the times flags arrived; a binding that reads it calls ``flagUrl`` again."""
        return self._revision

    @Slot(str, result=str)
    def flagUrl(self, code: str) -> str:
        """The flag of the region ``code`` as a file: URL, or "" while it is not on disk yet,
        which asks for it."""
        if code not in FLAG_CODES:
            return ""
        if (url := self._urls.get(code)) is not None:
            return url
        if code not in self._running and code not in self._queue:
            self._queue.append(code)
            self._pump()
        return ""

    def set_active(self, active: bool) -> None:
        """Whether flags may be read and fetched: while the window shows."""
        self._active = active
        self._pump()

    def _pump(self) -> None:
        if not self._active or not self._queue:
            return
        if self._scan != "done":
            if self._scan == "due":
                self._scan = "running"
                self._runner.submit(self._cache.cached(), self._found, lambda _: self._found({}))
            return
        while self._queue and len(self._running) < PARALLEL and not self._resume.isActive():
            code = self._queue.popleft()
            if (wait := self._retry_at.get(code, 0) - self._clock()) > 0:
                self._queue.appendleft(code)
                self._resume.start(int(wait * 1000) + 1)
                return
            self._running.add(code)
            self._runner.submit(
                self._cache.get(code), partial(self._got, code), partial(self._missed, code)
            )

    def _found(self, paths: dict[str, Path]) -> None:
        self._scan = "done"
        for code, path in paths.items():
            self._urls[code] = QUrl.fromLocalFile(str(path)).toString()
        self._queue = deque(code for code in self._queue if code not in self._urls)
        if paths:
            self._arrived()
        self._pump()

    def _got(self, code: str, path: Path | None) -> None:
        if path is None:
            self._missed(code)
            return
        self._running.discard(code)
        self._urls[code] = QUrl.fromLocalFile(str(path)).toString()
        self._arrived()
        self._pump()

    def _missed(self, code: str, _: BaseException | None = None) -> None:
        """No host gave the flag, or the disk would not keep it: the tile stays, and the flag
        is asked for again after the others, a while later."""
        self._running.discard(code)
        self._retry_at[code] = self._clock() + RETRY_S
        self._queue.append(code)
        self._resume.start(RETRY_S * 1000)

    def _arrived(self) -> None:
        self._revision += 1
        self.changed.emit()
