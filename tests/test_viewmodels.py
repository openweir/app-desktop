import asyncio
import threading
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject
from pytestqt.qtbot import QtBot

from openweir.host.base import TAKEOVER_NONE, HostError, HostInfo, HostStatus, RunOptions
from openweir.host.service import ServiceHost
from openweir.host.transport import Streams
from openweir.models.profiles import ProfileError
from openweir.models.store import ProfileStore
from openweir.viewmodels import overview as overview_module
from openweir.viewmodels.common.async_runner import AsyncRunner
from openweir.viewmodels.composition import ViewModels, compose
from openweir.viewmodels.logs import HIDDEN_POLL_MS, POLL_MS
from openweir.viewmodels.shell import ShellViewModel
from tests.support.simulated import SAMPLE_CONFIG, SimulatedFetcher, SimulatedHost, seed_profiles
from tests.support.storage import has_config, has_override


def prop(view_model: QObject, name: str) -> Any:
    """Read a Qt property the way QML does (pyright types them as Property objects)."""
    return view_model.property(name)


def rows(view_model: QObject, name: str = "model") -> list[Any]:
    """The rows of a KeyedListModel property."""
    return list(prop(view_model, name).rows)


NOW = datetime(2026, 10, 29, 12).timestamp()


@pytest.fixture
def view_models(qtbot: QtBot, tmp_path: Path) -> Iterator[ViewModels]:
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    built = compose(SimulatedHost(), store, SimulatedFetcher(), lambda: NOW)
    built.start()
    yield built
    built.shutdown()


def test_service_reads_do_not_pile_up(qtbot: QtBot) -> None:
    """A service that answers slowly is not asked again by each poll meanwhile; a read asked
    for while one is on its way follows it, once."""

    class SlowHost:
        def __init__(self) -> None:
            self.calls = 0
            self.answer = threading.Event()

        async def get_info(self) -> HostInfo:
            self.calls += 1
            while not self.answer.is_set():
                await asyncio.sleep(0.01)
            return HostInfo(1, "dev", "v1.19.33", "stopped", "available")

    host = SlowHost()
    runner = AsyncRunner()
    runner.start()
    shell = ShellViewModel(host, runner)  # pyright: ignore[reportArgumentType]
    try:
        shell.refreshService()
        qtbot.waitUntil(lambda: host.calls == 1)
        shell._poll()
        shell._poll()
        shell.refreshService()  # as when the system extension's maintenance finished
        shell.refreshService()
        qtbot.wait(100)
        assert host.calls == 1
        assert not prop(shell, "serviceAvailable")
        host.answer.set()
        qtbot.waitUntil(lambda: host.calls == 2)
        qtbot.waitUntil(lambda: prop(shell, "serviceAvailable") and not shell._refreshing)
        qtbot.wait(100)
        assert host.calls == 2
        assert prop(shell, "serviceText") == "服务运行中"
    finally:
        runner.shutdown()


def test_overview_shows_the_running_tunnel(qtbot: QtBot, view_models: ViewModels) -> None:
    overview = view_models.overview
    qtbot.waitUntil(lambda: prop(overview, "nodeName") == "香港 01")
    assert prop(overview, "connected")
    assert prop(overview, "statusTitle") == "已连接"
    assert prop(overview, "nodeDelay") == "68 ms"
    assert len(prop(overview, "downPoints")) == 40


def test_while_the_window_hides_only_the_status_is_polled(
    qtbot: QtBot, view_models: ViewModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tray shows the status and controls the connection; the traffic, connections and
    groups only the window shows. Logs keep arriving, slower."""
    overview, host = view_models.overview, view_models.host
    connections, logs = view_models.connections, view_models.logs
    assert isinstance(host, SimulatedHost)
    view_models.shell.setPage("activity")
    qtbot.waitUntil(lambda: prop(overview, "nodeName") == "香港 01")
    assert connections._timer.isActive()

    view_models.desktop.setWindowShown(False)
    assert not connections._timer.isActive()
    assert logs._timer.interval() == HIDDEN_POLL_MS
    # The refreshes that started before, which the hosts below must not count.
    qtbot.waitUntil(lambda: not overview._refreshing and not connections._refreshing)
    calls: list[str] = []

    def counting(name: str) -> Any:
        call = getattr(host, name)

        def counted(*args: Any) -> Any:
            calls.append(name)
            return call(*args)

        return counted

    for name in ("get_status", "poll_traffic", "poll_connections"):
        monkeypatch.setattr(host, name, counting(name))
    # The overview's own refreshes, by what they ask for: others may still read the groups
    # once (the home's server panel on a connection change), which is not the overview polling
    # them.
    asked: list[dict[str, bool]] = []
    refresh = overview._session.refresh

    def recording(**kwargs: bool) -> Any:
        asked.append(kwargs)
        return refresh(**kwargs)

    monkeypatch.setattr(overview._session, "refresh", recording)
    overview.refreshGroups()
    qtbot.waitUntil(lambda: calls.count("get_status") >= 2 and len(asked) >= 2, timeout=15000)
    qtbot.waitUntil(lambda: not overview._refreshing)
    assert set(calls) == {"get_status"}
    assert all(not a["include_groups"] and not a["include_traffic"] for a in asked)
    assert prop(overview, "connected")

    view_models.desktop.setWindowShown(True)
    qtbot.waitUntil(lambda: {"poll_traffic", "poll_connections"} <= set(calls))
    qtbot.waitUntil(lambda: any(a["include_groups"] and a["include_traffic"] for a in asked))
    assert connections._timer.isActive()
    assert logs._timer.interval() == POLL_MS


def test_overview_recovers_when_the_service_answers_again(
    qtbot: QtBot, view_models: ViewModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    overview, host = view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(overview, "connected"))

    async def unavailable() -> HostStatus:
        raise HostError("service_unavailable", "connection refused")

    monkeypatch.setattr(host, "get_status", unavailable)
    qtbot.waitUntil(lambda: prop(overview, "statusDetail") == "未能连接到服务")
    assert not prop(overview, "connected")
    monkeypatch.undo()
    qtbot.waitUntil(lambda: prop(overview, "connected"))
    # The header says what the tunnel takes over (D26).
    assert prop(overview, "statusDetail").startswith("TUN 与系统代理 · 已运行 ")


def test_overview_while_another_user_runs_the_tunnel(
    qtbot: QtBot, view_models: ViewModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    overview, host = view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(overview, "connected"))

    async def owned() -> HostStatus:
        raise HostError("owned_by_other_user", "another user's tunnel is running")

    monkeypatch.setattr(host, "get_status", owned)
    qtbot.waitUntil(lambda: prop(overview, "ownedByOtherUser"))
    assert prop(overview, "statusTitle") == "其他用户正在使用"
    detail = "另一位用户已连接，对方断开后才能在这里连接"  # noqa: RUF001 - the UI's copy
    assert prop(overview, "statusDetail") == detail
    assert not prop(overview, "connected")
    monkeypatch.undo()
    qtbot.waitUntil(lambda: not prop(overview, "ownedByOtherUser"))
    assert prop(overview, "statusTitle") == "已连接"


def test_administrator_takes_over_another_users_tunnel(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An administrator may stop another user's tunnel and use the service instead (D5b);
    a declined UAC prompt changes nothing, a failed helper says so."""
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    host = SimulatedHost()
    owned = True
    outcome: HostError | None = None
    attempts = 0

    async def status() -> HostStatus:
        if owned:
            raise HostError("owned_by_other_user", "another user's tunnel is running")
        return await SimulatedHost.get_status(host)

    async def take_over() -> None:
        nonlocal owned, attempts
        attempts += 1
        await asyncio.sleep(0.2)
        if outcome is not None:
            raise outcome
        await host.stop()
        owned = False

    monkeypatch.setattr(host, "get_status", status)
    view_models = compose(host, store, SimulatedFetcher(), lambda: NOW, take_over=take_over)
    view_models.start()
    try:
        overview = view_models.overview
        qtbot.waitUntil(lambda: prop(overview, "canTakeOver"))
        assert prop(overview, "statusTitle") == "其他用户正在使用"
        assert prop(overview, "statusDetail") == "另一位用户已连接"

        outcome = HostError("cancelled", "the elevation was declined")
        overview.takeOver()
        assert prop(overview, "statusDetail") == "正在接管…"
        assert not prop(overview, "canTakeOver")
        qtbot.waitUntil(lambda: prop(overview, "canTakeOver"))
        assert prop(overview, "statusDetail") == "另一位用户已连接"

        outcome = HostError("take_over_failed", "the take-over helper exited with status 1")
        overview.takeOver()
        qtbot.waitUntil(lambda: prop(overview, "statusDetail") == "无法接管隧道")
        assert prop(overview, "canTakeOver")

        outcome = None
        overview.takeOver()
        qtbot.waitUntil(lambda: prop(overview, "statusTitle") == "未连接")
        assert not prop(overview, "ownedByOtherUser")
        assert not prop(overview, "canTakeOver")
        assert prop(overview, "statusDetail") == ""
        assert attempts == 3
    finally:
        view_models.shutdown()


def test_only_an_administrator_may_take_over(qtbot: QtBot, view_models: ViewModels) -> None:
    overview, host = view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(overview, "connected"))
    assert not prop(overview, "canTakeOver")
    overview.takeOver()
    assert not prop(overview, "busy")


def test_overview_actions(qtbot: QtBot, view_models: ViewModels) -> None:
    overview, host = view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(overview, "connected"))
    assert prop(overview, "connectionOn")
    overview.setMode("global")
    qtbot.waitUntil(lambda: prop(overview, "mode") == "global")
    # A switch changes the running tunnel and is kept for the next connection.
    overview.setSystemProxy(False)
    # The switch shows the change at once; wait for the action itself, which keeps the
    # connection switch disabled until it is done.
    qtbot.waitUntil(lambda: not prop(overview, "systemProxyEnabled") and not prop(overview, "busy"))
    assert not view_models.settings_store.current.system_proxy
    assert prop(overview, "statusDetail").startswith("TUN · 已运行 ")

    # The connection switch goes off at once and says what it does until the tunnel is down.
    overview.setConnected(False)
    assert (prop(overview, "connectionOn"), prop(overview, "connectionChanging")) == (False, True)
    assert prop(overview, "connectionDetail") == "正在断开…"
    qtbot.waitUntil(lambda: not prop(overview, "busy"))
    assert not prop(overview, "connected")
    assert (prop(overview, "connectionOn"), prop(overview, "connectionDetail")) == (False, "")
    assert (prop(overview, "statusTitle"), prop(overview, "statusDetail")) == ("未连接", "")
    assert prop(overview, "downRate") == "—"

    # While stopped the switches show, and change, what the next connection asks for.
    assert (prop(overview, "tunEnabled"), prop(overview, "systemProxyEnabled")) == (True, False)
    overview.setTun(False)
    qtbot.waitUntil(lambda: not prop(overview, "tunEnabled") and not prop(overview, "busy"))
    assert not view_models.settings_store.current.tun
    assert host.reloads == 0
    overview.setConnected(True)
    assert prop(overview, "connectionOn")
    assert prop(overview, "connectionDetail") == "正在连接…"
    qtbot.waitUntil(lambda: not prop(overview, "busy"))
    assert prop(overview, "connected")
    assert host.config is not None
    assert host.config.options == RunOptions(False, False, mixed_port=9347, tun_stack="mips")
    # With neither, connecting opens the mixed port only.
    assert prop(overview, "statusDetail").startswith("混合端口 9347 · 已运行 ")

    # The tray's 连接 / 断开 toggles the same way.
    overview.toggleConnection()
    qtbot.waitUntil(lambda: not prop(overview, "connected") and not prop(overview, "busy"))


def test_a_failed_connection_returns_the_switch(qtbot: QtBot, view_models: ViewModels) -> None:
    overview, host = view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(overview, "connected"))
    overview.setConnected(False)
    qtbot.waitUntil(lambda: not prop(overview, "busy"))
    host.busy_ports.add(9347)
    overview.setConnected(True)
    qtbot.waitUntil(lambda: not prop(overview, "busy"))
    assert not prop(overview, "connectionOn")
    assert prop(overview, "connectionFailed")
    assert prop(overview, "connectionDetail") == "未能打开端口或 TUN：mixed-port 9347"  # noqa: RUF001
    assert prop(overview, "statusDetail") == ""  # the reason is the switch's
    host.busy_ports.clear()
    overview.setConnected(True)
    qtbot.waitUntil(lambda: prop(overview, "connected") and not prop(overview, "busy"))
    assert not prop(overview, "connectionFailed")
    assert prop(overview, "connectionDetail") == ""


def test_development_service_opens_the_mixed_port_only(qtbot: QtBot, tmp_path: Path) -> None:
    """The app's development service takes over nothing (D26): connecting with the
    settings' defaults, both on, works."""
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    host = SimulatedHost(development=True, takeover=TAKEOVER_NONE)
    built = compose(host, store, SimulatedFetcher(), lambda: NOW)
    built.start()
    try:
        overview = built.overview
        assert prop(overview, "takeover") == "none"
        qtbot.waitUntil(lambda: prop(overview, "connected"))
        overview.setConnected(False)
        qtbot.waitUntil(lambda: not prop(overview, "busy"))
        overview.setConnected(True)
        qtbot.waitUntil(lambda: prop(overview, "connected") and not prop(overview, "busy"))
        assert prop(overview, "connectionDetail") == ""
        assert host.config is not None
        assert host.config.options == RunOptions(mixed_port=9347, tun_stack="mips")
        assert prop(overview, "statusDetail").startswith("混合端口 9347 · 已运行 ")
    finally:
        built.shutdown()


def test_a_refused_switch_is_explained_and_not_kept(qtbot: QtBot, tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    # The development service asked for TUN directly, as no host of the app's does.
    built = compose(SimulatedHost(development=True), store, SimulatedFetcher(), lambda: NOW)
    built.settings_store.update(tun=False, system_proxy=False)
    built.start()
    try:
        overview = built.overview
        qtbot.waitUntil(lambda: prop(overview, "connected"))
        overview.setTun(True)
        qtbot.waitUntil(lambda: prop(overview, "switchError") == "开发模式不支持 TUN 模式")
        assert prop(overview, "statusDetail") == "开发模式不支持 TUN 模式"
        assert not prop(overview, "tunEnabled")
        assert not built.settings_store.current.tun  # a refusal is not kept

        overview.setSystemProxy(True)
        qtbot.waitUntil(lambda: prop(overview, "switchError") == "开发模式不支持系统代理")
        overview.setMode("direct")  # another action clears the hint
        qtbot.waitUntil(lambda: prop(overview, "mode") == "direct")
        assert prop(overview, "switchError") == ""
    finally:
        built.shutdown()


def panel_nodes(proxies: QObject, group: str) -> dict[str, Any]:
    """The server panel's rows of ``group``'s nodes, by name."""
    return {r.label: r for r in rows(proxies, "servers") if r.kind == "node" and r.group == group}


def test_selecting_a_node_updates_both_screens(qtbot: QtBot, view_models: ViewModels) -> None:
    proxies, overview = view_models.proxies, view_models.overview
    qtbot.waitUntil(lambda: "香港 02" in panel_nodes(proxies, "节点选择"))
    assert panel_nodes(proxies, "节点选择")["香港 02"].selectable
    proxies.selectNode("节点选择", "香港 02")
    qtbot.waitUntil(lambda: prop(overview, "nodeName") == "香港 02")
    # The panel refreshes on its own, so it may follow the overview a moment later.
    qtbot.waitUntil(
        lambda: (
            [n for n, r in panel_nodes(proxies, "节点选择").items() if r.selected] == ["香港 02"]
        )
    )

    # The core picks within URLTest groups: their nodes cannot be chosen by hand.
    proxies.toggleGroup("自动选择")
    proxies.toggleRegion("自动选择", "JP")
    qtbot.waitUntil(lambda: "日本 01" in panel_nodes(proxies, "自动选择"))
    assert not panel_nodes(proxies, "自动选择")["日本 01"].selectable
    proxies.selectNode("自动选择", "日本 01")
    qtbot.wait(100)
    assert [n for n, r in panel_nodes(proxies, "自动选择").items() if r.selected] == ["香港 02"]


def test_tcp_delay_tests(qtbot: QtBot, view_models: ViewModels) -> None:
    """With TCP chosen, 测速 times handshakes and both screens show those results (D32)."""
    proxies, overview = view_models.proxies, view_models.overview

    def delays() -> dict[str, str]:
        return {name: row.delay for name, row in panel_nodes(proxies, "节点选择").items()}

    qtbot.waitUntil(lambda: prop(overview, "nodeDelay") == "68 ms")
    proxies.toggleRegion("节点选择", "SG")
    qtbot.waitUntil(lambda: "新加坡 02" in delays())
    view_models.settings.setDelayTest("tcp")
    assert prop(overview, "nodeDelay") == ""  # nothing measured over TCP yet
    assert set(delays().values()) == {"—"}

    proxies.testPanel()
    assert prop(proxies, "testing")
    qtbot.waitUntil(lambda: not prop(proxies, "testing"))
    measured = delays()
    assert measured["香港 01"].endswith(" ms")
    assert measured["新加坡 02"] == "超时"
    assert measured["香港 02"] == "—"  # Hysteria2: no TCP server
    qtbot.waitUntil(lambda: prop(overview, "nodeDelay") == measured["香港 01"])

    view_models.settings.setDelayTest("http")
    assert prop(overview, "nodeDelay") == "68 ms"
    assert delays()["香港 01"] == "68 ms"


def test_unreachable_service_is_reported(qtbot: QtBot, tmp_path: Path) -> None:
    async def unavailable() -> Streams:
        raise HostError("service_unavailable", "no service")

    built = compose(ServiceHost(unavailable), ProfileStore(tmp_path), SimulatedFetcher())
    built.start()
    try:
        qtbot.waitUntil(lambda: prop(built.overview, "statusDetail") == "未能连接到服务")
        qtbot.waitUntil(lambda: prop(built.shell, "serviceText") == "服务不可用")
        assert prop(built.profiles, "activeName") == ""
        assert prop(built.profiles, "summary") == "0 份订阅"
    finally:
        built.shutdown()


def test_profiles_page_lists_the_samples(qtbot: QtBot, view_models: ViewModels) -> None:
    profiles = view_models.profiles
    assert prop(profiles, "summary") == "3 份订阅"
    a, b, c = rows(profiles)
    assert (a.name, a.active, b.active) == ("示例订阅 A", True, False)
    # A's own rules route the traffic.
    assert (a.note, b.note) == ("规则使用中", "")
    assert a.source == "订阅 · sub.example.com · 9 个节点"
    assert (a.usage, a.expiry, a.updated) == ("38.2 / 200 GB", "2026-12-31", "2 小时前")
    assert a.hasQuota
    assert abs(a.usedFraction - 0.191) < 0.001
    assert b.updated == "3 天前"
    assert c.source == "本地文件 · config.yaml · 9 个节点"
    assert (c.usage, c.expiry, c.refreshLabel) == ("—", "—", "重新读取")
    assert not c.hasQuota

    # The active profile: the home's server panel names it, its usage card shows the usage.
    assert prop(profiles, "activeName") == "示例订阅 A"
    assert prop(profiles, "activeUsage") == "38.2 / 200 GB"


def test_switching_profiles_reloads_the_tunnel(qtbot: QtBot, view_models: ViewModels) -> None:
    profiles, host = view_models.profiles, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(view_models.overview, "connected"))
    with qtbot.waitSignals([profiles.applied, profiles.routingRequested]):
        profiles.useRules("sample-b")
    assert prop(profiles, "activeName") == "示例订阅 B"
    assert [row.active for row in rows(profiles)] == [False, True, False]
    assert host.reloads == 1

    fetcher = view_models.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    fetcher.body = SAMPLE_CONFIG.replace("MATCH,节点选择", "MATCH,DIRECT").encode()
    profiles.updateProfile("sample-b")
    assert rows(profiles)[1].updated == "正在更新"
    qtbot.waitUntil(lambda: rows(profiles)[1].updated == "刚刚")
    assert host.reloads == 2


def test_importing_from_a_link(qtbot: QtBot, view_models: ViewModels) -> None:
    profiles = view_models.profiles
    with qtbot.waitSignal(profiles.imported):
        profiles.importUrl("https://new.example.com/sub", "新订阅", True)
    assert prop(profiles, "summary") == "4 份订阅"
    row = rows(profiles)[-1]
    assert (row.name, row.active, row.autoUpdate) == ("新订阅", False, True)
    assert prop(profiles, "model").rows[-1].autoUpdateLabel == "每 12 小时自动更新"


def test_a_subscription_imports_what_the_core_reads(qtbot: QtBot, view_models: ViewModels) -> None:
    """What the core left out of a subscription (D54) shows on its row; the rest imports."""
    profiles = view_models.profiles
    fetcher = view_models.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    fetcher.body = (
        b"vless://7c8c8c0e-0000-4000-8000-000000000001@a.example:443#Tokyo%2001\n"
        b"tg://proxy?server=203.0.113.1&port=443&secret=abc\n"
        b"trojan://secret@b.example:443#Singapore%2001\n"
    )
    with qtbot.waitSignal(profiles.imported):
        profiles.importUrl("https://nodes.example.com/sub", "节点", True)
    qtbot.waitUntil(lambda: rows(profiles)[-1].leftOut == "略去 1 个节点")
    row = rows(profiles)[-1]
    assert row.name == "节点"
    assert view_models.library.snapshot().get(row.profileId).proxy_count == 2


def test_import_failures(qtbot: QtBot, view_models: ViewModels, tmp_path: Path) -> None:
    profiles = view_models.profiles
    profiles.importUrl("not a link", "", True)
    qtbot.waitUntil(lambda: prop(profiles, "importError") == "链接无效")
    assert prop(profiles, "summary") == "3 份订阅"  # link failures stay in the form

    bad = tmp_path / "bad.yaml"
    bad.write_text("mode: rule\n", encoding="utf-8")
    profiles.importFile(bad.as_uri())
    qtbot.waitUntil(lambda: prop(profiles, "hasError"))
    expected = "配置无效：a message, not a subscription: mode: rule"  # noqa: RUF001
    assert prop(profiles, "summary") == expected
    profiles.clearImportError()
    assert prop(profiles, "importError") == ""


def test_removal_waits_for_confirmation(
    qtbot: QtBot, view_models: ViewModels, tmp_path: Path
) -> None:
    profiles = view_models.profiles
    with qtbot.waitSignal(profiles.removalRequested):
        profiles.requestRemove("sample-b")
    assert prop(profiles, "removalTitle") == "删除「示例订阅 B」？"  # noqa: RUF001
    assert prop(profiles, "removalText") == "订阅会从本机删除，无法恢复。"  # noqa: RUF001

    # Cancelling removes nothing, and a late confirmation does not either.
    profiles.cancelRemove()
    profiles.confirmRemove()
    qtbot.wait(50)
    assert prop(profiles, "summary") == "3 份订阅"
    assert has_config(tmp_path, "sample-b")

    with qtbot.waitSignal(profiles.removalRequested):
        profiles.requestRemove("sample-b")
    profiles.confirmRemove()
    qtbot.waitUntil(lambda: prop(profiles, "summary") == "2 份订阅")
    assert not has_config(tmp_path, "sample-b")


def test_removing_the_profile_in_use(qtbot: QtBot, view_models: ViewModels) -> None:
    """The earliest other profile with rules takes over, while the tunnel runs (§5.1)."""
    profiles, overview, host = view_models.profiles, view_models.overview, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(overview, "connected"))
    with qtbot.waitSignal(profiles.removalRequested):
        profiles.requestRemove("sample-a")
    assert prop(profiles, "removalText") == (
        "这是正在使用规则的订阅，删除后改用「示例订阅 B」的规则。订阅会从本机删除，无法恢复。"  # noqa: RUF001
    )
    with qtbot.waitSignal(profiles.applied):
        profiles.confirmRemove()
    qtbot.waitUntil(lambda: prop(profiles, "activeName") == "示例订阅 B")
    assert prop(profiles, "summary") == "2 份订阅"
    assert prop(overview, "connected")
    assert host.reloads == 1


def test_editing_an_override(qtbot: QtBot, view_models: ViewModels, tmp_path: Path) -> None:
    profiles, host = view_models.profiles, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(view_models.overview, "connected"))
    with qtbot.waitSignal(profiles.overrideOpened):
        profiles.editOverride("sample-b")
    assert prop(profiles, "overrideTitle") == "编辑「示例订阅 B」的覆写"
    assert prop(profiles, "overrideText") == ""

    # The core's rejection stays in the editor and nothing is stored.
    with qtbot.assertNotEmitted(profiles.overrideSaved, wait=100):
        profiles.saveOverride("mode: [\n")
        qtbot.waitUntil(lambda: prop(profiles, "overrideError") != "")
    assert prop(profiles, "overrideError").startswith("配置无效：override 1: ")  # noqa: RUF001
    assert not prop(profiles, "overrideSaving")
    assert not has_override(tmp_path, "sample-b")

    # Another profile's override is stored without reloading the tunnel.
    with qtbot.waitSignal(profiles.overrideSaved):
        profiles.saveOverride("mode: direct\n")
    assert prop(profiles, "overrideError") == ""
    row = rows(profiles)[1]
    assert row.hasOverride
    assert row.source == "订阅 · nodes.example.org · 9 个节点 · 已覆写"
    assert host.reloads == 0

    with qtbot.waitSignal(profiles.overrideOpened):
        profiles.editOverride("sample-b")
    assert prop(profiles, "overrideText") == "mode: direct\n"


def test_editing_the_global_override_reloads(qtbot: QtBot, view_models: ViewModels) -> None:
    profiles, host = view_models.profiles, view_models.host
    assert isinstance(host, SimulatedHost)
    qtbot.waitUntil(lambda: prop(view_models.overview, "connected"))
    assert prop(profiles, "globalOverrideDetail") == "两种分流方式都生效 · 未设置"
    with qtbot.waitSignal(profiles.overrideOpened):
        profiles.editGlobalOverride()
    assert prop(profiles, "overrideTitle") == "编辑全局覆写"

    with qtbot.waitSignals([profiles.overrideSaved, profiles.applied]):
        profiles.saveOverride("mode: global\n")
    assert prop(profiles, "globalOverrideDetail") == "两种分流方式都生效 · 已设置"
    assert host.reloads == 1
    assert host.config is not None
    assert host.config.overrides == ("mode: global\n",)


def test_removal_mentions_the_override(qtbot: QtBot, view_models: ViewModels) -> None:
    profiles = view_models.profiles
    with qtbot.waitSignal(profiles.overrideOpened):
        profiles.editOverride("sample-c")
    with qtbot.waitSignal(profiles.overrideSaved):
        profiles.saveOverride("mode: direct\n")
    with qtbot.waitSignal(profiles.removalRequested):
        profiles.requestRemove("sample-c")
    assert prop(profiles, "removalText") == "订阅和它的覆写会从本机删除，无法恢复。"  # noqa: RUF001


def test_a_failed_update_is_a_warning_of_its_own(qtbot: QtBot, view_models: ViewModels) -> None:
    """The view shows it in the warning colour after the rest of the line."""
    profiles = view_models.profiles
    fetcher = view_models.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    fetcher.error = ProfileError("http_error", "HTTP 503")
    profiles.updateProfile("sample-a")
    qtbot.waitUntil(lambda: rows(profiles)[0].warning == "更新失败")
    assert rows(profiles)[0].updated == "更新失败"
    assert rows(profiles)[1].warning == ""


def test_hidden_the_status_is_read_less_often_but_the_uptime_still_counts(
    qtbot: QtBot, view_models: ViewModels
) -> None:
    """The tray shows the state, which changes by itself only now and then; a connection on
    its way is followed each second, and the uptime counts each second meanwhile."""
    overview = view_models.overview
    qtbot.waitUntil(lambda: prop(overview, "connected"))
    timer = overview._timer
    assert timer.interval() == overview_module.REFRESH_MS
    overview.set_window_shown(False)
    qtbot.waitUntil(lambda: timer.interval() == overview_module.HIDDEN_REFRESH_MS)
    assert timer.isActive()
    with qtbot.waitSignal(overview.uptimeChanged, timeout=1500):
        pass

    # Disconnecting from the tray: each second until it settles.
    overview.toggleConnection()
    assert timer.interval() == overview_module.REFRESH_MS
    qtbot.waitUntil(lambda: not prop(overview, "connected") and not prop(overview, "busy"))
    qtbot.waitUntil(lambda: timer.interval() == overview_module.HIDDEN_REFRESH_MS)
    assert not overview._uptime_timer.isActive()  # nothing to count while disconnected

    overview.set_window_shown(True)
    assert timer.interval() == overview_module.REFRESH_MS


def test_the_logs_are_read_at_full_rate_only_while_the_activity_page_shows(
    qtbot: QtBot, view_models: ViewModels
) -> None:
    """Only the activity page shows them; elsewhere they are read often enough that the core
    keeps the lines meanwhile, and at once when the page shows."""
    logs, shell = view_models.logs, view_models.shell
    assert prop(shell, "currentPage") == "home"
    assert logs._timer.interval() == HIDDEN_POLL_MS
    shell.setPage("activity")
    assert logs._timer.interval() == POLL_MS
    shell.setPage("routing")
    assert logs._timer.interval() == HIDDEN_POLL_MS
