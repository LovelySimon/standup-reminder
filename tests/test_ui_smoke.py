"""可选的 GUI 冒烟测试：需要桌面会话，设置 RUN_GUI_TESTS=1 后运行。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@unittest.skipUnless(
    os.environ.get("RUN_GUI_TESTS") == "1",
    "GUI 冒烟测试需要桌面会话，设置 RUN_GUI_TESTS=1 启用",
)
class TestGuiSmoke(unittest.TestCase):
    def test_dashboard_overlay_and_tray_flow(self) -> None:
        from system_monitor import MonitorSnapshot, enable_high_dpi
        from tracker import TrackerMode

        enable_high_dpi()
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"STANDUP_REMINDER_DATA_DIR": td}):
                from main import StandUpApp

                app = StandUpApp(start_minimized=True, sit_override=30)
                try:
                    app.config.play_sound = False
                    app.root.update()
                    app.tray.start()
                    app.root.update()
                    self.assertTrue(app.tray.is_active, "托盘/菜单栏图标未能启动")
                    if sys.platform == "darwin":
                        from AppKit import NSApp

                        for selector in (
                            "openDashboard:",
                            "testAlert:",
                            "standNow:",
                            "togglePause:",
                            "resetSitting:",
                            "toggleAutostart:",
                            "openLogs:",
                            "checkUpdate:",
                            "quitApp:",
                            "menuWillOpen:",
                        ):
                            self.assertTrue(app.tray._target.respondsToSelector_(selector))
                        open_item = next(
                            item
                            for item in app.tray._menu.itemArray()
                            if str(item.title()) == "打开控制面板"
                        )
                        self.assertTrue(
                            NSApp.sendAction_to_from_(
                                open_item.action(), open_item.target(), open_item
                            )
                        )
                        app.root.update()
                        self.assertTrue(app.dashboard.is_visible)

                    # 大屏提醒 -> 键盘确认 -> 站立倒计时 -> Esc 提前结束
                    app._trigger_alert_now()
                    app.root.update()
                    self.assertTrue(app.overlay.is_visible)
                    self.assertEqual(app.tracker.mode, TrackerMode.ALERTING)
                    primary = app.overlay._primary_win
                    self.assertIsNotNone(primary)
                    if sys.platform == "darwin":
                        # 无边框覆盖层必须真正成为 key window，键盘快捷键才会生效
                        from AppKit import NSApp

                        self.assertEqual(str(NSApp.keyWindow().title()), "StandUpReminderOverlay0")
                    primary.focus_force()
                    app.root.update()
                    primary.event_generate("<Return>")
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.STANDING)
                    self.assertTrue(app.overlay.is_visible)

                    primary.event_generate("<Escape>")
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.MONITORING)
                    self.assertFalse(app.overlay.is_visible)

                    # 主控面板可显示，按钮回调触发的重置/暂停逻辑正常
                    app._open_dashboard()
                    app.root.update()
                    self.assertTrue(app.dashboard.is_visible)
                    if sys.platform == "darwin":
                        # 隐藏到菜单栏后，点击 Dock 图标应能重新显示主控面板
                        app.dashboard.hide_to_tray()
                        app.root.update()
                        self.assertFalse(app.dashboard.is_visible)
                        app.root.tk.call("tk::mac::ReopenApplication")
                        app.root.update()
                        self.assertTrue(app.dashboard.is_visible)
                    app._toggle_pause()
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.PAUSED)
                    app._toggle_pause()
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.MONITORING)

                    # 模拟活动采样推进状态机：达到阈值后真实走 _tick 触发提醒
                    app._latest_snapshot = MonitorSnapshot(idle_input_seconds=0.1)
                    app.tracker.sitting_seconds = app.tracker.sit_limit_seconds - 0.05
                    app._last_tick_time = time.monotonic() - 1.0
                    app._tick()
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.ALERTING)
                    self.assertTrue(app.overlay.is_visible)

                    # 推迟提醒 -> 自动隐藏覆盖层
                    app._snooze()
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.SNOOZED)
                    self.assertFalse(app.overlay.is_visible)

                    # 站立倒计时走到 0 -> 完成事件、统计累加并展示完成视图
                    app._reset_sitting()
                    app._start_standing(1)
                    app.root.update()
                    app.tracker.standing_remaining = 0.2
                    app._latest_snapshot = MonitorSnapshot(idle_input_seconds=20.0)
                    app._last_tick_time = time.monotonic() - 1.0
                    breaks_before = app.stats.completed_breaks
                    app._tick()
                    app.root.update()
                    self.assertEqual(app.tracker.mode, TrackerMode.MONITORING)
                    self.assertEqual(app.stats.completed_breaks, breaks_before + 1)
                    self.assertTrue(app.overlay.is_visible)
                finally:
                    app.quit()

                data_dir = Path(td)
                self.assertTrue((data_dir / "config.json").exists())
                self.assertTrue((data_dir / "tray_icon.png" if sys.platform == "darwin" else data_dir / "tray_icon.ico").exists())


if __name__ == "__main__":
    unittest.main()
