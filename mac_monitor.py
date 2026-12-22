"""macOS 原生系统监控模块：
- 键鼠空闲检测（CoreGraphics）
- 锁屏 / 显示器休眠检测（CGSession + CoreGraphics）
- CoreAudio 逐进程输出音频检测（macOS 14.2+，旧系统回退到默认输出设备运行状态）
- 前台应用、窗口标题与全屏视频窗口检测
- 多显示器几何信息枚举、单实例保护与系统提示音
"""

from __future__ import annotations

import contextlib
import ctypes
import fcntl
import os
import re
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from config import AppConfig, DEFAULT_VIDEO_TITLE_KEYWORDS, get_default_data_dir
from logger import get_logger

log = get_logger("monitor")

# ---------------------------------------------------------------------------
# 框架加载：CoreGraphics / CoreFoundation / CoreAudio 均为 macOS 系统自带
# ---------------------------------------------------------------------------
_CG_PATH = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
_CF_PATH = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
_CA_PATH = "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"

try:
    _cg = ctypes.CDLL(_CG_PATH)
    _cf = ctypes.CDLL(_CF_PATH)
    _ca = ctypes.CDLL(_CA_PATH)
except OSError:  # pragma: no cover - 仅非 macOS 环境会触发
    _cg = _cf = _ca = None

_KCF_STRING_ENCODING_UTF8 = 0x08000100
_KCF_NUMBER_INT_TYPE = 9


def _fourcc(code: str) -> int:
    return struct.unpack(">I", code.encode("ascii"))[0]


class _AudioObjectPropertyAddress(ctypes.Structure):
    _fields_ = [
        ("mSelector", ctypes.c_uint32),
        ("mScope", ctypes.c_uint32),
        ("mElement", ctypes.c_uint32),
    ]


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


def _bind_coregraphics() -> None:
    if _cg is None:
        return
    _cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    _cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    _cg.CGMainDisplayID.restype = ctypes.c_uint32
    _cg.CGDisplayIsAsleep.argtypes = [ctypes.c_uint32]
    _cg.CGDisplayIsAsleep.restype = ctypes.c_uint32
    _cg.CGGetActiveDisplayList.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    _cg.CGGetActiveDisplayList.restype = ctypes.c_int32
    _cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    _cg.CGDisplayBounds.restype = _CGRect
    _cg.CGDisplayIsMain.argtypes = [ctypes.c_uint32]
    _cg.CGDisplayIsMain.restype = ctypes.c_uint32
    _cg.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p


def _bind_corefoundation() -> None:
    if _cf is None:
        return
    _cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    _cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    _cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    _cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
    _cf.CFGetTypeID.restype = ctypes.c_ulong
    _cf.CFBooleanGetTypeID.restype = ctypes.c_ulong
    _cf.CFBooleanGetValue.argtypes = [ctypes.c_void_p]
    _cf.CFBooleanGetValue.restype = ctypes.c_bool
    _cf.CFNumberGetTypeID.restype = ctypes.c_ulong
    _cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    _cf.CFNumberGetValue.restype = ctypes.c_bool
    _cf.CFRelease.argtypes = [ctypes.c_void_p]
    _cf.CFRelease.restype = None
    _cf.CFStringGetCString.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_long,
        ctypes.c_uint32,
    ]
    _cf.CFStringGetCString.restype = ctypes.c_bool


def _bind_coreaudio() -> None:
    if _ca is None:
        return
    _ca.AudioObjectGetPropertyDataSize.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(_AudioObjectPropertyAddress),
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    _ca.AudioObjectGetPropertyDataSize.restype = ctypes.c_int32
    _ca.AudioObjectGetPropertyData.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(_AudioObjectPropertyAddress),
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    _ca.AudioObjectGetPropertyData.restype = ctypes.c_int32


_bind_coregraphics()
_bind_corefoundation()
_bind_coreaudio()

try:  # PyObjC 为 macOS 可选依赖；缺失时仍可完成空闲/音频/多屏检测
    from AppKit import NSWorkspace, NSRunningApplication
except Exception:  # pragma: no cover - 依赖缺失的降级路径
    NSWorkspace = None  # type: ignore[assignment]
    NSRunningApplication = None  # type: ignore[assignment]

try:
    import Quartz  # type: ignore
except Exception:  # pragma: no cover - PyObjC Quartz 缺失时禁用窗口标题/全屏识别
    Quartz = None  # type: ignore[assignment]

try:
    from objc import autorelease_pool as _objc_autorelease_pool
except Exception:  # pragma: no cover
    _objc_autorelease_pool = None

def _autorelease_pool():
    if _objc_autorelease_pool is None:
        return contextlib.nullcontext()
    return _objc_autorelease_pool()


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# 通用辅助
# ---------------------------------------------------------------------------
def enable_high_dpi() -> None:
    """macOS Retina 由系统自动处理，无需额外 DPI 声明。"""


def _cf_string_to_py(ptr: int) -> str:
    if not ptr or not _cf.CFStringGetCString:
        return ""
    buffer = ctypes.create_string_buffer(1024)
    if not _cf.CFStringGetCString(ptr, buffer, len(buffer), _KCF_STRING_ENCODING_UTF8):
        return ""
    return buffer.value.decode("utf-8", "replace")


def _cf_dict_bool(dictionary: int, key: str) -> bool:
    if _cf is None:
        return False
    key_ref = _cf.CFStringCreateWithCString(None, key.encode("utf-8"), _KCF_STRING_ENCODING_UTF8)
    if not key_ref:
        return False
    try:
        value = _cf.CFDictionaryGetValue(dictionary, key_ref)
        if not value:
            return False
        type_id = _cf.CFGetTypeID(value)
        if type_id == _cf.CFBooleanGetTypeID():
            return bool(_cf.CFBooleanGetValue(value))
        if type_id == _cf.CFNumberGetTypeID():
            out = ctypes.c_int(0)
            if _cf.CFNumberGetValue(value, _KCF_NUMBER_INT_TYPE, ctypes.byref(out)):
                return bool(out.value)
        return False
    finally:
        _cf.CFRelease(key_ref)


def _session_state() -> tuple[bool, bool]:
    """返回 (是否在前台控制台会话, 是否已锁屏)。"""
    if _cg is None:
        return True, False
    dictionary = _cg.CGSessionCopyCurrentDictionary()
    if not dictionary:
        # 登录窗口/无 GUI 会话/切换用户阶段取不到字典时保守视为离开电脑
        return False, False
    try:
        on_console = _cf_dict_bool(dictionary, "kCGSSessionOnConsoleKey")
        screen_locked = _cf_dict_bool(dictionary, "CGSSessionScreenIsLocked") or _cf_dict_bool(
            dictionary, "kCGSSessionScreenIsLocked"
        )
        return on_console, screen_locked
    finally:
        _cf.CFRelease(dictionary)


def is_workstation_locked() -> bool:
    """检测锁屏、切换到其他登录会话或显示器已休眠。"""
    if _cg is None:
        return False
    try:
        main_display = _cg.CGMainDisplayID()
        if main_display and _cg.CGDisplayIsAsleep(main_display):
            return True
        on_console, screen_locked = _session_state()
        if screen_locked:
            return True
        # 快速切换用户/登录窗口时当前用户不在控制台，应视为离开
        if not on_console:
            return True
    except Exception:
        log.exception("读取 macOS 锁屏状态失败")
    return False


def get_idle_input_seconds() -> float:
    if _cg is None:
        return 0.0
    try:
        # kCGEventSourceStateCombinedSessionState = 0, kCGAnyInputEventType = 0xFFFFFFFF
        return max(0.0, float(_cg.CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF)))
    except Exception:
        log.exception("读取 macOS 键鼠空闲时间失败")
        return 0.0


def _displays_via_coregraphics() -> list[tuple[int, MonitorRect]]:
    if _cg is None:
        return []
    max_displays = 32
    ids = (ctypes.c_uint32 * max_displays)()
    count = ctypes.c_uint32(0)
    err = _cg.CGGetActiveDisplayList(max_displays, ids, ctypes.byref(count))
    if err != 0:
        return []
    result: list[tuple[int, MonitorRect]] = []
    main_display = _cg.CGMainDisplayID()
    for index in range(min(count.value, max_displays)):
        display_id = int(ids[index])
        bounds = _cg.CGDisplayBounds(display_id)
        width = int(round(bounds.size.width))
        height = int(round(bounds.size.height))
        if width <= 0 or height <= 0:
            continue
        result.append(
            (
                display_id,
                MonitorRect(
                    left=int(round(bounds.origin.x)),
                    top=int(round(bounds.origin.y)),
                    width=width,
                    height=height,
                    is_primary=display_id == main_display or bool(_cg.CGDisplayIsMain(display_id)),
                ),
            )
        )
    return result


def _displays_via_appkit() -> list[tuple[int, MonitorRect]]:
    try:
        from AppKit import NSScreen  # type: ignore
    except Exception:
        return []
    try:
        screens = list(NSScreen.screens() or [])
        if not screens:
            return []
        # screens[0] 是菜单栏所在主屏；mainScreen() 会随当前 key window 改变，不能作基准
        primary_screen = screens[0]
        primary_height = float(primary_screen.frame().size.height)
        result: list[tuple[int, MonitorRect]] = []
        for index, screen in enumerate(screens):
            frame = screen.frame()
            rect = MonitorRect(
                left=int(round(frame.origin.x)),
                top=int(round(primary_height - (frame.origin.y + frame.size.height))),
                width=int(round(frame.size.width)),
                height=int(round(frame.size.height)),
                is_primary=index == 0,
            )
            result.append((index, rect))
        return result
    except Exception:
        return []


def get_monitors() -> list[MonitorRect]:
    """枚举所有已连接显示器（主屏排第一位，坐标为 Tk 可用的左上角原点坐标）。"""
    displays = _displays_via_coregraphics() or _displays_via_appkit()
    result = [rect for _display_id, rect in displays]
    if not result:
        result.append(MonitorRect(0, 0, 1920, 1080, True))
    result.sort(key=lambda m: (not m.is_primary, m.left, m.top))
    return result


def _window_title_and_fullscreen(pid: int) -> tuple[str, bool]:
    """通过 CGWindowList 读取前台应用顶层窗口标题，并判断是否有窗口铺满任一显示器。"""
    if Quartz is None or pid <= 0:
        return "", False
    try:
        options = (
            Quartz.kCGWindowListOptionOnScreenOnly
            | Quartz.kCGWindowListExcludeDesktopElements
        )
        infos = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
        monitors = get_monitors()
        top_title = ""
        for info in infos:
            try:
                if int(info.get("kCGWindowOwnerPID", -1)) != pid:
                    continue
                if int(info.get("kCGWindowLayer", 0)) != 0:
                    continue
                bounds = info.get("kCGWindowBounds") or {}
                x = float(bounds.get("X", 0))
                y = float(bounds.get("Y", 0))
                width = float(bounds.get("Width", 0))
                height = float(bounds.get("Height", 0))
                if width <= 0 or height <= 0:
                    continue
                if not top_title:
                    top_title = str(info.get("kCGWindowName") or "").strip()
                for monitor in monitors:
                    if (
                        abs(x - monitor.left) <= 3
                        and abs(y - monitor.top) <= 3
                        and abs(width - monitor.width) <= 3
                        and abs(height - monitor.height) <= 3
                    ):
                        return top_title, True
            except Exception:
                continue
        return top_title, False
    except Exception:
        log.exception("读取 macOS 前台窗口信息失败")
        return "", False


def _frontmost_app_info() -> tuple[int, str, str, str, bool]:
    """返回 (pid, bundle_id, 应用显示名, 窗口标题, 是否全屏)。"""
    if NSWorkspace is None:
        return 0, "", "", "", False
    try:
        with _autorelease_pool():
            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            if app is None:
                return 0, "", "", "", False
            pid = int(app.processIdentifier())
            bundle_id = str(app.bundleIdentifier() or "").strip().lower()
            app_name = str(app.localizedName() or "").strip()
            window_title, fullscreen = _window_title_and_fullscreen(pid)
            process = bundle_id or app_name.lower() or f"pid:{pid}"
            title = window_title or app_name
            return pid, process, app_name, title, fullscreen
    except Exception:
        log.exception("读取 macOS 前台应用信息失败")
        return 0, "", "", "", False


def get_foreground_info() -> tuple[int, str, str, bool]:
    """返回 (pid, 进程标识, 窗口标题, 是否全屏)。"""
    pid, process, _name, title, fullscreen = _frontmost_app_info()
    return pid, process, title, fullscreen


# ---------------------------------------------------------------------------
# 单实例保护
# ---------------------------------------------------------------------------
_single_instance_file = None


def ensure_single_instance(mutex_name: str = "StandUpReminderSingleton") -> bool:
    """使用数据目录内的文件锁保证后台仅运行一个实例。"""
    global _single_instance_file
    if _single_instance_file is not None:
        return False
    base_dir = get_default_data_dir()
    base_dir.mkdir(parents=True, exist_ok=True)
    lock_path = base_dir / f"{mutex_name}.lock"
    try:
        handle = lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        _single_instance_file = handle
        return True
    except OSError:
        log.exception("创建 macOS 单实例锁失败: %s", lock_path)
        return True


# ---------------------------------------------------------------------------
# CoreAudio 音频检测
# ---------------------------------------------------------------------------
class MacAudioProbe:
    """检测正在输出声音的进程。

    macOS 14.2+ 通过 CoreAudio 的 Process 对象枚举每个输出音频的应用；
    旧系统没有该公共接口时返回空会话，由上层用默认输出设备是否运行来降级判断。
    """

    PEAK_THRESHOLD = 0.0015

    def __init__(self) -> None:
        self._last_error_logged = False
        self._process_api_supported: bool | None = None
        self._next_process_api_retry = 0.0

    @property
    def process_api_supported(self) -> bool:
        return self._process_api_supported is True

    @staticmethod
    def _address(selector: str, scope: str = "glob", element: int = 0) -> _AudioObjectPropertyAddress:
        return _AudioObjectPropertyAddress(_fourcc(selector), _fourcc(scope), element)

    def _get_property(self, object_id: int, selector: str, scope: str = "glob") -> tuple[int, bytes]:
        if _ca is None:
            return -1, b""
        address = self._address(selector, scope)
        size = ctypes.c_uint32(0)
        err = _ca.AudioObjectGetPropertyDataSize(
            object_id, ctypes.byref(address), 0, None, ctypes.byref(size)
        )
        if err != 0:
            return int(err), b""
        if size.value == 0:
            return 0, b""
        buffer = ctypes.create_string_buffer(size.value)
        err = _ca.AudioObjectGetPropertyData(
            object_id, ctypes.byref(address), 0, None, ctypes.byref(size), buffer
        )
        if err != 0:
            return int(err), b""
        return 0, buffer.raw[: size.value]

    def _get_uint32(self, object_id: int, selector: str, scope: str = "glob") -> int | None:
        err, data = self._get_property(object_id, selector, scope)
        if err != 0 or len(data) < 4:
            return None
        return struct.unpack_from("<I", data, 0)[0]

    def _get_int32(self, object_id: int, selector: str, scope: str = "glob") -> int | None:
        err, data = self._get_property(object_id, selector, scope)
        if err != 0 or len(data) < 4:
            return None
        return struct.unpack_from("<i", data, 0)[0]

    def _get_cfstring(self, object_id: int, selector: str, scope: str = "glob") -> str:
        if _ca is None or _cf is None:
            return ""
        address = self._address(selector, scope)
        value = ctypes.c_void_p()
        size = ctypes.c_uint32(ctypes.sizeof(value))
        err = _ca.AudioObjectGetPropertyData(
            object_id,
            ctypes.byref(address),
            0,
            None,
            ctypes.byref(size),
            ctypes.byref(value),
        )
        if err != 0 or not value.value:
            return ""
        try:
            return _cf_string_to_py(value.value)
        finally:
            _cf.CFRelease(value.value)

    def _default_output_running(self) -> bool:
        device_id = self._get_uint32(1, "dOut")
        if not device_id:
            return False
        return bool(self._get_uint32(device_id, "gone") or self._get_uint32(device_id, "goin"))

    def _process_audio_sessions(self) -> list[tuple[str, float]] | None:
        now = time.monotonic()
        if self._process_api_supported is False and now < self._next_process_api_retry:
            return None
        err, data = self._get_property(1, "prs#")
        if err != 0:
            if self._process_api_supported is not False:
                log.info(
                    "CoreAudio 逐进程音频枚举暂不可用 (err=%s)，将回退到默认输出设备检测并稍后重试",
                    err,
                )
            self._process_api_supported = False
            # CoreAudio 服务在休眠唤醒/切换输出设备时可能瞬时失败，60 秒后重试而非永久关闭
            self._next_process_api_retry = now + 60.0
            return None
        if self._process_api_supported is not True:
            log.info("已启用 CoreAudio 逐进程音频检测")
        self._process_api_supported = True
        if not data:
            return []

        sessions: list[tuple[str, float]] = []
        count = len(data) // 4
        process_ids = struct.unpack_from("<" + "I" * count, data, 0)
        for process_object in process_ids:
            running = self._get_uint32(process_object, "piro")
            if not running:
                continue
            bundle_id = self._get_cfstring(process_object, "pbid")
            pid = self._get_int32(process_object, "ppid")
            sessions.append((self._resolve_bundle_id(bundle_id, pid), 1.0))
        return sessions

    @staticmethod
    def _resolve_bundle_id(bundle_id: str, pid: int | None) -> str:
        resolved = (bundle_id or "").strip().lower()
        if resolved:
            return resolved
        if NSRunningApplication is not None and pid and pid > 0:
            try:
                with _autorelease_pool():
                    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                    if app is not None:
                        return str(app.bundleIdentifier() or app.localizedName() or "").strip().lower()
            except Exception:
                pass
        return ""

    def sample(self) -> tuple[list[tuple[str, float]], float]:
        """返回 ([(bundle_id, 1.0), ...], master_peak)。

        逐进程 API 可用时，结果完全以进程列表为准；只有 API 不可用（旧系统或瞬时失败）
        才返回默认输出设备的 master_peak，让上层按前台应用做降级判断。
        """
        try:
            sessions = self._process_audio_sessions()
            if sessions is None:
                device_running = self._default_output_running()
                return [], 1.0 if device_running else 0.0
            return sessions, 1.0 if sessions else 0.0
        except Exception:
            if not self._last_error_logged:
                log.exception("CoreAudio 音频采样出现异常（后续同类异常将静默直到恢复）")
                self._last_error_logged = True
            return [], 0.0


# ---------------------------------------------------------------------------
# 应用标识归一化与显示名
# ---------------------------------------------------------------------------
_APP_NAME_ALIASES = {
    "com.google.chrome": "Google Chrome",
    "com.apple.safari": "Safari",
    "com.apple.webkit": "Safari / WebKit",
    "com.microsoft.edgemac": "Microsoft Edge",
    "org.mozilla.firefox": "Firefox",
    "com.brave.browser": "Brave",
    "com.operasoftware.opera": "Opera",
    "com.vivaldi.vivaldi": "Vivaldi",
    "company.thebrowser.browser": "Arc",
    "com.apple.music": "Music",
    "com.apple.itunes": "iTunes",
    "com.spotify.client": "Spotify",
    "com.netease.163music": "网易云音乐",
    "com.tencent.qqmusicmac": "QQ 音乐",
    "com.kugou.mac": "酷狗音乐",
    "com.tencent.xinwechat": "微信",
    "com.apple.quicktimeplayerx": "QuickTime Player",
    "org.videolan.vlc": "VLC",
    "com.colliderli.iina": "IINA",
    "io.mpv": "mpv",
    "com.apple.afplay": "系统提示音",
}
_app_name_cache: dict[str, str] = {}


def _canonical_bundle_id(bundle_id: str) -> str:
    bid = (bundle_id or "").strip().lower()
    if not bid:
        return ""
    if bid.startswith("com.apple.webkit"):
        return "com.apple.webkit"
    bid = re.sub(r"(?:\.helper(\.[a-z0-9._-]+)?|\.xplayer)$", "", bid)
    return bid


def _friendly_app_name(identifier: str) -> str:
    key = _canonical_bundle_id(identifier)
    if not key:
        return "未知应用"
    if key in _APP_NAME_ALIASES:
        return _APP_NAME_ALIASES[key]
    cached = _app_name_cache.get(key)
    if cached:
        return cached
    display = key
    if NSWorkspace is not None:
        try:
            with _autorelease_pool():
                url = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(key)
                if url is not None:
                    app_path = str(url.path() or "")
                    if app_path:
                        display = Path(app_path).stem or key
        except Exception:
            display = key
    _app_name_cache[key] = display
    return display


def _matches_process(identifier: str, display_name: str, configured: set[str]) -> bool:
    candidates = {identifier.strip().lower(), display_name.strip().lower()}
    return any(candidate and candidate in configured for candidate in candidates)


class SystemActivityMonitor:
    """整合键鼠活跃、锁屏状态、CoreAudio 音频与全屏视频检测。"""

    def __init__(
        self,
        audio_probe: MacAudioProbe | None = None,
        frontmost_provider: Callable[[], tuple[int, str, str, str, bool]] | None = None,
        locked_provider: Callable[[], bool] | None = None,
        idle_provider: Callable[[], float] | None = None,
    ) -> None:
        self._audio = audio_probe or MacAudioProbe()
        self._frontmost_provider = frontmost_provider or _frontmost_app_info
        self._locked_provider = locked_provider or is_workstation_locked
        self._idle_provider = idle_provider or get_idle_input_seconds

    def sample(self, cfg: AppConfig) -> MonitorSnapshot:
        locked = self._locked_provider()
        idle_sec = self._idle_provider()
        _pid, fg_proc, fg_name, fg_title, fg_fullscreen = self._frontmost_provider()
        fg_proc = _canonical_bundle_id(fg_proc) or fg_proc
        fg_label = fg_name or _friendly_app_name(fg_proc)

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

        title_text = f"{fg_title} {fg_name} {fg_proc}".lower()
        looks_like_video_title = any(
            keyword.lower() in title_text for keyword in DEFAULT_VIDEO_TITLE_KEYWORDS
        )
        fg_is_music = _matches_process(fg_proc, fg_label, ignored_music)
        fg_is_video = _matches_process(fg_proc, fg_label, video_procs)

        # 1. 全屏视频检测（即使视频静音或对白停顿也能识别）
        if fg_fullscreen and (fg_is_video or looks_like_video_title):
            snap.fullscreen_video = True

        # 2. CoreAudio 逐进程音频检测
        sessions, master_peak = self._audio.sample()
        snap.audio_peak = master_peak

        best_proc = ""
        best_label = ""
        best_peak = 0.0
        for raw_bundle, peak in sessions:
            bundle = _canonical_bundle_id(raw_bundle)
            label = _friendly_app_name(bundle)
            is_music = _matches_process(bundle, label, ignored_music)
            if is_music and not cfg.count_all_audio_as_video:
                continue
            is_video = _matches_process(bundle, label, video_procs)
            # 逐进程 API 只提供“输出流是否运行”，无法读取逐进程峰值；
            # 未列入视频应用且不在前台的非音乐应用不直接计为看视频，避免闲置会议/游戏音频引擎误判。
            foreground_match = bool(bundle and bundle == fg_proc) or (
                label.strip().lower() == fg_label.strip().lower()
            )
            if not (cfg.count_all_audio_as_video or is_video or foreground_match):
                continue
            if peak > best_peak:
                best_peak = peak
                best_proc = bundle or raw_bundle
                best_label = label

        used_foreground_fallback = False
        if best_proc:
            snap.audio_active = True
            snap.audio_process = best_proc
            snap.audio_peak = max(master_peak, best_peak)
        elif (
            not sessions
            and master_peak >= MacAudioProbe.PEAK_THRESHOLD
            and not getattr(self._audio, "process_api_supported", False)
        ):
            # 旧版 macOS 无法逐进程拆分时：前台不是纯音乐软件才视为音频活跃
            if cfg.count_all_audio_as_video or not fg_is_music:
                used_foreground_fallback = True
                snap.audio_active = True
                snap.audio_process = fg_proc or "系统音频"
                snap.audio_peak = max(master_peak, MacAudioProbe.PEAK_THRESHOLD)

        # 3. 综合判定是否“正在看视频”
        if snap.fullscreen_video:
            snap.video_active = True
            snap.video_reason = f"全屏播放 ({fg_label})"
        elif snap.audio_active:
            if used_foreground_fallback:
                audio_proc, audio_label = fg_proc, fg_label
            else:
                audio_proc, audio_label = best_proc, best_label or _friendly_app_name(best_proc)
            snap.video_active = True
            audio_is_video = _matches_process(audio_proc, audio_label, video_procs)
            if audio_is_video or looks_like_video_title:
                snap.video_reason = f"视频播放 ({audio_label})"
            else:
                snap.video_reason = f"媒体播放 ({audio_label})"

        return snap


# ---------------------------------------------------------------------------
# 提示音
# ---------------------------------------------------------------------------
_SOUND_DIR = Path("/System/Library/Sounds")


def _play_sound(name: str) -> None:
    def _worker() -> None:
        try:
            sound_path = _SOUND_DIR / f"{name}.aiff"
            if sound_path.exists():
                subprocess.run(
                    ["/usr/bin/afplay", str(sound_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                    check=False,
                )
        except Exception:
            log.exception("播放 macOS 系统提示音失败: %s", name)

    threading.Thread(target=_worker, daemon=True).start()


def play_alert_chime() -> None:
    """播放轻快醒目的站立提醒音（后台线程不阻塞 UI）。"""
    _play_sound("Glass")


def play_complete_chime() -> None:
    """播放愉悦的休息完成提示音。"""
    _play_sound("Hero")
