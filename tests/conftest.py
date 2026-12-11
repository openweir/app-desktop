import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QAccessible
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from pytestqt.qtbot import QtBot

from openweir.app import load_ui
from openweir.desktop import collector
from openweir.host.base import TAKEOVER_SETTINGS
from openweir.models import credentials
from openweir.models.store import ProfileStore
from openweir.viewmodels.appearance import Appearance
from openweir.viewmodels.composition import compose
from tests.support.appearance import SystemColorScheme, SystemTransparency
from tests.support.credentials import MemoryKeyring, refuse_system_keyring
from tests.support.i18n import ui_language
from tests.support.releases import offline_updater
from tests.support.simulated import (
    SimulatedFetcher,
    SimulatedHost,
    seed_long_plan,
    seed_profiles,
)
from tests.support.window import Loaded

# The end-to-end tests talk to the development service over a Unix socket.
collect_ignore = ["e2e"] if sys.platform == "win32" else []

# Qt renders headless in tests; set before PySide6 creates the application.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Between tests too; the keyring fixture puts one in memory for each test.
credentials.system_keyring = refuse_system_keyring


@pytest.fixture(scope="session", autouse=True)
def collect_on_the_gui_thread(qapp: QCoreApplication) -> None:
    """As the app does (desktop/collector.py): each test leaves its view models to the
    collector, and the runners' threads keep allocating."""
    collector.install(qapp)


@pytest.fixture(autouse=True)
def keyring(monkeypatch: pytest.MonkeyPatch) -> MemoryKeyring:
    """The system's credential store, in memory: no test reads or writes the real one."""
    memory = MemoryKeyring()
    monkeypatch.setattr(credentials, "system_keyring", lambda: memory)
    return memory


@pytest.fixture
def english(qapp: QCoreApplication) -> Iterator[None]:
    """Show the UI in English; tests otherwise see the Chinese source strings."""
    with ui_language("en"):
        yield


@pytest.fixture
def system() -> SystemColorScheme:
    """The system's appearance, light unless a test switches it."""
    return SystemColorScheme()


@pytest.fixture
def transparency() -> SystemTransparency:
    """The system's reduce-transparency setting, off unless a test switches it."""
    return SystemTransparency()


@pytest.fixture
def appearance(
    request: pytest.FixtureRequest, system: SystemColorScheme, transparency: SystemTransparency
) -> Appearance:
    """Following the system, or the mode given by indirect parametrization."""
    return Appearance(getattr(request, "param", "system"), hints=system, transparency=transparency)


@pytest.fixture
def takeover(request: pytest.FixtureRequest) -> str:
    """What connecting takes over on the host (TunnelHost.takeover): the Windows service's
    switches, or what indirect parametrization says. Request it before ``loaded``."""
    return getattr(request, "param", TAKEOVER_SETTINGS)


@pytest.fixture
def long_names() -> bool:
    """Whether the window names everything at length (scripts/preview.py --long-names); a
    module overrides this fixture to say so."""
    return False


@pytest.fixture
def loaded(
    request: pytest.FixtureRequest,
    qtbot: QtBot,
    tmp_path: Path,
    appearance: Appearance,
    takeover: str,
    long_names: bool,
) -> Iterator[Loaded]:
    """The main window in Chinese, or in the language given by indirect parametrization."""
    store = ProfileStore(tmp_path)
    seed_profiles(store, time.time(), long_names=long_names)
    if long_names:
        seed_long_plan(store)
    with ui_language(getattr(request, "param", "zh")):
        view_models = compose(
            SimulatedHost(takeover=takeover, long_names=long_names),
            store,
            SimulatedFetcher(),
            appearance=appearance,
            updater=offline_updater(tmp_path),
        )
        engine = QQmlApplicationEngine()
        warnings: list[str] = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        try:
            assert load_ui(engine, view_models)
            (window,) = engine.rootObjects()
            assert isinstance(window, QQuickWindow)
            view_models.start()
            yield Loaded(view_models, engine, window, warnings)
        finally:
            view_models.shutdown()
            for root in engine.rootObjects():
                root.deleteLater()
            del engine


@pytest.fixture(autouse=True)
def isolate_crash_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    """UI tests use fixture reports, never real OS reports or the installed service's home."""
    from openweir import crashes

    monkeypatch.setattr(crashes, "default_sources", lambda directory: [(directory, "ui")])


@pytest.fixture
def screen_reader(qapp: QCoreApplication) -> Iterator[None]:
    """Accessibility on, as when a screen reader runs: Qt Quick Controls fill in their roles
    and names only then. Request it before ``loaded``."""
    QAccessible.setActive(True)
    try:
        yield
    finally:
        QAccessible.setActive(False)


# How much of a failure's report an annotation keeps: the end, where the assertion is.
ANNOTATION_TAIL = 3000


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """On GitHub Actions each failure also becomes an error annotation, which the run's page
    shows to anyone, without the logs that need a signed-in account."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for report in [
        *terminalreporter.stats.get("failed", []),
        *terminalreporter.stats.get("error", []),
    ]:
        nodeid = str(getattr(report, "nodeid", ""))
        location = getattr(report, "location", None)
        path, line = (
            (location[0], (location[1] or 0) + 1) if location else (nodeid.split("::")[0], 1)
        )
        text = str(getattr(report, "longreprtext", ""))[-ANNOTATION_TAIL:]
        terminalreporter.write_line(
            f"::error file={_annotation_property(path)},line={line},"
            f"title={_annotation_property(nodeid)}::{_annotation_data(text)}"
        )


def _annotation_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _annotation_property(text: str) -> str:
    return _annotation_data(text).replace(":", "%3A").replace(",", "%2C")
