"""配置管理、每日统计持久化与 Windows 开机自启。"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from logger import get_logger

log = get_logger("config")

APP_NAME = "StandUpReminder"
APP_TITLE = "久坐提醒助手"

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
    immersive_mode: bool = False
    reading_mode: bool = False
    window_width: int = 1120
    window_height: int = 760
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
        self.immersive_mode = bool(self.immersive_mode)
        self.reading_mode = bool(self.reading_mode)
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
    """源码运行时使用项目内 data/；打包为 .exe 安装后使用 %LOCALAPPDATA%\\StandUpReminder\\，避免安装目录只读或临时目录丢失。"""
    if getattr(sys, "frozen", False):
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


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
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
    if sys.platform != "win32":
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
