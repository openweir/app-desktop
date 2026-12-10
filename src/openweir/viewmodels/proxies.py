"""Proxies ViewModel: the home's server panel and map, selection and delay tests.

The panel follows the mode (DESIGN.md "服务器面板"): in 智能 the policy groups, each opening onto
its members, nodes by the region their names give as the core finds it; in 全局 the GLOBAL
group's members; in 直连 nothing to choose."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, fields

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from openweir.host.base import Proxy, ProxyGroup, TunnelHost
from openweir.models import format as fmt
from openweir.models.proxies import main_group, resolve
from openweir.models.regions import CODES, OTHER, PLACES, region_name, region_of
from openweir.models.settings import Settings, SettingsStore
from openweir.viewmodels.common.async_runner import AsyncRunner
from openweir.viewmodels.common.keyed_list import KeyedListModel
from openweir.viewmodels.feedback import failure_text

QML_IMPORT_NAME = "OpenWeir"
QML_IMPORT_MAJOR_VERSION = 1

NO_DELAY_TYPES = ("Direct", "Reject")
# Members that are groups the core picks within, which the server panel shows as 自动选择.
AUTO_TYPES = ("URLTest", "Fallback", "LoadBalance")
GROUP_TYPES = ("Selector", *AUTO_TYPES)
# How the panel writes mihomo's adapter types.
PROTOCOLS = {
    "Vless": "VLESS",
    "Vmess": "VMess",
    "Tuic": "TUIC",
    "Http": "HTTP",
    "Socks5": "SOCKS5",
    "Ssh": "SSH",
    "Shadowsocks": "Shadowsocks",
    "ShadowsocksR": "ShadowsocksR",
}


GLOBAL = "GLOBAL"  # the group 全局 sends everything through
MODES = ("rule", "global", "direct")


@dataclass(frozen=True)
class ServerRow:
    """A row of the server panel: a policy group (in 智能), a group's automatic member, a
    region's header, one of its nodes, or another member (a group, DIRECT, REJECT) under the
    regions. Every row but a group's belongs to the group it is a member of."""

    id: str  # unique: the kind, the group and the region or member, apart
    kind: str  # "group", "auto", "region", "node" or "other"
    group: str  # the group the row is in; a group row's own name
    region: str  # the region's code: a region's, a node's, a group's node in use; or ""
    label: str
    # A group's node in use, what an automatic member picks, a region's node count, a node's
    # protocol, the node a member group uses.
    detail: str
    delay: str
    level: str
    selected: bool  # chosen in its group; an automatic member that is; a region holding it
    expanded: bool = False  # a group's or a region's
    nested: bool = False  # inside a group's row, in 智能
    selectable: bool = False  # a click chooses it in its group


@QmlElement
@QmlUncreatable("ProxiesViewModel is created in Python and injected into the view.")  # pyright: ignore[reportCallIssue]
class ProxiesViewModel(QObject):
    changed = Signal()
    selectionApplied = Signal()  # a selection reached the core; the overview re-reads its node

    def __init__(
        self,
        host: TunnelHost,
        runner: AsyncRunner,
        settings: SettingsStore,
        parent: QObject | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """``settings`` says how 测速 measures the nodes, and so which delays the rows show."""
        super().__init__(parent)
        self._host = host
        self._runner = runner
        self._settings = settings
        self._clock = clock
        settings.subscribe(self._settings_changed)
        self._groups: list[ProxyGroup] = []
        self._testing = False
        self._error = ""
        # Rows update in place, so the list keeps its delegates and the keyboard focus.
        self._server_model = KeyedListModel([f.name for f in fields(ServerRow)], self)
        self._mode = "rule"  # the tunnel's, which the server panel follows
        self._query = ""
        self._region_filter = ""
        # The groups and the regions in them opened or closed by hand: True open, False closed.
        self._open_groups: dict[str, bool] = {}
        self._opened: dict[tuple[str, str], bool] = {}
        self._tested_at: float | None = None
        self.changed.connect(self._sync_rows)

    @Slot()
    def refresh(self) -> None:
        self._runner.submit(self._host.list_groups(), self._loaded, self._failed)

    def _settings_changed(self, before: Settings, after: Settings) -> None:
        if before.delay_test != after.delay_test:
            self.changed.emit()

    def retranslate(self) -> None:
        """Re-read the text properties in the language just installed."""
        self.changed.emit()

    def _loaded(self, groups: list[ProxyGroup]) -> None:
        self._groups = groups
        self._error = ""
        self.changed.emit()

    def _failed(self, error: BaseException) -> None:
        self._testing = False
        self._error = failure_text(error)
        self.changed.emit()

    def _sync_rows(self) -> None:
        self._server_model.sync(self._servers())

    def _selected(self, _: object) -> None:
        self.selectionApplied.emit()
        self.refresh()

    @Property(bool, notify=changed)
    def testing(self) -> bool:
        return self._testing

    def _tested(self, _: object) -> None:
        self.selectionApplied.emit()
        # Testing ends once the new delays are read, not before: the rows never show the
        # old delays after the indicator has gone.
        self._runner.submit(self._host.list_groups(), self._tested_loaded, self._failed)

    def _tested_loaded(self, groups: list[ProxyGroup]) -> None:
        self._testing = False
        self._tested_at = self._clock()
        self._loaded(groups)

    # -- the home's server panel -------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        """The tunnel's mode, "rule", "global" or "direct", which the panel follows."""
        if mode in MODES and mode != self._mode:
            self._mode = mode
            self.changed.emit()

    @Property(str, notify=changed)
    def panelMode(self) -> str:
        return self._mode

    def _panel_groups(self) -> list[ProxyGroup]:
        """The groups the panel lists: the policy groups in 智能, GLOBAL in 全局, none in 直连."""
        if self._mode == "rule":
            return [g for g in self._groups if g.name != GLOBAL]
        if self._mode == "global":
            return [g for g in self._groups if g.name == GLOBAL]
        return []

    def _test(self) -> str:
        return self._settings.current.delay_test

    def _latency(self, proxy: Proxy) -> tuple[str, str]:
        if proxy.type in NO_DELAY_TYPES:
            return "", "none"
        return fmt.latency(proxy.delay(self._test()))

    @staticmethod
    def _is_node(proxy: Proxy) -> bool:
        return proxy.type not in GROUP_TYPES and proxy.type not in NO_DELAY_TYPES

    def _split(self, group: ProxyGroup) -> tuple[list[Proxy], Proxy | None]:
        """The group's members in the panel's order, and its automatic member (the first
        URLTest, Fallback or LoadBalance group) apart."""
        auto = next((p for p in group.proxies if p.type in AUTO_TYPES), None)
        return [p for p in group.proxies if p is not auto], auto

    def _by_region(self, members: list[Proxy]) -> dict[str, list[Proxy]]:
        """The nodes by region, in the region table's order; other members are left out."""
        by_region: dict[str, list[Proxy]] = {}
        for proxy in members:
            if self._is_node(proxy):
                by_region.setdefault(region_of(proxy.name), []).append(proxy)
        return {code: by_region[code] for code in CODES if code in by_region}

    def _nodes_of(self, groups: list[ProxyGroup]) -> list[Proxy]:
        """The nodes of ``groups``, each once, in the order they first come."""
        nodes: dict[str, Proxy] = {}
        for group in groups:
            for proxy in group.proxies:
                if self._is_node(proxy):
                    nodes.setdefault(proxy.name, proxy)
        return list(nodes.values())

    def _filter(self) -> str:
        """The region chip chosen, while the panel still offers it."""
        offered = self._by_region(self._nodes_of(self._panel_groups()))
        return self._region_filter if self._region_filter in offered else ""

    def _servers(self) -> list[ServerRow]:
        groups = self._panel_groups()
        query = self._query.casefold()
        region = self._filter()
        if self._mode != "rule":
            return [row for g in groups for row in self._members(g, query, region, nested=False)]
        main = main_group(self._groups)
        rows: list[ServerRow] = []
        for group in groups:
            if query or region:
                # A search lists the groups with matches, open; a group whose name matches
                # shows all its members.
                found = bool(query) and query in group.name.casefold()
                members = self._members(group, "" if found else query, region, nested=True)
                if not members:
                    continue
                rows.append(self._group_row(group, expanded=True))
                rows += members
                continue
            default = main is not None and group.name == main.name
            expanded = self._open_groups.get(group.name, default)
            rows.append(self._group_row(group, expanded=expanded))
            if expanded:
                rows += self._members(group, "", "", nested=True)
        return rows

    def _group_row(self, group: ProxyGroup, *, expanded: bool) -> ServerRow:
        """A policy group, with the node it uses now, through the groups it nests."""
        node = resolve(self._groups, group.name)
        code = region_of(node.name) if node and self._is_node(node) else ""
        delay, level = self._latency(node) if node else ("", "none")
        return ServerRow(
            f"group\x1f{group.name}",
            "group",
            group.name,
            "" if code == OTHER else code,
            group.name,
            node.name if node else "",
            delay,
            level,
            False,
            expanded,
        )

    def _members(
        self, group: ProxyGroup, query: str, region: str, *, nested: bool
    ) -> list[ServerRow]:
        """A group's automatic member, its nodes by region and its other members, matching
        ``query`` and in ``region`` when given."""
        members, auto = self._split(group)
        key = group.name
        pick = group.selectable
        rows: list[ServerRow] = []
        if auto is not None and not region and query in auto.name.casefold():
            rows.append(
                ServerRow(
                    f"auto\x1f{key}",
                    "auto",
                    key,
                    "",
                    auto.name,
                    self._auto_detail(auto),
                    "",
                    "none",
                    group.now == auto.name,
                    nested=nested,
                    selectable=pick,
                )
            )
        regions = self._by_region(members)
        first = next(iter(regions), "")
        for code, nodes in regions.items():
            if region and code != region:
                continue
            shown = [p for p in nodes if query in p.name.casefold()]
            if not shown:
                continue
            holds_current = any(p.name == group.now for p in nodes)
            default = holds_current or code == first or bool(region or query)
            expanded = self._opened.get((key, code), default) or bool(query)
            delays = [d for p in nodes if (d := p.delay(self._test()))]
            best = fmt.latency(min(delays)) if delays else ("", "none")
            rows.append(
                ServerRow(
                    f"region\x1f{key}\x1f{code}",
                    "region",
                    key,
                    code,
                    region_name(code),
                    self.tr("%n 个节点", "", len(nodes)),
                    *best,
                    holds_current,
                    expanded,
                    nested,
                )
            )
            if expanded:
                rows += [
                    ServerRow(
                        f"node\x1f{key}\x1f{proxy.name}",
                        "node",
                        key,
                        code,
                        proxy.name,
                        PROTOCOLS.get(proxy.type, proxy.type),
                        *self._latency(proxy),
                        proxy.name == group.now,
                        nested=nested,
                        selectable=pick,
                    )
                    for proxy in shown
                ]
        if not region:
            for proxy in members:
                if self._is_node(proxy) or query not in proxy.name.casefold():
                    continue
                used = resolve(self._groups, proxy.name) if proxy.type in GROUP_TYPES else None
                rows.append(
                    ServerRow(
                        f"other\x1f{key}\x1f{proxy.name}",
                        "other",
                        key,
                        "",
                        proxy.name,
                        used.name if used else "",
                        *self._latency(proxy),
                        proxy.name == group.now,
                        nested=nested,
                        selectable=pick,
                    )
                )
        return rows

    def _auto_detail(self, auto: Proxy) -> str:
        """What an automatic member picks: 延迟最低 · 当前 东京 03."""
        chosen = next((g.now for g in self._groups if g.name == auto.name), "")
        kind = {"Fallback": self.tr("故障转移"), "LoadBalance": self.tr("负载均衡")}.get(
            auto.type, self.tr("延迟最低")
        )
        return self.tr("{kind} · 当前 {node}").format(kind=kind, node=chosen) if chosen else kind

    @Property(QObject, constant=True)
    def servers(self) -> KeyedListModel:
        """The server panel's rows, as ServerRow items."""
        return self._server_model

    @Property(str, notify=changed)
    def serverQuery(self) -> str:
        return self._query

    @Slot(str)
    def setServerQuery(self, query: str) -> None:
        if query != self._query:
            self._query = query
            self.changed.emit()

    @Property(str, notify=changed)
    def regionFilter(self) -> str:
        """The region chip chosen; "" for 全部."""
        return self._filter()

    @Slot(str)
    def setRegionFilter(self, code: str) -> None:
        if code != self._region_filter:
            self._region_filter = code
            self.changed.emit()

    @Property("QVariantList", notify=changed)  # pyright: ignore[reportArgumentType]
    def regionChips(self) -> list[dict[str, str]]:
        """全部, then the regions the panel's groups have nodes in, in the table's order."""
        chips = [{"value": "", "label": self.tr("全部")}]
        regions = self._by_region(self._nodes_of(self._panel_groups()))
        return chips + [{"value": code, "label": region_name(code)} for code in regions]

    @Slot(str)
    def toggleGroup(self, name: str) -> None:
        """Open or close a group; while a search lists the groups with matches, they stay
        open."""
        if self._query or self._filter():
            return
        main = main_group(self._groups)
        shown = self._open_groups.get(name, main is not None and main.name == name)
        self._open_groups[name] = not shown
        self.changed.emit()

    @Slot(str, str)
    def toggleRegion(self, group: str, code: str) -> None:
        row_id = f"region\x1f{group}\x1f{code}"
        row = next((r for r in self._servers() if r.id == row_id), None)
        self._opened[(group, code)] = not (row.expanded if row else False)
        self.changed.emit()

    @Slot(str, str)
    def selectNode(self, group_name: str, name: str) -> None:
        """Choose ``name`` in the group ``group_name``; groups the core picks within ignore it."""
        group = next((g for g in self._groups if g.name == group_name), None)
        if group is None or not group.selectable or name == group.now:
            return
        self._runner.submit(self._host.select_proxy(group.name, name), self._selected, self._failed)

    @Slot(str, bool)
    def setAuto(self, group_name: str, on: bool) -> None:
        """Pick the group's automatic member, or, turning it off, the node it picked last."""
        group = next((g for g in self._groups if g.name == group_name), None)
        if group is None:
            return
        members, auto = self._split(group)
        if auto is None:
            return
        if on:
            self.selectNode(group.name, auto.name)
            return
        chosen = next((g.now for g in self._groups if g.name == auto.name), "")
        nodes = [p.name for p in members if self._is_node(p)]
        target = chosen if chosen in nodes else (nodes[0] if nodes else "")
        if target:
            self.selectNode(group.name, target)

    @Slot()
    def testPanel(self) -> None:
        """全部测速: every group the panel lists, the policy groups in 智能, GLOBAL in 全局."""
        names = [g.name for g in self._panel_groups()]
        if not names or self._testing:
            return
        self._testing = True
        self.changed.emit()
        test = self._test()

        async def check() -> None:
            await asyncio.gather(*(self._host.health_check(name, test) for name in names))

        self._runner.submit(check(), self._tested, self._failed)

    @Property("QVariantList", notify=changed)  # pyright: ignore[reportArgumentType]
    def mapPlaces(self) -> list[dict[str, object]]:
        """The regions the groups have nodes in, where the map marks them."""
        return [
            {
                "code": code,
                "label": self.tr("{region} · %n 个节点", "", len(nodes)).format(
                    region=region_name(code)
                ),
                "lon": PLACES[code][0],
                "lat": PLACES[code][1],
            }
            for code, nodes in self._by_region(self._nodes_of(self._groups)).items()
            if code in PLACES
        ]

    @Property("QVariantList", notify=changed)  # pyright: ignore[reportArgumentType]
    def mapSpots(self) -> list[dict[str, object]]:
        """The other regions the app knows, faint on the map."""
        taken = self._by_region(self._nodes_of(self._groups))
        return [
            {"code": code, "label": region_name(code), "lon": lon, "lat": lat}
            for code, (lon, lat) in PLACES.items()
            if code not in taken
        ]

    @Property(str, notify=changed)
    def panelSummary(self) -> str:
        """Under the subscription's name: 5 个策略组 · 38 个节点 · 2 分钟前测速 in 智能, GLOBAL
        and its nodes in 全局, the nodes in 直连."""
        if not self._groups:
            return self._error
        groups = self._panel_groups()
        if self._mode == "rule":
            parts = [self.tr("%n 个策略组", "", len(groups))]
        elif self._mode == "global":
            parts = [GLOBAL]
        else:
            parts, groups = [], [g for g in self._groups if g.name != GLOBAL]
        parts.append(self.tr("%n 个节点", "", len(self._nodes_of(groups))))
        if self._tested_at is not None:
            parts.append(self.tr("{ago}测速").format(ago=fmt.ago(self._tested_at, self._clock())))
        return " · ".join(parts)
