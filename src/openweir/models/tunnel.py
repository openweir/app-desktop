"""Polls the host and keeps what the overview shows: the status and the traffic history."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from openweir.host.base import HostStatus, ProxyGroup, TrafficSample, TunnelHost

HISTORY_LENGTH = 40


@dataclass(frozen=True)
class TunnelSnapshot:
    status: HostStatus
    latest: TrafficSample | None
    down_history: tuple[int, ...]  # bytes per second, oldest first
    up_history: tuple[int, ...]
    groups: tuple[ProxyGroup, ...] | None  # None when this refresh skipped the groups


class TunnelSession:
    def __init__(self, host: TunnelHost) -> None:
        self._host = host
        self._down: deque[int] = deque([0] * HISTORY_LENGTH, maxlen=HISTORY_LENGTH)
        self._up: deque[int] = deque([0] * HISTORY_LENGTH, maxlen=HISTORY_LENGTH)
        self._latest: TrafficSample | None = None

    async def refresh(
        self, *, include_groups: bool = False, include_traffic: bool = True
    ) -> TunnelSnapshot:
        """Read the status, and while the tunnel runs its traffic too, unless
        ``include_traffic`` is False, as while the window hides. Then the history starts over;
        once traffic is read again, the samples the subscription kept while it was not
        fill in the last seconds."""
        status = await self._host.get_status()
        if not include_traffic:
            self._down.extend([0] * HISTORY_LENGTH)
            self._up.extend([0] * HISTORY_LENGTH)
            self._latest = None
        elif status.state == "running":
            for sample in await self._host.poll_traffic():
                self._down.append(sample.down_bytes_per_second)
                self._up.append(sample.up_bytes_per_second)
                self._latest = sample
        else:
            self._down.append(0)
            self._up.append(0)
            self._latest = None
        groups = tuple(await self._host.list_groups()) if include_groups else None
        return TunnelSnapshot(
            status=status,
            latest=self._latest,
            down_history=tuple(self._down),
            up_history=tuple(self._up),
            groups=groups,
        )
