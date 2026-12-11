import ctypes
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QGuiApplication
from pytestqt.qtbot import QtBot

from openweir.desktop import transparency as system_transparency
from openweir.desktop.transparency import reduced_transparency
from openweir.models.settings import DatabaseSettingsStore
from openweir.models.store import ProfileStore
from openweir.viewmodels.appearance import APPEARANCE_ENV, Appearance, resolve_mode
from openweir.viewmodels.composition import compose
from tests.support.appearance import SystemColorScheme, SystemTransparency
from tests.support.simulated import SimulatedFetcher, SimulatedHost

LIGHT, DARK = Qt.ColorScheme.Light, Qt.ColorScheme.Dark


@pytest.mark.parametrize(
    ("preference", "environ", "mode"),
    [
        ("", {}, "system"),
        ("dark", {}, "dark"),
        ("", {APPEARANCE_ENV: "light"}, "light"),
        ("dark", {APPEARANCE_ENV: "light"}, "dark"),
        (" Dark ", {}, "dark"),
        ("sepia", {APPEARANCE_ENV: "dim"}, "system"),
    ],
)
def test_mode_comes_from_the_preference_then_the_environment(
    preference: str, environ: dict[str, str], mode: str
) -> None:
    assert resolve_mode(preference, environ) == mode


def test_system_mode_follows_the_system_while_running(qapp: QCoreApplication, qtbot: QtBot) -> None:
    system = SystemColorScheme(LIGHT)
    appearance = Appearance(hints=system)
    assert (appearance.property("mode"), appearance.property("dark")) == ("system", False)
    assert system.requested is None

    with qtbot.waitSignal(appearance.darkChanged):
        system.switch(DARK)
    assert appearance.property("dark")
    with qtbot.waitSignal(appearance.darkChanged):
        system.switch(LIGHT)
    assert not appearance.property("dark")


@pytest.mark.parametrize(("mode", "scheme"), [("light", LIGHT), ("dark", DARK)])
def test_a_fixed_mode_ignores_the_system(
    qapp: QCoreApplication, qtbot: QtBot, mode: str, scheme: Qt.ColorScheme
) -> None:
    system = SystemColorScheme(DARK if scheme == LIGHT else LIGHT)
    appearance = Appearance(mode, hints=system)
    assert appearance.property("dark") == (mode == "dark")
    assert system.requested == scheme  # the native frame follows the fixed mode
    with qtbot.assertNotEmitted(appearance.darkChanged):
        system.switch(LIGHT)
        system.switch(DARK)


def test_switching_modes_at_runtime(qapp: QCoreApplication, qtbot: QtBot) -> None:
    system = SystemColorScheme(DARK)
    appearance = Appearance("light", hints=system)
    assert not appearance.property("dark")

    with qtbot.waitSignals([appearance.modeChanged, appearance.darkChanged]):
        appearance.setMode("system")
    assert (appearance.property("mode"), appearance.property("dark")) == ("system", True)
    assert system.requested is None

    with qtbot.waitSignal(appearance.modeChanged), qtbot.assertNotEmitted(appearance.darkChanged):
        appearance.setMode("dark")
    with qtbot.assertNotEmitted(appearance.modeChanged):
        appearance.setMode("dark")


def test_unknown_modes_are_rejected(qapp: QCoreApplication) -> None:
    with pytest.raises(ValueError, match="sepia"):
        Appearance("sepia", hints=SystemColorScheme())
    appearance = Appearance(hints=SystemColorScheme())
    with pytest.raises(ValueError, match="auto"):
        appearance.setMode("auto")
    assert appearance.property("mode") == "system"


def test_the_stored_appearance_drives_the_theme(qapp: QCoreApplication, tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    settings = DatabaseSettingsStore(store.database)
    settings.update(appearance="dark")
    view_models = compose(SimulatedHost(), store, SimulatedFetcher(), settings=settings)
    appearance = view_models.appearance
    assert appearance.property("mode") == "dark"  # the stored choice at startup
    view_models.settings.setAppearance("light")  # the settings page
    assert appearance.property("mode") == "light"
    settings.update(appearance="system")  # any other writer, such as a restored backup
    assert appearance.property("mode") == "system"
    view_models.retranslate()  # every ViewModel re-reads its text, the new pages included


def test_reduced_transparency_is_read_again_as_openweir_becomes_active(
    qapp: QCoreApplication, qtbot: QtBot
) -> None:
    """The system tells of no change: the user turns the setting on in the system's settings,
    then comes back to OpenWeir."""
    transparency = SystemTransparency()
    appearance = Appearance(hints=SystemColorScheme(), transparency=transparency)
    assert not appearance.property("reducedTransparency")
    transparency.reduced = True
    assert not appearance.property("reducedTransparency")
    with qtbot.waitSignal(appearance.reducedTransparencyChanged):
        transparency.switch(True)
    assert appearance.property("reducedTransparency")
    with qtbot.assertNotEmitted(appearance.reducedTransparencyChanged):
        transparency.switch(True)
    with qtbot.waitSignal(appearance.reducedTransparencyChanged):
        transparency.switch(False)
    assert not appearance.property("reducedTransparency")


def test_the_offscreen_platform_reads_no_transparency_setting(qapp: QCoreApplication) -> None:
    assert QGuiApplication.platformName() == "offscreen"
    assert reduced_transparency() is False


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's own setting")
def test_macos_reads_reduce_transparency_as_its_settings_store_it(qapp: QCoreApplication) -> None:
    """NSWorkspace answers once AppKit is loaded, as Qt's cocoa platform loads it."""
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    stored = subprocess.run(
        ["defaults", "read", "com.apple.universalaccess", "reduceTransparency"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert system_transparency._mac() is (stored.stdout.strip() == "1")
