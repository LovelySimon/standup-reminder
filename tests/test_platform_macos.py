"""跨平台工具与 macOS 原生监控/自启动适配测试。"""

from __future__ import annotations

import os
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import (
    MACOS_LAUNCH_AGENT_LABEL,
    AppConfig,
    _get_macos_autostart_arguments,
    build_macos_autostart_plist,
    get_default_data_dir,
    is_macos_autostart_configured,
    write_macos_autostart,
)
from platform_support import pick_release_asset, tk_geometry


class TestPlatformSupport(unittest.TestCase):
    def test_tk_geometry_converts_negative_screen_coordinates(self) -> None:
        # 主屏 1920x1080，副屏位于左侧 -1512..0、顶部 0
        self.assertEqual(tk_geometry(0, 0, 1920, 1080, 1920, 1080), "1920x1080+0+0")
        self.assertEqual(tk_geometry(-1512, 0, 1512, 982, 1920, 1080), "1512x982-1920+0")
        # 副屏位于主屏上方时 y 为负，需要换算成距底边偏移
        self.assertEqual(tk_geometry(0, -900, 1600, 900, 1920, 1080), "1600x900+0-1080")

    def test_release_asset_selection_per_platform(self) -> None:
        assets = [
            {"name": "StandUpReminder_Setup_v1.2.0.exe"},
            {"name": "portable.exe"},
            {"name": "StandUpReminder-v1.2.0-macOS-arm64.zip"},
            {"name": "StandUpReminder-v1.2.0-macOS-arm64.dmg"},
        ]
        self.assertEqual(
            pick_release_asset(assets, "windows")["name"],
            "StandUpReminder_Setup_v1.2.0.exe",
        )
        self.assertEqual(
            pick_release_asset(assets, "macos", arch="arm64")["name"],
            "StandUpReminder-v1.2.0-macOS-arm64.dmg",
        )
        self.assertIsNone(pick_release_asset(assets[2:], "windows"))
        self.assertIsNone(pick_release_asset([assets[0]], "macos"))
        self.assertIsNone(pick_release_asset(assets, "macos", arch="x86_64"))
        universal = {"name": "StandUpReminder-v1.2.0-macOS-universal.dmg"}
        self.assertEqual(
            pick_release_asset([assets[2], universal], "macos", arch="x86_64")["name"],
            "StandUpReminder-v1.2.0-macOS-universal.dmg",
        )

    def test_data_dir_can_be_overridden_for_tests(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"STANDUP_REMINDER_DATA_DIR": td}):
                self.assertEqual(get_default_data_dir(), Path(td))


@unittest.skipUnless(sys.platform == "darwin", "macOS-only tests")
class TestMacAutostart(unittest.TestCase):
    def test_autostart_keeps_venv_python_path(self) -> None:
        arguments = _get_macos_autostart_arguments()
        self.assertEqual(arguments[0], str(Path(sys.executable).absolute()))
        self.assertIn("--minimized", arguments)

    def test_launch_agent_plist_roundtrip(self) -> None:
        arguments = ["/Applications/StandUpReminder.app/Contents/MacOS/StandUpReminder", "--minimized"]
        raw = build_macos_autostart_plist(arguments)
        payload = plistlib.loads(raw)
        self.assertEqual(payload["Label"], MACOS_LAUNCH_AGENT_LABEL)
        self.assertEqual(payload["ProgramArguments"], arguments)
        self.assertTrue(payload["RunAtLoad"])

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "com.standupreminder.app.plist"
            self.assertTrue(write_macos_autostart(True, path, arguments))
            self.assertTrue(path.exists())
            self.assertTrue(is_macos_autostart_configured(path, program_arguments=arguments))
            self.assertFalse(
                is_macos_autostart_configured(
                    path,
                    program_arguments=["/Applications/Old/StandUpReminder", "--minimized"],
                )
            )
            loaded = plistlib.loads(path.read_bytes())
            self.assertEqual(loaded["ProgramArguments"], arguments)

            self.assertTrue(write_macos_autostart(False, path))
            self.assertFalse(path.exists())
            self.assertFalse(is_macos_autostart_configured(path, program_arguments=arguments))


@unittest.skipUnless(sys.platform == "darwin", "macOS-only tests")
class TestMacMonitor(unittest.TestCase):
    @staticmethod
    def _make_monitor(
        *,
        sessions=(),
        master_peak: float = 0.0,
        supported: bool = True,
        foreground=("com.example.editor", "Editor", "notes.md", False),
        locked: bool = False,
        idle: float = 1.0,
    ):
        import mac_monitor

        class _FakeAudioProbe:
            process_api_supported = supported

            def sample(self):
                return list(sessions), master_peak

        return mac_monitor.SystemActivityMonitor(
            audio_probe=_FakeAudioProbe(),
            frontmost_provider=lambda: (
                1001,
                foreground[0],
                foreground[1],
                foreground[2],
                foreground[3],
            ),
            locked_provider=lambda: locked,
            idle_provider=lambda: idle,
        )

    def test_bundle_normalization_and_display_names(self) -> None:
        import mac_monitor

        self.assertEqual(
            mac_monitor._canonical_bundle_id("com.google.Chrome.helper"),
            "com.google.chrome",
        )
        self.assertEqual(
            mac_monitor._canonical_bundle_id("com.google.Chrome.helper.renderer"),
            "com.google.chrome",
        )
        self.assertEqual(
            mac_monitor._canonical_bundle_id("com.apple.WebKit.GPU"),
            "com.apple.webkit",
        )
        self.assertEqual(
            mac_monitor._canonical_bundle_id("com.tencent.xinWeChat.xplayer"),
            "com.tencent.xinwechat",
        )
        self.assertEqual(mac_monitor._friendly_app_name("com.google.chrome"), "Google Chrome")
        self.assertEqual(mac_monitor._friendly_app_name("com.spotify.client"), "Spotify")

    def test_live_monitor_probe_returns_expected_types(self) -> None:
        import mac_monitor

        monitors = mac_monitor.get_monitors()
        self.assertGreaterEqual(len(monitors), 1)
        self.assertTrue(monitors[0].is_primary)
        self.assertGreater(monitors[0].width, 0)
        self.assertGreater(monitors[0].height, 0)

        idle = mac_monitor.get_idle_input_seconds()
        self.assertGreaterEqual(idle, 0.0)
        self.assertIsInstance(mac_monitor.is_workstation_locked(), bool)

        pid, process, title, fullscreen = mac_monitor.get_foreground_info()
        self.assertIsInstance(pid, int)
        self.assertIsInstance(process, str)
        self.assertIsInstance(title, str)
        self.assertIsInstance(fullscreen, bool)

        sessions, master_peak = mac_monitor.MacAudioProbe().sample()
        self.assertIsInstance(sessions, list)
        self.assertIsInstance(master_peak, float)
        for name, peak in sessions:
            self.assertIsInstance(name, str)
            self.assertIsInstance(peak, float)

        snapshot = mac_monitor.SystemActivityMonitor().sample(AppConfig())
        self.assertIsInstance(snapshot, mac_monitor.MonitorSnapshot)
        self.assertGreaterEqual(snapshot.idle_input_seconds, 0.0)

    def test_monitor_filters_background_music_and_unknown_audio(self) -> None:
        music_and_unknown = [
            ("com.spotify.client", 1.0),
            ("com.example.unknown", 1.0),
        ]
        snapshot = self._make_monitor(sessions=music_and_unknown).sample(AppConfig())
        self.assertFalse(snapshot.audio_active)
        self.assertFalse(snapshot.video_active)

        spotify_foreground = ("com.spotify.client", "Spotify", "Spotify", False)
        snapshot = self._make_monitor(
            sessions=[("com.spotify.client", 1.0)], foreground=spotify_foreground
        ).sample(AppConfig())
        self.assertFalse(snapshot.audio_active)
        self.assertFalse(snapshot.video_active)

    def test_monitor_detects_video_audio_and_fullscreen(self) -> None:
        snapshot = self._make_monitor(
            sessions=[("com.google.Chrome.helper", 1.0)]
        ).sample(AppConfig())
        self.assertTrue(snapshot.audio_active)
        self.assertEqual(snapshot.audio_process, "com.google.chrome")
        self.assertTrue(snapshot.video_active)
        self.assertEqual(snapshot.video_reason, "视频播放 (Google Chrome)")

        chrome_foreground = ("com.google.chrome", "Google Chrome", "Google Chrome", True)
        snapshot = self._make_monitor(foreground=chrome_foreground).sample(AppConfig())
        self.assertTrue(snapshot.fullscreen_video)
        self.assertTrue(snapshot.video_active)
        self.assertEqual(snapshot.video_reason, "全屏播放 (Google Chrome)")

        not_fullscreen = ("com.google.chrome", "Google Chrome", "Google Chrome", False)
        snapshot = self._make_monitor(foreground=not_fullscreen).sample(AppConfig())
        self.assertFalse(snapshot.video_active)

    def test_monitor_foreground_media_and_count_all_audio(self) -> None:
        foreground_player = ("com.example.player", "Example Player", "Example Player", False)
        snapshot = self._make_monitor(
            sessions=[("com.example.player", 1.0)], foreground=foreground_player
        ).sample(AppConfig())
        self.assertTrue(snapshot.audio_active)
        self.assertTrue(snapshot.video_active)
        self.assertEqual(snapshot.video_reason, "媒体播放 (com.example.player)")

        cfg = AppConfig(count_all_audio_as_video=True)
        snapshot = self._make_monitor(sessions=[("com.spotify.client", 1.0)]).sample(cfg)
        self.assertTrue(snapshot.audio_active)
        self.assertTrue(snapshot.video_active)
        self.assertEqual(snapshot.video_reason, "媒体播放 (Spotify)")

    def test_monitor_legacy_audio_fallback_only_when_process_api_unsupported(self) -> None:
        chrome_foreground = ("com.google.chrome", "Google Chrome", "Google Chrome", False)
        unsupported = self._make_monitor(
            master_peak=1.0,
            supported=False,
            foreground=chrome_foreground,
        ).sample(AppConfig())
        self.assertTrue(unsupported.audio_active)
        self.assertTrue(unsupported.video_active)

        spotify_foreground = ("com.spotify.client", "Spotify", "Spotify", False)
        music = self._make_monitor(
            master_peak=1.0,
            supported=False,
            foreground=spotify_foreground,
        ).sample(AppConfig())
        self.assertFalse(music.audio_active)
        self.assertFalse(music.video_active)

        # 逐进程 API 可用但没有输出会话时，不再把默认设备运行状态当作前台应用发声
        empty_sessions = self._make_monitor(
            master_peak=1.0,
            supported=True,
            foreground=chrome_foreground,
        ).sample(AppConfig())
        self.assertFalse(empty_sessions.audio_active)
        self.assertFalse(empty_sessions.video_active)

    def test_monitor_locked_short_circuits_audio_and_video(self) -> None:
        chrome_foreground = ("com.google.chrome", "Google Chrome", "Google Chrome", True)
        snapshot = self._make_monitor(
            sessions=[("com.google.chrome", 1.0)],
            foreground=chrome_foreground,
            locked=True,
        ).sample(AppConfig())
        self.assertTrue(snapshot.is_locked_or_away)
        self.assertFalse(snapshot.audio_active)
        self.assertFalse(snapshot.video_active)


if __name__ == "__main__":
    unittest.main()
