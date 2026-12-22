"""全屏氛围感久坐提醒与站立倒计时覆盖层（径向光晕背景 + 3x 超采样精密表盘 + 抗锯齿玻璃按钮）。"""

from __future__ import annotations

import random
import tkinter as tk
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

from mac_ui import activate_macos_app, configure_overlay_window
from platform_support import IS_MACOS, tk_geometry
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
from system_monitor import MonitorRect, get_monitors

WELLNESS_TIPS = [
    ("伸展肩颈", "双手举过头顶深吸气拉伸 10 秒，轻柔绕肩放松斜方肌"),
    ("20-20-20 护眼", "望向窗外 6 米以外的远景 20 秒，让睫状肌彻底松弛"),
    ("微步补水", "离开座椅走动几步，喝半杯温水并缓慢踮脚 10 次"),
    ("舒展腰背", "双手叉腰轻轻后仰扩胸，释放久坐带来的腰椎压力"),
]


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
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        for idx, mon in enumerate(monitors):
            win = tk.Toplevel(self.root)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            # macOS 上 Tk 的 -alpha 与原生高 level 窗口组合会明显透出桌面，保持完全不透明更清晰
            win.attributes("-alpha", 1.0 if IS_MACOS else 0.96)
            win.configure(bg="#0D0E12")
            title = f"StandUpReminderOverlay{idx}"
            win.title(title)
            if IS_MACOS:
                win.geometry(
                    tk_geometry(mon.left, mon.top, mon.width, mon.height, screen_w, screen_h)
                )
            else:
                # Windows Tk 通过 "+-1920" 形式把负坐标原样交给窗口管理器
                win.geometry(f"{mon.width}x{mon.height}+{mon.left}+{mon.top}")

            canvas = tk.Canvas(
                win,
                width=mon.width,
                height=mon.height,
                bg="#0D0E12",
                highlightthickness=0,
                bd=0,
            )
            canvas.pack(fill="both", expand=True)
            win.update_idletasks()
            win.deiconify()
            win.update_idletasks()
            if IS_MACOS:
                configure_overlay_window(win, title, mon, screen_h, make_key=False)

            self._windows.append(win)
            if idx == 0:
                self._primary_win = win
                self._primary_canvas = canvas
                self._primary_size = (mon.width, mon.height)
                self._bind_keys(win)
            else:
                self._secondary_canvases.append((canvas, mon.width, mon.height))

        if self._primary_win:
            if IS_MACOS:
                activate_macos_app()
                configure_overlay_window(
                    self._primary_win,
                    "StandUpReminderOverlay0",
                    monitors[0],
                    screen_h,
                    make_key=True,
                )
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

        # 暖琥珀夕阳氛围光晕背景
        backdrop = self._keep_img(render_ambient_backdrop(w, h, theme="alert"))
        c.create_image(0, 0, anchor="nw", image=backdrop)

        # 顶部精致胶囊标签
        badge_img = self._keep_img(
            _render_glass_pill(310 * sc, 42 * sc, int(21 * sc), "#2E1A10", 220, "#F97316", 220)
        )
        badge_y = cy - 280 * sc
        c.create_image(cx, badge_y, image=badge_img)
        c.create_text(
            cx,
            badge_y,
            text="久坐节律提醒  ·  STAND UP",
            fill=PALETTE["amber_text"],
            font=(FONT_ZH, int(13 * sc), "bold"),
        )

        # 主大标题（远距离一眼醒目）
        sit_mins = max(1, int(round(max(view.sitting_seconds, view.sit_limit_seconds) / 60.0)))
        c.create_text(
            cx,
            cy - 175 * sc,
            text="请立刻站起来活动一下",
            fill="#FFFFFF",
            font=(FONT_ZH, int(56 * sc), "bold"),
        )

        # 久坐时长强调数字
        c.create_text(
            cx,
            cy - 86 * sc,
            text=f"你已经连续久坐 {sit_mins} 分钟",
            fill=PALETTE["amber_bright"],
            font=(FONT_ZH, int(26 * sc), "bold"),
        )

        # 本次构成玻璃标签条（操控电脑 / 观看视频）
        chips: list[tuple[str, str, str]] = []
        if view.session_input_seconds >= 15:
            chips.append((f"操控电脑  {format_duration_zh(view.session_input_seconds)}", "#0E2536", PALETTE["sky_text"]))
        if view.session_video_seconds >= 15:
            chips.append((f"观看视频  {format_duration_zh(view.session_video_seconds)}", "#2E1A10", PALETTE["amber_text"]))
        if view.snooze_count > 0:
            chips.append((f"已推迟 {view.snooze_count} 次", "#2D141C", PALETTE["rose_text"]))
        if not chips:
            chips.append(("持续专注用屏中 · 建议立即放松", "#1A1D25", PALETTE["text_secondary"]))

        chip_y = cy - 22 * sc
        chip_w = 220 * sc
        chip_h = 36 * sc
        chip_gap = 14 * sc
        total_cw = len(chips) * chip_w + (len(chips) - 1) * chip_gap
        start_cx = cx - total_cw / 2 + chip_w / 2
        for idx, (label, cbg, cfg) in enumerate(chips):
            x = start_cx + idx * (chip_w + chip_gap)
            cimg = self._keep_img(_render_glass_pill(chip_w, chip_h, int(18 * sc), cbg, 210, "#343B4C", 180, False))
            c.create_image(x, chip_y, image=cimg)
            c.create_text(x, chip_y, text=label, fill=cfg, font=(FONT_ZH, int(12 * sc), "bold"))

        # 护眼拉伸微卡片
        tip_title, tip_body = self._tip
        card_w, card_h = 620 * sc, 72 * sc
        card_y = cy + 52 * sc
        card_img = self._keep_img(
            _render_glass_pill(card_w, card_h, int(16 * sc), "#14161C", 215, "#2C3240", 200)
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
            fill="#D1D5DB",
            font=(FONT_ZH, int(13 * sc), "normal"),
        )

        # 主 CTA 大按钮（发光翠绿药丸）
        self._buttons.append(
            _GlassCanvasButton(
                c,
                cx,
                cy + 154 * sc,
                460 * sc,
                74 * sc,
                f"我站起来了 · 开始 {self._default_stand_min} 分钟倒计时",
                command=lambda: self.on_start_standing(self._default_stand_min),
                bg=PALETTE["jade"],
                hover_bg="#059669",
                fg="#031F17",
                border="#6EE7B7",
                hover_border="#A7F3D0",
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
                    bg="#0E2B24" if is_def else "#181B22",
                    hover_bg="#134035" if is_def else "#242935",
                    fg=PALETTE["jade_text"] if is_def else "#D1D5DB",
                    border=PALETTE["jade"] if is_def else "#343B4C",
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
                bg="#14161C",
                hover_bg="#212530",
                fg=PALETTE["text_secondary"],
                border="#2D3342",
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
            fill="#6B7280",
            font=(FONT_ZH, int(11 * sc), "normal"),
        )

        # 副屏同步氛围提醒
        self._secondary_countdown_ids.clear()
        for sc_canvas, sw, sh in self._secondary_canvases:
            sc_canvas.delete("all")
            s_bg = self._keep_img(render_ambient_backdrop(sw, sh, theme="alert"))
            sc_canvas.create_image(0, 0, anchor="nw", image=s_bg)
            ssc = max(0.75, min(1.45, sh / 1080.0))
            sc_canvas.create_text(
                sw / 2, sh / 2 - 42 * ssc, text="请立刻站起来！", fill="#FFFFFF",
                font=(FONT_ZH, int(58 * ssc), "bold"),
            )
            sc_canvas.create_text(
                sw / 2, sh / 2 + 44 * ssc, text=f"已连续久坐 {sit_mins} 分钟 · 请在主屏幕开始倒计时",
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

        # 翡翠极光氛围背景
        backdrop = self._keep_img(render_ambient_backdrop(w, h, theme="countdown"))
        c.create_image(0, 0, anchor="nw", image=backdrop)

        # 顶部胶囊
        badge_img = self._keep_img(
            _render_glass_pill(310 * sc, 42 * sc, int(21 * sc), "#0B2620", 220, "#10B981", 220)
        )
        c.create_image(cx, cy - 325 * sc, image=badge_img)
        c.create_text(
            cx,
            cy - 325 * sc,
            text="站立休息中  ·  STRETCH & BREATHE",
            fill=PALETTE["jade_text"],
            font=(FONT_ZH, int(13 * sc), "bold"),
        )

        # 3x 超采样超大精密倒计时表盘
        self._dial_size = int(430 * sc)
        ring_cy = cy - 46 * sc
        progress = view.standing_remaining / view.standing_target if view.standing_target > 0 else 0.0
        accent = PALETTE["amber"] if (view.standing_warning and pause_on_activity) else PALETTE["jade_bright"]
        self._dial_img = render_chronograph_dial(
            size=self._dial_size,
            progress=progress,
            accent_hex=accent,
            bg_hex="#081517",
            track_hex="#142C30",
            ring_width=max(12, int(16 * sc)),
            clockwise=False,
            show_ticks=True,
            glow_strength=1.25,
        )
        self._dial_cache_key = (int(round(progress * 360)), accent)
        self._dial_item_id = c.create_image(cx, ring_cy, image=self._dial_img)

        # 超大 Bahnschrift 倒计时数字（几米外清晰可读）
        self._countdown_text_id = c.create_text(
            cx,
            ring_cy - 14 * sc,
            text=format_mmss(view.standing_remaining),
            fill="#FFFFFF",
            font=(FONT_DISPLAY, int(92 * sc), "bold"),
        )
        target_min = max(1, int(round(view.standing_target / 60.0)))
        tip_title, _tip_body = self._tip
        c.create_text(
            cx,
            ring_cy + 74 * sc,
            text=f"目标站立 {target_min} 分钟  ·  {tip_title}",
            fill=PALETTE["jade_text"],
            font=(FONT_ZH, int(14 * sc), "normal"),
        )

        # 防偷懒键鼠提示胶囊
        warn_y = cy + 204 * sc
        warn_msg = (
            "⚠ 检测到键鼠操作，倒计时已暂停，请先离开座位活动一下"
            if pause_on_activity
            else "⚠ 检测到键鼠操作，建议先离开座位好好放松两分钟哦"
        )
        warn_img = self._keep_img(
            _render_glass_pill(560 * sc, 42 * sc, int(14 * sc), "#361F0E", 235, "#F97316", 240)
        )
        wb_bg = c.create_image(
            cx, warn_y, image=warn_img, state="normal" if view.standing_warning else "hidden"
        )
        wb_txt = c.create_text(
            cx,
            warn_y,
            text=warn_msg,
            fill="#FDE68A",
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
                    bg="#0E2E26" if is_cur else "#111E22",
                    hover_bg="#144539" if is_cur else "#192D33",
                    fg=PALETTE["jade_text"] if is_cur else "#CBD5E1",
                    border=PALETTE["jade"] if is_cur else "#264048",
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
                bg="#0E2536",
                hover_bg="#143752",
                fg=PALETTE["sky_text"],
                border="#0284C7",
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
                bg="#0D181C",
                hover_bg="#16282E",
                fg=PALETTE["text_secondary"],
                border="#223840",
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
            s_bg = self._keep_img(render_ambient_backdrop(sw, sh, theme="countdown"))
            sc_canvas.create_image(0, 0, anchor="nw", image=s_bg)
            ssc = max(0.75, min(1.45, sh / 1080.0))
            sc_canvas.create_text(
                sw / 2, sh / 2 - 96 * ssc, text="站立休息倒计时",
                fill=PALETTE["jade_text"], font=(FONT_ZH, int(28 * ssc), "bold"),
            )
            tid = sc_canvas.create_text(
                sw / 2, sh / 2 + 20 * ssc, text=format_mmss(view.standing_remaining),
                fill="#FFFFFF", font=(FONT_DISPLAY, int(98 * ssc), "bold"),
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
                bg_hex="#081517",
                track_hex="#142C30",
                ring_width=max(12, int(16 * sc)),
                clockwise=False,
                show_ticks=True,
                glow_strength=1.25,
            )
            c.itemconfigure(self._dial_item_id, image=self._dial_img)

        warn_state = "normal" if view.standing_warning else "hidden"
        for item_id in self._warning_banner_ids:
            c.itemconfigure(item_id, state=warn_state)

        for (sc_canvas, _sw, _sh), tid in zip(self._secondary_canvases, self._secondary_countdown_ids):
            sc_canvas.itemconfigure(tid, text=mmss)

    def show_complete(self, next_sit_minutes: int) -> None:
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

        backdrop = self._keep_img(render_ambient_backdrop(w, h, theme="complete"))
        c.create_image(0, 0, anchor="nw", image=backdrop)

        # 抗锯齿绿玉完成徽章
        badge_sz = int(144 * sc)
        ss = 3
        b_img = Image.new("RGBA", (badge_sz * ss, badge_sz * ss), (0, 0, 0, 0))
        bd = ImageDraw.Draw(b_img)
        bd.ellipse(
            (4 * ss, 4 * ss, badge_sz * ss - 4 * ss, badge_sz * ss - 4 * ss),
            fill=hex_to_rgba(PALETTE["jade"], 255),
            outline=hex_to_rgba("#A7F3D0", 230),
            width=4 * ss,
        )
        b_tk = self._keep_img(ImageTk.PhotoImage(b_img.resize((badge_sz, badge_sz), Image.Resampling.LANCZOS)))
        c.create_image(cx, cy - 125 * sc, image=b_tk)
        c.create_text(
            cx, cy - 125 * sc, text="✓", fill="#031F17", font=(FONT_DISPLAY, int(58 * sc), "bold")
        )

        c.create_text(
            cx, cy + 20 * sc, text="休息完成，精力满格！", fill="#FFFFFF",
            font=(FONT_ZH, int(46 * sc), "bold"),
        )
        c.create_text(
            cx, cy + 94 * sc, text=f"已自动开启下一轮 {next_sit_minutes} 分钟节律监控",
            fill=PALETTE["jade_text"], font=(FONT_ZH, int(19 * sc), "normal"),
        )
        c.bind("<Button-1>", lambda _e: self.hide())

        for sc_canvas, sw, sh in self._secondary_canvases:
            sc_canvas.delete("all")
            s_bg = self._keep_img(render_ambient_backdrop(sw, sh, theme="complete"))
            sc_canvas.create_image(0, 0, anchor="nw", image=s_bg)
            ssc = max(0.75, min(1.45, sh / 1080.0))
            sc_canvas.create_text(
                sw / 2, sh / 2, text="休息完成！",
                fill=PALETTE["jade_text"], font=(FONT_ZH, int(54 * ssc), "bold"),
            )

        self._complete_job = self.root.after(2600, self.hide)
