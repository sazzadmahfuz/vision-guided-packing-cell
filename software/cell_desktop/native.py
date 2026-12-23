"""What is asked of Windows directly, without the window library: message boxes, the screen's work area, whether
the WebView2 runtime is installed, the taskbar identity. Standard library only (ctypes, winreg).
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass

from .version import APP_NAME

PREFERRED_SIZE_PX = (1440, 900)  # at 100 % scale; the window library multiplies by the screen's scale
MIN_SIZE_PX = (1100, 700)
BACKGROUND = "#0b0e14"
APP_USER_MODEL_ID = "CrossPoint.Console"  # the same text is on the shortcuts (installer/crosspoint.iss)
ICONS = {"info": 0x40, "warning": 0x30, "error": 0x10}
MB_TASKMODAL, MB_SETFOREGROUND, MB_TOPMOST = 0x2000, 0x10000, 0x40000
SPI_GETWORKAREA = 0x0030
WEBVIEW2_CLIENT_KEYS = ("{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",)  # Microsoft Edge WebView2 Runtime
WEBVIEW2_MISSING_TEXT = (
    "The Microsoft Edge WebView2 Runtime is not installed on this PC; the CrossPoint window needs it.\n\n"
    "Install the 'Evergreen' runtime from https://developer.microsoft.com/microsoft-edge/webview2/ "
    "and start CrossPoint again.")


@dataclass(frozen=True)
class WindowPlan:
    width_px: int
    height_px: int
    maximized: bool


def window_plan(work_width_px: int, work_height_px: int, preferred: tuple[int, int] = PREFERRED_SIZE_PX,
                minimum: tuple[int, int] = MIN_SIZE_PX) -> WindowPlan:
    """The preferred size when the screen's work area holds it. On a smaller screen the window starts maximised,
    and its size for when it is restored is what fits, never under the minimum."""
    if work_width_px >= preferred[0] and work_height_px >= preferred[1]:
        return WindowPlan(preferred[0], preferred[1], False)
    return WindowPlan(max(minimum[0], min(preferred[0], work_width_px)),
                      max(minimum[1], min(preferred[1], work_height_px)), True)


def work_area_px() -> tuple[int, int]:
    """The main screen without the taskbar, in pixels at 100 % scale (the unit of the window sizes above)."""
    if sys.platform != "win32":
        return PREFERRED_SIZE_PX
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        rect = wintypes.RECT()
        if not user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return PREFERRED_SIZE_PX
        width_px, height_px = rect.right - rect.left, rect.bottom - rect.top
        if user32.IsProcessDPIAware():  # then Windows answered in real pixels
            scale = ctypes.WinDLL("shcore").GetScaleFactorForDevice(0) / 100.0
            if scale > 0:
                width_px, height_px = int(width_px / scale), int(height_px / scale)
        return width_px, height_px
    except (OSError, AttributeError):
        return PREFERRED_SIZE_PX


def message_box(text: str, kind: str = "info", title: str = APP_NAME, owner_hwnd: int = 0) -> None:
    """A native message with one OK button; returns when it is closed. Always also printed (the log file)."""
    print(f"[{APP_NAME}] message ({kind}): {text}", flush=True)
    if sys.platform != "win32":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    flags = ICONS.get(kind, ICONS["info"]) | MB_SETFOREGROUND | (0 if owner_hwnd else MB_TASKMODAL | MB_TOPMOST)
    user32.MessageBoxW(owner_hwnd or None, text, title, flags)


def set_app_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """One taskbar button for the program, whichever way it was started."""
    if sys.platform != "win32":
        return
    try:
        ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))
    except (OSError, AttributeError):
        pass


def webview2_version() -> str:
    """The installed WebView2 runtime's version, '' when none is found (the places Microsoft documents)."""
    if sys.platform != "win32":
        return ""
    import winreg

    places = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
              (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients")]
    for hive, base in places:
        for client in WEBVIEW2_CLIENT_KEYS:
            try:
                with winreg.OpenKey(hive, rf"{base}\{client}") as key:
                    version = str(winreg.QueryValueEx(key, "pv")[0])
            except OSError:
                continue
            if version and version != "0.0.0.0":
                return version
    return ""
