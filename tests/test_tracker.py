"""久坐提醒助手核心状态机、持久化与 Windows 监控接口测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import AppConfig, ConfigStore, DailyStats
from tracker import (
    ActivityKind,
    SitTracker,
    TrackerEvent,
    TrackerMode,
    TrackerViewState,
    format_duration_zh,
    format_mmss,
)
from win_monitor import MonitorSnapshot, SystemActivityMonitor, get_monitors


class TestSitTracker(unittest.TestCase):
    def _make_tracker(self, **cfg_kwargs) -> SitTracker:
        cfg = AppConfig(**cfg_kwargs).sanitize()
        stats = DailyStats()
        return SitTracker(cfg, stats)

    def test_input_and_video_combined_triggers_alert_at_40_minutes(self) -> None:
        tracker = self._make_tracker(sit_limit_minutes=40)
        input_snap = MonitorSnapshot(idle_input_seconds=1.0)
        video_snap = MonitorSnapshot(
            idle_input_seconds=60.0,
            video_active=True,
            video_reason="视频播放 (msedge.exe)",
        )

        # 25 分钟操控电脑
        for _ in range(25 * 60):
            events = tracker.tick(input_snap, dt=1.0)
            self.assertEqual(events, [])
        self.assertEqual(tracker.activity, ActivityKind.INPUT)
        self.assertAlmostEqual(tracker.session_input_seconds, 1500.0)

        # 14 分 59 秒看视频（不动键鼠）
        for _ in range(15 * 60 - 1):
            events = tracker.tick(video_snap, dt=1.0)
            self.assertEqual(events, [])
        self.assertEqual(tracker.activity, ActivityKind.VIDEO)
        self.assertEqual(tracker.mode, TrackerMode.MONITORING)

        # 第 40 分钟最后一秒触发大屏提醒
        events = tracker.tick(video_snap, dt=1.0)
        self.assertIn(TrackerEvent.SHOW_ALERT, events)
        self.assertEqual(tracker.mode, TrackerMode.ALERTING)
        self.assertAlmostEqual(tracker.sitting_seconds, 2400.0)
        self.assertAlmostEqual(tracker.session_input_seconds, 1500.0)
        self.assertAlmostEqual(tracker.session_video_seconds, 900.0)

    def test_video_grace_period_absorbs_quiet_scenes(self) -> None:
        tracker = self._make_tracker(video_grace_seconds=10)
        video_snap = MonitorSnapshot(idle_input_seconds=30.0, video_active=True, video_reason="视频播放 (vlc.exe)")
        quiet_snap = MonitorSnapshot(idle_input_seconds=35.0, video_active=False)

        tracker.tick(video_snap, dt=1.0)
        self.assertEqual(tracker.activity, ActivityKind.VIDEO)

        # 静音 8 秒仍在缓冲期内，继续计入看视频
        for _ in range(8):
            tracker.tick(quiet_snap, dt=1.0)
            self.assertEqual(tracker.activity, ActivityKind.VIDEO)
        self.assertAlmostEqual(tracker.sitting_seconds, 9.0)

        # 超过 10 秒静音缓冲后进入 IDLE
        for _ in range(3):
            tracker.tick(quiet_snap, dt=1.0)
        self.assertEqual(tracker.activity, ActivityKind.IDLE)
        self.assertAlmostEqual(tracker.sitting_seconds, 11.0)

    def test_away_resets_sitting_after_threshold(self) -> None:
        tracker = self._make_tracker(sit_limit_minutes=40, away_reset_seconds=120)
        active = MonitorSnapshot(idle_input_seconds=0.5)
        away = MonitorSnapshot(idle_input_seconds=40.0, video_active=False)

        for _ in range(600):
            tracker.tick(active, dt=1.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 600.0)

        # 离开 119 秒不重置，只暂停
        for _ in range(119):
            events = tracker.tick(away, dt=1.0)
            self.assertEqual(events, [])
        self.assertAlmostEqual(tracker.sitting_seconds, 600.0)

        # 第 120 秒自动重置久坐计时
        events = tracker.tick(away, dt=1.0)
        self.assertIn(TrackerEvent.AUTO_RESET_AWAY, events)
        self.assertAlmostEqual(tracker.sitting_seconds, 0.0)

    def test_locked_screen_ignores_video_and_counts_as_away(self) -> None:
        tracker = self._make_tracker(away_reset_seconds=60)
        active = MonitorSnapshot(idle_input_seconds=0.5)
        locked = MonitorSnapshot(idle_input_seconds=0.0, is_locked_or_away=True, video_active=True)

        for _ in range(100):
            tracker.tick(active, dt=1.0)

        for _ in range(59):
            tracker.tick(locked, dt=1.0)
            self.assertEqual(tracker.activity, ActivityKind.LOCKED)
        events = tracker.tick(locked, dt=1.0)
        self.assertIn(TrackerEvent.AUTO_RESET_AWAY, events)
        self.assertAlmostEqual(tracker.sitting_seconds, 0.0)

    def test_standing_countdown_1min_2min_and_completion(self) -> None:
        tracker = self._make_tracker(sit_limit_minutes=40, stand_countdown_minutes=2)
        tracker.sitting_seconds = 2400.0
        tracker.trigger_alert_now()
        self.assertEqual(tracker.mode, TrackerMode.ALERTING)

        # 启动 2 分钟倒计时，随后切换到 1 分钟
        tracker.start_standing(2)
        self.assertEqual(tracker.mode, TrackerMode.STANDING)
        self.assertAlmostEqual(tracker.standing_remaining, 120.0)

        tracker.set_standing_duration(1)
        self.assertAlmostEqual(tracker.standing_remaining, 60.0)

        away_snap = MonitorSnapshot(idle_input_seconds=20.0)
        for _ in range(59):
            events = tracker.tick(away_snap, dt=1.0)
            self.assertEqual(events, [])
        self.assertAlmostEqual(tracker.standing_remaining, 1.0)

        events = tracker.tick(away_snap, dt=1.0)
        self.assertIn(TrackerEvent.COUNTDOWN_DONE, events)
        self.assertEqual(tracker.mode, TrackerMode.MONITORING)
        self.assertAlmostEqual(tracker.sitting_seconds, 0.0)
        self.assertEqual(tracker.stats.completed_breaks, 1)
        self.assertAlmostEqual(tracker.stats.total_break_seconds, 60.0)

    def test_standing_activity_warning_and_optional_pause(self) -> None:
        tracker = self._make_tracker(stand_countdown_minutes=1, pause_countdown_on_activity=True)
        tracker.start_standing(1)

        away = MonitorSnapshot(idle_input_seconds=10.0)
        typing = MonitorSnapshot(idle_input_seconds=0.2)

        # 前 5 秒正常走（越过 4 秒起步缓冲）
        for _ in range(5):
            tracker.tick(away, dt=1.0)
        self.assertAlmostEqual(tracker.standing_remaining, 55.0)

        # 连续操作键鼠 3 秒触发提醒并暂停倒计时
        tracker.tick(typing, dt=1.0)
        tracker.tick(typing, dt=1.0)
        events = tracker.tick(typing, dt=1.0)
        self.assertIn(TrackerEvent.STANDING_ACTIVITY_WARNING, events)
        self.assertTrue(tracker.standing_warning)
        # 触发警告这一秒被暂停
        rem_when_paused = tracker.standing_remaining
        tracker.tick(typing, dt=1.0)
        self.assertAlmostEqual(tracker.standing_remaining, rem_when_paused)

    def test_snooze_flow(self) -> None:
        tracker = self._make_tracker(sit_limit_minutes=40, snooze_minutes=5)
        tracker.trigger_alert_now()
        tracker.snooze(5)
        self.assertEqual(tracker.mode, TrackerMode.SNOOZED)
        self.assertEqual(tracker.snooze_count, 1)

        active = MonitorSnapshot(idle_input_seconds=0.5)
        for _ in range(5 * 60 - 1):
            events = tracker.tick(active, dt=1.0)
            self.assertEqual(events, [])
        events = tracker.tick(active, dt=1.0)
        self.assertIn(TrackerEvent.SHOW_ALERT, events)
        self.assertEqual(tracker.mode, TrackerMode.ALERTING)

    def test_config_store_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = ConfigStore(Path(td))
            cfg = AppConfig(sit_limit_minutes=35, stand_countdown_minutes=3, detect_video=True)
            store.save_config(cfg)
            loaded = store.load_config()
            self.assertEqual(loaded.sit_limit_minutes, 35)
            self.assertEqual(loaded.stand_countdown_minutes, 3)
            self.assertTrue(loaded.detect_video)

            stats = DailyStats(total_active_seconds=1800, input_seconds=1200, video_seconds=600, completed_breaks=2)
            store.save_stats(stats)
            loaded_stats = store.load_stats()
            self.assertEqual(loaded_stats.completed_breaks, 2)
            self.assertAlmostEqual(loaded_stats.video_seconds, 600.0)

    def test_formatters_and_live_windows_probe(self) -> None:
        self.assertEqual(format_mmss(125), "02:05")
        self.assertEqual(format_duration_zh(45), "45 秒")
        self.assertEqual(format_duration_zh(2400), "40 分钟")
        self.assertEqual(format_duration_zh(3720), "1 小时 2 分钟")

        monitors = get_monitors()
        self.assertGreaterEqual(len(monitors), 1)
        self.assertTrue(monitors[0].is_primary)

        snap = SystemActivityMonitor().sample(AppConfig())
        self.assertIsInstance(snap, MonitorSnapshot)
        self.assertGreaterEqual(snap.idle_input_seconds, 0.0)


class ReadingModeTests(unittest.TestCase):
    """读书模式：纯计时，不依赖键鼠、视频、锁屏，也不做防偷懒暂停。"""

    def _make_reading_tracker(self, **cfg_kwargs) -> SitTracker:
        base = dict(
            reading_mode=True,
            sit_limit_minutes=40,
            away_reset_seconds=60,
            video_grace_seconds=10,
            snooze_minutes=2,
            stand_countdown_minutes=1,
        )
        base.update(cfg_kwargs)
        cfg = AppConfig(**base).sanitize()
        return SitTracker(cfg, DailyStats())

    def test_times_stably_through_locked_idle_and_video_signals(self) -> None:
        tracker = self._make_reading_tracker(away_reset_seconds=60)
        locked = MonitorSnapshot(
            idle_input_seconds=9999.0,
            is_locked_or_away=True,
            video_active=True,
            video_reason="锁屏前的视频",
        )
        # 连续 70 秒锁屏（远超离开清零阈值）：仍按秒累计，绝不进入 LOCKED / IDLE。
        for _ in range(70):
            self.assertEqual(tracker.tick(locked, dt=1.0), [])
            self.assertEqual(tracker.mode, TrackerMode.MONITORING)
            self.assertEqual(tracker.activity, ActivityKind.READING)
            self.assertEqual(tracker.activity_detail, "读书模式 · 纯计时")
            self.assertEqual(tracker.away_seconds, 0.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 70.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 70.0)
        self.assertAlmostEqual(tracker.stats.total_active_seconds, 70.0)
        self.assertAlmostEqual(tracker.session_input_seconds, 0.0)
        self.assertAlmostEqual(tracker.session_video_seconds, 0.0)
        self.assertAlmostEqual(tracker.stats.input_seconds, 0.0)
        self.assertAlmostEqual(tracker.stats.video_seconds, 0.0)
        self.assertEqual(tracker.video_grace_remaining, 0.0)

        # 无操作、视频播放、正常空闲三种信号都不影响读书计时。
        for snap in (
            MonitorSnapshot(idle_input_seconds=999.0, video_active=False),
            MonitorSnapshot(idle_input_seconds=999.0, video_active=True, video_reason="正在播放"),
            MonitorSnapshot(idle_input_seconds=0.0),
        ):
            for _ in range(10):
                self.assertEqual(tracker.tick(snap, dt=1.0), [])
            self.assertEqual(tracker.activity, ActivityKind.READING)
            self.assertEqual(tracker.away_seconds, 0.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 100.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 100.0)
        self.assertAlmostEqual(tracker.session_input_seconds, 0.0)
        self.assertAlmostEqual(tracker.session_video_seconds, 0.0)

    def test_fractional_dt_and_fractional_counters_are_accumulated(self) -> None:
        tracker = self._make_reading_tracker(sit_limit_minutes=40)
        idle = MonitorSnapshot(idle_input_seconds=500.0)
        for _ in range(4):
            tracker.tick(idle, dt=0.25)
        self.assertAlmostEqual(tracker.sitting_seconds, 1.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 1.0)
        self.assertAlmostEqual(tracker.stats.total_active_seconds, 1.0)

    def test_alert_and_snooze_expire_by_pure_time(self) -> None:
        tracker = self._make_reading_tracker(sit_limit_minutes=1, snooze_minutes=2)
        locked = MonitorSnapshot(idle_input_seconds=999.0, is_locked_or_away=True, video_active=True)
        for _ in range(59):
            self.assertEqual(tracker.tick(locked, dt=1.0), [])
        self.assertEqual(tracker.mode, TrackerMode.MONITORING)

        events = tracker.tick(locked, dt=1.0)
        self.assertIn(TrackerEvent.SHOW_ALERT, events)
        self.assertEqual(tracker.mode, TrackerMode.ALERTING)
        self.assertAlmostEqual(tracker.sitting_seconds, 60.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 60.0)

        tracker.snooze(2)
        self.assertEqual(tracker.mode, TrackerMode.SNOOZED)
        self.assertAlmostEqual(tracker.snooze_remaining, 120.0)
        # 推迟期间即使锁屏，也按纯时间倒计时；累计专注时长继续增长。
        for _ in range(119):
            self.assertEqual(tracker.tick(locked, dt=1.0), [])
            self.assertEqual(tracker.mode, TrackerMode.SNOOZED)
        self.assertAlmostEqual(tracker.snooze_remaining, 1.0)
        events = tracker.tick(locked, dt=1.0)
        self.assertIn(TrackerEvent.SHOW_ALERT, events)
        self.assertEqual(tracker.mode, TrackerMode.ALERTING)
        self.assertAlmostEqual(tracker.session_reading_seconds, 180.0)
        self.assertEqual(tracker.away_seconds, 0.0)
        self.assertNotIn(TrackerEvent.AUTO_RESET_AWAY, events)

    def test_manual_pause_resume_and_reset(self) -> None:
        tracker = self._make_reading_tracker()
        active = MonitorSnapshot(idle_input_seconds=0.2)
        for _ in range(10):
            tracker.tick(active, dt=1.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 10.0)

        tracker.pause()
        self.assertEqual(tracker.mode, TrackerMode.PAUSED)
        self.assertEqual(tracker.activity, ActivityKind.PAUSED)
        for _ in range(5):
            self.assertEqual(tracker.tick(active, dt=1.0), [])
        self.assertAlmostEqual(tracker.sitting_seconds, 10.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 10.0)

        tracker.resume()
        self.assertEqual(tracker.mode, TrackerMode.MONITORING)
        self.assertEqual(tracker.activity, ActivityKind.READING)
        tracker.tick(MonitorSnapshot(is_locked_or_away=True, idle_input_seconds=999.0), dt=1.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 11.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 11.0)

        tracker.reset_sitting()
        self.assertEqual(tracker.mode, TrackerMode.MONITORING)
        self.assertEqual(tracker.activity, ActivityKind.READING)
        self.assertAlmostEqual(tracker.sitting_seconds, 0.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 0.0)
        self.assertAlmostEqual(tracker.session_input_seconds, 0.0)
        self.assertAlmostEqual(tracker.session_video_seconds, 0.0)
        self.assertEqual(tracker.away_seconds, 0.0)

    def test_standing_countdown_is_pure_time_without_activity_warning(self) -> None:
        tracker = self._make_reading_tracker(
            stand_countdown_minutes=1, pause_countdown_on_activity=True
        )
        tracker.session_reading_seconds = 25.0
        tracker.start_standing(1)
        typing = MonitorSnapshot(idle_input_seconds=0.1)

        events: list[TrackerEvent] = []
        for _ in range(10):
            events += tracker.tick(typing, dt=1.0)
        self.assertNotIn(TrackerEvent.STANDING_ACTIVITY_WARNING, events)
        self.assertFalse(tracker.standing_warning)
        self.assertAlmostEqual(tracker.standing_remaining, 50.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 25.0)

        # 即使锁屏或持续操作键鼠，倒计时也按 dt 一秒不差地推进。
        locked = MonitorSnapshot(idle_input_seconds=0.0, is_locked_or_away=True)
        for _ in range(49):
            ev = tracker.tick(locked if _ % 2 else typing, dt=1.0)
            self.assertNotIn(TrackerEvent.STANDING_ACTIVITY_WARNING, ev)
            self.assertNotIn(TrackerEvent.COUNTDOWN_DONE, ev)
        self.assertAlmostEqual(tracker.standing_remaining, 1.0)
        events = tracker.tick(typing, dt=1.0)
        self.assertIn(TrackerEvent.COUNTDOWN_DONE, events)
        self.assertNotIn(TrackerEvent.STANDING_ACTIVITY_WARNING, events)
        self.assertEqual(tracker.mode, TrackerMode.MONITORING)
        self.assertEqual(tracker.activity, ActivityKind.READING)
        self.assertEqual(tracker.stats.completed_breaks, 1)

    def test_apply_config_switches_modes_smoothly(self) -> None:
        cfg = AppConfig(
            reading_mode=False,
            sit_limit_minutes=40,
            video_grace_seconds=10,
            away_reset_seconds=60,
        ).sanitize()
        tracker = SitTracker(cfg, DailyStats())
        active = MonitorSnapshot(idle_input_seconds=0.5)
        for _ in range(100):
            tracker.tick(active, dt=1.0)
        tracker.tick(
            MonitorSnapshot(idle_input_seconds=60.0, video_active=True, video_reason="视频播放 (test.exe)"),
            dt=1.0,
        )
        tracker.tick(MonitorSnapshot(idle_input_seconds=70.0), dt=1.0)
        self.assertEqual(tracker.activity, ActivityKind.VIDEO)
        self.assertGreater(tracker.video_grace_remaining, 0.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 102.0)

        # 常规 → 读书：清掉旧感知缓冲，但不清空已累计的久坐进度。
        reading_cfg = AppConfig(
            reading_mode=True,
            sit_limit_minutes=40,
            video_grace_seconds=10,
            away_reset_seconds=60,
        ).sanitize()
        tracker.apply_config(reading_cfg)
        self.assertTrue(tracker.reading_mode)
        self.assertEqual(tracker.activity, ActivityKind.READING)
        self.assertEqual(tracker.away_seconds, 0.0)
        self.assertEqual(tracker.video_grace_remaining, 0.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 102.0)
        for _ in range(5):
            tracker.tick(MonitorSnapshot(idle_input_seconds=999.0, is_locked_or_away=True), dt=1.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 107.0)
        self.assertAlmostEqual(tracker.session_reading_seconds, 5.0)

        # 读书 → 常规：同样保留进度，重置离开与视频缓冲后恢复正常感知。
        normal_cfg = AppConfig(
            reading_mode=False,
            sit_limit_minutes=40,
            video_grace_seconds=10,
            away_reset_seconds=60,
        ).sanitize()
        tracker.apply_config(normal_cfg)
        self.assertFalse(tracker.reading_mode)
        self.assertEqual(tracker.away_seconds, 0.0)
        self.assertEqual(tracker.video_grace_remaining, 0.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 107.0)
        tracker.tick(MonitorSnapshot(idle_input_seconds=999.0), dt=1.0)
        self.assertEqual(tracker.activity, ActivityKind.IDLE)
        self.assertAlmostEqual(tracker.away_seconds, 1.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 107.0)
        tracker.tick(active, dt=1.0)
        self.assertEqual(tracker.activity, ActivityKind.INPUT)
        self.assertAlmostEqual(tracker.sitting_seconds, 108.0)

    def test_switching_while_snoozed_keeps_snooze_countdown(self) -> None:
        tracker = self._make_reading_tracker(snooze_minutes=3)
        tracker.snooze(3)
        tracker.tick(MonitorSnapshot(is_locked_or_away=True), dt=10.0)
        tracker.tick(MonitorSnapshot(is_locked_or_away=True), dt=10.0)
        self.assertAlmostEqual(tracker.snooze_remaining, 160.0)

        cfg = AppConfig(snooze_minutes=3, reading_mode=False).sanitize()
        tracker.apply_config(cfg)
        self.assertEqual(tracker.mode, TrackerMode.SNOOZED)
        self.assertAlmostEqual(tracker.snooze_remaining, 160.0)
        self.assertAlmostEqual(tracker.sitting_seconds, 20.0)
        self.assertEqual(tracker.away_seconds, 0.0)

    def test_config_store_persists_reading_mode(self) -> None:
        self.assertFalse(AppConfig().reading_mode)
        self.assertIs(AppConfig().sanitize().reading_mode, False)
        self.assertIs(AppConfig(reading_mode=1).sanitize().reading_mode, True)  # type: ignore[arg-type]
        with tempfile.TemporaryDirectory() as td:
            store = ConfigStore(Path(td))
            store.save_config(AppConfig(reading_mode=True))
            raw = json.loads(store.config_path.read_text(encoding="utf-8"))
            self.assertIs(raw["reading_mode"], True)
            self.assertTrue(store.load_config().reading_mode)
            store.save_config(AppConfig(reading_mode=False))
            self.assertFalse(store.load_config().reading_mode)

            # 旧配置没有 reading_mode 字段时，应平滑迁移为关闭状态。
            store.config_path.write_text(
                json.dumps({"sit_limit_minutes": 45, "immersive_mode": False}), encoding="utf-8"
            )
            migrated = store.load_config()
            self.assertFalse(migrated.reading_mode)
            self.assertEqual(migrated.sit_limit_minutes, 45)

    def test_snapshot_view_exposes_reading_fields_with_backward_compatible_defaults(self) -> None:
        tracker = self._make_reading_tracker()
        tracker.tick(MonitorSnapshot(is_locked_or_away=True), dt=12.0)
        view = tracker.snapshot_view()
        self.assertTrue(view.reading_mode)
        self.assertAlmostEqual(view.session_reading_seconds, 12.0)
        self.assertEqual(view.activity, ActivityKind.READING)

        legacy = TrackerViewState(
            TrackerMode.MONITORING, ActivityKind.IDLE, "暂时离开", 0, 2400, 0, 0, 0, 120, 0, 0, 0, 120, False
        )
        self.assertFalse(legacy.reading_mode)
        self.assertAlmostEqual(legacy.session_reading_seconds, 0.0)


if __name__ == "__main__":
    unittest.main()
