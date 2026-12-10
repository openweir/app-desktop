"""The main window under test, and ways to look into it: its items, their texts, what the
keyboard reaches and what a screen reader is told."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QAccessible, QGuiApplication, QKeyEvent, QWheelEvent
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QSignalSpy, QTest
from pytestqt.qtbot import QtBot

from openweir.viewmodels.composition import ViewModels

FRAME_TIMEOUT_MS = 5000


def find(item: QQuickItem, test: Callable[[QQuickItem], bool]) -> QQuickItem | None:
    """The first visible item under ``item`` that passes ``test``."""
    if item.isVisible() and test(item):
        return item
    for child in item.childItems():
        if (found := find(child, test)) is not None:
            return found
    return None


def find_all(item: QQuickItem, test: Callable[[QQuickItem], bool]) -> list[QQuickItem]:
    """Every visible item under ``item`` that passes ``test``."""
    if not item.isVisible():
        return []
    found = [item] if test(item) else []
    for child in item.childItems():
        found += find_all(child, test)
    return found


def texts(item: QQuickItem) -> set[str]:
    """Every ``text`` shown under ``item``."""
    found = {text} if isinstance(text := item.property("text"), str) and text else set()
    for child in item.childItems():
        found |= texts(child)
    return found


def kind(item: QQuickItem) -> str:
    """The QML type an item was declared as, such as ``AppButton``."""
    return item.metaObject().className().split("_QML")[0]


PAGES = frozenset(
    {
        "HomePage",
        "ProfilesPage",
        "RoutingPage",
        "ActivityPage",
        "AccountsPage",
        "SettingsPage",
    }
)


def every_item(item: QQuickItem) -> Iterator[QQuickItem]:
    """``item`` and everything under it, shown or not."""
    yield item
    for child in item.childItems():
        yield from every_item(child)


def pages(window: QQuickWindow) -> set[str]:
    """The pages made in the main window, shown or not; none while it has let them go
    (Main.qml)."""
    return {kind(item) for item in every_item(window.contentItem())} & PAGES


@dataclass(frozen=True)
class Accessible:
    """What a screen reader is told about an item."""

    role: QAccessible.Role
    name: str
    description: str
    checked: bool
    selected: bool


def accessible(item: QQuickItem) -> Accessible:
    """Qt Quick fills in the controls' names only while accessibility is active. Items that
    screen readers skip have the role NoRole."""
    assert QAccessible.isActive(), "needs the screen_reader fixture"
    interface = QAccessible.queryAccessibleInterface(item)
    if interface is None:
        return Accessible(QAccessible.Role.NoRole, "", "", checked=False, selected=False)
    state = interface.state()
    return Accessible(
        role=interface.role(),
        name=interface.text(QAccessible.Text.Name),
        description=interface.text(QAccessible.Text.Description),
        checked=bool(state.checked),
        selected=bool(state.selected),
    )


class Loaded:
    def __init__(
        self,
        view_models: ViewModels,
        engine: QQmlApplicationEngine,
        window: QQuickWindow,
        warnings: list[str],
    ) -> None:
        self.view_models = view_models
        self.engine = engine
        self.window = window
        self.warnings = warnings

    def focused(self) -> QQuickItem:
        item = self.window.activeFocusItem()
        assert item is not None
        return item

    def announcements(self) -> list[str]:
        """What the window tells screen readers from now on without moving the focus, oldest
        first: the messages ScreenReader.qml announces."""
        context = QQmlEngine.contextForObject(self.window)
        reader, _ = QQmlExpression(context, self.window, "ScreenReader").evaluate()
        heard: list[str] = []
        reader.announced.connect(heard.append)
        return heard

    def focused_text(self) -> str | None:
        item = self.window.activeFocusItem()
        return None if item is None else item.property("text")

    def key(
        self,
        qtbot: QtBot,
        key: Qt.Key,
        modifier: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
        wait: int = 250,  # longer than any overlay transition
    ) -> None:
        QTest.keyClick(self.window, key, modifier)
        qtbot.wait(wait)

    def type(self, qtbot: QtBot, text: str) -> None:
        """Type ``text`` into the focused field; QTest.keyClicks takes widgets only."""
        for char in text:
            for action in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                event = QKeyEvent(action, Qt.Key.Key_unknown, Qt.KeyboardModifier.NoModifier, char)
                QGuiApplication.sendEvent(self.window, event)
        qtbot.wait(50)

    def click(self, qtbot: QtBot, item: QQuickItem, x: float | None = None) -> None:
        middle = QPointF(item.width() / 2 if x is None else x, item.height() / 2)
        point = item.mapToScene(middle).toPoint()
        button, modifier = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        QTest.mouseClick(self.window, button, modifier, point)
        qtbot.wait(250)

    def wheel(self, qtbot: QtBot, item: QQuickItem, notches: int) -> None:
        """Turn the mouse wheel over the middle of ``item``, a notch a frame: down for positive
        ``notches``. How far a view scrolls depends on the notches' timing, as with a real
        wheel; scroll a view to a place by its content position instead."""
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        delta = QPoint(0, -120 if notches > 0 else 120)
        for _ in range(abs(notches)):
            event = QWheelEvent(
                point,
                self.window.mapToGlobal(point),
                QPoint(),
                delta,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            # Views read the wheel's speed from the events' times.
            event.setTimestamp(int(time.monotonic() * 1000))
            QGuiApplication.sendEvent(self.window, event)
            qtbot.wait(16)
        qtbot.wait(250)

    def item(self, test: Callable[[QQuickItem], bool]) -> QQuickItem:
        found = find(self.window.contentItem(), test)
        assert found is not None
        return found

    def show_settings(self, tab: str = "general") -> QQuickItem:
        """Open the settings page on its tab ``tab`` (general, connection or advanced), whose
        groups alone show, and return the page once the window has laid them out."""
        self.view_models.shell.setPage("settings")
        page = self.item(lambda i: kind(i) == "SettingsPage")
        page.setProperty("tab", tab)
        self.next_frame()
        return page

    def next_frame(self) -> None:
        """Wait for the window's next frame. Qt Quick lays out what changed, such as rows
        that just showed, only as it prepares a frame; until then they keep the places they
        had while hidden, where a click lands on whatever lies there now."""
        if not self.window.isVisible():
            return
        assert QTest.qWaitForWindowExposed(self.window, FRAME_TIMEOUT_MS)
        frame = QSignalSpy(self.window.afterAnimating)
        self.window.update()
        assert frame.wait(FRAME_TIMEOUT_MS)

    def overlay_items(self, test: Callable[[QQuickItem], bool]) -> list[QQuickItem]:
        """Items in the window's overlays, such as an open menu or dialog."""
        root = self.window.contentItem().parentItem() or self.window.contentItem()
        return find_all(root, test)

    def focus_ring(self, item: QQuickItem) -> QQuickItem | None:
        """The focus ring drawn for ``item``, if one shows: a control draws its own, and a
        text area its scroll view's."""
        for owner in (item, item.parentItem()):
            if owner is None:
                continue
            for ring in find_all(owner, lambda i: kind(i) == "FocusRing"):
                if ring.isVisible() and ring.opacity() > 0:
                    return ring
        return None

    def on_screen(self, item: QQuickItem) -> bool:
        """Whether ``item`` shows inside the window and every view that clips it: wholly, or
        as much of it as the narrowest of them has room for."""
        area = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
        bounds = QRectF(0, 0, self.window.width(), self.window.height())
        parent = item.parentItem()
        while parent is not None:
            if parent.clip():
                bounds = bounds.intersected(
                    parent.mapRectToScene(QRectF(0, 0, parent.width(), parent.height()))
                )
            parent = parent.parentItem()
        shown = area.intersected(bounds)
        return (
            shown.width() >= min(area.width(), bounds.width()) - 1
            and shown.height() >= min(area.height(), bounds.height()) - 1
        )
