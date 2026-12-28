"""全屏氛围感久坐提醒与站立倒计时覆盖层（松间夜营 Blender 背景 + 细刻度表盘 + 玻璃药丸按钮）。"""

from __future__ import annotations

import math
import random
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from ambient import DUSK_PATH, POSTER_PATH, ambient_asset, cover_image
from tracker import TrackerViewState, format_duration_zh, format_mmss
from ui_kit import (
    FONT_DISPLAY,
    FONT_ZH,
    PALETTE,
    hex_to_rgba,
    render_ambient_backdrop,
    render_chronograph_dial,
    trim_process_memory,
)
from win_monitor import MonitorRect, get_monitors

WELLNESS_TIPS = [
    ("伸展肩颈", "双手举过头顶深吸气拉伸 10 秒，轻柔绕肩放松斜方肌"),
    ("20-20-20 护眼", "望向窗外 6 米以外的远景 20 秒，让睫状肌彻底松弛"),
    ("微步补水", "离开座椅走动几步，喝半杯温水并缓慢踮脚 10 次"),
    ("舒展腰背", "双手叉腰轻轻后仰扩胸，释放久坐带来的腰椎压力"),
]


def _grade_overlay_backdrop(base: Image.Image, width: int, height: int, theme: str) -> Image.Image:
    """在 Blender 静帧上压暗、调色与四角渐晕，保证大字/按钮清晰同时保留营地氛围。"""
    if theme == "countdown":
        tint = (3, 11, 10, 164)
    elif theme == "complete":
        tint = (8, 10, 7, 144)
    else:
        tint = (9, 8, 6, 152)
    overlay = Image.new("RGBA", (width, height), tint)
    out = Image.alpha_composite(base.convert("RGBA"), overlay)

    vw, vh = 96, 64
    vignette = Image.new("RGBA", (vw, vh), (0, 0, 0, 0))
    for y in range(vh):
        for x in range(vw):
            dx = (x / (vw - 1) - 0.5) * 2.0
            dy = (y / (vh - 1) - 0.5) * 2.0
            distance = min(1.0, math.hypot(dx, dy * 0.86) / 1.06)
            alpha = int(134 * (distance**2.15))
            vignette.putpixel((x, y), (4, 8, 7, alpha))
    vignette = vignette.resize((width, height), Image.Resampling.BILINEAR)
    return Image.alpha_composite(out, vignette).convert("RGB")


def _overlay_backdrop(width: int, height: int, theme: str = "alert") -> ImageTk.PhotoImage:
    """优先使用「松间篝火」Blender 海报；资源缺失时回退到程序化氛围背景。"""
    for relative in (POSTER_PATH, DUSK_PATH):
        path = ambient_asset(relative)
        if not path.is_file():
            continue
        try:
            with Image.open(path) as im:
                base = cover_image(im.convert("RGB"), (width, height), Image.Resampling.LANCZOS)
            base = base.filter(ImageFilter.GaussianBlur(radius=max(0.4, width / 2400.0)))
            return ImageTk.PhotoImage(_grade_overlay_backdrop(base, width, height, theme))
        except Exception:
            continue
    return render_ambient_backdrop(width, height, theme)


def _render_soft_disc(size: int, color: tuple[int, int, int] = (6, 12, 10), alpha: int = 184) -> Image.Image:
    """倒计时表盘背后的深色柔边圆盘，像一块被火光包围的圆形墨玉。"""
    ss = 2
    s = max(16, int(size) * ss)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((s * 0.045, s * 0.045, s * 0.955, s * 0.955), fill=(*color, alpha))
    img = img.filter(ImageFilter.GaussianBlur(radius=s * 0.024))
    return img.resize((int(size), int(size)), Image.Resampling.LANCZOS)


def _render_glass_pill(
    width: int,
    height: int,
    radius: int,
    fill_hex: str,
    fill_alpha: int,
    border_hex: str,
    border_alpha: int = 220,
    top_shine: bool = True,
) -> ImageTk.PhotoImage:
    """绘制真正透明抗锯齿的圆角玻璃按钮/徽章贴图，可无痕叠在渐变光晕背景上。"""
    ss = 2
    w, h, r = max(8, int(width * ss)), max(8, int(height * ss)), max(4, int(radius * ss))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    inset = ss
    draw.rounded_rectangle(
        (inset, inset, w - inset - 1, h - inset - 1),
        radius=r,
        fill=hex_to_rgba(fill_hex, fill_alpha),
        outline=hex_to_rgba(border_hex, border_alpha) if border_hex else None,
        width=max(2, int(1.4 * ss)) if border_hex else 0,
    )
    if top_shine:
        draw.line(
            (r, inset + ss, w - r, inset + ss),
            fill=(255, 255, 255, 58),
            width=ss,
        )
    return ImageTk.PhotoImage(img.resize((int(width), int(height)), Image.Resampling.LANCZOS))


def _measure_text(family: str, size: int, bold: bool, text: str) -> tuple[int, int]:
    """用 Tk 实际字体测量文字的像素宽与行高，供倒计时自适应排版使用。"""
    font = tkfont.Font(family=family, size=max(1, int(size)), weight="bold" if bold else "normal")
    return int(font.measure(text)), int(font.metrics("linespace"))


def _fit_countdown_layout(
    dial_size: int, sc: float, tip_text: str
) -> tuple[int, int, int, int, float, int]:
    """找出能完整放进表盘内圈的倒计时字号，并返回数字/提示的排版尺寸。

    返回 ``(timer_size, tip_size, widest_timer_w, timer_h, gap, tip_h)``。
    以 ``88:88`` 作为最宽数字串来选字号，保证倒计时每秒变化时不会突然溢出。
    """
    ring_width = max(11, int(15 * sc))
    inner_r = dial_size * 0.375 - ring_width / 2.0
    usable_r = max(36.0, inner_r * 0.92)
    gap = max(4.0, 6.0 * sc)
    max_size = max(24, int(round(92 * sc)))
    min_size = max(20, int(round(38 * sc)))
    max_tip = max(9, int(round(14 * sc)))
    min_tip = 8
    timer_metrics = {
        s: _measure_text(FONT_DISPLAY, s, True, "88:88") for s in range(min_size, max_size + 1)
    }
    tip_metrics = {
        s: _measure_text(FONT_ZH, s, False, tip_text) for s in range(min_tip, max_tip + 1)
    }
    best: tuple[int, int, int, int, float, int] | None = None
    best_score = -1.0
    for size in range(max_size, min_size - 1, -1):
        w, h = timer_metrics[size]
        if w > usable_r * 1.86 or h > usable_r * 1.5:
            continue
        for tip_size in range(max_tip, min_tip - 1, -1):
            tw, th = tip_metrics[tip_size]
            if tw > usable_r * 1.86:
                continue
            block_h = h + gap + th
            half = block_h / 2.0
            # 整组文字在圆环内垂直居中：上下四个角都必须落在圆心安全圆内。
            if (
                math.hypot(w / 2.0, half) <= usable_r
                and math.hypot(tw / 2.0, half) <= usable_r
                and math.hypot(w / 2.0, block_h - half) <= usable_r
            ):
                score = size + 2.5 * tip_size
                if score > best_score:
                    best = (size, tip_size, w, h, gap, th)
                    best_score = score
                break
    if best is not None:
        return best
    # 兜底：极端字体/尺寸下始终返回可绘制的一组数值，不让倒计时初始化失败。
    w, h = timer_metrics[min_size]
    _tw, th = tip_metrics[min_tip]
    return min_size, min_tip, w, h, gap, th


class _GlassCanvasButton:
    """叠在全屏 Canvas 氛围背景上的真抗锯齿玻璃按钮。"""

    def __init__(
        self,
        canvas: tk.Canvas,
        cx: float,
        cy: float,
        w: float,
        h: float,
        text: str,
        command: Callable[[], None],
        bg: str,
        hover_bg: str,
        fg: str = "#FFFFFF",
        border: str = "",
        hover_border: str = "",
        alpha: int = 235,
        font_size: int = 16,
        bold: bool = True,
        radius: int = 16,
    ) -> None:
        self.canvas = canvas
        self.command = command
        self.tag = f"gbtn_{id(self)}"

        self._img_normal = _render_glass_pill(w, h, radius, bg, alpha, border, 200)
        self._img_hover = _render_glass_pill(
            w, h, radius, hover_bg, min(255, alpha + 18), hover_border or border, 255
        )

        self._img_id = canvas.create_image(cx, cy, image=self._img_normal, tags=(self.tag,))
        self._txt_id = canvas.create_text(
            cx,
            cy,
            text=text,
            fill=fg,
            font=(FONT_ZH, font_size, "bold" if bold else "normal"),
            tags=(self.tag,),
        )
        canvas.tag_bind(self.tag, "<Enter>", self._on_enter)
        canvas.tag_bind(self.tag, "<Leave>", self._on_leave)
        canvas.tag_bind(self.tag, "<Button-1>", self._on_click)

    def _on_enter(self, _e=None) -> None:
        self.canvas.itemconfigure(self._img_id, image=self._img_hover)
        self.canvas.configure(cursor="hand2")

    def _on_leave(self, _e=None) -> None:
        self.canvas.itemconfigure(self._img_id, image=self._img_normal)
        self.canvas.configure(cursor="")

    def _on_click(self, _e=None) -> None:
        self.command()


class FullScreenOverlayManager:
    """管理所有显示器上的全屏醒目提醒、精密站立倒计时与完成庆祝视图。"""

    def __init__(
        self,
        root: tk.Tk,
        on_start_standing: Callable[[int], None],
        on_snooze: Callable[[], None],
        on_change_duration: Callable[[int], None],
        on_extend_standing: Callable[[], None],
        on_finish_early: Callable[[], None],
    ) -> None:
        self.root = root
        self.on_start_standing = on_start_standing
        self.on_snooze = on_snooze
        self.on_change_duration = on_change_duration
        self.on_extend_standing = on_extend_standing
        self.on_finish_early = on_finish_early

        self._windows: list[tk.Toplevel] = []
        self._primary_win: tk.Toplevel | None = None
        self._primary_canvas: tk.Canvas | None = None
        self._secondary_canvases: list[tuple[tk.Canvas, int, int]] = []

        self._stage: str = "hidden"
        self._tip: tuple[str, str] = WELLNESS_TIPS[0]
        self._default_stand_min: int = 2
        self._snooze_min: int = 5
        self._complete_job: str | None = None

        self._primary_size: tuple[int, int] = (1920, 1080)
        self._buttons: list[_GlassCanvasButton] = []
        self._image_refs: list[ImageTk.PhotoImage] = []  # 防止 PhotoImage 被 GC

        # 倒计时动态更新引用
        self._dial_size: int = 440
        self._dial_item_id: int | None = None
        self._dial_img: ImageTk.PhotoImage | None = None
        self._dial_cache_key: tuple[int, str] | None = None
        self._countdown_text_id: int | None = None
        self._warning_banner_ids: list[int] = []
        self._secondary_countdown_ids: list[int] = []

    @property
    def is_visible(self) -> bool:
        return self._stage != "hidden" and bool(self._windows)

    def _ensure_windows(self, multi_monitor: bool) -> None:
        if self._windows:
            return

        monitors: list[MonitorRect] = get_monitors()
        if not multi_monitor:
            monitors = monitors[:1]

        for idx, mon in enumerate(monitors):
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            # 全屏提醒保持完全遮罩，避免桌面窗口文字透出干扰当下休息
            win.attributes("-alpha", 1.0)
            win.configure(bg="#08110F")
            win.geometry(f"{mon.width}x{mon.height}+{mon.left}+{mon.top}")

            canvas = tk.Canvas(
                win,
                width=mon.width,
                height=mon.height,
                bg="#08110F",
                highlightthickness=0,
                bd=0,
            )
            canvas.pack(fill="both", expand=True)

            self._windows.append(win)
            if idx == 0:
                self._primary_win = win
                self._primary_canvas = canvas
                self._primary_size = (mon.width, mon.height)
                self._bind_keys(win)
            else:
                self._secondary_canvases.append((canvas, mon.width, mon.height))

        if self._primary_win:
            self._primary_win.lift()
            self._primary_win.focus_force()

    def _bind_keys(self, win: tk.Toplevel) -> None:
        win.bind("<Return>", self._on_key_confirm)
        win.bind("<space>", self._on_key_confirm)
        win.bind("<Escape>", self._on_key_escape)
        for key, mins in (("1", 1), ("2", 2), ("3", 3), ("5", 5)):
            win.bind(key, lambda _e, m=mins: self._on_key_duration(m))

    def _on_key_confirm(self, _e=None) -> None:
        if self._stage == "alert":
            self.on_start_standing(self._default_stand_min)
        elif self._stage == "complete":
            self.hide()

    def _on_key_escape(self, _e=None) -> None:
        if self._stage == "countdown":
            self.on_finish_early()
        elif self._stage == "complete":
            self.hide()

    def _on_key_duration(self, minutes: int) -> None:
        if self._stage == "alert":
            self.on_start_standing(minutes)
        elif self._stage == "countdown":
            self.on_change_duration(minutes)

    def _cancel_timers(self) -> None:
        if self._complete_job:
            try:
                self.root.after_cancel(self._complete_job)
            except Exception:
                pass
            self._complete_job = None

    def hide(self) -> None:
        self._cancel_timers()
        self._stage = "hidden"
        self._buttons.clear()
        self._image_refs.clear()
        self._warning_banner_ids.clear()
        self._secondary_countdown_ids.clear()
        self._dial_cache_key = None
        for win in self._windows:
            try:
                win.destroy()
            except Exception:
                pass
        self._windows.clear()
        self._primary_win = None
        self._primary_canvas = None
        self._secondary_canvases.clear()
        self._dial_img = None
        trim_process_memory()

    def _keep_img(self, img: ImageTk.PhotoImage) -> ImageTk.PhotoImage:
        self._image_refs.append(img)
        return img

    def show_alert(
        self,
        view: TrackerViewState,
        default_stand_minutes: int,
        snooze_minutes: int,
        multi_monitor: bool,
    ) -> None:
        self._cancel_timers()
        self._default_stand_min = default_stand_minutes
        self._snooze_min = snooze_minutes
        self._tip = random.choice(WELLNESS_TIPS)
        self._stage = "alert"
        self._ensure_windows(multi_monitor)
        self._render_alert(view)

    def _render_alert(self, view: TrackerViewState) -> None:
        if not self._primary_canvas:
            return
        c = self._primary_canvas
        c.delete("all")
        c.unbind("<Button-1>")
        self._buttons.clear()
        self._image_refs.clear()
        self._warning_banner_ids.clear()

        w, h = self._primary_size
        cx, cy = w / 2, h / 2
        sc = max(0.75, min(1.45, h / 1080.0))

        # 松间夜营 · 篝火海报氛围背景
        backdrop = self._keep_img(_overlay_backdrop(w, h, theme="alert"))
        c.create_image(0, 0, anchor="nw", image=backdrop)

        # 顶部精致胶囊标签
        badge_img = self._keep_img(
            _render_glass_pill(360 * sc, 42 * sc, int(21 * sc), "#2B2118", 228, "#C58A55", 230)
        )
        badge_y = cy - 280 * sc
        c.create_image(cx, badge_y, image=badge_img)
        c.create_text(
            cx,
            badge_y,
            text=(
                "松间夜营  ·  读书模式  ·  READ & REST"
                if view.reading_mode
                else "松间夜营  ·  STAND UP & BREATHE"
            ),
            fill=PALETTE["amber_text"],
            font=(FONT_ZH, int(12 * sc), "bold"),
        )

        # 主大标题（远距离一眼醒目）
        sit_mins = max(1, int(round(max(view.sitting_seconds, view.sit_limit_seconds) / 60.0)))
        c.create_text(
            cx,
            cy - 175 * sc,
            text=(
                "合上书页，让肩颈歇一歇"
                if view.reading_mode
                else "站起来，去火边坐一会儿"
            ),
            fill="#FFF4E2",
            font=(FONT_DISPLAY, int(51 * sc), "bold"),
        )

        # 久坐时长强调数字
        c.create_text(
            cx,
            cy - 86 * sc,
            text=(
                f"你已经专注读了 {sit_mins} 分钟"
                if view.reading_mode
                else f"你已经连续久坐 {sit_mins} 分钟"
            ),
            fill=PALETTE["amber_bright"],
            font=(FONT_ZH, int(24 * sc), "bold"),
        )

        # 本次构成玻璃标签条（操控电脑 / 观看视频）
        chips: list[tuple[str, str, str]] = []
        if view.session_reading_seconds >= 15:
            chips.append(
                (
                    f"读书专注  {format_duration_zh(view.session_reading_seconds)}",
                    "#26311F",
                    "#DCEBC6",
                )
            )
        if view.session_input_seconds >= 15:
            chips.append((f"操控电脑  {format_duration_zh(view.session_input_seconds)}", "#142923", "#B9DCC6"))
        if view.session_video_seconds >= 15:
            chips.append((f"观看视频  {format_duration_zh(view.session_video_seconds)}", "#2D2118", "#F5C895"))
        if view.snooze_count > 0:
            chips.append((f"已推迟 {view.snooze_count} 次", "#301E19", PALETTE["rose_text"]))
        if not chips:
            chips.append(
                (
                    "读书模式 · 纯计时" if view.reading_mode else "持续专注用屏中 · 建议立即放松",
                    "#24301F" if view.reading_mode else "#18231E",
                    "#DCEBC6" if view.reading_mode else PALETTE["text_secondary"],
                )
            )

        chip_y = cy - 22 * sc
        chip_w = 220 * sc
        chip_h = 36 * sc
        chip_gap = 14 * sc
        total_cw = len(chips) * chip_w + (len(chips) - 1) * chip_gap
        start_cx = cx - total_cw / 2 + chip_w / 2
        for idx, (label, cbg, cfg) in enumerate(chips):
            x = start_cx + idx * (chip_w + chip_gap)
            cimg = self._keep_img(_render_glass_pill(chip_w, chip_h, int(18 * sc), cbg, 218, "#4A5A4C", 180, False))
            c.create_image(x, chip_y, image=cimg)
            c.create_text(x, chip_y, text=label, fill=cfg, font=(FONT_ZH, int(12 * sc), "bold"))

        # 护眼拉伸微卡片
        tip_title, tip_body = self._tip
        card_w, card_h = 620 * sc, 72 * sc
        card_y = cy + 52 * sc
        card_img = self._keep_img(
            _render_glass_pill(card_w, card_h, int(16 * sc), "#0E1813", 224, "#3A5042", 210)
        )
        c.create_image(cx, card_y, image=card_img)
        c.create_text(
            cx,
            card_y - 13 * sc,
            text=f"✦ 本次休息建议 · {tip_title}",
            fill=PALETTE["jade_text"],
            font=(FONT_ZH, int(12 * sc), "bold"),
        )
        c.create_text(
            cx,
            card_y + 14 * sc,
            text=tip_body,
            fill="#E1D7C5",
            font=(FONT_ZH, int(13 * sc), "normal"),
        )

        # 主 CTA 大按钮（暖橙火光药丸）
        self._buttons.append(
            _GlassCanvasButton(
                c,
                cx,
                cy + 154 * sc,
                460 * sc,
                74 * sc,
                f"我站起来了 · 开始 {self._default_stand_min} 分钟倒计时",
                command=lambda: self.on_start_standing(self._default_stand_min),
                bg="#EE9B5C",
                hover_bg="#FFB374",
                fg="#24140A",
                border="#FFD4A5",
                hover_border="#FFE7CA",
                alpha=250,
                font_size=int(19 * sc),
                bold=True,
                radius=int(20 * sc),
            )
        )

        # 快捷时长选项：1 / 2 / 3 / 5 分钟
        durations = [1, 2, 3, 5]
        pill_w, pill_h, gap = 104 * sc, 44 * sc, 16 * sc
        tot = len(durations) * pill_w + (len(durations) - 1) * gap
        sx = cx - tot / 2 + pill_w / 2
        ry = cy + 236 * sc
        for idx, mins in enumerate(durations):
            is_def = mins == self._default_stand_min
            self._buttons.append(
                _GlassCanvasButton(
                    c,
                    sx + idx * (pill_w + gap),
                    ry,
                    pill_w,
                    pill_h,
                    f"{mins} 分钟",
                    command=lambda m=mins: self.on_start_standing(m),
                    bg="#3A2A1A" if is_def else "#17241E",
                    hover_bg="#4A3622" if is_def else "#22342A",
                    fg="#FFD6A7" if is_def else "#D7CEBB",
                    border="#B57B4A" if is_def else "#34483C",
                    alpha=230,
                    font_size=int(13 * sc),
                    bold=is_def,
                    radius=int(13 * sc),
                )
            )

        # 推迟按钮
        self._buttons.append(
            _GlassCanvasButton(
                c,
                cx,
                cy + 306 * sc,
                220 * sc,
                40 * sc,
                f"稍后 {self._snooze_min} 分钟再提醒",
                command=self.on_snooze,
                bg="#15231D",
                hover_bg="#203328",
                fg="#C8C0AD",
                border="#30453A",
                alpha=200,
                font_size=int(12 * sc),
                bold=False,
                radius=int(12 * sc),
            )
        )

        c.create_text(
            cx,
            h - 38 * sc,
            text="快捷键：Enter / 空格 立即站立  ·  数字键 1 / 2 / 3 / 5 快速启动对应倒计时",
            fill="#B5AD9C",
            font=(FONT_ZH, int(11 * sc), "normal"),
        )

        # 副屏同步氛围提醒
        self._secondary_countdown_ids.clear()
        for sc_canvas, sw, sh in self._secondary_canvases:
            sc_canvas.delete("all")
            s_bg = self._keep_img(_overlay_backdrop(sw, sh, theme="alert"))
            sc_canvas.create_image(0, 0, anchor="nw", image=s_bg)
            ssc = max(0.75, min(1.45, sh / 1080.0))
            sc_canvas.create_text(
                sw / 2,
                sh / 2 - 42 * ssc,
                text="合上书页，让肩颈歇一歇" if view.reading_mode else "站起来，去火边坐一会儿",
                fill="#FFF4E2",
                font=(FONT_DISPLAY, int(52 * ssc), "bold"),
            )
            sc_canvas.create_text(
                sw / 2,
                sh / 2 + 44 * ssc,
                text=(
                    f"已专注读书 {sit_mins} 分钟 · 请在主屏幕开始倒计时"
                    if view.reading_mode
                    else f"已连续久坐 {sit_mins} 分钟 · 请在主屏幕开始倒计时"
                ),
                fill=PALETTE["amber_text"], font=(FONT_ZH, int(22 * ssc), "bold"),
            )

    def show_countdown(
        self,
        view: TrackerViewState,
        multi_monitor: bool,
        pause_on_activity: bool,
    ) -> None:
        self._cancel_timers()
        self._stage = "countdown"
        self._ensure_windows(multi_monitor)
        self._render_countdown_frame(view, pause_on_activity)

    def _render_countdown_frame(
        self,
        view: TrackerViewState,
        pause_on_activity: bool,
    ) -> None:
        if not self._primary_canvas:
            return
        c = self._primary_canvas
        c.delete("all")
        c.unbind("<Button-1>")
        self._buttons.clear()
        self._image_refs.clear()
        self._warning_banner_ids.clear()
        self._dial_cache_key = None

        w, h = self._primary_size
        cx, cy = w / 2, h / 2
        sc = max(0.75, min(1.45, h / 1080.0))

        # 松间夜营 · 篝火海报氛围背景（倒计时阶段调冷、更沉静）
        backdrop = self._keep_img(_overlay_backdrop(w, h, theme="countdown"))
        c.create_image(0, 0, anchor="nw", image=backdrop)

        # 顶部胶囊
        badge_img = self._keep_img(
            _render_glass_pill(360 * sc, 42 * sc, int(21 * sc), "#172C22", 228, "#6FA98A", 225)
        )
        c.create_image(cx, cy - 325 * sc, image=badge_img)
        c.create_text(
            cx,
            cy - 325 * sc,
            text=(
                "读书休息中  ·  REST YOUR EYES"
                if view.reading_mode
                else "站立休息中  ·  STRETCH & BREATHE"
            ),
            fill=PALETTE["jade_text"],
            font=(FONT_ZH, int(13 * sc), "bold"),
        )

        # 3x 超采样超大精密倒计时表盘
        self._dial_size = int(430 * sc)
        ring_cy = cy - 46 * sc
        ring_width = max(11, int(15 * sc))
        halo = _render_soft_disc(int(self._dial_size * 1.12), (5, 11, 9), 188)
        c.create_image(cx, ring_cy, image=self._keep_img(ImageTk.PhotoImage(halo)))
        progress = view.standing_remaining / view.standing_target if view.standing_target > 0 else 0.0
        accent = PALETTE["amber"] if (view.standing_warning and pause_on_activity) else PALETTE["jade_bright"]
        self._dial_img = render_chronograph_dial(
            size=self._dial_size,
            progress=progress,
            accent_hex=accent,
            bg_hex=None,
            track_hex="#2B4237",
            ring_width=ring_width,
            clockwise=False,
            show_ticks=True,
            glow_strength=1.15,
        )
        self._dial_cache_key = (int(round(progress * 360)), accent)
        self._dial_item_id = c.create_image(cx, ring_cy, image=self._dial_img)

        # 思源宋体数字 + 目标提示：按 Tk 实际字体宽度测量，自动缩放到圆环内，
        # 并作为一整组在圆环内垂直居中（小屏幕/高 DPI 都不会溢出或互相压叠）。
        target_min = max(1, int(round(view.standing_target / 60.0)))
        tip_title, _tip_body = self._tip
        tip_text = f"目标站立 {target_min} 分钟  ·  {tip_title}"
        (
            timer_size,
            tip_size,
            _widest_w,
            timer_h,
            tip_gap,
            tip_h,
        ) = _fit_countdown_layout(self._dial_size, sc, tip_text)
        self._countdown_font_size = timer_size
        block_h = timer_h + tip_gap + tip_h
        block_top = ring_cy - block_h / 2.0
        self._countdown_text_id = c.create_text(
            cx,
            block_top + timer_h / 2.0,
            text=format_mmss(view.standing_remaining),
            fill="#FFF6E6",
            font=(FONT_DISPLAY, timer_size, "bold"),
        )
        c.create_text(
            cx,
            block_top + timer_h + tip_gap + tip_h / 2.0,
            text=tip_text,
            fill=PALETTE["jade_text"],
            font=(FONT_ZH, tip_size, "normal"),
        )

        # 防偷懒键鼠提示胶囊
        warn_y = cy + 204 * sc
        if view.reading_mode:
            # 读书模式是纯粹站立倒计时：不读取键鼠，也不出现防偷懒警告。
            warn_msg = "读书模式 · 纯粹倒计时，不用再盯着键鼠操作"
            pause_on_activity = False
        else:
            warn_msg = (
                "⚠ 检测到键鼠操作，倒计时已暂停，请先离开座位活动一下"
                if pause_on_activity
                else "⚠ 检测到键鼠操作，建议先离开座位好好放松两分钟哦"
            )
        warn_img = self._keep_img(
            _render_glass_pill(560 * sc, 42 * sc, int(14 * sc), "#2D2118", 238, "#B57B4A", 240)
        )
        wb_bg = c.create_image(
            cx, warn_y, image=warn_img, state="normal" if view.standing_warning else "hidden"
        )
        wb_txt = c.create_text(
            cx,
            warn_y,
            text=warn_msg,
            fill="#FFE6C7",
            font=(FONT_ZH, int(13 * sc), "bold"),
            state="normal" if view.standing_warning else "hidden",
        )
        self._warning_banner_ids = [wb_bg, wb_txt]

        # 底部悬浮切换栏（1/2/3/5 分钟 + 延长 1 分钟）
        row_y = cy + 276 * sc
        durations = [1, 2, 3, 5]
        pill_w, pill_h, gap, ext_w = 102 * sc, 44 * sc, 14 * sc, 118 * sc
        tot = len(durations) * pill_w + ext_w + len(durations) * gap
        cur_x = cx - tot / 2 + pill_w / 2
        for mins in durations:
            is_cur = abs(view.standing_target - mins * 60) < 1.0
            self._buttons.append(
                _GlassCanvasButton(
                    c,
                    cur_x,
                    row_y,
                    pill_w,
                    pill_h,
                    f"{mins} 分钟",
                    command=lambda m=mins: self.on_change_duration(m),
                    bg="#22382D" if is_cur else "#13221C",
                    hover_bg="#2E4B3C" if is_cur else "#1C3027",
                    fg="#D9EEE1" if is_cur else "#CFD5C8",
                    border="#7FB596" if is_cur else "#2C4236",
                    alpha=230,
                    font_size=int(13 * sc),
                    bold=is_cur,
                    radius=int(13 * sc),
                )
            )
            cur_x += pill_w + gap

        self._buttons.append(
            _GlassCanvasButton(
                c,
                cur_x + (ext_w - pill_w) / 2,
                row_y,
                ext_w,
                pill_h,
                "+1 分钟",
                command=self.on_extend_standing,
                bg="#2B2118",
                hover_bg="#3B2C1F",
                fg="#FFD3A5",
                border="#8A6542",
                alpha=235,
                font_size=int(13 * sc),
                bold=True,
                radius=int(13 * sc),
            )
        )

        self._buttons.append(
            _GlassCanvasButton(
                c,
                cx,
                cy + 344 * sc,
                210 * sc,
                40 * sc,
                "提前结束休息 (Esc)",
                command=self.on_finish_early,
                bg="#0F1A15",
                hover_bg="#192A22",
                fg="#C8C0AD",
                border="#2D4136",
                alpha=200,
                font_size=int(12 * sc),
                bold=False,
                radius=int(12 * sc),
            )
        )

        # 副屏同步超大倒计时
        self._secondary_countdown_ids.clear()
        for sc_canvas, sw, sh in self._secondary_canvases:
            sc_canvas.delete("all")
            s_bg = self._keep_img(_overlay_backdrop(sw, sh, theme="countdown"))
            sc_canvas.create_image(0, 0, anchor="nw", image=s_bg)
            ssc = max(0.75, min(1.45, sh / 1080.0))
            sc_canvas.create_text(
                sw / 2,
                sh / 2 - 96 * ssc,
                text="读书休息 · 站立倒计时" if view.reading_mode else "站立休息倒计时",
                fill=PALETTE["jade_text"], font=(FONT_DISPLAY, int(30 * ssc), "bold"),
            )
            tid = sc_canvas.create_text(
                sw / 2, sh / 2 + 20 * ssc, text=format_mmss(view.standing_remaining),
                fill="#FFF6E6", font=(FONT_DISPLAY, int(98 * ssc), "bold"),
            )
            self._secondary_countdown_ids.append(tid)

    def update_countdown(self, view: TrackerViewState, pause_on_activity: bool) -> None:
        if self._stage != "countdown" or not self._primary_canvas:
            return
        c = self._primary_canvas
        mmss = format_mmss(view.standing_remaining)

        if self._countdown_text_id is not None:
            c.itemconfigure(self._countdown_text_id, text=mmss)

        progress = view.standing_remaining / view.standing_target if view.standing_target > 0 else 0.0
        accent = PALETTE["amber"] if (view.standing_warning and pause_on_activity) else PALETTE["jade_bright"]
        key = (int(round(progress * 360)), accent)
        if self._dial_item_id is not None and key != self._dial_cache_key:
            self._dial_cache_key = key
            sc = max(0.75, min(1.45, self._primary_size[1] / 1080.0))
            self._dial_img = render_chronograph_dial(
                size=self._dial_size,
                progress=progress,
                accent_hex=accent,
                bg_hex=None,
                track_hex="#2B4237",
                ring_width=max(11, int(15 * sc)),
                clockwise=False,
                show_ticks=True,
                glow_strength=1.15,
            )
            c.itemconfigure(self._dial_item_id, image=self._dial_img)

        warn_state = "normal" if view.standing_warning else "hidden"
        for item_id in self._warning_banner_ids:
            c.itemconfigure(item_id, state=warn_state)

        for (sc_canvas, _sw, _sh), tid in zip(self._secondary_canvases, self._secondary_countdown_ids):
            sc_canvas.itemconfigure(tid, text=mmss)

    def show_complete(self, next_sit_minutes: int, reading_mode: bool = False) -> None:
        self._cancel_timers()
        self._stage = "complete"
        if not self._primary_canvas:
            self.hide()
            return

        c = self._primary_canvas
        c.delete("all")
        self._buttons.clear()
        self._image_refs.clear()

        w, h = self._primary_size
        cx, cy = w / 2, h / 2
        sc = max(0.75, min(1.45, h / 1080.0))

        backdrop = self._keep_img(_overlay_backdrop(w, h, theme="complete"))
        c.create_image(0, 0, anchor="nw", image=backdrop)

        # 抗锯齿暖金完成徽章
        badge_sz = int(144 * sc)
        ss = 3
        b_img = Image.new("RGBA", (badge_sz * ss, badge_sz * ss), (0, 0, 0, 0))
        bd = ImageDraw.Draw(b_img)
        bd.ellipse(
            (4 * ss, 4 * ss, badge_sz * ss - 4 * ss, badge_sz * ss - 4 * ss),
            fill=(238, 155, 92, 255),
            outline=(255, 227, 188, 235),
            width=4 * ss,
        )
        b_tk = self._keep_img(ImageTk.PhotoImage(b_img.resize((badge_sz, badge_sz), Image.Resampling.LANCZOS)))
        c.create_image(cx, cy - 125 * sc, image=b_tk)
        c.create_text(
            cx, cy - 125 * sc, text="✓", fill="#24140A", font=(FONT_ZH, int(58 * sc), "bold")
        )

        c.create_text(
            cx,
            cy + 20 * sc,
            text="这一章读完，身心都歇好了" if reading_mode else "休息完成，身心都暖了起来",
            fill="#FFF4E2",
            font=(FONT_DISPLAY, int(43 * sc), "bold"),
        )
        c.create_text(
            cx,
            cy + 94 * sc,
            text=(
                f"已自动开启下一轮 {next_sit_minutes} 分钟读书计时"
                if reading_mode
                else f"已自动开启下一轮 {next_sit_minutes} 分钟节律监控"
            ),
            fill=PALETTE["jade_text"], font=(FONT_ZH, int(19 * sc), "normal"),
        )
        c.bind("<Button-1>", lambda _e: self.hide())

        for sc_canvas, sw, sh in self._secondary_canvases:
            sc_canvas.delete("all")
            s_bg = self._keep_img(_overlay_backdrop(sw, sh, theme="complete"))
            sc_canvas.create_image(0, 0, anchor="nw", image=s_bg)
            ssc = max(0.75, min(1.45, sh / 1080.0))
            sc_canvas.create_text(
                sw / 2, sh / 2, text="读书休息完成！" if reading_mode else "休息完成！",
                fill=PALETTE["jade_text"], font=(FONT_DISPLAY, int(54 * ssc), "bold"),
            )

        self._complete_job = self.root.after(2600, self.hide)
