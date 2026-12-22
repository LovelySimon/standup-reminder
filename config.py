"""配置管理、每日统计持久化与跨平台开机自启（Windows 注册表 / macOS LaunchAgent）。"""

from __future__ import annotations

import json
import os
import plistlib
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from logger import get_logger
from platform_support import IS_MACOS, IS_WINDOWS

log = get_logger("config")

APP_NAME = "StandUpReminder"
APP_TITLE = "久坐提醒助手"
MACOS_LAUNCH_AGENT_LABEL = "com.standupreminder.app"

AUTOSTART_TITLE = "登录时自动启动" if IS_MACOS else "Windows 开机自启动"
AUTOSTART_SUBTITLE = (
    "随系统登录启动并静默驻留菜单栏" if IS_MACOS else "随系统启动并静默驻留右下角托盘"
)

DEFAULT_IGNORED_MUSIC_PROCESSES = [
    "cloudmusic.exe",
    "qqmusic.exe",
    "spotify.exe",
    "kugou.exe",
    "kuwo.exe",
    "foobar2000.exe",
    "musicbee.exe",
    "applemusic.exe",
    "aimp.exe",
    # macOS 常见纯音乐播放器（bundle id 与应用名）
    "com.apple.music",
    "com.apple.itunes",
    "com.spotify.client",
    "com.netease.163music",
    "com.tencent.qqmusicmac",
    "com.kugou.mac",
    "com.kuwo.kuwomac",
    "music",
    "itunes",
    "spotify",
    "网易云音乐",
    "qq音乐",
    "酷狗音乐",
    "酷我音乐",
]

DEFAULT_VIDEO_PROCESSES = [
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "arc.exe",
    "360chrome.exe",
    "360se.exe",
    "qqbrowser.exe",
    "bilibili.exe",
    "potplayermini64.exe",
    "potplayermini.exe",
    "vlc.exe",
    "mpv.exe",
    "mpc-hc64.exe",
    "mpc-be64.exe",
    "qqlive.exe",
    "iqiyi.exe",
    "youku.exe",
    "douyin.exe",
    "kodi.exe",
    "wmplayer.exe",
    "video.ui.exe",
    "microsoft.media.player.exe",
    "wemeetapp.exe",
    "zoom.exe",
    "teams.exe",
    "ms-teams.exe",
    "dingtalk.exe",
    "feishu.exe",
    "wechat.exe",
    # macOS 常见视频/会议/浏览器应用（bundle id）
    "com.google.chrome",
    "com.apple.safari",
    "com.apple.webkit",
    "com.microsoft.edgemac",
    "org.mozilla.firefox",
    "com.brave.browser",
    "com.operasoftware.opera",
    "com.vivaldi.vivaldi",
    "company.thebrowser.browser",
    "org.videolan.vlc",
    "com.colliderli.iina",
    "io.mpv",
    "com.apple.quicktimeplayerx",
    "com.tencent.xinwechat",
    "us.zoom.xos",
    # macOS 应用显示名
    "google chrome",
    "safari",
    "microsoft edge",
    "firefox",
    "brave browser",
    "opera",
    "vivaldi",
    "arc",
    "bilibili",
    "vlc",
    "iina",
    "mpv",
    "quicktime player",
    "zoom.us",
    "wechat",
    "微信",
    "飞书",
    "腾讯会议",
    "腾讯视频",
    "爱奇艺",
    "优酷",
    "芒果tv",
    "抖音",
]

DEFAULT_VIDEO_TITLE_KEYWORDS = [
    "bilibili",
    "哔哩哔哩",
    "youtube",
    "腾讯视频",
    "爱奇艺",
    "优酷",
    "芒果tv",
    "抖音",
    "netflix",
    "twitch",
    "西瓜视频",
    "慕课",
    "potplayer",
    "vlc",
    "mpv",
    "电影",
    "直播",
]


@dataclass
class AppConfig:
    sit_limit_minutes: int = 40
    stand_countdown_minutes: int = 2
    snooze_minutes: int = 5
    away_reset_seconds: int = 120
    input_active_window_seconds: int = 15
    video_grace_seconds: int = 10
    detect_video: bool = True
    count_all_audio_as_video: bool = False
    play_sound: bool = True
    multi_monitor_overlay: bool = True
    pause_countdown_on_activity: bool = False
    auto_check_updates: bool = True
    window_width: int = 920
    window_height: int = 650
    max_log_total_mb: int = 5
    max_log_days: int = 7
    ignored_music_processes: list[str] = field(
        default_factory=lambda: list(DEFAULT_IGNORED_MUSIC_PROCESSES)
    )
    video_processes: list[str] = field(
        default_factory=lambda: list(DEFAULT_VIDEO_PROCESSES)
    )

    def sanitize(self) -> "AppConfig":
        self.sit_limit_minutes = max(1, min(240, int(self.sit_limit_minutes)))
        self.stand_countdown_minutes = max(1, min(30, int(self.stand_countdown_minutes)))
        self.snooze_minutes = max(1, min(60, int(self.snooze_minutes)))
        self.away_reset_seconds = max(15, min(1800, int(self.away_reset_seconds)))
        self.input_active_window_seconds = max(3, min(120, int(self.input_active_window_seconds)))
        self.video_grace_seconds = max(0, min(60, int(self.video_grace_seconds)))
        self.window_width = max(780, min(3840, int(self.window_width)))
        self.window_height = max(560, min(2160, int(self.window_height)))
        self.max_log_total_mb = max(1, min(50, int(self.max_log_total_mb)))
        self.max_log_days = max(1, min(90, int(self.max_log_days)))
        self.ignored_music_processes = [
            p.strip().lower() for p in self.ignored_music_processes if p and p.strip()
        ]
        self.video_processes = [
            p.strip().lower() for p in self.video_processes if p and p.strip()
        ]
        return self


@dataclass
class DailyStats:
    day: str = field(default_factory=lambda: date.today().isoformat())
    total_active_seconds: float = 0.0
    input_seconds: float = 0.0
    video_seconds: float = 0.0
    completed_breaks: int = 0
    total_break_seconds: float = 0.0
    snooze_count: int = 0

    def ensure_today(self) -> bool:
        today = date.today().isoformat()
        if self.day != today:
            self.day = today
            self.total_active_seconds = 0.0
            self.input_seconds = 0.0
            self.video_seconds = 0.0
            self.completed_breaks = 0
            self.total_break_seconds = 0.0
            self.snooze_count = 0
            return True
        return False


def get_default_data_dir() -> Path:
    """返回数据目录。

    - 可通过 STANDUP_REMINDER_DATA_DIR 显式覆盖（便于测试与便携运行）
    - 源码运行时使用项目内 data/
    - 打包后 Windows 使用 %LOCALAPPDATA%\\StandUpReminder\\，macOS 使用
      ~/Library/Application Support/StandUpReminder/
    """
    override = os.environ.get("STANDUP_REMINDER_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        if IS_MACOS:
            return Path.home() / "Library" / "Application Support" / APP_NAME
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        return base / APP_NAME
    return Path(__file__).resolve().parent / "data"


class ConfigStore:
    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or get_default_data_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.base_dir / "config.json"
        self.stats_path = self.base_dir / "stats.json"

    def load_config(self) -> AppConfig:
        if not self.config_path.exists():
            cfg = AppConfig().sanitize()
            self.save_config(cfg)
            return cfg
        try:
            raw: dict[str, Any] = json.loads(self.config_path.read_text(encoding="utf-8"))
            valid_keys = AppConfig.__dataclass_fields__.keys()
            filtered = {k: v for k, v in raw.items() if k in valid_keys}
            return AppConfig(**filtered).sanitize()
        except Exception:
            log.exception("读取配置文件失败，将回退到默认配置: %s", self.config_path)
            return AppConfig().sanitize()

    def save_config(self, cfg: AppConfig) -> None:
        cfg.sanitize()
        self.config_path.write_text(
            json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def load_stats(self) -> DailyStats:
        today = date.today().isoformat()
        if not self.stats_path.exists():
            return DailyStats(day=today)
        try:
            raw = json.loads(self.stats_path.read_text(encoding="utf-8"))
            day_data = raw.get(today)
            if isinstance(day_data, dict):
                valid_keys = DailyStats.__dataclass_fields__.keys()
                filtered = {k: v for k, v in day_data.items() if k in valid_keys}
                stats = DailyStats(**filtered)
                stats.ensure_today()
                return stats
        except Exception:
            log.exception("读取今日统计文件失败: %s", self.stats_path)
        return DailyStats(day=today)

    def save_stats(self, stats: DailyStats) -> None:
        stats.ensure_today()
        history: dict[str, Any] = {}
        if self.stats_path.exists():
            try:
                loaded = json.loads(self.stats_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    history = loaded
            except Exception:
                history = {}
        history[stats.day] = asdict(stats)
        # 保留最近 30 天记录
        if len(history) > 30:
            for old_day in sorted(history.keys())[:-30]:
                history.pop(old_day, None)
        self.stats_path.write_text(
            json.dumps(history, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _get_autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --minimized'
    main_script = Path(__file__).resolve().parent / "main.py"
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else exe
    return f'"{launcher}" "{main_script}" --minimized'


def _get_macos_autostart_arguments() -> list[str]:
    # 注意不要 resolve()：venv 的 python 通常是指向基础解释器的符号链接，
    # 解析后会丢失 pyvenv.cfg 导致登录启动时找不到 PyObjC/Pillow。
    python_executable = str(Path(sys.executable).absolute())
    if getattr(sys, "frozen", False):
        return [python_executable, "--minimized"]
    main_script = Path(__file__).resolve().parent / "main.py"
    return [python_executable, str(main_script), "--minimized"]


def _macos_launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LAUNCH_AGENT_LABEL}.plist"


def build_macos_autostart_plist(program_arguments: list[str]) -> bytes:
    """生成登录时启动应用的 LaunchAgent plist 内容。"""
    payload: dict[str, Any] = {
        "Label": MACOS_LAUNCH_AGENT_LABEL,
        "ProgramArguments": list(program_arguments),
        "RunAtLoad": True,
        "LimitLoadToSessionType": "Aqua",
    }
    if not getattr(sys, "frozen", False):
        payload["WorkingDirectory"] = str(Path(__file__).resolve().parent)
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=False)


def write_macos_autostart(
    enabled: bool,
    plist_path: Path | None = None,
    program_arguments: list[str] | None = None,
) -> bool:
    """写入或删除 LaunchAgent plist（首次登录由 launchd 自动加载）。"""
    path = plist_path or _macos_launch_agent_path()
    try:
        if enabled:
            args = program_arguments or _get_macos_autostart_arguments()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = path.with_name(f".{path.name}.tmp")
            tmp_path.write_bytes(build_macos_autostart_plist(args))
            tmp_path.replace(path)
        else:
            path.unlink(missing_ok=True)
        return True
    except OSError:
        log.exception("设置 macOS 登录自启动失败 (path=%s, enabled=%s)", path, enabled)
        return False


def is_macos_autostart_configured(
    plist_path: Path | None = None,
    program_arguments: list[str] | None = None,
    check_executable: bool = False,
) -> bool:
    path = plist_path or _macos_launch_agent_path()
    if not path.exists():
        return False
    try:
        payload = plistlib.loads(path.read_bytes())
        if not isinstance(payload, dict) or payload.get("Label") != MACOS_LAUNCH_AGENT_LABEL:
            return False
        if payload.get("RunAtLoad") is not True:
            return False
        actual_args = payload.get("ProgramArguments")
        if not isinstance(actual_args, list) or not actual_args:
            return False
        expected_args = (
            list(program_arguments)
            if program_arguments is not None
            else _get_macos_autostart_arguments()
        )
        if actual_args != expected_args:
            return False
        if check_executable and not Path(expected_args[0]).exists():
            return False
        return True
    except Exception:
        log.exception("读取 macOS 登录自启动配置失败: %s", path)
        return False


def is_autostart_enabled() -> bool:
    if IS_MACOS:
        return is_macos_autostart_configured(check_executable=True)
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        ) as key:
            val, _ = winreg.QueryValueEx(key, APP_NAME)
            return bool(val)
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    if IS_MACOS:
        return write_macos_autostart(enabled)
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _get_autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        log.exception("设置开机自启动失败 (enabled=%s)", enabled)
        return False
