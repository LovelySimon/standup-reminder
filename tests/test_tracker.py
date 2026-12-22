"""久坐提醒助手核心状态机、持久化与 Windows 监控接口测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import AppConfig, ConfigStore, DailyStats
from tracker import ActivityKind, SitTracker, TrackerEvent, TrackerMode, format_duration_zh, format_mmss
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


if __name__ == "__main__":
    unittest.main()
