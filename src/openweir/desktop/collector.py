"""Python's cycle collector, run on the GUI thread only (docs/ui.md, "垃圾回收").

Left to itself, the collector runs on whichever thread allocates past its threshold, and the
asyncio and worker threads allocate all the time. What it frees there includes QObjects that
Python owns, which it deletes on that thread while they belong to the GUI thread, whose
event loop may be delivering their timer or a queued call to them that moment. Automatic
collection is off instead; a timer on the GUI thread collects at the same thresholds.
"""

from __future__ import annotations

import gc

from PySide6.QtCore import QCoreApplication, QObject, Qt, QTimer, Slot

INTERVAL_MS = 1000


class GuiThreadCollector(QObject):
    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self._timer.setInterval(INTERVAL_MS)
        self._timer.timeout.connect(self.collect_due)
        gc.disable()
        self._timer.start()

    @Slot()
    def collect_due(self) -> None:
        """Collect the oldest generation past its threshold, as the automatic collector
        would have on the next allocation."""
        counts, thresholds = gc.get_count(), gc.get_threshold()
        if thresholds[0] == 0 or counts[0] <= thresholds[0]:
            return
        due = [generation for generation in (1, 2) if counts[generation] > thresholds[generation]]
        gc.collect(max(due, default=0))


def install(app: QCoreApplication) -> GuiThreadCollector:
    """Once per application, on its thread; the application keeps the collector."""
    found = app.findChild(GuiThreadCollector)
    return found if found is not None else GuiThreadCollector(app)
