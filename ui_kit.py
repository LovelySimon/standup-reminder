"""高精渲染引擎与自定义现代桌面控件库（基于 Pillow 3x 超采样抗锯齿 + Windows 深色标题栏）。"""

from __future__ import annotations

import ctypes
import gc
import math
import tkinter as tk
from ctypes import wintypes
from typing import Callable

from PIL import Image, ImageDraw, ImageFilter, ImageTk

# =============================================================================
# 视觉主题：Warm Obsidian & Bioluminescent Sanctuary（暖黑曜石 · 静谧节律风）
# =============================================================================
PALETTE = {
    "bg_app": "#0D0E12",
    "bg_surface": "#14161C",
    "bg_surface_alt": "#1A1D25",
    "bg_elevated": "#212530",
    "border": "#262B37",
    "border_light": "#343B4C",
    "text_primary": "#F3F4F6",
    "text_secondary": "#9CA3B4",
    "text_muted": "#61687A",
    # 语义强调色
    "jade": "#10B981",
    "jade_bright": "#34D399",
    "jade_soft": "#0E2B24",
    "jade_text": "#6EE7B7",
    "amber": "#F97316",
    "amber_bright": "#FB923C",
    "amber_soft": "#2E1A10",
    "amber_text": "#FDBA74",
    "sky": "#38BDF8",
    "sky_soft": "#0E2536",
    "sky_text": "#7DD3FC",
    "rose": "#F43F5E",
    "rose_soft": "#2D141C",
    "rose_text": "#FDA4AF",
}

FONT_ZH = "Microsoft YaHei UI"
FONT_DISPLAY = "Bahnschrift"
FONT_MONO = "Cascadia Mono"


def hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def trim_process_memory() -> None:
    """回收 Python 临时对象并提示 Windows 释放已闲置的物理内存页（适合隐藏到托盘或关闭全屏覆盖层后调用）。"""
    try:
        gc.collect()
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetProcessWorkingSetSize.argtypes = [
            wintypes.HANDLE,
            ctypes.c_size_t,
            ctypes.c_size_t,
        ]
        k32.SetProcessWorkingSetSize.restype = wintypes.BOOL
        hproc = k32.GetCurrentProcess()
        neg_one = ctypes.c_size_t(-1).value
        k32.SetProcessWorkingSetSize(hproc, neg_one, neg_one)
    except Exception:
        pass


def apply_dark_titlebar(window: tk.Misc) -> None:
    """启用 Windows 10/11 原生沉浸式深色标题栏，彻底消除白色窗口顶栏割裂感。"""
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
        dwmapi = ctypes.windll.dwmapi
        value = wintypes.BOOL(True)
        # Windows 11 / 10 20H1+ 使用属性 20，旧版 Win10 使用属性 19
        for attr in (20, 19):
            hr = dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if hr == 0:
                break
        # Windows 11 尝试设置标题栏与边框为同色系深暖黑 (#0D0E12 -> COLORREF 0x00120E0D)
        caption_color = wintypes.DWORD(0x00120E0D)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(35),  # DWMWA_CAPTION_COLOR
            ctypes.byref(caption_color),
            ctypes.sizeof(caption_color),
        )
    except Exception:
        pass


def render_brand_icon_image(size: int) -> Image.Image:
    """绘制统一的高对比度品牌图标（适配 16px 托盘到 256px 安装包图标，4x 超采样零锯齿）。"""
    ss = 4 if size <= 64 else 2
    s = size * ss
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. 亮翠玉渐变圆角方底（在深色与浅色 Windows 任务栏上都清晰醒目）
    pad = max(1, int(s * 0.04))
    radius = max(4, int(s * 0.27))
    draw.rounded_rectangle(
        (pad, pad, s - pad - 1, s - pad - 1),
        radius=radius,
        fill=hex_to_rgba("#0E9F6E", 255),
        outline=hex_to_rgba("#6EE7B7", 230),
        width=max(2, int(s * 0.045)),
    )

    # 内部深翠立体底，突出中间白色起身向上符号
    in_pad = int(s * 0.12)
    draw.rounded_rectangle(
        (in_pad, in_pad, s - in_pad - 1, s - in_pad - 1),
        radius=max(3, int(s * 0.20)),
        fill=hex_to_rgba("#0A2A22", 245),
    )

    cx = s / 2.0
    # 2. 醒目粗体“起身向上”双层箭头符号（小尺寸 16px 依然一眼辨识）
    stroke = max(3, int(s * 0.115))
    # 顶部暖琥珀活力箭头（象征站起来）
    top_y = s * 0.25
    mid_y = s * 0.48
    wing_x = s * 0.24
    amber_pts = [
        (cx - wing_x, mid_y),
        (cx, top_y),
        (cx + wing_x, mid_y),
    ]
    draw.line(amber_pts, fill=hex_to_rgba("#FDBA74", 255), width=stroke, joint="curve")
    # 端点圆帽
    cap_r = stroke / 2.0
    for px, py in amber_pts:
        draw.ellipse((px - cap_r, py - cap_r, px + cap_r, py + cap_r), fill=hex_to_rgba("#FDBA74", 255))

    # 下方纯净亮白起身箭头（双箭头递进，动感清晰）
    top2_y = s * 0.51
    bot2_y = s * 0.74
    white_pts = [
        (cx - wing_x, bot2_y),
        (cx, top2_y),
        (cx + wing_x, bot2_y),
    ]
    draw.line(white_pts, fill=(255, 255, 255, 255), width=stroke, joint="curve")
    for px, py in white_pts:
        draw.ellipse((px - cap_r, py - cap_r, px + cap_r, py + cap_r), fill=(255, 255, 255, 255))

    return img.resize((size, size), Image.Resampling.LANCZOS)


def save_brand_ico(ico_path) -> bool:
    """为每个标准 Windows 尺寸单独渲染超采样帧并写入 .ico（托盘 16/20/24/32px 锐利清晰）。"""
    try:
        from pathlib import Path

        path = Path(ico_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        sizes = [16, 20, 24, 32, 48, 64, 128, 256]
        frames = [render_brand_icon_image(sz) for sz in sizes]
        frames[-1].save(
            path,
            format="ICO",
            append_images=frames[:-1],
            sizes=[(sz, sz) for sz in sizes],
        )
        return True
    except Exception:
        return False


def render_app_emblem(size: int = 34) -> ImageTk.PhotoImage:
    """绘制与托盘图标一致的高精抗锯齿应用徽标。"""
    return ImageTk.PhotoImage(render_brand_icon_image(size))


def render_chronograph_dial(
    size: int,
    progress: float,
    accent_hex: str,
    bg_hex: str,
    track_hex: str = "#1F2430",
    ring_width: int = 14,
    clockwise: bool = True,
    show_ticks: bool = True,
    glow_strength: float = 1.0,
) -> ImageTk.PhotoImage:
    """使用超采样与柔和外发光渲染精密天文台计时表盘（零锯齿，大尺寸自动降至 2x 节省内存）。"""
    progress = max(0.0, min(1.0, progress))
    ss = 2 if size >= 320 else 3
    s = size * ss
    cx = cy = s / 2.0

    base = Image.new("RGBA", (s, s), hex_to_rgba(bg_hex, 255))

    # 1. 中心微弱氛围光晕
    if glow_strength > 0:
        glow_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_layer)
        ring_r = s * 0.39
        if progress > 0.005:
            start_deg, end_deg = _arc_angles(progress, clockwise)
            gd.arc(
                (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                start=start_deg,
                end=end_deg,
                fill=hex_to_rgba(accent_hex, int(95 * glow_strength)),
                width=int(ring_width * ss * 1.9),
            )
        else:
            gd.ellipse(
                (cx - ring_r * 0.85, cy - ring_r * 0.85, cx + ring_r * 0.85, cy + ring_r * 0.85),
                outline=hex_to_rgba(accent_hex, int(35 * glow_strength)),
                width=int(ring_width * ss),
            )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=9 * ss))
        base = Image.alpha_composite(base, glow_layer)

    draw = ImageDraw.Draw(base)

    # 2. 60 刻度外圈（天文台表盘细节）
    if show_ticks:
        outer_r = s * 0.475
        for i in range(60):
            angle = math.radians(i * 6 - 90)
            is_major = i % 5 == 0
            inner_r = outer_r - (8.5 * ss if is_major else 4.5 * ss)
            x1 = cx + inner_r * math.cos(angle)
            y1 = cy + inner_r * math.sin(angle)
            x2 = cx + outer_r * math.cos(angle)
            y2 = cy + outer_r * math.sin(angle)
            color = hex_to_rgba("#464E63" if is_major else "#292F3E", 220)
            draw.line((x1, y1, x2, y2), fill=color, width=max(1, int((1.7 if is_major else 1.0) * ss)))

    # 3. 环形底轨 + 极细内圈装饰环
    ring_r = s * 0.39
    rw = ring_width * ss
    draw.ellipse(
        (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
        outline=hex_to_rgba(track_hex, 255),
        width=rw,
    )

    inner_deco_r = ring_r - rw * 0.72
    draw.ellipse(
        (cx - inner_deco_r, cy - inner_deco_r, cx + inner_deco_r, cy + inner_deco_r),
        outline=hex_to_rgba("#242936", 180),
        width=max(1, int(1.0 * ss)),
    )

    # 4. 抗锯齿进度弧 + 圆润端点帽（Rounded End-Caps）
    if progress > 0.002:
        start_deg, end_deg = _arc_angles(progress, clockwise)
        accent_rgba = hex_to_rgba(accent_hex, 255)
        draw.arc(
            (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
            start=start_deg,
            end=end_deg,
            fill=accent_rgba,
            width=rw,
        )
        # 起点与终点圆帽，消除平头切割感
        cap_r = rw / 2.0 - 0.5
        mid_r = ring_r - rw / 2.0
        for deg in (start_deg, end_deg):
            rad = math.radians(deg)
            px = cx + mid_r * math.cos(rad)
            py = cy + mid_r * math.sin(rad)
            draw.ellipse((px - cap_r, py - cap_r, px + cap_r, py + cap_r), fill=accent_rgba)

        # 进度前端高亮光珠
        tip_deg = end_deg if clockwise else start_deg
        tip_rad = math.radians(tip_deg)
        tx = cx + mid_r * math.cos(tip_rad)
        ty = cy + mid_r * math.sin(tip_rad)
        dot_r = cap_r * 0.45
        draw.ellipse(
            (tx - dot_r, ty - dot_r, tx + dot_r, ty + dot_r),
            fill=(255, 255, 255, 215),
        )

    out = base.resize((size, size), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(out)


def _arc_angles(progress: float, clockwise: bool) -> tuple[float, float]:
    sweep = max(0.5, min(359.6, progress * 360.0))
    if clockwise:
        return (-90.0, -90.0 + sweep)
    return (-90.0 - sweep, -90.0)


def render_ambient_backdrop(width: int, height: int, theme: str = "alert") -> ImageTk.PhotoImage:
    """生成带氛围径向光晕与细微几何网格的全屏背景图（按 1/4 分辨率绘制后平滑放大，极快且丝滑）。"""
    lw = max(240, width // 4)
    lh = max(160, height // 4)

    if theme == "countdown":
        bg = "#071012"
        glow_a = (16, 185, 129, 78)   # 翡翠极光
        glow_b = (56, 189, 248, 42)   # 柔蓝微光
    elif theme == "complete":
        bg = "#07140F"
        glow_a = (52, 211, 153, 95)
        glow_b = (253, 224, 71, 36)
    else:  # alert
        bg = "#100C0B"
        glow_a = (249, 115, 22, 85)   # 暖琥珀夕阳
        glow_b = (244, 63, 94, 40)    # 淡珊瑚暖晕

    img = Image.new("RGBA", (lw, lh), hex_to_rgba(bg, 255))
    glow = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)

    # 主光晕（偏上居中，衬托大字标题或倒计时环）
    gd.ellipse((lw * 0.14, -lh * 0.12, lw * 0.86, lh * 0.78), fill=glow_a)
    # 辅光晕（右下方平衡构图）
    gd.ellipse((lw * 0.45, lh * 0.35, lw * 1.15, lh * 1.2), fill=glow_b)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(24, lw // 6)))

    composed = Image.alpha_composite(img, glow)
    full = composed.resize((width, height), Image.Resampling.BILINEAR)

    # 叠加极轻建筑感参考细线，增强画面层次感而不抢焦点
    fd = ImageDraw.Draw(full, "RGBA")
    cx, cy = width // 2, height // 2
    r_outer = int(min(width, height) * 0.42)
    fd.ellipse(
        (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer),
        outline=(255, 255, 255, 10),
        width=1,
    )
    r_inner = int(min(width, height) * 0.31)
    fd.ellipse(
        (cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner),
        outline=(255, 255, 255, 8),
        width=1,
    )

    return ImageTk.PhotoImage(full)


def render_rounded_panel(
    width: int,
    height: int,
    radius: int,
    fill_hex: str,
    border_hex: str,
    bg_hex: str,
    top_highlight_hex: str | None = None,
) -> ImageTk.PhotoImage:
    """渲染真正抗锯齿圆角卡片/按钮底图（支持顶部 1px 玻璃高光边）。"""
    ss = 2
    w, h, r = width * ss, height * ss, radius * ss
    img = Image.new("RGBA", (w, h), hex_to_rgba(bg_hex, 255))
    draw = ImageDraw.Draw(img)

    inset = ss
    draw.rounded_rectangle(
        (inset, inset, w - inset - 1, h - inset - 1),
        radius=r,
        fill=hex_to_rgba(fill_hex, 255),
        outline=hex_to_rgba(border_hex, 255) if border_hex else None,
        width=ss if border_hex else 0,
    )
    if top_highlight_hex:
        draw.line(
            (r, inset + ss, w - r, inset + ss),
            fill=hex_to_rgba(top_highlight_hex, 110),
            width=ss,
        )

    return ImageTk.PhotoImage(img.resize((width, height), Image.Resampling.LANCZOS))


class PillButton(tk.Canvas):
    """抗锯齿圆角现代按钮（支持自定义悬停态、边框与图标文案）。"""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        width: int,
        height: int = 40,
        radius: int = 12,
        bg: str = PALETTE["bg_surface_alt"],
        hover_bg: str = PALETTE["bg_elevated"],
        fg: str = PALETTE["text_primary"],
        border: str = PALETTE["border"],
        hover_border: str | None = None,
        parent_bg: str = PALETTE["bg_surface"],
        font_size: int = 10,
        bold: bool = False,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._text = text
        self._command = command
        self._btn_w = width
        self._btn_h = height
        self._radius = radius
        self._parent_bg = parent_bg
        self._fg = fg
        self._font = (FONT_ZH, font_size, "bold" if bold else "normal")
        self._hovered = False

        self._img_normal = render_rounded_panel(
            width, height, radius, bg, border, parent_bg, top_highlight_hex="#FFFFFF"
        )
        self._img_hover = render_rounded_panel(
            width, height, radius, hover_bg, hover_border or border, parent_bg, top_highlight_hex="#FFFFFF"
        )

        self._bg_item = self.create_image(0, 0, anchor="nw", image=self._img_normal)
        self._txt_item = self.create_text(
            width / 2, height / 2, text=text, fill=fg, font=self._font
        )

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.itemconfigure(self._txt_item, text=text)

    def set_style(
        self,
        bg: str,
        hover_bg: str,
        fg: str,
        border: str,
        hover_border: str | None = None,
    ) -> None:
        self._img_normal = render_rounded_panel(
            self._btn_w, self._btn_h, self._radius, bg, border, self._parent_bg, top_highlight_hex="#FFFFFF"
        )
        self._img_hover = render_rounded_panel(
            self._btn_w, self._btn_h, self._radius, hover_bg, hover_border or border, self._parent_bg, top_highlight_hex="#FFFFFF"
        )
        self._fg = fg
        self.itemconfigure(
            self._bg_item, image=self._img_hover if self._hovered else self._img_normal
        )
        self.itemconfigure(self._txt_item, fill=fg)

    def _on_enter(self, _e=None) -> None:
        self._hovered = True
        self.itemconfigure(self._bg_item, image=self._img_hover)

    def _on_leave(self, _e=None) -> None:
        self._hovered = False
        self.itemconfigure(self._bg_item, image=self._img_normal)

    def _on_click(self, _e=None) -> None:
        self._command()


class ToggleSwitch(tk.Canvas):
    """丝滑抗锯齿药丸滑动开关（替代传统 Checkbutton）。"""

    def __init__(
        self,
        parent: tk.Misc,
        initial: bool,
        on_toggle: Callable[[bool], None],
        parent_bg: str = PALETTE["bg_surface"],
        on_color: str = PALETTE["jade"],
        off_color: str = "#2A303E",
        width: int = 44,
        height: int = 24,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._value = bool(initial)
        self._on_toggle = on_toggle
        self._sw_w = width
        self._sw_h = height
        self._img_on = self._render_state(True, on_color, off_color, parent_bg)
        self._img_off = self._render_state(False, on_color, off_color, parent_bg)
        self._item = self.create_image(
            0, 0, anchor="nw", image=self._img_on if self._value else self._img_off
        )
        self.bind("<Button-1>", self._clicked)

    def _render_state(
        self, active: bool, on_color: str, off_color: str, parent_bg: str
    ) -> ImageTk.PhotoImage:
        ss = 3
        w, h = self._sw_w * ss, self._sw_h * ss
        img = Image.new("RGBA", (w, h), hex_to_rgba(parent_bg, 255))
        draw = ImageDraw.Draw(img)

        track_fill = hex_to_rgba(on_color if active else off_color, 255)
        border = hex_to_rgba("#34D399" if active else "#3A4254", 190)
        draw.rounded_rectangle(
            (ss, ss, w - ss - 1, h - ss - 1),
            radius=h // 2,
            fill=track_fill,
            outline=border,
            width=ss,
        )
        pad = 4 * ss
        d = h - 2 * pad
        x0 = (w - pad - d) if active else pad
        thumb_color = (255, 255, 255, 255) if active else (188, 196, 214, 255)
        draw.ellipse((x0, pad, x0 + d, pad + d), fill=thumb_color)
        return ImageTk.PhotoImage(img.resize((self._sw_w, self._sw_h), Image.Resampling.LANCZOS))

    def get(self) -> bool:
        return self._value

    def set(self, val: bool) -> None:
        self._value = bool(val)
        self.itemconfigure(self._item, image=self._img_on if self._value else self._img_off)

    def _clicked(self, _e=None) -> None:
        self.set(not self._value)
        self._on_toggle(self._value)


class StepperControl(tk.Frame):
    """圆角步进数值器（−  40 分钟  +），替代传统 Spinbox。"""

    def __init__(
        self,
        parent: tk.Misc,
        value: int,
        min_val: int,
        max_val: int,
        step: int,
        unit: str,
        on_change: Callable[[int], None],
        bg: str = PALETTE["bg_surface"],
    ) -> None:
        super().__init__(parent, bg=bg)
        self._value = int(value)
        self._min = min_val
        self._max = max_val
        self._step = step
        self._unit = unit
        self._on_change = on_change

        self._btn_minus = PillButton(
            self,
            text="−",
            command=lambda: self._adjust(-self._step),
            width=32,
            height=30,
            radius=9,
            bg=PALETTE["bg_surface_alt"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_primary"],
            border=PALETTE["border"],
            parent_bg=bg,
            font_size=12,
            bold=True,
        )
        self._btn_minus.pack(side="left")

        self._lbl = tk.Label(
            self,
            text=f"{self._value} {self._unit}",
            font=(FONT_DISPLAY, 12, "bold"),
            fg=PALETTE["text_primary"],
            bg=bg,
            width=8,
        )
        self._lbl.pack(side="left", padx=4)

        self._btn_plus = PillButton(
            self,
            text="+",
            command=lambda: self._adjust(self._step),
            width=32,
            height=30,
            radius=9,
            bg=PALETTE["bg_surface_alt"],
            hover_bg=PALETTE["bg_elevated"],
            fg=PALETTE["text_primary"],
            border=PALETTE["border"],
            parent_bg=bg,
            font_size=12,
            bold=True,
        )
        self._btn_plus.pack(side="left")

    def get(self) -> int:
        return self._value

    def set(self, val: int) -> None:
        self._value = max(self._min, min(self._max, int(val)))
        self._lbl.configure(text=f"{self._value} {self._unit}")

    def _adjust(self, delta: int) -> None:
        new_val = max(self._min, min(self._max, self._value + delta))
        if new_val != self._value:
            self.set(new_val)
            self._on_change(new_val)


class SegmentedControl(tk.Frame):
    """现代分段药丸切换器（用于 1/2/3/5 分钟选择或设置标签页切换）。"""

    def __init__(
        self,
        parent: tk.Misc,
        options: list[tuple[object, str]],
        selected: object,
        on_select: Callable[[object], None],
        parent_bg: str = PALETTE["bg_surface"],
        item_width: int = 64,
        item_height: int = 30,
        active_bg: str = PALETTE["jade_soft"],
        active_fg: str = PALETTE["jade_text"],
        active_border: str = PALETTE["jade"],
    ) -> None:
        super().__init__(parent, bg=parent_bg)
        self._selected = selected
        self._on_select = on_select
        self._active_bg = active_bg
        self._active_fg = active_fg
        self._active_border = active_border
        self._buttons: dict[object, PillButton] = {}

        for idx, (val, label) in enumerate(options):
            is_sel = val == selected
            btn = PillButton(
                self,
                text=label,
                command=lambda v=val: self._choose(v),
                width=item_width,
                height=item_height,
                radius=9,
                bg=active_bg if is_sel else PALETTE["bg_surface_alt"],
                hover_bg=active_bg if is_sel else PALETTE["bg_elevated"],
                fg=active_fg if is_sel else PALETTE["text_secondary"],
                border=active_border if is_sel else PALETTE["border"],
                parent_bg=parent_bg,
                font_size=9,
                bold=is_sel,
            )
            btn.pack(side="left", padx=(0 if idx == 0 else 6, 0))
            self._buttons[val] = btn

    def get(self) -> object:
        return self._selected

    def set(self, val: object) -> None:
        self._selected = val
        for k, btn in self._buttons.items():
            is_sel = k == val
            btn.set_style(
                bg=self._active_bg if is_sel else PALETTE["bg_surface_alt"],
                hover_bg=self._active_bg if is_sel else PALETTE["bg_elevated"],
                fg=self._active_fg if is_sel else PALETTE["text_secondary"],
                border=self._active_border if is_sel else PALETTE["border"],
            )

    def _choose(self, val: object) -> None:
        if val != self._selected:
            self.set(val)
            self._on_select(val)
