"""松间夜营 · 单画布高帧率主控面板。

视觉：Pinewood Nights —— 深夜松林、暖橙篝火、奶油纸白与苔藓绿。
沉浸模式由 Blender 建模渲染的「松间篝火」循环动图作为全窗口背景，
半透明毛玻璃卡片、细金边与暖光舞台叠于其上；普通模式使用同场景暮色静帧。

架构仍保持单 Canvas（单 HWND），拖动缩放只重排坐标；背景动图由独立定时器按 12fps 刷新。
"""

from __future__ import annotations

import math
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import font as tkfont
from typing import Callable

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from ambient import (
    DUSK_PATH,
    POSTER_PATH,
    CampfireAnimation,
    ambient_asset,
    load_still,
    render_fallback_backdrop,
)
from config import APP_TITLE, AppConfig, DailyStats, is_autostart_enabled
from logger import format_bytes
from tracker import ActivityKind, TrackerMode, TrackerViewState, format_duration_zh, format_mmss
from ui_kit import (
    FONT_DISPLAY,
    FONT_LATIN,
    FONT_MONO,
    FONT_ZH,
    PALETTE,
    _rounded_rect_points,
    apply_dark_titlebar,
    apply_window_icons,
    photo_image_fast,
    render_app_emblem,
    render_chronograph_dial_image,
    render_frosted_panel,
    render_line_icon,
    render_scene_shade,
    render_text_layer,
    trim_process_memory,
)
from updater import ReleaseInfo
from version import APP_VERSION
from win_monitor import MonitorRect, get_monitors

# =============================================================================
# 按钮皮肤（圆润药丸 + 轻厚底 + 顶部高光，颜色来自夜营色板）
# =============================================================================
BTN_PRIMARY = dict(
    bg="#EE9B5C", hover_bg="#FFB374", border="#FFD4A5", hover_border="#FFE7CA",
    fg="#24140A", hover_fg="#1B0E07",
)
BTN_PREVIEW = dict(
    bg="#2B2118", hover_bg="#3B2C1F", border="#6D5137", hover_border="#A97C52",
    fg="#F8CFA1", hover_fg="#FFE7C8",
)
BTN_GHOST = dict(
    bg="#15231D", hover_bg="#203328", border="#30453A", hover_border="#516D5B",
    fg="#E3D9C5", hover_fg="#FFF4E0",
)
BTN_QUIET = dict(
    bg="#101B16", hover_bg="#1B2B23", border="#273A30", hover_border="#3E5748",
    fg="#C8C0AD", hover_fg="#F6EBD8",
)
BTN_ROSE = dict(
    bg="#2D1C17", hover_bg="#3F2720", border="#5D3229", hover_border="#9C5444",
    fg="#F4B5A3", hover_fg="#FFD8CC",
)
BTN_IMMERSIVE_IDLE = dict(
    bg="#2B2118", hover_bg="#3C2D1F", border="#785838", hover_border="#BC8857",
    fg="#FFD2A3", hover_fg="#FFE9D2",
)
BTN_IMMERSIVE_ACTIVE = dict(
    bg="#F0A05C", hover_bg="#FFB675", border="#FFD9B0", hover_border="#FFECD5",
    fg="#24140A", hover_fg="#1B0E07",
)
BTN_READING_IDLE = dict(
    bg="#1A2A22", hover_bg="#24392E", border="#496856", hover_border="#7DA68C",
    fg="#D7E7D3", hover_fg="#F4FAEA",
)
BTN_READING_ACTIVE = dict(
    bg="#B8CFA1", hover_bg="#CBE0B4", border="#E7EFCD", hover_border="#F5F9E6",
    fg="#1C2A1D", hover_fg="#132015",
)
BTN_TAB_ACTIVE = dict(
    bg="#2B2118", hover_bg="#382B1E", border="#8B6542", hover_border="#AC8054",
    fg="#FFD3A5", hover_fg="#FFE9D2",
)
BTN_TAB_IDLE = dict(
    bg="#13211B", hover_bg="#1C2E25", border="#283B31", hover_border="#3D5648",
    fg="#B7B09F", hover_fg="#F2E6D2",
)
BTN_PILL_SEL = dict(
    bg="#3A2A1A", hover_bg="#4A3622", border="#B57B4A", hover_border="#D49A63",
    fg="#FFD6A7", hover_fg="#FFE9CD",
)
BTN_PILL_IDLE = dict(
    bg="#14221C", hover_bg="#1D3027", border="#2D4136", hover_border="#496354",
    fg="#BFB8A6", hover_fg="#F3E8D6",
)
BTN_STEP = dict(
    bg="#17271F", hover_bg="#233B2E", border="#334D40", hover_border="#557461",
    fg="#F5EAD8", hover_fg="#FFFFFF",
)

# 毛玻璃卡片的三档透明度：普通 / 沉浸 / 专注（专注时让火光更自由地穿透）
PANEL_STYLES: dict[str, dict] = {
    "normal": dict(alpha=238, top_glow=15, bottom_dim=24, border=(246, 216, 178, 52)),
    "immersive": dict(alpha=186, top_glow=22, bottom_dim=32, border=(255, 222, 180, 76)),
    "focus": dict(alpha=160, top_glow=24, bottom_dim=34, border=(255, 224, 184, 92)),
}

_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _blend_hex(hex_a: str, hex_b: str, t: float) -> str:
    a = hex_a.lstrip("#")
    b = hex_b.lstrip("#")
    ra, ga, ba = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
    rb, gb, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
    r = int(round(ra + (rb - ra) * t))
    g = int(round(ga + (gb - ga) * t))
    bl = int(round(ba + (bb - ba) * t))
    return f"#{r:02x}{g:02x}{bl:02x}"


def _derive_button_colors(bg_hex: str, hover_bg_hex: str | None = None) -> tuple[str, str, str]:
    shadow = _blend_hex(bg_hex, "#030706", 0.64)
    shine = _blend_hex(bg_hex, "#FFF5E4", 0.24)
    hover_shine = _blend_hex(hover_bg_hex or bg_hex, "#FFF5E4", 0.28)
    return shadow, shine, hover_shine


def _format_compact(seconds: float) -> str:
    """今日手记里的紧凑时长：3h 12m / 42m / 18s，留出编辑式的数字呼吸感。"""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    if mins > 0:
        return f"{mins}m"
    return f"{secs}s"


def _today_cn() -> str:
    today = date.today()
    return f"{today.month}月{today.day}日 · {_WEEKDAYS[today.weekday()]}"


def _immersive_dial_size(width: int, height: int) -> int:
    """沉浸全屏表盘尺寸：随屏幕等比放大，8 的倍数便于清晰渲染。"""
    side = min(width * 0.52, height * 0.62)
    return max(200, min(760, int(side // 8 * 8)))


def _pick_monitor_rect(
    x: int,
    y: int,
    width: int,
    height: int,
    monitors: list[MonitorRect],
) -> tuple[int, int, int, int]:
    """选出与主窗口重叠面积最大的显示器，用于沉浸全屏铺满当前屏幕。"""
    if not monitors:
        return 0, 0, max(1, width), max(1, height)
    best = monitors[0]
    best_area = -1
    for mon in monitors:
        ix1 = max(x, mon.left)
        iy1 = max(y, mon.top)
        ix2 = min(x + width, mon.left + mon.width)
        iy2 = min(y + height, mon.top + mon.height)
        area = max(0, ix2 - ix1) * max(0, iy2 - iy1)
        if area > best_area:
            best_area = area
            best = mon
    return best.left, best.top, best.width, best.height


def _render_dial_halo(size: int, alpha: int = 158) -> Image.Image:
    """计时圆圈背后的深色柔边圆盘，让数字与刻度在明亮火焰上依然清晰。"""
    low = max(64, int(size) // 4)
    img = Image.new("RGBA", (low, low), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse(
        (low * 0.045, low * 0.045, low * 0.955, low * 0.955), fill=(6, 12, 10, alpha)
    )
    img = img.filter(ImageFilter.GaussianBlur(radius=max(2.0, low * 0.028)))
    return img.resize((int(size), int(size)), Image.Resampling.BILINEAR)


def _dial_font_sizes(dial_size: int) -> tuple[int, int, int]:
    """表盘内三行文字的磅值：字号留出呼吸空间，确保数字、目标和状态互不重叠。"""
    time_size = max(22, int(round(dial_size * 0.150)))
    limit_size = max(9, int(round(dial_size * 0.036)))
    sub_size = max(8, int(round(dial_size * 0.034)))
    return time_size, limit_size, sub_size


class _HitItem:
    """单画布圆润胶囊按钮：厚底投影 + 主面 + 高光棱线 + 可选线性图标。"""

    __slots__ = (
        "tag", "shadow_id", "poly_id", "shine_id", "icon_id", "text_id",
        "text", "icon", "on_click", "bg", "hover_bg", "border", "hover_border",
        "fg", "hover_fg", "shadow_color", "shine_color", "hover_shine_color",
        "hovered", "pressed", "box", "radius", "font_family", "font_size", "bold",
        "icon_size", "icon_gap", "compact",
    )

    def __init__(
        self,
        tag: str,
        shadow_id: int,
        poly_id: int,
        shine_id: int,
        icon_id: int | None,
        text_id: int | None,
        text: str,
        icon: str | None,
        on_click: Callable[[], None],
        bg: str,
        hover_bg: str,
        border: str,
        hover_border: str,
        fg: str,
        hover_fg: str,
        font_family: str,
        font_size: int,
        bold: bool,
        icon_size: int,
        icon_gap: int,
        radius: float = 10.0,
    ) -> None:
        self.tag = tag
        self.shadow_id = shadow_id
        self.poly_id = poly_id
        self.shine_id = shine_id
        self.icon_id = icon_id
        self.text_id = text_id
        self.text = text
        self.icon = icon
        self.on_click = on_click
        self.bg = bg
        self.hover_bg = hover_bg
        self.border = border
        self.hover_border = hover_border
        self.fg = fg
        self.hover_fg = hover_fg
        self.shadow_color, self.shine_color, self.hover_shine_color = _derive_button_colors(bg, hover_bg)
        self.hovered = False
        self.pressed = False
        self.box: tuple[float, float, float, float] = (0.0, 0.0, 40.0, 24.0)
        self.radius = radius
        self.font_family = font_family
        self.font_size = font_size
        self.bold = bold
        self.icon_size = icon_size
        self.icon_gap = icon_gap
        self.compact = False

    def all_ids(self) -> list[int]:
        ids = [self.shadow_id, self.poly_id, self.shine_id]
        if self.icon_id is not None:
            ids.append(self.icon_id)
        if self.text_id is not None:
            ids.append(self.text_id)
        return ids


class DashboardWindow:
    """松间夜营主面板：Blender 篝火沉浸背景 + 毛玻璃仪表盘 + 即时生效设置。"""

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
        self._windowed_size = (win_w, win_h)
        self._windowed_geometry = f"{win_w}x{win_h}+{x}+{y}"
        self.root.geometry(self._windowed_geometry)

        # ---- 状态数据 ----
        self._w = win_w
        self._h = win_h
        self._tab = "timing"
        self._focus_timer_mode = False
        self._banner_visible = False
        self._banner_msg = ""
        self._banner_btn_text = "一键下载安装"
        self._toast_text = ""
        self._toast_color = PALETTE["jade_text"]
        self._log_usage_text = (
            f"运行日志上限 {config.max_log_total_mb} MB · 保留 {config.max_log_days} 天（自动清理）"
        )
        self._autostart_enabled = is_autostart_enabled()
        self._immersive = bool(getattr(config, "immersive_mode", False))
        if self._immersive and not ambient_asset(POSTER_PATH).is_file() and not ambient_asset(DUSK_PATH).is_file():
            # 资产缺失时也能演示舞台与毛玻璃；正式包会带上 Blender 资产
            self._immersive = False

        # ---- 实时数据缓存 ----
        self._status_text = "准备就绪"
        self._status_fg = PALETTE["jade_text"]
        self._status_bg = "#172C22"
        self._status_bd = PALETTE["jade"]
        self._status_dot = PALETTE["jade_bright"]
        self._rem_text = f"距提醒 {config.sit_limit_minutes:02d}:00"
        self._rem_color = PALETTE["amber_text"]
        self._time_text = "00:00"
        self._limit_text = f"/ {config.sit_limit_minutes:02d}:00"
        self._sub_text = "实时累计中"
        self._sub_color = PALETTE["jade_text"]
        self._breakdown_text = "操控电脑 0 秒   ·   观看视频 0 秒"
        self._away_text = f"离开电脑超过 {format_duration_zh(config.away_reset_seconds)} 自动清零计时"
        self._pause_label = "暂停监控"
        self._stat_vals = ["0s", "0s", "0s", "0 次"]
        self._break_total_text = "今日已站立 0 分钟"
        self._last_ratio = 0.0
        self._last_accent = PALETTE["amber"]
        self._last_input_sec = 0.0
        self._last_video_sec = 0.0
        self._last_reading_sec = 0.0
        self._last_sit_limit = float(config.sit_limit_minutes * 60)
        self._last_standing_warning = False
        self._view_reading = bool(getattr(config, "reading_mode", False))
        self._last_view: TrackerViewState | None = None
        self._last_stats: DailyStats | None = None
        self._toast_avail = 220.0
        self._today_text = _today_cn()

        # ---- 图像缓存 ----
        self._icon_cache: dict[tuple[str, int, str, float], ImageTk.PhotoImage] = {}
        self._font_cache: dict[tuple[str, int, bool], tkfont.Font] = {}
        self._width_cache: dict[tuple[str, int, bool, str], int] = {}
        self._panel_cache: dict[tuple[int, int, int, str], ImageTk.PhotoImage] = {}
        self._placeholder = ImageTk.PhotoImage(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
        self._emblem_img = render_app_emblem(40)
        self._bg_photo: ImageTk.PhotoImage | None = None
        self._shade_photo: ImageTk.PhotoImage | None = None
        self._still_cache: dict[tuple[str, int, int], ImageTk.PhotoImage] = {}
        self._dial_img = self._placeholder
        self.dial_size = 304
        self._dial_cache_key: tuple | None = None
        self._dial_text_cache: tuple[int, tuple[float, float, float]] | None = None
        self._dial_time_text = self._time_text
        self._dial_limit_text = f"/ {format_mmss(config.sit_limit_minutes * 60)}"
        self._dial_sub_text = self._sub_text
        self._dial_sub_color = self._sub_color
        self._immersive_text_raster_ok = False
        self._tk_dpi = max(72.0, float(self.root.winfo_fpixels("1i")))
        self._dial_resize_job: str | None = None
        self._bg_resize_job: str | None = None
        self._toast_job: str | None = None
        self._hits: dict[str, _HitItem] = {}
        self._metrics: dict = {}
        self._dial_area: tuple[float, float, float, float] = (0.0, 0.0, 200.0, 200.0)
        self._ratio_geom: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._legend_geom: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._stage_h = 0
        self._bg_ready = False

        # ---- 动画播放状态 ----
        self._anim: CampfireAnimation | None = None
        self._anim_job: str | None = None
        self._anim_index = 0
        self._anim_active = False
        self._anim_fps = 12
        self._anim_photo: ImageTk.PhotoImage | None = None
        self._anim_photo_size: tuple[int, int] = (0, 0)
        self._window_focused = True
        self._window_visible = not bool(getattr(self.root, "_window_withdrawn", False))
        self._immersive_window_applied = False
        self._immersive_halo_base: tuple[int, Image.Image] | None = None
        self._immersive_item_states: dict[int, str] = {}
        self._pending_immersive_rect: tuple[int, int, int, int] | None = None
        self._immersive_rect: tuple[int, int, int, int] | None = None
        self._immersion_transitioning = False

        # ---- 唯一 Canvas ----
        self.canvas = tk.Canvas(
            self.root,
            bg=PALETTE["bg_app"],
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self._create_scene_items()
        pending_rect: tuple[int, int, int, int] | None = None
        if self._immersive:
            pending_rect = self._prepare_immersive_window(win_w, win_h, x, y, self._windowed_geometry)
            self._pending_immersive_rect = pending_rect
            self._w, self._h = pending_rect[2], pending_rect[3]
            self._style_button(self._btn_immersion, **BTN_IMMERSIVE_ACTIVE, icon="flame")
        self._sync_tab_visuals()
        self._sync_reading_visuals()
        self._sync_controls_visual()
        self._apply_stage_content()
        if pending_rect is None:
            self._layout(self._w, self._h, allow_dial_redraw=True)

        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<FocusIn>", self._on_window_focus_in)
        self.root.bind("<FocusOut>", self._on_window_focus_out)
        if pending_rect is None:
            apply_dark_titlebar(self.root)
        if self._icon_path and self._icon_path.exists():
            apply_window_icons(self.root, self._icon_path)

        # 启动即沉浸：屏幕外直接备好全屏首帧，一次性提交并切全屏，避免先露出窗口模式
        if pending_rect is not None:
            mw, mh = pending_rect[2], pending_rect[3]
            assets = self._build_immersive_assets(mw, mh)
            self._commit_immersive_assets(assets, mw, mh)
            self._activate_immersive_window(pending_rect)
            self._pending_immersive_rect = None
        else:
            self._refresh_scene_chrome(force=True)

    # =========================================================================
    # 基础绘制工具
    # =========================================================================
    def _font(self, family: str, size: int, bold: bool = False) -> tkfont.Font:
        key = (family, int(size), bool(bold))
        font = self._font_cache.get(key)
        if font is None:
            font = tkfont.Font(family=family, size=int(size), weight="bold" if bold else "normal")
            self._font_cache[key] = font
        return font

    def _text_width(self, family: str, size: int, bold: bool, text: str) -> int:
        key = (family, int(size), bool(bold), text)
        cached = self._width_cache.get(key)
        if cached is None:
            cached = self._font(family, size, bold).measure(text)
            if len(self._width_cache) > 500:
                self._width_cache.clear()
            self._width_cache[key] = cached
        return int(cached)

    def _icon_photo(self, name: str, size: int, color: str, stroke: float = 1.7) -> ImageTk.PhotoImage:
        key = (name, int(size), color, float(stroke))
        photo = self._icon_cache.get(key)
        if photo is None:
            photo = ImageTk.PhotoImage(render_line_icon(name, int(size), color, stroke))
            self._icon_cache[key] = photo
        return photo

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
        *,
        bg: str,
        hover_bg: str,
        border: str,
        hover_border: str,
        fg: str,
        hover_fg: str,
        icon: str | None = None,
        icon_size: int = 13,
        icon_gap: int = 6,
        font_family: str = FONT_ZH,
        font_size: int = 9,
        bold: bool = False,
        radius: float = 10.0,
    ) -> _HitItem:
        c = self.canvas
        shadow_col, shine_col, _ = _derive_button_colors(bg, hover_bg)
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
            outline=border,
            width=1 if border else 0,
            tags=(tag,),
        )
        shine = c.create_line(8, 1, 32, 1, fill=shine_col, width=1, tags=(tag,))
        icon_id: int | None = None
        if icon:
            icon_id = c.create_image(
                0, 0, image=self._icon_photo(icon, icon_size, fg), tags=(tag,)
            )
        text_id = c.create_text(
            0,
            0,
            text=text,
            fill=fg,
            font=(font_family, font_size, "bold" if bold else "normal"),
            tags=(tag,),
        )
        item = _HitItem(
            tag=tag,
            shadow_id=shadow,
            poly_id=poly,
            shine_id=shine,
            icon_id=icon_id,
            text_id=text_id,
            text=text,
            icon=icon,
            on_click=on_click,
            bg=bg,
            hover_bg=hover_bg,
            border=border,
            hover_border=hover_border,
            fg=fg,
            hover_fg=hover_fg,
            font_family=font_family,
            font_size=font_size,
            bold=bold,
            icon_size=icon_size,
            icon_gap=icon_gap,
            radius=radius,
        )
        self._hits[tag] = item

        c.tag_bind(tag, "<Enter>", lambda _e, t=tag: self._on_hit_enter(t))
        c.tag_bind(tag, "<Leave>", lambda _e, t=tag: self._on_hit_leave(t))
        c.tag_bind(tag, "<ButtonPress-1>", lambda _e, t=tag: self._on_hit_press(t))
        c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, t=tag: self._on_hit_release(t))
        return item

    # =========================================================================
    # 场景图初始化
    # =========================================================================
    def _create_scene_items(self) -> None:
        c = self.canvas
        ph = self._placeholder

        # ---- 0. 背景与氛围蒙版（永远在最底层）----
        self._id_bg = c.create_image(0, 0, anchor="nw", image=ph)
        self._id_shade = c.create_image(0, 0, anchor="nw", image=ph)

        # ---- 1. 顶部栏 ----
        self._id_emblem = c.create_image(0, 0, image=self._emblem_img)
        self._id_title = c.create_text(
            0, 0, anchor="w", text="久坐提醒助手", fill=PALETTE["text_primary"],
            font=(FONT_DISPLAY, 21, "bold"),
        )
        self._id_subtitle = c.create_text(
            0, 0, anchor="w", text=f"PINEWOOD NIGHTS  ·  山野夜营  ·  v{APP_VERSION}",
            fill=PALETTE["text_muted"], font=(FONT_ZH, 8, "normal"),
        )

        # 状态胶囊（自绘光点 + 文字）
        self._id_status_bg = self._make_poly(self._status_bg, self._status_bd)
        self._id_status_halo = c.create_oval(0, 0, 1, 1, fill=self._status_bg, outline="")
        self._id_status_dot = c.create_oval(0, 0, 1, 1, fill=self._status_dot, outline="")
        self._id_status_txt = c.create_text(
            0, 0, anchor="w", text=self._status_text, fill=self._status_fg,
            font=(FONT_ZH, 9, "bold"),
        )

        # 右上角工具按钮
        self._btn_check = self._make_button(
            "hdr_check", "检查更新", self.on_check_update,
            icon="refresh", icon_size=12, **BTN_QUIET,
        )
        self._btn_logs = self._make_button(
            "hdr_logs", "运行日志", self.on_open_logs,
            icon="file", icon_size=12, **BTN_QUIET,
        )
        self._btn_tray = self._make_button(
            "hdr_tray", "最小化托盘", self.on_minimize_to_tray,
            icon="tray", icon_size=12, **BTN_QUIET,
        )
        self._btn_quit = self._make_button(
            "hdr_quit", "退出", self.on_quit,
            icon="power", icon_size=12, **BTN_ROSE,
        )
        self._btn_immersion = self._make_button(
            "hdr_immersion", "沉浸模式", self._toggle_immersion,
            icon="flame", icon_size=15, icon_gap=6, font_size=10, bold=True,
            radius=17, **BTN_IMMERSIVE_IDLE,
        )
        self._btn_reading = self._make_button(
            "hdr_reading", "读书模式", self._toggle_reading_mode,
            icon="book", icon_size=15, icon_gap=6, font_size=10, bold=True,
            radius=17, **BTN_READING_IDLE,
        )
        self._utility_buttons = [self._btn_check, self._btn_logs, self._btn_tray, self._btn_quit]

        # ---- 2. 可折叠更新横幅 ----
        self._id_banner_bg = self._make_poly("#182820", "#5D7D69")
        self._id_banner_txt = c.create_text(
            0, 0, anchor="w", text="", fill="#D8EBDD", font=(FONT_ZH, 9, "bold")
        )
        self._btn_upd_install = self._make_button(
            "upd_install", "一键下载安装", self.on_install_update,
            font_size=9, bold=True, radius=9, **BTN_PRIMARY,
        )
        self._btn_upd_page = self._make_button(
            "upd_page", "发布页", self.on_open_release_page,
            bg="#20342A", hover_bg="#2A4537", border="#3F5E4B", hover_border="#6B9078",
            fg="#C9E4D2", hover_fg="#EDF8F0", font_size=9, radius=9,
        )
        self._btn_upd_close = self._make_button(
            "upd_close", "×", self.hide_update_banner,
            bg="#20342A", hover_bg="#2A4537", border="#3F5E4B", hover_border="#6B9078",
            fg="#C9E4D2", hover_fg="#EDF8F0", font_size=11, bold=True, radius=9,
        )
        self._banner_ids = [
            self._id_banner_bg,
            self._id_banner_txt,
            *self._btn_upd_install.all_ids(),
            *self._btn_upd_page.all_ids(),
            *self._btn_upd_close.all_ids(),
        ]
        self._set_items_state(self._banner_ids, "hidden")

        # ---- 3. 主卡片容器（毛玻璃图像）----
        self._id_left_card = c.create_image(0, 0, anchor="nw", image=ph)
        self._id_stats_card = c.create_image(0, 0, anchor="nw", image=ph)
        self._id_cfg_card = c.create_image(0, 0, anchor="nw", image=ph)

        # ---- 4. 左栏：本次连续久坐 ----
        self._id_left_overline = c.create_text(
            0, 0, anchor="w", text="NOW  ·  此刻", fill=PALETTE["gold"],
            font=(FONT_LATIN, 8, "normal"),
        )
        self._id_left_title = c.create_text(
            0, 0, anchor="w", text="本次连续久坐", fill=PALETTE["text_primary"],
            font=(FONT_DISPLAY, 17, "bold"),
        )
        self._id_rem_badge = c.create_text(
            0, 0, anchor="e", text=self._rem_text, fill=self._rem_color,
            font=(FONT_DISPLAY, 11, "bold"),
        )
        self._btn_zoom_timer = self._make_button(
            "act_zoom", "放大计时", self._toggle_focus_timer,
            icon="maximize", icon_size=11, icon_gap=5, font_size=8, radius=13, **BTN_QUIET,
        )

        self._id_dial_img = c.create_image(0, 0, image=ph, tags=("dial_hit",))
        self._id_dial_time_shadow = c.create_text(
            0, 0, text=self._time_text, fill="#040806",
            font=(FONT_DISPLAY, 48, "bold"), tags=("dial_hit",),
        )
        self._id_dial_time = c.create_text(
            0, 0, text=self._time_text, fill=PALETTE["text_primary"],
            font=(FONT_DISPLAY, 48, "bold"), tags=("dial_hit",),
        )
        self._id_dial_limit = c.create_text(
            0, 0, text=self._limit_text, fill=PALETTE["text_muted"],
            font=(FONT_DISPLAY, 12, "normal"), tags=("dial_hit",),
        )
        self._id_dial_sub = c.create_text(
            0, 0, text=self._sub_text, fill=self._sub_color,
            font=(FONT_ZH, 9, "bold"), tags=("dial_hit",),
        )
        c.tag_bind("dial_hit", "<Double-Button-1>", lambda _e: self._toggle_focus_timer())
        c.tag_bind(
            "dial_hit", "<Enter>",
            lambda _e: None if self._immersive else c.configure(cursor="hand2"),
        )
        c.tag_bind("dial_hit", "<Leave>", lambda _e: None if self._immersive else c.configure(cursor=""))

        # 操控/观看构成：细条 + 两侧图例 + 离开提示
        self._id_ratio_bg = self._make_poly("#24382E", "")
        self._id_ratio_in = self._make_poly("#93C9AB", "")
        self._id_ratio_vid = self._make_poly("#E9B574", "")
        self._id_leg_in_dot = c.create_oval(0, 0, 1, 1, fill="#93C9AB", outline="")
        self._id_leg_in = c.create_text(
            0, 0, anchor="w", text="操控电脑 0 秒", fill="#B9DCC6", font=(FONT_ZH, 8)
        )
        self._id_leg_vid = c.create_text(
            0, 0, anchor="e", text="观看视频 0 秒", fill="#F2C58F", font=(FONT_ZH, 8)
        )
        self._id_leg_vid_dot = c.create_oval(0, 0, 1, 1, fill="#E9B574", outline="")
        self._id_away = c.create_text(
            0, 0, text=self._away_text, fill=PALETTE["text_muted"],
            font=(FONT_ZH, 8),
        )

        self._btn_stand = self._make_button(
            "act_stand", "起身站一会儿", self.on_stand_now,
            icon="arrow_up", icon_size=15, icon_gap=7, font_size=11, bold=True,
            radius=14, **BTN_PRIMARY,
        )
        self._btn_preview = self._make_button(
            "act_preview", "预览大屏提醒", self.on_test_alert,
            icon="sparkles", icon_size=13, icon_gap=6, font_size=10, bold=True,
            radius=14, **BTN_PREVIEW,
        )
        self._btn_pause = self._make_button(
            "act_pause", "暂停监控", self.on_toggle_pause,
            icon="pause", icon_size=12, icon_gap=6, font_size=9, radius=11, **BTN_GHOST,
        )
        self._btn_reset = self._make_button(
            "act_reset", "重置计时", self.on_reset,
            icon="reset", icon_size=12, icon_gap=6, font_size=9, radius=11, **BTN_GHOST,
        )

        # ---- 5. 右上：今日林间手记 ----
        self._id_stats_overline = c.create_text(
            0, 0, anchor="w", text=f"TODAY  ·  {self._today_text}", fill=PALETTE["gold"],
            font=(FONT_ZH, 9, "normal"),
        )
        self._id_stats_title = c.create_text(
            0, 0, anchor="w", text="今日林间手记", fill=PALETTE["text_primary"],
            font=(FONT_DISPLAY, 16, "bold"),
        )
        self._id_break_total = c.create_text(
            0, 0, anchor="e", text=self._break_total_text, fill=PALETTE["jade_text"],
            font=(FONT_ZH, 10),
        )

        self._stat_defs = [
            ("今日活跃", PALETTE["text_primary"], "#E9BE82"),
            ("操控电脑", "#D5E9DB", "#93C9AB"),
            ("观看视频", "#F6D2A8", "#E9B574"),
            ("站立次数", "#F3D8C8", "#E19A82"),
        ]
        self._stat_tiles: list[tuple[int, int, int, int]] = []
        self._stat_divs: list[int] = []
        for idx, (label, vcol, scol) in enumerate(self._stat_defs):
            tick = c.create_oval(0, 0, 1, 1, fill=scol, outline="")
            val_id = c.create_text(0, 0, anchor="w", text=self._stat_vals[idx], fill=vcol, font=(FONT_DISPLAY, 22, "bold"))
            lbl_id = c.create_text(0, 0, anchor="w", text=label, fill=PALETTE["text_muted"], font=(FONT_ZH, 10))
            div = c.create_line(0, 0, 1, 0, fill="#293B31") if idx > 0 else -1
            self._stat_tiles.append((tick, val_id, lbl_id, div))
            if div != -1:
                self._stat_divs.append(div)

        # ---- 6. 右下：节律与感知 ----
        self._btn_tab_timing = self._make_button(
            "tab_timing", "计时规则", lambda: self._switch_tab("timing"),
            icon="sliders", icon_size=13, icon_gap=6, font_size=11, bold=True, radius=12,
            **BTN_TAB_ACTIVE,
        )
        self._btn_tab_prefs = self._make_button(
            "tab_prefs", "检测与偏好", lambda: self._switch_tab("prefs"),
            icon="leaf", icon_size=13, icon_gap=6, font_size=11, bold=True, radius=12,
            **BTN_TAB_IDLE,
        )
        self._id_toast = c.create_text(
            0, 0, anchor="e", text="更改自动保存", fill=PALETTE["text_muted"],
            font=(FONT_ZH, 10, "normal"),
        )
        self._id_log_info = c.create_text(
            0, 0, anchor="e", text=self._log_usage_text, fill=PALETTE["text_muted"],
            font=(FONT_LATIN, 8, "normal"),
        )

        self._right_panel_ids: list[int] = [
            self._id_stats_card,
            self._id_stats_overline,
            self._id_stats_title,
            self._id_break_total,
            self._id_cfg_card,
            *self._btn_tab_timing.all_ids(),
            *self._btn_tab_prefs.all_ids(),
            self._id_toast,
            self._id_log_info,
        ]
        for tick, val_id, lbl_id, div in self._stat_tiles:
            self._right_panel_ids.extend([tick, val_id, lbl_id])
            if div != -1:
                self._right_panel_ids.append(div)
        self._right_panel_ids.extend(self._stat_divs)

        # ---- Tab 1: 计时规则（4 行）----
        self._timing_ids: list[int] = []
        self._timing_rows: list[tuple[int, int, int, int | None]] = []
        timing_meta = [
            ("久坐提醒阈值", "连续操控电脑或看视频达到此时长后弹出大屏提醒"),
            ("默认站立倒计时", "点击「我站起来了」后默认启动的倒计时长度"),
            ("稍后提醒时长", "点击「稍后再提醒」后再次弹出的间隔时间"),
            ("离开自动清零", "离开电脑无操作且无视频播放满该时长自动重置"),
        ]
        for idx, (t_str, s_str) in enumerate(timing_meta):
            num_id = c.create_text(
                0, 0, anchor="w", text=f"{idx + 1:02d}", fill="#B98D5B",
                font=(FONT_LATIN, 10, "normal"),
            )
            tid = c.create_text(0, 0, anchor="w", text=t_str, fill=PALETTE["text_primary"], font=(FONT_ZH, 13, "bold"))
            sid = c.create_text(0, 0, anchor="w", text=s_str, fill=PALETTE["text_muted"], font=(FONT_ZH, 10))
            div = c.create_line(0, 0, 1, 0, fill="#25372D") if idx < len(timing_meta) - 1 else None
            self._timing_rows.append((num_id, tid, sid, div))
            self._timing_ids.extend([num_id, tid, sid] + ([div] if div else []))

        self._step_sit = self._make_stepper("sit", lambda d: self._step_value("sit", d))
        self._step_snooze = self._make_stepper("snooze", lambda d: self._step_value("snooze", d))
        self._step_away = self._make_stepper("away", lambda d: self._step_value("away", d))
        for m_btn, lbl_id, p_btn in (self._step_sit, self._step_snooze, self._step_away):
            self._timing_ids.extend([*m_btn.all_ids(), lbl_id, *p_btn.all_ids()])

        self._stand_pills: dict[int, _HitItem] = {}
        for mins in (1, 2, 3, 5):
            btn = self._make_button(
                f"stand_{mins}", f"{mins} 分", lambda m=mins: self._select_stand_minutes(m),
                font_size=11, bold=True, radius=16, **BTN_PILL_IDLE,
            )
            self._stand_pills[mins] = btn
            self._timing_ids.extend(btn.all_ids())

        # ---- Tab 2: 检测与偏好（8 行）----
        self._prefs_ids: list[int] = []
        self._pref_rows: list[tuple[str, int, int, int, int, int | None, int, int]] = []
        prefs_meta = [
            ("reading_mode", "读书模式", "纯粹计时提醒，不监控键鼠操作与观看视频"),
            ("detect_video", "监控观看视频", "不动键鼠看视频时也累计久坐时间"),
            ("all_audio", "全部声音视为活跃", "包含网易云 / QQ 音乐 / Spotify 等播放"),
            ("play_sound", "提示音效", "大屏弹出和站立倒计时完成时轻声提示"),
            ("multi_mon", "多显示器同步提醒", "连接多块屏幕时在所有屏幕同步显示"),
            ("pause_cheat", "防偷懒暂停倒计时", "站立倒计时期间提前回座动键鼠则暂停"),
            ("auto_update", "启动自动检查更新", "每次启动后静默检查 GitHub 最新版本"),
            ("autostart", "Windows 开机自启动", "随系统启动并静默驻留右下角托盘"),
        ]
        for idx, (key, t_str, s_str) in enumerate(prefs_meta):
            num_id = c.create_text(
                0, 0, anchor="w", text=f"{idx + 1:02d}", fill="#B98D5B", font=(FONT_LATIN, 10, "normal")
            )
            tid = c.create_text(0, 0, anchor="w", text=t_str, fill=PALETTE["text_primary"], font=(FONT_ZH, 12, "bold"))
            sid = c.create_text(0, 0, anchor="w", text=s_str, fill=PALETTE["text_muted"], font=(FONT_ZH, 10))
            div = c.create_line(0, 0, 1, 0, fill="#25372D") if idx < len(prefs_meta) - 1 else None
            tag = f"sw_{key}"
            track = c.create_polygon(
                _rounded_rect_points(0, 0, 46, 24, 12),
                smooth=False, fill="#26372E", outline="#3A5043", width=1, tags=(tag,),
            )
            thumb = c.create_oval(0, 0, 1, 1, fill="#BEC6B5", outline="", tags=(tag,))
            c.tag_bind(tag, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda _e: c.configure(cursor=""))
            c.tag_bind(tag, "<Button-1>", lambda _e, k=key: self._toggle_pref(k))
            self._pref_rows.append((key, num_id, tid, sid, track, div, track, thumb))
            self._prefs_ids.extend([num_id, tid, sid, track, thumb] + ([div] if div else []))

        self._sync_controls_visual()
        self._set_items_state(self._prefs_ids, "hidden")

        # ---- 7. 舞台（沉浸 / 暮色邀请条）----
        self._id_stage_overline = c.create_text(
            0, 0, anchor="w", text="LIVE  ·  沉浸中", fill="#F3C183",
            font=(FONT_LATIN, 8, "normal"),
        )
        self._id_stage_title = c.create_text(
            0, 0, anchor="w", text="松间篝火", fill="#FFF2DD",
            font=(FONT_DISPLAY, 17, "bold"),
        )
        self._id_stage_tagline = c.create_text(
            0, 0, anchor="w", text="让目光在火光里歇一会儿", fill="#D8CBB7",
            font=(FONT_ZH, 8, "normal"),
        )
        self._btn_stage = self._make_button(
            "stage_toggle", "点亮篝火", self._toggle_immersion,
            icon="flame", icon_size=13, icon_gap=6, font_size=9, bold=True, radius=13,
            **BTN_IMMERSIVE_IDLE,
        )
        self._stage_ids = [
            self._id_stage_overline,
            self._id_stage_title,
            self._id_stage_tagline,
            *self._btn_stage.all_ids(),
        ]
        self._set_items_state(self._stage_ids, "hidden")

    def _make_stepper(
        self, key: str, on_delta: Callable[[int], None]
    ) -> tuple[_HitItem, int, _HitItem]:
        minus_btn = self._make_button(
            f"step_{key}_m", "−", lambda: on_delta(-1),
            icon=None, font_size=14, bold=True, radius=16, **BTN_STEP,
        )
        lbl = self.canvas.create_text(
            0, 0, text="", fill=PALETTE["text_primary"], font=(FONT_DISPLAY, 15, "bold")
        )
        plus_btn = self._make_button(
            f"step_{key}_p", "+", lambda: on_delta(1),
            icon=None, font_size=14, bold=True, radius=16, **BTN_STEP,
        )
        return minus_btn, lbl, plus_btn

    # =========================================================================
    # 按钮交互与几何
    # =========================================================================
    def _on_hit_enter(self, tag: str) -> None:
        it = self._hits[tag]
        it.hovered = True
        self.canvas.itemconfigure(it.poly_id, fill=it.hover_bg, outline=it.hover_border or "")
        self.canvas.itemconfigure(it.shine_id, fill=it.hover_shine_color)
        self.canvas.itemconfigure(it.text_id, fill=it.hover_fg)
        if it.icon and it.icon_id is not None:
            self.canvas.itemconfigure(
                it.icon_id, image=self._icon_photo(it.icon, it.icon_size, it.hover_fg)
            )
        self.canvas.configure(cursor="hand2")

    def _on_hit_leave(self, tag: str) -> None:
        it = self._hits[tag]
        it.hovered = False
        was_pressed = it.pressed
        it.pressed = False
        self.canvas.itemconfigure(it.poly_id, fill=it.bg, outline=it.border or "")
        self.canvas.itemconfigure(it.shine_id, fill=it.shine_color)
        self.canvas.itemconfigure(it.text_id, fill=it.fg)
        if it.icon and it.icon_id is not None:
            self.canvas.itemconfigure(
                it.icon_id, image=self._icon_photo(it.icon, it.icon_size, it.fg)
            )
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
        self,
        it: _HitItem,
        *,
        bg: str,
        hover_bg: str,
        border: str,
        hover_border: str,
        fg: str,
        hover_fg: str,
        icon: str | None = None,
    ) -> None:
        if icon is not None:
            it.icon = icon
            if it.icon_id is not None:
                self.canvas.itemconfigure(
                    it.icon_id,
                    image=self._icon_photo(
                        icon, it.icon_size, it.hover_fg if it.hovered else fg
                    ),
                )
        it.bg = bg
        it.hover_bg = hover_bg
        it.border = border
        it.hover_border = hover_border
        it.fg = fg
        it.hover_fg = hover_fg
        it.shadow_color, it.shine_color, it.hover_shine_color = _derive_button_colors(bg, hover_bg)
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
        self.canvas.itemconfigure(it.text_id, fill=it.hover_fg if it.hovered else fg)
        if it.icon and it.icon_id is not None:
            self.canvas.itemconfigure(
                it.icon_id, image=self._icon_photo(it.icon, it.icon_size, it.hover_fg if it.hovered else fg)
            )
        if it.box != (0.0, 0.0, 40.0, 24.0):
            self._apply_button_geometry(it)

    def _set_button_text(self, it: _HitItem, text: str, icon: str | None = None) -> None:
        changed = False
        if text != it.text:
            it.text = text
            self.canvas.itemconfigure(it.text_id, text=text)
            changed = True
        if icon is not None and icon != it.icon:
            it.icon = icon
            if it.icon_id is not None:
                self.canvas.itemconfigure(
                    it.icon_id,
                    image=self._icon_photo(
                        icon, it.icon_size, it.hover_fg if it.hovered else it.fg
                    ),
                )
            changed = True
        if changed:
            self._apply_button_geometry(it)

    def _set_button_compact(self, it: _HitItem, compact: bool) -> None:
        if it.compact == compact:
            return
        it.compact = compact
        if it.text_id is not None:
            self.canvas.itemconfigure(it.text_id, state="hidden" if compact else "normal")
        self._apply_button_geometry(it)

    def _button_width(
        self,
        it: _HitItem,
        *,
        compact: bool = False,
        min_width: float = 28.0,
        padding: float = 26.0,
    ) -> float:
        icon_w = it.icon_size if it.icon else 0
        gap = it.icon_gap if (it.icon and not compact) else 0
        text_w = self._text_width(it.font_family, it.font_size, it.bold, it.text) if not compact else 0
        if compact:
            return max(min_width, icon_w + 20)
        return max(min_width, icon_w + gap + text_w + padding)

    def _apply_button_geometry(self, it: _HitItem) -> None:
        x1, y1, x2, y2 = it.box
        r = max(1.0, min(it.radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
        self._place_poly(it.shadow_id, x1, y1 + 3.0, x2, y2 + 3.0, r)
        dy = 1.3 if it.pressed else 0.0
        self._place_poly(it.poly_id, x1, y1 + dy, x2, y2 + dy, r)
        inset = max(5.0, min(r + 1.0, (x2 - x1) / 3.4))
        self.canvas.coords(it.shine_id, round(x1 + inset), round(y1 + dy + 1), round(x2 - inset), round(y1 + dy + 1))

        icon_w = it.icon_size if it.icon else 0
        text_w = (
            0
            if (it.compact or it.text_id is None)
            else self._text_width(it.font_family, it.font_size, it.bold, it.text)
        )
        gap = it.icon_gap if (icon_w and text_w) else 0
        total = icon_w + gap + text_w
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0 + dy
        start = cx - total / 2.0
        if it.icon and it.icon_id is not None:
            self.canvas.coords(it.icon_id, start + icon_w / 2.0, cy)
        if it.text_id is not None:
            tx = start + icon_w + gap + text_w / 2.0 if (icon_w or not it.compact) else cx
            self.canvas.coords(it.text_id, tx, cy)

    def _place_button(self, it: _HitItem, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
        it.box = (x1, y1, x2, y2)
        it.radius = r
        self._apply_button_geometry(it)

    def _place_poly(self, item_id: int, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
        self.canvas.coords(item_id, *_rounded_rect_points(x1, y1, x2, y2, r))

    def _set_items_state(self, ids: list[int], state: str) -> None:
        for item_id in ids:
            self.canvas.itemconfigure(item_id, state=state)

    def _make_stepper_place(self, stepper: tuple[_HitItem, int, _HitItem], x2: float, cy: float) -> None:
        m_btn, lbl_id, p_btn = stepper
        c = self.canvas
        diameter = 32.0
        side_gap = 8.0
        label_text = c.itemcget(lbl_id, "text")
        c.itemconfigure(lbl_id, font=(FONT_DISPLAY, 15, "bold"))
        label_w = max(54.0, self._text_width(FONT_DISPLAY, 15, True, label_text) + 10.0)
        plus_x1 = x2 - diameter
        label_cx = plus_x1 - side_gap - label_w / 2.0
        minus_x2 = plus_x1 - side_gap - label_w - side_gap
        self._place_button(p_btn, plus_x1, cy - diameter / 2.0, x2, cy + diameter / 2.0, diameter / 2.0)
        c.coords(lbl_id, label_cx, cy)
        self._place_button(
            m_btn,
            minus_x2 - diameter,
            cy - diameter / 2.0,
            minus_x2,
            cy + diameter / 2.0,
            diameter / 2.0,
        )

    # =========================================================================
    # 面板与背景
    # =========================================================================
    def _place_panel(
        self, item_id: int, x1: float, y1: float, x2: float, y2: float, radius: float, style: str
    ) -> None:
        w = max(12, int(round(x2 - x1)))
        h = max(12, int(round(y2 - y1)))
        key = (w, h, int(round(radius)), style)
        photo = self._panel_cache.get(key)
        if photo is None:
            cfg = PANEL_STYLES[style]
            img = render_frosted_panel(
                w,
                h,
                radius,
                tint=(10, 17, 14),
                alpha=cfg["alpha"],
                border=cfg["border"],
                top_glow=cfg["top_glow"],
                bottom_dim=cfg["bottom_dim"],
            )
            photo = ImageTk.PhotoImage(img)
            if len(self._panel_cache) >= 24:
                self._panel_cache.clear()
            self._panel_cache[key] = photo
        self.canvas.coords(item_id, round(x1), round(y1))
        self.canvas.itemconfigure(item_id, image=photo)

    def _panel_style(self) -> str:
        if self._focus_timer_mode:
            return "focus" if self._immersive else "normal"
        return "immersive" if self._immersive else "normal"

    def _refresh_scene_chrome(self, force: bool = False) -> None:
        self._bg_resize_job = None
        if not self.is_visible and not force:
            return
        w, h = max(1, self._w), max(1, self._h)
        stage_h = self._stage_h
        if self._immersive:
            # 纯篝火 + 计时圆圈：只留轻微四周渐暗，不压暗火堆
            shade = render_scene_shade(
                w, h, top_height=120, bottom_height=150, top_alpha=80, bottom_alpha=120
            )
        else:
            shade = render_scene_shade(
                w,
                h,
                top_height=140 if h >= 650 else 110,
                bottom_height=(stage_h + 160) if stage_h else 170,
                top_alpha=170,
                bottom_alpha=220 if stage_h else 150,
            )
        self._shade_photo = ImageTk.PhotoImage(shade)
        self.canvas.itemconfigure(self._id_shade, image=self._shade_photo)
        self.canvas.coords(self._id_shade, 0, 0)

        if self._immersive and self._anim_active:
            # 动画每帧会自行刷新背景；此处只刷新遮罩即可
            return
        self._render_static_background()

    def _render_static_background(self) -> None:
        w, h = max(1, self._w), max(1, self._h)
        if self._immersive:
            relative = POSTER_PATH
        else:
            relative = DUSK_PATH
        if self._immersive and not ambient_asset(relative).is_file():
            relative = POSTER_PATH
        key = (str(relative), w, h)
        photo = self._still_cache.get(key)
        if photo is None:
            img = load_still(relative, (w, h), fallback_lit=self._immersive)
            photo = ImageTk.PhotoImage(img)
            if len(self._still_cache) >= 6:
                self._still_cache.clear()
            self._still_cache[key] = photo
        self._bg_photo = photo
        self.canvas.itemconfigure(self._id_bg, image=photo)
        self.canvas.coords(self._id_bg, 0, 0)

    # ---- 篝火循环动画 ----
    def _start_animation(self) -> None:
        self._anim_active = False
        self._cancel_anim_job()
        try:
            if self._anim is None:
                self._anim = CampfireAnimation()
            self._anim_active = True
            self._anim_index = 0
            self._anim_photo = None
            self._anim_photo_size = (0, 0)
            self._render_anim_frame(0)
            self._schedule_anim()
        except Exception:
            # 任何动图解码问题都安静降级到静帧，绝不阻断主面板
            self._anim_active = False
            self._anim = None
            self._render_static_background()

    def _cancel_anim_job(self) -> None:
        if self._anim_job:
            try:
                self.root.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None

    def _schedule_anim(self) -> None:
        self._cancel_anim_job()
        if not self._anim_active or not self._immersive or not self.is_visible:
            return
        # 聚焦时 12fps；失焦时降到 4fps，让篝火安静地留在背景里，不抢占工作资源。
        duration = 83 if self._window_focused else 250
        self._anim_job = self.root.after(duration, self._anim_tick)

    def _anim_tick(self) -> None:
        self._anim_job = None
        if not self._anim_active or not self._immersive or not self._anim or not self.is_visible:
            return
        self._anim_index = (self._anim_index + 1) % max(1, self._anim.frame_count)
        self._render_anim_frame(self._anim_index)
        self._schedule_anim()

    def _render_anim_frame(self, index: int) -> None:
        if self._anim is None:
            return
        w, h = max(1, self._w), max(1, self._h)
        try:
            img = self._anim.frame_at(index, (w, h))
        except Exception:
            self._anim_active = False
            self._render_static_background()
            return
        # 复用同一个 PhotoImage 并就地 paste，避免每帧新建 Tk 图像造成 GPU/CPU 抖动。
        if self._anim_photo is None or self._anim_photo_size != (w, h):
            self._anim_photo = ImageTk.PhotoImage(img)
            self._anim_photo_size = (w, h)
            self._bg_photo = self._anim_photo
            self.canvas.itemconfigure(self._id_bg, image=self._anim_photo)
            self.canvas.coords(self._id_bg, 0, 0)
        else:
            self._anim_photo.paste(img)

    def _stop_animation(self) -> None:
        self._cancel_anim_job()
        self._anim_active = False
        self._anim_photo = None
        self._anim_photo_size = (0, 0)

    def _on_window_focus_in(self, _event=None) -> None:
        if self._window_focused:
            return
        self._window_focused = True
        if self._anim_active and self._immersive:
            self._schedule_anim()

    def _on_window_focus_out(self, _event=None) -> None:
        if not self._window_focused:
            return
        self._window_focused = False
        if self._anim_active and self._immersive:
            self._schedule_anim()

    # =========================================================================
    # 布局
    # =========================================================================
    def _on_canvas_configure(self, event) -> None:
        if self._immersion_transitioning or self._immersive:
            # 全屏切换期间的中间尺寸与全屏尺寸都不可信，等切换完成后再按目标尺寸布局
            return
        w, h = event.width, event.height
        if w < 200 or h < 200 or (w == self._w and h == self._h):
            return
        self._w, self._h = w, h
        self._layout(w, h, allow_dial_redraw=False)
        if self._dial_resize_job:
            try:
                self.root.after_cancel(self._dial_resize_job)
            except Exception:
                pass
        self._dial_resize_job = self.root.after(120, self._commit_dial_resize)
        if self._bg_resize_job:
            try:
                self.root.after_cancel(self._bg_resize_job)
            except Exception:
                pass
        self._bg_resize_job = self.root.after(100, self._refresh_scene_chrome)

    def _metrics_for(self, w: int, h: int) -> dict:
        pad = 32 if w >= 1000 else 24
        compact = h < 640
        hdr_cy = 40 if not compact else 34
        if self._banner_visible:
            by1 = 76 if not compact else 68
            by2 = by1 + 36
            body_top = by2 + 14
        else:
            by1 = by2 = 0
            body_top = 88 if not compact else 78
        if self._immersive:
            stage_h = 94 if h >= 740 else (84 if h >= 650 else 64)
        else:
            stage_h = 46 if h >= 700 else 0
        body_bot = h - (18 if stage_h else 22) - stage_h
        body_w = w - 2 * pad
        gap = 18 if w >= 1050 else 14
        focus = self._focus_timer_mode
        if focus:
            left_w = body_w
            right_w = 0.0
            lx1, lx2 = pad, w - pad
            rx1 = rx2 = w - pad
        else:
            left_w = max(292, int(round(body_w * 0.435)))
            right_w = body_w - left_w - gap
            lx1, lx2 = pad, pad + left_w
            rx1, rx2 = lx2 + gap, w - pad
        body_h = max(120, body_bot - body_top)
        # 「今日林间手记」在放大字号后需要更多横向空间：窄于 560px 时改用 2×2 数据格；
        # 纵向高度随窗口档位调整，为 22/19pt 数值与 10pt 标签留足上下留白。
        grid2_stats = (not focus) and right_w < 560
        if grid2_stats:
            # 最小窗口只有 560px 高，2×2 数据格压紧到刚好容纳 19pt 数值 + 10pt 标签。
            stats_h = 182 if compact else 188
        elif compact:
            stats_h = 152
        else:
            stats_h = 182 if body_h >= 700 else 166
        return dict(
            pad=pad, compact=compact, hdr_cy=hdr_cy, banner_y1=by1, banner_y2=by2,
            body_top=body_top, body_bot=body_bot, body_h=body_h, body_w=body_w, gap=gap,
            focus=focus, lx1=lx1, lx2=lx2, rx1=rx1, rx2=rx2, left_w=left_w, right_w=right_w,
            stats_h=stats_h, stage_h=stage_h,
        )

    def _layout(self, w: int, h: int, allow_dial_redraw: bool = True) -> None:
        if self._immersive:
            self._layout_immersive(w, h, allow_dial_redraw)
            return
        c = self.canvas
        m = self._metrics_for(w, h)
        self._metrics = m
        self._stage_h = m["stage_h"]
        pad = m["pad"]
        hdr_cy = m["hdr_cy"]
        compact = m["compact"]
        body_top = m["body_top"]
        body_bot = m["body_bot"]

        # ---- 1. 顶部栏 ----
        c.coords(self._id_emblem, pad + 20, hdr_cy)
        c.coords(self._id_title, pad + 48, hdr_cy - 8)
        c.coords(self._id_subtitle, pad + 50, hdr_cy + 13)
        if compact:
            c.itemconfigure(self._id_title, font=(FONT_DISPLAY, 18, "bold"))
            c.coords(self._id_subtitle, pad + 49, hdr_cy + 12)
        else:
            c.itemconfigure(self._id_title, font=(FONT_DISPLAY, 21, "bold"))
            c.coords(self._id_subtitle, pad + 50, hdr_cy + 13)

        # 工具按钮从右向左排布；宽度不足时先收起工具文字，再收起副标题，保证标题/
        # 读书模式/沉浸模式两个主角药丸与状态胶囊始终有独立空间。
        util_compact = w < 1080 or compact
        util_gap = 6.0 if w < 900 else 7.0
        rx = w - pad
        for it, text_now in (
            (self._btn_quit, "退出"),
            (self._btn_tray, "最小化托盘"),
            (self._btn_logs, "运行日志"),
            (self._btn_check, "检查更新"),
        ):
            if it.text != text_now:
                it.text = text_now
                c.itemconfigure(it.text_id, text=text_now)
            self._set_button_compact(it, util_compact)
            bw = 34.0 if util_compact else self._button_width(it, compact=False)
            self._place_button(it, rx - bw, hdr_cy - 15, rx, hdr_cy + 15, 15)
            rx -= bw + util_gap

        # 两个主角药丸永远保留文案；极窄窗口稍微收紧内边距以给状态胶囊留位。
        header_padding = 22.0 if w < 900 else 26.0
        imm_text = "退出沉浸" if self._immersive else "沉浸模式"
        if self._btn_immersion.text != imm_text:
            self._set_button_text(self._btn_immersion, imm_text)
        imm_w = max(92.0, self._button_width(self._btn_immersion, padding=header_padding))
        imm_h = 34.0
        self._place_button(
            self._btn_immersion, rx - imm_w, hdr_cy - imm_h / 2, rx, hdr_cy + imm_h / 2, 17
        )
        rx -= imm_w + 8.0

        # 读书模式：位于「沉浸模式」左侧的快捷药丸；激活时以暖苔藓绿高亮。
        if self._btn_reading.text != "读书模式":
            self._set_button_text(self._btn_reading, "读书模式", icon="book")
        reading_w = max(92.0, self._button_width(self._btn_reading, padding=header_padding))
        self._place_button(
            self._btn_reading, rx - reading_w, hdr_cy - imm_h / 2, rx, hdr_cy + imm_h / 2, 17
        )
        rx -= reading_w + 8.0

        # 品牌与状态胶囊：默认同时显示副标题；当与右侧药丸/状态胶囊不再兼容时，
        # 只隐藏副标题，主标题、状态胶囊与所有按钮仍完整保留。
        title_w = self._text_width(FONT_DISPLAY, 18 if compact else 21, True, "久坐提醒助手")
        sub_w = self._text_width(
            FONT_ZH, 8, False, f"PINEWOOD NIGHTS  ·  山野夜营  ·  v{APP_VERSION}"
        )
        sx1_full = pad + 48 + max(title_w, sub_w) + (18 if not compact else 14)
        sx1_title = pad + 48 + title_w + (12 if compact else 14)
        needed_sw = max(86.0, self._text_width(FONT_ZH, 9, True, self._status_text) + 42.0)
        show_subtitle = (not compact) and (sx1_full + needed_sw + 8.0 <= rx)
        sx1 = sx1_full if show_subtitle else sx1_title
        c.itemconfigure(self._id_subtitle, state="normal" if show_subtitle else "hidden")
        max_sw = max(84.0, rx - sx1 - 8.0)
        est_sw = min(needed_sw, max_sw)
        # 极长状态（例如很长的视频窗口标题）在胶囊内以省略号收尾，绝不压到左侧按钮。
        shown_status = self._status_text
        if needed_sw > est_sw + 0.5:
            budget = max(24.0, est_sw - 42.0)
            while shown_status and self._text_width(FONT_ZH, 9, True, shown_status + "…") > budget:
                shown_status = shown_status[:-1]
            shown_status = (shown_status + "…") if shown_status else ""
        if c.itemcget(self._id_status_txt, "text") != shown_status:
            c.itemconfigure(self._id_status_txt, text=shown_status)
        c.itemconfigure(self._id_status_txt, font=(FONT_ZH, 9, "bold"))
        self._place_poly(self._id_status_bg, sx1, hdr_cy - 14, sx1 + est_sw, hdr_cy + 14, 14)
        halo_x = sx1 + 16
        c.coords(self._id_status_halo, halo_x - 6, hdr_cy - 6, halo_x + 6, hdr_cy + 6)
        c.coords(self._id_status_dot, halo_x - 3.2, hdr_cy - 3.2, halo_x + 3.2, hdr_cy + 3.2)
        c.coords(self._id_status_txt, sx1 + 27, hdr_cy)
        c.itemconfigure(self._id_status_halo, fill=self._status_bg, outline="")
        c.itemconfigure(self._id_status_dot, fill=self._status_dot, outline="")

        # ---- 2. 更新横幅 ----
        if self._banner_visible:
            by1, by2 = m["banner_y1"], m["banner_y2"]
            bcy = (by1 + by2) / 2.0
            self._place_poly(self._id_banner_bg, pad, by1, w - pad, by2, 12)
            c.coords(self._id_banner_txt, pad + 16, bcy)
            bx = w - pad - 10
            self._place_button(self._btn_upd_close, bx - 28, bcy - 14, bx, bcy + 14, 9)
            bx -= 35
            self._place_button(self._btn_upd_page, bx - 62, bcy - 14, bx, bcy + 14, 9)
            bx -= 69
            self._place_button(self._btn_upd_install, bx - 102, bcy - 14, bx, bcy + 14, 9)

        # ---- 3. 主卡片 ----
        style = self._panel_style()
        lx1, lx2 = m["lx1"], m["lx2"]
        left_inner_x1, left_inner_x2 = lx1 + 24, lx2 - 24
        self._place_panel(self._id_left_card, lx1, body_top, lx2, body_bot, 22, style)
        self._set_items_state([self._id_left_card], "normal")

        if not m["focus"]:
            rx1, rx2 = m["rx1"], m["rx2"]
            stats_h = m["stats_h"]
            st_y1, st_y2 = body_top, body_top + stats_h
            cfg_y1 = st_y2 + (12 if not compact else 10)
            cfg_y2 = body_bot
            self._place_panel(self._id_stats_card, rx1, st_y1, rx2, st_y2, 22, "immersive" if self._immersive else "normal")
            self._place_panel(self._id_cfg_card, rx1, cfg_y1, rx2, cfg_y2, 22, "immersive" if self._immersive else "normal")

            # -- 今日手记 --
            inner_x1, inner_x2 = rx1 + 22, rx2 - 22
            inner_w = inner_x2 - inner_x1
            grid2 = m["right_w"] < 560
            c.itemconfigure(self._id_stats_overline, font=(FONT_ZH, 9, "normal"))
            c.itemconfigure(
                self._id_stats_title,
                font=(FONT_DISPLAY, 15 if (grid2 or compact) else 16, "bold"),
            )
            c.itemconfigure(self._id_break_total, font=(FONT_ZH, 10, "normal"))
            if grid2:
                # 2×2 编辑式数据格：数值 19pt、标签 10pt，两行之间留出呼吸空间。
                if stats_h < 188:
                    over_dy, title_dy = 15.0, 38.0
                    grid_values_y = (77.0, 137.0)
                    grid_labels_y = (107.0, 167.0)
                else:
                    over_dy, title_dy = 16.0, 40.0
                    grid_values_y = (81.0, 142.0)
                    grid_labels_y = (111.0, 172.0)
            elif compact:
                over_dy, title_dy = 15.0, 40.0
                value_y, label_y = 82.0, 123.0
            elif stats_h >= 180:
                over_dy, title_dy = 20.0, 48.0
                value_y, label_y = 96.0, 139.0
            else:
                over_dy, title_dy = 19.0, 45.0
                value_y, label_y = 88.0, 128.0
            c.coords(self._id_stats_overline, rx1 + 22, st_y1 + over_dy)
            c.coords(self._id_stats_title, rx1 + 22, st_y1 + title_dy)
            c.coords(self._id_break_total, rx2 - 22, st_y1 + title_dy)

            if grid2:
                cell_gap = 18.0
                cell_w = (inner_w - cell_gap) / 2.0
                for idx, (tick, val_id, lbl_id, div) in enumerate(self._stat_tiles):
                    col, row = idx % 2, idx // 2
                    tx1 = inner_x1 + col * (cell_w + cell_gap)
                    vy = st_y1 + grid_values_y[row]
                    ly = st_y1 + grid_labels_y[row]
                    c.coords(tick, tx1, ly - 3, tx1 + 6, ly + 3)
                    c.coords(val_id, tx1, vy)
                    c.coords(lbl_id, tx1 + 13, ly)
                    c.itemconfigure(val_id, font=(FONT_DISPLAY, 19, "bold"))
                    c.itemconfigure(lbl_id, font=(FONT_ZH, 10))
                    if div != -1:
                        c.itemconfigure(div, state="hidden")
                for div in self._stat_divs:
                    c.itemconfigure(div, state="hidden")
            else:
                tile_w = inner_w / 4.0
                for idx, (tick, val_id, lbl_id, div) in enumerate(self._stat_tiles):
                    tx1 = inner_x1 + idx * tile_w
                    # 四列时优先保持 22pt；若当日数字较长，按实际文字宽度
                    # 逐级回退到 21/20/19pt，绝不越过本列或与分隔线相撞。
                    val_size = 19
                    for candidate in (22, 21, 20, 19):
                        if self._text_width(
                            FONT_DISPLAY, candidate, True, self._stat_vals[idx]
                        ) <= tile_w - 7.0:
                            val_size = candidate
                            break
                    c.coords(tick, tx1, st_y1 + label_y - 3, tx1 + 6, st_y1 + label_y + 3)
                    c.coords(val_id, tx1, st_y1 + value_y)
                    c.coords(lbl_id, tx1 + 13, st_y1 + label_y)
                    c.itemconfigure(val_id, font=(FONT_DISPLAY, val_size, "bold"))
                    c.itemconfigure(lbl_id, font=(FONT_ZH, 10))
                    if div != -1:
                        c.coords(
                            div,
                            tx1 - 10,
                            st_y1 + title_dy + 18,
                            tx1 - 10,
                            st_y1 + label_y + 10,
                        )
                        c.itemconfigure(div, state="normal")

            # -- 设置卡：tabs、toast、log --
            tab_top = 4.0 if compact else 14.0
            tab_h = 28.0 if compact else 34.0
            tab_y1, tab_y2 = cfg_y1 + tab_top, cfg_y1 + tab_top + tab_h
            tab_x = rx1 + 20.0
            tab_pad = 24.0
            timing_tab_w = max(96.0, self._button_width(self._btn_tab_timing, padding=tab_pad))
            prefs_tab_w = max(96.0, self._button_width(self._btn_tab_prefs, padding=tab_pad))
            self._place_button(
                self._btn_tab_timing, tab_x, tab_y1, tab_x + timing_tab_w, tab_y2, tab_h / 2.0
            )
            prefs_x = tab_x + timing_tab_w + 8.0
            self._place_button(
                self._btn_tab_prefs, prefs_x, tab_y1, prefs_x + prefs_tab_w, tab_y2, tab_h / 2.0
            )
            c.coords(self._id_toast, rx2 - 20, (tab_y1 + tab_y2) / 2.0)
            c.itemconfigure(self._id_toast, font=(FONT_ZH, 10, "normal"))
            log_y = cfg_y2 - (12.0 if compact else 13.0)
            c.coords(self._id_log_info, rx2 - 20, log_y)
            c.itemconfigure(self._id_log_info, font=(FONT_ZH, 8, "normal"))
            # toast 最多可用的横向像素：由实际 Tab 宽度推导，窗口缩放后随之收紧。
            self._toast_avail = max(40.0, rx2 - 20 - (prefs_x + prefs_tab_w) - 12.0)

            rows_top = tab_y2 + (4.0 if compact else 10.0)
            rows_bot = cfg_y2 - (22.0 if compact else 25.0)
            rows_h = max(80.0, rows_bot - rows_top)
            ix1, ix2 = rx1 + 20, rx2 - 20
            # 计时说明只有在「标题/说明 + 控件」都能舒适放下时才显示；
            # 1040/1000px 等中等宽度窗口隐藏说明，而不是让说明撞到步进器或胶囊。
            nominal_pill_w = max(
                50.0,
                min(
                    54.0,
                    max(
                        self._button_width(pb, padding=24.0)
                        for pb in self._stand_pills.values()
                    ),
                ),
            )
            nominal_pills_total = 4.0 * nominal_pill_w + 3.0 * 4.0
            stepper_totals = []
            for m_btn, lbl_id, p_btn in (self._step_sit, self._step_snooze, self._step_away):
                label_w = max(
                    54.0,
                    self._text_width(FONT_DISPLAY, 15, True, c.itemcget(lbl_id, "text")) + 10.0,
                )
                stepper_totals.append(2.0 * 32.0 + 2.0 * 8.0 + label_w)
            widest_desc = max(
                self._text_width(FONT_ZH, 10, False, c.itemcget(sid, "text"))
                for _num, _tid, sid, _div in self._timing_rows
            )
            desc_room = (
                m["right_w"] - 40.0 - 22.0 - max(nominal_pills_total, *stepper_totals) - widest_desc
            )
            show_desc = (not compact) and desc_room >= 8.0

            # Tab 1: 计时规则
            step_h = rows_h / 4.0
            for idx, (num_id, tid, sid, div) in enumerate(self._timing_rows):
                ry_top = rows_top + idx * step_h
                rcy = ry_top + step_h / 2.0
                c.itemconfigure(num_id, font=(FONT_LATIN, 10, "normal"))
                c.itemconfigure(tid, font=(FONT_ZH, 13, "bold"))
                c.itemconfigure(sid, font=(FONT_ZH, 10))
                title_y = rcy - 12.0 if show_desc else rcy
                sub_y = rcy + 12.0
                c.coords(num_id, ix1, title_y)
                c.coords(tid, ix1 + 22, title_y)
                c.coords(sid, ix1 + 22, sub_y)
                c.itemconfigure(
                    sid,
                    state="normal" if (show_desc and self._tab == "timing" and not self._focus_timer_mode) else "hidden",
                )
                if div is not None:
                    c.coords(div, ix1, ry_top + step_h, ix2, ry_top + step_h)
                if idx == 1:
                    # 默认站立胶囊：11pt 粗体、32px 高；按实际宽度取 50–54px，
                    # 若窄窗口中标题与胶囊空间吃紧，则先收胶囊，绝不压到标题。
                    pill_gap = 4.0
                    pill_h = 32.0
                    pill_w = nominal_pill_w
                    title_end = ix1 + 22 + self._text_width(
                        FONT_ZH, 13, True, "默认站立倒计时"
                    )
                    avail = ix2 - title_end - 8.0 - 3.0 * pill_gap
                    if avail < 4.0 * pill_w:
                        pill_gap = 3.0
                        avail = ix2 - title_end - 8.0 - 3.0 * pill_gap
                        pill_w = min(pill_w, max(44.0, avail / 4.0))
                    px = ix2
                    for mins in (5, 3, 2, 1):
                        pb = self._stand_pills[mins]
                        self._place_button(
                            pb, px - pill_w, rcy - pill_h / 2.0, px, rcy + pill_h / 2.0, pill_h / 2.0
                        )
                        px -= pill_w + pill_gap
                else:
                    stepper = {0: self._step_sit, 2: self._step_snooze, 3: self._step_away}[idx]
                    self._make_stepper_place(stepper, ix2, rcy)

            # Tab 2: 偏好开关
            pref_h = rows_h / float(len(self._pref_rows))
            show_sub = (not compact) and pref_h >= 42.0 and m["right_w"] >= 500
            pref_title_size = 12 if pref_h >= 38.0 else 11
            sw_w = 46.0
            sw_h = 24.0 if pref_h >= 29.0 else (22.0 if pref_h >= 25.0 else 20.0)
            sw_pad = (sw_h - (18.0 if sw_h >= 24.0 else 16.0)) / 2.0
            thumb_d = sw_h - 2.0 * sw_pad
            for idx, (key, num_id, tid, sid, track, div, _track_unused, thumb) in enumerate(self._pref_rows):
                ry_top = rows_top + idx * pref_h
                rcy = ry_top + pref_h / 2.0
                title_y = rcy - 11.0 if show_sub else rcy
                sub_y = rcy + 11.0
                c.coords(num_id, ix1, title_y)
                c.coords(tid, ix1 + 22, title_y)
                c.coords(sid, ix1 + 22, sub_y)
                c.itemconfigure(num_id, font=(FONT_LATIN, 10, "normal"))
                c.itemconfigure(tid, font=(FONT_ZH, pref_title_size, "bold"))
                c.itemconfigure(sid, font=(FONT_ZH, 10))
                c.itemconfigure(sid, state="normal" if (show_sub and self._tab == "prefs") else "hidden")
                if div is not None:
                    c.coords(div, ix1, ry_top + pref_h, ix2, ry_top + pref_h)
                sw_x1, sw_y1, sw_x2, sw_y2 = ix2 - sw_w, rcy - sw_h / 2.0, ix2, rcy + sw_h / 2.0
                self._place_poly(track, sw_x1, sw_y1, sw_x2, sw_y2, sw_h / 2.0)
                is_on = self._get_pref_value(key)
                tx = (sw_x2 - sw_pad - thumb_d) if is_on else (sw_x1 + sw_pad)
                c.coords(thumb, tx, sw_y1 + sw_pad, tx + thumb_d, sw_y1 + sw_pad + thumb_d)
        else:
            # 专注模式：只保留大计时牌，隐藏右侧全部内容
            pass

        # ---- 4. 左栏内容 ----
        top_pad = 24 if not compact else 16
        over_y = body_top + (26 if not compact else 20)
        title_y = body_top + (52 if not compact else 42)
        c.coords(self._id_left_overline, left_inner_x1, over_y)
        c.coords(self._id_rem_badge, left_inner_x2, over_y)
        c.coords(self._id_left_title, left_inner_x1, title_y)
        if compact:
            c.itemconfigure(self._id_left_title, font=(FONT_DISPLAY, 16, "bold"))
            c.itemconfigure(self._id_rem_badge, font=(FONT_DISPLAY, 10, "bold"))
            c.itemconfigure(self._id_left_overline, font=(FONT_LATIN, 7, "normal"))
            zoom_text = "还原" if self._focus_timer_mode else ("赏火" if self._immersive else "放大")
            zoom_w = 66.0
            zoom_h = 25.0
        else:
            c.itemconfigure(self._id_left_title, font=(FONT_DISPLAY, 17, "bold"))
            c.itemconfigure(self._id_rem_badge, font=(FONT_DISPLAY, 11, "bold"))
            c.itemconfigure(self._id_left_overline, font=(FONT_LATIN, 8, "normal"))
            zoom_text = (
                "还原面板" if self._focus_timer_mode else ("赏火模式" if self._immersive else "放大计时")
            )
            zoom_w = 88.0 if self._focus_timer_mode else 83.0
            zoom_h = 28.0
        if self._btn_zoom_timer.text != zoom_text:
            self._set_button_text(self._btn_zoom_timer, zoom_text)
        self._place_button(
            self._btn_zoom_timer,
            left_inner_x2 - zoom_w,
            title_y - zoom_h / 2.0,
            left_inner_x2,
            title_y + zoom_h / 2.0,
            zoom_h / 2.0,
        )

        # 底部操作区
        bottom_pad = 18 if not compact else 12
        focus = m["focus"]
        if focus:
            row_h = 42.0 if not compact else 35.0
            row_y2 = body_bot - bottom_pad
            row_y1 = row_y2 - row_h
            ctrl_w = min(660.0, max(300.0, (left_inner_x2 - left_inner_x1) - 40.0))
            ctrl_x1 = (lx1 + lx2 - ctrl_w) / 2.0
            btn_gap = 10.0
            q_w = (ctrl_w - 3 * btn_gap) / 4.0
            bx = ctrl_x1
            for btn in (self._btn_stand, self._btn_preview, self._btn_pause, self._btn_reset):
                self._place_button(btn, bx, row_y1, bx + q_w, row_y2, 13)
                bx += q_w + btn_gap
            away_y = row_y1 - (15 if not compact else 12)
            bar_y = away_y - (18 if not compact else 15)
            legend_y = bar_y - 16 if not compact else None
            ratio_x1, ratio_x2 = ctrl_x1, ctrl_x1 + ctrl_w
        else:
            row2_h = 34.0 if not compact else 30.0
            row1_h = 42.0 if not compact else 36.0
            row2_y2 = body_bot - bottom_pad
            row2_y1 = row2_y2 - row2_h
            row1_y2 = row2_y1 - (10 if not compact else 7)
            row1_y1 = row1_y2 - row1_h
            half_w = (left_inner_x2 - left_inner_x1 - 9.0) / 2.0
            self._place_button(self._btn_stand, left_inner_x1, row1_y1, left_inner_x1 + half_w, row1_y2, 13)
            self._place_button(self._btn_preview, left_inner_x2 - half_w, row1_y1, left_inner_x2, row1_y2, 13)
            self._place_button(self._btn_pause, left_inner_x1, row2_y1, left_inner_x1 + half_w, row2_y2, 11)
            self._place_button(self._btn_reset, left_inner_x2 - half_w, row2_y1, left_inner_x2, row2_y2, 11)
            away_y = row1_y1 - (15 if not compact else 12)
            bar_y = away_y - (18 if not compact else 15)
            legend_y = bar_y - 16 if not compact else None
            ratio_x1, ratio_x2 = left_inner_x1, left_inner_x2

        self._ratio_geom = (ratio_x1, bar_y, ratio_x2, 6.0)
        self._layout_ratio_bar()
        c.coords(self._id_away, (lx1 + lx2) / 2.0, away_y)
        c.itemconfigure(self._id_away, font=(FONT_ZH, 8))
        if legend_y is not None:
            self._legend_geom = (ratio_x1, ratio_x2, legend_y)
            self._layout_legend()
            for item in (self._id_leg_in_dot, self._id_leg_in, self._id_leg_vid, self._id_leg_vid_dot):
                c.itemconfigure(item, state="normal")
        else:
            self._legend_geom = (ratio_x1, ratio_x2, 0.0)
            for item in (self._id_leg_in_dot, self._id_leg_in, self._id_leg_vid, self._id_leg_vid_dot):
                c.itemconfigure(item, state="hidden")

        # 表盘可用区域
        dial_top = title_y + (28 if not compact else 22)
        dial_bottom = (legend_y - 12) if legend_y is not None else (bar_y - 18)
        area_h = max(120.0, dial_bottom - dial_top)
        area_w = max(120.0, (left_inner_x2 - left_inner_x1) - 10.0)
        dial_cx = (lx1 + lx2) / 2.0
        dial_cy = (dial_top + dial_bottom) / 2.0
        self._dial_area = (dial_cx, dial_cy, area_w, area_h)
        c.coords(self._id_dial_img, dial_cx, dial_cy)
        time_dy, limit_dy, sub_dy = self._dial_text_offsets()
        c.coords(self._id_dial_time_shadow, dial_cx, dial_cy + time_dy + 2.0)
        c.coords(self._id_dial_time, dial_cx, dial_cy + time_dy)
        c.coords(self._id_dial_limit, dial_cx, dial_cy + limit_dy)
        c.coords(self._id_dial_sub, dial_cx, dial_cy + sub_dy)
        c.tag_raise("dial_hit")

        # ---- 5. 舞台（含暮色邀请条 / 沉浸舞台）----
        self._layout_stage(m, left_inner_x1, body_bot)

        # ---- 6. 重绘高清表盘 ----
        if allow_dial_redraw:
            self._commit_dial_resize()

    def _layout_stage(self, m: dict, left_inner_x1: float, body_bot: float) -> None:
        c = self.canvas
        w, h = self._w, self._h
        stage_h = m["stage_h"]
        pad = m["pad"]
        if stage_h <= 0:
            self._set_items_state(self._stage_ids, "hidden")
            return
        self._set_items_state(self._stage_ids, "normal")

        compact_stage = stage_h < 84
        show_overline = stage_h >= 84
        show_title = stage_h >= 44
        show_tagline = stage_h >= 84 and not m["compact"]

        # 舞台上方的文字与按钮
        if show_overline:
            c.coords(self._id_stage_overline, left_inner_x1, h - 66)
            c.coords(self._id_stage_title, left_inner_x1, h - 42)
            c.coords(self._id_stage_tagline, left_inner_x1, h - 20)
            btn_cy = h - 42
            btn_h = 32.0
        else:
            c.coords(self._id_stage_title, left_inner_x1, h - (33 if compact_stage else 29))
            btn_cy = h - (33 if compact_stage else 29)
            btn_h = 30.0
        if not show_overline:
            c.itemconfigure(self._id_stage_overline, state="hidden")
        if not show_title:
            c.itemconfigure(self._id_stage_title, state="hidden")
        if not show_tagline:
            c.itemconfigure(self._id_stage_tagline, state="hidden")

        title = "松间篝火" if self._immersive else "暮色松林"
        if c.itemcget(self._id_stage_title, "text") != title:
            c.itemconfigure(self._id_stage_title, text=title)
        c.itemconfigure(self._id_stage_title, font=(FONT_DISPLAY, 16 if compact_stage else 17, "bold"))
        if show_overline:
            c.itemconfigure(self._id_stage_title, font=(FONT_DISPLAY, 17, "bold"))

        stage_text = "退出沉浸" if self._immersive else "点亮篝火"
        if self._btn_stage.text != stage_text:
            self._set_button_text(self._btn_stage, stage_text, icon="close" if self._immersive else "flame")
        bw = max(92.0, self._button_width(self._btn_stage))
        self._place_button(
            self._btn_stage, w - pad - bw, btn_cy - btn_h / 2, w - pad, btn_cy + btn_h / 2, btn_h / 2
        )
        # 把按钮提到舞台文字之上
        for item_id in self._btn_stage.all_ids():
            c.tag_raise(item_id)
        for item_id in (self._id_stage_overline, self._id_stage_title, self._id_stage_tagline):
            c.tag_raise(item_id)

    def _layout_ratio_bar(self) -> None:
        if self._immersive:
            # 沉浸全屏不绘制构成条，避免刷新时把旧坐标的进度条重新显示出来
            for item in (self._id_ratio_bg, self._id_ratio_in, self._id_ratio_vid):
                self.canvas.itemconfigure(item, state="hidden")
            return
        c = self.canvas
        x1, y, x2, bar_h = self._ratio_geom
        if x2 - x1 < 20:
            return
        y1, y2 = y - bar_h / 2.0, y + bar_h / 2.0
        self._place_poly(self._id_ratio_bg, x1, y1, x2, y2, bar_h / 2.0)
        if self._view_reading:
            # 读书模式：不展示操控/视频构成，改为一条苔藓绿的「读书专注」进度条。
            c.itemconfigure(self._id_ratio_bg, state="normal")
            c.itemconfigure(self._id_ratio_vid, state="hidden")
            c.itemconfigure(self._id_ratio_in, fill="#BFD59F")
            ratio = max(0.0, min(1.0, self._last_reading_sec / max(1.0, self._last_sit_limit)))
            if ratio > 0.0:
                fill_x = x1 + max(2.0, (x2 - x1) * ratio)
                c.itemconfigure(self._id_ratio_in, state="normal")
                self._place_poly(
                    self._id_ratio_in,
                    x1,
                    y1,
                    fill_x,
                    y2,
                    min(bar_h / 2.0, (fill_x - x1) / 2.0),
                )
            else:
                c.itemconfigure(self._id_ratio_in, state="hidden")
            return
        c.itemconfigure(self._id_ratio_bg, state="normal")
        c.itemconfigure(self._id_ratio_in, fill="#93C9AB")
        total = self._last_input_sec + self._last_video_sec
        if total <= 0:
            for item in (self._id_ratio_in, self._id_ratio_vid):
                c.itemconfigure(item, state="hidden")
            return
        c.itemconfigure(self._id_ratio_in, state="normal")
        c.itemconfigure(self._id_ratio_vid, state="normal")
        w = max(1.0, x2 - x1)
        in_x = x1 + w * (self._last_input_sec / total)
        if in_x - x1 >= 1.0:
            self._place_poly(self._id_ratio_in, x1, y1, in_x, y2, min(bar_h / 2.0, (in_x - x1) / 2.0))
        else:
            c.itemconfigure(self._id_ratio_in, state="hidden")
        if self._last_video_sec > 0 and in_x < x2 - 0.5:
            self._place_poly(self._id_ratio_vid, in_x, y1, x2, y2, min(bar_h / 2.0, (x2 - in_x) / 2.0))
        else:
            c.itemconfigure(self._id_ratio_vid, state="hidden")

    def _layout_legend(self) -> None:
        if self._immersive:
            for item in (
                self._id_leg_in_dot,
                self._id_leg_in,
                self._id_leg_vid,
                self._id_leg_vid_dot,
            ):
                self.canvas.itemconfigure(item, state="hidden")
            return
        x1, x2, y = self._legend_geom
        if x2 - x1 < 20 or y <= 0:
            return
        c = self.canvas
        if self._view_reading:
            t1 = f"读书专注 {format_duration_zh(self._last_reading_sec)}"
            t2 = "不检测键鼠与视频"
            c.itemconfigure(self._id_leg_in, text=t1, fill="#D3E5BA")
            c.itemconfigure(self._id_leg_vid, text=t2, fill="#A8B79D")
            c.itemconfigure(self._id_leg_in_dot, fill="#BFD59F", state="normal")
            c.itemconfigure(self._id_leg_vid_dot, state="hidden")
            c.coords(self._id_leg_in_dot, x1 + 3, y - 3, x1 + 9, y + 3)
            c.coords(self._id_leg_in, x1 + 15, y)
            c.coords(self._id_leg_vid, x2, y)
            return
        c.itemconfigure(self._id_leg_in, fill="#B9DCC6")
        c.itemconfigure(self._id_leg_vid, fill="#F2C58F")
        c.itemconfigure(self._id_leg_in_dot, fill="#93C9AB")
        c.itemconfigure(self._id_leg_vid_dot, fill="#E9B574")
        t1 = f"操控电脑 {format_duration_zh(self._last_input_sec)}"
        t2 = f"观看视频 {format_duration_zh(self._last_video_sec)}"
        if c.itemcget(self._id_leg_in, "text") != t1:
            c.itemconfigure(self._id_leg_in, text=t1)
        if c.itemcget(self._id_leg_vid, "text") != t2:
            c.itemconfigure(self._id_leg_vid, text=t2)
        w2 = self._text_width(FONT_ZH, 8, False, t2)
        c.coords(self._id_leg_in_dot, x1 + 3, y - 3, x1 + 9, y + 3)
        c.coords(self._id_leg_in, x1 + 15, y)
        c.coords(self._id_leg_vid, x2, y)
        c.coords(self._id_leg_vid_dot, x2 - w2 - 12, y - 3, x2 - w2 - 6, y + 3)

    def _commit_dial_resize(self) -> None:
        self._dial_resize_job = None
        if not self.is_visible and not self._bg_ready:
            return
        if not self._dial_area:
            return
        cx, cy, avail_w, avail_h = self._dial_area
        if self._immersive:
            target = _immersive_dial_size(self._w, self._h)
        else:
            target = int(min(avail_w, avail_h, 620 if self._focus_timer_mode else 460))
        target = max(152, (target // 8) * 8)
        changed = target != self.dial_size
        if changed:
            self.dial_size = target
            self._apply_dial_fonts()
        self._render_dial_if_needed(self._last_ratio, self._last_accent)
        if changed:
            self._layout(self._w, self._h, allow_dial_redraw=False)

    def _layout_immersive(self, w: int, h: int, allow_dial_redraw: bool) -> None:
        """沉浸全屏：隐藏全部面板/按钮，只保留篝火背景与计时圆圈。"""
        c = self.canvas
        # 文字已烘焙进表盘图层时，Tk 原生文字项保持隐藏；字体文件缺失时
        # （_immersive_text_raster_ok=False）保留它们作为可读的降级路径。
        keep = {self._id_bg, self._id_shade, self._id_dial_img}
        if not self._immersive_text_raster_ok:
            keep.update(
                {
                    self._id_dial_time_shadow,
                    self._id_dial_time,
                    self._id_dial_limit,
                    self._id_dial_sub,
                }
            )
        for item_id in c.find_all():
            c.itemconfigure(item_id, state="normal" if item_id in keep else "hidden")
        self._stage_h = 0
        self._metrics = {"right_w": 0, "stage_h": 0}
        self._dial_area = (w / 2.0, h / 2.0, float(w), float(h))
        self._place_immersive_dial(w, h)
        c.tag_raise("dial_hit")
        if allow_dial_redraw:
            self._commit_dial_resize()

    def _place_immersive_dial(self, w: int, h: int) -> None:
        c = self.canvas
        cx, cy = w / 2.0, h / 2.0
        time_dy, limit_dy, sub_dy = self._dial_text_offsets()
        c.coords(self._id_dial_img, cx, cy)
        c.coords(self._id_dial_time_shadow, cx, cy + time_dy + 2.0)
        c.coords(self._id_dial_time, cx, cy + time_dy)
        c.coords(self._id_dial_limit, cx, cy + limit_dy)
        c.coords(self._id_dial_sub, cx, cy + sub_dy)
        c.tag_raise("dial_hit")

    def _dial_text_offsets(self, dial_size: int | None = None) -> tuple[float, float, float]:
        """按真实字体行高把三行文字整体居中，避免大号时间数字压住目标文字。"""
        d = dial_size or self.dial_size
        if self._dial_text_cache is not None and self._dial_text_cache[0] == d:
            return self._dial_text_cache[1]
        time_size, limit_size, sub_size = _dial_font_sizes(d)
        time_h = self._font(FONT_DISPLAY, time_size, True).metrics("linespace")
        limit_h = self._font(FONT_DISPLAY, limit_size, False).metrics("linespace")
        sub_h = self._font(FONT_ZH, sub_size, True).metrics("linespace")
        gap1 = max(3.0, d * 0.014)
        gap2 = max(2.0, d * 0.010)
        total = time_h + gap1 + limit_h + gap2 + sub_h
        top = -total / 2.0
        offsets = (
            top + time_h / 2.0,
            top + time_h + gap1 + limit_h / 2.0,
            top + time_h + gap1 + limit_h + gap2 + sub_h / 2.0,
        )
        self._dial_text_cache = (d, offsets)
        return offsets

    def _apply_dial_fonts(self) -> None:
        time_size, limit_size, sub_size = _dial_font_sizes(self.dial_size)
        self._dial_text_cache = None
        c = self.canvas
        for item in (self._id_dial_time, self._id_dial_time_shadow):
            c.itemconfigure(item, font=(FONT_DISPLAY, time_size, "bold"))
        c.itemconfigure(self._id_dial_limit, font=(FONT_DISPLAY, limit_size, "normal"))
        c.itemconfigure(self._id_dial_sub, font=(FONT_ZH, sub_size, "bold"))

    def _render_dial_if_needed(self, ratio: float, accent: str) -> None:
        self._last_ratio = ratio
        self._last_accent = accent
        if self._immersive:
            cache_key = (
                True,
                self.dial_size,
                int(round(ratio * 240)),
                accent,
                self._dial_time_text,
                self._dial_limit_text,
                self._dial_sub_text,
                self._dial_sub_color,
            )
        else:
            cache_key = (False, self.dial_size, int(round(ratio * 240)), accent)
        if cache_key != self._dial_cache_key:
            self._dial_cache_key = cache_key
            if self._immersive:
                self._dial_img = self._render_immersive_dial_photo(ratio, accent)
            else:
                self._dial_img = photo_image_fast(
                    render_chronograph_dial_image(
                        size=self.dial_size,
                        progress=ratio,
                        accent_hex=accent,
                        bg_hex=None,
                        track_hex="#2A3D33",
                        ring_width=max(7, min(14, int(round(self.dial_size * 0.026)))),
                        clockwise=True,
                        show_ticks=True,
                        glow_strength=1.2,
                    )
                )
            self.canvas.itemconfigure(self._id_dial_img, image=self._dial_img)

    def _render_immersive_dial_photo(
        self,
        ratio: float,
        accent: str,
        dial_size: int | None = None,
        *,
        time_text: str | None = None,
        limit_text: str | None = None,
        sub_text: str | None = None,
        sub_color: str | None = None,
    ) -> ImageTk.PhotoImage | tk.PhotoImage:
        """沉浸表盘：圆盘 + 刻度环 + Pillow 3× 超采样的三行文字合成一张图。"""
        c = self.canvas
        d = dial_size or self.dial_size
        halo_size = max(16, int(d * 1.26))
        if self._immersive_halo_base is None or self._immersive_halo_base[0] != halo_size:
            self._immersive_halo_base = (halo_size, _render_dial_halo(halo_size))
        dial = render_chronograph_dial_image(
            size=d,
            progress=ratio,
            accent_hex=accent,
            bg_hex=None,
            track_hex="#2A3D33",
            ring_width=max(7, min(14, int(round(d * 0.026)))),
            clockwise=True,
            show_ticks=True,
            glow_strength=1.2,
        )
        composed = self._immersive_halo_base[1].copy()
        offset = ((halo_size - d) // 2, (halo_size - d) // 2)
        composed.alpha_composite(dial, dest=offset)

        # 文字用 FreeType 3x 超采样渲染后合成到圆盘图层上，与背景动画解耦：
        # 每秒只重建一次表盘，12fps 背景仍然走 PhotoImage.paste 的快速路径。
        time_text = self._dial_time_text if time_text is None else time_text
        limit_text = self._dial_limit_text if limit_text is None else limit_text
        sub_text = self._dial_sub_text if sub_text is None else sub_text
        sub_color = self._dial_sub_color if sub_color is None else sub_color
        time_size, limit_size, sub_size = _dial_font_sizes(d)
        time_dy, limit_dy, sub_dy = self._dial_text_offsets(d)
        center = halo_size / 2.0
        text_layer = render_text_layer(
            halo_size,
            halo_size,
            [
                (time_text, FONT_DISPLAY, time_size, True, "#FFF6E6", center, center + time_dy),
                (limit_text, FONT_DISPLAY, limit_size, False, PALETTE["text_muted"], center, center + limit_dy),
                (sub_text, FONT_ZH, sub_size, True, sub_color, center, center + sub_dy),
            ],
            dpi=self._tk_dpi,
            supersample=3,
        )
        self._immersive_text_raster_ok = text_layer is not None
        if text_layer is not None:
            composed = Image.alpha_composite(composed, text_layer)
        # FreeType 字体缺失时回退：保留图层里已有的圆盘与刻度，Tk 原生文字仍会显示。
        try:
            c.itemconfigure(self._id_dial_time_shadow, state="hidden" if self._immersive_text_raster_ok else "normal")
            c.itemconfigure(self._id_dial_time, state="hidden" if self._immersive_text_raster_ok else "normal")
            c.itemconfigure(self._id_dial_limit, state="hidden" if self._immersive_text_raster_ok else "normal")
            c.itemconfigure(self._id_dial_sub, state="hidden" if self._immersive_text_raster_ok else "normal")
        except Exception:
            pass
        return photo_image_fast(composed)

    def _build_immersive_assets(self, mw: int, mh: int) -> dict:
        """在屏幕外准备全屏首帧：动态篝火、合成表盘与四周渐晕。"""
        dial_size = _immersive_dial_size(mw, mh)
        dial_photo = self._render_immersive_dial_photo(
            self._last_ratio,
            self._last_accent,
            dial_size,
            time_text=self._dial_time_text,
            limit_text=self._dial_limit_text,
            sub_text=self._dial_sub_text,
            sub_color=self._dial_sub_color,
        )
        shade = render_scene_shade(
            mw, mh, top_height=120, bottom_height=150, top_alpha=80, bottom_alpha=120
        )
        shade_photo = photo_image_fast(shade)
        anim_ok = False
        try:
            if self._anim is None:
                self._anim = CampfireAnimation()
            frame = self._anim.frame_at(0, (mw, mh))
            bg_photo = ImageTk.PhotoImage(frame)
            anim_ok = True
        except Exception:
            self._anim = None
            still = load_still(POSTER_PATH, (mw, mh), fallback_lit=True)
            bg_photo = ImageTk.PhotoImage(still)
        return {
            "dial_size": dial_size,
            "dial_photo": dial_photo,
            "dial_key": (
                True,
                dial_size,
                int(round(self._last_ratio * 240)),
                self._last_accent,
                self._dial_time_text,
                self._dial_limit_text,
                self._dial_sub_text,
                self._dial_sub_color,
            ),
            "shade_photo": shade_photo,
            "bg_photo": bg_photo,
            "anim_ok": anim_ok,
        }

    def _commit_immersive_assets(self, assets: dict, mw: int, mh: int) -> None:
        """把准备好的全屏素材一次性换上画布，随后立刻切全屏，避免中间帧外露。"""
        c = self.canvas
        self._cancel_anim_job()
        self.dial_size = assets["dial_size"]
        self._dial_img = assets["dial_photo"]
        self._dial_cache_key = assets["dial_key"]
        self._apply_dial_fonts()
        self._shade_photo = assets["shade_photo"]
        self._bg_photo = assets["bg_photo"]
        c.itemconfigure(self._id_bg, image=self._bg_photo)
        c.itemconfigure(self._id_shade, image=self._shade_photo)
        c.itemconfigure(self._id_dial_img, image=self._dial_img)
        if assets["anim_ok"]:
            self._anim_active = True
            self._anim_index = 0
            self._anim_photo = self._bg_photo
            self._anim_photo_size = (mw, mh)
        else:
            self._anim_active = False
            self._anim_photo = None
            self._anim_photo_size = (0, 0)
        self._layout_immersive(mw, mh, allow_dial_redraw=False)
        if self._anim_active:
            self._schedule_anim()

    def _complete_immersive_entry(
        self,
        assets: dict,
        rect: tuple[int, int, int, int],
        veil: tk.Toplevel | None = None,
    ) -> None:
        """在幕布遮挡下一次性完成全屏切换，幕布撤掉后画布已是完整的沉浸画面。"""
        mw, mh = rect[2], rect[3]
        was_withdrawn = self._begin_immersive_window(rect)
        if veil is not None:
            try:
                veil.lift()
            except Exception:
                pass
        self._style_button(self._btn_immersion, **BTN_IMMERSIVE_ACTIVE, icon="flame")
        self._apply_stage_content()
        self._commit_immersive_assets(assets, mw, mh)
        # 幕布还在时保持主窗口非置顶，确保全屏重建期间始终被幕布遮住
        self._finish_immersive_window(was_withdrawn, make_topmost=veil is None)

    def _enter_immersive_now(self, rect: tuple[int, int, int, int]) -> None:
        """不经过渡幕布，直接备好素材并切到沉浸全屏（窗口隐藏或作为兜底时使用）。"""
        mw, mh = rect[2], rect[3]
        assets = self._build_immersive_assets(mw, mh)
        self._w, self._h = mw, mh
        self._complete_immersive_entry(assets, rect)

    def _create_immersion_veil(self, rect: tuple[int, int, int, int]) -> tk.Toplevel:
        """创建覆盖目标显示器的无边框置顶夜幕幕布，初始完全透明。"""
        left, top, mw, mh = rect
        veil = tk.Toplevel(self.root)
        veil.withdraw()
        veil.overrideredirect(True)
        try:
            veil.attributes("-topmost", True)
        except Exception:
            pass
        veil.configure(bg="#0B120F")
        veil.geometry(f"{mw}x{mh}+{left}+{top}")
        canvas = tk.Canvas(
            veil, width=mw, height=mh, bg="#0B120F", highlightthickness=0, bd=0
        )
        canvas.pack(fill="both", expand=True)
        veil.attributes("-alpha", 0.0)
        veil.deiconify()
        veil.lift()
        veil.update_idletasks()
        return veil

    def _fade_veil(
        self,
        veil: tk.Toplevel,
        from_alpha: float,
        to_alpha: float,
        steps: int,
        interval_ms: int,
        on_done: Callable[[], None],
        on_fail: Callable[[], None] | None = None,
    ) -> None:
        """用 smoothstep 渐变幕布透明度；幕布不可用时调用 on_fail 兜底。"""
        def run(index: int) -> None:
            try:
                t = index / steps
                eased = t * t * (3.0 - 2.0 * t)
                veil.attributes("-alpha", from_alpha + (to_alpha - from_alpha) * eased)
            except Exception:
                if on_fail is not None:
                    on_fail()
                return
            if index < steps:
                self.root.after(interval_ms, lambda: run(index + 1))
            else:
                on_done()

        run(1)

    def _show_immersive_curtain(self, rect: tuple[int, int, int, int]) -> None:
        """进入沉浸：先淡入夜幕幕布，在幕布下准备并提交全屏素材，再淡出露出篝火。"""
        mw, mh = rect[2], rect[3]
        try:
            self.root.attributes("-topmost", False)
        except Exception:
            pass
        try:
            veil = self._create_immersion_veil(rect)
        except Exception:
            veil = None

        if veil is None:
            try:
                self._enter_immersive_now(rect)
            except Exception:
                self._rollback_immersive_entry()
                return
            self._immersion_transitioning = False
            return

        def finish() -> None:
            try:
                veil.destroy()
            except Exception:
                pass
            try:
                self.root.attributes("-topmost", True)
                self.root.lift()
                self.root.focus_force()
            except Exception:
                pass
            self._immersion_transitioning = False

        def switch() -> None:
            try:
                assets = self._build_immersive_assets(mw, mh)
                self._w, self._h = mw, mh
                self._complete_immersive_entry(assets, rect, veil)
                veil.lift()
                veil.attributes("-alpha", 1.0)
            except Exception:
                self._rollback_immersive_entry(veil)
                return
            self._fade_veil(veil, 1.0, 0.0, 6, 10, finish, finish)

        self._fade_veil(
            veil,
            0.0,
            1.0,
            4,
            10,
            switch,
            lambda: self._rollback_immersive_entry(veil),
        )

    def _apply_windowed_scene(self) -> None:
        """在幕布遮挡下把沉浸画布还原为普通窗口布局并退出全屏。"""
        self._stop_animation()
        self._immersive = False
        self._style_button(self._btn_immersion, **BTN_IMMERSIVE_IDLE, icon="flame")
        self._apply_stage_content()
        self._restore_scene_items()
        self._w, self._h = self._windowed_size
        self._layout(self._w, self._h, allow_dial_redraw=True)
        self._refresh_scene_chrome(force=True)
        self._leave_immersive_window()

    def _show_windowed_curtain(self, rect: tuple[int, int, int, int]) -> None:
        """退出沉浸：先淡入夜幕幕布遮住全屏窗口重建，再淡出露出普通窗口。"""
        try:
            self.root.attributes("-topmost", False)
        except Exception:
            pass
        try:
            veil = self._create_immersion_veil(rect)
        except Exception:
            veil = None

        if veil is None:
            try:
                self._apply_windowed_scene()
            except Exception:
                pass
            self._immersion_transitioning = False
            return

        def finish() -> None:
            try:
                veil.destroy()
            except Exception:
                pass
            try:
                self.root.lift()
                self.root.focus_force()
            except Exception:
                pass
            self._immersion_transitioning = False

        def switch() -> None:
            try:
                self._apply_windowed_scene()
            except Exception:
                finish()
                return
            try:
                veil.lift()
                veil.attributes("-alpha", 1.0)
                veil.update_idletasks()
            except Exception:
                finish()
                return
            self._fade_veil(veil, 1.0, 0.0, 6, 10, finish, finish)

        self._fade_veil(
            veil,
            0.0,
            1.0,
            4,
            10,
            switch,
            finish,
        )

    def _rollback_immersive_entry(self, veil: tk.Toplevel | None = None) -> None:
        """进入失败时回到普通窗口，避免停在半沉浸状态。"""
        self._immersion_transitioning = False
        self._immersive = False
        self.config.immersive_mode = False
        self._style_button(self._btn_immersion, **BTN_IMMERSIVE_IDLE, icon="flame")
        self._apply_stage_content()
        self._restore_scene_items()
        self._w, self._h = self._windowed_size
        try:
            self._layout(self._w, self._h, allow_dial_redraw=True)
            self._refresh_scene_chrome(force=True)
        except Exception:
            pass
        self._leave_immersive_window()
        if veil is not None:
            try:
                veil.destroy()
            except Exception:
                pass
        try:
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass
        try:
            self.on_save_config(self.config, self._autostart_enabled)
        except Exception:
            pass

    # =========================================================================
    # 交互与设置同步
    # =========================================================================
    def _toggle_focus_timer(self) -> None:
        if self._immersive:
            # 沉浸全屏只保留篝火与计时圆圈，不切换面板
            return
        self._focus_timer_mode = not self._focus_timer_mode
        c = self.canvas
        if self._focus_timer_mode:
            self._set_items_state(self._right_panel_ids, "hidden")
            self._set_items_state(self._timing_ids, "hidden")
            self._set_items_state(self._prefs_ids, "hidden")
            self._style_button(self._btn_zoom_timer, **BTN_TAB_ACTIVE)
        else:
            self._set_items_state(self._right_panel_ids, "normal")
            self._set_items_state(self._timing_ids, "normal" if self._tab == "timing" else "hidden")
            self._set_items_state(self._prefs_ids, "normal" if self._tab == "prefs" else "hidden")
            self._style_button(self._btn_zoom_timer, **BTN_QUIET)
        self._layout(self._w, self._h, allow_dial_redraw=True)
        self._show_toast("已进入专注大计时" if self._focus_timer_mode else "已还原双栏面板", PALETTE["amber_text"], 1600)

    def _switch_tab(self, tab_key: str) -> None:
        if tab_key == self._tab:
            return
        self._tab = tab_key
        self._sync_tab_visuals()
        is_timing = tab_key == "timing"
        self._set_items_state(self._timing_ids, "normal" if is_timing else "hidden")
        self._set_items_state(self._prefs_ids, "hidden" if is_timing else "normal")
        self._layout(self._w, self._h, allow_dial_redraw=False)

    def _sync_tab_visuals(self) -> None:
        is_timing = self._tab == "timing"
        if is_timing:
            self._style_button(self._btn_tab_timing, **BTN_TAB_ACTIVE, icon="sliders")
            self._style_button(self._btn_tab_prefs, **BTN_TAB_IDLE, icon="leaf")
        else:
            self._style_button(self._btn_tab_timing, **BTN_TAB_IDLE, icon="sliders")
            self._style_button(self._btn_tab_prefs, **BTN_TAB_ACTIVE, icon="leaf")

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
            "reading_mode": self.config.reading_mode,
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
        if key == "reading_mode":
            # 三处入口（顶部药丸 / 偏好开关 / 托盘）走同一条状态同步路径。
            self.set_reading_mode(not bool(self.config.reading_mode), announce=True)
            return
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
            self._style_button(pb, **(BTN_PILL_SEL if is_sel else BTN_PILL_IDLE))

        for key, _num_id, _tid, _sid, track, _div, _track_unused, thumb in self._pref_rows:
            is_on = self._get_pref_value(key)
            c.itemconfigure(
                track,
                fill="#7DB698" if is_on else "#26372E",
                outline="#B6E0C8" if is_on else "#3A5043",
            )
            c.itemconfigure(thumb, fill="#FFF8EA" if is_on else "#BEC6B5")
            c.tag_raise(thumb)

    def _sync_reading_visuals(self) -> None:
        """同步读书模式药丸与开关的激活样式（不触碰计时或持久化）。"""
        enabled = bool(getattr(self.config, "reading_mode", False))
        self._style_button(
            self._btn_reading,
            **(BTN_READING_ACTIVE if enabled else BTN_READING_IDLE),
            icon="book",
        )

    def _toggle_reading_mode(self) -> None:
        self.set_reading_mode(not bool(self.config.reading_mode), announce=True)

    def set_reading_mode(self, enabled: bool, *, save: bool = True, announce: bool = False) -> None:
        """开启/关闭读书模式；主面板、偏好开关与托盘统一调用此方法。"""
        enabled = bool(enabled)
        if enabled == bool(self.config.reading_mode):
            self._sync_reading_visuals()
            return
        self.config.reading_mode = enabled
        self._view_reading = enabled
        self._sync_reading_visuals()
        if self._last_view is not None:
            view = self._last_view
            view.reading_mode = enabled
            if view.mode in (TrackerMode.MONITORING, TrackerMode.SNOOZED):
                if enabled:
                    view.activity = ActivityKind.READING
                    view.activity_detail = "读书模式 · 纯计时"
                elif view.activity == ActivityKind.READING:
                    view.activity = ActivityKind.IDLE
                    view.activity_detail = "已切换常规监控"
            self.refresh(view, self._last_stats or DailyStats())
        else:
            self._layout(self._w, self._h, allow_dial_redraw=False)
        if save:
            self._auto_save()
        if announce:
            self._show_toast(
                "读书模式已开启 · 纯计时" if enabled else "已退出读书模式",
                PALETTE["jade_text"] if enabled else PALETTE["amber_text"],
                2400,
            )

    def _auto_save(self) -> None:
        w, h = self.get_current_window_size()
        self.config.window_width = w
        self.config.window_height = h
        self.config.sanitize()
        self.on_save_config(self.config, self._autostart_enabled)
        self._show_toast("已自动保存", PALETTE["jade_text"], 1600)

    def _show_toast(self, text: str, color: str, duration_ms: int = 2500) -> None:
        # 防止较长提示与「计时规则 / 检测与偏好」标签页按钮重叠。
        # _toast_avail 由真实字体测宽与 Tab 实际右边界推导，缩小窗口时自动收紧。
        avail = max(40.0, float(getattr(self, "_toast_avail", 220.0)))
        max_chars = max(3, int(avail / 10.5))
        clipped = text if len(text) <= max_chars else (text[: max(1, max_chars - 1)] + "…")
        self._toast_text = clipped
        self._toast_color = color
        self.canvas.itemconfigure(self._id_toast, text=clipped, fill=color)
        if self._toast_job:
            try:
                self.root.after_cancel(self._toast_job)
            except Exception:
                pass
        self._toast_job = self.root.after(
            duration_ms,
            lambda: self.canvas.itemconfigure(
                self._id_toast, text="更改自动保存", fill=PALETTE["text_muted"]
            ),
        )

    # =========================================================================
    # 沉浸模式
    # =========================================================================
    def _prepare_immersive_window(
        self,
        vw: int,
        vh: int,
        vx: int,
        vy: int,
        windowed_geometry: str | None = None,
    ) -> tuple[int, int, int, int]:
        """记录原窗口几何与面板状态，并确定沉浸全屏要铺满的显示器。"""
        vw, vh = max(1, int(vw)), max(1, int(vh))
        self._windowed_size = (vw, vh)
        # 直接保存 wm 返回的几何串，退出时才能连同标题栏边框偏移一起精确还原
        self._windowed_geometry = windowed_geometry or f"{vw}x{vh}+{int(vx)}+{int(vy)}"
        try:
            monitors = get_monitors()
        except Exception:
            monitors = []
        rect = _pick_monitor_rect(int(vx), int(vy), vw, vh, monitors)
        self._immersive_rect = rect
        if not self._immersive_item_states:
            self._immersive_item_states = {
                item_id: self.canvas.itemcget(item_id, "state")
                for item_id in self.canvas.find_all()
            }
        return rect

    def _begin_immersive_window(self, rect: tuple[int, int, int, int]) -> bool:
        """发出全屏与置顶请求，暂不刷新事件循环，等待画布一次性换好。"""
        if self._immersive_window_applied:
            return False
        mw, mh = rect[2], rect[3]
        self._immersive_window_applied = True
        self._w, self._h = mw, mh
        was_withdrawn = False
        try:
            was_withdrawn = self.root.state() == "withdrawn"
        except Exception:
            pass
        try:
            self.root.attributes("-topmost", False)
            self.root.attributes("-fullscreen", True)
        except Exception:
            pass
        return was_withdrawn

    def _finish_immersive_window(self, was_withdrawn: bool, make_topmost: bool = True) -> None:
        try:
            self.root.update_idletasks()
            if make_topmost:
                self.root.attributes("-topmost", True)
            if not was_withdrawn:
                self.root.lift()
                self.root.focus_force()
        except Exception:
            pass

    def _activate_immersive_window(self, rect: tuple[int, int, int, int]) -> None:
        if self._immersive_window_applied:
            return
        was_withdrawn = self._begin_immersive_window(rect)
        self._finish_immersive_window(was_withdrawn)

    def _leave_immersive_window(self) -> None:
        if not self._immersive_window_applied:
            return
        self._immersive_window_applied = False
        self._w, self._h = self._windowed_size
        try:
            self.root.attributes("-fullscreen", False)
            self.root.attributes("-topmost", False)
            self.root.overrideredirect(False)
            self.root.geometry(self._windowed_geometry)
            self.root.update_idletasks()
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            apply_dark_titlebar(self.root)
            if self._icon_path and self._icon_path.exists():
                apply_window_icons(self.root, self._icon_path)
        except Exception:
            pass

    def _restore_scene_items(self) -> None:
        """退出沉浸全屏后恢复主面板各区域原有的显隐状态。"""
        c = self.canvas
        for item_id, state in self._immersive_item_states.items():
            try:
                c.itemconfigure(item_id, state=state)
            except Exception:
                pass
        self._immersive_item_states.clear()
        self._set_items_state(self._banner_ids, "normal" if self._banner_visible else "hidden")

    def _apply_stage_content(self) -> None:
        c = self.canvas
        if self._immersive:
            c.itemconfigure(self._id_stage_overline, text="LIVE  ·  沉浸中")
            c.itemconfigure(self._id_stage_title, text="松间篝火")
            c.itemconfigure(self._id_stage_tagline, text="让目光在火光里歇一会儿  ·  Esc 退出")
            c.itemconfigure(self._id_stage_title, fill="#FFF2DD")
            c.itemconfigure(self._id_stage_tagline, fill="#E3D7C4")
            self._style_button(self._btn_stage, **BTN_GHOST, icon="close")
        else:
            c.itemconfigure(self._id_stage_overline, text="DUSK  ·  山野夜营")
            c.itemconfigure(self._id_stage_title, text="暮色松林")
            c.itemconfigure(self._id_stage_tagline, text="点亮篝火，把今天轻轻放下")
            c.itemconfigure(self._id_stage_title, fill="#FFF2DD")
            c.itemconfigure(self._id_stage_tagline, fill="#D8CBB7")
            self._style_button(self._btn_stage, **BTN_IMMERSIVE_IDLE, icon="flame")

    def _toggle_immersion(self) -> None:
        if self._immersion_transitioning:
            return
        self._set_immersion(not self._immersive, save=True, announce=True)

    def _set_immersion(self, enabled: bool, *, save: bool, announce: bool) -> None:
        enabled = bool(enabled)
        if self._immersion_transitioning:
            return
        if enabled == self._immersive:
            return
        if enabled:
            vw, vh = self._w, self._h
            try:
                vx, vy = self.root.winfo_rootx(), self.root.winfo_rooty()
                windowed_geometry = self.root.geometry()
            except Exception:
                vx, vy = 0, 0
                windowed_geometry = None
            if vw < 100 or vh < 100:
                vw, vh = self._windowed_size
            self._immersion_transitioning = True
            try:
                self._immersive = True
                self.config.immersive_mode = True
                rect = self._prepare_immersive_window(vw, vh, vx, vy, windowed_geometry)
                try:
                    withdrawn = self.root.state() == "withdrawn"
                except Exception:
                    withdrawn = False
                if withdrawn:
                    self._enter_immersive_now(rect)
                    self._immersion_transitioning = False
                else:
                    self._show_immersive_curtain(rect)
            except Exception:
                self._rollback_immersive_entry()
                return
        else:
            self.config.immersive_mode = False
            try:
                withdrawn = self.root.state() == "withdrawn"
            except Exception:
                withdrawn = False
            rect = self._immersive_rect or (0, 0, self._w, self._h)
            if withdrawn or not self._immersive_window_applied:
                try:
                    self._apply_windowed_scene()
                except Exception:
                    pass
                self._immersion_transitioning = False
            else:
                self._immersion_transitioning = True
                self._show_windowed_curtain(rect)

        if save:
            self.on_save_config(self.config, self._autostart_enabled)
        if announce:
            self._show_toast(
                "已进入沉浸全屏 · 按 Esc 退出" if enabled else "已退出沉浸全屏",
                PALETTE["amber_text"],
                2200,
            )

    def _on_escape(self, _event=None) -> None:
        if self._immersion_transitioning:
            return
        if self._immersive:
            self._set_immersion(False, save=True, announce=True)
        elif self._focus_timer_mode:
            self._toggle_focus_timer()

    # =========================================================================
    # 对外 API
    # =========================================================================
    def get_current_window_size(self) -> tuple[int, int]:
        if self._immersive:
            return self._windowed_size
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
        txt = f"运行日志占用 {format_bytes(used_bytes)} / {max_mb} MB · 保留 {max_days} 天（自动清理）"
        if txt != self._log_usage_text:
            self._log_usage_text = txt
            self.canvas.itemconfigure(self._id_log_info, text=txt)

    def show_update_banner(self, release: ReleaseInfo) -> None:
        size_hint = f" ({format_bytes(release.asset_size)})" if release.asset_size > 0 else ""
        self._banner_msg = (
            f"发现新版本 {release.tag_name}{size_hint}（当前 v{APP_VERSION}），可在林间一键升级"
        )
        self._banner_btn_text = "一键下载安装"
        self.canvas.itemconfigure(self._id_banner_txt, text=self._banner_msg)
        self.canvas.itemconfigure(self._btn_upd_install.text_id, text=self._banner_btn_text)
        if not self._banner_visible:
            self._banner_visible = True
            self._set_items_state(self._banner_ids, "normal")
            self._layout(self._w, self._h, allow_dial_redraw=True)
            self._refresh_scene_chrome(force=True)

    def set_update_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = min(100, int(downloaded * 100 / total))
            msg = f"正在下载更新安装包 ... {pct}% ({format_bytes(downloaded)} / {format_bytes(total)})"
        else:
            msg = f"正在下载更新安装包 ... {format_bytes(downloaded)}"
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
            self._refresh_scene_chrome(force=True)

    def show_update_toast(self, text: str, is_error: bool = False) -> None:
        self._show_toast(text, PALETTE["rose_text"] if is_error else PALETTE["sky_text"], 3500)

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if not self._immersive:
            apply_dark_titlebar(self.root)
        if self._icon_path and self._icon_path.exists():
            apply_window_icons(self.root, self._icon_path)
        self._layout(self._w, self._h, allow_dial_redraw=True)
        self._refresh_scene_chrome(force=True)
        if self._immersive:
            self._start_animation()

    def hide_to_tray(self) -> None:
        self._stop_animation()
        self.root.withdraw()
        trim_process_memory()

    @property
    def is_visible(self) -> bool:
        try:
            return self.root.state() != "withdrawn"
        except Exception:
            return False

    def refresh(self, view: TrackerViewState, stats: DailyStats) -> None:
        if self._immersion_transitioning:
            # 过渡幕布期间保持画布静止，避免把半成品或中间尺寸画到底层窗口上
            return
        c = self.canvas
        self._last_view = view
        self._last_stats = stats
        reading = bool(view.reading_mode)
        if reading != self._view_reading:
            self._view_reading = reading
            self._sync_reading_visuals()

        # 1. 状态胶囊语义色（监控 / 视频 / 站立 / 暂停）
        mode = view.mode
        if mode == TrackerMode.PAUSED:
            if reading:
                p_txt, p_fg, p_bg, p_bd, p_dot = "读书模式 · 已暂停", "#D9E5C8", "#222B1D", "#6F835C", "#A7B794"
                accent = "#A9B79B"
            else:
                p_txt, p_fg, p_bg, p_bd, p_dot = "监控已暂停", "#C8C6B8", "#17231E", "#3E5045", "#929B8F"
                accent = "#8E9E95"
        elif mode == TrackerMode.ALERTING:
            if reading:
                p_txt, p_fg, p_bg, p_bd, p_dot = "合上书，起身歇一歇", "#FFE2B7", "#2E2418", "#D6A15F", "#FFC888"
            else:
                p_txt, p_fg, p_bg, p_bd, p_dot = "请立刻站立休息", "#FFD8AC", "#2E2118", "#E69A5A", "#FFB875"
            accent = PALETTE["amber_bright"]
        elif mode == TrackerMode.STANDING:
            if reading:
                p_txt, p_fg, p_bg, p_bd, p_dot = "读书休息 · 站立倒计时", "#DCEBC8", "#222C1D", "#829D6B", "#C7DFA7"
                accent = "#BFD59F"
            else:
                p_txt, p_fg, p_bg, p_bd, p_dot = "站立倒计时中", "#C7EDD6", "#172C22", "#6FA98A", "#B9E8CE"
                accent = PALETTE["jade"]
        elif mode == TrackerMode.SNOOZED:
            p_txt = (
                f"读书 · 已推迟 ({format_mmss(view.snooze_remaining)})"
                if reading
                else f"已推迟 ({format_mmss(view.snooze_remaining)})"
            )
            p_fg, p_bg, p_bd, p_dot = (
                ("#E7D5AE", "#2B271B", "#A39065", "#E8CA8D")
                if reading
                else (PALETTE["amber_text"], "#2D2118", PALETTE["amber"], "#FFC082")
            )
            accent = PALETTE["amber"]
        elif reading or view.activity == ActivityKind.READING:
            # 读书模式的柔和护眼配色：夜色苔绿底 + 月桂绿描边 + 暖苔光点。
            p_txt, p_fg, p_bg, p_bd, p_dot = "读书模式 · 纯计时", "#E1EECB", "#24301F", "#8EA773", "#CFE0A9"
            accent = "#C8DBA4"
        elif view.activity == ActivityKind.INPUT:
            p_txt, p_fg, p_bg, p_bd, p_dot = "正在操控电脑", "#B7E2E0", "#132A2B", "#477E7A", "#93D5D1"
            accent = "#F2B477"
        elif view.activity == ActivityKind.VIDEO:
            p_txt = view.activity_detail or "正在观看视频"
            p_fg, p_bg, p_bd, p_dot = PALETTE["amber_text"], "#2D2118", "#B77A4B", "#FFBD7C"
            accent = PALETTE["amber_bright"]
        else:
            p_txt = view.activity_detail or "暂时离开"
            p_fg, p_bg, p_bd, p_dot = "#D4CCBB", "#1A2821", "#405448", "#A1AA9E"
            accent = "#9BA89D"

        status_changed = p_txt != self._status_text
        self._status_text, self._status_fg, self._status_bg = p_txt, p_fg, p_bg
        self._status_bd, self._status_dot = p_bd, p_dot
        c.itemconfigure(self._id_status_bg, fill=p_bg, outline=p_bd)
        c.itemconfigure(self._id_status_txt, fill=p_fg)
        c.itemconfigure(self._id_status_dot, fill=p_dot)
        c.itemconfigure(self._id_status_halo, fill=p_bg)
        if status_changed:
            # _layout 会按胶囊实际可用宽度放入文本并处理超长省略，避免每秒刷新时覆盖它。
            c.itemconfigure(self._id_status_txt, text=p_txt)
            self._layout(self._w, self._h, allow_dial_redraw=False)

        # 2. 表盘与主计时（站立时同步切换为站立倒计时，避免与状态胶囊矛盾）
        standing_mode = mode == TrackerMode.STANDING
        if standing_mode:
            ratio = max(0.0, min(1.0, view.standing_remaining / max(1.0, view.standing_target)))
            clock_seconds = view.standing_remaining
            clock_limit = view.standing_target
        else:
            ratio = min(1.0, view.sitting_seconds / max(1.0, view.sit_limit_seconds))
            clock_seconds = view.sitting_seconds
            clock_limit = view.sit_limit_seconds
        dial_accent = accent
        if mode not in (TrackerMode.PAUSED, TrackerMode.STANDING) and ratio >= 0.85:
            dial_accent = PALETTE["amber_bright"] if reading else PALETTE["rose"]
        if mode == TrackerMode.ALERTING:
            dial_accent = PALETTE["amber_bright"]

        clock_text = format_mmss(clock_seconds)
        limit_text = f"/ {format_mmss(clock_limit)}"
        self._dial_time_text = clock_text
        self._dial_limit_text = limit_text
        c.itemconfigure(self._id_dial_time, text=clock_text)
        c.itemconfigure(self._id_dial_time_shadow, text=clock_text)
        c.itemconfigure(self._id_dial_limit, text=limit_text)
        if standing_mode:
            left_title = "站立休息中"
        elif reading:
            left_title = "本次读书专注"
        else:
            left_title = "本次连续久坐"
        if c.itemcget(self._id_left_title, "text") != left_title:
            c.itemconfigure(self._id_left_title, text=left_title)

        rem = max(0.0, view.sit_limit_seconds - view.sitting_seconds)
        if mode == TrackerMode.PAUSED:
            sub_txt = "已暂停计时"
            top_txt = "读书暂停" if reading else "监控暂停"
        elif mode == TrackerMode.STANDING:
            sub_txt = "站立倒计时中"
            top_txt = f"站立剩余 {format_mmss(view.standing_remaining)}"
        elif mode == TrackerMode.SNOOZED:
            sub_txt = f"推迟剩余 {format_mmss(view.snooze_remaining)}"
            top_txt = sub_txt
        elif reading:
            sub_txt = "读书模式 · 纯计时" if self._immersive else "读书专注中"
            top_txt = f"距提醒 {format_mmss(rem)}"
        elif view.activity in (ActivityKind.IDLE, ActivityKind.LOCKED) and view.away_seconds > 0:
            sub_txt = f"已离开 {format_mmss(view.away_seconds)}"
            top_txt = f"距提醒 {format_mmss(rem)}"
        else:
            sub_txt = "实时累计中"
            top_txt = f"距提醒 {format_mmss(rem)}"

        self._dial_sub_text = sub_txt
        self._dial_sub_color = dial_accent
        c.itemconfigure(self._id_dial_sub, text=sub_txt, fill=dial_accent)
        c.itemconfigure(self._id_rem_badge, text=top_txt, fill=dial_accent)
        # 三行文字状态就绪后再合成表盘；沉浸模式会把文字烘焙进 Pillow 图层，
        # 背景动画每帧只 paste 背景，不会带着旧文字一起刷新。
        self._render_dial_if_needed(ratio, dial_accent)

        # 3. 双色构成条与图例
        self._last_input_sec = view.session_input_seconds
        self._last_video_sec = view.session_video_seconds
        self._last_reading_sec = view.session_reading_seconds
        self._last_sit_limit = float(view.sit_limit_seconds)
        self._layout_ratio_bar()
        self._layout_legend()
        self._breakdown_text = (
            f"操控电脑 {format_duration_zh(view.session_input_seconds)}"
            f"   ·   观看视频 {format_duration_zh(view.session_video_seconds)}"
        )
        if standing_mode:
            c.itemconfigure(
                self._id_away,
                text="慢慢伸展肩颈，喝口水，把呼吸放长",
                fill=PALETTE["jade_text"],
            )
        elif reading:
            c.itemconfigure(
                self._id_away,
                text="读书模式已开启 · 纯粹计时提醒，不检测键鼠与视频",
                fill="#CFE0B2",
            )
        elif view.away_seconds > 0 and view.sitting_seconds > 0:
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

        # 4. 暂停按钮文案与图标
        if mode == TrackerMode.PAUSED:
            pause_lbl = "继续计时" if reading else "恢复监控"
        else:
            pause_lbl = "暂停计时" if reading else "暂停监控"
        if pause_lbl != self._pause_label:
            self._pause_label = pause_lbl
            self._set_button_text(self._btn_pause, pause_lbl, icon="play" if mode == TrackerMode.PAUSED else "pause")
        if mode == TrackerMode.PAUSED:
            self._style_button(self._btn_pause, **BTN_TAB_ACTIVE, icon="play")
        else:
            self._style_button(self._btn_pause, **BTN_GHOST, icon="pause")

        # 5. 今日林间手记
        new_stats = [
            _format_compact(stats.total_active_seconds),
            _format_compact(stats.input_seconds),
            _format_compact(stats.video_seconds),
            f"{stats.completed_breaks} 次",
        ]
        for idx, txt in enumerate(new_stats):
            if txt != self._stat_vals[idx]:
                self._stat_vals[idx] = txt
                c.itemconfigure(self._stat_tiles[idx][1], text=txt)
        break_txt = f"今日已站立 {format_duration_zh(stats.total_break_seconds)}"
        if break_txt != self._break_total_text:
            self._break_total_text = break_txt
            c.itemconfigure(self._id_break_total, text=break_txt)
        today_txt = _today_cn()
        if today_txt != self._today_text:
            self._today_text = today_txt
            c.itemconfigure(self._id_stats_overline, text=f"TODAY  ·  {today_txt}")
