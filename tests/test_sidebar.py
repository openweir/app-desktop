"""The rail (DESIGN.md "侧栏导航"): its six pages, 设置 at its foot, and whether a running core
answers, which the home's server panel lists its groups by (D27)."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtQuick import QQuickItem
from pytestqt.qtbot import QtBot

from openweir.host.base import HostError, HostStatus
from openweir.models.store import ProfileStore
from openweir.viewmodels.composition import ViewModels, compose
from tests.support.simulated import SimulatedFetcher, SimulatedHost, seed_profiles
from tests.support.window import Loaded, accessible, find_all, kind

ALL = ["home", "routing", "activity", "accounts", "profiles", "settings"]
NOW = 1_800_000_000.0
Role = QAccessible.Role


def prop(view_model: QObject, name: str) -> Any:
    return view_model.property(name)


def listed(view_models: ViewModels) -> list[str]:
    return [row.page for row in prop(view_models.shell, "pages").rows]


@pytest.fixture
def view_models(qtbot: QtBot, tmp_path: Path) -> Iterator[ViewModels]:
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    built = compose(SimulatedHost(), store, SimulatedFetcher(), lambda: NOW)
    built.start()
    yield built
    built.shutdown()


def settled(view_models: ViewModels) -> bool:
    overview = view_models.overview
    return prop(overview, "connected") and not prop(overview, "busy")


def test_the_core_answers_once_connected_and_stops_as_the_switch_turns_off(
    qtbot: QtBot, tmp_path: Path
) -> None:
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    view_models = compose(SimulatedHost(), store, SimulatedFetcher(), lambda: NOW)
    shell, overview = view_models.shell, view_models.overview
    try:
        assert listed(view_models) == ALL
        assert not prop(shell, "tunnelRunning")
        view_models.start()
        qtbot.waitUntil(lambda: settled(view_models))
        assert prop(shell, "tunnelRunning")
        # The switch goes off at once, and so does the core's answer.
        overview.setConnected(False)
        assert prop(overview, "connectionChanging")
        assert not prop(shell, "tunnelRunning")
        qtbot.waitUntil(lambda: not prop(overview, "busy"))
        # Connecting: the switch is on, but no core answers until the tunnel runs.
        overview.setConnected(True)
        assert not prop(shell, "tunnelRunning")
        qtbot.waitUntil(lambda: settled(view_models))
        assert prop(shell, "tunnelRunning")
        assert listed(view_models) == ALL
    finally:
        view_models.shutdown()


def starting(host: SimulatedHost, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host, "_state", lambda: "starting")  # the service brings it back


def stopping(host: SimulatedHost, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host, "_state", lambda: "stopping")


def recovering(host: SimulatedHost, monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows after sleep: the service suspended the core and brings it back (§5.2).
    monkeypatch.setattr(host, "_running", False)
    monkeypatch.setattr(host, "recovery_state", "connecting")


def failing(code: str) -> Callable[[SimulatedHost, pytest.MonkeyPatch], None]:
    def apply(host: SimulatedHost, monkeypatch: pytest.MonkeyPatch) -> None:
        async def status() -> HostStatus:
            raise HostError(code, code)

        monkeypatch.setattr(host, "get_status", status)

    return apply


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(starting, id="starting"),
        pytest.param(stopping, id="stopping"),
        pytest.param(recovering, id="recovering"),
        pytest.param(failing("owned_by_other_user"), id="other-user"),  # D5b
        pytest.param(failing("service_unavailable"), id="no-service"),
    ],
)
def test_no_core_answers_while_none_of_this_user_runs(
    qtbot: QtBot,
    view_models: ViewModels,
    monkeypatch: pytest.MonkeyPatch,
    state: Callable[[SimulatedHost, pytest.MonkeyPatch], None],
) -> None:
    shell, overview, host = view_models.shell, view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: settled(view_models))
    state(host, monkeypatch)
    overview.refresh()
    qtbot.waitUntil(lambda: not prop(shell, "tunnelRunning"))
    assert listed(view_models) == ALL  # the pages stay
    monkeypatch.undo()
    overview.refresh()
    qtbot.waitUntil(lambda: prop(shell, "tunnelRunning"))


# -- the window -------------------------------------------------------------------------------
def tabs(loaded: Loaded) -> list[QQuickItem]:
    """The rail's tabs, top to bottom."""
    found = find_all(loaded.window.contentItem(), lambda i: kind(i) == "NavItem")
    return sorted(found, key=lambda i: i.mapToScene(QPointF(0, 0)).y())


def tab_order(qtbot: QtBot, loaded: Loaded) -> list[str]:
    """The tabs Tab visits from the first one."""
    first = tabs(loaded)[0]
    first.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    order = [first.property("page")]
    while True:
        loaded.key(qtbot, Qt.Key.Key_Tab, wait=10)
        focused = loaded.focused()
        if kind(focused) != "NavItem":
            return order
        order.append(focused.property("page"))


@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize(
    ("loaded", "names", "labels"),
    [
        (
            "zh",
            ["首页", "规则", "活动", "账号", "订阅", "设置"],
            ["首页", "规则", "活动", "账号", "订阅", "设置"],
        ),
        (
            "en",
            ["Home", "Rules", "Activity", "Accounts", "Subscriptions", "Settings"],
            ["Home", "Rules", "Activity", "Accounts", "Subs", "Settings"],
        ),
    ],
    indirect=["loaded"],
)
def test_the_rail_lists_the_pages_with_settings_at_its_foot(
    qtbot: QtBot, loaded: Loaded, names: list[str], labels: list[str]
) -> None:
    items = tabs(loaded)
    assert [t.property("page") for t in items] == ALL
    assert tab_order(qtbot, loaded) == ALL
    assert [t.property("text") for t in items] == labels
    for item, name in zip(items, names, strict=True):
        assert (accessible(item).role, accessible(item).name) == (Role.PageTab, name)
    # 设置 sits at the rail's foot, the others together below the mark.
    rail = loaded.item(lambda i: kind(i) == "Sidebar")
    foot = rail.mapToScene(QPointF(0, rail.height())).y()
    settings = items[-1].mapToScene(QPointF(0, items[-1].height())).y()
    assert foot - settings < 16
    above = items[-2].mapToScene(QPointF(0, items[-2].height())).y()
    assert above < items[0].mapToScene(QPointF(0, 0)).y() + 300
    assert loaded.warnings == []


def test_a_tab_shows_its_page(qtbot: QtBot, loaded: Loaded) -> None:
    shell = loaded.view_models.shell
    for item in tabs(loaded):
        loaded.click(qtbot, item)
        qtbot.waitUntil(lambda item=item: prop(shell, "currentPage") == item.property("page"))
        assert item.property("active")
