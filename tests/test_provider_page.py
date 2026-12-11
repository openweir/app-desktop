"""The subscriptions page and a provider's subscriptions on the 账号 page, in the window
(DESIGN.md "添加菜单", "服务商的订阅行"; docs/accounts.md §7.2, §7.4): the 添加 menu by mouse,
keyboard and screen reader, a provider row's menu and signing out from it. A stand-in for
api-edge on 127.0.0.1 answers; nothing reaches a real provider or browser."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAccessible
from PySide6.QtQuick import QQuickItem
from pytestqt.qtbot import QtBot

from openweir.models.provider import ProviderError, Session
from openweir.viewmodels import profiles as profiles_module
from openweir.viewmodels.composition import ViewModels
from tests.support.provider_server import DAY, EMAIL, PASSWORD, FakeProvider, iso
from tests.support.simulated import SAMPLE_CONFIG
from tests.support.window import Loaded, accessible, find, kind

Role = QAccessible.Role


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeProvider]:
    # Reach the loopback server directly even if the machine has a proxy configured.
    monkeypatch.setenv("no_proxy", "*")
    fake = FakeProvider()
    fake.config = SAMPLE_CONFIG.encode()  # rules of its own, so it can be used
    # The window dates billing by the real clock.
    now = time.time()
    for remote_id in fake.subscriptions:
        fake.update_subscription(
            remote_id, startAt=iso(now - 30 * DAY), periodStart=iso(now - 10 * DAY)
        )
    fake.update_subscription(7, expireAt=iso(now + 30 * DAY))
    fake.update_subscription(9, expireAt=iso(now - 2 * DAY))
    yield fake
    fake.close()


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The pages opened in the browser, which none of these tests reaches."""
    pages: list[str] = []

    def open_url(url: QUrl) -> bool:
        pages.append(url.toString())
        return True

    monkeypatch.setattr(profiles_module.QDesktopServices, "openUrl", open_url)
    return pages


def sign_in(qtbot: QtBot, view_models: ViewModels, provider: FakeProvider) -> str:
    """Sign in and sync as the sign-in dialog would, then let the page read it all again."""
    accounts = view_models.library.accounts

    async def signing_in() -> str:
        probe = await accounts.probe(provider.base)
        session = await accounts.sign_in_password(probe, EMAIL, PASSWORD)
        assert isinstance(session, Session)
        provider_id = (await accounts.complete(probe, session)).provider.id
        await accounts.sync(provider_id)
        return provider_id

    provider_id = view_models.runner.submit(signing_in()).result(timeout=20)
    sync(qtbot, view_models)
    return provider_id


def sync(qtbot: QtBot, view_models: ViewModels, provider_id: str = "") -> None:
    if provider_id:
        view_models.runner.submit(view_models.library.accounts.sync(provider_id)).result(20)
    profiles = view_models.profiles
    before = profiles._accounts
    profiles.reload()
    qtbot.waitUntil(lambda: profiles._accounts is not before)


def show_profiles(qtbot: QtBot, loaded: Loaded) -> QQuickItem:
    loaded.view_models.shell.setPage("profiles")
    qtbot.wait(100)
    return loaded.item(lambda i: kind(i) == "ProfilesPage")


def show_accounts(qtbot: QtBot, loaded: Loaded) -> QQuickItem:
    loaded.view_models.shell.setPage("accounts")
    qtbot.wait(100)
    return loaded.item(lambda i: kind(i) == "AccountsPage")


def add_button(loaded: Loaded) -> QQuickItem:
    return loaded.item(lambda i: kind(i) == "MenuButton" and i.property("text") == "添加")


def more_button(loaded: Loaded, name: str, page: str = "AccountsPage") -> QQuickItem:
    shown = loaded.item(lambda i, page=page: kind(i) == page)
    row = find(shown, lambda i: kind(i) == "ProfileRow" and i.property("name") == name)
    assert row is not None
    more = find(row, lambda i: kind(i) == "IconButton")
    assert more is not None
    return more


def menu_items(loaded: Loaded) -> list[QQuickItem]:
    return loaded.overlay_items(lambda i: kind(i) == "AppMenuItem")


def menu(loaded: Loaded) -> list[tuple[str, bool]]:
    """The open menu's items: their text, and whether a separator comes before them."""
    return [(i.property("text"), i.property("separatorBefore")) for i in menu_items(loaded)]


def pick(qtbot: QtBot, loaded: Loaded, text: str) -> None:
    """Reach an item of the open menu with the arrows, and run it."""
    for _ in range(16):
        loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
        if loaded.focused_text() == text:
            loaded.key(qtbot, Qt.Key.Key_Return)
            return
    raise AssertionError(f"the keyboard could not reach {text!r}")


def open_menu(qtbot: QtBot, loaded: Loaded, button: QQuickItem) -> None:
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: menu_items(loaded) != [])


# -- 添加 ------------------------------------------------------------------------------------------
@pytest.mark.usefixtures("screen_reader")
def test_the_add_menu_holds_every_way_to_add(qtbot: QtBot, loaded: Loaded) -> None:
    profiles = loaded.view_models.profiles
    show_profiles(qtbot, loaded)
    add = add_button(loaded)
    # One primary button, which screen readers hear as a button with a menu.
    assert add.property("variant") == "primary"
    assert (accessible(add).role, accessible(add).name) == (Role.ButtonMenu, "添加")
    assert not loaded.item(lambda i: kind(i) == "ProfilesPage").property("importOpen")

    # Space, Enter and ↓ open it, under the button, right edges aligned; Esc gives the focus
    # back to it.
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Down):
        add.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        loaded.key(qtbot, key)
        # Signing in to a provider is the 账号 page's.
        assert menu(loaded) == [
            ("从链接导入…", False),
            ("导入文件…", False),
            ("导入节点…", False),
        ], key
        assert all(accessible(i).role == Role.MenuItem for i in menu_items(loaded))
        first = menu_items(loaded)[0]
        right = first.mapToScene(first.boundingRect().topRight()).x()
        assert right <= add.mapToScene(add.boundingRect().topRight()).x()
        loaded.key(qtbot, Qt.Key.Key_Escape)
        qtbot.waitUntil(lambda: loaded.focused() is add)
        assert add.property("visualFocus")

    # While an import runs, the imports wait.
    profiles._importing = True
    profiles.changed.emit()
    open_menu(qtbot, loaded, add)
    assert [i.isEnabled() for i in menu_items(loaded)] == [False, False, False]
    loaded.key(qtbot, Qt.Key.Key_Escape)
    profiles._importing = False
    profiles.changed.emit()
    assert loaded.warnings == []


def test_importing_from_a_link_opens_the_form_from_the_menu(qtbot: QtBot, loaded: Loaded) -> None:
    page = show_profiles(qtbot, loaded)
    add = add_button(loaded)
    open_menu(qtbot, loaded, add)
    pick(qtbot, loaded, "从链接导入…")
    assert page.property("importOpen")
    assert kind(loaded.focused()) == "AppTextField"
    # The form's 导入 is the one primary button now; the menu still works.
    assert add.property("variant") == "secondary"
    assert add.isEnabled()

    # Chosen again, it only takes the focus back to the link.
    loaded.type(qtbot, "https://new.example.com/sub")
    open_menu(qtbot, loaded, add)
    pick(qtbot, loaded, "从链接导入…")
    assert kind(loaded.focused()) == "AppTextField"
    assert loaded.focused_text() == "https://new.example.com/sub"

    # Closing the form gives the focus back to 添加.
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert not page.property("importOpen")
    qtbot.waitUntil(lambda: loaded.focused() is add)
    assert add.property("variant") == "primary"
    assert loaded.warnings == []


def test_the_node_dialog_gives_the_focus_back_to_add(qtbot: QtBot, loaded: Loaded) -> None:
    show_profiles(qtbot, loaded)
    add = add_button(loaded)
    open_menu(qtbot, loaded, add)
    pick(qtbot, loaded, "导入节点…")
    qtbot.waitUntil(lambda: loaded.overlay_items(lambda i: kind(i) == "CodeEditor") != [])
    loaded.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: loaded.focused() is add)
    assert loaded.warnings == []


# -- a provider's rows, on the 账号 page -----------------------------------------------------------
def test_a_provider_row_has_the_accounts_menu(
    qtbot: QtBot, loaded: Loaded, provider: FakeProvider, opened: list[str]
) -> None:
    view_models = loaded.view_models
    provider_id = sign_in(qtbot, view_models, provider)
    profiles_page = show_profiles(qtbot, loaded)
    # Not on the subscriptions page, which lists the others.
    assert find(profiles_page, lambda i: i.property("name") == "专业版") is None
    page = show_accounts(qtbot, loaded)
    qtbot.waitUntil(lambda: find(page, lambda i: i.property("name") == "专业版") is not None)

    # The caption: the site and the account; 基础版 has run out, in the warning colour.
    row = find(page, lambda i: kind(i) == "ProfileRow" and i.property("name") == "基础版")
    assert row is not None
    assert find(row, lambda i: kind(i) == "Badge" and i.property("text") == "已到期") is not None
    assert row.property("source") == "示例服务商 · user@example.com"

    # Its menu has the account's pages and sign-out instead of 编辑信息…, the link and 删除.
    pro = more_button(loaded, "专业版")
    open_menu(qtbot, loaded, pro)
    assert menu(loaded) == [
        ("更新", False),
        ("每 24 小时自动更新", False),
        ("编辑覆写…", False),
        ("使用它的规则", False),
        ("不加入节点池", False),
        ("在网页上续费", True),
        ("退出「示例服务商」", True),
    ]
    pick(qtbot, loaded, "在网页上续费")
    assert opened == [f"{provider.base}/subscription?id=7"]

    # One the account lost can be deleted, and has nothing to renew.
    del provider.subscriptions[9]
    sync(qtbot, view_models, provider_id)
    open_menu(qtbot, loaded, more_button(loaded, "基础版"))
    assert [text for text, _ in menu(loaded)][-3:] == ["不加入节点池", "删除", "退出「示例服务商」"]
    assert menu(loaded)[-2:] == [("删除", True), ("退出「示例服务商」", False)]
    loaded.key(qtbot, Qt.Key.Key_Escape)

    # Once the session ends, the menu offers to sign in again: the steps on this page, on the
    # provider's address; put away, they give the focus back to the menu's button.
    provider.revoke()
    with pytest.raises(ProviderError):
        view_models.runner.submit(view_models.library.accounts.sync(provider_id)).result(20)
    sync(qtbot, view_models)
    pro = more_button(loaded, "专业版")
    open_menu(qtbot, loaded, pro)
    assert ("重新登录…", False) in menu(loaded)
    sign_in_vm = view_models.provider_sign_in
    pick(qtbot, loaded, "重新登录…")
    qtbot.waitUntil(lambda: sign_in_vm.property("active"))
    assert sign_in_vm.property("address") == provider.base
    qtbot.waitUntil(lambda: loaded.focused_text() == "验证服务商")
    loaded.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: loaded.focused() is pro)
    assert loaded.warnings == []


# Slow: the provider answers once the confirmation has closed.
@pytest.mark.parametrize("slow", [False, True], ids=["answered", "answered-after-closing"])
def test_signing_out_from_a_row_moves_the_focus_off_the_rows_that_go(
    qtbot: QtBot, loaded: Loaded, provider: FakeProvider, slow: bool
) -> None:
    view_models = loaded.view_models
    profiles = view_models.profiles
    # The provider list failed already, as when the page showed its steps before the account
    # was read: the steps fetch it again as they come back.
    listing = view_models.provider_sign_in
    listing.loadProviders()
    qtbot.waitUntil(lambda: listing.property("providersState") == "failed")
    sign_in(qtbot, view_models, provider)
    show_accounts(qtbot, loaded)
    qtbot.waitUntil(lambda: len(profiles.property("model").rows) == 5)

    open_menu(qtbot, loaded, more_button(loaded, "专业版"))
    pick(qtbot, loaded, "退出「示例服务商」")
    # A destructive confirmation: it names what goes, and starts on 取消.
    qtbot.waitUntil(lambda: loaded.focused_text() == "取消")
    assert profiles.property("signOutTitle") == "退出「示例服务商」？"  # noqa: RUF001
    assert "「专业版」、「基础版」会从本机删除。" in profiles.property("signOutText")
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert loaded.focused_text() == "退出登录"
    gate = provider.hold("sign_out") if slow else None
    loaded.key(qtbot, Qt.Key.Key_Return)
    if gate is not None:
        qtbot.waitUntil(
            lambda: (
                not loaded.overlay_items(lambda i: i.isVisible() and i.property("text") == "取消")
            )
        )
        gate.set()

    # Both rows go with the account's section; with no account left, the focus goes to the
    # sign-in steps the page is now.
    qtbot.waitUntil(lambda: len(profiles.property("model").rows) == 3)
    qtbot.waitUntil(lambda: not view_models.account.property("hasAccounts"))
    qtbot.waitUntil(
        lambda: loaded.focused().property("placeholderText") == "https://panel.example.com"
    )
    assert view_models.shell.property("currentPage") == "accounts"
    assert loaded.warnings == []
