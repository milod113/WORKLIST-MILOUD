"""
winutil.py — Win32 : fenêtres non activables (ne volent pas le focus), premier plan, topmost.
Sans effet hors Windows (développement uniquement).
"""
from __future__ import annotations

import sys

from PyQt6.QtWidgets import QWidget

# ===========================================================================
# Win32 : fenêtres non activables, premier plan, topmost
# ===========================================================================
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _user32.SetWindowLongW.restype = ctypes.c_long
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
    HWND_TOPMOST = ctypes.c_void_p(-1)

    def win_set_noactivate(widget: QWidget, enabled: bool) -> None:
        hwnd = int(widget.winId())
        style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new = (style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW) if enabled else (style & ~WS_EX_NOACTIVATE)
        if new != style:
            _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new)

    def win_foreground() -> int:
        return int(_user32.GetForegroundWindow() or 0)

    def win_set_foreground(hwnd: int) -> None:
        if not hwnd or not _user32.IsWindow(hwnd):
            return
        if _user32.SetForegroundWindow(hwnd):
            return
        # Repli : attacher temporairement notre file d'entrée à celle du 1er plan
        fg = _user32.GetForegroundWindow()
        fg_thread = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
        me = _kernel32.GetCurrentThreadId()
        if fg_thread and fg_thread != me:
            _user32.AttachThreadInput(me, fg_thread, True)
            _user32.SetForegroundWindow(hwnd)
            _user32.AttachThreadInput(me, fg_thread, False)

    def win_keep_topmost(widget: QWidget) -> None:
        _user32.SetWindowPos(int(widget.winId()), HWND_TOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
else:  # autres OS : no-op (dev uniquement)
    def win_set_noactivate(widget, enabled):  # noqa: D401
        pass

    def win_foreground() -> int:
        return 0

    def win_set_foreground(hwnd) -> None:
        pass

    def win_keep_topmost(widget) -> None:
        widget.raise_()
