"""高精渲染引擎与自定义现代桌面控件库（基于 Pillow 超采样抗锯齿 + Windows 深色标题栏）。

视觉主题：Pinewood Nights · 松间夜营
深夜松林、暖橙篝火、羊皮纸白与苔藓绿。主界面与全屏提醒共用同一套设计语言。
"""

from __future__ import annotations

import ctypes
import gc
import math
import os
import tkinter as tk
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageTk

# =============================================================================
# 视觉主题：Pinewood Nights（松间夜营 · 温暖夜营风）
# =============================================================================
PALETTE = {
    "bg_app": "#08110F",
    "bg_surface": "#101A15",
    "bg_surface_alt": "#15241E",
    "bg_elevated": "#1D2E26",
    "border": "#293B31",
    "border_light": "#455B4D",
    "text_primary": "#F5EAD8",
    "text_secondary": "#C8C0AD",
    "text_muted": "#8E9082",
    # 语义强调色
    "jade": "#8CC5A4",
    "jade_bright": "#BCE6CD",
    "jade_soft": "#172C22",
    "jade_text": "#C3E9D2",
    "amber": "#ED9555",
    "amber_bright": "#FFB773",
    "amber_soft": "#2D2118",
    "amber_text": "#F9CFA2",
    "sky": "#83C7C5",
    "sky_soft": "#132A2B",
    "sky_text": "#B3DEDC",
    "rose": "#E17D66",
    "rose_soft": "#301E19",
    "rose_text": "#F4B5A3",
    # 夜营主题专用
    "gold": "#EAC084",
    "cream": "#F5EAD8",
    "ink": "#25160D",
    "pine": "#74A98B",
    "ember": "#F08B4B",
    "ember_bright": "#FFB36E",
    "glass": "#0D1713",
}


def _font_file_exists(*names: str) -> bool:
    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    return any((font_dir / name).is_file() for name in names)


# 深色主题的字体组合：思源宋体（标题/数字）+ 微软雅黑 UI / 思源黑体（正文）+ Bahnschrift（微标签）。
# 在未安装 Noto Serif SC 的机器上自动降级为华文中宋 / 宋体，保证离线可用。
if _font_file_exists("NotoSerifSC-VF.ttf", "NotoSerifSC-Regular.otf", "NotoSerifSC.ttf"):
    FONT_DISPLAY = "Noto Serif SC"
elif _font_file_exists("SourceHanSerifSC-Regular.otf", "SourceHanSerifSC-VF.ttf"):
    FONT_DISPLAY = "Source Han Serif SC"
elif _font_file_exists("STZHONGS.TTF"):
    FONT_DISPLAY = "STZhongsong"
elif _font_file_exists("simsun.ttc"):
    FONT_DISPLAY = "SimSun"
else:
    FONT_DISPLAY = "Georgia"

if _font_file_exists("msyh.ttc", "msyh.ttf"):
    FONT_ZH = "Microsoft YaHei UI"
elif _font_file_exists("NotoSansSC-VF.ttf"):
    FONT_ZH = "Noto Sans SC"
elif _font_file_exists("Deng.ttf"):
    FONT_ZH = "DengXian"
else:
    FONT_ZH = "Segoe UI"

FONT_LATIN = "Bahnschrift" if _font_file_exists("bahnschrift.ttf") else "Segoe UI"
FONT_MONO = "Cascadia Mono" if _font_file_exists("CascadiaMono.ttf", "CascadiaCode.ttf") else "Consolas"

# FreeType 字体候选表：Tk 用字体族名，Pillow 需要具体的字体文件（TTC 还要指定 face index）。
# 每项为（文件名, TTC index, 可变字重轴；None 表示静态字重）。
_FONT_FILE_CANDIDATES: dict[str, tuple[tuple[tuple, ...], tuple[tuple, ...]]] = {
    "Noto Serif SC": (
        (
            ("NotoSerifSC-VF.ttf", 0, 400),
            ("NotoSerifSC-Regular.otf", 0, None),
            ("NotoSerifSC-Regular.ttf", 0, None),
            ("NotoSerifSC.ttf", 0, None),
            ("STZHONGS.TTF", 0, None),
        ),
        (
            ("NotoSerifSC-VF.ttf", 0, 700),
            ("NotoSerifSC-Bold.otf", 0, None),
            ("NotoSerifSC-SemiBold.otf", 0, None),
            ("NotoSerifSC-Regular.otf", 0, None),
            ("STZHONGS.TTF", 0, None),
        ),
    ),
    "Source Han Serif SC": (
        (
            ("SourceHanSerifSC-VF.ttf", 0, 400),
            ("SourceHanSerifSC-Regular.otf", 0, None),
        ),
        (
            ("SourceHanSerifSC-VF.ttf", 0, 700),
            ("SourceHanSerifSC-Bold.otf", 0, None),
            ("SourceHanSerifSC-Regular.otf", 0, None),
        ),
    ),
    "STZhongsong": ((("STZHONGS.TTF", 0, None),), (("STZHONGS.TTF", 0, None),)),
    "SimSun": ((("simsun.ttc", 0, None),), (("simsun.ttc", 0, None),)),
    "Georgia": ((("georgia.ttf", 0, None),), (("georgiab.ttf", 0, None), ("georgia.ttf", 0, None))),
    "Microsoft YaHei UI": (
        (("msyh.ttc", 1, None), ("msyh.ttf", 0, None)),
        (("msyhbd.ttc", 1, None), ("msyhbd.ttf", 0, None), ("msyh.ttc", 1, None)),
    ),
    "Noto Sans SC": (
        (
            ("NotoSansSC-VF.ttf", 0, 400),
            ("NotoSansSC-Regular.otf", 0, None),
        ),
        (
            ("NotoSansSC-VF.ttf", 0, 700),
            ("NotoSansSC-Bold.otf", 0, None),
            ("NotoSansSC-Regular.otf", 0, None),
        ),
    ),
    "DengXian": (
        (("Deng.ttf", 0, None),),
        (("Dengb.ttf", 0, None), ("Deng.ttf", 0, None)),
    ),
    "Segoe UI": (
        (("segoeui.ttf", 0, None),),
        (("seguisb.ttf", 0, None), ("segoeuib.ttf", 0, None), ("segoeui.ttf", 0, None)),
    ),
}


def _font_directories() -> tuple[Path, ...]:
    dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    return tuple(d for d in dirs if d.is_dir())


@lru_cache(maxsize=64)
def _resolve_pil_font_file(family: str, bold: bool) -> tuple[str, int, int | None] | None:
    """把界面字体族映射到 FreeType 可加载的字体文件，找不到时返回 None。"""
    family_specs = _FONT_FILE_CANDIDATES.get(family, _FONT_FILE_CANDIDATES["Segoe UI"])
    ordered = family_specs[1 if bold else 0]
    dirs = _font_directories()
    for name, index, weight in ordered:
        for folder in dirs:
            path = folder / name
            if path.is_file():
                return str(path), int(index), weight
    return None


@lru_cache(maxsize=96)
def _load_pil_font(family: str, pixel_size: int, bold: bool) -> ImageFont.FreeTypeFont | None:
    spec = _resolve_pil_font_file(family, bold)
    if spec is None:
        return None
    path, index, weight = spec
    try:
        font = ImageFont.truetype(path, max(1, int(pixel_size)), index=index)
    except Exception:
        return None
    if weight is not None:
        try:
            font.set_variation_by_axes([int(weight)])
        except Exception:
            pass
    return font


def render_text_layer(
    width: int,
    height: int,
    items: list[tuple[str, str, int, bool, str, float, float]],
    *,
    dpi: float = 96.0,
    supersample: int = 3,
) -> Image.Image | None:
    """用 FreeType 渲染透明文字层，专供沉浸模式大字号数字使用。

    ``items`` 每项为 ``(文字, 字体族, Tk 磅值, 粗体, 颜色, 中心 x, 中心 y)``。
    先按 ``dpi / 72`` 把 Tk 磅值换算为像素字号，再以 ``supersample`` 倍
    超采样绘制并 LANCZOS 缩小，得到类似矢量排版的柔和边缘；任何字体文件
    缺失时返回 ``None``，调用方可回退到 Tk 原生文字。
    """
    width, height = max(1, int(width)), max(1, int(height))
    scale = max(1, min(4, int(supersample)))
    layer = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for text, family, point_size, bold, color, cx, cy in items:
        if not text:
            continue
        pixel_size = max(1, int(round(float(point_size) * float(dpi) / 72.0)))
        font = _load_pil_font(family, pixel_size * scale, bool(bold))
        if font is None:
            return None
        bbox = font.getbbox(text, anchor="la")
        ink_w = max(0, bbox[2] - bbox[0])
        ink_h = max(0, bbox[3] - bbox[1])
        x = cx * scale - ink_w / 2.0 - bbox[0]
        y = cy * scale - ink_h / 2.0 - bbox[1]
        draw.text((x, y), text, font=font, fill=color, anchor="la")
    return layer.resize((width, height), Image.Resampling.LANCZOS)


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


def set_app_user_model_id(app_id: str = "StandUpReminder.Desktop.App.1") -> None:
    """设置 Windows AppUserModelID，确保任务栏与系统通知独立使用本应用图标而不与 python.exe 混淆。"""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def apply_window_icons(window: tk.Misc, icon_path) -> None:
    """通过 Win32 WM_SETICON 同时设置小图标(窗口标题栏)和大图标(下方任务栏)，确保高 DPI 清晰统一。"""
    try:
        from pathlib import Path

        path = Path(icon_path)
        if not path.exists():
            return
        try:
            window.iconbitmap(str(path))
        except Exception:
            pass

        window.update_idletasks()
        u32 = ctypes.windll.user32
        hwnd = u32.GetParent(window.winfo_id()) or window.winfo_id()

        u32.LoadImageW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        u32.LoadImageW.restype = ctypes.c_void_p
        u32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        ]
        u32.SendMessageW.restype = ctypes.c_ssize_t

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080

        sm_x = u32.GetSystemMetrics(49) or 16
        sm_y = u32.GetSystemMetrics(50) or 16
        lg_x = u32.GetSystemMetrics(11) or 32
        lg_y = u32.GetSystemMetrics(12) or 32

        h_small = u32.LoadImageW(None, str(path), IMAGE_ICON, sm_x, sm_y, LR_LOADFROMFILE)
        h_big = u32.LoadImageW(None, str(path), IMAGE_ICON, lg_x, lg_y, LR_LOADFROMFILE)
        if h_small:
            u32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, 0, h_small)
        if h_big:
            u32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, 1, h_big)
        # 持有句柄避免被提前释放
        window._win_icon_handles = (h_small, h_big)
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


def _cubic_points(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    n: int = 16,
) -> list[tuple[float, float]]:
    """采样三次贝塞尔曲线，用于自绘火焰、月牙与图标。"""
    pts: list[tuple[float, float]] = []
    for i in range(n + 1):
        t = i / max(1, n)
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _flame_points(
    cx: float, base_y: float, height: float, width: float, lean: float = 0.0
) -> list[tuple[float, float]]:
    """返回一簇圆润、带一点摇曳感的火焰轮廓（底端闭合，尖端略偏右）。"""
    lx = lean * width
    pts: list[tuple[float, float]] = []
    pts += _cubic_points(
        (cx, base_y),
        (cx - width * 0.64, base_y - height * 0.17),
        (cx - width * 0.60, base_y - height * 0.55),
        (cx - width * 0.12 + lx * 0.35, base_y - height * 0.70),
        n=14,
    )
    pts += _cubic_points(
        (cx - width * 0.12 + lx * 0.35, base_y - height * 0.70),
        (cx - width * 0.03 + lx * 0.55, base_y - height * 0.82),
        (cx + width * 0.06 + lx * 0.8, base_y - height * 0.91),
        (cx + width * 0.11 + lx, base_y - height),
        n=12,
    )
    pts += _cubic_points(
        (cx + width * 0.11 + lx, base_y - height),
        (cx + width * 0.45 + lx * 0.7, base_y - height * 0.64),
        (cx + width * 0.58, base_y - height * 0.34),
        (cx + width * 0.37, base_y - height * 0.11),
        n=14,
    )
    pts += _cubic_points(
        (cx + width * 0.37, base_y - height * 0.11),
        (cx + width * 0.25, base_y - height * 0.015),
        (cx + width * 0.10, base_y),
        (cx, base_y),
        n=8,
    )
    return pts


def render_line_icon(
    name: str, size: int = 16, color: str = "#F5EAD8", stroke: float = 1.7
) -> Image.Image:
    """自绘一套统一 1.7px 圆角线性图标，保持 14–22px 下的清晰度与风格一致性。"""
    px = max(12, int(size) * 4)
    sc = px / 24.0
    lw = max(1, int(round(stroke * sc)))
    ink = hex_to_rgba(color if color.startswith("#") else f"#{color}", 255)
    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def q(x: float, y: float) -> tuple[float, float]:
        return (x * sc, y * sc)

    def line(points: list[tuple[float, float]], closed: bool = False, width: int = lw, caps: bool = True) -> None:
        pts = [q(x, y) for x, y in points]
        if closed:
            pts = pts + [pts[0]]
        d.line(pts, fill=ink, width=width, joint="curve")
        if caps:
            r = width / 2.0
            for ex, ey in (pts[0], pts[-1]):
                d.ellipse((ex - r, ey - r, ex + r, ey + r), fill=ink)

    def curve(points: list[tuple[float, float]], closed: bool = False, caps: bool = True) -> None:
        line(points, closed=closed, caps=caps)

    def circle(cx: float, cy: float, r: float, fill: bool = False, width: int = lw) -> None:
        box = (q(cx - r, cy - r)[0], q(cx - r, cy - r)[1], q(cx + r, cy + r)[0], q(cx + r, cy + r)[1])
        if fill:
            d.ellipse(box, fill=ink)
        else:
            d.ellipse(box, outline=ink, width=width)

    def arc(cx: float, cy: float, r: float, start: float, end: float, width: int = lw) -> None:
        d.arc(
            (q(cx - r, cy - r)[0], q(cx - r, cy - r)[1], q(cx + r, cy + r)[0], q(cx + r, cy + r)[1]),
            start=start,
            end=end,
            fill=ink,
            width=width,
        )

    if name == "flame":
        outer = _flame_points(px / 2.0, px * 0.865, px * 0.72, px * 0.52)
        d.polygon(outer, fill=ink)
        if size >= 16:
            inner = _flame_points(px * 0.505, px * 0.85, px * 0.40, px * 0.26, lean=0.05)
            d.polygon(inner, fill=(0, 0, 0, 0))
    elif name == "sparkles":
        star = [(11, 2.8), (12.7, 9.3), (19.2, 11), (12.7, 12.7), (11, 19.2), (9.3, 12.7), (2.8, 11), (9.3, 9.3)]
        d.polygon([q(x, y) for x, y in star], fill=ink)
        small = [(18.4, 2.8), (19.3, 5.0), (21.5, 5.9), (19.3, 6.8), (18.4, 9.0), (17.5, 6.8), (15.3, 5.9), (17.5, 5.0)]
        d.polygon([q(x, y) for x, y in small], fill=ink)
        line([(5.2, 17.0), (5.2, 20.2)], width=max(1, lw - 1))
        line([(3.6, 18.6), (6.8, 18.6)], width=max(1, lw - 1))
    elif name == "arrow_up":
        line([(12, 20), (12, 4.4)])
        line([(6.2, 10.2), (12, 4.4), (17.8, 10.2)])
    elif name == "pause":
        line([(8.2, 5.2), (8.2, 18.8)], width=max(2, int(lw * 1.3)))
        line([(15.8, 5.2), (15.8, 18.8)], width=max(2, int(lw * 1.3)))
    elif name == "play":
        d.polygon([q(8, 4.6), q(19.2, 12), q(8, 19.4)], fill=ink)
    elif name in ("refresh", "reset"):
        ccw = name == "reset"
        if ccw:
            arc(12, 12, 7.6, 30, 305)
            ex, ey = q(12 + 7.6 * math.cos(math.radians(30)), 12 + 7.6 * math.sin(math.radians(30)))
            line([(16.2, 21.4), (ex, ey), (20.7, 21.8)])
        else:
            arc(12, 12, 7.6, 35, 320)
            ex, ey = q(12 + 7.6 * math.cos(math.radians(35)), 12 + 7.6 * math.sin(math.radians(35)))
            line([(20.1, 21.5), (ex, ey), (16.0, 21.2)])
            line([(4.0, 9.6), (4.0, 4.6), (9.0, 4.6)])
    elif name == "maximize":
        line([(4.4, 9.2), (4.4, 4.4), (9.2, 4.4)])
        line([(14.8, 4.4), (19.6, 4.4), (19.6, 9.2)])
        line([(4.4, 14.8), (4.4, 19.6), (9.2, 19.6)])
        line([(14.8, 19.6), (19.6, 19.6), (19.6, 14.8)])
    elif name == "file":
        d.rounded_rectangle(
            (q(5.4, 3.2)[0], q(5.4, 3.2)[1], q(18.6, 20.8)[0], q(18.6, 20.8)[1]),
            radius=2.2 * sc,
            outline=ink,
            width=lw,
        )
        line([(9.0, 9.4), (15.2, 9.4)], caps=False, width=max(1, lw - 1))
        line([(9.0, 13.4), (15.2, 13.4)], caps=False, width=max(1, lw - 1))
        line([(9.0, 17.0), (13.0, 17.0)], caps=False, width=max(1, lw - 1))
    elif name == "tray":
        line([(12, 3.2), (12, 14.6)])
        line([(7.0, 9.8), (12, 14.8), (17.0, 9.8)])
        line([(4.0, 20.2), (20.0, 20.2)])
    elif name == "power":
        arc(12, 12.6, 7.4, -52, 232)
        line([(12, 3.0), (12, 12.0)])
    elif name == "close":
        line([(5.8, 5.8), (18.2, 18.2)])
        line([(18.2, 5.8), (5.8, 18.2)])
    elif name == "check":
        line([(5.0, 12.4), (10.0, 17.2), (19.0, 7.0)])
    elif name == "sliders":
        for y, kx in ((6.2, 9.0), (12.0, 15.2), (17.8, 7.3)):
            line([(4.2, y), (kx - 2.7, y)], caps=False, width=lw)
            line([(kx + 2.7, y), (19.8, y)], caps=False, width=lw)
            circle(kx, y, 2.4, fill=False)
    elif name == "leaf":
        outline = _cubic_points((4.2, 20.0), (4.8, 11.8), (11.2, 5.0), (20.2, 3.8), n=20)
        outline += _cubic_points((20.2, 3.8), (19.8, 12.0), (13.6, 18.8), (4.2, 20.0), n=20)
        line(outline, closed=False, caps=False)
        vein = _cubic_points((5.8, 18.6), (9.2, 14.4), (13.0, 10.6), (18.2, 5.8), n=16)
        line(vein, caps=False, width=max(1, lw - 1))
    elif name == "book":
        # 摊开的书：书脊居中，两侧书页带轻微弧度，内页短线提示阅读。
        spine_top, spine_bottom = (12.0, 6.4), (12.0, 19.4)
        left = _cubic_points(spine_top, (9.2, 4.8), (6.2, 4.6), (4.0, 5.7), n=12)
        left += [(4.0, 18.2)]
        left += _cubic_points((4.0, 18.2), (6.5, 17.2), (9.4, 17.6), spine_bottom, n=12)
        right = _cubic_points(spine_top, (14.8, 4.8), (17.8, 4.6), (20.0, 5.7), n=12)
        right += [(20.0, 18.2)]
        right += _cubic_points((20.0, 18.2), (17.5, 17.2), (14.6, 17.6), spine_bottom, n=12)
        line(left, caps=False)
        line(right, caps=False)
        line([spine_top, spine_bottom], width=max(1, lw - 1))
        for dy in (0.0, 3.4):
            line([(6.4, 9.0 + dy), (9.4, 9.8 + dy)], width=max(1, lw - 1), caps=False)
            line([(14.6, 9.8 + dy), (17.6, 9.0 + dy)], width=max(1, lw - 1), caps=False)
    elif name == "shield":
        pts = _cubic_points((12, 3.1), (13.8, 4.2), (16.3, 5.0), (19.2, 5.8), n=8)
        pts += _cubic_points((19.2, 5.8), (19.4, 12.2), (17.5, 17.0), (12, 21.0), n=14)
        pts += _cubic_points((12, 21.0), (6.5, 17.0), (4.6, 12.2), (4.8, 5.8), n=14)
        pts += _cubic_points((4.8, 5.8), (7.7, 5.0), (10.2, 4.2), (12, 3.1), n=8)
        line(pts, caps=False)
        line([(8.5, 12.0), (11.2, 14.6), (15.8, 9.4)], width=max(1, lw))
    elif name == "moon":
        d.ellipse((q(4.6, 4.6)[0], q(4.6, 4.6)[1], q(19.4, 19.4)[0], q(19.4, 19.4)[1]), fill=ink)
        d.ellipse((q(9.0, 1.8)[0], q(9.0, 1.8)[1], q(22.0, 15.0)[0], q(22.0, 15.0)[1]), fill=(0, 0, 0, 0))
    elif name == "clock":
        circle(12, 12, 8.2)
        line([(12, 7.2), (12, 12.1), (15.8, 14.4)])
    elif name == "pine":
        line([(12, 3.0), (6.4, 10.6), (9.6, 10.6), (5.4, 16.2), (9.3, 16.2), (5.0, 21.0), (19.0, 21.0), (14.7, 16.2), (18.6, 16.2), (14.4, 10.6), (17.6, 10.6), (12, 3.0)], closed=False, caps=False)
    elif name == "chevron_down":
        line([(6.2, 9.2), (12, 15.0), (17.8, 9.2)])
    else:
        circle(12, 12, 7.0)

    return img.resize((int(size), int(size)), Image.Resampling.LANCZOS)


def render_brand_icon_image(size: int) -> Image.Image:
    """「松月篝火」品牌徽章：深松绿底、月牙与一簇暖焰，适配 16px 托盘到 256px 图标。"""
    ss = 4 if size <= 64 else 2
    s = max(16, size * ss)
    pad = max(1, int(s * 0.035))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad, pad, s - pad - 1, s - pad - 1), radius=max(3, int(s * 0.265)), fill=255
    )

    # 1. 深松绿底：顶部偏亮、底部沉入夜色，再叠一点炉火暖光
    grad = Image.new("RGBA", (s, s), (0, 0, 0, 255))
    gd = ImageDraw.Draw(grad)
    top = (31, 66, 53)
    bottom = (7, 16, 14)
    for y in range(s):
        t = y / max(1, s - 1)
        c = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        gd.line((0, y, s, y), fill=(*c, 255))
    grad.putalpha(mask)

    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gw = max(24, s // 5)
    small = Image.new("RGBA", (gw, gw), (0, 0, 0, 0))
    sd = ImageDraw.Draw(small)
    for i in range(14, 0, -1):
        u = i / 14.0
        sd.ellipse(
            (gw * 0.5 - gw * 0.5 * u, gw * 0.5 - gw * 0.5 * u, gw * 0.5 + gw * 0.5 * u, gw * 0.5 + gw * 0.5 * u),
            fill=(222, 122, 62, int(68 * (1 - u) ** 1.6)),
        )
    glow.paste(small.resize((s, s), Image.Resampling.BICUBIC), (0, 0), small.resize((s, s), Image.Resampling.BICUBIC))
    glow.putalpha(Image.composite(glow.getchannel("A"), Image.new("L", (s, s), 0), mask))
    img = Image.alpha_composite(grad, glow)
    dr = ImageDraw.Draw(img)

    # 2. 细金边与月光柔晕
    rim = (244, 208, 158, 130 if size > 24 else 165)
    dr.rounded_rectangle(
        (pad + s * 0.008, pad + s * 0.008, s - pad - s * 0.008 - 1, s - pad - s * 0.008 - 1),
        radius=max(3, int(s * 0.25)),
        outline=rim,
        width=max(1, int(s * 0.022)),
    )

    if size >= 24:
        moon_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        md = ImageDraw.Draw(moon_layer)
        mcx, mcy, mr = s * 0.735, s * 0.255, s * 0.095
        md.ellipse((mcx - mr, mcy - mr, mcx + mr, mcy + mr), fill=(255, 240, 206, 240))
        md.ellipse((mcx - mr * 0.38, mcy - mr * 1.18, mcx + mr * 1.62, mcy + mr * 0.82), fill=(0, 0, 0, 0))
        img = Image.alpha_composite(img, moon_layer)
        dr = ImageDraw.Draw(img)
        for sx, sy, sr in ((0.26, 0.24, 0.016), (0.335, 0.34, 0.011), (0.81, 0.435, 0.012), (0.19, 0.43, 0.010)):
            dr.ellipse((s * sx - s * sr, s * sy - s * sr, s * sx + s * sr, s * sy + s * sr), fill=(252, 232, 196, 190))
    else:
        dr.ellipse((s * 0.68, s * 0.19, s * 0.83, s * 0.34), fill=(255, 237, 202, 235))

    # 3. 交叉柴薪 + 余烬微光
    def _wood(p0: tuple[float, float], p1: tuple[float, float], color: tuple[int, int, int, int], width: float) -> None:
        dr.line((p0[0] * s, p0[1] * s, p1[0] * s, p1[1] * s), fill=color, width=max(2, int(s * width)))
        rr = max(1, int(s * width) / 2)
        for xx, yy in (p0, p1):
            dr.ellipse((xx * s - rr, yy * s - rr, xx * s + rr, yy * s + rr), fill=color)

    ww = 0.072 if size > 24 else 0.075
    _wood((0.275, 0.86), (0.75, 0.765), (48, 28, 17, 255), ww)
    _wood((0.745, 0.86), (0.255, 0.76), (72, 42, 24, 255), ww * 0.92)
    _wood((0.29, 0.835), (0.70, 0.77), (130, 73, 36, 150), 0.017)
    dr.ellipse((s * 0.34, s * 0.81, s * 0.70, s * 0.885), fill=(238, 137, 67, 105))

    # 4. 三簇火焰：外层余烬橙、中层金、焰心奶白
    flames = [
        (0.505, 0.855, 0.57, 0.43, 0.04, (238, 126, 61, 248)),
        (0.48, 0.86, 0.48, 0.31, -0.04, (255, 168, 90, 252)),
        (0.525, 0.855, 0.36, 0.23, 0.06, (255, 206, 133, 255)),
        (0.50, 0.86, 0.24, 0.125, 0.03, (255, 244, 214, 255)),
    ]
    if size <= 20:
        flames = [
            (0.505, 0.855, 0.56, 0.42, 0.04, (242, 139, 73, 252)),
            (0.50, 0.86, 0.36, 0.205, 0.04, (255, 210, 143, 255)),
        ]
    for fx, fy, fh, fw, flean, fcol in flames:
        pts = _flame_points(fx * s, fy * s, fh * s, fw * s, lean=flean)
        dr.polygon(pts, fill=fcol)
    # 顶部极细高光，增强玻璃徽章质感
    dr.arc(
        (pad + s * 0.11, pad + s * 0.035, s - pad - s * 0.11, s * 0.56),
        start=206,
        end=328,
        fill=(255, 236, 206, 58 if size > 24 else 36),
        width=max(1, int(s * 0.012)),
    )
    out = img.resize((size, size), Image.Resampling.LANCZOS)
    # 最终再套一次圆角蒙版，确保 LANCZOS 降采样后的四角保持完全透明
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask.resize((size, size), Image.Resampling.LANCZOS)))
    return out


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


def render_frosted_panel(
    width: int,
    height: int,
    radius: float = 22,
    *,
    tint: tuple[int, int, int] = (11, 19, 15),
    alpha: int = 218,
    border: tuple[int, int, int, int] = (246, 216, 178, 58),
    top_glow: int = 18,
    bottom_dim: int = 22,
) -> Image.Image:
    """渲染半透明毛玻璃卡片：深松绿底 + 顶部暖光 + 细金边，可在火光上透出柔和氛围。"""
    width = max(12, int(round(width)))
    height = max(12, int(round(height)))
    ss = 2
    w, h = width * ss, height * ss
    rr = max(1.0, min(float(radius), width / 2.0, height / 2.0) * ss)
    radius_i = max(1, int(round(rr)))

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius_i, fill=255)

    base = Image.new("RGBA", (w, h), (tint[0], tint[1], tint[2], max(0, min(255, int(alpha)))))

    def _row_gradient(top: bool, colour: tuple[int, int, int], strength: int) -> Image.Image:
        band = Image.new("L", (1, h), 0)
        values: list[int] = []
        for y in range(h):
            t = (y / max(1, h - 1)) if top else ((h - 1 - y) / max(1, h - 1))
            values.append(max(0, min(255, int(strength * (t**1.6)))))
        band.putdata(values)
        band = band.resize((w, h), Image.Resampling.BILINEAR)
        layer = Image.new("RGBA", (w, h), (colour[0], colour[1], colour[2], 255))
        layer.putalpha(band)
        return layer

    if top_glow > 0:
        base = Image.alpha_composite(base, _row_gradient(True, (255, 228, 194), int(top_glow)))
    if bottom_dim > 0:
        base = Image.alpha_composite(base, _row_gradient(False, (3, 8, 6), int(bottom_dim)))
    base.putalpha(ImageChops.multiply(base.getchannel("A"), mask))

    draw = ImageDraw.Draw(base, "RGBA")
    inset = max(1, ss // 2)
    draw.rounded_rectangle(
        (inset, inset, w - inset - 1, h - inset - 1),
        radius=max(1, radius_i - inset),
        outline=border,
        width=max(1, int(round(1.15 * ss))),
    )
    if top_glow > 0:
        # 顶部一段极细的暖色反光，像玻璃边缘被营地灯火照亮
        arc_pad = max(6 * ss, radius_i)
        draw.arc(
            (arc_pad, inset + ss, w - arc_pad, min(h - inset - 1, max(28, 40 * ss))),
            start=208,
            end=332,
            fill=(255, 236, 208, max(16, min(58, int(top_glow * 1.7)))),
            width=max(1, ss),
        )
    base.putalpha(ImageChops.multiply(base.getchannel("A"), mask))
    return base.resize((width, height), Image.Resampling.LANCZOS)


def render_scene_shade(
    width: int,
    height: int,
    *,
    top_height: int = 150,
    bottom_height: int = 190,
    top_alpha: int = 150,
    bottom_alpha: int = 210,
) -> Image.Image:
    """给背景叠一层顶部/底部渐暗蒙版：压住高光、托住标题与舞台文案，提升可读性。"""
    width, height = max(1, int(width)), max(1, int(height))
    th = max(0, min(height, int(top_height)))
    bh = max(0, min(height, int(bottom_height)))

    top_band = Image.new("L", (1, height), 0)
    top_vals: list[int] = []
    for y in range(height):
        if y < th and th > 0:
            t = y / float(th)
            top_vals.append(max(0, min(255, int(top_alpha * (1.0 - t) ** 1.8))))
        else:
            top_vals.append(0)
    top_band.putdata(top_vals)

    bottom_band = Image.new("L", (1, height), 0)
    bottom_vals: list[int] = []
    start = max(0, height - bh)
    for y in range(height):
        if y >= start and bh > 0:
            t = (y - start) / float(bh)
            bottom_vals.append(max(0, min(255, int(bottom_alpha * (t**1.35)))))
        else:
            bottom_vals.append(0)
    bottom_band.putdata(bottom_vals)

    alpha = ImageChops.lighter(top_band, bottom_band).resize((width, height), Image.Resampling.BILINEAR)
    img = Image.new("RGBA", (width, height), (4, 10, 8, 255))
    img.putalpha(alpha)
    return img


def photo_image_fast(image: Image.Image) -> tk.PhotoImage | ImageTk.PhotoImage:
    """快速把 RGBA 图交给 Tk：预乘 alpha 直传可避免 ImageTk 的逐像素慢速混合。"""
    if image.mode != "RGBA":
        return ImageTk.PhotoImage(image)
    try:
        root = tk._default_root
        if root is None:
            return ImageTk.PhotoImage(image)
        holder = tk.PhotoImage(master=root, width=image.width, height=image.height)
        premul = image.convert("RGBa")
        block = Image.core.new_block("RGBA", premul.size)
        premul.im.convert2(block, premul.im)
        ImageTk._pyimagingtkcall("PyImagingPhoto", holder, block.ptr)
        return holder
    except Exception:
        return ImageTk.PhotoImage(image)


def render_chronograph_dial_image(
    size: int,
    progress: float,
    accent_hex: str,
    bg_hex: str | None = None,
    track_hex: str = "#283A32",
    ring_width: int = 9,
    clockwise: bool = True,
    show_ticks: bool = True,
    glow_strength: float = 1.0,
) -> Image.Image:
    """「林间刻度」表盘：细刻度、细环轨、暖光进度弧与圆帽光珠；默认透明底，可叠在火光或极光上。"""
    progress = max(0.0, min(1.0, progress))
    ss = 2 if size >= 320 else 3
    s = size * ss
    cx = cy = s / 2.0

    base = (
        Image.new("RGBA", (s, s), hex_to_rgba(bg_hex, 255))
        if bg_hex
        else Image.new("RGBA", (s, s), (0, 0, 0, 0))
    )

    # 1. 外发光（半分辨率模糊，价格低、光晕柔）
    if glow_strength > 0:
        gs = max(96, size // 2)
        gcx = gcy = gs / 2.0
        glow_small = Image.new("RGBA", (gs, gs), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_small)
        gr = gs * 0.375
        grw = max(4, int(ring_width * (gs / size) * 2.15))
        if progress > 0.005:
            start_deg, end_deg = _arc_angles(progress, clockwise)
            gd.arc(
                (gcx - gr, gcy - gr, gcx + gr, gcy + gr),
                start=start_deg,
                end=end_deg,
                fill=hex_to_rgba(accent_hex, int(150 * glow_strength)),
                width=grw,
            )
        else:
            gd.ellipse(
                (gcx - gr, gcy - gr, gcx + gr, gcy + gr),
                outline=hex_to_rgba(accent_hex, int(42 * glow_strength)),
                width=max(2, int(ring_width * (gs / size) * 1.5)),
            )
        glow_small = glow_small.filter(ImageFilter.GaussianBlur(radius=max(4, int(11 * (gs / size)))))
        glow_layer = glow_small.resize((s, s), Image.Resampling.BILINEAR)
        base = Image.alpha_composite(base, glow_layer)

    draw = ImageDraw.Draw(base)

    # 2. 60 刻度外圈与四个方位的细小菱形标记
    if show_ticks:
        outer_r = s * 0.470
        for i in range(60):
            angle = math.radians(i * 6 - 90)
            is_major = i % 5 == 0
            inner_r = outer_r - (7.8 * ss if is_major else 4.0 * ss)
            x1 = cx + inner_r * math.cos(angle)
            y1 = cy + inner_r * math.sin(angle)
            x2 = cx + outer_r * math.cos(angle)
            y2 = cy + outer_r * math.sin(angle)
            color = hex_to_rgba("#B6A78F" if is_major else "#52645A", 190 if is_major else 155)
            draw.line((x1, y1, x2, y2), fill=color, width=max(1, int((1.5 if is_major else 1.0) * ss)))
        for i in range(4):
            angle = math.radians(i * 90 - 90)
            rr = s * 0.444
            px, py = cx + rr * math.cos(angle), cy + rr * math.sin(angle)
            dsize = 2.2 * ss
            draw.polygon(
                [(px, py - dsize), (px + dsize, py), (px, py + dsize), (px - dsize, py)],
                fill=hex_to_rgba("#EAC084", 150),
            )

    # 3. 细环轨 + 内外极细装饰环
    ring_r = s * 0.375
    rw = ring_width * ss
    draw.ellipse(
        (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
        outline=hex_to_rgba(track_hex, 235),
        width=rw,
    )
    for radius_frac, color, alpha in (
        (0.421, "#7E6F59", 68),
        (0.336, "#405247", 110),
    ):
        dr = s * radius_frac
        draw.ellipse(
            (cx - dr, cy - dr, cx + dr, cy + dr),
            outline=hex_to_rgba(color, alpha),
            width=max(1, int(1.0 * ss)),
        )

    # 4. 抗锯齿进度弧 + 圆润端点帽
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
        cap_r = rw / 2.0 - 0.5
        mid_r = ring_r - rw / 2.0
        for deg in (start_deg, end_deg):
            rad = math.radians(deg)
            px = cx + mid_r * math.cos(rad)
            py = cy + mid_r * math.sin(rad)
            draw.ellipse((px - cap_r, py - cap_r, px + cap_r, py + cap_r), fill=accent_rgba)

        # 进度前端光珠：奶油色高光，像跳跃的火星
        tip_deg = end_deg if clockwise else start_deg
        tip_rad = math.radians(tip_deg)
        tx = cx + mid_r * math.cos(tip_rad)
        ty = cy + mid_r * math.sin(tip_rad)
        halo_r = cap_r * 1.55
        draw.ellipse((tx - halo_r, ty - halo_r, tx + halo_r, ty + halo_r), fill=hex_to_rgba(accent_hex, 60))
        dot_r = cap_r * 0.5
        draw.ellipse(
            (tx - dot_r, ty - dot_r, tx + dot_r, ty + dot_r),
            fill=(255, 247, 228, 245),
        )
    else:
        # 尚未开始累计时，在 12 点方向留一粒微光种子
        px, py = cx, cy - ring_r
        nub = max(2, rw * 0.28)
        draw.ellipse((px - nub, py - nub, px + nub, py + nub), fill=hex_to_rgba(accent_hex, 140))

    return base.resize((size, size), Image.Resampling.LANCZOS)


def render_chronograph_dial(
    size: int,
    progress: float,
    accent_hex: str,
    bg_hex: str | None = None,
    track_hex: str = "#283A32",
    ring_width: int = 9,
    clockwise: bool = True,
    show_ticks: bool = True,
    glow_strength: float = 1.0,
) -> tk.PhotoImage | ImageTk.PhotoImage:
    return photo_image_fast(
        render_chronograph_dial_image(
            size,
            progress,
            accent_hex,
            bg_hex,
            track_hex,
            ring_width,
            clockwise,
            show_ticks,
            glow_strength,
        )
    )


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
        bg = "#07110F"
        glow_a = (140, 197, 164, 70)   # 松风苔绿
        glow_b = (131, 199, 197, 34)   # 夜色青蓝
    elif theme == "complete":
        bg = "#0A120D"
        glow_a = (234, 192, 132, 82)   # 暖金余晖
        glow_b = (140, 197, 164, 32)
    else:  # alert
        bg = "#0C0E0B"
        glow_a = (237, 149, 85, 82)   # 篝火琥珀
        glow_b = (225, 125, 102, 32)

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


def _rounded_rect_points(
    x1: float, y1: float, x2: float, y2: float, r: float, segments: int = 8
) -> list[float]:
    """生成精确圆弧倒角多边形顶点（配合 smooth=False 使用，彻底消除 Tk B-spline 边缘歪曲与锯齿鼓包）。"""
    ix1, iy1, ix2, iy2 = round(x1), round(y1), round(x2), round(y2)
    r = max(1.0, min(float(r), (ix2 - ix1) / 2.0, (iy2 - iy1) / 2.0))
    pts: list[float] = []
    # 顺时针四个 90° 真圆弧：右上、右下、左下、左上
    corners = (
        (ix2 - r, iy1 + r, -math.pi / 2.0, 0.0),
        (ix2 - r, iy2 - r, 0.0, math.pi / 2.0),
        (ix1 + r, iy2 - r, math.pi / 2.0, math.pi),
        (ix1 + r, iy1 + r, math.pi, 1.5 * math.pi),
    )
    for cx, cy, a0, a1 in corners:
        for i in range(segments + 1):
            ang = a0 + (a1 - a0) * (i / segments)
            pts.append(cx + r * math.cos(ang))
            pts.append(cy + r * math.sin(ang))
    return pts


class PillButton(tk.Canvas):
    """圆角现代按钮（零延迟纯矢量渲染，支持 120Hz 窗口流畅缩放与自定义悬停态）。"""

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
        self._bg_hex = bg
        self._hover_bg_hex = hover_bg
        self._border_hex = border
        self._hover_border_hex = hover_border or border
        self._fg = fg
        self._font = (FONT_ZH, font_size, "bold" if bold else "normal")
        self._hovered = False

        pts = _rounded_rect_points(1, 1, width - 2, height - 2, radius)
        self._bg_item = self.create_polygon(
            pts,
            smooth=False,
            fill=bg,
            outline=border if border else "",
            width=1 if border else 0,
        )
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

    def set_width(self, new_width: int) -> None:
        w = max(40, int(new_width))
        if abs(w - self._btn_w) < 2:
            return
        self._btn_w = w
        self.configure(width=w)
        pts = _rounded_rect_points(1, 1, w - 2, self._btn_h - 2, self._radius)
        self.coords(self._bg_item, *pts)
        self.coords(self._txt_item, w / 2, self._btn_h / 2)

    def set_style(
        self,
        bg: str,
        hover_bg: str,
        fg: str,
        border: str,
        hover_border: str | None = None,
    ) -> None:
        self._bg_hex = bg
        self._hover_bg_hex = hover_bg
        self._border_hex = border
        self._hover_border_hex = hover_border or border
        self._fg = fg
        self.itemconfigure(
            self._bg_item,
            fill=self._hover_bg_hex if self._hovered else self._bg_hex,
            outline=(self._hover_border_hex if self._hovered else self._border_hex) or "",
        )
        self.itemconfigure(self._txt_item, fill=fg)

    def _on_enter(self, _e=None) -> None:
        self._hovered = True
        self.itemconfigure(
            self._bg_item,
            fill=self._hover_bg_hex,
            outline=self._hover_border_hex or "",
        )

    def _on_leave(self, _e=None) -> None:
        self._hovered = False
        self.itemconfigure(
            self._bg_item,
            fill=self._bg_hex,
            outline=self._border_hex or "",
        )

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
