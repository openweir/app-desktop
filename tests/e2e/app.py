"""The window under test on the development service, the local network it reaches through
the mixed port, and the profiles the tests import."""

from __future__ import annotations

import asyncio
import http.client
import io
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QUrl
from PySide6.QtQuick import QQuickWindow
from pytestqt.exceptions import TimeoutError as WaitTimedOut
from pytestqt.qtbot import QtBot

from openweir.viewmodels.common.async_runner import AsyncRunner
from openweir.viewmodels.composition import ViewModels
from scripts.dev import DevService
from tests.e2e.servers import ProxyNode, WebServer

WAIT_MS = 15_000
# A directory to save screenshots of the window in, as the tests reach each page.
SCREENSHOTS_ENV = "OPENWEIR_E2E_SCREENSHOTS"
WINDOW_SIZE = (1280, 800)


@dataclass(frozen=True)
class Network:
    proxied: WebServer  # the profile's rules send it through 节点选择
    direct: WebServer  # left to MATCH,DIRECT
    node_a: ProxyNode
    node_b: ProxyNode


def nodes_profile(network: Network) -> str:
    """Two nodes in a selector. It also asks for what the development service must refuse
    or clear: a TUN, LAN access, a redirect port and an external controller."""
    return f"""\
mixed-port: 9347
allow-lan: true
bind-address: "*"
redir-port: 7892
external-controller: 127.0.0.1:19090
external-controller-unix: controller.sock
secret: e2e
tun:
  enable: true
  stack: system
  auto-route: true
  auto-detect-interface: true
mode: rule
log-level: info
proxies:
  - {{name: node-a, type: http, server: 127.0.0.1, port: {network.node_a.port}}}
  - {{name: node-b, type: http, server: 127.0.0.1, port: {network.node_b.port}}}
proxy-groups:
  - name: 节点选择
    type: select
    proxies: [node-a, node-b, DIRECT]
    url: {network.proxied.url("/generate_204")}
rules:
  - DST-PORT,{network.proxied.port},节点选择
  - MATCH,DIRECT
"""


# Only DIRECT: no proxies, no groups. The same requests as nodes_profile.
DIRECT_PROFILE = """\
mixed-port: 9347
allow-lan: true
external-controller: 127.0.0.1:19090
tun:
  enable: true
rules:
  - MATCH,DIRECT
"""


class Stream:
    """A slow HTTP body through the mixed port, read on its own thread.

    Completion follows HTTP framing rather than a proxy's TCP keep-alive lifetime.
    ``received`` counts body bytes, and a truncated Content-Length is an error.
    """

    def __init__(self, mixed_port: int, url: str) -> None:
        self.received = 0
        self.error = ""
        self.done = threading.Event()
        self.started = time.monotonic()
        self._socket = socket.create_connection(("127.0.0.1", mixed_port), timeout=10)
        authority = url.split("/")[2]
        request = f"GET {url} HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n\r\n"
        self._socket.sendall(request.encode())
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        try:
            with http.client.HTTPResponse(self._socket) as response:
                response.begin()
                if response.status != 200:
                    raise http.client.HTTPException(f"HTTP {response.status}")
                expected = response.length
                # read1 reports each available chunk instead of waiting for a 64 KiB
                # read to fill, so tests observe an active download before reloading.
                while data := response.read1(65536):
                    self.received += len(data)
                if expected is not None and self.received != expected:
                    raise http.client.IncompleteRead(b"", expected - self.received)
        except (OSError, http.client.HTTPException) as error:
            self.error = str(error)
        finally:
            self.done.set()
            self._socket.close()


class StallWatch:
    """Notices the GUI thread taking a second or more to run what the asyncio thread hands it,
    and what Python was running on it meanwhile, sampled each second. The pings go the way
    the results of the ViewModels' work do (AsyncRunner)."""

    STALL_S = 1.0

    def __init__(self, runner: AsyncRunner) -> None:
        self.stalls: list[str] = []
        self._runner = runner
        self._sent: float | None = None  # the ping on its way
        self._samples: list[str] = []
        self._main = threading.get_ident()
        self._stop = threading.Event()
        threading.Thread(target=self._watch, name="stall-watch", daemon=True).start()

    def _answered(self, sent: float) -> None:
        away = time.monotonic() - sent
        if away > self.STALL_S:
            self.stalls.append(
                f"--- the GUI thread answered after {away:.1f} s, at "
                f"{time.strftime('%H:%M:%S')}\n" + "".join(self._samples)
            )
        self._samples = []
        self._sent = None

    def _watch(self) -> None:
        sampled = 0.0
        # The runner is shut down before the ViewModels go, which a test may do without stop().
        while not self._stop.wait(0.2) and not self._runner._stopping:
            sent = self._sent
            if sent is None:
                self._sent = time.monotonic()
                self._runner._deliver.emit(partial(self._answered, self._sent))
                continue
            away = time.monotonic() - sent
            if away > self.STALL_S and away - sampled >= 1.0 and len(self._samples) < 8:
                frame = sys._current_frames().get(self._main)
                stack = "".join(traceback.format_stack(frame)[-14:]) if frame else ""
                self._samples.append(f"after {away:.1f} s:\n{stack}")
                sampled = away
            elif away <= self.STALL_S:
                sampled = 0.0

    def report(self) -> str:
        waiting = self._sent
        now = [] if waiting is None else [f"--- a ping waiting {time.monotonic() - waiting:.1f} s"]
        return "\n".join([*self.stalls, *now, *self._samples]) or "no stalls of the GUI thread"

    def stop(self) -> None:
        self._stop.set()


class App:
    def __init__(
        self,
        qtbot: QtBot,
        view_models: ViewModels,
        window: QQuickWindow,
        warnings: list[str],
        service: DevService,
        network: Network,
        data: Path,
    ) -> None:
        self.qtbot = qtbot
        self.view_models = view_models
        self.window = window
        self.warnings = warnings
        self.service = service
        self.network = network
        self.data = data
        self.stalls = StallWatch(view_models.runner)

    # -- waiting and reading -----------------------------------------------------------------
    def until(self, test: Callable[[], object], timeout: int = WAIT_MS) -> None:
        try:
            self.qtbot.waitUntil(lambda: bool(test()), timeout=timeout)
        except WaitTimedOut:
            print(self._where_everything_is(), file=sys.stderr)
            print(self.stalls.report(), file=sys.stderr)
            raise

    def _where_everything_is(self) -> str:
        """Each thread's stack and the coroutines still running, for a wait that gave up: they
        tell a blocked asyncio thread from work that never came back."""
        names = {thread.ident: thread.name for thread in threading.enumerate()}
        parts = [
            f"--- thread {names.get(ident, ident)}\n" + "".join(traceback.format_stack(frame))
            for ident, frame in sys._current_frames().items()
        ]
        try:
            tasks = list(asyncio.all_tasks(self.view_models.runner.loop))
        except RuntimeError:  # the set changed while it was read
            tasks = []
        for task in tasks:
            stack = io.StringIO()
            task.print_stack(file=stack)
            parts.append(f"--- {stack.getvalue()}")
        return "\n".join(parts)

    @staticmethod
    def prop(view_model: QObject, name: str) -> Any:
        return view_model.property(name)

    def rows(self, view_model: QObject) -> list[Any]:
        return self.prop(view_model, "model").rows

    def rows_of(self, view_model: QObject, name: str) -> list[Any]:
        """The rows of another list model property, such as the routing page's rules."""
        return list(self.prop(view_model, name).rows)

    def panel(self, group: str, kinds: tuple[str, ...] = ("node",)) -> list[Any]:
        """The home's server panel: the rows of ``group``'s members of these kinds."""
        rows = self.rows_of(self.view_models.proxies, "servers")
        return [r for r in rows if r.group == group and r.kind in kinds]

    def panel_groups(self) -> list[str]:
        """The groups the server panel lists."""
        rows = self.rows_of(self.view_models.proxies, "servers")
        return [r.label for r in rows if r.kind == "group"]

    @property
    def mixed_port(self) -> int:
        return self.view_models.settings_store.current.mixed_port

    # -- profiles ----------------------------------------------------------------------------
    def write(self, name: str, text: str) -> Path:
        path = self.data.parent / name
        path.write_text(text, encoding="utf-8")
        return path

    def import_file(self, path: Path) -> None:
        profiles = self.view_models.profiles
        count = len(self.rows(profiles))
        profiles.importFile(QUrl.fromLocalFile(str(path)).toString())
        self.until(lambda: not self.prop(profiles, "importing"))
        assert not self.prop(profiles, "hasError"), self.prop(profiles, "summary")
        assert len(self.rows(profiles)) == count + 1

    def import_url(self, url: str, name: str = "") -> None:
        profiles = self.view_models.profiles
        count = len(self.rows(profiles))
        profiles.importUrl(url, name, True)
        self.until(lambda: not self.prop(profiles, "importing"))
        assert self.prop(profiles, "importError") == ""
        assert len(self.rows(profiles)) == count + 1

    def profile_id(self, name: str) -> str:
        return next(r.id for r in self.rows(self.view_models.profiles) if r.name == name)

    # -- tunnel ------------------------------------------------------------------------------
    def connect(self) -> None:
        """Turn the overview's connection switch on (D26)."""
        overview = self.view_models.overview
        # The title can say stopped before the stop is done; the switch ignores presses
        # until then.
        self.until(
            lambda: (
                self.prop(overview, "statusTitle") in ("未连接", "连接失败")
                and not self.prop(overview, "busy")
            )
        )
        overview.setConnected(True)
        self.until(
            lambda: (
                (self.prop(overview, "connected") and not self.prop(overview, "busy"))
                or self.prop(overview, "connectionFailed")
            )
        )
        assert self.prop(overview, "connected"), self.prop(overview, "connectionDetail")

    def curl(self, url: str) -> str:
        """The body fetched through the mixed port, or curl's error. Through it for every
        host: curl would otherwise go straight to the hosts a developer's NO_PROXY names,
        which often include 127.0.0.1 and localhost."""
        proxy = f"http://127.0.0.1:{self.mixed_port}"
        done = subprocess.run(
            ["curl", "-sS", "--max-time", "5", "--noproxy", "", "-x", proxy, url],
            capture_output=True,
            text=True,
            check=False,
        )
        return (done.stdout or done.stderr).strip()

    def screenshot(self, name: str) -> None:
        directory = os.environ.get(SCREENSHOTS_ENV)
        if not directory:
            return
        self.window.resize(*WINDOW_SIZE)
        self.qtbot.wait(300)  # page transitions and the next poll
        path = Path(directory) / f"{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        assert self.window.grabWindow().save(str(path))

    def describe(self, stream: Stream, server: WebServer) -> str:
        """How far a download got, for the message of a failed wait: a stall only CI has
        shown is diagnosed from this alone."""
        log = self.service.log.read_text(errors="replace").splitlines()[-40:]
        network = self.network
        return (
            f"received {stream.received} B in {time.monotonic() - stream.started:.1f} s, "
            f"the server sent {server.slow_sent} B, error {stream.error!r}; "
            f"node-a tunnels {network.node_a.targets}, node-b tunnels {network.node_b.targets}\n"
            "service log:\n" + "\n".join(log)
        )

    def stream(self, seconds: float) -> Stream:
        return Stream(self.mixed_port, self.network.proxied.url(f"/slow?seconds={seconds}"))

    def stream_url(self, url: str) -> Stream:
        return Stream(self.mixed_port, url)
