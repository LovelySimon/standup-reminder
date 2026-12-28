"""原生 Windows 系统托盘图标（零第三方依赖，纯 Win32 Shell_NotifyIconW）。"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from config import APP_TITLE
from logger import get_logger

log = get_logger("tray")

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32
kernel32 = ctypes.windll.kernel32

# 64 位安全别名
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HICON = ctypes.c_void_p
HCURSOR = ctypes.c_void_p
HBRUSH = ctypes.c_void_p
HMENU = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001
NIIF_USER = 0x00000004
NIIF_LARGE_ICON = 0x00000020

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_UNCHECKED = 0x00000000

TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040
IDI_APPLICATION = 32512

# 菜单项 ID
CMD_OPEN = 1001
CMD_TEST_ALERT = 1002
CMD_STAND_NOW = 1003
CMD_TOGGLE_PAUSE = 1004
CMD_RESET = 1005
CMD_AUTOSTART = 1006
CMD_OPEN_LOGS = 1008
CMD_CHECK_UPDATE = 1009
CMD_TOGGLE_READING = 1010
CMD_EXIT = 1007


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", HINSTANCE),
        ("hIcon", HICON),
        ("hCursor", HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


# 声明 64 位安全的函数签名
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    HMENU,
    HINSTANCE,
    ctypes.c_void_p,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = HMENU
user32.AppendMenuW.argtypes = [HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.DestroyMenu.argtypes = [HMENU]
user32.DestroyMenu.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [
    HMENU,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    ctypes.c_void_p,
]
user32.TrackPopupMenu.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.LoadIconW.argtypes = [HINSTANCE, ctypes.c_void_p]
user32.LoadIconW.restype = HICON
user32.LoadImageW.argtypes = [
    HINSTANCE,
    wintypes.LPCWSTR,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.LoadImageW.restype = HICON
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = HINSTANCE
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL


def _ensure_tray_icon_file(icon_path: Path) -> Path | None:
    """生成多尺寸超采样锐利品牌 .ico 图标（每次启动刷新确保样式最新）。"""
    try:
        from ui_kit import save_brand_ico

        if save_brand_ico(icon_path):
            return icon_path
    except Exception:
        pass
    return icon_path if icon_path.exists() else None


class SystemTrayIcon:
    """后台系统托盘图标控制器（独立消息线程，不阻塞 Tkinter）。"""

    def __init__(
        self,
        icon_dir: Path,
        on_open_dashboard: Callable[[], None],
        on_test_alert: Callable[[], None],
        on_stand_now: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_reset: Callable[[], None],
        on_toggle_autostart: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_check_update: Callable[[], None],
        on_exit: Callable[[], None],
        get_is_paused: Callable[[], bool],
        get_is_autostart: Callable[[], bool],
        on_toggle_reading: Callable[[], None] | None = None,
        get_is_reading: Callable[[], bool] | None = None,
    ) -> None:
        self._icon_path = _ensure_tray_icon_file(icon_dir / "tray_icon.ico")
        self._on_open_dashboard = on_open_dashboard
        self._on_test_alert = on_test_alert
        self._on_stand_now = on_stand_now
        self._on_toggle_pause = on_toggle_pause
        self._on_reset = on_reset
        self._on_toggle_autostart = on_toggle_autostart
        self._on_open_logs = on_open_logs
        self._on_check_update = on_check_update
        self._on_exit = on_exit
        self._get_is_paused = get_is_paused
        self._get_is_autostart = get_is_autostart
        self._on_toggle_reading = on_toggle_reading or (lambda: None)
        self._get_is_reading = get_is_reading or (lambda: False)

        self._hwnd: int = 0
        self._hicon: HICON = None
        self._hicon_large: HICON = None
        self._thread: threading.Thread | None = None
        self._taskbar_created_msg: int = user32.RegisterWindowMessageW("TaskbarCreated")
        self._tooltip: str = APP_TITLE
        self._wndproc_ref = WNDPROC(self._wnd_proc)
        self._ready = threading.Event()
        self._stopped = False
        self.is_active: bool = False

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run_loop, name="TrayThread", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def stop(self) -> None:
        self._stopped = True
        if self._hwnd:
            try:
                self._remove_icon()
                user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
            except Exception:
                pass

    def update_tooltip(self, text: str) -> None:
        self._tooltip = text[:120]
        if not self._hwnd or self._stopped or not self.is_active:
            return
        nid = self._make_nid(NIF_TIP)
        nid.szTip = self._tooltip
        try:
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def show_balloon(self, title: str, message: str) -> None:
        if not self._hwnd or self._stopped or not self.is_active:
            return
        nid = self._make_nid(NIF_INFO)
        nid.szInfoTitle = title[:60]
        nid.szInfo = message[:240]
        if self._hicon_large:
            nid.dwInfoFlags = NIIF_USER | NIIF_LARGE_ICON
            nid.hBalloonIcon = self._hicon_large
        else:
            nid.dwInfoFlags = NIIF_INFO
        nid.uTimeoutOrVersion = 4000
        try:
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def _make_nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self._tooltip[:120]
        return nid

    def _add_icon(self) -> bool:
        nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self.is_active = ok
        if not ok:
            err = ctypes.get_last_error() or kernel32.GetLastError()
            log.error("注册系统托盘图标失败 (Shell_NotifyIconW NIM_ADD=False, err=%s)", err)
        return ok

    def _remove_icon(self) -> None:
        nid = self._make_nid(0)
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    def _load_hicon(self, large: bool = False) -> HICON:
        if self._icon_path and self._icon_path.exists():
            # 按当前系统 DPI 精确加载小图标 (SM_CXSMICON=49/50) 或通知大图标 (SM_CXICON=11/12)
            cx = user32.GetSystemMetrics(11 if large else 49) or (32 if large else 16)
            cy = user32.GetSystemMetrics(12 if large else 50) or (32 if large else 16)
            h = user32.LoadImageW(
                None,
                str(self._icon_path),
                IMAGE_ICON,
                cx,
                cy,
                LR_LOADFROMFILE,
            )
            if h:
                return h
        return user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    def _show_context_menu(self) -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            paused = self._get_is_paused()
            autostart = self._get_is_autostart()
            reading = bool(self._get_is_reading())

            user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "打开控制面板")
            user32.AppendMenuW(menu, MF_STRING, CMD_TEST_ALERT, "立即测试大屏提醒")
            user32.AppendMenuW(menu, MF_STRING, CMD_STAND_NOW, "立即开始站立倒计时")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if reading else MF_UNCHECKED),
                CMD_TOGGLE_READING,
                "读书模式（纯计时）",
            )
            user32.AppendMenuW(
                menu,
                MF_STRING,
                CMD_TOGGLE_PAUSE,
                "恢复久坐监控" if paused else "暂停久坐监控",
            )
            user32.AppendMenuW(menu, MF_STRING, CMD_RESET, "重置当前久坐计时")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if autostart else MF_UNCHECKED),
                CMD_AUTOSTART,
                "开机自动启动",
            )
            user32.AppendMenuW(menu, MF_STRING, CMD_OPEN_LOGS, "打开运行日志目录")
            user32.AppendMenuW(menu, MF_STRING, CMD_CHECK_UPDATE, "检查更新")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, "退出久坐提醒")

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self._hwnd)
            cmd = user32.TrackPopupMenu(
                menu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x,
                pt.y,
                0,
                self._hwnd,
                None,
            )
            if cmd == CMD_OPEN:
                self._on_open_dashboard()
            elif cmd == CMD_TEST_ALERT:
                self._on_test_alert()
            elif cmd == CMD_STAND_NOW:
                self._on_stand_now()
            elif cmd == CMD_TOGGLE_READING:
                self._on_toggle_reading()
            elif cmd == CMD_TOGGLE_PAUSE:
                self._on_toggle_pause()
            elif cmd == CMD_RESET:
                self._on_reset()
            elif cmd == CMD_AUTOSTART:
                self._on_toggle_autostart()
            elif cmd == CMD_OPEN_LOGS:
                self._on_open_logs()
            elif cmd == CMD_CHECK_UPDATE:
                self._on_check_update()
            elif cmd == CMD_EXIT:
                self._on_exit()
        finally:
            user32.DestroyMenu(menu)

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_TRAYICON:
            ev = lparam & 0xFFFF
            if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._on_open_dashboard()
            elif ev == WM_RBUTTONUP:
                self._show_context_menu()
            return 0
        if msg == self._taskbar_created_msg and self._taskbar_created_msg != 0:
            self._add_icon()
            return 0
        if msg == WM_DESTROY:
            self._remove_icon()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run_loop(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"StandUpReminderTrayClass_{id(self)}"

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        self._hwnd = user32.CreateWindowExW(
            0,
            class_name,
            APP_TITLE,
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            hinst,
            None,
        )
        self._hicon = self._load_hicon(large=False)
        self._hicon_large = self._load_hicon(large=True)
        if self._hwnd:
            if self._add_icon():
                log.info("系统托盘图标已注册成功 (hwnd=%s)", self._hwnd)
        else:
            log.error("创建系统托盘隐藏窗口失败")
        self._ready.set()

        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
