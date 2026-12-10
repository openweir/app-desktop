"""The settings page's 备份与同步 group: exporting a backup file and restoring one, iCloud over a
stand-in library and Google Drive over a stand-in for Google, through the ViewModels with the
simulated host and subscriptions served on this machine, without a real cloud."""

# The UI copy asserted here uses fullwidth punctuation, as the ViewModels write it.
# ruff: noqa: RUF001

from __future__ import annotations

import json
import socket
import sys
import threading
from collections.abc import Coroutine, Iterator
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from PySide6.QtCore import QObject, Qt
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from pytestqt.qtbot import QtBot

from openweir.app import load_ui
from openweir.host.extension import QUOTA_EXCEEDED, ManagerError
from openweir.models.backup import device_name
from openweir.models.backup_auto import BackupTargets
from openweir.models.backup_google import TOKEN_KEY
from openweir.models.backup_icloud import AVAILABLE, NO_ACCOUNT, ICloudProvider
from openweir.models.routing import MODE_PLAN, PlanRule
from openweir.models.store import ProfileStore
from openweir.models.subscription import UrlFetcher
from openweir.viewmodels import backup as backup_module
from openweir.viewmodels.backup import BackupViewModel
from openweir.viewmodels.composition import ViewModels, compose
from tests.support.credentials import MemoryCredentials
from tests.support.google import FakeGoogle
from tests.support.icloud import FakeICloud
from tests.support.releases import offline_updater
from tests.support.simulated import SAMPLE_CONFIG, SimulatedFetcher, SimulatedHost, seed_profiles
from tests.support.window import Loaded, find, find_all, kind, texts

LOCAL_CONFIG = (
    "proxies:\n  - {name: 家里 01, type: ss, server: home.example.net, port: 2}\n"
    "rules:\n  - MATCH,DIRECT\n"
)
# Rules that name a group the config lacks: the host refuses it.
# A provider's message instead of a subscription, which the core refuses. (A rule naming a
# group the profile lacks is no longer refused: subconv leaves the rule out.)
BROKEN_CONFIG = "Your subscription has expired\n"


def prop(view_model: QObject, name: str) -> Any:
    return view_model.property(name)


class Subscriptions:
    """Subscriptions served on 127.0.0.1: ``/<name>`` answers with ``bodies[name]``."""

    def __init__(self) -> None:
        self.bodies: dict[str, str] = {}
        self.requests: list[str] = []
        served = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                name = self.path.lstrip("/")
                served.requests.append(name)
                body = served.bodies.get(name)
                if body is None:
                    self.send_error(404)
                    return
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/yaml; charset=utf-8")
                self.send_header("Subscription-Userinfo", "upload=1; download=2; total=10")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def url(self, name: str) -> str:
        return f"{self.base}/{name}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> Iterator[Subscriptions]:
    # Reach the loopback server directly even if the machine has a proxy configured.
    monkeypatch.setenv("no_proxy", "*")
    subscriptions = Subscriptions()
    subscriptions.bodies = {"airport": SAMPLE_CONFIG, "nodes": SAMPLE_CONFIG}
    yield subscriptions
    subscriptions.close()


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class Machine:
    """A data directory with the app's ViewModels on it, and iCloud and Google Drive when
    given; each machine has a credential store of its own."""

    def __init__(
        self,
        directory: Path,
        clock: Clock,
        icloud: FakeICloud | None = None,
        google: FakeGoogle | None = None,
    ) -> None:
        self.directory = directory
        self.clock = clock
        self.host = SimulatedHost(clock=clock)
        self.store = ProfileStore(directory, clock=clock)
        self.credentials = MemoryCredentials()
        self.vms: ViewModels = compose(
            self.host,
            self.store,
            UrlFetcher(),
            clock,
            updater=offline_updater(directory),
            icloud=ICloudProvider(icloud) if icloud else None,
            google=google.provider(self.credentials) if google else None,
        )
        self.vms.start()

    @property
    def backup(self) -> BackupViewModel:
        return self.vms.backup

    def call[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        """Run a library call on the app's asyncio thread and wait for it."""
        return self.vms.runner.submit(coroutine).result(timeout=30)

    def close(self) -> None:
        self.vms.shutdown()


@pytest.fixture
def machines(qtbot: QtBot) -> Iterator[list[Machine]]:
    """The machines a test makes, shut down afterwards."""
    made: list[Machine] = []
    yield made
    for machine in made:
        machine.close()


def set_up(machine: Machine, served: Subscriptions, tmp_path: Path) -> None:
    """Two subscriptions and a local file, overrides, the default plan with a rule of the
    user's in use, and synced settings."""
    library = machine.vms.library
    machine.call(library.profiles.import_url(served.url("airport"), "机场"))
    machine.call(library.profiles.import_url(served.url("nodes"), "节点", auto_update=False))
    local = tmp_path / "home.yaml"
    local.write_bytes(LOCAL_CONFIG.encode())  # write_text would turn \n into \r\n on Windows
    machine.call(library.profiles.import_file(local))
    machine.call(library.profiles.save_override(None, "mode: rule\n"))
    profiles = machine.call(library.current())
    machine.call(library.profiles.save_override(profiles.profiles[1].id, "ipv6: false\n"))
    routing = machine.call(library.plans.set_mode(MODE_PLAN))
    plan = routing.plan()
    assert plan is not None
    rule = PlanRule("r-home", "domain", {"items": ["home.example.net"]}, "DIRECT")
    machine.call(library.plans.put_plan(replace(plan, rules=(rule, *plan.rules))))
    machine.vms.settings_store.update(appearance="dark", update_check_hours=72, mixed_port=7999)


def export(qtbot: QtBot, machine: Machine, path: Path) -> None:
    machine.backup.exportBackup(path.as_uri())
    assert prop(machine.backup, "busy")
    qtbot.waitUntil(lambda: not prop(machine.backup, "busy"), timeout=10_000)
    assert prop(machine.backup, "exportStatus") == f"已导出到 {path.name}"
    assert not prop(machine.backup, "exportFailed")


def wait_restored(qtbot: QtBot, machine: Machine) -> str:
    qtbot.waitUntil(lambda: not prop(machine.backup, "busy"), timeout=30_000)
    return prop(machine.backup, "restoreStatus")


def library_data(machine: Machine) -> dict[str, Any]:
    """What a restore must bring back, without the ids and times of this machine."""
    library = machine.vms.library
    profiles = machine.call(library.current())
    routing = machine.call(library.routing())
    store = machine.store
    return {
        "profiles": [
            (p.name, p.kind, p.url, p.auto_update_hours, p.in_pool, p.has_override)
            for p in profiles.profiles
        ],
        "active": profiles.active,
        "global": store.read_override(None),
        "own": [store.read_override(p.id) for p in profiles.profiles],
        "mode": routing.mode,
        "plans": routing.plans,
        "plan_in_use": routing.state.plan_id,
        "settings": (
            machine.vms.settings_store.current.appearance,
            machine.vms.settings_store.current.update_check_hours,
        ),
    }


def test_export_then_restore_on_an_empty_machine(
    qtbot: QtBot, machines: list[Machine], served: Subscriptions, tmp_path: Path
) -> None:
    clock = Clock(1_800_000_000.0)
    first = Machine(tmp_path / "first", clock)
    machines.append(first)
    set_up(first, served, tmp_path)
    backup = tmp_path / "openweir-backup.json"
    assert prop(first.backup, "exportStatus") == ""  # nothing to say before an export
    export(qtbot, first, backup)
    document = json.loads(backup.read_text(encoding="utf-8"))
    assert [p["kind"] for p in document["profiles"]] == ["subscription", "subscription", "file"]
    assert "proxies" not in json.dumps(document["profiles"][0])  # no download inside

    clock.now += 3600
    second = Machine(tmp_path / "second", clock)
    machines.append(second)
    served.requests.clear()
    served.bodies["nodes"] = BROKEN_CONFIG  # the second subscription went bad meanwhile

    second.backup.openBackup(backup.as_uri())  # no profiles here: restored as it is

    status = wait_restored(qtbot, second)
    assert status == "已恢复；1 份订阅更新失败，已在订阅页标出"
    assert not prop(second.backup, "restoreFailed")
    assert sorted(served.requests) == ["airport", "nodes"]  # downloaded again
    expected = library_data(first)
    restored = library_data(second)
    assert restored == expected
    assert second.vms.settings_store.current.mixed_port == 9347  # this machine's own

    library = second.vms.library
    profiles = second.call(library.current())
    airport, nodes, home = profiles.profiles
    assert profiles.update_failed == {nodes.id}  # marked, and kept
    store = second.store
    assert store.read_config(airport.id) == SAMPLE_CONFIG
    assert airport.usage is not None
    assert store.read_config(home.id) == LOCAL_CONFIG  # from the backup; the path is not read
    # The tunnel runs the restored plan; the bad subscription adds no nodes to it.
    assert second.host.config is not None
    assert second.host.config.composition is not None
    sources = [source.name for source in second.host.config.composition.sources]
    assert sources == ["机场", "home"]

    # The other pages show what came back. The profiles page reads the list again once the
    # restore is done; its update check, which read the empty list before, also signals a
    # change, so wait for the rows themselves.
    def update_failed() -> list[bool]:
        return [row.updateFailed for row in prop(second.vms.profiles, "model").rows]

    qtbot.waitUntil(lambda: update_failed() == [False, True, False])


def test_restore_asks_on_a_machine_with_profiles(
    qtbot: QtBot, machines: list[Machine], served: Subscriptions, tmp_path: Path
) -> None:
    clock = Clock(1_800_000_000.0)
    first = Machine(tmp_path / "first", clock)
    machines.append(first)
    set_up(first, served, tmp_path)
    backup = tmp_path / "first.json"
    export(qtbot, first, backup)

    second = Machine(tmp_path / "second", clock)
    machines.append(second)
    second.call(second.vms.library.profiles.import_url(served.url("airport"), "本机的订阅"))
    asked: list[bool] = []
    second.backup.restoreRequested.connect(lambda: asked.append(True))

    second.backup.openBackup(backup.as_uri())
    qtbot.waitUntil(lambda: bool(asked))
    assert not prop(second.backup, "busy")
    assert prop(second.backup, "snapshotDetail") == "3 份订阅、1 套分流方案"
    assert prop(second.backup, "localSummary") == "本机已有 1 份订阅、0 套分流方案"
    assert prop(second.backup, "snapshotTitle").startswith(device_name() + " · ")
    assert [m["value"] for m in prop(second.backup, "restoreModes")] == ["merge", "replace"]
    assert prop(second.backup, "restoreMode") == "merge"

    second.backup.cancelRestore()
    assert prop(second.backup, "localSummary") == ""
    second.backup.confirmRestore()  # nothing pending any more
    assert not prop(second.backup, "busy")

    second.backup.openBackup(backup.as_uri())
    qtbot.waitUntil(lambda: len(asked) == 2)
    second.backup.setRestoreMode("replace")
    second.backup.confirmRestore()
    assert wait_restored(qtbot, second) == "已从 first.json 恢复"
    names = [p.name for p in second.call(second.vms.library.current()).profiles]
    assert names == ["机场", "节点", "home"]  # replaced: this machine's own is gone


def test_merge_keeps_the_later_changes(
    qtbot: QtBot, machines: list[Machine], served: Subscriptions, tmp_path: Path
) -> None:
    clock = Clock(1_800_000_000.0)
    first = Machine(tmp_path / "first", clock)
    machines.append(first)
    set_up(first, served, tmp_path)
    export(qtbot, first, tmp_path / "base.json")
    second = Machine(tmp_path / "second", clock)
    machines.append(second)
    clock.now += 60
    second.backup.openBackup((tmp_path / "base.json").as_uri())
    wait_restored(qtbot, second)

    # Each machine changes a part; where both change the same record, the second is later.
    lib1, lib2 = first.vms.library, second.vms.library
    clock.now += 60
    nodes = first.call(lib1.current()).profiles[1]
    first.call(lib1.profiles.set_auto_update(nodes.id, True))
    plan = first.call(lib1.routing()).plan()
    assert plan is not None
    rule = replace(plan.rules[0], target="REJECT")
    first.call(lib1.plans.put_plan(replace(plan, rules=(rule, *plan.rules[1:]))))
    first.vms.settings_store.update(appearance="light")
    clock.now += 60
    plan = second.call(lib2.routing()).plan()
    assert plan is not None
    rule = replace(plan.rules[0], target="proxy")
    second.call(lib2.plans.put_plan(replace(plan, rules=(rule, *plan.rules[1:]))))
    second.call(lib2.profiles.save_override(None, "mode: rule\nlog-level: info\n"))
    export(qtbot, second, tmp_path / "second.json")

    clock.now += 60
    first.backup.openBackup((tmp_path / "second.json").as_uri())
    qtbot.waitUntil(lambda: prop(first.backup, "localSummary") != "")
    first.backup.confirmRestore()  # merge, the default
    assert wait_restored(qtbot, first) == "已从 second.json 恢复"

    merged = first.call(lib1.current())
    assert merged.get(nodes.id).auto_update_hours == 12  # only the first changed it
    plan = first.call(lib1.routing()).plan()
    assert plan is not None
    assert plan.rules[0].target == "proxy"  # the second's edit is later
    assert first.store.read_override(None) == "mode: rule\nlog-level: info\n"
    assert first.vms.settings_store.current.appearance == "light"  # only the first changed it


def test_files_that_are_no_backup(qtbot: QtBot, machines: list[Machine], tmp_path: Path) -> None:
    machine = Machine(tmp_path / "data", Clock(1_800_000_000.0))
    machines.append(machine)
    bad = tmp_path / "config.yaml"
    bad.write_text(SAMPLE_CONFIG, encoding="utf-8")
    for path, text in (
        (bad, "无法恢复：这不是 OpenWeir 的备份文件"),
        (tmp_path / "missing.json", "无法恢复：No such file or directory"),
    ):
        machine.backup.openBackup(path.as_uri())
        assert wait_restored(qtbot, machine) == text
        assert prop(machine.backup, "restoreFailed")

    machine.backup.exportBackup((tmp_path / "missing" / "b.json").as_uri())
    qtbot.waitUntil(lambda: not prop(machine.backup, "busy"))
    assert prop(machine.backup, "exportFailed")
    assert prop(machine.backup, "exportStatus").startswith("导出失败：")


# -- iCloud ------------------------------------------------------------------------------------
@pytest.fixture
def fast_ticks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Automatic backup looks for changes every 20 ms; the machines' clocks still decide
    when a change has settled."""
    monkeypatch.setattr(backup_module, "TICK_MS", 20)


def wait_idle(qtbot: QtBot, machine: Machine) -> str:
    qtbot.waitUntil(lambda: not prop(machine.backup, "busy"), timeout=30_000)
    return prop(machine.backup, "icloudStatus")


def settle(qtbot: QtBot, machine: Machine, done: Any) -> None:
    """Move the clock on until automatic backup has done ``done``."""

    def moved() -> bool:
        machine.clock.now += 31
        return bool(done())

    qtbot.waitUntil(moved, timeout=10_000)


def test_icloud_backs_up_when_turned_on_and_after_changes(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()
    machine = Machine(tmp_path / "mac", Clock(1_800_000_000.0), icloud)
    machines.append(machine)
    backup = machine.backup
    assert prop(backup, "icloudShown")
    qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))  # the account is read
    assert prop(backup, "icloudStatus") == "未开启"
    assert prop(backup, "icloudMenuShown")
    assert not prop(backup, "cloudReady")  # nothing to back up to yet
    set_up(machine, served, tmp_path)

    backup.setICloudEnabled(True)
    assert prop(backup, "icloudStatus") == "正在备份…"
    assert wait_idle(qtbot, machine) == "上次备份：刚刚 · 成功"
    assert prop(backup, "icloudOn")
    assert prop(backup, "cloudReady")
    assert len(icloud.records) == 1

    # A change goes up once it has settled.
    machine.call(machine.vms.library.profiles.save_override(None, "mode: global\n"))
    settle(qtbot, machine, lambda: len(icloud.records) == 2)
    # The upload landed; its time is recorded once the call returns, so wait for that
    # before moving the clock, or the backup takes the later time.
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "上次备份：刚刚 · 成功")
    machine.clock.now += 120
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "上次备份：2 分钟前 · 成功")
    assert len(icloud.records) == 2  # nothing changed since

    # A failure shows in the row until an upload succeeds.
    icloud.failures["save"] = ManagerError(QUOTA_EXCEEDED, "Could not save: quota exceeded")
    machine.vms.settings_store.update(appearance="light")
    settle(qtbot, machine, lambda: prop(backup, "icloudWarning"))
    assert prop(backup, "icloudStatus") == "上次备份失败：储存空间已满"
    backup.backUpNow()
    assert wait_idle(qtbot, machine) == "上次备份：刚刚 · 成功"
    assert not prop(backup, "icloudWarning")
    assert len(icloud.records) == 3

    backup.setICloudEnabled(False)  # the snapshots stay
    assert prop(backup, "icloudStatus") == "未开启"
    assert not prop(backup, "cloudReady")
    machine.vms.settings_store.update(appearance="dark")
    machine.clock.now += 3600
    qtbot.wait(200)
    assert len(icloud.records) == 3


def test_icloud_restores_a_new_machine(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()  # one account, two machines
    first = Machine(tmp_path / "first", Clock(1_800_000_000.0), icloud)
    machines.append(first)
    set_up(first, served, tmp_path)
    qtbot.waitUntil(lambda: prop(first.backup, "icloudSwitchEnabled"))
    first.backup.setICloudEnabled(True)
    wait_idle(qtbot, first)

    second = Machine(tmp_path / "second", Clock(1_800_003_600.0), icloud)
    machines.append(second)
    backup = second.backup
    qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))
    backup.setICloudEnabled(True)
    # Nothing here yet: the empty database pushes no snapshot of the first machine out.
    assert wait_idle(qtbot, second) == "尚未备份"
    assert len(icloud.records) == 1

    with qtbot.waitSignal(backup.cloudRestoreRequested):
        backup.openCloudRestore()
    (listed,) = prop(backup, "cloudSnapshots")
    assert listed["detail"] == f"{device_name()} · 3 份订阅、1 套分流方案"
    assert listed["provider"] == "iCloud"
    assert not prop(backup, "cloudAsksMode")  # no profiles here: it replaces

    backup.confirmCloudRestore()
    assert wait_idle(qtbot, second) == "已从 iCloud 恢复"
    assert library_data(second) == library_data(first)
    settle(qtbot, second, lambda: len(icloud.records) == 2)  # and backs the data up

    # With profiles here, the dialog asks how.
    with qtbot.waitSignal(backup.cloudRestoreRequested):
        backup.openCloudRestore()
    assert prop(backup, "cloudAsksMode")
    assert prop(backup, "cloudLocalSummary") == "本机已有 3 份订阅、1 套分流方案"
    assert len(prop(backup, "cloudSnapshots")) == 2
    backup.cancelCloudRestore()
    assert prop(backup, "cloudSnapshots") == []


def test_icloud_needs_the_systems_account(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()
    icloud.status = NO_ACCOUNT
    machine = Machine(tmp_path / "mac", Clock(1_800_000_000.0), icloud)
    machines.append(machine)
    backup = machine.backup
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "系统未登录 iCloud")
    assert prop(backup, "icloudWarning")
    assert prop(backup, "icloudSettingsShown")
    assert not prop(backup, "icloudSwitchShown")
    assert not prop(backup, "icloudMenuShown")

    icloud.status = AVAILABLE  # signed in from System Settings
    machine.clock.now += 60
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "未开启")
    assert not prop(backup, "icloudSettingsShown")
    set_up(machine, served, tmp_path)
    backup.setICloudEnabled(True)
    wait_idle(qtbot, machine)
    assert len(icloud.records) == 1

    backup.deleteCloudBackups("icloud")
    assert wait_idle(qtbot, machine) == "已删除 iCloud 中的备份"
    assert icloud.records == {}
    backup._clear_cloud_notice()  # what the notice's timer does
    assert prop(backup, "icloudStatus") == "尚未备份"  # it took nothing that is still there

    icloud.status = NO_ACCOUNT  # signed out again: the target stays, and can be turned off
    backup.refreshCloud()
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "系统未登录 iCloud")
    assert prop(backup, "icloudSwitchShown")
    assert prop(backup, "icloudSwitchEnabled")
    assert not prop(backup, "cloudReady")


def run_ticks(qtbot: QtBot, machine: Machine, seconds: float, step: float = 31) -> None:
    """Move the clock on by ``seconds``, letting automatic backup look at every step: two
    ticks each, counted, since a coarse timer may fire less often than asked."""
    backup = machine.backup
    ticks = [0]

    def counted() -> None:
        ticks[0] += 1

    backup._tick_timer.timeout.connect(counted)
    try:
        for _ in range(int(seconds // step)):
            machine.clock.now += step
            want = ticks[0] + 2
            qtbot.waitUntil(
                lambda want=want: ticks[0] >= want and not backup._auto_running, timeout=10_000
            )
    finally:
        backup._tick_timer.timeout.disconnect(counted)


def test_icloud_failures_wait_for_the_hourly_catch_up(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()
    machine = Machine(tmp_path / "mac", Clock(1_800_000_000.0), icloud)
    machines.append(machine)
    backup = machine.backup
    set_up(machine, served, tmp_path)
    qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))
    backup.setICloudEnabled(True)
    wait_idle(qtbot, machine)

    icloud.broken = ManagerError(QUOTA_EXCEEDED, "Could not save: quota exceeded")
    machine.vms.settings_store.update(appearance="light")
    settle(qtbot, machine, lambda: prop(backup, "icloudWarning"))
    saves = icloud.calls.count("save")
    statuses = icloud.calls.count("status")
    # Its own record of the failure is no change, and the next change waits too.
    run_ticks(qtbot, machine, 15 * 60)
    machine.vms.settings_store.update(appearance="dark")
    run_ticks(qtbot, machine, 15 * 60)
    assert icloud.calls.count("save") == saves
    assert icloud.calls.count("status") - statuses <= 1  # the one after the failure
    assert prop(backup, "icloudStatus") == "上次备份失败：储存空间已满"

    icloud.broken = None
    run_ticks(qtbot, machine, 31 * 60)  # the hourly catch-up tries again, once
    assert icloud.calls.count("save") == saves + 1
    assert not prop(backup, "icloudWarning")
    assert prop(backup, "icloudStatus").endswith(" · 成功")


def test_icloud_waits_while_the_system_is_signed_out(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()
    machine = Machine(tmp_path / "mac", Clock(1_800_000_000.0), icloud)
    machines.append(machine)
    backup = machine.backup
    set_up(machine, served, tmp_path)
    qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))
    backup.setICloudEnabled(True)
    wait_idle(qtbot, machine)
    saves = icloud.calls.count("save")

    icloud.status = NO_ACCOUNT
    backup.refreshCloud()
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "系统未登录 iCloud")
    machine.vms.settings_store.update(appearance="light")
    run_ticks(qtbot, machine, 70 * 60, step=5 * 60)  # past the debounce and a catch-up
    assert icloud.calls.count("save") == saves  # no attempt, so nothing failed either
    assert prop(backup, "icloudStatus") == "系统未登录 iCloud"

    # Signed in again: the next minute's look reads it, and the change goes up.
    icloud.status = AVAILABLE
    run_ticks(qtbot, machine, 3 * 60)
    assert icloud.calls.count("save") == saves + 1
    assert prop(backup, "icloudStatus").endswith(" · 成功")


def test_icloud_off_or_deleted_waits_for_an_upload_in_flight(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()
    machine = Machine(tmp_path / "mac", Clock(1_800_000_000.0), icloud)
    machines.append(machine)
    backup = machine.backup
    table = BackupTargets(machine.store.database)
    set_up(machine, served, tmp_path)

    def upload_in_flight(change: str) -> None:
        """Turn iCloud on if it is off, then hold the next automatic upload in the air."""
        if not prop(backup, "icloudOn"):
            qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))
            backup.setICloudEnabled(True)
            wait_idle(qtbot, machine)
        icloud.gate.clear()
        saves = icloud.calls.count("save")
        machine.vms.settings_store.update(appearance=change)
        settle(qtbot, machine, lambda: icloud.calls.count("save") > saves)

    upload_in_flight("light")
    (target,) = table.targets()
    backup.setICloudEnabled(False)
    assert prop(backup, "icloudStatus") == "未开启"  # at once on the page
    qtbot.wait(100)
    assert table.targets() == (target,)  # the table waits for the upload
    icloud.gate.set()
    wait_idle(qtbot, machine)
    assert table.targets() == ()
    assert table.digest(target.id) is None  # nothing left of it
    assert prop(backup, "icloudStatus") == "未开启"

    upload_in_flight("dark")
    backup.deleteCloudBackups("icloud")
    assert prop(backup, "icloudStatus") == "正在删除 iCloud 中的备份…"
    qtbot.wait(100)
    icloud.gate.set()
    assert wait_idle(qtbot, machine) == "已删除 iCloud 中的备份"
    assert icloud.records == {}  # the upload in flight went too
    backup._clear_cloud_notice()
    assert prop(backup, "icloudStatus") == "尚未备份"
    run_ticks(qtbot, machine, 5 * 60)  # forgetting is no change: nothing goes up again
    assert icloud.records == {}


def test_icloud_needs_the_signed_app(qtbot: QtBot, machines: list[Machine], tmp_path: Path) -> None:
    machine = Machine(tmp_path, Clock(1_800_000_000.0))  # from source: no provider
    machines.append(machine)
    backup = machine.backup
    assert prop(backup, "icloudShown") == (sys.platform == "darwin")
    assert prop(backup, "icloudStatus") == "仅签名的安装版可用"
    assert not prop(backup, "icloudWarning")
    assert not prop(backup, "icloudSwitchEnabled")
    assert not prop(backup, "icloudMenuShown")
    assert not prop(backup, "cloudReady")


# -- Google Drive ------------------------------------------------------------------------------
@pytest.fixture
def google(served: Subscriptions) -> Iterator[FakeGoogle]:
    """Google on a loopback port; ``served`` already bypasses any proxy."""
    fake = FakeGoogle()
    yield fake
    fake.close()


def refused(port: int) -> bool:
    """Whether nothing listens on ``port`` on 127.0.0.1."""
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def wait_google(qtbot: QtBot, machine: Machine) -> str:
    qtbot.waitUntil(lambda: not prop(machine.backup, "busy"), timeout=30_000)
    return prop(machine.backup, "googleStatus")


def sign_in(qtbot: QtBot, machine: Machine) -> str:
    backup = machine.backup
    qtbot.waitUntil(lambda: prop(backup, "googleSignInEnabled"))
    backup.signInGoogle()
    assert prop(backup, "googleSigningIn")
    assert not prop(backup, "googleSignInShown")
    return wait_google(qtbot, machine)


def test_google_drive_signs_in_backs_up_and_signs_out(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    google: FakeGoogle,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    machine = Machine(tmp_path / "pc", Clock(1_800_000_000.0), google=google)
    machines.append(machine)
    backup = machine.backup
    assert prop(backup, "googleShown")
    assert prop(backup, "cloudShown")
    qtbot.waitUntil(lambda: prop(backup, "googleSignInEnabled"))
    assert prop(backup, "googleStatus") == "未登录"
    assert prop(backup, "googleSignInShown")
    assert not prop(backup, "googleMenuShown")
    set_up(machine, served, tmp_path)

    assert sign_in(qtbot, machine) == "user@example.com · 上次备份：刚刚 · 成功"
    assert not prop(backup, "googleSignInShown")
    assert prop(backup, "googleMenuShown")
    assert prop(backup, "cloudReady")
    assert len(google.snapshots()) == 1
    assert "已登录 Google Drive" in google.consents[0].page
    (target,) = BackupTargets(machine.store.database).targets()
    assert (target.provider, target.account) == ("google_drive", "user@example.com")
    assert TOKEN_KEY in machine.credentials.secrets

    machine.call(machine.vms.library.profiles.save_override(None, "mode: global\n"))
    settle(qtbot, machine, lambda: len(google.snapshots()) == 2)
    google.failures["upload"] = (403, {"error": {"errors": [{"reason": "storageQuotaExceeded"}]}})
    backup.backUpNow()
    assert prop(backup, "googleStatus") == "正在备份…"
    assert wait_google(qtbot, machine) == "user@example.com · 上次备份失败：储存空间已满"
    assert prop(backup, "googleWarning")
    backup.backUpNow()
    assert wait_google(qtbot, machine) == "user@example.com · 上次备份：刚刚 · 成功"
    assert len(google.snapshots()) == 3

    backup.signOutGoogle()
    assert prop(backup, "googleStatus") == "正在退出登录…"
    assert wait_google(qtbot, machine) == "未登录"
    assert prop(backup, "googleSignInShown")
    assert not prop(backup, "cloudReady")
    assert machine.credentials.secrets == {}
    assert len(google.revoked) == 1
    assert len(google.snapshots()) == 3  # the snapshots stay
    assert BackupTargets(machine.store.database).targets() == ()
    machine.vms.settings_store.update(appearance="light")
    run_ticks(qtbot, machine, 5 * 60)
    assert len(google.snapshots()) == 3


def test_google_drive_sign_in_cancelled_or_declined(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    google: FakeGoogle,
    tmp_path: Path,
) -> None:
    machine = Machine(tmp_path / "pc", Clock(1_800_000_000.0), google=google)
    machines.append(machine)
    backup = machine.backup
    google.follows = False  # the user leaves the browser alone
    qtbot.waitUntil(lambda: prop(backup, "googleSignInEnabled"))
    backup.signInGoogle()
    qtbot.waitUntil(lambda: bool(google.consents))
    assert prop(backup, "googleStatus") == "请在浏览器中完成登录…"
    assert prop(backup, "busy")
    backup.cancelGoogleSignIn()
    assert wait_google(qtbot, machine) == "未登录"
    assert prop(backup, "googleSignInShown")
    port = urlsplit(google.consents[0].query["redirect_uri"]).port
    assert port is not None
    # The page lets go at once; the listener closes when the sign-in's task unwinds.
    qtbot.waitUntil(lambda: refused(port))

    google.follows = True
    google.consents_to = False
    assert sign_in(qtbot, machine) == "无法登录：没有获得授权"
    assert prop(backup, "googleWarning")
    assert machine.credentials.secrets == {}
    assert BackupTargets(machine.store.database).targets() == ()


def test_google_drive_asks_to_sign_in_again(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    google: FakeGoogle,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    machine = Machine(tmp_path / "pc", Clock(1_800_000_000.0), google=google)
    machines.append(machine)
    backup = machine.backup
    set_up(machine, served, tmp_path)
    sign_in(qtbot, machine)
    (first,) = BackupTargets(machine.store.database).targets()

    # The user removed the app from the Google account: the next upload finds out, and
    # automatic backup waits for a sign-in instead of failing every hour.
    google.revoke_all()
    machine.vms.settings_store.update(appearance="light")
    settle(qtbot, machine, lambda: prop(backup, "googleWarning"))
    qtbot.waitUntil(lambda: prop(backup, "googleStatus") == "user@example.com · 需要重新登录")
    assert prop(backup, "googleSignInShown")
    assert prop(backup, "googleMenuShown")  # signing out is still there
    assert not prop(backup, "googleDeleteEnabled")
    assert not prop(backup, "cloudReady")
    assert machine.credentials.secrets == {}
    uploads = google.calls.count("upload")
    machine.vms.settings_store.update(appearance="dark")
    run_ticks(qtbot, machine, 70 * 60, step=5 * 60)
    assert google.calls.count("upload") == uploads

    # Another account takes the target's place and backs up at once.
    google.account = "other@example.com"
    assert sign_in(qtbot, machine) == "other@example.com · 上次备份：刚刚 · 成功"
    (second,) = BackupTargets(machine.store.database).targets()
    assert second.id != first.id
    assert not prop(backup, "googleWarning")


def test_icloud_and_google_drive_together(
    qtbot: QtBot,
    machines: list[Machine],
    served: Subscriptions,
    google: FakeGoogle,
    tmp_path: Path,
    fast_ticks: None,
) -> None:
    icloud = FakeICloud()
    first = Machine(tmp_path / "first", Clock(1_800_000_000.0), icloud, google)
    machines.append(first)
    backup = first.backup
    set_up(first, served, tmp_path)
    qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))
    backup.setICloudEnabled(True)
    wait_idle(qtbot, first)
    sign_in(qtbot, first)
    assert (len(icloud.records), len(google.snapshots())) == (1, 1)

    first.call(first.vms.library.profiles.save_override(None, "mode: global\n"))
    settle(qtbot, first, lambda: len(icloud.records) == len(google.snapshots()) == 2)
    backup.backUpNow()
    assert prop(backup, "icloudStatus") == prop(backup, "googleStatus") == "正在备份…"
    wait_idle(qtbot, first)
    assert (len(icloud.records), len(google.snapshots())) == (3, 3)

    # Another machine with both accounts lists the snapshots of both, newest first.
    second = Machine(tmp_path / "second", Clock(1_800_003_600.0), icloud, google)
    machines.append(second)
    other = second.backup
    qtbot.waitUntil(lambda: prop(other, "icloudSwitchEnabled"))
    other.setICloudEnabled(True)
    wait_idle(qtbot, second)
    sign_in(qtbot, second)
    with qtbot.waitSignal(other.cloudRestoreRequested):
        other.openCloudRestore()
    assert prop(other, "icloudStatus") == "尚未备份"  # nothing here to back up yet
    listed = prop(other, "cloudSnapshots")
    assert len(listed) == 6
    assert {item["provider"] for item in listed} == {"iCloud", "Google Drive"}
    pick = next(i for i, item in enumerate(listed) if item["provider"] == "Google Drive")
    other.setCloudSnapshot(pick)
    other.confirmCloudRestore()
    qtbot.waitUntil(lambda: not prop(other, "busy"), timeout=30_000)
    assert prop(other, "googleStatus") == "已从 Google Drive 恢复"
    assert library_data(second) == library_data(first)

    # Deleting one provider's snapshots leaves the other's.
    other._clear_cloud_notice()
    other.deleteCloudBackups("google_drive")
    assert prop(other, "googleStatus") == "正在删除 Google Drive 中的备份…"
    qtbot.waitUntil(lambda: not prop(other, "busy"), timeout=30_000)
    assert prop(other, "googleStatus") == "已删除 Google Drive 中的备份"
    assert google.snapshots() == []
    assert len(icloud.records) >= 3


# -- the settings page -------------------------------------------------------------------------
def backup_settings(loaded: Loaded) -> None:
    """Show the settings page's 高级 tab, where 备份与同步 is."""
    loaded.view_models.shell.setPage("settings")
    loaded.item(lambda i: kind(i) == "SettingsPage").setProperty("tab", "advanced")


def shown_texts(root: Any) -> set[str]:
    return {
        text
        for item in find_all(root, lambda i: isinstance(i.property("text"), str))
        if (text := item.property("text"))
    }


def test_the_group_and_the_restore_dialog(qtbot: QtBot, loaded: Loaded, tmp_path: Path) -> None:
    backup_settings(loaded)
    shown = shown_texts(loaded.window.contentItem())
    assert {"备份与同步", "导出到文件", "从文件恢复"} <= shown
    assert not any("加密" in text for text in shown)  # no special warning (D30)
    assert "Google Drive" not in shown  # this build has no Google OAuth client
    if sys.platform == "darwin":
        assert {"iCloud", "仅签名的安装版可用", "立即备份", "从云端恢复…"} <= shown
    else:
        assert not {"iCloud", "立即备份", "从云端恢复…"} & shown

    backup = loaded.view_models.backup
    path = tmp_path / "backup.json"
    backup.exportBackup(path.as_uri())
    qtbot.waitUntil(lambda: not prop(backup, "busy"))

    def ask() -> None:
        backup.openBackup(path.as_uri())  # the seeded profiles are here: it asks
        qtbot.waitUntil(lambda: loaded.focused_text() == "恢复")  # the default button

    ask()
    shown = {t for item in loaded.overlay_items(lambda i: True) for t in texts(item)}
    assert {"从文件恢复", "合并", "替换", "取消", "本机已有 3 份订阅、0 套分流方案"} <= shown
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert prop(backup, "localSummary") == ""  # cancelled
    ask()
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(
        lambda: prop(backup, "restoreStatus") == "已从 backup.json 恢复", timeout=10_000
    )
    assert loaded.warnings == []


@pytest.fixture
def icloud_window(
    qtbot: QtBot, tmp_path: Path, fast_ticks: None
) -> Iterator[tuple[Loaded, FakeICloud]]:
    """The main window in Chinese, its settings page shown, with iCloud signed in."""
    icloud = FakeICloud()
    store = ProfileStore(tmp_path)
    seed_profiles(store, 1_800_000_000.0)
    view_models = compose(
        SimulatedHost(),
        store,
        SimulatedFetcher(),
        updater=offline_updater(tmp_path),
        icloud=ICloudProvider(icloud),
    )
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    try:
        assert load_ui(engine, view_models)
        (window,) = engine.rootObjects()
        assert isinstance(window, QQuickWindow)
        view_models.start()
        shown = Loaded(view_models, engine, window, warnings)
        backup_settings(shown)
        yield shown, icloud
    finally:
        view_models.shutdown()
        for root in engine.rootObjects():
            root.deleteLater()
        del engine


def overlay_texts(loaded: Loaded) -> set[str]:
    return {t for item in loaded.overlay_items(lambda i: True) for t in shown_texts(item)}


def test_the_icloud_row_and_its_dialogs(
    qtbot: QtBot, icloud_window: tuple[Loaded, FakeICloud]
) -> None:
    loaded, icloud = icloud_window
    backup = loaded.view_models.backup
    qtbot.waitUntil(lambda: prop(backup, "icloudSwitchEnabled"))
    assert {"iCloud", "未开启"} <= shown_texts(loaded.window.contentItem())

    row = loaded.item(lambda i: kind(i) == "GroupRow" and "iCloud" in texts(i))
    switch = find(row, lambda i: kind(i) == "AppSwitch")
    assert switch is not None
    loaded.click(qtbot, switch)  # on at once, without asking (D30)
    assert "开启 iCloud 备份？" not in overlay_texts(loaded)
    qtbot.waitUntil(lambda: prop(backup, "icloudStatus") == "上次备份：刚刚 · 成功")
    assert prop(backup, "icloudOn")
    assert len(icloud.records) == 1

    # The buttons sit below the window's fold: the keyboard scrolls to them.
    restore = loaded.item(lambda i: i.property("text") == "从云端恢复…")
    restore.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: loaded.focused_text() == "恢复")  # the default button
    shown = overlay_texts(loaded)
    assert {"从云端恢复", "备份", "iCloud", "合并", "替换", "取消"} <= shown
    assert "本机已有 3 份订阅、0 套分流方案" in shown
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert prop(backup, "cloudSnapshots") == []  # cancelled

    more = loaded.item(
        lambda i: (
            kind(i) == "IconButton" and i.property("accessibleName") == "iCloud 备份的更多操作"
        )
    )
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    (item,) = loaded.overlay_items(lambda i: kind(i) == "AppMenuItem")
    assert item.property("text") == "删除云端备份"
    loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
    loaded.key(qtbot, Qt.Key.Key_Return)
    shown = overlay_texts(loaded)
    assert {"删除 iCloud 中的备份？", "删除", "取消"} <= shown
    assert loaded.focused_text() == "取消"  # destructive: the safe choice is the default
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert len(icloud.records) == 1
    assert loaded.warnings == []


@pytest.fixture
def google_window(
    qtbot: QtBot, tmp_path: Path, fast_ticks: None, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Loaded, FakeGoogle]]:
    """The main window in Chinese, its settings page shown, with Google Drive configured."""
    monkeypatch.setenv("no_proxy", "*")
    google = FakeGoogle()
    store = ProfileStore(tmp_path)
    seed_profiles(store, 1_800_000_000.0)
    view_models = compose(
        SimulatedHost(),
        store,
        SimulatedFetcher(),
        updater=offline_updater(tmp_path),
        google=google.provider(MemoryCredentials()),
    )
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    try:
        assert load_ui(engine, view_models)
        (window,) = engine.rootObjects()
        assert isinstance(window, QQuickWindow)
        view_models.start()
        shown = Loaded(view_models, engine, window, warnings)
        backup_settings(shown)
        yield shown, google
    finally:
        view_models.shutdown()
        for root in engine.rootObjects():
            root.deleteLater()
        del engine
        google.close()


def test_the_google_drive_row_and_its_menu(
    qtbot: QtBot, google_window: tuple[Loaded, FakeGoogle]
) -> None:
    loaded, google = google_window
    backup = loaded.view_models.backup
    qtbot.waitUntil(lambda: prop(backup, "googleSignInEnabled"))
    shown = shown_texts(loaded.window.contentItem())
    assert {"Google Drive", "未登录", "登录…", "立即备份", "从云端恢复…"} <= shown
    assert not any("加密" in text for text in shown)

    # The row sits below the window's fold: the keyboard scrolls to it.
    row = loaded.item(lambda i: kind(i) == "GroupRow" and "Google Drive" in texts(i))
    button = find(row, lambda i: i.property("text") == "登录…")
    assert button is not None
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(
        lambda: prop(backup, "googleStatus") == "user@example.com · 上次备份：刚刚 · 成功"
    )
    assert len(google.snapshots()) == 1

    more = loaded.item(
        lambda i: (
            kind(i) == "IconButton"
            and i.property("accessibleName") == "Google Drive 备份的更多操作"
        )
    )
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    items = loaded.overlay_items(lambda i: kind(i) == "AppMenuItem")
    assert [i.property("text") for i in items] == ["退出登录", "删除云端备份"]
    loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
    loaded.key(qtbot, Qt.Key.Key_Down, wait=10)  # past the separator
    loaded.key(qtbot, Qt.Key.Key_Return)
    shown = overlay_texts(loaded)
    assert {
        "删除 Google Drive 中的备份？",
        "Google Drive 中保存的备份会全部删除，无法恢复。本机的数据不受影响。",
    } <= shown
    assert loaded.focused_text() == "取消"
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert len(google.snapshots()) == 1

    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
    loaded.key(qtbot, Qt.Key.Key_Return)  # 退出登录
    qtbot.waitUntil(lambda: prop(backup, "googleStatus") == "未登录")
    assert len(google.revoked) == 1
    assert loaded.warnings == []
