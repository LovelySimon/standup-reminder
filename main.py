"""久坐提醒助手主程序入口。"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path

from config import (
    APP_TITLE,
    AppConfig,
    ConfigStore,
    is_autostart_enabled,
    set_autostart,
)
from dashboard import DashboardWindow
from logger import LogManager, get_logger
from overlay import FullScreenOverlayManager
from tracker import ActivityKind, SitTracker, TrackerEvent, TrackerMode, format_mmss
from tray import SystemTrayIcon
from updater import ReleaseInfo, check_for_update, download_installer, launch_installer
from version import APP_VERSION, RELEASES_PAGE_URL
from win_monitor import (
    MonitorSnapshot,
    SystemActivityMonitor,
    enable_high_dpi,
    ensure_single_instance,
    get_monitors,
    play_alert_chime,
    play_complete_chime,
)

log = get_logger("app")


class StandUpApp:
    """协调后台采样线程、状态机、系统托盘、主控面板与全屏提醒覆盖层。"""

    def __init__(
        self,
        start_minimized: bool = False,
        sit_override: int | None = None,
        log_manager: LogManager | None = None,
    ) -> None:
        self.store = ConfigStore()
        self.config = self.store.load_config()
        self._reading_active = bool(self.config.reading_mode)
        if sit_override is not None and sit_override > 0:
            self.config.sit_limit_minutes = sit_override

        self.log_manager = log_manager or LogManager(
            log_dir=self.store.base_dir / "logs",
            max_file_bytes=1 * 1024 * 1024,
            max_total_bytes=self.config.max_log_total_mb * 1024 * 1024,
            max_age_days=self.config.max_log_days,
            cleanup_interval_seconds=1800,
        )
        if log_manager is None:
            self.log_manager.setup(also_console=False)

        self.stats = self.store.load_stats()
        self.tracker = SitTracker(self.config, self.stats)

        self.root = tk.Tk()
        self.log_manager.install_exception_hooks(self.root)
        if start_minimized:
            self.root.withdraw()

        from ui_kit import save_brand_ico

        icon_path = self.store.base_dir / "tray_icon.ico"
        save_brand_ico(icon_path)

        self.dashboard = DashboardWindow(
            root=self.root,
            config=self.config,
            on_save_config=self._on_save_config,
            on_test_alert=self._trigger_alert_now,
            on_stand_now=lambda: self._start_standing(self.config.stand_countdown_minutes),
            on_toggle_pause=self._toggle_pause,
            on_reset=self._reset_sitting,
            on_open_logs=self._open_log_dir,
            on_check_update=lambda: self._check_update_async(manual=True),
            on_install_update=self._start_update_download,
            on_open_release_page=self._open_release_page,
            on_minimize_to_tray=self._minimize_to_tray,
            on_quit=self.quit,
            icon_path=icon_path,
        )

        self.overlay = FullScreenOverlayManager(
            root=self.root,
            on_start_standing=self._start_standing,
            on_snooze=self._snooze,
            on_change_duration=self._change_standing_duration,
            on_extend_standing=self._extend_standing,
            on_finish_early=self._finish_standing_early,
        )

        self.tray = SystemTrayIcon(
            icon_dir=self.store.base_dir,
            on_open_dashboard=lambda: self._post_ui(self._open_dashboard),
            on_test_alert=lambda: self._post_ui(self._trigger_alert_now),
            on_stand_now=lambda: self._post_ui(
                lambda: self._start_standing(self.config.stand_countdown_minutes)
            ),
            on_toggle_pause=lambda: self._post_ui(self._toggle_pause),
            on_reset=lambda: self._post_ui(self._reset_sitting),
            on_toggle_autostart=lambda: self._post_ui(self._toggle_autostart_from_tray),
            on_open_logs=lambda: self._post_ui(self._open_log_dir),
            on_check_update=lambda: self._post_ui(self._check_update_from_tray),
            on_exit=lambda: self._post_ui(self.quit),
            get_is_paused=lambda: self.tracker.mode == TrackerMode.PAUSED,
            get_is_autostart=is_autostart_enabled,
            on_toggle_reading=lambda: self._post_ui(self._toggle_reading_from_tray),
            get_is_reading=lambda: bool(self.config.reading_mode),
        )

        self._stop_event = threading.Event()
        self._latest_snapshot = MonitorSnapshot()
        self._snapshot_lock = threading.Lock()
        self._last_tick_time = time.monotonic()
        self._last_save_time = time.monotonic()
        self._last_logged_activity: tuple[ActivityKind, str] | None = None
        self._sampler_error_logged: bool = False
        self._tray_hint_shown: bool = False
        self._last_tray_tip: str = ""
        self._last_tray_tip_time: float = 0.0
        self._last_tray_state: tuple[TrackerMode, bool] | None = None
        self._available_release: ReleaseInfo | None = None
        self._checking_update: bool = False
        self._downloading_update: bool = False
        self._sampler_thread = threading.Thread(
            target=self._sampler_loop, name="ActivitySampler", daemon=True
        )

    def _post_ui(self, fn) -> None:
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def _sampler_loop(self) -> None:
        """轮询键鼠与 WASAPI 音频；暂停或读书模式下完全跳过采样，避免多余开销。"""
        monitor = SystemActivityMonitor()
        while not self._stop_event.is_set():
            if self.tracker.mode != TrackerMode.PAUSED and not self.config.reading_mode:
                try:
                    snap = monitor.sample(self.config)
                    with self._snapshot_lock:
                        self._latest_snapshot = snap
                    if self._sampler_error_logged:
                        log.info("后台活动采样已恢复正常")
                        self._sampler_error_logged = False
                except Exception:
                    if not self._sampler_error_logged:
                        log.exception("后台活动采样出现异常（同类连续异常将被限频记录）")
                        self._sampler_error_logged = True
            self._stop_event.wait(1.5)

    def _open_dashboard(self) -> None:
        self.dashboard.show()
        self._refresh_ui(force_dashboard=True)

    def _check_update_from_tray(self) -> None:
        self._open_dashboard()
        self._check_update_async(manual=True)

    def _check_update_async(self, manual: bool = False) -> None:
        if self._checking_update or self._downloading_update:
            return
        self._checking_update = True
        if manual:
            self.dashboard.show_update_toast("正在检查最新版本...")

        def _worker() -> None:
            try:
                res = check_for_update(current_version=APP_VERSION)
                self._post_ui(lambda: self._on_update_checked(res, manual))
            finally:
                self._checking_update = False

        threading.Thread(target=_worker, name="UpdateChecker", daemon=True).start()

    def _on_update_checked(self, res, manual: bool) -> None:
        if not res.ok:
            if manual:
                self.dashboard.show_update_toast(f"检查更新失败：{res.error}", is_error=True)
            return

        if res.has_update and res.release:
            self._available_release = res.release
            self.dashboard.show_update_banner(res.release)
            if manual:
                self.dashboard.show_update_toast(f"发现新版本 {res.release.tag_name}")
            elif not self.dashboard.is_visible:
                self.tray.show_balloon(
                    f"{APP_TITLE} 发现新版本",
                    f"检测到最新版本 {res.release.tag_name}，点击托盘图标可一键下载升级。",
                )
        elif manual:
            self.dashboard.hide_update_banner()
            self.dashboard.show_update_toast(f"当前已是最新版本 v{APP_VERSION} ✓")

    def _open_release_page(self) -> None:
        url = self._available_release.html_url if self._available_release else RELEASES_PAGE_URL
        try:
            webbrowser.open(url)
        except Exception:
            log.exception("打开版本发布页失败: %s", url)

    def _start_update_download(self) -> None:
        rel = self._available_release
        if not rel or self._downloading_update:
            return
        if not rel.download_url:
            self._open_release_page()
            return

        self._downloading_update = True
        self.dashboard.set_update_download_progress(0, rel.asset_size)

        def _worker() -> None:
            last_ui = 0.0

            def _progress(dl: int, tot: int) -> None:
                nonlocal last_ui
                now = time.monotonic()
                if now - last_ui >= 0.15 or (tot > 0 and dl >= tot):
                    last_ui = now
                    self._post_ui(lambda d=dl, t=tot: self.dashboard.set_update_download_progress(d, t))

            try:
                installer_path = download_installer(rel, on_progress=_progress)
                self._post_ui(lambda: self._finish_update_and_launch(installer_path))
            except Exception as exc:
                log.exception("下载更新安装包失败")
                self._downloading_update = False
                self._post_ui(
                    lambda m=str(exc): self.dashboard.set_update_banner_message(
                        f"下载失败：{m}（可重试或点右侧发布页手动下载）", "重试下载"
                    )
                )

        threading.Thread(target=_worker, name="UpdateDownloader", daemon=True).start()

    def _finish_update_and_launch(self, installer_path: Path) -> None:
        self._downloading_update = False
        self.dashboard.set_update_banner_message("下载并校验完成，正在启动安装向导...", "启动中")
        try:
            launch_installer(installer_path)
            self.root.after(400, self.quit)
        except Exception as exc:
            log.exception("启动安装程序失败: %s", installer_path)
            self.dashboard.set_update_banner_message(f"启动安装程序失败：{exc}", "重试下载")

    def _open_log_dir(self) -> None:
        try:
            self.log_manager.log_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(str(self.log_manager.log_dir))
        except Exception:
            log.exception("打开日志目录失败: %s", self.log_manager.log_dir)

    def _minimize_to_tray(self) -> None:
        if self.tray.is_active:
            self.dashboard.hide_to_tray()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.show_balloon(
                    APP_TITLE,
                    "已最小化到右下角系统托盘继续监控，点击托盘图标可随时重新打开。",
                )
        else:
            log.warning("系统托盘当前不可用，改为最小化到任务栏以防窗口丢失")
            self.root.iconify()

    def _on_save_config(self, new_cfg: AppConfig, autostart: bool) -> None:
        reading_changed = self._reading_active != bool(new_cfg.reading_mode)
        self._reading_active = bool(new_cfg.reading_mode)
        self.config = new_cfg
        self.store.save_config(new_cfg)
        self.tracker.apply_config(new_cfg)
        if reading_changed:
            # 清掉切换前最后一次采样，避免退出读书模式后沿用陈旧的键鼠/视频状态。
            with self._snapshot_lock:
                self._latest_snapshot = MonitorSnapshot()
            self._last_tray_tip = ""
            self._last_tray_state = None
        self.log_manager.update_limits(new_cfg.max_log_total_mb, new_cfg.max_log_days)
        set_autostart(autostart)
        log.info(
            "配置已更新: 久坐阈值=%d分, 站立倒计时=%d分, 推迟=%d分, 离开重置=%d秒, 看视频检测=%s, "
            "读书模式=%s, 当前读书计时=%.0f秒, 日志上限=%dMB/%d天, 开机自启=%s",
            new_cfg.sit_limit_minutes,
            new_cfg.stand_countdown_minutes,
            new_cfg.snooze_minutes,
            new_cfg.away_reset_seconds,
            new_cfg.detect_video,
            new_cfg.reading_mode,
            self.tracker.session_reading_seconds,
            new_cfg.max_log_total_mb,
            new_cfg.max_log_days,
            autostart,
        )
        self._refresh_ui()

    def _toggle_reading_from_tray(self) -> None:
        self.dashboard.set_reading_mode(not bool(self.config.reading_mode), announce=True)

    def _toggle_autostart_from_tray(self) -> None:
        new_state = not is_autostart_enabled()
        set_autostart(new_state)
        self.dashboard.sync_autostart_checkbox(new_state)
        log.info("通过托盘切换开机自启动: %s", new_state)

    def _trigger_alert_now(self) -> None:
        log.info(
            "手动触发大屏久坐提醒预览 | 读书模式=%s | 本次读书计时=%.0f秒",
            self.config.reading_mode,
            self.tracker.session_reading_seconds,
        )
        self.tracker.trigger_alert_now()
        view = self.tracker.snapshot_view()
        if self.config.play_sound:
            play_alert_chime()
        self.overlay.show_alert(
            view=view,
            default_stand_minutes=self.config.stand_countdown_minutes,
            snooze_minutes=self.config.snooze_minutes,
            multi_monitor=self.config.multi_monitor_overlay,
        )
        self._refresh_ui()

    def _start_standing(self, minutes: int) -> None:
        log.info("开始站立倒计时: %d 分钟", minutes)
        self.tracker.start_standing(minutes)
        view = self.tracker.snapshot_view()
        self.overlay.show_countdown(
            view=view,
            multi_monitor=self.config.multi_monitor_overlay,
            pause_on_activity=self.config.pause_countdown_on_activity,
        )
        self._refresh_ui()

    def _change_standing_duration(self, minutes: int) -> None:
        log.info("切换站立倒计时时长: %d 分钟", minutes)
        self.tracker.set_standing_duration(minutes)
        view = self.tracker.snapshot_view()
        self.overlay.show_countdown(
            view=view,
            multi_monitor=self.config.multi_monitor_overlay,
            pause_on_activity=self.config.pause_countdown_on_activity,
        )
        self._refresh_ui()

    def _extend_standing(self) -> None:
        log.info("延长站立倒计时 +1 分钟")
        self.tracker.extend_standing(60)
        view = self.tracker.snapshot_view()
        self.overlay.show_countdown(
            view=view,
            multi_monitor=self.config.multi_monitor_overlay,
            pause_on_activity=self.config.pause_countdown_on_activity,
        )
        self._refresh_ui()

    def _snooze(self) -> None:
        log.info("用户推迟提醒 %d 分钟 (累计推迟 %d 次)", self.config.snooze_minutes, self.tracker.snooze_count + 1)
        self.tracker.snooze(self.config.snooze_minutes)
        self.overlay.hide()
        self.store.save_stats(self.stats)
        self._refresh_ui()

    def _finish_standing_early(self) -> None:
        log.info("用户提前结束站立倒计时 (剩余 %.0f 秒)", self.tracker.standing_remaining)
        self.tracker.finish_standing_early()
        self.overlay.hide()
        self.store.save_stats(self.stats)
        self._refresh_ui()

    def _toggle_pause(self) -> None:
        paused = self.tracker.toggle_pause()
        log.info("用户%s久坐监控", "暂停" if paused else "恢复")
        self._refresh_ui()

    def _reset_sitting(self) -> None:
        log.info("用户手动重置当前久坐计时 (原累计 %.0f 秒)", self.tracker.sitting_seconds)
        self.tracker.reset_sitting()
        self.overlay.hide()
        self._refresh_ui()

    def _tick(self) -> None:
        if self._stop_event.is_set():
            return

        now = time.monotonic()
        dt = max(0.2, min(3.0, now - self._last_tick_time))
        self._last_tick_time = now

        with self._snapshot_lock:
            snap = self._latest_snapshot

        events = self.tracker.tick(snap, dt=dt)
        view = self.tracker.snapshot_view()

        # 仅在活动状态变化时记录日志，避免刷屏
        cur_act = (view.activity, view.activity_detail)
        if cur_act != self._last_logged_activity:
            log.info(
                "活动状态变更 -> %s (%s) | 本次已久坐 %s | 读书模式=%s | 本次读书计时=%.0f秒",
                view.activity.value,
                view.activity_detail,
                format_mmss(view.sitting_seconds),
                view.reading_mode,
                view.session_reading_seconds,
            )
            self._last_logged_activity = cur_act

        for ev in events:
            if ev == TrackerEvent.SHOW_ALERT:
                log.info(
                    "触发大屏久坐提醒: 累计 %s (操控 %.0f秒, 视频 %.0f秒, 读书 %.0f秒) | 读书模式=%s",
                    format_mmss(view.sitting_seconds),
                    view.session_input_seconds,
                    view.session_video_seconds,
                    view.session_reading_seconds,
                    view.reading_mode,
                )
                if self.config.play_sound:
                    play_alert_chime()
                self.overlay.show_alert(
                    view=view,
                    default_stand_minutes=self.config.stand_countdown_minutes,
                    snooze_minutes=self.config.snooze_minutes,
                    multi_monitor=self.config.multi_monitor_overlay,
                )
            elif ev == TrackerEvent.COUNTDOWN_DONE:
                log.info("站立倒计时完成，今日累计完成站立休息 %d 次", self.stats.completed_breaks)
                if self.config.play_sound:
                    play_complete_chime()
                self.store.save_stats(self.stats)
                self.overlay.show_complete(
                    self.config.sit_limit_minutes,
                    reading_mode=bool(view.reading_mode),
                )
            elif ev == TrackerEvent.AUTO_RESET_AWAY:
                log.info("检测到离开电脑超过 %d 秒，自动清零本次久坐计时", self.config.away_reset_seconds)

        if self.tracker.mode == TrackerMode.STANDING and self.overlay.is_visible:
            self.overlay.update_countdown(view, self.config.pause_countdown_on_activity)

        self._refresh_ui(view)

        # 每 30 秒自动保存一次今日统计，并按间隔巡检清理运行日志
        if now - self._last_save_time >= 30.0:
            self.store.save_stats(self.stats)
            removed = self.log_manager.cleanup_logs(force=False)
            if removed > 0:
                log.info("定时日志清理完成，已清理 %d 个过期/超限日志文件", removed)
            self._last_save_time = now

        self.root.after(1000, self._tick)

    def _refresh_ui(self, view=None, force_dashboard: bool = False) -> None:
        if view is None:
            view = self.tracker.snapshot_view()

        # 窗口隐藏到托盘期间跳过主面板与表盘重绘，最大化降低后台 CPU/内存占用
        if force_dashboard or self.dashboard.is_visible:
            self.dashboard.refresh(view, self.stats)
            self.dashboard.update_log_usage(
                self.log_manager.get_total_size_bytes(),
                self.config.max_log_total_mb,
                self.config.max_log_days,
            )

        reading_tag = "读书模式 · 纯计时 | " if view.reading_mode else ""
        if view.mode == TrackerMode.PAUSED:
            tip = f"{APP_TITLE} | {reading_tag}已暂停"
        elif view.mode == TrackerMode.STANDING:
            tip = f"{APP_TITLE} | {reading_tag}站立倒计时 {format_mmss(view.standing_remaining)}"
        elif view.mode == TrackerMode.ALERTING:
            tip = f"{APP_TITLE} | {reading_tag}该站起来活动啦！"
        elif view.reading_mode:
            tip = (
                f"{APP_TITLE} | 读书模式 · 纯计时 "
                f"{format_mmss(view.sitting_seconds)}/{format_mmss(view.sit_limit_seconds)}"
            )
        else:
            tip = (
                f"{APP_TITLE} | {format_mmss(view.sitting_seconds)}"
                f"/{format_mmss(view.sit_limit_seconds)} ({view.activity_detail})"
            )
        # 托盘提示节流：状态变化立即更新，常规计时每 5 秒同步一次，减少 Win32 IPC 频率
        now = time.monotonic()
        tray_state = (view.mode, bool(view.reading_mode))
        state_changed = tray_state != self._last_tray_state
        if tip != self._last_tray_tip and (state_changed or (now - self._last_tray_tip_time) >= 5.0):
            self._last_tray_tip = tip
            self._last_tray_tip_time = now
            self._last_tray_state = tray_state
            self.tray.update_tooltip(tip)

    def run(self, test_alert_immediately: bool = False) -> None:
        monitors = get_monitors()
        log.info(
            "久坐提醒助手 v%s 已启动 | 显示器=%d 块 | 久坐阈值=%d 分钟 | 默认站立=%d 分钟 | "
            "读书模式=%s | 日志目录=%s (上限 %dMB / %d天)",
            APP_VERSION,
            len(monitors),
            self.config.sit_limit_minutes,
            self.config.stand_countdown_minutes,
            self.config.reading_mode,
            self.log_manager.log_dir,
            self.config.max_log_total_mb,
            self.config.max_log_days,
        )
        self.tray.start()
        self._sampler_thread.start()
        self._last_tick_time = time.monotonic()
        self._refresh_ui()
        if test_alert_immediately:
            self.root.after(300, self._trigger_alert_now)
        if self.config.auto_check_updates:
            self.root.after(8000, lambda: self._check_update_async(manual=False))
        self.root.after(1000, self._tick)
        self.root.mainloop()

    def quit(self) -> None:
        log.info("久坐提醒助手正在退出")
        self._stop_event.set()
        try:
            w, h = self.dashboard.get_current_window_size()
            if (w, h) != (self.config.window_width, self.config.window_height):
                self.config.window_width = w
                self.config.window_height = h
                self.store.save_config(self.config)
        except Exception:
            pass
        try:
            self.store.save_stats(self.stats)
        except Exception:
            log.exception("退出前保存统计失败")
        try:
            self.overlay.hide()
        except Exception:
            pass
        try:
            self.tray.stop()
        except Exception:
            pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
        self.log_manager.close()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Windows 后台久坐提醒与站立倒计时助手")
    parser.add_argument("--minimized", action="store_true", help="启动后直接隐藏到系统托盘")
    parser.add_argument("--test-alert", action="store_true", help="启动后立即预览大屏提醒")
    parser.add_argument("--sit-minutes", type=int, default=None, help="临时指定久坐提醒分钟数")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    enable_high_dpi()
    from ui_kit import set_app_user_model_id

    set_app_user_model_id()
    args = parse_args(argv if argv is not None else sys.argv[1:])

    store = ConfigStore()
    cfg = store.load_config()
    also_console = bool(sys.stdout and getattr(sys.stdout, "isatty", lambda: False)())
    log_manager = LogManager(
        log_dir=store.base_dir / "logs",
        max_file_bytes=1 * 1024 * 1024,
        max_total_bytes=cfg.max_log_total_mb * 1024 * 1024,
        max_age_days=cfg.max_log_days,
        cleanup_interval_seconds=1800,
    )
    log_manager.setup(also_console=also_console)
    log_manager.install_exception_hooks()

    if not ensure_single_instance():
        log.warning("检测到已有后台实例正在运行，本次启动自动退出")
        log_manager.close()
        return 0

    app = StandUpApp(
        start_minimized=args.minimized,
        sit_override=args.sit_minutes,
        log_manager=log_manager,
    )
    app.run(test_alert_immediately=args.test_alert)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
