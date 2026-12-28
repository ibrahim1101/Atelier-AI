"""Zero-dependency Windows System Tray icon via ctypes (Shell_NotifyIconW).

Shows Atelier AI in the Windows taskbar notification tray / overflow menu:
  - Left-click / double-click: restore window immediately
  - Right-click menu: "Open Atelier AI" | "Shutdown Studio (Stop All)"
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import threading
from pathlib import Path
from typing import Callable

if os.name == 'nt':
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32

    WM_USER = 0x0400
    WM_TRAY = WM_USER + 20
    WM_COMMAND = 0x0111
    WM_CLOSE = 0x0010
    WM_DESTROY = 0x0002
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_CONTEXTMENU = 0x007B

    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x00000010
    LR_DEFAULTSIZE = 0x00000040
    IDI_APPLICATION = 32512

    TPM_BOTTOMALIGN = 0x0020
    TPM_LEFTALIGN = 0x0000
    TPM_NONOTIFY = 0x0080
    TPM_RETURNCMD = 0x0100
    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800

    CMD_OPEN = 1001
    CMD_SHUTDOWN = 1002

    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

    user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.RegisterClassW.argtypes = [ctypes.c_void_p]
    user32.RegisterClassW.restype = wt.ATOM
    user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wt.UINT
    user32.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
    ]
    user32.CreateWindowExW.restype = wt.HWND
    user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadImageW.restype = wt.HANDLE
    user32.LoadIconW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
    user32.LoadIconW.restype = wt.HICON
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wt.HMENU
    user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    user32.AppendMenuW.restype = wt.BOOL
    user32.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, ctypes.c_void_p]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [wt.HMENU]
    user32.DestroyMenu.restype = wt.BOOL
    user32.DestroyWindow.argtypes = [wt.HWND]
    user32.DestroyWindow.restype = wt.BOOL
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.SetForegroundWindow.restype = wt.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.GetCursorPos.restype = wt.BOOL
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.PostMessageW.restype = wt.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.restype = wt.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.c_void_p]
    shell32.Shell_NotifyIconW.restype = wt.BOOL
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wt.HMODULE

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ('style', wt.UINT),
            ('lpfnWndProc', WNDPROC),
            ('cbClsExtra', ctypes.c_int),
            ('cbWndExtra', ctypes.c_int),
            ('hInstance', wt.HINSTANCE),
            ('hIcon', wt.HICON),
            ('hCursor', wt.HICON),
            ('hbrBackground', wt.HBRUSH),
            ('lpszMenuName', wt.LPCWSTR),
            ('lpszClassName', wt.LPCWSTR),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ('cbSize', wt.DWORD),
            ('hWnd', wt.HWND),
            ('uID', wt.UINT),
            ('uFlags', wt.UINT),
            ('uCallbackMessage', wt.UINT),
            ('hIcon', wt.HICON),
            ('szTip', wt.WCHAR * 128),
            ('dwState', wt.DWORD),
            ('dwStateMask', wt.DWORD),
            ('szInfo', wt.WCHAR * 256),
            ('uTimeoutOrVersion', wt.UINT),
            ('szInfoTitle', wt.WCHAR * 64),
            ('dwInfoFlags', wt.DWORD),
        ]


class WindowsTrayIcon:
    def __init__(
        self,
        icon_path: Path | None,
        tooltip: str,
        on_open: Callable[[], None],
        on_shutdown: Callable[[], None],
    ) -> None:
        self.icon_path = icon_path
        self.tooltip = tooltip[:127]
        self.on_open = on_open
        self.on_shutdown = on_shutdown
        self._hwnd = None
        self._nid = None
        self._thread: threading.Thread | None = None
        self._wndproc_ref = None
        self._stopping = False

    def notify(self, text):
        current=self._nid
        if current is None:
            return False
        notice=NOTIFYICONDATAW.from_buffer_copy(current)
        notice.uFlags=16
        notice.dwInfoFlags=1
        notice.szInfoTitle="Atelier AI"
        notice.szInfo=str(text)[:110]
        return bool(ctypes.windll.shell32.Shell_NotifyIconW(1,ctypes.byref(notice)))

    def start(self) -> None:
        if os.name != 'nt' or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name='studio-win-tray', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopping = True
        if os.name == 'nt' and self._hwnd:
            try:
                user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f'IbrahimsStudioTrayWnd_{os.getpid()}'
        wm_taskbar_created = user32.RegisterWindowMessageW('TaskbarCreated')

        def _show_menu(hwnd) -> None:
            menu = user32.CreatePopupMenu()
            user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "Open Atelier AI")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_SHUTDOWN, "Shutdown Studio (Stop All)")
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(
                menu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x, pt.y, 0, hwnd, None,
            )
            user32.DestroyMenu(menu)
            if cmd == CMD_OPEN:
                self.on_open()
            elif cmd == CMD_SHUTDOWN:
                self.on_shutdown()

        def _add_icon() -> bool:
            if self._nid is None:
                return False
            return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)))

        def _wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAY:
                ev = lparam & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.on_open()
                    return 0
                if ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    _show_menu(hwnd)
                    return 0
            elif wm_taskbar_created and msg == wm_taskbar_created:
                _add_icon()
                return 0
            elif msg == WM_CLOSE:
                if self._nid is not None:
                    shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
                    self._nid = None
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, class_name, self.tooltip, 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            return
        self._hwnd = hwnd

        hicon = None
        if self.icon_path and self.icon_path.is_file():
            hicon = user32.LoadImageW(None, str(self.icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not hicon:
            hicon = user32.LoadIconW(None, ctypes.cast(IDI_APPLICATION, wt.LPCWSTR))

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = hicon
        nid.szTip = self.tooltip
        self._nid = nid
        _add_icon()

        msg = wt.MSG()
        while not self._stopping and user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._nid is not None:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            self._nid = None
