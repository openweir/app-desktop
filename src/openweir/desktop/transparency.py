"""Whether the system asks for less transparency (DESIGN.md "玻璃"): macOS's 降低透明度 (Reduce
transparency), or Windows' 透明效果 (Transparency effects) turned off. The glass on the home's map
is then ``surface``.

Qt has no hint for it, so it is read here: on macOS through the Objective-C runtime
(desktop/objc.py), on Windows from the registry. Linux desktops have no such setting, and other
Qt platforms, such as the tests' offscreen one, read nothing.
"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtGui import QGuiApplication

from openweir.desktop.objc import ObjC

_PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def reduced_transparency() -> bool:
    platform = QGuiApplication.platformName()
    if platform == "cocoa":
        return _mac()
    if platform == "windows":
        return _windows()
    return False


def _mac() -> bool:
    try:
        objc = ObjC()
    except OSError:
        return False
    with objc.pool():
        workspace = objc.send(ctypes.c_void_p, objc.cls(b"NSWorkspace"), b"sharedWorkspace")
        return bool(
            objc.send(ctypes.c_bool, workspace, b"accessibilityDisplayShouldReduceTransparency")
        )


def _windows() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "EnableTransparency")
    except OSError:
        return False
    return value == 0
