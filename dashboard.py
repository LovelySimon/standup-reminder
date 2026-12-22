"""单画布（单 HWND）高帧率响应式主控面板：
将整个面板绘制在单个 tk.Canvas 上，彻底消除 Windows 多子窗口 HWND 重排卡顿，
实现 60+ FPS 丝滑自由拖拽缩放、圆角卡片与即时生效设置。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Callable

from config import (
    APP_TITLE,
    AUTOSTART_SUBTITLE,
    AUTOSTART_TITLE,
    AppConfig,
    DailyStats,
    is_autostart_enabled,
)
from logger import format_bytes
from mac_ui import activate_macos_app
from platform_support import IS_MACOS
from tracker import ActivityKind, TrackerMode, TrackerViewState, format_duration_zh, format_mmss
from ui_kit import (
    FONT_DISPLAY,
    FONT_ZH,
    PALETTE,
    _rounded_rect_points,
    apply_dark_titlebar,
    apply_window_icons,
    render_app_emblem,
    render_chronograph_dial,
    trim_process_memory,
)
from updater import ReleaseInfo
from version import APP_VERSION


def _blend_hex(hex_a: str, hex_b: str, t: float) -> str:
    a = hex_a.lstrip("#")
    b = hex_b.lstrip("#")
    ra, ga, ba = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
    rb, gb, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
    r = int(round(ra + (rb - ra) * t))
    g = int(round(ga + (gb - ga) * t))
    bl = int(round(ba + (bb - ba) * t))
    return f"#{r:02x}{g:02x}{bl:02x}"


def _derive_3d_colors(bg_hex: str) -> tuple[str, str]:
    """根据按钮底色自动推导立体底部厚边阴影色与顶部高光倒角色。"""
    shadow = _blend_hex(bg_hex, "#040507", 0.62)
    shine = _blend_hex(bg_hex, "#FFFFFF", 0.24)
    return shadow, shine


class _HitItem:
    """单画布立体键帽交互区域（底投影厚边 + 主面 + 顶部高光棱线 + 按压下沉反馈）。"""

    __slots__ = (
        "tag",
        "shadow_id",
        "poly_id",
        "shine_id",
        "text_id",
        "on_click",
        "bg",
        "hover_bg",
        "border",
        "hover_border",
        "fg",
        "shadow_color",
        "shine_color",
        "hover_shine_color",
        "hovered",
        "pressed",
        "box",
        "radius",
    )

    def __init__(
        self,
        tag: str,
        shadow_id: int,
        poly_id: int,
        shine_id: int,
        text_id: int | None,
        on_click: Callable[[], None],
        bg: str,
        hover_bg: str,
        border: str,
        hover_border: str,
        fg: str,
    ) -> None:
        self.tag = tag
        self.shadow_id = shadow_id
        self.poly_id = poly_id
        self.shine_id = shine_id
        self.text_id = text_id
        self.on_click = on_click
        self.bg = bg
        self.hover_bg = hover_bg
        self.border = border
        self.hover_border = hover_border
        self.fg = fg
        self.shadow_color, self.shine_color = _derive_3d_colors(bg)
        _, self.hover_shine_color = _derive_3d_colors(hover_bg)
        self.hovered = False
        self.pressed = False
        self.box: tuple[float, float, float, float] = (0.0, 0.0, 40.0, 24.0)
        self.radius: float = 8.0

    def all_ids(self) -> list[int]:
        ids = [self.shadow_id, self.poly_id, self.shine_id]
        if self.text_id is not None:
            ids.append(self.text_id)
        return ids


class DashboardWindow:
    """丝滑单画布暖黑曜石主控面板：自由缩放无卡顿、超采样表盘、圆角卡片与即时自动保存。"""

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
        self.root.resizable(True, True)
        self.root.minsize(780, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.on_minimize_to_tray)

        self._icon_path = icon_path
        if icon_path and icon_path.exists():
            apply_window_icons(self.root, icon_path)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        win_w = max(780, min(sw - 40, int(config.window_width)))
        win_h = max(560, min(sh - 80, int(config.window_height)))
        x = max(0, (sw - win_w) // 2)
        y = max(0, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{x}+{y}")

        # 状态数据
        self._w = win_w
        self._h = win_h
        self._tab = "timing"  # timing | prefs
        self._focus_timer_mode = False  # 窗口内放大计时器（专注模式）
        self._banner_visible = False
        self._banner_msg = ""
        self._banner_btn_text = "一键下载安装"
        self._toast_text = ""
        self._toast_color = PALETTE["jade_text"]
        self._log_usage_text = (
            f"运行日志上限 {config.max_log_total_mb} MB · 保留 {config.max_log_days} 天（自动定时清理）"
        )
        self._autostart_enabled = is_autostart_enabled()

        # 实时数据缓存（供缩放后即时重排）
        self._status_text = "● 准备就绪"
        self._status_fg = PALETTE["jade_text"]
        self._status_bg = PALETTE["jade_soft"]
        self._status_bd = PALETTE["jade"]
        self._rem_text = f"距提醒 {config.sit_limit_minutes:02d}:00"
        self._rem_color = PALETTE["jade_text"]
        self._time_text = "00:00"
        self._limit_text = f"/ {config.sit_limit_minutes:02d}:00"
        self._sub_text = "实时累计中"
        self._sub_color = PALETTE["jade_text"]
        self._breakdown_text = "操控电脑 0 秒   ·   观看视频 0 秒"
        self._away_text = f"离开电脑超过 {format_duration_zh(config.away_reset_seconds)} 自动清零计时"
        self._away_color = PALETTE["text_muted"]
        self._pause_label = "暂停监控"
        self._stat_vals = ["0 分钟", "0 分钟", "0 分钟", "0 次"]
        self._break_total_text = "今日已站立休息 0 分钟"
        self._last_ratio = 0.0
        self._last_accent = PALETTE["jade"]
        self._last_input_sec = 0.0
        self._last_video_sec = 0.0

        # 图像与防抖状态
        self._emblem_img = render_app_emblem(36)
        self.dial_size = 240
        self._dial_img = render_chronograph_dial(
            size=self.dial_size,
            progress=0.0,
            accent_hex=PALETTE["jade"],
            bg_hex=PALETTE["bg_surface"],
        )
        self._dial_cache_key: tuple[int, int, str] | None = (self.dial_size, 0, PALETTE["jade"])
        self._dial_resize_job: str | None = None
        self._toast_job: str | None = None
        self._hits: dict[str, _HitItem] = {}

        # 整个界面唯一的一个 Win32 子窗口（1 HWND -> 拖拽丝滑流畅）
        self.canvas = tk.Canvas(
            self.root,
            bg=PALETTE["bg_app"],
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self._create_scene_items()
        self._layout(win_w, win_h, allow_dial_redraw=False)

        self.canvas.bind("<Configure>", self._on_canvas_configure)
        apply_dark_titlebar(self.root)
        if self._icon_path and self._icon_path.exists():
            apply_window_icons(self.root, self._icon_path)

    # =========================================================================
    # 场景图初始化（全部元素一次性创建，缩放只更新坐标，不销毁/重建控件）
    # =========================================================================
    def _create_scene_items(self) -> None:
        c = self.canvas
        bg_card = PALETTE["bg_surface"]

        # ---- 1. 顶部栏 ----
        self._id_emblem = c.create_image(0, 0, image=self._emblem_img)
        self._id_title = c.create_text(
            0, 0, anchor="w", text=APP_TITLE, fill=PALETTE["text_primary"], font=(FONT_ZH, 15, "bold")
        )
        self._id_subtitle = c.create_text(
            0, 0, anchor="w", text=f"RHYTHM MONITOR · v{APP_VERSION}", fill=PALETTE["text_muted"],
            font=(FONT_DISPLAY, 8, "normal"),
        )
        self._id_status_bg = self._make_poly(PALETTE["jade_soft"], PALETTE["jade"])
        self._id_status_txt = c.create_text(
            0, 0, text=self._status_text, fill=PALETTE["jade_text"], font=(FONT_ZH, 9, "bold")
        )

        # 右上角工具胶囊按钮
        self._btn_check = self._make_button(
            "hdr_check", "检查更新", self.on_check_update,
            PALETTE["bg_surface"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_secondary"], font_size=9,
        )
        self._btn_logs = self._make_button(
            "hdr_logs", "运行日志", self.on_open_logs,
            PALETTE["bg_surface"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_secondary"], font_size=9,
        )
        self._btn_tray = self._make_button(
            "hdr_tray", "隐藏到菜单栏" if IS_MACOS else "最小化托盘", self.on_minimize_to_tray,
            PALETTE["bg_surface"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_secondary"], font_size=9,
        )
        self._btn_quit = self._make_button(
            "hdr_quit", "退出", self.on_quit,
            PALETTE["rose_soft"], "#421825", "#5C2032", PALETTE["rose"],
            PALETTE["rose_text"], font_size=9, bold=True,
        )

        # ---- 2. 可折叠更新横幅 ----
        self._banner_ids: list[int] = []
        self._id_banner_bg = self._make_poly(PALETTE["jade_soft"], PALETTE["jade"])
        self._id_banner_txt = c.create_text(
            0, 0, anchor="w", text="", fill=PALETTE["jade_text"], font=(FONT_ZH, 9, "bold")
        )
        self._btn_upd_install = self._make_button(
            "upd_install", "一键下载安装", self.on_install_update,
            PALETTE["jade"], "#059669", "#6EE7B7", "#A7F3D0", "#031F17", font_size=9, bold=True,
        )
        self._btn_upd_page = self._make_button(
            "upd_page", "发布页", self.on_open_release_page,
            "#12392F", "#184C3F", "#1E6B58", PALETTE["jade"], PALETTE["jade_text"], font_size=8,
        )
        self._btn_upd_close = self._make_button(
            "upd_close", "×", self.hide_update_banner,
            "#12392F", "#184C3F", "#1E6B58", PALETTE["jade"], PALETTE["jade_text"], font_size=10, bold=True,
        )
        self._banner_ids = [
            self._id_banner_bg,
            self._id_banner_txt,
            *self._btn_upd_install.all_ids(),
            *self._btn_upd_page.all_ids(),
            *self._btn_upd_close.all_ids(),
        ]
        self._set_items_state(self._banner_ids, "hidden")

        # ---- 3. 左栏主卡（表盘 + 比例条 + 4 操作按钮） ----
        self._id_left_card = self._make_poly(bg_card, PALETTE["border"])
        self._id_left_title = c.create_text(
            0, 0, anchor="w", text="本次连续久坐", fill=PALETTE["text_primary"], font=(FONT_ZH, 11, "bold")
        )
        self._btn_zoom_timer = self._make_button(
            "act_zoom", "放大计时", self._toggle_focus_timer,
            PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_secondary"], font_size=8,
        )
        self._id_rem_badge = c.create_text(
            0, 0, anchor="e", text=self._rem_text, fill=PALETTE["jade_text"], font=(FONT_DISPLAY, 10, "bold")
        )

        self._id_dial_img = c.create_image(0, 0, image=self._dial_img, tags=("dial_hit",))
        self._id_dial_time = c.create_text(
            0, 0, text=self._time_text, fill=PALETTE["text_primary"], font=(FONT_DISPLAY, 38, "bold"),
            tags=("dial_hit",),
        )
        self._id_dial_limit = c.create_text(
            0, 0, text=self._limit_text, fill=PALETTE["text_muted"], font=(FONT_DISPLAY, 12, "normal"),
            tags=("dial_hit",),
        )
        self._id_dial_sub = c.create_text(
            0, 0, text=self._sub_text, fill=PALETTE["jade_text"], font=(FONT_ZH, 9, "bold"),
            tags=("dial_hit",),
        )
        c.tag_bind("dial_hit", "<Double-Button-1>", lambda _e: self._toggle_focus_timer())

        self._id_ratio_bg = c.create_rectangle(0, 0, 1, 1, fill="#1F2430", outline="")
        self._id_ratio_in = c.create_rectangle(0, 0, 0, 0, fill=PALETTE["sky"], outline="")
        self._id_ratio_vid = c.create_rectangle(0, 0, 0, 0, fill=PALETTE["amber"], outline="")

        self._id_breakdown = c.create_text(
            0, 0, text=self._breakdown_text, fill=PALETTE["text_secondary"], font=(FONT_ZH, 9)
        )
        self._id_away = c.create_text(
            0, 0, text=self._away_text, fill=PALETTE["text_muted"], font=(FONT_ZH, 8)
        )

        self._btn_stand = self._make_button(
            "act_stand", "立刻站立倒计时", self.on_stand_now,
            PALETTE["jade"], "#059669", "#34D399", "#6EE7B7", "#031F17", font_size=10, bold=True,
        )
        self._btn_preview = self._make_button(
            "act_preview", "预览大屏提醒", self.on_test_alert,
            PALETTE["amber_soft"], "#422414", "#B45309", PALETTE["amber_bright"], PALETTE["amber_text"],
            font_size=10, bold=True,
        )
        self._btn_pause = self._make_button(
            "act_pause", "暂停监控", self.on_toggle_pause,
            PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_primary"], font_size=9,
        )
        self._btn_reset = self._make_button(
            "act_reset", "重置计时", self.on_reset,
            PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_secondary"], font_size=9,
        )

        # ---- 4. 右上：今日统计卡 ----
        self._id_stats_card = self._make_poly(bg_card, PALETTE["border"])
        self._id_stats_title = c.create_text(
            0, 0, anchor="w", text="今日用屏与站立统计", fill=PALETTE["text_primary"], font=(FONT_ZH, 11, "bold")
        )
        self._id_break_total = c.create_text(
            0, 0, anchor="e", text=self._break_total_text, fill=PALETTE["jade_text"], font=(FONT_ZH, 9)
        )

        stat_defs = [
            ("今日活跃", PALETTE["text_primary"], "#64748B"),
            ("操控电脑", PALETTE["sky_text"], PALETTE["sky"]),
            ("观看视频", PALETTE["amber_text"], PALETTE["amber"]),
            ("站立次数", PALETTE["jade_text"], PALETTE["jade"]),
        ]
        self._stat_tiles: list[tuple[int, int, int, int]] = []
        for idx, (label, vcol, scol) in enumerate(stat_defs):
            box = self._make_poly(PALETTE["bg_surface_alt"], PALETTE["border"])
            strip = c.create_rectangle(0, 0, 1, 1, fill=scol, outline="")
            val_id = c.create_text(0, 0, text=self._stat_vals[idx], fill=vcol, font=(FONT_ZH, 11, "bold"))
            lbl_id = c.create_text(0, 0, text=label, fill=PALETTE["text_muted"], font=(FONT_ZH, 8))
            self._stat_tiles.append((box, strip, val_id, lbl_id))

        # ---- 5. 右下：规则与偏好卡 ----
        self._id_cfg_card = self._make_poly(bg_card, PALETTE["border"])
        self._btn_tab_timing = self._make_button(
            "tab_timing", "计时规则", lambda: self._switch_tab("timing"),
            PALETTE["bg_elevated"], PALETTE["bg_elevated"], PALETTE["border_light"], PALETTE["border_light"],
            PALETTE["text_primary"], font_size=9, bold=True,
        )
        self._btn_tab_prefs = self._make_button(
            "tab_prefs", "检测与偏好", lambda: self._switch_tab("prefs"),
            PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_secondary"], font_size=9, bold=False,
        )
        self._id_toast = c.create_text(
            0, 0, anchor="e", text="", fill=PALETTE["jade_text"], font=(FONT_ZH, 9, "bold")
        )
        self._id_log_info = c.create_text(
            0, 0, anchor="e", text=self._log_usage_text, fill=PALETTE["text_muted"], font=(FONT_ZH, 8)
        )

        self._right_panel_ids: list[int] = [
            self._id_stats_card,
            self._id_stats_title,
            self._id_break_total,
            self._id_cfg_card,
            *self._btn_tab_timing.all_ids(),
            *self._btn_tab_prefs.all_ids(),
            self._id_toast,
            self._id_log_info,
        ]
        for box, strip, val_id, lbl_id in self._stat_tiles:
            self._right_panel_ids.extend([box, strip, val_id, lbl_id])

        # ---- Tab 1: 计时规则 ----
        self._timing_ids: list[int] = []
        self._timing_rows: list[tuple[int, int, int | None]] = []
        timing_meta = [
            ("久坐提醒阈值", "连续操控电脑或看视频达到此时长后弹出大屏提醒"),
            ("默认站立倒计时", "点击「我站起来了」后默认启动的倒计时长度"),
            ("稍后提醒时长", "点击「稍后再提醒」后再次弹出的间隔时间"),
            ("离开自动清零", "离开电脑无操作且无视频播放满该时长自动重置"),
        ]
        for idx, (t_str, s_str) in enumerate(timing_meta):
            tid = c.create_text(0, 0, anchor="w", text=t_str, fill=PALETTE["text_primary"], font=(FONT_ZH, 10, "bold"))
            sid = c.create_text(0, 0, anchor="w", text=s_str, fill=PALETTE["text_muted"], font=(FONT_ZH, 8))
            div = c.create_line(0, 0, 1, 0, fill="#1E222D") if idx < len(timing_meta) - 1 else None
            self._timing_rows.append((tid, sid, div))
            self._timing_ids.extend([tid, sid] + ([div] if div else []))

        # 3 个步进器（第 0、2、3 行）+ 1 个分段时长选择器（第 1 行）
        self._step_sit = self._make_stepper("sit", lambda d: self._step_value("sit", d))
        self._step_snooze = self._make_stepper("snooze", lambda d: self._step_value("snooze", d))
        self._step_away = self._make_stepper("away", lambda d: self._step_value("away", d))
        for m_btn, lbl_id, p_btn in (self._step_sit, self._step_snooze, self._step_away):
            self._timing_ids.extend([*m_btn.all_ids(), lbl_id, *p_btn.all_ids()])

        self._stand_pills: dict[int, _HitItem] = {}
        for mins in (1, 2, 3, 5):
            btn = self._make_button(
                f"stand_{mins}", f"{mins} 分", lambda m=mins: self._select_stand_minutes(m),
                PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
                PALETTE["text_secondary"], font_size=9,
            )
            self._stand_pills[mins] = btn
            self._timing_ids.extend(btn.all_ids())

        # ---- Tab 2: 检测与偏好（7 个滑动开关） ----
        self._prefs_ids: list[int] = []
        self._pref_rows: list[tuple[str, int, int, int | None, int, int]] = []
        prefs_meta = [
            ("detect_video", "监控观看视频", "不动键鼠看视频时也累计久坐时间"),
            ("all_audio", "全部声音视为活跃", "包含网易云 / QQ 音乐 / Spotify 等播放"),
            ("play_sound", "提示音效", "大屏弹出和站立倒计时完成时轻声提示"),
            ("multi_mon", "多显示器同步提醒", "连接多块屏幕时在所有屏幕同步显示"),
            ("pause_cheat", "防偷懒暂停倒计时", "站立倒计时期间提前回座动键鼠则暂停"),
            ("auto_update", "启动自动检查更新", "每次启动后静默检查 GitHub 最新版本"),
            ("autostart", AUTOSTART_TITLE, AUTOSTART_SUBTITLE),
        ]
        for idx, (key, t_str, s_str) in enumerate(prefs_meta):
            tid = c.create_text(0, 0, anchor="w", text=t_str, fill=PALETTE["text_primary"], font=(FONT_ZH, 9, "bold"))
            sid = c.create_text(0, 0, anchor="w", text=s_str, fill=PALETTE["text_muted"], font=(FONT_ZH, 8))
            div = c.create_line(0, 0, 1, 0, fill="#1E222D") if idx < len(prefs_meta) - 1 else None
            tag = f"sw_{key}"
            track = c.create_polygon(
                _rounded_rect_points(0, 0, 42, 22, 11),
                smooth=False,
                fill="#2A303E", outline="#3A4254", width=1, tags=(tag,),
            )
            thumb = c.create_oval(3, 3, 19, 19, fill="#FFFFFF", outline="", tags=(tag,))
            c.tag_bind(tag, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda _e: c.configure(cursor=""))
            c.tag_bind(tag, "<Button-1>", lambda _e, k=key: self._toggle_pref(k))

            self._pref_rows.append((key, tid, sid, div, track, thumb))
            self._prefs_ids.extend([tid, sid, track, thumb] + ([div] if div else []))

        self._sync_controls_visual()
        self._set_items_state(self._prefs_ids, "hidden")

    def _make_poly(self, fill: str, outline: str) -> int:
        return self.canvas.create_polygon(
            _rounded_rect_points(0, 0, 20, 20, 8),
            smooth=False,
            fill=fill,
            outline=outline,
            width=1 if outline else 0,
        )

    def _make_button(
        self,
        tag: str,
        text: str,
        on_click: Callable[[], None],
        bg: str,
        hover_bg: str,
        border: str,
        hover_border: str,
        fg: str,
        font_size: int = 9,
        bold: bool = False,
    ) -> _HitItem:
        c = self.canvas
        shadow_col, shine_col = _derive_3d_colors(bg)
        shadow = c.create_polygon(
            _rounded_rect_points(0, 2, 40, 26, 8),
            smooth=False,
            fill=shadow_col,
            outline="",
            tags=(tag,),
        )
        poly = c.create_polygon(
            _rounded_rect_points(0, 0, 40, 24, 8),
            smooth=False,
            fill=bg,
            outline=border if border else "",
            width=1 if border else 0,
            tags=(tag,),
        )
        shine = c.create_line(8, 1, 32, 1, fill=shine_col, width=1, tags=(tag,))
        txt = c.create_text(
            0, 0, text=text, fill=fg, font=(FONT_ZH, font_size, "bold" if bold else "normal"), tags=(tag,)
        )
        item = _HitItem(tag, shadow, poly, shine, txt, on_click, bg, hover_bg, border, hover_border, fg)
        self._hits[tag] = item

        c.tag_bind(tag, "<Enter>", lambda _e, t=tag: self._on_hit_enter(t))
        c.tag_bind(tag, "<Leave>", lambda _e, t=tag: self._on_hit_leave(t))
        c.tag_bind(tag, "<ButtonPress-1>", lambda _e, t=tag: self._on_hit_press(t))
        c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, t=tag: self._on_hit_release(t))
        return item

    def _make_stepper(
        self, key: str, on_delta: Callable[[int], None]
    ) -> tuple[_HitItem, int, _HitItem]:
        minus_btn = self._make_button(
            f"step_{key}_m", "−", lambda: on_delta(-1),
            PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_primary"], font_size=11, bold=True,
        )
        lbl = self.canvas.create_text(
            0, 0, text="", fill=PALETTE["text_primary"], font=(FONT_DISPLAY, 11, "bold")
        )
        plus_btn = self._make_button(
            f"step_{key}_p", "+", lambda: on_delta(1),
            PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
            PALETTE["text_primary"], font_size=11, bold=True,
        )
        return minus_btn, lbl, plus_btn

    def _on_hit_enter(self, tag: str) -> None:
        it = self._hits[tag]
        it.hovered = True
        self.canvas.itemconfigure(it.poly_id, fill=it.hover_bg, outline=it.hover_border or "")
        self.canvas.itemconfigure(it.shine_id, fill=it.hover_shine_color)
        self.canvas.configure(cursor="hand2")

    def _on_hit_leave(self, tag: str) -> None:
        it = self._hits[tag]
        it.hovered = False
        was_pressed = it.pressed
        it.pressed = False
        self.canvas.itemconfigure(it.poly_id, fill=it.bg, outline=it.border or "")
        self.canvas.itemconfigure(it.shine_id, fill=it.shine_color)
        if was_pressed:
            self._apply_button_geometry(it)
        self.canvas.configure(cursor="")

    def _on_hit_press(self, tag: str) -> None:
        it = self._hits[tag]
        it.pressed = True
        self._apply_button_geometry(it)
        self.canvas.itemconfigure(it.shine_id, fill=it.bg)

    def _on_hit_release(self, tag: str) -> None:
        it = self._hits[tag]
        was_pressed = it.pressed
        it.pressed = False
        self._apply_button_geometry(it)
        self.canvas.itemconfigure(
            it.shine_id, fill=it.hover_shine_color if it.hovered else it.shine_color
        )
        if was_pressed and it.hovered:
            it.on_click()

    def _style_button(
        self, it: _HitItem, bg: str, hover_bg: str, border: str, hover_border: str, fg: str
    ) -> None:
        it.bg = bg
        it.hover_bg = hover_bg
        it.border = border
        it.hover_border = hover_border
        it.fg = fg
        it.shadow_color, it.shine_color = _derive_3d_colors(bg)
        _, it.hover_shine_color = _derive_3d_colors(hover_bg)
        self.canvas.itemconfigure(it.shadow_id, fill=it.shadow_color)
        self.canvas.itemconfigure(
            it.poly_id,
            fill=it.hover_bg if it.hovered else it.bg,
            outline=(it.hover_border if it.hovered else it.border) or "",
        )
        self.canvas.itemconfigure(
            it.shine_id,
            fill=it.hover_shine_color if it.hovered else it.shine_color,
        )
        if it.text_id is not None:
            self.canvas.itemconfigure(it.text_id, fill=fg)

    def _place_poly(self, item_id: int, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
        self.canvas.coords(item_id, *_rounded_rect_points(x1, y1, x2, y2, r))

    def _apply_button_geometry(self, it: _HitItem) -> None:
        x1, y1, x2, y2 = it.box
        r = it.radius
        # 底部立体厚边（固定在原位 +2.5px，形成物理键帽底座）
        self._place_poly(it.shadow_id, x1, y1 + 2.5, x2, y2 + 2.5, r)
        # 按下时键帽面整体下沉 1.5px 压入底座，松手回弹
        dy = 1.5 if it.pressed else 0.0
        self._place_poly(it.poly_id, x1, y1 + dy, x2, y2 + dy, r)
        inset = max(4.0, min(r + 1.0, (x2 - x1) / 3.0))
        self.canvas.coords(it.shine_id, round(x1 + inset), round(y1 + dy + 1), round(x2 - inset), round(y1 + dy + 1))
        if it.text_id is not None:
            self.canvas.coords(it.text_id, (x1 + x2) / 2.0, (y1 + y2) / 2.0 + dy)

    def _place_button(
        self, it: _HitItem, x1: float, y1: float, x2: float, y2: float, r: float
    ) -> None:
        it.box = (x1, y1, x2, y2)
        it.radius = r
        self._apply_button_geometry(it)

    def _set_items_state(self, ids: list[int], state: str) -> None:
        for item_id in ids:
            self.canvas.itemconfigure(item_id, state=state)

    # =========================================================================
    # 单次 O(N) 坐标布局（拖拽期间纯矢量坐标重排，60+ FPS 丝滑跟手）
    # =========================================================================
    def _on_canvas_configure(self, event) -> None:
        w, h = event.width, event.height
        if w < 200 or h < 200 or (w == self._w and h == self._h):
            return
        self._w, self._h = w, h
        self._layout(w, h, allow_dial_redraw=False)

        # 仅在停止拖动 120ms 后按需高清重绘表盘，拖动期间零 Pillow 耗时
        if self._dial_resize_job:
            try:
                self.root.after_cancel(self._dial_resize_job)
            except Exception:
                pass
        self._dial_resize_job = self.root.after(120, self._commit_dial_resize)

    def _layout(self, w: int, h: int, allow_dial_redraw: bool = True) -> None:
        c = self.canvas
        pad = 24

        # ---- 1. 顶部栏 ----
        hdr_cy = 38
        c.coords(self._id_emblem, pad + 18, hdr_cy)
        c.coords(self._id_title, pad + 48, hdr_cy - 9)
        c.coords(self._id_subtitle, pad + 48, hdr_cy + 12)

        # 右侧按钮从右向左排
        rx = w - pad
        for it, bw in (
            (self._btn_quit, 56),
            (self._btn_tray, 100 if IS_MACOS else 88),
            (self._btn_logs, 76),
            (self._btn_check, 76),
        ):
            self._place_button(it, rx - bw, hdr_cy - 16, rx, hdr_cy + 16, 10)
            rx -= bw + 8

        # 实时状态胶囊（自动适应文字长度且绝不与右侧按钮重叠）
        sx1 = pad + 210
        max_sw = max(84, rx - sx1 - 10)
        est_sw = min(max_sw, max(106, len(self._status_text) * 11 + 26))
        self._place_poly(self._id_status_bg, sx1, hdr_cy - 14, sx1 + est_sw, hdr_cy + 14, 14)
        c.coords(self._id_status_txt, sx1 + est_sw / 2.0, hdr_cy)

        # ---- 2. 更新横幅 ----
        body_top = 74
        if self._banner_visible:
            by1, by2 = 74, 114
            bcy = (by1 + by2) / 2.0
            self._place_poly(self._id_banner_bg, pad, by1, w - pad, by2, 12)
            c.coords(self._id_banner_txt, pad + 14, bcy)
            bx = w - pad - 10
            self._place_button(self._btn_upd_close, bx - 28, bcy - 14, bx, bcy + 14, 8)
            bx -= 34
            self._place_button(self._btn_upd_page, bx - 62, bcy - 14, bx, bcy + 14, 8)
            bx -= 68
            self._place_button(self._btn_upd_install, bx - 102, bcy - 14, bx, bcy + 14, 8)
            body_top = 126

        # ---- 3. 双栏主体区域（或专注放大计时器全宽模式） ----
        body_bot = h - 20
        body_w = max(400, w - 2 * pad)
        gap = 16
        if self._focus_timer_mode:
            lx1, lx2 = pad, w - pad
            rx1, rx2 = lx2 + gap, w - pad
        else:
            left_w = max(310, int(body_w * 0.44))
            lx1, lx2 = pad, pad + left_w
            rx1, rx2 = lx2 + gap, w - pad

        # 左栏卡片（专注模式下铺满整个窗口）
        self._place_poly(self._id_left_card, lx1, body_top, lx2, body_bot, 16)
        c.coords(self._id_left_title, lx1 + 22, body_top + 26)
        self._place_button(self._btn_zoom_timer, lx1 + 128, body_top + 13, lx1 + 198, body_top + 39, 8)
        c.coords(self._id_rem_badge, lx2 - 22, body_top + 26)

        # 左栏底部锚定元素（普通模式两排 2x2；专注放大模式单排紧凑布局，给大表盘留出最大纵向空间）
        if self._focus_timer_mode:
            ctrl_w = min(640.0, (lx2 - lx1) - 44)
            inner_lx1 = (lx1 + lx2 - ctrl_w) / 2.0
            inner_lx2 = inner_lx1 + ctrl_w
            btn_gap = 10.0
            q_w = (ctrl_w - 3 * btn_gap) / 4.0
            r1_y2 = body_bot - 16
            r1_y1 = r1_y2 - 38
            bx = inner_lx1
            for btn in (self._btn_stand, self._btn_preview, self._btn_pause, self._btn_reset):
                self._place_button(btn, bx, r1_y1, bx + q_w, r1_y2, 10)
                bx += q_w + btn_gap
            lcx = (lx1 + lx2) / 2.0
            away_y = r1_y1 - 16
            brk_y = away_y - 18
            bar_y = brk_y - 16
        else:
            inner_lx1, inner_lx2 = lx1 + 22, lx2 - 22
            inner_lw = inner_lx2 - inner_lx1
            half_btn_w = (inner_lw - 10) / 2.0

            r2_y2 = body_bot - 18
            r2_y1 = r2_y2 - 36
            self._place_button(self._btn_pause, inner_lx1, r2_y1, inner_lx1 + half_btn_w, r2_y2, 10)
            self._place_button(self._btn_reset, inner_lx2 - half_btn_w, r2_y1, inner_lx2, r2_y2, 10)

            r1_y2 = r2_y1 - 10
            r1_y1 = r1_y2 - 42
            self._place_button(self._btn_stand, inner_lx1, r1_y1, inner_lx1 + half_btn_w, r1_y2, 12)
            self._place_button(self._btn_preview, inner_lx2 - half_btn_w, r1_y1, inner_lx2, r1_y2, 12)

            lcx = (lx1 + lx2) / 2.0
            away_y = r1_y1 - 18
            brk_y = away_y - 19
            bar_y = brk_y - 18

        c.coords(self._id_away, lcx, away_y)
        c.coords(self._id_breakdown, lcx, brk_y)
        self._layout_ratio_bar(inner_lx1, bar_y, inner_lx2)

        # 表盘居中于上方剩余空间
        dial_top = body_top + 44
        dial_bot = bar_y - 10
        dial_cy = (dial_top + dial_bot) / 2.0
        c.coords(self._id_dial_img, lcx, dial_cy)

        sc = self.dial_size / 256.0
        c.coords(self._id_dial_time, lcx, dial_cy - 12 * sc)
        c.coords(self._id_dial_limit, lcx, dial_cy + 30 * sc)
        c.coords(self._id_dial_sub, lcx, dial_cy + 56 * sc)

        if allow_dial_redraw:
            self._commit_dial_resize()

        if self._focus_timer_mode:
            return

        # ---- 4. 右上：今日统计卡片 ----
        st_y1 = body_top
        st_y2 = body_top + 126
        self._place_poly(self._id_stats_card, rx1, st_y1, rx2, st_y2, 16)
        c.coords(self._id_stats_title, rx1 + 20, st_y1 + 24)
        c.coords(self._id_break_total, rx2 - 20, st_y1 + 24)

        tile_gap = 10
        tile_inner_w = (rx2 - rx1) - 40
        tile_w = (tile_inner_w - 3 * tile_gap) / 4.0
        ty1, ty2 = st_y1 + 44, st_y2 - 16
        for idx, (box, strip, val_id, lbl_id) in enumerate(self._stat_tiles):
            tx1 = rx1 + 20 + idx * (tile_w + tile_gap)
            tx2 = tx1 + tile_w
            tcx = (tx1 + tx2) / 2.0
            self._place_poly(box, tx1, ty1, tx2, ty2, 10)
            c.coords(strip, tx1 + 10, ty1 + 1, tx2 - 10, ty1 + 3)
            c.coords(val_id, tcx, ty1 + 26)
            c.coords(lbl_id, tcx, ty1 + 48)

        # ---- 5. 右下：规则与偏好卡片 ----
        cfg_y1 = st_y2 + 14
        cfg_y2 = body_bot
        self._place_poly(self._id_cfg_card, rx1, cfg_y1, rx2, cfg_y2, 16)

        tab_y1, tab_y2 = cfg_y1 + 16, cfg_y1 + 48
        self._place_button(self._btn_tab_timing, rx1 + 20, tab_y1, rx1 + 114, tab_y2, 9)
        self._place_button(self._btn_tab_prefs, rx1 + 122, tab_y1, rx1 + 216, tab_y2, 9)
        c.coords(self._id_toast, rx2 - 20, (tab_y1 + tab_y2) / 2.0)
        c.coords(self._id_log_info, rx2 - 20, cfg_y2 - 14)

        # 内容行区域（随卡片高度均匀分配，任何尺寸都整洁不裁剪）
        rows_top = tab_y2 + 12
        rows_bot = cfg_y2 - 28
        rows_h = max(160, rows_bot - rows_top)
        ix1, ix2 = rx1 + 20, rx2 - 20

        # Tab 1: 4 行计时规则
        step_h = rows_h / 4.0
        for idx, (tid, sid, div) in enumerate(self._timing_rows):
            ry_top = rows_top + idx * step_h
            rcy = ry_top + step_h / 2.0
            c.coords(tid, ix1, rcy - 9)
            c.coords(sid, ix1, rcy + 10)
            if div is not None:
                c.coords(div, ix1, ry_top + step_h, ix2, ry_top + step_h)

            if idx == 1:
                # 1 / 2 / 3 / 5 分胶囊
                px = ix2
                for mins in (5, 3, 2, 1):
                    pb = self._stand_pills[mins]
                    self._place_button(pb, px - 46, rcy - 15, px, rcy + 15, 9)
                    px -= 52
            else:
                stepper = {0: self._step_sit, 2: self._step_snooze, 3: self._step_away}[idx]
                m_btn, lbl_id, p_btn = stepper
                self._place_button(p_btn, ix2 - 32, rcy - 15, ix2, rcy + 15, 9)
                c.coords(lbl_id, ix2 - 74, rcy)
                self._place_button(m_btn, ix2 - 148, rcy - 15, ix2 - 116, rcy + 15, 9)

        # Tab 2: 7 行偏好开关
        pref_h = rows_h / 7.0
        show_sub = pref_h >= 34
        for idx, (key, tid, sid, div, track, thumb) in enumerate(self._pref_rows):
            ry_top = rows_top + idx * pref_h
            rcy = ry_top + pref_h / 2.0
            if show_sub:
                c.coords(tid, ix1, rcy - 7)
                c.coords(sid, ix1, rcy + 9)
                if self._tab == "prefs":
                    c.itemconfigure(sid, state="normal")
            else:
                c.coords(tid, ix1, rcy)
                c.itemconfigure(sid, state="hidden")
            if div is not None:
                c.coords(div, ix1, ry_top + pref_h, ix2, ry_top + pref_h)

            sw_x1, sw_y1, sw_x2, sw_y2 = ix2 - 44, rcy - 11, ix2, rcy + 11
            self._place_poly(track, sw_x1, sw_y1, sw_x2, sw_y2, 11)
            is_on = self._get_pref_value(key)
            tx = (sw_x2 - 19) if is_on else (sw_x1 + 3)
            c.coords(thumb, tx, sw_y1 + 3, tx + 16, sw_y1 + 19)

    def _layout_ratio_bar(self, x1: float, y: float, x2: float) -> None:
        c = self.canvas
        c.coords(self._id_ratio_bg, x1, y - 3, x2, y + 3)
        total = self._last_input_sec + self._last_video_sec
        if total <= 0:
            c.coords(self._id_ratio_in, x1, y - 3, x1, y + 3)
            c.coords(self._id_ratio_vid, x1, y - 3, x1, y + 3)
            return
        w = max(1.0, x2 - x1)
        in_x = x1 + w * (self._last_input_sec / total)
        c.coords(self._id_ratio_in, x1, y - 3, in_x, y + 3)
        if self._last_video_sec > 0 and in_x < x2:
            c.coords(self._id_ratio_vid, in_x, y - 3, x2, y + 3)
        else:
            c.coords(self._id_ratio_vid, x2, y - 3, x2, y + 3)

    def _commit_dial_resize(self) -> None:
        self._dial_resize_job = None
        if not self.is_visible:
            return
        pad = 24
        body_top = 126 if self._banner_visible else 74
        body_w = max(400, self._w - 2 * pad)
        card_w = body_w if self._focus_timer_mode else max(310, int(body_w * 0.44))
        reserved_h = 152 if self._focus_timer_mode else 200
        avail_h = (self._h - 20) - body_top - reserved_h
        max_cap = 660 if self._focus_timer_mode else 520
        new_size = max(192, min(max_cap, int(min(card_w - 36, avail_h))))
        new_size = (new_size // 16) * 16
        if new_size != self.dial_size:
            self.dial_size = new_size
            sc = new_size / 256.0
            self.canvas.itemconfigure(
                self._id_dial_time, font=(FONT_DISPLAY, max(28, int(40 * sc)), "bold")
            )
            self.canvas.itemconfigure(
                self._id_dial_limit, font=(FONT_DISPLAY, max(10, int(13 * sc)), "normal")
            )
            self.canvas.itemconfigure(
                self._id_dial_sub, font=(FONT_ZH, max(8, int(10 * sc)), "bold")
            )
            self._dial_cache_key = None
            self._render_dial_if_needed(self._last_ratio, self._last_accent)
            self._layout(self._w, self._h, allow_dial_redraw=False)

    def _toggle_focus_timer(self) -> None:
        self._focus_timer_mode = not self._focus_timer_mode
        if self._focus_timer_mode:
            self._set_items_state(self._right_panel_ids, "hidden")
            self._set_items_state(self._timing_ids, "hidden")
            self._set_items_state(self._prefs_ids, "hidden")
            self.canvas.itemconfigure(self._btn_zoom_timer.text_id, text="还原面板")
            self._style_button(
                self._btn_zoom_timer,
                PALETTE["jade_soft"], "#144236", PALETTE["jade"], PALETTE["jade_bright"], PALETTE["jade_text"],
            )
        else:
            self._set_items_state(self._right_panel_ids, "normal")
            self._set_items_state(self._timing_ids, "normal" if self._tab == "timing" else "hidden")
            self._set_items_state(self._prefs_ids, "normal" if self._tab == "prefs" else "hidden")
            self.canvas.itemconfigure(self._btn_zoom_timer.text_id, text="放大计时")
            self._style_button(
                self._btn_zoom_timer,
                PALETTE["bg_surface_alt"], PALETTE["bg_elevated"], PALETTE["border"], PALETTE["border_light"],
                PALETTE["text_secondary"],
            )
        self._layout(self._w, self._h, allow_dial_redraw=True)

    def _render_dial_if_needed(self, ratio: float, accent: str) -> None:
        self._last_ratio = ratio
        self._last_accent = accent
        cache_key = (self.dial_size, int(round(ratio * 240)), accent)
        if cache_key != self._dial_cache_key:
            self._dial_cache_key = cache_key
            self._dial_img = render_chronograph_dial(
                size=self.dial_size,
                progress=ratio,
                accent_hex=accent,
                bg_hex=PALETTE["bg_surface"],
                ring_width=max(11, int(14 * (self.dial_size / 256.0))),
            )
            self.canvas.itemconfigure(self._id_dial_img, image=self._dial_img)

    # =========================================================================
    # 交互与设置同步
    # =========================================================================
    def _switch_tab(self, tab_key: str) -> None:
        if tab_key == self._tab:
            return
        self._tab = tab_key
        is_timing = tab_key == "timing"
        self._set_items_state(self._timing_ids, "normal" if is_timing else "hidden")
        self._set_items_state(self._prefs_ids, "hidden" if is_timing else "normal")
        self._style_button(
            self._btn_tab_timing,
            PALETTE["bg_elevated"] if is_timing else PALETTE["bg_surface_alt"],
            PALETTE["bg_elevated"],
            PALETTE["border_light"] if is_timing else PALETTE["border"],
            PALETTE["border_light"],
            PALETTE["text_primary"] if is_timing else PALETTE["text_secondary"],
        )
        self._style_button(
            self._btn_tab_prefs,
            PALETTE["bg_elevated"] if not is_timing else PALETTE["bg_surface_alt"],
            PALETTE["bg_elevated"],
            PALETTE["border_light"] if not is_timing else PALETTE["border"],
            PALETTE["border_light"],
            PALETTE["text_primary"] if not is_timing else PALETTE["text_secondary"],
        )
        self._layout(self._w, self._h, allow_dial_redraw=False)

    def _step_value(self, key: str, delta: int) -> None:
        if key == "sit":
            self.config.sit_limit_minutes = max(5, min(180, self.config.sit_limit_minutes + delta * 5))
        elif key == "snooze":
            self.config.snooze_minutes = max(1, min(30, self.config.snooze_minutes + delta))
        elif key == "away":
            self.config.away_reset_seconds = max(30, min(600, self.config.away_reset_seconds + delta * 30))
        self._sync_controls_visual()
        self._auto_save()

    def _select_stand_minutes(self, minutes: int) -> None:
        if self.config.stand_countdown_minutes != minutes:
            self.config.stand_countdown_minutes = minutes
            self._sync_controls_visual()
            self._auto_save()

    def _get_pref_value(self, key: str) -> bool:
        mapping = {
            "detect_video": self.config.detect_video,
            "all_audio": self.config.count_all_audio_as_video,
            "play_sound": self.config.play_sound,
            "multi_mon": self.config.multi_monitor_overlay,
            "pause_cheat": self.config.pause_countdown_on_activity,
            "auto_update": self.config.auto_check_updates,
            "autostart": self._autostart_enabled,
        }
        return bool(mapping[key])

    def _toggle_pref(self, key: str) -> None:
        if key == "detect_video":
            self.config.detect_video = not self.config.detect_video
        elif key == "all_audio":
            self.config.count_all_audio_as_video = not self.config.count_all_audio_as_video
        elif key == "play_sound":
            self.config.play_sound = not self.config.play_sound
        elif key == "multi_mon":
            self.config.multi_monitor_overlay = not self.config.multi_monitor_overlay
        elif key == "pause_cheat":
            self.config.pause_countdown_on_activity = not self.config.pause_countdown_on_activity
        elif key == "auto_update":
            self.config.auto_check_updates = not self.config.auto_check_updates
        elif key == "autostart":
            self._autostart_enabled = not self._autostart_enabled
        self._sync_controls_visual()
        self._layout(self._w, self._h, allow_dial_redraw=False)
        self._auto_save()

    def _sync_controls_visual(self) -> None:
        c = self.canvas
        c.itemconfigure(self._step_sit[1], text=f"{self.config.sit_limit_minutes} 分钟")
        c.itemconfigure(self._step_snooze[1], text=f"{self.config.snooze_minutes} 分钟")
        c.itemconfigure(self._step_away[1], text=f"{self.config.away_reset_seconds} 秒")

        for mins, pb in self._stand_pills.items():
            is_sel = mins == self.config.stand_countdown_minutes
            self._style_button(
                pb,
                PALETTE["jade_soft"] if is_sel else PALETTE["bg_surface_alt"],
                PALETTE["jade_soft"] if is_sel else PALETTE["bg_elevated"],
                PALETTE["jade"] if is_sel else PALETTE["border"],
                PALETTE["jade"] if is_sel else PALETTE["border_light"],
                PALETTE["jade_text"] if is_sel else PALETTE["text_secondary"],
            )

        for key, _tid, _sid, _div, track, thumb in self._pref_rows:
            is_on = self._get_pref_value(key)
            c.itemconfigure(
                track,
                fill=PALETTE["jade"] if is_on else "#2A303E",
                outline="#34D399" if is_on else "#3A4254",
            )
            c.itemconfigure(thumb, fill="#FFFFFF" if is_on else "#BCC4D6")

    def _auto_save(self) -> None:
        w, h = self.get_current_window_size()
        self.config.window_width = w
        self.config.window_height = h
        self.config.sanitize()
        self.on_save_config(self.config, self._autostart_enabled)
        self._show_toast("已自动保存 ✓", PALETTE["jade_text"], 1800)

    def _show_toast(self, text: str, color: str, duration_ms: int = 2500) -> None:
        # 防止较长提示文字与左侧「计时规则 / 检测与偏好」标签页按钮重叠
        max_chars = max(12, int((self._w * 0.56 - 260) / 12))
        clipped = text if len(text) <= max_chars else (text[: max_chars - 1] + "…")
        self._toast_text = clipped
        self._toast_color = color
        self.canvas.itemconfigure(self._id_toast, text=clipped, fill=color)
        if self._toast_job:
            try:
                self.root.after_cancel(self._toast_job)
            except Exception:
                pass
        self._toast_job = self.root.after(
            duration_ms, lambda: self.canvas.itemconfigure(self._id_toast, text="")
        )

    # =========================================================================
    # 对外 API（与 main.py 完全兼容）
    # =========================================================================
    def get_current_window_size(self) -> tuple[int, int]:
        try:
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            if w >= 780 and h >= 560:
                return int(w), int(h)
        except Exception:
            pass
        return self.config.window_width, self.config.window_height

    def sync_autostart_checkbox(self, enabled: bool) -> None:
        self._autostart_enabled = bool(enabled)
        self._sync_controls_visual()
        self._layout(self._w, self._h, allow_dial_redraw=False)

    def update_log_usage(self, used_bytes: int, max_mb: int, max_days: int) -> None:
        txt = f"运行日志占用 {format_bytes(used_bytes)} / {max_mb} MB · 保留 {max_days} 天（自动定时清理）"
        if txt != self._log_usage_text:
            self._log_usage_text = txt
            self.canvas.itemconfigure(self._id_log_info, text=txt)

    def show_update_banner(self, release: ReleaseInfo) -> None:
        size_hint = f" ({format_bytes(release.asset_size)})" if release.asset_size > 0 else ""
        self._banner_msg = (
            f"✦ 发现新版本 {release.tag_name}{size_hint}（当前 v{APP_VERSION}），可下载并校验安装"
        )
        self._banner_btn_text = "一键下载安装"
        self.canvas.itemconfigure(self._id_banner_txt, text=self._banner_msg)
        self.canvas.itemconfigure(self._btn_upd_install.text_id, text=self._banner_btn_text)
        if not self._banner_visible:
            self._banner_visible = True
            self._set_items_state(self._banner_ids, "normal")
            self._layout(self._w, self._h, allow_dial_redraw=True)

    def set_update_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = min(100, int(downloaded * 100 / total))
            msg = f"✦ 正在下载更新包 ... {pct}% ({format_bytes(downloaded)} / {format_bytes(total)})"
        else:
            msg = f"✦ 正在下载更新包 ... {format_bytes(downloaded)}"
        self.canvas.itemconfigure(self._id_banner_txt, text=msg)
        self.canvas.itemconfigure(self._btn_upd_install.text_id, text="下载中...")

    def set_update_banner_message(self, msg: str, btn_text: str = "一键下载安装") -> None:
        self.canvas.itemconfigure(self._id_banner_txt, text=msg)
        self.canvas.itemconfigure(self._btn_upd_install.text_id, text=btn_text)

    def hide_update_banner(self) -> None:
        if self._banner_visible:
            self._banner_visible = False
            self._set_items_state(self._banner_ids, "hidden")
            self._layout(self._w, self._h, allow_dial_redraw=True)

    def show_update_toast(self, text: str, is_error: bool = False) -> None:
        self._show_toast(text, PALETTE["rose_text"] if is_error else PALETTE["sky_text"], 3500)

    def show(self) -> None:
        if IS_MACOS:
            activate_macos_app()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        apply_dark_titlebar(self.root)
        if self._icon_path and self._icon_path.exists():
            apply_window_icons(self.root, self._icon_path)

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
        c = self.canvas

        # 1. 状态胶囊与语义色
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

        status_changed = p_txt != self._status_text
        self._status_text, self._status_fg, self._status_bg, self._status_bd = p_txt, p_fg, p_bg, p_bd
        c.itemconfigure(self._id_status_bg, fill=p_bg, outline=p_bd)
        c.itemconfigure(self._id_status_txt, text=p_txt, fill=p_fg)
        if status_changed:
            self._layout(self._w, self._h, allow_dial_redraw=False)

        # 2. 表盘增量重绘
        ratio = min(1.0, view.sitting_seconds / max(1.0, view.sit_limit_seconds))
        if ratio >= 0.85 and view.mode == TrackerMode.MONITORING:
            accent = PALETTE["rose"]
        self._render_dial_if_needed(ratio, accent)

        c.itemconfigure(self._id_dial_time, text=format_mmss(view.sitting_seconds))
        c.itemconfigure(self._id_dial_limit, text=f"/ {format_mmss(view.sit_limit_seconds)}")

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

        c.itemconfigure(self._id_dial_sub, text=sub_txt, fill=accent)
        c.itemconfigure(self._id_rem_badge, text=top_txt, fill=accent)

        # 3. 双色比例条与说明文字
        self._last_input_sec = view.session_input_seconds
        self._last_video_sec = view.session_video_seconds
        pad = 24
        body_w = max(400, self._w - 2 * pad)
        if self._focus_timer_mode:
            ctrl_w = min(640.0, body_w - 44)
            bx1 = (self._w - ctrl_w) / 2.0
            bx2 = bx1 + ctrl_w
            bar_y = (self._h - 20) - 16 - 38 - 50
        else:
            left_w = max(310, int(body_w * 0.44))
            bx1 = pad + 22
            bx2 = pad + left_w - 22
            bar_y = (self._h - 20) - 18 - 36 - 10 - 42 - 55
        self._layout_ratio_bar(bx1, bar_y, bx2)

        c.itemconfigure(
            self._id_breakdown,
            text=(
                f"操控电脑 {format_duration_zh(view.session_input_seconds)}"
                f"   ·   观看视频 {format_duration_zh(view.session_video_seconds)}"
            ),
        )
        if view.away_seconds > 0 and view.sitting_seconds > 0:
            left_reset = max(0.0, view.away_reset_seconds - view.away_seconds)
            c.itemconfigure(
                self._id_away,
                text=f"继续离开 {format_mmss(left_reset)} 后自动清零本次计时",
                fill=PALETTE["jade_text"],
            )
        else:
            c.itemconfigure(
                self._id_away,
                text=f"离开电脑超过 {format_duration_zh(view.away_reset_seconds)} 将自动视为已休息并清零计时",
                fill=PALETTE["text_muted"],
            )

        # 4. 暂停按钮文案
        pause_lbl = "恢复监控" if view.mode == TrackerMode.PAUSED else "暂停监控"
        if pause_lbl != self._pause_label:
            self._pause_label = pause_lbl
            c.itemconfigure(self._btn_pause.text_id, text=pause_lbl)

        # 5. 今日统计
        new_stats = [
            format_duration_zh(stats.total_active_seconds),
            format_duration_zh(stats.input_seconds),
            format_duration_zh(stats.video_seconds),
            f"{stats.completed_breaks} 次",
        ]
        for idx, txt in enumerate(new_stats):
            if txt != self._stat_vals[idx]:
                self._stat_vals[idx] = txt
                c.itemconfigure(self._stat_tiles[idx][2], text=txt)
        c.itemconfigure(
            self._id_break_total,
            text=f"今日已站立休息 {format_duration_zh(stats.total_break_seconds)}",
        )
