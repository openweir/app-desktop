"""Python's cycle collector runs on the GUI thread only (desktop/collector.py)."""

import gc
import threading
import weakref

from PySide6.QtCore import QCoreApplication, QObject, Qt, Slot
from pytestqt.qtbot import QtBot

from openweir.desktop import collector


class Recorder(QObject):
    """Notes the thread each QObject it watches is destroyed on: the destructor emits
    ``destroyed`` there, and a direct connection runs the slot there too."""

    def __init__(self) -> None:
        super().__init__()
        self.threads: list[str] = []

    def watch(self, watched: QObject) -> None:
        watched.destroyed.connect(self.destroyed_on, Qt.ConnectionType.DirectConnection)

    @Slot()
    def destroyed_on(self) -> None:
        self.threads.append(threading.current_thread().name)


def allocate(into: list[object]) -> None:
    """What the asyncio and worker threads do all the time, such as reading a subscription:
    keep more new objects than it takes to set the automatic collector off."""
    into.extend([] for _ in range(3 * gc.get_threshold()[0]))


def test_a_qobject_left_in_a_cycle_is_destroyed_on_the_gui_thread(qtbot: QtBot) -> None:
    """The crash: another thread's collection deleted one of the GUI thread's view models
    while the GUI thread delivered its timer or a queued call to it."""
    recorder = Recorder()

    def drop() -> None:
        view_model = QObject()
        view_model.setObjectName("view model")
        view_model.cycle = view_model  # type: ignore[attr-defined]
        recorder.watch(view_model)

    drop()
    kept: list[object] = []
    worker = threading.Thread(target=allocate, args=(kept,), name="worker")
    worker.start()
    worker.join()
    qtbot.waitUntil(lambda: bool(recorder.threads), timeout=5000)
    assert recorder.threads == [threading.main_thread().name]


def test_the_collector_collects_once_past_the_threshold(qapp: QCoreApplication) -> None:
    gc.collect()
    found = collector.install(qapp)
    assert collector.install(qapp) is found
    assert not gc.isenabled()

    class Cycle:
        pass

    cycle = Cycle()
    cycle.me = cycle  # type: ignore[attr-defined]
    gone = weakref.ref(cycle)
    del cycle
    found.collect_due()
    assert gone() is not None  # under the threshold: as the automatic collector would wait
    kept: list[object] = []
    allocate(kept)
    found.collect_due()
    assert gone() is None
