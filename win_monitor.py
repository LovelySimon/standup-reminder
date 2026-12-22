"""Windows 原生系统监控模块（零第三方依赖）：
- 键鼠空闲检测 (GetLastInputInfo)
- 锁屏 / 屏保检测 (OpenInputDesktop + SHQueryUserNotificationState)
- WASAPI 逐进程音频活跃检测 (IAudioSessionManager2) + 主音量峰值回退 (IAudioMeterInformation)
- 全屏视频 / 视频播放窗口检测
- 多显示器几何信息枚举与高 DPI 适配
"""

from __future__ import annotations

import ctypes
import threading
import uuid
import winsound
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from config import AppConfig, DEFAULT_VIDEO_TITLE_KEYWORDS
from logger import get_logger

log = get_logger("monitor")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32
ole32 = ctypes.windll.ole32

# Win32 常量
ERROR_ALREADY_EXISTS = 183
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SPI_GETSCREENSAVERRUNNING = 0x0072
QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
MONITOR_DEFAULTTONEAREST = 2
MONITORINFOF_PRIMARY = 1
CLSCTX_ALL = 23
E_RENDER = 0
E_MULTIMEDIA = 1
AUDIO_SESSION_STATE_ACTIVE = 1

# 显式声明 64 位安全的 Win32 函数签名
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.OpenInputDesktop.restype = wintypes.HANDLE
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.CloseDesktop.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, guid_str: str) -> None:
        u = uuid.UUID(guid_str)
        super().__init__(
            u.time_low,
            u.time_mid,
            u.time_hi_version,
            (ctypes.c_ubyte * 8)(*u.bytes[8:]),
        )


CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IAudioMeterInformation = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
IID_IAudioSessionManager2 = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
IID_IAudioSessionControl2 = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")


@dataclass(frozen=True)
class MonitorRect:
    left: int
    top: int
    width: int
    height: int
    is_primary: bool


@dataclass
class MonitorSnapshot:
    idle_input_seconds: float = 0.0
    is_locked_or_away: bool = False
    audio_active: bool = False
    audio_process: str = ""
    audio_peak: float = 0.0
    fullscreen_video: bool = False
    foreground_process: str = ""
    foreground_title: str = ""
    video_active: bool = False
    video_reason: str = ""


def enable_high_dpi() -> None:
    """启用 Per-Monitor V2 高 DPI 感知，确保大屏字体锐利不发虚。"""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


_single_instance_handle: wintypes.HANDLE | None = None


def ensure_single_instance(mutex_name: str = "Local\\StandUpReminderSingletonMutex") -> bool:
    """确保后台仅运行一个实例。返回 True 表示当前是首个实例。"""
    global _single_instance_handle
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if not handle:
        return True
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _single_instance_handle = handle
    return True


def get_monitors() -> list[MonitorRect]:
    """枚举所有已连接显示器的物理坐标区域。"""
    result: list[MonitorRect] = []
    proc_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    def _callback(h_mon, _hdc, _lprc, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(h_mon, ctypes.byref(info)):
            r = info.rcMonitor
            result.append(
                MonitorRect(
                    left=r.left,
                    top=r.top,
                    width=max(1, r.right - r.left),
                    height=max(1, r.bottom - r.top),
                    is_primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
                )
            )
        return True

    user32.EnumDisplayMonitors(0, 0, proc_type(_callback), 0)
    if not result:
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        result.append(MonitorRect(0, 0, w, h, True))
    # 主屏排第一位
    result.sort(key=lambda m: (not m.is_primary, m.left, m.top))
    return result


def get_process_name_by_pid(pid: int) -> str:
    if pid <= 0:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            return Path(buf.value).name.lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def get_idle_input_seconds() -> float:
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    now_tick = kernel32.GetTickCount()
    elapsed_ms = (now_tick - lii.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def get_foreground_info() -> tuple[int, str, str, bool]:
    """返回 (hwnd, process_name, window_title, is_fullscreen)。"""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", "", False

    title_buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title_buf, 512)
    title = title_buf.value.strip()

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc_name = get_process_name_by_pid(pid.value)

    is_fullscreen = False
    rect = wintypes.RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        h_mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if h_mon and user32.GetMonitorInfoW(h_mon, ctypes.byref(info)):
            mr = info.rcMonitor
            # 覆盖整个显示器且不是桌面本身
            covers_screen = (
                rect.left <= mr.left + 2
                and rect.top <= mr.top + 2
                and rect.right >= mr.right - 2
                and rect.bottom >= mr.bottom - 2
            )
            if covers_screen and proc_name not in ("explorer.exe", "shellexperiencehost.exe", ""):
                is_fullscreen = True

    return int(hwnd), proc_name, title, is_fullscreen


def is_workstation_locked() -> bool:
    """检测是否处于锁屏、屏保或显示器关闭状态。"""
    # 1. 屏保检测
    ss_running = wintypes.BOOL(False)
    if user32.SystemParametersInfoW(SPI_GETSCREENSAVERRUNNING, 0, ctypes.byref(ss_running), 0):
        if ss_running.value:
            return True

    # 2. Shell 通知状态检测（锁屏/熄屏/屏保时返回 QUNS_NOT_PRESENT）
    quns = ctypes.c_int(0)
    if shell32.SHQueryUserNotificationState(ctypes.byref(quns)) == 0:
        if quns.value == QUNS_NOT_PRESENT:
            return True

    # 3. 输入桌面检测（锁屏时无法打开默认交互桌面）
    hdesk = user32.OpenInputDesktop(0, False, 0x0001)
    if not hdesk:
        return True
    user32.CloseDesktop(hdesk)
    return False


def _vcall(ptr: ctypes.c_void_p, index: int, restype, *argtypes):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
    return lambda *args: fn(ptr, *args)


def _com_release(ptr: ctypes.c_void_p | None) -> None:
    if ptr and ptr.value:
        try:
            _vcall(ptr, 2, ctypes.c_ulong)()
        except Exception:
            pass
        ptr.value = None


class WasapiAudioProbe:
    """基于纯 ctypes 的 Windows WASAPI 音频探针（支持逐进程会话检测与主峰值回退）。"""

    PEAK_THRESHOLD = 0.0015

    def __init__(self) -> None:
        self._com_initialized = False
        self._last_error_logged: bool = False

    def _ensure_com(self) -> None:
        if self._com_initialized:
            return
        # COINIT_APARTMENTTHREADED = 0x2；忽略 RPC_E_CHANGED_MODE (0x80010106)
        ole32.CoInitializeEx(None, 0x2)
        self._com_initialized = True

    def sample(self) -> tuple[list[tuple[str, float]], float]:
        """返回 ([(process_name, peak), ...], master_peak)。"""
        self._ensure_com()
        sessions: list[tuple[str, float]] = []
        master_peak = 0.0

        enum_ptr = ctypes.c_void_p()
        dev_ptr = ctypes.c_void_p()
        meter_ptr = ctypes.c_void_p()
        mgr_ptr = ctypes.c_void_p()
        ses_enum = ctypes.c_void_p()

        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_MMDeviceEnumerator),
                None,
                CLSCTX_ALL,
                ctypes.byref(IID_IMMDeviceEnumerator),
                ctypes.byref(enum_ptr),
            )
            if hr != 0 or not enum_ptr.value:
                return sessions, master_peak

            hr = _vcall(
                enum_ptr,
                4,
                ctypes.c_long,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.POINTER(ctypes.c_void_p),
            )(E_RENDER, E_MULTIMEDIA, ctypes.byref(dev_ptr))
            if hr != 0 or not dev_ptr.value:
                return sessions, master_peak

            # 1) 读取系统主音频输出峰值（始终可用，作为兜底）
            hr = _vcall(
                dev_ptr,
                3,
                ctypes.c_long,
                ctypes.POINTER(GUID),
                wintypes.DWORD,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            )(ctypes.byref(IID_IAudioMeterInformation), CLSCTX_ALL, None, ctypes.byref(meter_ptr))
            if hr == 0 and meter_ptr.value:
                p = ctypes.c_float(0.0)
                if _vcall(meter_ptr, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_float))(ctypes.byref(p)) == 0:
                    master_peak = float(p.value)

            # 2) 读取逐进程音频会话（普通桌面会话可用，可区分音乐与视频）
            hr = _vcall(
                dev_ptr,
                3,
                ctypes.c_long,
                ctypes.POINTER(GUID),
                wintypes.DWORD,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            )(ctypes.byref(IID_IAudioSessionManager2), CLSCTX_ALL, None, ctypes.byref(mgr_ptr))
            if hr == 0 and mgr_ptr.value:
                hr = _vcall(mgr_ptr, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                    ctypes.byref(ses_enum)
                )
                if hr == 0 and ses_enum.value:
                    count = ctypes.c_int(0)
                    if _vcall(ses_enum, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(
                        ctypes.byref(count)
                    ) == 0:
                        for i in range(count.value):
                            ctl = ctypes.c_void_p()
                            ctl2 = ctypes.c_void_p()
                            s_meter = ctypes.c_void_p()
                            try:
                                hr_get = _vcall(
                                    ses_enum,
                                    4,
                                    ctypes.c_long,
                                    ctypes.c_int,
                                    ctypes.POINTER(ctypes.c_void_p),
                                )(i, ctypes.byref(ctl))
                                if hr_get != 0 or not ctl.value:
                                    continue

                                state = ctypes.c_int(0)
                                _vcall(ctl, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(
                                    ctypes.byref(state)
                                )
                                if state.value != AUDIO_SESSION_STATE_ACTIVE:
                                    continue

                                pid = wintypes.DWORD(0)
                                hr_q2 = _vcall(
                                    ctl,
                                    0,
                                    ctypes.c_long,
                                    ctypes.POINTER(GUID),
                                    ctypes.POINTER(ctypes.c_void_p),
                                )(ctypes.byref(IID_IAudioSessionControl2), ctypes.byref(ctl2))
                                if hr_q2 == 0 and ctl2.value:
                                    _vcall(ctl2, 14, ctypes.c_long, ctypes.POINTER(wintypes.DWORD))(
                                        ctypes.byref(pid)
                                    )

                                s_peak = ctypes.c_float(0.0)
                                hr_qm = _vcall(
                                    ctl,
                                    0,
                                    ctypes.c_long,
                                    ctypes.POINTER(GUID),
                                    ctypes.POINTER(ctypes.c_void_p),
                                )(ctypes.byref(IID_IAudioMeterInformation), ctypes.byref(s_meter))
                                if hr_qm == 0 and s_meter.value:
                                    _vcall(s_meter, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_float))(
                                        ctypes.byref(s_peak)
                                    )

                                if s_peak.value >= self.PEAK_THRESHOLD:
                                    proc_name = get_process_name_by_pid(pid.value) or f"pid:{pid.value}"
                                    sessions.append((proc_name, float(s_peak.value)))
                            finally:
                                _com_release(s_meter)
                                _com_release(ctl2)
                                _com_release(ctl)
        except Exception:
            if not self._last_error_logged:
                log.exception("WASAPI 音频采样出现异常（后续同类异常将静默直到恢复）")
                self._last_error_logged = True
        else:
            if self._last_error_logged:
                log.info("WASAPI 音频采样已恢复正常")
                self._last_error_logged = False
        finally:
            _com_release(ses_enum)
            _com_release(mgr_ptr)
            _com_release(meter_ptr)
            _com_release(dev_ptr)
            _com_release(enum_ptr)

        return sessions, master_peak


class SystemActivityMonitor:
    """整合键鼠活跃、锁屏状态、WASAPI 音频与全屏视频检测。"""

    def __init__(self) -> None:
        self._audio = WasapiAudioProbe()

    def sample(self, cfg: AppConfig) -> MonitorSnapshot:
        locked = is_workstation_locked()
        idle_sec = get_idle_input_seconds()
        _hwnd, fg_proc, fg_title, fg_fullscreen = get_foreground_info()

        snap = MonitorSnapshot(
            idle_input_seconds=idle_sec,
            is_locked_or_away=locked,
            foreground_process=fg_proc,
            foreground_title=fg_title,
        )
        if locked:
            return snap

        ignored_music = set(cfg.ignored_music_processes)
        video_procs = set(cfg.video_processes)

        # 1. 全屏视频检测（哪怕视频暂时静音或对白停顿也能识别）
        title_lower = fg_title.lower()
        looks_like_video_title = any(k in title_lower for k in DEFAULT_VIDEO_TITLE_KEYWORDS)
        if fg_fullscreen and (fg_proc in video_procs or looks_like_video_title):
            snap.fullscreen_video = True

        # 2. WASAPI 音频会话检测
        sessions, master_peak = self._audio.sample()
        snap.audio_peak = master_peak

        best_proc = ""
        best_peak = 0.0
        for proc_name, peak in sessions:
            is_music = proc_name in ignored_music
            if is_music and not cfg.count_all_audio_as_video:
                continue
            if cfg.count_all_audio_as_video or proc_name in video_procs or not is_music:
                if peak > best_peak:
                    best_peak = peak
                    best_proc = proc_name

        if best_proc:
            snap.audio_active = True
            snap.audio_process = best_proc
            snap.audio_peak = max(master_peak, best_peak)
        elif not sessions and master_peak >= WasapiAudioProbe.PEAK_THRESHOLD:
            # 无法访问逐进程会话时的安全兜底：如果前台不是纯音乐软件，就视为音频活跃
            if cfg.count_all_audio_as_video or fg_proc not in ignored_music:
                snap.audio_active = True
                snap.audio_process = fg_proc or "系统音频"

        # 3. 综合判定是否“正在看视频”
        if snap.fullscreen_video:
            snap.video_active = True
            snap.video_reason = f"全屏播放 ({fg_proc or '视频窗口'})"
        elif snap.audio_active:
            snap.video_active = True
            if snap.audio_process in video_procs:
                snap.video_reason = f"视频播放 ({snap.audio_process})"
            elif looks_like_video_title:
                snap.video_reason = f"视频播放 ({fg_proc or snap.audio_process})"
            else:
                snap.video_reason = f"媒体播放 ({snap.audio_process})"

        return snap


def play_alert_chime() -> None:
    """播放轻快醒目的站立提醒音（后台线程不阻塞 UI）。"""
    def _worker() -> None:
        try:
            for freq, dur in ((587, 130), (784, 150), (1047, 240)):
                winsound.Beep(freq, dur)
        except Exception:
            try:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()


def play_complete_chime() -> None:
    """播放愉悦的休息完成提示音。"""
    def _worker() -> None:
        try:
            for freq, dur in ((659, 120), (880, 120), (1319, 280)):
                winsound.Beep(freq, dur)
        except Exception:
            try:
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()
