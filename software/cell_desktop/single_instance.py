"""One CrossPoint per Windows session: a named mutex. The installer waits on the same name (crosspoint.iss, AppMutex),
so it never replaces the files of a running console. Standard library only (ctypes).
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from .version import APP_NAME

MUTEX_NAME = "CrossPoint_SingleInstance_Mutex"  # the same text is in installer/crosspoint.iss
ALREADY_RUNNING_TEXT = f"{APP_NAME} is already running.\n\nIts window was brought to the front."
ALREADY_RUNNING_NO_WINDOW_TEXT = (f"{APP_NAME} is already running, but its window was not found.\n\n"
                                  "It may still be starting or closing: try again in a moment.")
ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9
WINDOW_CLASS_PREFIX = "WindowsForms"  # the class of a pywebview window on Windows


class InstanceLock:
    """Holds the mutex until release() or the end of the process."""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self._handle: int | None = None

    def acquire(self) -> bool:
        """True: this is the only instance. False: another one holds the name."""
        if sys.platform != "win32":
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
        if handle and already:
            _close_handle(handle)
            return False
        self._handle = handle or None
        return True  # also when Windows gave no mutex at all: that must not keep the console from starting

    def release(self) -> None:
        if self._handle:
            _close_handle(self._handle)
            self._handle = None


def _close_handle(handle: int) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle(handle)


def find_window(title: str = APP_NAME, class_prefix: str = WINDOW_CLASS_PREFIX) -> int:
    """The handle of the first visible top-level window with exactly this title and a class that starts with
    class_prefix; 0 when there is none."""
    if sys.platform != "win32":
        return 0
    user32 = ctypes.WinDLL("user32", use_last_error=True)  # an own object: its argtypes touch no other library
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)

    def visit(hwnd: int, _: int) -> bool:
        text, class_name = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, text, 256)
        user32.GetClassNameW(hwnd, class_name, 256)
        if text.value == title and class_name.value.startswith(class_prefix) and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows.argtypes = (callback_type, wintypes.LPARAM)
    user32.EnumWindows(callback_type(visit), 0)
    return found[0] if found else 0


def bring_to_front(title: str = APP_NAME) -> bool:
    """Show the first instance's window. True when a window was found (Windows may still only flash its
    taskbar button instead of raising it)."""
    hwnd = find_window(title)
    if not hwnd:
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsIconic.argtypes = user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    return True
