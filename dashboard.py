"""现代「静谧天文台」风格主控面板与即时生效设置界面。"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Callable

from config import APP_TITLE, AppConfig, DailyStats, is_autostart_enabled
from logger import format_bytes
from tracker import ActivityKind, TrackerMode, TrackerViewState, format_duration_zh, format_mmss
from ui_kit import (
    FONT_DISPLAY,
    FONT_ZH,
    PALETTE,
    PillButton,
    SegmentedControl,
    StepperControl,
    ToggleSwitch,
    apply_dark_titlebar,
    render_app_emblem,
    render_chronograph_dial,
    trim_process_memory,
)
from updater import ReleaseInfo
from version import APP_VERSION


class DashboardWindow:
    """高颜值暖黑曜石主控面板：超采样表盘、双色比例条、药丸开关与步进器。"""

    def __init__(
        self,
        root: tk.Tk,
        config: AppConfig,
        on_save_config: Callable[[AppConfig, bool], None],
        on_test_alert: Callable[[], None],
        on_stand_now: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_reset: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_check_update: Callable[[], None],
        on_install_update: Callable[[], None],
        on_open_release_page: Callable[[], None],
        on_minimize_to_tray: Callable[[], None],
        on_quit: Callable[[], None],
        icon_path: Path | None = None,
    ) -> None:
        self.root = root
        self.config = config
        self.on_save_config = on_save_config
        self.on_test_alert = on_test_alert
        self.on_stand_now = on_stand_now
        self.on_toggle_pause = on_toggle_pause
        self.on_reset = on_reset
        self.on_open_logs = on_open_logs
        self.on_check_update = on_check_update
        self.on_install_update = on_install_update
        self.on_open_release_page = on_open_release_page
        self.on_minimize_to_tray = on_minimize_to_tray
        self.on_quit = on_quit

        self.root.title(f"{APP_TITLE} v{APP_VERSION}")
        self.root.configure(bg=PALETTE["bg_app"])
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.on_minimize_to_tray)

        if icon_path and icon_path.exists():
            try:
                self.root.iconbitmap(str(icon_path))
            except Exception:
                pass

        win_w, win_h = 920, 650
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - win_w) // 2)
        y = max(0, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{x}+{y}")

        self._emblem_img = render_app_emblem(36)
        self._dial_img = None
        self._dial_cache_key: tuple[int, str] | None = None
        self._saved_toast_job: str | None = None
        self._update_toast_job: str | None = None

        self._build_ui()
        apply_dark_titlebar(self.root)

    def _build_ui(self) -> None:
        bg_app = PALETTE["bg_app"]
        bg_card = PALETTE["bg_surface"]

        # ---------------- 顶部标题与状态栏 ----------------
        header = tk.Frame(self.root, bg=bg_app, padx=26, pady=18)
        header.pack(fill="x")

        brand = tk.Frame(header, bg=bg_app)
        brand.pack(side="left")

        tk.Label(brand, image=self._emblem_img, bg=bg_app).pack(side="left", padx=(0, 12))

        title_col = tk.Frame(brand, bg=bg_app)
        title_col.pack(side="left")
        tk.Label(
            title_col,
            text=APP_TITLE,
            font=(FONT_ZH, 15, "bold"),
            fg=PALETTE["text_primary"],
            bg=bg_app,
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text=f"RHYTHM MONITOR · v{APP_VERSION}",
            font=(FONT_DISPLAY, 8, "normal"),
            fg=PALETTE["text_muted"],
            bg=bg_app,
        ).pack(anchor="w")

        # 实时状态胶囊
        self.status_frame = tk.Frame(
            brand,
            bg=PALETTE["jade_soft"],
            highlightbackground=PALETTE["jade"],
            highlightthickness=1,
            padx=11,
            pady=4,
        )
        self.status_frame.pack(side="left", padx=(18, 0), pady=2)
        self.lbl_status_pill = tk.Label(
            self.status_frame,
            text="● 准备就绪",
            font=(FONT_ZH, 9, "bold"),
            fg=PALETTE["jade_text"],
            bg=PALETTE["jade_soft"],
        )
        self.lbl_status_pill.pack()

        # 右上角工具胶囊按钮
        tools = tk.Frame(header, bg=bg_app)
        tools.pack(side="right")

        self.btn_check_update = PillButton(
            tools,
            text="检查更新",
            command=self.on_check_update,
            width=76,
            height=32,
            radius=10,
            bg=PALETTE["bg_surface"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_secondary"],
            border=PALETTE["border"],
            parent_bg=bg_app,
            font_size=9,
        )
        self.btn_check_update.pack(side="left", padx=(0, 8))

        PillButton(
            tools,
            text="运行日志",
            command=self.on_open_logs,
            width=78,
            height=32,
            radius=10,
            bg=PALETTE["bg_surface"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_secondary"],
            border=PALETTE["border"],
            parent_bg=bg_app,
            font_size=9,
        ).pack(side="left", padx=(0, 8))

        PillButton(
            tools,
            text="最小化托盘",
            command=self.on_minimize_to_tray,
            width=88,
            height=32,
            radius=10,
            bg=PALETTE["bg_surface"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_secondary"],
            border=PALETTE["border"],
            parent_bg=bg_app,
            font_size=9,
        ).pack(side="left", padx=(0, 8))

        PillButton(
            tools,
            text="退出",
            command=self.on_quit,
            width=58,
            height=32,
            radius=10,
            bg=PALETTE["rose_soft"],
            hover_bg="#421825",
            fg=PALETTE["rose_text"],
            border="#5C2032",
            parent_bg=bg_app,
            font_size=9,
            bold=True,
        ).pack(side="left")

        # ---------------- 可折叠新版本更新提示横幅（默认隐藏） ----------------
        self.update_banner_wrap = tk.Frame(self.root, bg=bg_app, padx=26)
        self.update_banner = tk.Frame(
            self.update_banner_wrap,
            bg=PALETTE["jade_soft"],
            highlightbackground=PALETTE["jade"],
            highlightthickness=1,
            padx=14,
            pady=8,
        )
        self.update_banner.pack(fill="x", pady=(0, 10))

        self.lbl_update_msg = tk.Label(
            self.update_banner,
            text="",
            font=(FONT_ZH, 9, "bold"),
            fg=PALETTE["jade_text"],
            bg=PALETTE["jade_soft"],
        )
        self.lbl_update_msg.pack(side="left")

        upd_actions = tk.Frame(self.update_banner, bg=PALETTE["jade_soft"])
        upd_actions.pack(side="right")

        self.btn_install_update = PillButton(
            upd_actions,
            text="一键下载安装",
            command=self.on_install_update,
            width=102,
            height=28,
            radius=8,
            bg=PALETTE["jade"],
            hover_bg="#059669",
            fg="#031F17",
            border="#6EE7B7",
            parent_bg=PALETTE["jade_soft"],
            font_size=9,
            bold=True,
        )
        self.btn_install_update.pack(side="left", padx=(0, 6))

        PillButton(
            upd_actions,
            text="发布页",
            command=self.on_open_release_page,
            width=62,
            height=28,
            radius=8,
            bg="#12392F",
            hover_bg="#184C3F",
            fg=PALETTE["jade_text"],
            border="#1E6B58",
            parent_bg=PALETTE["jade_soft"],
            font_size=8,
        ).pack(side="left", padx=(0, 6))

        PillButton(
            upd_actions,
            text="×",
            command=self.hide_update_banner,
            width=28,
            height=28,
            radius=8,
            bg="#12392F",
            hover_bg="#184C3F",
            fg=PALETTE["jade_text"],
            border="#1E6B58",
            parent_bg=PALETTE["jade_soft"],
            font_size=10,
            bold=True,
        ).pack(side="left")

        # ---------------- 主体双栏布局 ----------------
        self.body_frame = tk.Frame(self.root, bg=bg_app, padx=26, pady=2)
        body = self.body_frame
        body.pack(fill="both", expand=True)

        # 左栏：精密表盘主卡
        left_card = tk.Frame(
            body,
            bg=bg_card,
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=22,
            pady=20,
            width=356,
        )
        left_card.pack(side="left", fill="y", padx=(0, 16), pady=(0, 22))
        left_card.pack_propagate(False)

        top_l = tk.Frame(left_card, bg=bg_card)
        top_l.pack(fill="x")
        tk.Label(
            top_l,
            text="本次连续久坐",
            font=(FONT_ZH, 11, "bold"),
            fg=PALETTE["text_primary"],
            bg=bg_card,
        ).pack(side="left")
        self.lbl_rem_badge = tk.Label(
            top_l,
            text="距提醒 40:00",
            font=(FONT_DISPLAY, 10, "bold"),
            fg=PALETTE["jade_text"],
            bg=bg_card,
        )
        self.lbl_rem_badge.pack(side="right")

        # 3x 超采样精密表盘画布
        self.dial_size = 256
        self.ring_canvas = tk.Canvas(
            left_card,
            width=self.dial_size,
            height=self.dial_size,
            bg=bg_card,
            highlightthickness=0,
        )
        self.ring_canvas.pack(pady=(12, 8))

        self._dial_img = render_chronograph_dial(
            size=self.dial_size,
            progress=0.0,
            accent_hex=PALETTE["jade"],
            bg_hex=bg_card,
        )
        self._dial_item = self.ring_canvas.create_image(
            self.dial_size // 2, self.dial_size // 2, image=self._dial_img
        )
        cxy = self.dial_size // 2
        self._ring_time_id = self.ring_canvas.create_text(
            cxy, cxy - 12, text="00:00", fill=PALETTE["text_primary"], font=(FONT_DISPLAY, 40, "bold")
        )
        self._ring_limit_id = self.ring_canvas.create_text(
            cxy, cxy + 28, text="/ 40:00", fill=PALETTE["text_muted"], font=(FONT_DISPLAY, 12, "normal")
        )
        self._ring_sub_id = self.ring_canvas.create_text(
            cxy, cxy + 52, text="监控中", fill=PALETTE["jade_text"], font=(FONT_ZH, 9, "bold")
        )

        # 本次操控 vs 看视频双色比例条
        self.ratio_canvas = tk.Canvas(
            left_card, width=310, height=8, bg=bg_card, highlightthickness=0
        )
        self.ratio_canvas.pack(pady=(2, 6))
        self._draw_ratio_bar(0.0, 0.0)

        self.lbl_breakdown = tk.Label(
            left_card,
            text="操控电脑 0 秒   ·   观看视频 0 秒",
            font=(FONT_ZH, 9),
            fg=PALETTE["text_secondary"],
            bg=bg_card,
        )
        self.lbl_breakdown.pack()

        self.lbl_away_hint = tk.Label(
            left_card,
            text="离开电脑超过 2 分钟自动清零计时",
            font=(FONT_ZH, 8),
            fg=PALETTE["text_muted"],
            bg=bg_card,
        )
        self.lbl_away_hint.pack(pady=(4, 14))

        # 底部操作按钮区
        row1 = tk.Frame(left_card, bg=bg_card)
        row1.pack(fill="x", pady=(0, 10))
        PillButton(
            row1,
            text="立刻站立倒计时",
            command=self.on_stand_now,
            width=150,
            height=42,
            radius=12,
            bg=PALETTE["jade"],
            hover_bg="#059669",
            fg="#031F17",
            border="#34D399",
            parent_bg=bg_card,
            font_size=10,
            bold=True,
        ).pack(side="left")

        PillButton(
            row1,
            text="预览大屏提醒",
            command=self.on_test_alert,
            width=150,
            height=42,
            radius=12,
            bg=PALETTE["amber_soft"],
            hover_bg="#422414",
            fg=PALETTE["amber_text"],
            border="#B45309",
            hover_border=PALETTE["amber_bright"],
            parent_bg=bg_card,
            font_size=10,
            bold=True,
        ).pack(side="right")

        row2 = tk.Frame(left_card, bg=bg_card)
        row2.pack(fill="x")
        self.btn_pause = PillButton(
            row2,
            text="暂停监控",
            command=self.on_toggle_pause,
            width=150,
            height=36,
            radius=10,
            bg=PALETTE["bg_surface_alt"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_primary"],
            border=PALETTE["border"],
            parent_bg=bg_card,
            font_size=9,
        )
        self.btn_pause.pack(side="left")

        PillButton(
            row2,
            text="重置计时",
            command=self.on_reset,
            width=150,
            height=36,
            radius=10,
            bg=PALETTE["bg_surface_alt"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_secondary"],
            border=PALETTE["border"],
            parent_bg=bg_card,
            font_size=9,
        ).pack(side="right")

        # ---------------- 右栏：今日统计 + 标签式设置 ----------------
        right_col = tk.Frame(body, bg=bg_app)
        right_col.pack(side="left", fill="both", expand=True, pady=(0, 22))

        # 今日统计卡片
        stats_card = tk.Frame(
            right_col,
            bg=bg_card,
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=20,
            pady=16,
        )
        stats_card.pack(fill="x", pady=(0, 14))

        s_head = tk.Frame(stats_card, bg=bg_card)
        s_head.pack(fill="x", pady=(0, 12))
        tk.Label(
            s_head,
            text="今日用屏与站立统计",
            font=(FONT_ZH, 11, "bold"),
            fg=PALETTE["text_primary"],
            bg=bg_card,
        ).pack(side="left")
        self.lbl_break_total = tk.Label(
            s_head,
            text="累计站立休息 0 分钟",
            font=(FONT_ZH, 9),
            fg=PALETTE["jade_text"],
            bg=bg_card,
        )
        self.lbl_break_total.pack(side="right")

        s_grid = tk.Frame(stats_card, bg=bg_card)
        s_grid.pack(fill="x")
        for c in range(4):
            s_grid.grid_columnconfigure(c, weight=1)

        self.lbl_stat_total = self._make_stat_tile(s_grid, 0, "今日活跃", "0 分钟", PALETTE["text_primary"], "#64748B")
        self.lbl_stat_input = self._make_stat_tile(s_grid, 1, "操控电脑", "0 分钟", PALETTE["sky_text"], PALETTE["sky"])
        self.lbl_stat_video = self._make_stat_tile(s_grid, 2, "观看视频", "0 分钟", PALETTE["amber_text"], PALETTE["amber"])
        self.lbl_stat_breaks = self._make_stat_tile(s_grid, 3, "站立次数", "0 次", PALETTE["jade_text"], PALETTE["jade"])

        # 规则与偏好卡片（双标签页，留白舒适、改动即时生效）
        cfg_card = tk.Frame(
            right_col,
            bg=bg_card,
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=20,
            pady=16,
        )
        cfg_card.pack(fill="both", expand=True)

        cfg_head = tk.Frame(cfg_card, bg=bg_card)
        cfg_head.pack(fill="x", pady=(0, 14))

        self.tab_switcher = SegmentedControl(
            cfg_head,
            options=[("timing", "计时规则"), ("prefs", "检测与偏好")],
            selected="timing",
            on_select=self._switch_tab,
            parent_bg=bg_card,
            item_width=94,
            item_height=32,
            active_bg=PALETTE["bg_elevated"],
            active_fg=PALETTE["text_primary"],
            active_border=PALETTE["border_light"],
        )
        self.tab_switcher.pack(side="left")

        self.lbl_saved = tk.Label(
            cfg_head,
            text="",
            font=(FONT_ZH, 9, "bold"),
            fg=PALETTE["jade_text"],
            bg=bg_card,
        )
        self.lbl_saved.pack(side="right")

        # 标签页容器
        self.tab_container = tk.Frame(cfg_card, bg=bg_card)
        self.tab_container.pack(fill="both", expand=True)

        # ---- Tab 1: 计时规则 ----
        self.tab_timing = tk.Frame(self.tab_container, bg=bg_card)
        self.stepper_sit = self._add_setting_row(
            self.tab_timing,
            "久坐提醒阈值",
            "连续操控电脑或看视频达到此时长后弹出大屏提醒",
            lambda p: StepperControl(
                p, self.config.sit_limit_minutes, 5, 180, 5, "分钟",
                on_change=lambda _v: self._auto_save(), bg=bg_card,
            ),
        )
        self.seg_stand = self._add_setting_row(
            self.tab_timing,
            "默认站立倒计时",
            "点击「我站起来了」后默认启动的倒计时长度",
            lambda p: SegmentedControl(
                p,
                options=[(1, "1 分"), (2, "2 分"), (3, "3 分"), (5, "5 分")],
                selected=self.config.stand_countdown_minutes
                if self.config.stand_countdown_minutes in (1, 2, 3, 5)
                else 2,
                on_select=lambda _v: self._auto_save(),
                parent_bg=bg_card,
                item_width=46,
                item_height=30,
            ),
        )
        self.stepper_snooze = self._add_setting_row(
            self.tab_timing,
            "稍后提醒时长",
            "点击「稍后再提醒」后再次弹出的间隔时间",
            lambda p: StepperControl(
                p, self.config.snooze_minutes, 1, 30, 1, "分钟",
                on_change=lambda _v: self._auto_save(), bg=bg_card,
            ),
        )
        self.stepper_away = self._add_setting_row(
            self.tab_timing,
            "离开自动清零",
            "离开电脑无操作且无视频播放满该时长自动重置",
            lambda p: StepperControl(
                p, self.config.away_reset_seconds, 30, 600, 30, "秒",
                on_change=lambda _v: self._auto_save(), bg=bg_card,
            ),
            show_divider=False,
        )

        # ---- Tab 2: 检测与偏好 ----
        self.tab_prefs = tk.Frame(self.tab_container, bg=bg_card)
        self.sw_detect_video = self._add_toggle_row(
            self.tab_prefs, "监控观看视频", "不动键鼠看视频时也累计久坐时间", self.config.detect_video
        )
        self.sw_all_audio = self._add_toggle_row(
            self.tab_prefs, "全部声音视为活跃", "包含网易云 / QQ 音乐 / Spotify 等播放", self.config.count_all_audio_as_video
        )
        self.sw_sound = self._add_toggle_row(
            self.tab_prefs, "提示音效", "大屏弹出和站立倒计时完成时轻声提示", self.config.play_sound
        )
        self.sw_multi_mon = self._add_toggle_row(
            self.tab_prefs, "多显示器同步提醒", "连接多块屏幕时在所有屏幕同步显示", self.config.multi_monitor_overlay
        )
        self.sw_pause_cheat = self._add_toggle_row(
            self.tab_prefs, "防偷懒暂停倒计时", "站立倒计时期间提前回座动键鼠则暂停", self.config.pause_countdown_on_activity
        )
        self.sw_auto_update = self._add_toggle_row(
            self.tab_prefs, "启动自动检查更新", "每次启动后静默检查 GitHub 最新版本", self.config.auto_check_updates
        )
        self.sw_autostart = self._add_toggle_row(
            self.tab_prefs, "Windows 开机自启动", "随系统启动并静默驻留右下角托盘", is_autostart_enabled(), show_divider=False
        )

        self.tab_timing.pack(fill="both", expand=True)

        # 底部日志状态微条
        self.lbl_log_info = tk.Label(
            cfg_card,
            text=f"运行日志上限 {self.config.max_log_total_mb} MB · 保留 {self.config.max_log_days} 天（自动定时清理）",
            font=(FONT_ZH, 8),
            fg=PALETTE["text_muted"],
            bg=bg_card,
        )
        self.lbl_log_info.pack(anchor="e", pady=(6, 0))

    def _make_stat_tile(
        self,
        parent: tk.Frame,
        col: int,
        title: str,
        value: str,
        val_color: str,
        strip_color: str,
    ) -> tk.Label:
        tile = tk.Frame(
            parent,
            bg=PALETTE["bg_surface_alt"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
        )
        tile.grid(row=0, column=col, sticky="ew", padx=4)

        # 顶部 2px 语义细光条
        tk.Frame(tile, bg=strip_color, height=2).pack(fill="x")
        inner = tk.Frame(tile, bg=PALETTE["bg_surface_alt"], padx=8, pady=10)
        inner.pack(fill="both")
        lbl_val = tk.Label(
            inner, text=value, font=(FONT_ZH, 11, "bold"), fg=val_color, bg=PALETTE["bg_surface_alt"]
        )
        lbl_val.pack()
        tk.Label(
            inner, text=title, font=(FONT_ZH, 8), fg=PALETTE["text_muted"], bg=PALETTE["bg_surface_alt"]
        ).pack(pady=(3, 0))
        return lbl_val

    def _add_setting_row(
        self,
        parent: tk.Frame,
        title: str,
        subtitle: str,
        control_factory: Callable[[tk.Frame], tk.Widget],
        show_divider: bool = True,
    ):
        bg = PALETTE["bg_surface"]
        row = tk.Frame(parent, bg=bg, pady=10)
        row.pack(fill="x")

        txt = tk.Frame(row, bg=bg)
        txt.pack(side="left", fill="x", expand=True, padx=(0, 10))
        tk.Label(txt, text=title, font=(FONT_ZH, 10, "bold"), fg=PALETTE["text_primary"], bg=bg).pack(anchor="w")
        tk.Label(txt, text=subtitle, font=(FONT_ZH, 8), fg=PALETTE["text_muted"], bg=bg).pack(anchor="w", pady=(2, 0))

        ctrl = control_factory(row)
        ctrl.pack(side="right")

        if show_divider:
            tk.Frame(parent, bg="#1E222D", height=1).pack(fill="x")
        return ctrl

    def _add_toggle_row(
        self,
        parent: tk.Frame,
        title: str,
        subtitle: str,
        initial: bool,
        show_divider: bool = True,
    ) -> ToggleSwitch:
        bg = PALETTE["bg_surface"]
        row = tk.Frame(parent, bg=bg, pady=4)
        row.pack(fill="x")

        txt = tk.Frame(row, bg=bg)
        txt.pack(side="left", fill="x", expand=True, padx=(0, 10))
        tk.Label(txt, text=title, font=(FONT_ZH, 9, "bold"), fg=PALETTE["text_primary"], bg=bg).pack(anchor="w")
        tk.Label(txt, text=subtitle, font=(FONT_ZH, 8), fg=PALETTE["text_muted"], bg=bg).pack(anchor="w")

        sw = ToggleSwitch(row, initial=initial, on_toggle=lambda _v: self._auto_save(), parent_bg=bg)
        sw.pack(side="right")

        if show_divider:
            tk.Frame(parent, bg="#1E222D", height=1).pack(fill="x")
        return sw

    def _switch_tab(self, tab_key: object) -> None:
        self.tab_timing.pack_forget()
        self.tab_prefs.pack_forget()
        if tab_key == "prefs":
            self.tab_prefs.pack(fill="both", expand=True)
        else:
            self.tab_timing.pack(fill="both", expand=True)

    def _draw_ratio_bar(self, input_sec: float, video_sec: float) -> None:
        c = self.ratio_canvas
        c.delete("all")
        w, h = 310, 8
        c.create_rectangle(0, 1, w, h - 1, fill="#1F2430", outline="")
        total = input_sec + video_sec
        if total <= 0:
            return
        in_w = max(0, min(w, int(round(w * (input_sec / total)))))
        if in_w > 0:
            c.create_rectangle(0, 1, in_w, h - 1, fill=PALETTE["sky"], outline="")
        if in_w < w and video_sec > 0:
            c.create_rectangle(in_w, 1, w, h - 1, fill=PALETTE["amber"], outline="")

    def _auto_save(self) -> None:
        new_cfg = AppConfig(
            sit_limit_minutes=self.stepper_sit.get(),
            stand_countdown_minutes=int(self.seg_stand.get()),
            snooze_minutes=self.stepper_snooze.get(),
            away_reset_seconds=self.stepper_away.get(),
            input_active_window_seconds=self.config.input_active_window_seconds,
            video_grace_seconds=self.config.video_grace_seconds,
            detect_video=self.sw_detect_video.get(),
            count_all_audio_as_video=self.sw_all_audio.get(),
            play_sound=self.sw_sound.get(),
            multi_monitor_overlay=self.sw_multi_mon.get(),
            pause_countdown_on_activity=self.sw_pause_cheat.get(),
            auto_check_updates=self.sw_auto_update.get(),
            max_log_total_mb=self.config.max_log_total_mb,
            max_log_days=self.config.max_log_days,
            ignored_music_processes=list(self.config.ignored_music_processes),
            video_processes=list(self.config.video_processes),
        ).sanitize()
        self.config = new_cfg
        self.on_save_config(new_cfg, self.sw_autostart.get())

        self.lbl_saved.configure(text="已自动保存 ✓")
        if self._saved_toast_job:
            try:
                self.root.after_cancel(self._saved_toast_job)
            except Exception:
                pass
        self._saved_toast_job = self.root.after(1800, lambda: self.lbl_saved.configure(text=""))

    def sync_autostart_checkbox(self, enabled: bool) -> None:
        self.sw_autostart.set(enabled)

    def update_log_usage(self, used_bytes: int, max_mb: int, max_days: int) -> None:
        self.lbl_log_info.configure(
            text=f"运行日志占用 {format_bytes(used_bytes)} / {max_mb} MB · 保留 {max_days} 天（自动定时清理）"
        )

    def show_update_banner(self, release: ReleaseInfo) -> None:
        size_hint = f" ({format_bytes(release.asset_size)})" if release.asset_size > 0 else ""
        self.lbl_update_msg.configure(
            text=f"✦ 发现新版本 {release.tag_name}{size_hint}（当前 v{APP_VERSION}），可一键下载覆盖升级"
        )
        self.btn_install_update.set_text("一键下载安装")
        if not self.update_banner_wrap.winfo_ismapped():
            self.update_banner_wrap.pack(fill="x", before=self.body_frame)

    def set_update_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = min(100, int(downloaded * 100 / total))
            self.lbl_update_msg.configure(
                text=f"✦ 正在下载更新安装包 ... {pct}% ({format_bytes(downloaded)} / {format_bytes(total)})"
            )
        else:
            self.lbl_update_msg.configure(
                text=f"✦ 正在下载更新安装包 ... {format_bytes(downloaded)}"
            )
        self.btn_install_update.set_text("下载中...")

    def set_update_banner_message(self, msg: str, btn_text: str = "一键下载安装") -> None:
        self.lbl_update_msg.configure(text=msg)
        self.btn_install_update.set_text(btn_text)

    def hide_update_banner(self) -> None:
        if self.update_banner_wrap.winfo_ismapped():
            self.update_banner_wrap.pack_forget()

    def show_update_toast(self, text: str, is_error: bool = False) -> None:
        self.lbl_saved.configure(
            text=text,
            fg=PALETTE["rose_text"] if is_error else PALETTE["sky_text"],
        )
        if self._update_toast_job:
            try:
                self.root.after_cancel(self._update_toast_job)
            except Exception:
                pass
        self._update_toast_job = self.root.after(
            3500, lambda: self.lbl_saved.configure(text="", fg=PALETTE["jade_text"])
        )

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        apply_dark_titlebar(self.root)

    def hide_to_tray(self) -> None:
        self.root.withdraw()
        trim_process_memory()

    @property
    def is_visible(self) -> bool:
        try:
            return self.root.state() != "withdrawn"
        except Exception:
            return False

    def refresh(self, view: TrackerViewState, stats: DailyStats) -> None:
        # 1. 状态胶囊与表盘语义色
        if view.mode == TrackerMode.PAUSED:
            p_txt, p_fg, p_bg, p_bd = "● 监控已暂停", PALETTE["text_secondary"], PALETTE["bg_surface_alt"], PALETTE["border"]
            accent = "#64748B"
        elif view.mode == TrackerMode.ALERTING:
            p_txt, p_fg, p_bg, p_bd = "● 请立刻站立休息", PALETTE["amber_text"], PALETTE["amber_soft"], PALETTE["amber"]
            accent = PALETTE["amber"]
        elif view.mode == TrackerMode.STANDING:
            p_txt, p_fg, p_bg, p_bd = "● 站立倒计时中", PALETTE["jade_text"], PALETTE["jade_soft"], PALETTE["jade"]
            accent = PALETTE["jade"]
        elif view.mode == TrackerMode.SNOOZED:
            p_txt = f"● 已推迟 ({format_mmss(view.snooze_remaining)})"
            p_fg, p_bg, p_bd, accent = PALETTE["amber_text"], PALETTE["amber_soft"], PALETTE["amber"], PALETTE["amber"]
        elif view.activity == ActivityKind.INPUT:
            p_txt, p_fg, p_bg, p_bd = "● 正在操控电脑", PALETTE["sky_text"], PALETTE["sky_soft"], "#0284C7"
            accent = PALETTE["sky"]
        elif view.activity == ActivityKind.VIDEO:
            p_txt = f"● {view.activity_detail}"
            p_fg, p_bg, p_bd, accent = PALETTE["amber_text"], PALETTE["amber_soft"], PALETTE["amber"], PALETTE["amber"]
        else:
            p_txt = f"● {view.activity_detail}"
            p_fg, p_bg, p_bd, accent = PALETTE["text_secondary"], PALETTE["bg_surface_alt"], PALETTE["border"], "#64748B"

        self.status_frame.configure(bg=p_bg, highlightbackground=p_bd)
        self.lbl_status_pill.configure(text=p_txt, fg=p_fg, bg=p_bg)

        # 2. 超采样表盘增量重绘（仅当进度桶或颜色变化时重绘，极低 CPU）
        ratio = min(1.0, view.sitting_seconds / max(1.0, view.sit_limit_seconds))
        if ratio >= 0.85 and view.mode == TrackerMode.MONITORING:
            accent = PALETTE["rose"]
        cache_key = (int(round(ratio * 240)), accent)
        if cache_key != self._dial_cache_key:
            self._dial_cache_key = cache_key
            self._dial_img = render_chronograph_dial(
                size=self.dial_size,
                progress=ratio,
                accent_hex=accent,
                bg_hex=PALETTE["bg_surface"],
            )
            self.ring_canvas.itemconfigure(self._dial_item, image=self._dial_img)

        self.ring_canvas.itemconfigure(self._ring_time_id, text=format_mmss(view.sitting_seconds))
        self.ring_canvas.itemconfigure(
            self._ring_limit_id, text=f"/ {format_mmss(view.sit_limit_seconds)}"
        )

        rem = max(0.0, view.sit_limit_seconds - view.sitting_seconds)
        if view.mode == TrackerMode.PAUSED:
            sub_txt, top_txt = "已暂停计时", "监控暂停"
        elif view.mode == TrackerMode.STANDING:
            sub_txt = f"站立剩余 {format_mmss(view.standing_remaining)}"
            top_txt = sub_txt
        elif view.mode == TrackerMode.SNOOZED:
            sub_txt = f"推迟剩余 {format_mmss(view.snooze_remaining)}"
            top_txt = sub_txt
        elif view.activity in (ActivityKind.IDLE, ActivityKind.LOCKED) and view.away_seconds > 0:
            sub_txt = f"已离开 {format_mmss(view.away_seconds)}"
            top_txt = f"距提醒 {format_mmss(rem)}"
        else:
            sub_txt = "实时累计中"
            top_txt = f"距提醒 {format_mmss(rem)}"

        self.ring_canvas.itemconfigure(self._ring_sub_id, text=sub_txt, fill=accent)
        self.lbl_rem_badge.configure(text=top_txt, fg=accent)

        # 3. 操控/看视频比例条与文字
        self._draw_ratio_bar(view.session_input_seconds, view.session_video_seconds)
        self.lbl_breakdown.configure(
            text=(
                f"操控电脑 {format_duration_zh(view.session_input_seconds)}"
                f"   ·   观看视频 {format_duration_zh(view.session_video_seconds)}"
            )
        )
        if view.away_seconds > 0 and view.sitting_seconds > 0:
            left_reset = max(0.0, view.away_reset_seconds - view.away_seconds)
            self.lbl_away_hint.configure(
                text=f"继续离开 {format_mmss(left_reset)} 后自动清零本次计时",
                fg=PALETTE["jade_text"],
            )
        else:
            reset_desc = format_duration_zh(view.away_reset_seconds)
            self.lbl_away_hint.configure(
                text=f"离开电脑超过 {reset_desc} 将自动视为已休息并清零计时",
                fg=PALETTE["text_muted"],
            )

        # 4. 暂停按钮文案
        self.btn_pause.set_text("恢复监控" if view.mode == TrackerMode.PAUSED else "暂停监控")

        # 5. 今日统计
        self.lbl_stat_total.configure(text=format_duration_zh(stats.total_active_seconds))
        self.lbl_stat_input.configure(text=format_duration_zh(stats.input_seconds))
        self.lbl_stat_video.configure(text=format_duration_zh(stats.video_seconds))
        self.lbl_stat_breaks.configure(text=f"{stats.completed_breaks} 次")
        self.lbl_break_total.configure(
            text=f"今日已站立休息 {format_duration_zh(stats.total_break_seconds)}"
        )
