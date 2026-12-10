"""Proxy group helpers shared by the overview and the server panel."""

from __future__ import annotations

from openweir.host.base import Proxy, ProxyGroup

_MAX_NESTING = 8


def main_group(groups: list[ProxyGroup]) -> ProxyGroup | None:
    """The first user-selectable group, which is what "the current node" refers to."""
    return next((g for g in groups if g.selectable and g.name != "GLOBAL"), None)


def resolve(groups: list[ProxyGroup], name: str) -> Proxy | None:
    """Follow ``now`` through nested groups down to the proxy that carries traffic."""
    by_name = {g.name: g for g in groups}
    for _ in range(_MAX_NESTING):
        group = by_name.get(name)
        if group is None:
            return None
        name = group.now
        if name not in by_name:
            return next((p for p in group.proxies if p.name == name), None)
    return None
