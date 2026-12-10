import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtQuick import QQuickItem
from pytestqt.qtbot import QtBot

from openweir.host.base import ProxyGroup, Rule
from tests.support.window import Loaded, find_all, kind


def top(item: QQuickItem) -> float:
    return item.mapToScene(QPointF()).y()


def offset(view: QQuickItem) -> float:
    return view.property("contentY") - view.property("originY")


@pytest.mark.parametrize("narrow", [False, True], ids=["default", "minimum"])
def test_profile_groups_and_rules_scroll_independently(
    qtbot: QtBot, loaded: Loaded, monkeypatch: pytest.MonkeyPatch, narrow: bool
) -> None:
    groups = [ProxyGroup(f"Group {i}", "Selector", "DIRECT", ()) for i in range(40)]
    rules = [Rule("DOMAIN", f"rule-{i:03d}.example", "DIRECT", "") for i in range(500)]
    models = loaded.view_models

    async def list_groups() -> list[ProxyGroup]:
        return groups

    async def list_rules() -> list[Rule]:
        return rules

    monkeypatch.setattr(models.host, "list_groups", list_groups)
    monkeypatch.setattr(models.host, "list_rules", list_rules)
    if narrow:
        loaded.window.setWidth(loaded.window.minimumWidth())
        loaded.window.setHeight(loaded.window.minimumHeight())
    qtbot.waitUntil(lambda: models.overview.property("connected"))
    models.shell.setPage("routing")
    qtbot.waitUntil(lambda: models.routing._profile_routes.property("running"))

    page = loaded.item(lambda item: kind(item) == "RoutingPage")
    group_list, rule_list = find_all(page, lambda item: kind(item) == "QQuickListView")
    qtbot.waitUntil(lambda: rule_list.property("count") == len(rules))
    qtbot.wait(50)
    search = loaded.item(lambda item: kind(item) == "SearchField")
    header = loaded.item(lambda item: item.property("text") == "匹配")
    assert loaded.on_screen(search)
    assert loaded.on_screen(header)
    # Side by side down to the narrowest window, which the rail leaves room for.
    assert top(group_list) + group_list.height() == pytest.approx(
        top(rule_list) + rule_list.height()
    )
    assert (
        group_list.mapToScene(QPointF(group_list.width(), 0)).x()
        < rule_list.mapToScene(QPointF()).x()
    )
    assert 0 < len(find_all(rule_list, lambda item: bool(item.property("match")))) < 40

    fixed = (top(search), top(header))
    loaded.wheel(qtbot, rule_list, 10)
    qtbot.waitUntil(lambda: not rule_list.property("moving"))
    assert offset(rule_list) > 0
    assert offset(group_list) == 0
    assert (top(search), top(header)) == fixed

    rule_offset = offset(rule_list)
    loaded.wheel(qtbot, group_list, 10)
    qtbot.waitUntil(lambda: not group_list.property("moving"))
    group_offset = offset(group_list)
    assert group_offset > 0
    assert offset(rule_list) == rule_offset
    assert (top(search), top(header)) == fixed

    table = rule_list.parentItem()
    assert table is not None
    assert table.activeFocusOnTab()
    table.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_PageDown)
    assert offset(rule_list) > rule_offset
    assert offset(group_list) == group_offset
    # Home and End go to the first and the last rule (DESIGN.md "只读规则表").
    loaded.key(qtbot, Qt.Key.Key_End)
    assert rule_list.property("atYEnd")
    assert find_all(rule_list, lambda item: item.property("match") == "DOMAIN,rule-499.example")
    loaded.key(qtbot, Qt.Key.Key_Home)
    assert offset(rule_list) == 0
    assert offset(group_list) == group_offset
    loaded.key(qtbot, Qt.Key.Key_PageDown)

    search.forceActiveFocus()
    loaded.type(qtbot, "rule-499")
    qtbot.waitUntil(lambda: rule_list.property("count") == 1)
    assert offset(rule_list) == 0
    assert offset(group_list) == group_offset
    loaded.type(qtbot, "-no-match")
    qtbot.waitUntil(lambda: rule_list.property("count") == 0)
    assert loaded.on_screen(loaded.item(lambda item: item.property("text") == "没有匹配的规则"))
    assert (top(search), top(header)) == fixed
    assert loaded.warnings == []


def test_reselecting_my_plan_cancels_automatic_recovery(qtbot: QtBot, loaded: Loaded) -> None:
    models = loaded.view_models
    qtbot.waitUntil(lambda: models.overview.property("connected"))
    done: list[bool] = []

    async def remove_all() -> bool:
        for profile in models.library.snapshot().profiles:
            await models.library.profiles.remove(profile.id)
        return True

    models.runner.submit(remove_all(), done.append)
    qtbot.waitUntil(lambda: bool(done))
    assert models.library.routing_snapshot().state.resume_profile
    models.routing.reload()
    models.shell.setPage("routing")
    qtbot.waitUntil(lambda: models.routing.property("mode") == "plan")
    control = loaded.item(lambda item: kind(item) == "SegmentedControl")
    (selected,) = find_all(control, lambda item: item.property("selected") is True)
    point = selected.mapToScene(QPointF(selected.width() / 2, selected.height() / 2)).toPoint()
    qtbot.mouseClick(loaded.window, Qt.MouseButton.LeftButton, pos=point)
    qtbot.waitUntil(lambda: not models.library.routing_snapshot().state.resume_profile)
    assert models.routing.property("mode") == "plan"
    assert not loaded.warnings
