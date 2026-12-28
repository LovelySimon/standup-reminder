"""久坐提醒核心状态机（与 GUI/OS 解耦，便于精确测试）。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from config import AppConfig, DailyStats
from win_monitor import MonitorSnapshot


class TrackerMode(str, Enum):
    MONITORING = "monitoring"
    PAUSED = "paused"
    ALERTING = "alerting"
    STANDING = "standing"
    SNOOZED = "snoozed"


class ActivityKind(str, Enum):
    INPUT = "input"
    VIDEO = "video"
    READING = "reading"
    IDLE = "idle"
    LOCKED = "locked"
    PAUSED = "paused"


class TrackerEvent(str, Enum):
    SHOW_ALERT = "show_alert"
    COUNTDOWN_DONE = "countdown_done"
    AUTO_RESET_AWAY = "auto_reset_away"
    STANDING_ACTIVITY_WARNING = "standing_activity_warning"


@dataclass
class TrackerViewState:
    mode: TrackerMode
    activity: ActivityKind
    activity_detail: str
    sitting_seconds: float
    sit_limit_seconds: float
    session_input_seconds: float
    session_video_seconds: float
    away_seconds: float
    away_reset_seconds: float
    snooze_remaining: float
    snooze_count: int
    standing_remaining: float
    standing_target: float
    standing_warning: bool
    reading_mode: bool = False
    session_reading_seconds: float = 0.0


class SitTracker:
    """管理久坐计时、看视频识别、离开自动清零、推迟提醒与站立倒计时。"""

    def __init__(self, config: AppConfig, stats: DailyStats) -> None:
        self.config = config
        self.stats = stats

        self.mode: TrackerMode = TrackerMode.MONITORING
        self.activity: ActivityKind = ActivityKind.IDLE
        self.activity_detail: str = "等待检测"

        self.sitting_seconds: float = 0.0
        self.session_input_seconds: float = 0.0
        self.session_video_seconds: float = 0.0
        self.reading_mode: bool = bool(getattr(config, "reading_mode", False))
        self.session_reading_seconds: float = 0.0
        if self.reading_mode:
            self.activity = ActivityKind.READING
            self.activity_detail = "读书模式 · 纯计时"
        self.away_seconds: float = 0.0
        self.video_grace_remaining: float = 0.0
        self._last_video_reason: str = ""

        self.snooze_remaining: float = 0.0
        self.snooze_count: int = 0

        self.standing_target: float = float(config.stand_countdown_minutes * 60)
        self.standing_remaining: float = 0.0
        self.standing_elapsed: float = 0.0
        self._standing_cheat_seconds: float = 0.0
        self.standing_warning: bool = False

    @property
    def sit_limit_seconds(self) -> float:
        return float(self.config.sit_limit_minutes * 60)

    def apply_config(self, config: AppConfig) -> None:
        self.config = config
        self._sync_reading_mode()
        if self.reading_mode and self.mode in (TrackerMode.MONITORING, TrackerMode.SNOOZED):
            self.activity = ActivityKind.READING
            self.activity_detail = "读书模式 · 纯计时"
        if self.mode != TrackerMode.STANDING:
            self.standing_target = float(config.stand_countdown_minutes * 60)

    def _sync_reading_mode(self) -> None:
        """同步读书模式开关；切换瞬间清掉旧感知状态，但保留已累计的久坐进度。"""
        enabled = bool(getattr(self.config, "reading_mode", False))
        if enabled == self.reading_mode:
            return
        self.reading_mode = enabled
        self.away_seconds = 0.0
        self.video_grace_remaining = 0.0
        self._last_video_reason = ""
        self._standing_cheat_seconds = 0.0
        self.standing_warning = False
        if self.mode in (TrackerMode.MONITORING, TrackerMode.SNOOZED):
            if enabled:
                self.activity = ActivityKind.READING
                self.activity_detail = "读书模式 · 纯计时"
            else:
                self.activity = ActivityKind.IDLE
                self.activity_detail = "已切换常规监控"

    def pause(self) -> None:
        if self.mode in (TrackerMode.MONITORING, TrackerMode.SNOOZED):
            self.mode = TrackerMode.PAUSED
            self.activity = ActivityKind.PAUSED
            self.activity_detail = "已暂停计时" if self.reading_mode else "监控已暂停"

    def resume(self) -> None:
        if self.mode == TrackerMode.PAUSED:
            self.mode = TrackerMode.MONITORING
            self.away_seconds = 0.0
            if self.reading_mode:
                self.activity = ActivityKind.READING
                self.activity_detail = "读书模式 · 纯计时"
            else:
                self.activity = ActivityKind.IDLE
                self.activity_detail = "已恢复监控"

    def toggle_pause(self) -> bool:
        if self.mode == TrackerMode.PAUSED:
            self.resume()
            return False
        self.pause()
        return True

    def reset_sitting(self) -> None:
        self.sitting_seconds = 0.0
        self.session_input_seconds = 0.0
        self.session_video_seconds = 0.0
        self.session_reading_seconds = 0.0
        self.away_seconds = 0.0
        self.video_grace_remaining = 0.0
        self.snooze_remaining = 0.0
        self.snooze_count = 0
        if self.mode in (TrackerMode.ALERTING, TrackerMode.SNOOZED, TrackerMode.STANDING):
            self.mode = TrackerMode.MONITORING
        self.standing_remaining = 0.0
        self.standing_elapsed = 0.0
        self.standing_warning = False
        if self.reading_mode and self.mode == TrackerMode.MONITORING:
            self.activity = ActivityKind.READING
            self.activity_detail = "读书模式 · 纯计时"

    def trigger_alert_now(self) -> None:
        """手动立即触发大屏提醒（便于预览或主动休息）。"""
        self.mode = TrackerMode.ALERTING

    def snooze(self, minutes: int | None = None) -> None:
        dur = minutes if minutes is not None else self.config.snooze_minutes
        self.snooze_remaining = float(max(1, dur) * 60)
        self.snooze_count += 1
        self.stats.snooze_count += 1
        self.away_seconds = 0.0
        self.mode = TrackerMode.SNOOZED

    def start_standing(self, minutes: int | None = None) -> None:
        dur = minutes if minutes is not None else self.config.stand_countdown_minutes
        self.standing_target = float(max(1, dur) * 60)
        self.standing_remaining = self.standing_target
        self.standing_elapsed = 0.0
        self._standing_cheat_seconds = 0.0
        self.standing_warning = False
        self.mode = TrackerMode.STANDING

    def set_standing_duration(self, minutes: int) -> None:
        """在站立倒计时进行中切换时长（1/2/3/5 分钟）。"""
        new_target = float(max(1, minutes) * 60)
        self.standing_target = new_target
        self.standing_remaining = new_target
        self.standing_elapsed = 0.0
        self._standing_cheat_seconds = 0.0
        self.standing_warning = False
        if self.mode != TrackerMode.STANDING:
            self.mode = TrackerMode.STANDING

    def extend_standing(self, extra_seconds: int = 60) -> None:
        if self.mode == TrackerMode.STANDING:
            self.standing_target += extra_seconds
            self.standing_remaining += extra_seconds

    def finish_standing_early(self, count_as_completed: bool = False) -> None:
        """提前结束站立倒计时。若已经站立超过 30 秒则默认记录本次休息。"""
        actual_stood = max(0.0, self.standing_target - self.standing_remaining)
        if count_as_completed or actual_stood >= 30.0:
            self.stats.completed_breaks += 1
            self.stats.total_break_seconds += actual_stood
        self.reset_sitting()

    def tick(self, snap: MonitorSnapshot, dt: float = 1.0) -> list[TrackerEvent]:
        """推进状态机 dt 秒并返回需要 UI 响应的事件列表。"""
        events: list[TrackerEvent] = []
        self.stats.ensure_today()
        self._sync_reading_mode()

        if self.mode == TrackerMode.PAUSED:
            self.activity = ActivityKind.PAUSED
            self.activity_detail = "已暂停计时" if self.reading_mode else "监控已暂停"
            return events

        if self.mode == TrackerMode.ALERTING:
            return events

        if self.mode == TrackerMode.STANDING:
            self.standing_elapsed += dt
            if self.reading_mode:
                # 读书模式是纯粹倒计时：不读键鼠信号，不警告，也不因活动暂停。
                self._standing_cheat_seconds = 0.0
                self.standing_warning = False
            else:
                # 启动后给 4 秒缓冲，避免点击按钮后手刚离开鼠标误触发提醒
                user_operating = (
                    not snap.is_locked_or_away
                    and self.standing_elapsed > 4.0
                    and snap.idle_input_seconds < 1.5
                )
                if user_operating:
                    self._standing_cheat_seconds += dt
                    if self._standing_cheat_seconds >= 3.0:
                        if not self.standing_warning:
                            events.append(TrackerEvent.STANDING_ACTIVITY_WARNING)
                        self.standing_warning = True
                else:
                    self._standing_cheat_seconds = 0.0
                    self.standing_warning = False

            if not (self.standing_warning and self.config.pause_countdown_on_activity):
                self.standing_remaining = max(0.0, self.standing_remaining - dt)

            if self.standing_remaining <= 0.0:
                self.stats.completed_breaks += 1
                self.stats.total_break_seconds += self.standing_target
                self.reset_sitting()
                events.append(TrackerEvent.COUNTDOWN_DONE)
            return events

        if self.reading_mode:
            # 读书模式 · 纯计时：忽略锁屏、空闲、视频与视频缓冲，绝不触发离开清零。
            self.activity = ActivityKind.READING
            self.activity_detail = "读书模式 · 纯计时"
            self.away_seconds = 0.0
            self.video_grace_remaining = 0.0
            self.sitting_seconds += dt
            self.session_reading_seconds += dt
            self.stats.total_active_seconds += dt
            if self.mode == TrackerMode.MONITORING:
                if self.sitting_seconds >= self.sit_limit_seconds:
                    self.mode = TrackerMode.ALERTING
                    events.append(TrackerEvent.SHOW_ALERT)
            elif self.mode == TrackerMode.SNOOZED:
                self.snooze_remaining = max(0.0, self.snooze_remaining - dt)
                if self.snooze_remaining <= 0.0:
                    self.mode = TrackerMode.ALERTING
                    events.append(TrackerEvent.SHOW_ALERT)
            return events

        # MONITORING 或 SNOOZED 状态：识别当前活动类型
        if snap.is_locked_or_away:
            self.activity = ActivityKind.LOCKED
            self.activity_detail = "锁屏 / 离开电脑"
            self.video_grace_remaining = 0.0
        elif snap.idle_input_seconds <= self.config.input_active_window_seconds:
            self.activity = ActivityKind.INPUT
            self.activity_detail = "正在操控电脑"
            self.video_grace_remaining = 0.0
        elif self.config.detect_video and snap.video_active:
            self.activity = ActivityKind.VIDEO
            self._last_video_reason = snap.video_reason or "正在观看视频"
            self.activity_detail = self._last_video_reason
            self.video_grace_remaining = float(self.config.video_grace_seconds)
        elif self.config.detect_video and self.video_grace_remaining > 0.0:
            self.video_grace_remaining = max(0.0, self.video_grace_remaining - dt)
            self.activity = ActivityKind.VIDEO
            self.activity_detail = self._last_video_reason or "正在观看视频"
        else:
            self.activity = ActivityKind.IDLE
            self.activity_detail = "暂时离开 / 无操作"

        if self.activity in (ActivityKind.INPUT, ActivityKind.VIDEO):
            self.away_seconds = 0.0
            self.sitting_seconds += dt
            self.stats.total_active_seconds += dt
            if self.activity == ActivityKind.INPUT:
                self.session_input_seconds += dt
                self.stats.input_seconds += dt
            else:
                self.session_video_seconds += dt
                self.stats.video_seconds += dt

            if self.mode == TrackerMode.MONITORING and self.sitting_seconds >= self.sit_limit_seconds:
                self.mode = TrackerMode.ALERTING
                events.append(TrackerEvent.SHOW_ALERT)
            elif self.mode == TrackerMode.SNOOZED:
                self.snooze_remaining = max(0.0, self.snooze_remaining - dt)
                if self.snooze_remaining <= 0.0:
                    self.mode = TrackerMode.ALERTING
                    events.append(TrackerEvent.SHOW_ALERT)
        else:
            self.away_seconds += dt
            if self.away_seconds >= self.config.away_reset_seconds:
                had_progress = self.sitting_seconds > 0.0 or self.mode == TrackerMode.SNOOZED
                if had_progress:
                    self.reset_sitting()
                    events.append(TrackerEvent.AUTO_RESET_AWAY)

        return events

    def snapshot_view(self) -> TrackerViewState:
        return TrackerViewState(
            mode=self.mode,
            activity=self.activity,
            activity_detail=self.activity_detail,
            sitting_seconds=self.sitting_seconds,
            sit_limit_seconds=self.sit_limit_seconds,
            session_input_seconds=self.session_input_seconds,
            session_video_seconds=self.session_video_seconds,
            away_seconds=self.away_seconds,
            away_reset_seconds=float(self.config.away_reset_seconds),
            snooze_remaining=self.snooze_remaining,
            snooze_count=self.snooze_count,
            standing_remaining=self.standing_remaining,
            standing_target=self.standing_target,
            standing_warning=self.standing_warning,
            reading_mode=self.reading_mode,
            session_reading_seconds=self.session_reading_seconds,
        )


def format_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


def format_duration_zh(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours} 小时 {mins} 分钟"
    if mins > 0:
        return f"{mins} 分钟"
    return f"{secs} 秒"
