"""The 账号 page (DESIGN.md "账号页"; docs/accounts.md §6, §7.1, §7.4): a section for each
provider account, read-only but for auto-renew, with its subscriptions and their menus, the
user center's pages behind external-link buttons and nothing sold in the app; its states;
the rail, which always lists it; and signing out from it, after which the page is the sign-in
steps. A stand-in for api-edge on 127.0.0.1 answers, and the browser is a list of the pages it
was asked to open: nothing reaches a real provider. The sign-in steps themselves are tested
in test_provider_sign_in_dialog.py."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject, QRectF, Qt, QUrl
from PySide6.QtGui import QAccessible
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from pytestqt.qtbot import QtBot

from openweir.app import load_ui
from openweir.models import format as fmt
from openweir.models.credentials import KeyringCredentials
from openweir.models.provider import Session
from openweir.models.store import ProfileStore
from openweir.viewmodels import account as account_module
from openweir.viewmodels import profiles as profiles_module
from openweir.viewmodels.account import AccountRow
from openweir.viewmodels.composition import ViewModels, compose
from tests.support.i18n import ui_language
from tests.support.provider_server import EMAIL, PASSWORD, FakeProvider
from tests.support.releases import offline_updater
from tests.support.simulated import (
    SAMPLE_CONFIG,
    SimulatedFetcher,
    SimulatedHost,
    seed_profiles,
    seed_provider,
)
from tests.support.window import Loaded, accessible, find, find_all, kind

Role = QAccessible.Role
# How long to wait for the stand-in provider and the library, which a full test run slows.
WAIT = 20_000
# What an external-link button's name ends in (DESIGN.md "外链按钮").
BROWSER = "（在浏览器中打开）"  # noqa: RUF001
# The paths the app would read the wallet, the plans on sale and the orders from.
SOLD = ("/api/v1/app/billing/wallet", "/api/v1/app/billing/plans", "/api/v1/app/billing/orders")
GROUP_COLUMN_MIN = 400  # Theme.groupColumnMin (DESIGN.md "分组")


def prop(view_model: QObject, name: str) -> Any:
    return view_model.property(name)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeProvider]:
    # Reach the loopback server directly even if the machine has a proxy configured.
    monkeypatch.setenv("no_proxy", "*")
    fake = FakeProvider()
    fake.config = SAMPLE_CONFIG.encode()  # rules of its own, so it can be used
    yield fake
    fake.close()


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The pages opened in the browser, which none of these tests reaches."""
    pages: list[str] = []

    def open_url(url: QUrl) -> bool:
        pages.append(url.toString())
        return True

    monkeypatch.setattr(account_module.QDesktopServices, "openUrl", open_url)
    return pages


def loading(tmp_path: Path, store: ProfileStore, language: str) -> Iterator[Loaded]:
    with ui_language(language):
        view_models = compose(
            SimulatedHost(), store, SimulatedFetcher(), updater=offline_updater(tmp_path)
        )
        engine = QQmlApplicationEngine()
        warnings: list[str] = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        try:
            assert load_ui(engine, view_models)
            (root,) = engine.rootObjects()
            assert isinstance(root, QQuickWindow)
            view_models.start()
            yield Loaded(view_models, engine, root, warnings)
        finally:
            view_models.shutdown()
            for item in engine.rootObjects():
                item.deleteLater()
            del engine


@pytest.fixture
def window(
    request: pytest.FixtureRequest, qtbot: QtBot, tmp_path: Path, provider: FakeProvider
) -> Iterator[Loaded]:
    """The main window, signed in to ``provider`` as the sign-in steps would have left it
    (scripts/preview.py --provider), in Chinese or the language given by indirect
    parametrization. The window runs by the real clock, the provider's data around it."""
    store = ProfileStore(tmp_path)
    now = time.time()
    seed_profiles(store, now)
    seed_provider(store, provider, KeyringCredentials(), now)
    yield from loading(tmp_path, store, getattr(request, "param", "zh"))


@pytest.fixture
def signed_out(qtbot: QtBot, tmp_path: Path) -> Iterator[Loaded]:
    """The main window with subscriptions but no provider account."""
    store = ProfileStore(tmp_path)
    seed_profiles(store, time.time())
    yield from loading(tmp_path, store, "zh")


def listed(view_models: ViewModels) -> list[str]:
    return [row.page for row in prop(view_models.shell, "pages").rows]


def sections(view_models: ViewModels) -> list[AccountRow]:
    return list(prop(view_models.account, "accounts").rows)


def section(view_models: ViewModels, index: int = 0) -> AccountRow:
    return sections(view_models)[index]


def subscriptions(view_models: ViewModels, provider_id: str) -> list[Any]:
    """The ProfileRow items the 账号 page lists under an account."""
    return list(view_models.profiles.providerRows(provider_id).rows)


def ready(view_models: ViewModels) -> bool:
    """The account synced: its section, with its two subscriptions, as the account says."""
    shown = sections(view_models)
    if len(shown) != 1 or not shown[0].hasSubscriptions:
        return False
    rows = subscriptions(view_models, shown[0].providerId)
    return len(rows) == 2 and all(row.providerName for row in rows)


def show(qtbot: QtBot, loaded: Loaded) -> QQuickItem:
    """Open the 账号 page, and wait for the account's data."""
    view_models = loaded.view_models
    view_models.shell.setPage("accounts")
    qtbot.waitUntil(lambda: ready(view_models), timeout=WAIT)
    qtbot.wait(50)
    return loaded.item(lambda i: kind(i) == "AccountsPage")


def button(page: QQuickItem, text: str, index: int = 0) -> QQuickItem:
    found = find_all(
        page,
        lambda i: kind(i) in ("AppButton", "ExternalButton") and i.property("text") == text,
    )
    assert len(found) > index, text
    return found[index]


def more_button(page: QQuickItem, name: str = "示例服务商") -> QQuickItem:
    found = find(page, lambda i: i.property("accessibleName") == f"{name} 的更多操作")
    assert found is not None, name
    return found


def press(qtbot: QtBot, loaded: Loaded, control: QQuickItem) -> None:
    """Tab to ``control``, which scrolls it into view, and press Space."""
    control.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.wait(10)
    loaded.key(qtbot, Qt.Key.Key_Space)


def menu(loaded: Loaded) -> list[tuple[str, bool]]:
    """The open menu's visible items: their text, and whether a separator comes before them."""
    return [
        (i.property("text"), i.property("separatorBefore"))
        for i in loaded.overlay_items(lambda i: kind(i) == "AppMenuItem")
    ]


def pick(qtbot: QtBot, loaded: Loaded, text: str) -> None:
    """Reach an item of the open menu with the arrows, and run it."""
    qtbot.waitUntil(lambda: menu(loaded) != [], timeout=WAIT)
    for _ in range(16):
        loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
        if loaded.focused_text() == text:
            loaded.key(qtbot, Qt.Key.Key_Return)
            return
    raise AssertionError(f"the keyboard could not reach {text!r}")


def steps(page: QQuickItem) -> QQuickItem:
    found = find_all(page, lambda i: kind(i) == "ProviderSignInSteps")
    assert len(found) == 1
    return found[0]


def steps_shown(page: QQuickItem) -> bool:
    return find(page, lambda i: kind(i) == "ProviderSignInSteps") is not None


def seconds(value: str) -> float:
    """The fake provider's time, as unix seconds."""
    return datetime.fromisoformat(value).timestamp()


def call(view_models: ViewModels, coroutine: Any) -> Any:
    return view_models.runner.submit(coroutine).result(timeout=20)


def sold(provider: FakeProvider) -> list[str]:
    return [r.path for r in provider.requests if r.path in SOLD]


# -- the rail ------------------------------------------------------------------------------------
def test_the_rail_always_lists_the_page(qtbot: QtBot, tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    seed_profiles(store, time.time())
    view_models = compose(SimulatedHost(), store, SimulatedFetcher())
    shell = view_models.shell
    try:
        view_models.start()
        qtbot.wait(200)
        # Right above 订阅, with no account: it is where signing in happens.
        assert listed(view_models) == [
            "home",
            "routing",
            "activity",
            "accounts",
            "profiles",
            "settings",
        ]
        assert not prop(view_models.account, "hasAccounts")
        shell.setPage("accounts")
        assert prop(shell, "currentPage") == "accounts"
        assert prop(shell, "pageIndex") == 3
    finally:
        view_models.shutdown()


# -- what the page shows -----------------------------------------------------------------------
@pytest.mark.usefixtures("screen_reader")
def test_without_an_account_the_page_is_the_sign_in_steps(qtbot: QtBot, signed_out: Loaded) -> None:
    view_models = signed_out.view_models
    view_models.shell.setPage("accounts")
    qtbot.waitUntil(lambda: prop(view_models.account, "loaded"), timeout=WAIT)
    page = signed_out.item(lambda i: kind(i) == "AccountsPage")
    qtbot.waitUntil(lambda: steps_shown(page), timeout=WAIT)
    assert sections(view_models) == []
    heading = find(
        page, lambda i: accessible(i).role == Role.Heading and i.property("text") == "登录服务商"
    )
    assert heading is not None
    # This window has no provider list (it reaches no network): once the list has failed, the
    # first step is the address field under the failure's notice.
    sign_in = view_models.provider_sign_in
    qtbot.waitUntil(lambda: prop(sign_in, "providersState") == "failed", timeout=WAIT)
    qtbot.waitUntil(lambda: find(page, lambda i: kind(i) == "Banner") is not None, timeout=WAIT)
    field = find(page, lambda i: kind(i) == "AppTextField")
    assert field is not None
    assert accessible(field).name == "服务商地址"
    # The steps are all the page has: nothing to put them away with, nothing to add.
    assert find(page, lambda i: i.property("text") in ("取消", "添加服务商")) is None
    assert not prop(view_models.provider_sign_in, "active")
    assert signed_out.warnings == []


def test_shown_before_the_accounts_are_read_the_page_syncs_once_they_are(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    """Opened as the app starts, the page syncs as it would have had they been read
    (docs/accounts.md §5.3), not only with the subscriptions' first check, seconds later."""
    view_models = window.view_models
    view_models.shell.setPage("accounts")
    assert not prop(view_models.account, "loaded")
    qtbot.waitUntil(lambda: ready(view_models), timeout=profiles_module.FIRST_CHECK_MS // 2)


@pytest.mark.usefixtures("screen_reader")
def test_the_page_shows_the_account(qtbot: QtBot, window: Loaded, provider: FakeProvider) -> None:
    view_models = window.view_models
    page = show(qtbot, window)
    labels = [row.label for row in prop(view_models.shell, "pages").rows]
    assert labels[2:5] == ["活动", "账号", "订阅"]

    # The site, and the account under it.
    shown = section(view_models)
    assert (shown.siteName, shown.status, shown.statusTone) == (
        "示例服务商",
        "user@example.com",
        "",
    )
    heading = find(
        page, lambda i: accessible(i).role == Role.Heading and i.property("text") == "示例服务商"
    )
    assert heading is not None

    # 当前订阅: nothing of the account is in use, so the one with the most left.
    assert shown.currentName == "专业版"
    assert (shown.currentStatus, shown.currentTone) == ("有效", "")
    assert shown.currentUsage == "10.0 / 100 GB"
    assert shown.currentHasQuota
    assert shown.currentUsedFraction == pytest.approx(0.1)
    assert shown.currentDevices == "2 / 3 台在线"
    assert shown.currentExpiry == fmt.date(seconds(provider.subscriptions[7]["expireAt"]))
    assert shown.currentReset not in ("", "—")
    assert not shown.autoRenew
    assert shown.canSetAutoRenew
    for value in ("专业版", "10.0 / 100 GB", "2 / 3 台在线"):
        assert find(page, lambda i, value=value: i.property("text") == value) is not None, value

    # 此账户的订阅: the subscriptions' rows, as on the subscriptions page before; the one that
    # ran out says so.
    title = "此账户的订阅（2）"  # noqa: RUF001
    assert find(page, lambda i: i.property("text") == title) is not None
    rows = find_all(page, lambda i: kind(i) == "ProfileRow")
    assert [(r.property("name"), r.property("status")) for r in rows] == [
        ("专业版", ""),
        ("基础版", "已到期"),
    ]
    # Not on the subscriptions page, which lists the others.
    external = [r.name for r in prop(view_models.profiles, "external").rows]
    assert "专业版" not in external
    assert len(external) == 3
    assert window.warnings == []


def test_nothing_is_sold_in_the_app(qtbot: QtBot, window: Loaded, provider: FakeProvider) -> None:
    # As on the router: no plans, orders or wallet on the page, and neither showing it, its 刷新
    # nor coming back to the window asks the provider for them. The user center has them.
    view_models = window.view_models
    account = view_models.account
    page = show(qtbot, window)
    labels = [i.property("text") for i in find_all(page, lambda i: kind(i) == "SectionLabel")]
    assert labels == ["当前订阅", "此账户的订阅（2）", "账户与安全"]  # noqa: RUF001
    for text in ("钱包", "余额", "充值", "套餐", "选购", "订单", "去支付"):
        assert find(page, lambda i, text=text: i.property("text") == text) is None, text
    assert button(page, "打开").isVisible()  # 用户中心

    synced = len(provider.requests_for("subscriptions"))
    account.refresh(section(view_models).providerId)
    qtbot.waitUntil(
        lambda: (
            len(provider.requests_for("subscriptions")) > synced and not section(view_models).busy
        ),
        timeout=WAIT,
    )
    view_models.desktop.activated.emit()
    view_models.shell.setPage("home")
    view_models.shell.setPage("accounts")
    qtbot.wait(200)
    assert sold(provider) == []
    assert window.warnings == []


# -- auto-renew -----------------------------------------------------------------------------------
def test_auto_renew_is_the_one_change_and_goes_back_when_refused(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    view_models = window.view_models
    page = show(qtbot, window)
    switch = find(page, lambda i: kind(i) == "AppSwitch")
    assert switch is not None
    press(qtbot, window, switch)
    # At once, and the switch waits for the provider before it takes another change.
    assert section(view_models).autoRenew
    qtbot.waitUntil(lambda: section(view_models).canSetAutoRenew, timeout=WAIT)
    assert section(view_models).autoRenew
    (patch,) = provider.requests_for("auto_renew")
    assert patch.path.endswith("/subscriptions/7")
    assert patch.json() == {"autoRenew": True}
    assert provider.subscriptions[7]["autoRenew"] is True

    # Refused: back where it was, the reason under it in danger.
    provider.fail("auto_renew", 500)
    press(qtbot, window, switch)
    qtbot.waitUntil(lambda: section(view_models).autoRenewError != "", timeout=WAIT)
    qtbot.waitUntil(lambda: section(view_models).canSetAutoRenew, timeout=WAIT)
    shown = section(view_models)
    assert shown.autoRenew
    assert switch.property("checked")
    assert "无法连接服务商" in shown.autoRenewError
    assert find(page, lambda i: i.property("text") == shown.autoRenewError) is not None
    assert shown.status == "user@example.com"  # the section's status keeps its account
    assert window.warnings == []


# -- the browser ---------------------------------------------------------------------------------
def test_the_links_open_the_user_center_and_watch_the_account(
    qtbot: QtBot,
    window: Loaded,
    provider: FakeProvider,
    opened: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view_models = window.view_models
    accounts = view_models.library.accounts
    watched: list[str] = []
    watch = accounts.watch

    async def watching(provider_id: str) -> None:
        watched.append(provider_id)
        await watch(provider_id)

    monkeypatch.setattr(accounts, "watch", watching)
    page = show(qtbot, window)
    base = provider.base
    for text, address in (
        ("续费", "/subscription?id=7"),  # 当前订阅
        ("更换套餐", "/plans"),
        ("打开", "/"),  # 用户中心: plans, top-ups and orders
        ("密码与两步验证", "/settings/security"),
        ("登录设备", "/settings/devices"),
    ):
        target = button(page, text)
        assert kind(target) == "ExternalButton", text
        count = len(opened)
        press(qtbot, window, target)
        assert opened[count:] == [base + address], text
    pid = section(view_models).providerId
    qtbot.waitUntil(lambda: len(watched) == 5, timeout=WAIT)
    assert set(watched) == {pid}

    # The section's more menu: 在用户中心打开.
    press(qtbot, window, more_button(page))
    assert menu(window) == [("刷新", False), ("在用户中心打开", False), ("退出登录", True)]
    pick(qtbot, window, "在用户中心打开")
    assert opened[-1] == base + "/"

    # 基础版 ran out: its menu renews it on the web.
    press(qtbot, window, more_button(page, "基础版"))
    assert ("在网页上续费", True) in menu(window)
    pick(qtbot, window, "在网页上续费")
    assert opened[-1] == base + "/subscription?id=9"
    qtbot.waitUntil(lambda: len(watched) == 7, timeout=WAIT)
    assert window.warnings == []


def test_a_subscriptions_menu_has_the_accounts_items(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    page = show(qtbot, window)
    press(qtbot, window, more_button(page, "专业版"))
    assert menu(window) == [
        ("更新", False),
        ("每 24 小时自动更新", False),
        ("编辑覆写…", False),
        ("使用它的规则", False),
        ("不加入节点池", False),
        ("在网页上续费", True),
        ("退出「示例服务商」", True),
    ]
    window.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: window.focused() is more_button(page, "专业版"), timeout=WAIT)

    # 编辑覆写… opens one editor, this list's, though the subscriptions page has its own.
    press(qtbot, window, more_button(page, "专业版"))
    pick(qtbot, window, "编辑覆写…")
    qtbot.waitUntil(
        lambda: len(window.overlay_items(lambda i: kind(i) == "CodeEditor")) == 1, timeout=WAIT
    )
    qtbot.wait(100)
    assert len(window.overlay_items(lambda i: kind(i) == "CodeEditor")) == 1
    window.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: window.focused() is more_button(page, "专业版"), timeout=WAIT)
    assert window.warnings == []


# -- states --------------------------------------------------------------------------------------
def test_an_account_to_sign_in_again_keeps_its_data_and_offers_the_way_back(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    view_models = window.view_models
    account = view_models.account
    page = show(qtbot, window)
    pid = section(view_models).providerId
    provider.revoke()
    account.refresh(pid)
    qtbot.waitUntil(lambda: section(view_models).needsSignIn, timeout=WAIT)
    shown = section(view_models)
    assert (shown.status, shown.statusTone) == ("user@example.com · 需要重新登录", "warning")
    # The last synced subscriptions stay.
    assert shown.currentName == "专业版"
    assert shown.signInText == "需要重新登录"
    assert not shown.canSetAutoRenew

    # 重新登录…: the steps open on the page, on the provider's address, 验证服务商 focused; Esc puts
    # them away and gives the focus back.
    again = button(page, "重新登录…")
    again.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    sign_in = view_models.provider_sign_in
    window.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: prop(sign_in, "active"), timeout=WAIT)
    assert prop(sign_in, "address") == provider.base
    qtbot.waitUntil(lambda: steps_shown(page), timeout=WAIT)
    qtbot.waitUntil(lambda: window.focused_text() == "验证服务商", timeout=WAIT)
    assert prop(view_models.shell, "currentPage") == "accounts"
    window.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: window.focused() is again, timeout=WAIT)
    assert not steps_shown(page)

    # Signed in again: the account is read again.
    accounts = view_models.library.accounts

    async def signing_in() -> str:
        probe = await accounts.probe(provider.base)
        session = await accounts.sign_in_password(probe, EMAIL, PASSWORD)
        assert isinstance(session, Session)
        return (await accounts.complete(probe, session)).provider.id

    pid = call(view_models, signing_in())
    sign_in.signedIn.emit(pid)
    qtbot.waitUntil(lambda: not section(view_models).needsSignIn, timeout=WAIT)
    qtbot.waitUntil(lambda: ready(view_models), timeout=WAIT)
    assert section(view_models).status == "user@example.com"
    assert window.warnings == []


def test_offline_the_page_says_when_it_last_synced(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    view_models = window.view_models
    account = view_models.account
    show(qtbot, window)
    pid = section(view_models).providerId
    provider.fail("subscriptions", 503, times=3)
    call(view_models, view_models.library.accounts.sync_all(max_age=0))  # recorded, not raised
    account.reload()
    qtbot.waitUntil(
        lambda: section(view_models).status == "user@example.com · 上次同步 刚刚", timeout=WAIT
    )
    assert section(view_models).statusTone == ""
    assert section(view_models).currentName == "专业版"  # what it said then

    # 刷新 that fails says why, in danger.
    account.refresh(pid)
    qtbot.waitUntil(lambda: section(view_models).statusTone == "danger", timeout=WAIT)
    assert section(view_models).status.startswith("无法连接服务商")
    assert not section(view_models).busy


# -- using and signing out -----------------------------------------------------------------------
def test_using_a_subscription_of_the_account(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    view_models = window.view_models
    profiles = view_models.profiles
    page = show(qtbot, window)
    press(qtbot, window, more_button(page, "专业版"))
    with qtbot.waitSignal(profiles.applied, timeout=WAIT):
        pick(qtbot, window, "使用它的规则")
    qtbot.waitUntil(lambda: prop(profiles, "activeName") == "专业版", timeout=WAIT)
    # A link item: the routing page shows the rules in use.
    assert prop(view_models.shell, "currentPage") == "routing"
    pid = section(view_models).providerId
    qtbot.waitUntil(lambda: subscriptions(view_models, pid)[0].active, timeout=WAIT)
    assert provider.requests_for("config")  # its config, downloaded first
    assert window.warnings == []


# Slow: the provider answers once the confirmation has closed, and 退出登录 is off (busy)
# until then.
@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize("slow", [False, True], ids=["answered", "answered-after-closing"])
def test_signing_out_of_the_last_account_leaves_the_sign_in_steps(
    qtbot: QtBot, window: Loaded, provider: FakeProvider, slow: bool
) -> None:
    view_models = window.view_models
    account, shell, profiles = view_models.account, view_models.shell, view_models.profiles
    page = show(qtbot, window)
    pid = section(view_models).providerId
    call(view_models, view_models.library.accounts.use(pid, 7))
    view_models.profiles.reload()
    qtbot.waitUntil(lambda: subscriptions(view_models, pid)[0].active, timeout=WAIT)

    # From 账户与安全, by the keyboard: a destructive confirmation that names what goes and
    # whose rules come next.
    sign_out = button(page, "退出登录")
    sign_out.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    window.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: window.focused_text() == "取消", timeout=WAIT)
    assert prop(account, "signOutTitle") == "退出「示例服务商」？"  # noqa: RUF001
    text = prop(account, "signOutText")
    assert "「专业版」、「基础版」会从本机删除。" in text
    assert "之后改用「示例订阅 A」的规则" in text
    window.key(qtbot, Qt.Key.Key_Tab)
    assert window.focused_text() == "退出登录"
    gate = provider.hold("sign_out") if slow else None
    window.key(qtbot, Qt.Key.Key_Return)
    if gate is not None:
        qtbot.waitUntil(
            lambda: (
                not window.overlay_items(lambda i: i.isVisible() and i.property("text") == "取消")
            ),
            timeout=WAIT,
        )
        gate.set()

    # The section goes and the page stays, now the sign-in steps, whose address has the focus.
    qtbot.waitUntil(lambda: sections(view_models) == [], timeout=WAIT)
    assert prop(shell, "currentPage") == "accounts"
    assert "accounts" in listed(view_models)
    qtbot.waitUntil(lambda: steps_shown(page), timeout=WAIT)
    qtbot.waitUntil(lambda: accessible(window.focused()).name == "服务商地址", timeout=WAIT)
    qtbot.waitUntil(lambda: len(prop(profiles, "model").rows) == 3, timeout=WAIT)
    assert prop(profiles, "activeName") == "示例订阅 A"
    assert provider.requests_for("sign_out")
    assert window.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_each_provider_has_its_section(
    qtbot: QtBot, window: Loaded, provider: FakeProvider
) -> None:
    view_models = window.view_models
    page = show(qtbot, window)
    first = section(view_models).providerId
    other = FakeProvider()
    try:
        other.site["name"] = "另一个服务商"
        other.move_to(time.time())
        accounts = view_models.library.accounts

        async def signing_in() -> str:
            probe = await accounts.probe(other.base)
            session = await accounts.sign_in_password(probe, EMAIL, PASSWORD)
            assert isinstance(session, Session)
            pid = (await accounts.complete(probe, session)).provider.id
            await accounts.sync(pid)
            return pid

        second = call(view_models, signing_in())
        # The sign-in steps say so as they complete: the page shows that account too.
        view_models.provider_sign_in.signedIn.emit(second)
        qtbot.waitUntil(lambda: len(sections(view_models)) == 2, timeout=WAIT)
        assert [(s.providerId, s.siteName) for s in sections(view_models)] == [
            (first, "示例服务商"),
            (second, "另一个服务商"),
        ]
        headings = [
            i.property("text")
            for i in find_all(
                page, lambda i: kind(i) == "UiText" and accessible(i).role == Role.Heading
            )
        ]
        assert headings == ["账号", "示例服务商", "另一个服务商"]

        # Signing out of one from its more menu leaves the other; the focus moves to its menu.
        press(qtbot, window, more_button(page))
        pick(qtbot, window, "退出登录")
        qtbot.waitUntil(lambda: window.focused_text() == "取消", timeout=WAIT)
        window.key(qtbot, Qt.Key.Key_Tab)
        window.key(qtbot, Qt.Key.Key_Return)
        qtbot.waitUntil(lambda: len(sections(view_models)) == 1, timeout=WAIT)
        assert section(view_models).providerId == second
        assert prop(view_models.shell, "currentPage") == "accounts"
        qtbot.waitUntil(lambda: window.focused() is more_button(page, "另一个服务商"), timeout=WAIT)
        assert window.warnings == []
    finally:
        other.close()


# -- the window ------------------------------------------------------------------------------------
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


@pytest.mark.usefixtures("screen_reader")
def test_the_smallest_window_reaches_every_control_in_order_with_its_name(
    qtbot: QtBot, window: Loaded
) -> None:
    root = window.window
    root.setWidth(root.minimumWidth())
    root.setHeight(root.minimumHeight())
    page = show(qtbot, window)
    qtbot.wait(100)

    # Two columns, neither narrower than a group's least width, nothing wider than the page.
    grid = find(page, lambda i: kind(i) == "QQuickGridLayout")
    assert grid is not None
    assert grid.property("columns") == 2
    columns = [c for c in grid.childItems() if c.isVisible()]
    assert len(columns) == 2
    assert all(c.width() >= GROUP_COLUMN_MIN for c in columns)
    right = page.mapRectToScene(QRectF(0, 0, page.width(), page.height())).right()
    for group in find_all(page, lambda i: kind(i) in ("Group", "SubscriptionList")):
        assert group.mapRectToScene(QRectF(0, 0, group.width(), group.height())).right() <= right

    tab = window.item(lambda i: kind(i) == "NavItem" and i.property("page") == "accounts")
    stops = tab_cycle(qtbot, window, tab)
    controls = find_all(page, lambda i: i.activeFocusOnTab() and i.isEnabled())
    assert [c for c in controls if c not in stops] == []
    for stop in stops:
        stop.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        qtbot.wait(10)
        info = accessible(stop)
        assert info.name.strip(), f"{kind(stop)} has no accessible name"
        assert info.role not in (Role.NoRole, Role.Client, Role.Pane), kind(stop)
        assert window.focus_ring(stop) is not None, f"{info.name} shows no focus ring"
        assert window.on_screen(stop), f"{info.name} is scrolled out of view"

    # The section's menu, then the left column top to bottom, then the right one; then
    # 添加服务商.
    names = [accessible(stop).name for stop in stops]
    first = names.index("示例服务商 的更多操作")
    assert names[first : first + 11] == [
        "示例服务商 的更多操作",
        "自动续费",
        "续费" + BROWSER,
        "更换套餐" + BROWSER,
        "专业版 的更多操作",
        "基础版 的更多操作",
        "打开用户中心" + BROWSER,
        "密码与两步验证" + BROWSER,
        "登录设备" + BROWSER,
        "退出登录",
        "添加服务商",
    ]
    assert window.warnings == []


@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize("window", ["en"], indirect=True)
def test_in_english_the_links_say_they_open_the_browser(qtbot: QtBot, window: Loaded) -> None:
    view_models = window.view_models
    page = show(qtbot, window)
    renew = button(page, "Renew")
    assert accessible(renew).name == "Renew (opens in browser)"
    assert section(view_models).currentDevices == "2 / 3 online"
    tab = window.item(lambda i: kind(i) == "NavItem" and i.property("page") == "accounts")
    assert tab.property("text") == "Accounts"
    assert button(page, "Add provider").isVisible()
    assert window.warnings == []
