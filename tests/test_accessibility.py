"""Keyboard and screen reader access (DESIGN.md "Components → 焦点", "浮层的键盘行为").

The offscreen platform tabs to every control, as Windows does and macOS does with keyboard
navigation turned on in the system settings.
"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem
from pytestqt.qtbot import QtBot

from tests.support.window import Loaded, accessible, find, find_all, kind

# The rail's pages, and after a slash the tab a page shows: each tab has controls of its own.
PAGES = [
    "home",
    "profiles",
    "routing",
    "activity/connections",
    "activity/logs",
    "settings/general",
    "settings/connection",
    "settings/advanced",
]
PAGE_TYPES = {
    "home": "HomePage",
    "profiles": "ProfilesPage",
    "routing": "RoutingPage",
    "activity": "ActivityPage",
    "settings": "SettingsPage",
}
Role = QAccessible.Role
COMMA = "，"  # noqa: RUF001  # between the parts of what a screen reader is told


def show_page(qtbot: QtBot, loaded: Loaded, page: str) -> QQuickItem:
    """Open ``page``, on the tab after its slash, once its data is in, in the smallest window,
    so that pages scroll."""
    window, view_models = loaded.window, loaded.view_models
    window.setWidth(window.minimumWidth())
    window.setHeight(window.minimumHeight())
    qtbot.waitUntil(lambda: view_models.overview.property("connected"))
    name, _, tab = page.partition("/")
    view_models.shell.setPage(name)
    if name == "home":
        qtbot.waitUntil(lambda: view_models.proxies.property("servers").rowCount() > 0)
    if tab == "connections":
        qtbot.waitUntil(lambda: view_models.connections.property("total") > 0)
    if tab == "logs":
        qtbot.waitUntil(lambda: view_models.logs.property("count") > 0)
    if name == "routing":
        qtbot.waitUntil(lambda: view_models.routing._profile_routes.property("running"))
    content = loaded.item(lambda i: kind(i) == PAGE_TYPES[name])
    if tab:
        content.setProperty("tab", tab)
    qtbot.wait(100)
    return content


def nav_item(loaded: Loaded, page: str) -> QQuickItem:
    """The rail's tab of ``page``, whatever tab of it shows."""
    name = page.partition("/")[0]
    return loaded.item(lambda i: kind(i) == "NavItem" and i.property("page") == name)


def tab_cycle(qtbot: QtBot, loaded: Loaded, start: QQuickItem) -> list[QQuickItem]:
    """The controls Tab visits from ``start`` until it comes back to it."""
    start.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    stops = [start]
    for _ in range(200):
        loaded.key(qtbot, Qt.Key.Key_Tab, wait=10)
        focused = loaded.focused()
        if focused is start:
            return stops
        assert focused not in stops, "Tab went round without coming back to the start"
        stops.append(focused)
    raise AssertionError("Tab never came back to the start")


def describe(item: QQuickItem) -> str:
    return f"{kind(item)} {item.property('text')!r}"


@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize("loaded", ["zh", "en"], indirect=True)
@pytest.mark.parametrize("page", PAGES)
def test_tab_reaches_every_control_with_a_name_and_a_ring(
    qtbot: QtBot, loaded: Loaded, page: str
) -> None:
    content = show_page(qtbot, loaded, page)
    stops = tab_cycle(qtbot, loaded, nav_item(loaded, page))

    # Every control of the page is on the way, in the order it is read.
    controls = find_all(content, lambda i: i.activeFocusOnTab() and i.isEnabled())
    missing = [describe(c) for c in controls if c not in stops]
    assert missing == []

    for stop in stops:
        stop.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        qtbot.wait(10)
        info = accessible(stop)
        assert info.name.strip(), f"{describe(stop)} has no accessible name"
        assert info.role not in (Role.NoRole, Role.Client, Role.Pane), describe(stop)
        assert loaded.focus_ring(stop) is not None, f"{describe(stop)} shows no focus ring"
        assert loaded.on_screen(stop), f"{describe(stop)} is scrolled out of view"
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize("loaded", ["zh", "en"], indirect=True)
def test_my_plan_is_reached_by_tab_with_names_and_rings(qtbot: QtBot, loaded: Loaded) -> None:
    """The plan side of the routing page: the rules, their boxes, names and menus."""
    routing = loaded.view_models.routing
    content = show_page(qtbot, loaded, "routing")
    with qtbot.waitSignal(routing.routingChanged):
        routing.setMode("plan")
    qtbot.waitUntil(lambda: len(routing.plan_rules().property("rows").rows) == 6)
    qtbot.wait(100)
    stops = tab_cycle(qtbot, loaded, nav_item(loaded, "routing"))
    controls = find_all(content, lambda i: i.activeFocusOnTab() and i.isEnabled())
    assert [describe(c) for c in controls if c not in stops] == []
    for stop in stops:
        stop.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        qtbot.wait(10)
        info = accessible(stop)
        assert info.name.strip(), f"{describe(stop)} has no accessible name"
        assert loaded.focus_ring(stop) is not None, f"{describe(stop)} shows no focus ring"
        assert loaded.on_screen(stop), f"{describe(stop)} is scrolled out of view"
    names = [accessible(stop).name for stop in stops]
    assert names.count("启用「OpenAI」" if "启用「广告」" in names else "Enable “OpenAI”") == 1
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_custom_controls_tell_their_role_and_state(qtbot: QtBot, loaded: Loaded) -> None:
    show_page(qtbot, loaded, "home")
    overview = loaded.view_models.overview

    card = loaded.item(lambda i: kind(i) == "ConnectionCard")
    segments = find_all(card, lambda i: accessible(i).role == Role.RadioButton)
    assert [(accessible(s).name, accessible(s).checked) for s in segments] == [
        ("智能", True),
        ("全局", False),
        ("直连", False),
    ]
    group = find(card, lambda i: kind(i) == "SegmentedControl")
    assert group is not None
    assert (accessible(group).role, accessible(group).name) == (Role.Grouping, "模式")

    # The only connection control, whose name tells the state (DESIGN.md "连接卡片").
    connection = loaded.item(lambda i: i.objectName() == "connectButton")
    place = overview.property("exitPlace") or overview.property("nodeName")
    assert accessible(connection).role == Role.Button
    assert accessible(connection).name == f"已连接{COMMA}{place}{COMMA}断开"

    usage = loaded.item(lambda i: kind(i) == "UsageBar")
    assert accessible(usage).role == Role.ProgressBar

    # The state at the map's top left: a status bar that reads the title and where traffic
    # goes, whose title is a heading (DESIGN.md "状态区").
    status = loaded.item(lambda i: i.objectName() == "homeStatus")
    assert accessible(status).role == Role.StatusBar
    heading = find(status, lambda i: accessible(i).role == Role.Heading)
    assert heading is not None
    assert accessible(heading).name == overview.property("homeTitle") == "已保护"
    qtbot.waitUntil(
        lambda: (
            accessible(status).name
            == f"{overview.property('homeTitle')}{COMMA}{overview.property('homeDetail')}"
        )
    )

    nav = nav_item(loaded, "home")
    assert (accessible(nav).role, accessible(nav).selected) == (Role.PageTab, True)

    show_page(qtbot, loaded, "settings/connection")
    select = loaded.item(lambda i: kind(i) == "AppSelect")
    assert (accessible(select).role, accessible(select).name) == (Role.ComboBox, "TUN 协议栈")
    assert accessible(select).description == "mips"
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_switch_between_views_is_a_tab_list(qtbot: QtBot, loaded: Loaded) -> None:
    """The plan's 规则 / 策略组 switch shows another view of the plan: a tab list whose
    segments are tabs, unlike the radio buttons of other segmented controls (DESIGN.md
    "分段控件")."""
    routing = loaded.view_models.routing
    page = show_page(qtbot, loaded, "routing")
    with qtbot.waitSignal(routing.routingChanged):
        routing.setMode("plan")
    qtbot.wait(100)
    (views,) = find_all(
        page, lambda i: kind(i) == "SegmentedControl" and accessible(i).name == "方案内容"
    )
    assert accessible(views).role == Role.PageTabList

    def tabs() -> list[tuple[QAccessible.Role, str, bool]]:
        segments = find_all(views, lambda i: kind(i) == "Segment")
        return [(accessible(s).role, accessible(s).name, accessible(s).selected) for s in segments]

    assert tabs() == [(Role.PageTab, "规则", True), (Role.PageTab, "策略组", False)]
    page.setProperty("tab", "groups")
    qtbot.wait(50)
    assert tabs() == [(Role.PageTab, "规则", False), (Role.PageTab, "策略组", True)]

    (mode,) = find_all(
        page, lambda i: kind(i) == "SegmentedControl" and accessible(i).name == "分流方式"
    )
    assert accessible(mode).role == Role.Grouping
    radios = find_all(mode, lambda i: accessible(i).role == Role.RadioButton)
    assert len(radios) == 2
    assert not any(accessible(r).selected for r in radios)
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize(
    ("loaded", "version", "joined"),
    [("zh", "版本 {}", f"OpenAI{COMMA}订阅 A"), ("en", "Version {}", "OpenAI, 订阅 A")],
    indirect=["loaded"],
)
def test_names_built_from_parts_follow_the_language(
    qtbot: QtBot, loaded: Loaded, version: str, joined: str
) -> None:
    """Translators choose the word order of a name built around a value, and the separator
    between the parts a screen reader reads (DESIGN.md "英文文案")."""
    about = loaded.view_models.about
    page = show_page(qtbot, loaded, "settings")
    value = find(page, lambda i: i.property("text") == about.property("version"))
    assert value is not None
    assert accessible(value).name == version.format(about.property("version"))

    context = QQmlEngine.contextForObject(loaded.window)
    expression = QQmlExpression(
        context, loaded.window, 'ScreenReader.join(["OpenAI", "", "订阅 A"])'
    )
    assert expression.evaluate()[0] == joined
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_the_undo_hint_is_read_out_as_it_shows(qtbot: QtBot, loaded: Loaded) -> None:
    """The hint takes the status text's place without taking the focus, so it is announced
    (DESIGN.md "撤销提示")."""
    routing = loaded.view_models.routing
    show_page(qtbot, loaded, "routing")
    with qtbot.waitSignal(routing.routingChanged):
        routing.setMode("plan")
    rows = routing.plan_rules().property("rows")
    qtbot.waitUntil(lambda: len(rows.rows) == 6)
    heard = loaded.announcements()
    rule = rows.rows[0]
    routing.plan_rules().removeRule(rule.id)
    qtbot.waitUntil(lambda: heard == [f"已删除「{rule.name}」"])
    header = loaded.item(lambda i: kind(i) == "PageHeader")
    hint = find(header, lambda i: accessible(i).name == f"已删除「{rule.name}」")
    assert hint is not None
    assert accessible(hint).role == Role.StaticText

    # Undoing puts the rule back; the status text that returns is not announced.
    routing.undo()
    qtbot.waitUntil(lambda: len(rows.rows) == 6 and routing.property("undoText") == "")
    qtbot.wait(50)
    assert heard == [f"已删除「{rule.name}」"]
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_rows_and_menus_are_read_out(qtbot: QtBot, loaded: Loaded) -> None:
    content = show_page(qtbot, loaded, "profiles")
    rows = find_all(content, lambda i: kind(i) == "ProfileRow")
    first = accessible(rows[0])
    assert (first.role, first.name) == (Role.ListItem, "示例订阅 A")
    # The caption line, then the usage, the expiry and the last update.
    assert first.description.startswith(
        f"订阅 · sub.example.com · 9 个节点 · 规则使用中{COMMA}用量 "
    )
    assert "2026-12-31" in first.description

    more = find(rows[1], lambda i: kind(i) == "IconButton")
    assert more is not None
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    items = loaded.overlay_items(lambda i: kind(i) == "AppMenuItem")
    names = [(accessible(i).role, accessible(i).name) for i in items]
    assert names == [
        (Role.MenuItem, "编辑信息…"),
        (Role.MenuItem, "更新"),
        (Role.MenuItem, "每 12 小时自动更新"),
        (Role.MenuItem, "复制订阅链接"),
        (Role.MenuItem, "编辑覆写…"),
        (Role.MenuItem, "使用它的规则"),
        (Role.MenuItem, "不加入节点池"),
        (Role.MenuItem, "删除"),
    ]
    assert not accessible(items[2]).checked  # 示例订阅 B is updated by hand
    loaded.key(qtbot, Qt.Key.Key_Escape)

    show_page(qtbot, loaded, "activity/connections")
    table = loaded.item(lambda i: kind(i) == "ConnectionsPage")
    box = find(table, lambda i: accessible(i).role == Role.Table)
    assert box is not None
    row = find(table, lambda i: kind(i) == "ConnectionRow")
    assert row is not None
    assert accessible(row).role == Role.Row
    assert accessible(row).description  # rule, chain and rates
    assert loaded.warnings == []


def test_keyboard_alone_imports_uses_and_deletes_a_profile(qtbot: QtBot, loaded: Loaded) -> None:
    view_models = loaded.view_models
    profiles = view_models.profiles
    qtbot.waitUntil(lambda: view_models.overview.property("connected"))
    loaded.window.requestActivate()

    def tab_to(text: str, limit: int = 40, key: Qt.Key = Qt.Key.Key_Tab) -> QQuickItem:
        for _ in range(limit):
            loaded.key(qtbot, key, wait=10)
            if loaded.focused_text() == text:
                return loaded.focused()
        raise AssertionError(f"Tab never reached {text!r}")

    # The sidebar first: Space opens the subscriptions page.
    tab_to("订阅")
    loaded.key(qtbot, Qt.Key.Key_Space)
    assert view_models.shell.property("currentPage") == "profiles"

    # Import from a link: 添加 opens its menu, whose 从链接导入… opens the form on the link;
    # Enter imports, and the focus goes back to 添加, with its ring.
    add_button = tab_to("添加")
    loaded.key(qtbot, Qt.Key.Key_Space)
    focus_menu_item(qtbot, loaded, "从链接导入…")
    loaded.key(qtbot, Qt.Key.Key_Return)
    assert kind(loaded.focused()) == "AppTextField"
    loaded.type(qtbot, "https://new.example.com/sub")
    loaded.key(qtbot, Qt.Key.Key_Tab)
    loaded.type(qtbot, "键盘订阅")
    with qtbot.waitSignal(profiles.imported):
        loaded.key(qtbot, Qt.Key.Key_Return, wait=0)
    qtbot.waitUntil(lambda: loaded.focused() is add_button)
    assert add_button.property("visualFocus")

    # Into the list: each row's menu button is a stop, and the arrows move between them.
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert accessible_name(loaded.focused()) == "示例订阅 A 的更多操作"
    for _ in range(3):
        loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
    more = loaded.focused()
    assert accessible_name(more) == "键盘订阅 的更多操作"

    # 使用它的规则 routes with its rules and goes to the routing page.
    loaded.key(qtbot, Qt.Key.Key_Space)
    focus_menu_item(qtbot, loaded, "使用它的规则")
    with qtbot.waitSignal(profiles.applied):
        loaded.key(qtbot, Qt.Key.Key_Return, wait=0)
    assert view_models.shell.property("currentPage") == "routing"
    assert profiles.property("activeName") == "键盘订阅"

    # Back to the list: its menu reaches 删除 and Enter runs it; the confirmation starts on
    # 取消. The rules in use go to the earliest other subscription with rules.
    view_models.shell.setPage("profiles")
    qtbot.wait(200)  # the menu fades out
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    focus_menu_item(qtbot, loaded, "删除")
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: loaded.focused_text() == "取消")
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert loaded.focused_text() == "删除"
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: profiles.property("summary") == "3 份订阅")
    assert profiles.property("activeName") == "示例订阅 A"

    # It was the last row: the focus goes to the row above, with its ring.
    qtbot.waitUntil(lambda: accessible_name(loaded.focused()) == "本地配置 的更多操作")
    assert loaded.focused().property("visualFocus")
    assert loaded.warnings == []


def accessible_name(item: QQuickItem) -> str:
    """The name a control states for itself in QML, without turning accessibility on."""
    return str(item.property("accessibleName") or "")


def more_button(loaded: Loaded, name: str) -> QQuickItem:
    page = loaded.item(lambda i: kind(i) == "ProfilesPage")
    row = find(page, lambda i: kind(i) == "ProfileRow" and i.property("name") == name)
    assert row is not None
    more = find(row, lambda i: kind(i) == "IconButton")
    assert more is not None
    return more


def focus_menu_item(qtbot: QtBot, loaded: Loaded, text: str) -> None:
    """Find an enabled item with arrows, without depending on unrelated menu entries."""
    for _ in range(16):
        loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
        if loaded.focused_text() == text:
            return
    raise AssertionError(f"keyboard could not reach menu item {text!r}")


def open_menu_item(qtbot: QtBot, loaded: Loaded, more: QQuickItem, text: str) -> None:
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    focus_menu_item(qtbot, loaded, text)
    loaded.key(qtbot, Qt.Key.Key_Return)


def test_deleting_a_row_focuses_the_one_that_takes_its_place(qtbot: QtBot, loaded: Loaded) -> None:
    profiles = loaded.view_models.profiles
    show_page(qtbot, loaded, "profiles")
    open_menu_item(qtbot, loaded, more_button(loaded, "示例订阅 B"), "删除")
    qtbot.waitUntil(lambda: loaded.focused_text() == "取消")
    loaded.key(qtbot, Qt.Key.Key_Tab)
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: profiles.property("summary") == "2 份订阅")
    qtbot.waitUntil(lambda: accessible_name(loaded.focused()) == "本地配置 的更多操作")
    assert kind(loaded.focused()) == "IconButton"
    assert loaded.focused().property("visualFocus")

    # Cancelling leaves the focus where the menu was opened.
    more = more_button(loaded, "本地配置")
    open_menu_item(qtbot, loaded, more, "删除")
    qtbot.waitUntil(lambda: loaded.focused_text() == "取消")
    loaded.key(qtbot, Qt.Key.Key_Escape, wait=0)
    qtbot.waitUntil(lambda: loaded.focused() is more)
    assert more.property("visualFocus")
    assert loaded.warnings == []


def test_moving_a_rule_from_its_menu_keeps_the_focus_on_it(qtbot: QtBot, loaded: Loaded) -> None:
    """上移 and 下移 reorder the rows in place: the focus follows the rule to its new row
    (DESIGN.md "可排序列表")."""
    routing = loaded.view_models.routing
    show_page(qtbot, loaded, "routing")
    with qtbot.waitSignal(routing.routingChanged):
        routing.setMode("plan")
    rows = routing.plan_rules().property("rows")
    qtbot.waitUntil(lambda: len(rows.rows) == 6)
    qtbot.wait(100)
    first, second = rows.rows[0].name, rows.rows[1].name
    page = loaded.item(lambda i: kind(i) == "RoutingPage")

    def more(name: str) -> QQuickItem:
        found = find(page, lambda i: accessible_name(i) == f"「{name}」的更多操作")
        assert found is not None
        return found

    top, below = more(first), more(second)
    open_menu_item(qtbot, loaded, top, "下移")
    qtbot.waitUntil(lambda: [r.name for r in rows.rows[:2]] == [second, first])
    qtbot.waitUntil(lambda: accessible_name(loaded.focused()) == f"「{first}」的更多操作")
    assert loaded.focused() is below  # the second row shows it now
    assert below.property("visualFocus")

    open_menu_item(qtbot, loaded, below, "上移")
    qtbot.waitUntil(lambda: [r.name for r in rows.rows[:2]] == [first, second])
    qtbot.waitUntil(lambda: loaded.focused() is top)
    assert accessible_name(top) == f"「{first}」的更多操作"
    assert top.property("visualFocus")
    assert loaded.warnings == []


def test_saving_an_override_returns_to_the_rows_more_button(qtbot: QtBot, loaded: Loaded) -> None:
    profiles = loaded.view_models.profiles
    show_page(qtbot, loaded, "profiles")
    more = more_button(loaded, "示例订阅 B")

    def edit() -> None:
        open_menu_item(qtbot, loaded, more, "编辑覆写…")
        qtbot.waitUntil(lambda: kind(loaded.focused()).startswith("TextArea"))

    # Esc cancels from inside the editor.
    edit()
    loaded.key(qtbot, Qt.Key.Key_Escape, wait=0)
    qtbot.waitUntil(lambda: loaded.focused() is more)
    assert more.property("visualFocus")

    edit()
    loaded.type(qtbot, "mode: direct\n")
    with qtbot.waitSignal(profiles.overrideSaved):
        loaded.key(qtbot, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier, wait=0)
    qtbot.waitUntil(lambda: loaded.focused() is more)  # the row was updated, not rebuilt
    assert more.property("visualFocus")
    assert loaded.view_models.profiles.property("model").rows[1].hasOverride
    assert loaded.warnings == []


def test_lists_keep_the_focus_while_they_update(qtbot: QtBot, loaded: Loaded) -> None:
    view_models = loaded.view_models
    show_page(qtbot, loaded, "profiles")
    more = more_button(loaded, "示例订阅 B")
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    view_models.profiles.updateProfile("sample-b")  # rewrites the row twice
    qtbot.waitUntil(lambda: not view_models.profiles.property("model").rows[1].updating)
    assert loaded.focused() is more

    # Selecting a node in the home's server panel from the keyboard: the core confirms it and
    # the list updates in place.
    page = show_page(qtbot, loaded, "home")
    node = find(page, lambda i: kind(i) == "ServerRowItem" and i.property("label") == "香港 02")
    assert node is not None
    assert not node.property("selected")
    node.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    with qtbot.waitSignal(view_models.proxies.selectionApplied):
        loaded.key(qtbot, Qt.Key.Key_Space, wait=0)
    # The overview and the server panel each read the selection again; wait for both.
    qtbot.waitUntil(
        lambda: view_models.overview.property("nodeName") == "香港 02" and node.property("selected")
    )
    assert loaded.focused() is node
    assert node.property("label") == "香港 02"
    loaded.key(qtbot, Qt.Key.Key_Down)
    assert loaded.focused().property("label") != "香港 02"  # the arrows move between rows
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_the_row_the_arrows_select_in_a_table_is_read_out(qtbot: QtBot, loaded: Loaded) -> None:
    """The table keeps the focus while the arrows move the selection, so the row it moves
    to is announced as the row itself reads (DESIGN.md "表格", "读屏")."""
    connections = loaded.view_models.connections
    page = show_page(qtbot, loaded, "activity/connections")
    table = find(page, lambda i: accessible(i).role == Role.Table)
    assert table is not None
    table.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    heard = loaded.announcements()

    def selected_row() -> QQuickItem:
        selected = connections.property("detail")["id"]
        return loaded.item(lambda i: i.property("connectionId") == selected)

    loaded.key(qtbot, Qt.Key.Key_Down)
    first = accessible(selected_row())
    assert connections.property("selectedIndex") == 0
    loaded.key(qtbot, Qt.Key.Key_Down)
    second = accessible(selected_row())
    assert connections.property("selectedIndex") == 1
    # The rates and the duration in the description change every second.
    assert [said.split(f"{COMMA}规则 ")[0] for said in heard] == [first.name, second.name]
    for said, row in zip(heard, (first, second), strict=True):
        assert said.startswith(f"{row.name}{COMMA}规则 ")

    loaded.key(qtbot, Qt.Key.Key_Home)
    loaded.key(qtbot, Qt.Key.Key_Home)  # the selection does not move: nothing to say
    assert len(heard) == 3
    assert loaded.focused() is table
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_searchable_lists_arrows_skip_rows_in_use(qtbot: QtBot, loaded: Loaded) -> None:
    """The highlight passes over the services the plan has already, and the row it moves to
    is announced, as Space's change is (DESIGN.md "可搜索列表")."""
    routing = loaded.view_models.routing
    show_page(qtbot, loaded, "routing")
    with qtbot.waitSignal(routing.routingChanged):
        routing.setMode("plan")
    editor = routing._editor
    with qtbot.waitSignal(editor.opened):
        editor.openAdd()
    editor.setKind("service")
    qtbot.wait(100)
    rows = editor.property("services").rows
    # The plan has the first few services: 私有网络, 国内常用, 广告, OpenAI and so on.
    first = next(n for n, row in enumerate(rows) if not row.added)
    assert first > 0
    assert not rows[first + 1].added

    (box,) = loaded.overlay_items(lambda i: kind(i) == "PickList" and accessible(i).name == "服务")
    view = find(box, lambda i: kind(i) == "QQuickListView")
    assert view is not None
    search = loaded.overlay_items(lambda i: kind(i) == "SearchField" and i.isVisible())[0]
    search.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    heard = loaded.announcements()
    # ↓ in the search box enters the list, on its first row that can be checked; the row
    # that takes the focus is read out as such.
    loaded.key(qtbot, Qt.Key.Key_Down)
    assert view.property("currentIndex") == first
    assert loaded.focused().property("name") == rows[first].name
    assert heard == []
    # The arrows move the focus among the rows without screen readers hearing of it.
    loaded.key(qtbot, Qt.Key.Key_Down)
    assert view.property("currentIndex") == first + 1
    loaded.key(qtbot, Qt.Key.Key_Up)
    loaded.key(qtbot, Qt.Key.Key_Up)  # only rows in use above: it stays
    assert view.property("currentIndex") == first
    assert heard == [f"{rows[first + 1].name}{COMMA}未勾选", f"{rows[first].name}{COMMA}未勾选"]

    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: editor.property("services").rows[first].picked)
    assert heard[-1] == f"{rows[first].name}{COMMA}已勾选"
    assert loaded.warnings == []
