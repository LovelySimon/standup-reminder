"""沉浸式「松间篝火」背景：载入 Blender 渲染的循环动图，并提供无资源时的优雅降级。

动图由 ``tools/blender/build_campfire.py`` 建模、逐帧渲染并打包为动画 WebP。
运行时不依赖 Blender：仅用 Pillow 解码当前帧、按窗口比例裁切，然后交给 Tk 显示。
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter

WEBP_PATH = Path("assets") / "ambient" / "campfire_loop.webp"
POSTER_PATH = Path("assets") / "ambient" / "campfire_poster.png"
DUSK_PATH = Path("assets") / "ambient" / "campfire_dusk.png"

# 离线兜底背景（当 Blender 资产尚未打包或缺失时仍保持可用、不死黑）
_FALLBACK_CACHE: dict[tuple[int, int, bool], Image.Image] = {}


def asset_root() -> Path:
    """源码运行取项目根目录；PyInstaller 打包后取解包目录。"""
    frozen_base = getattr(sys, "_MEIPASS", None)
    if frozen_base:
        return Path(frozen_base)
    return Path(__file__).resolve().parent


def ambient_asset(relative: Path | str) -> Path:
    return asset_root() / Path(relative)


def has_campfire_loop() -> bool:
    return ambient_asset(WEBP_PATH).is_file()


def cover_geometry(
    src_w: int, src_h: int, dst_w: int, dst_h: int
) -> tuple[int, int, int, int]:
    """等比铺满窗口（cover）所需的目标尺寸与居中裁切偏移。"""
    dst_w = max(1, int(dst_w))
    dst_h = max(1, int(dst_h))
    src_w = max(1, int(src_w))
    src_h = max(1, int(src_h))
    scale = max(dst_w / src_w, dst_h / src_h)
    scaled_w = max(dst_w, int(round(src_w * scale)))
    scaled_h = max(dst_h, int(round(src_h * scale)))
    left = max(0, (scaled_w - dst_w) // 2)
    top = max(0, (scaled_h - dst_h) // 2)
    return scaled_w, scaled_h, left, top


def cover_image(src: Image.Image, size: tuple[int, int], resample: int = Image.Resampling.BILINEAR) -> Image.Image:
    """将图片等比裁切铺满给定窗口尺寸。"""
    dst_w, dst_h = max(1, int(size[0])), max(1, int(size[1]))
    sw, sh = src.size
    if (sw, sh) == (dst_w, dst_h):
        return src.copy()
    scaled_w, scaled_h, left, top = cover_geometry(sw, sh, dst_w, dst_h)
    resized = src.resize((scaled_w, scaled_h), resample)
    if (scaled_w, scaled_h) == (dst_w, dst_h):
        return resized
    return resized.crop((left, top, left + dst_w, top + dst_h))


class CampfireAnimation:
    """按需解码循环动画 WebP，避免一次性把全部帧常驻内存。"""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else ambient_asset(WEBP_PATH)
        self._im = Image.open(self.path)
        self.frame_count = max(1, int(getattr(self._im, "n_frames", 1)))
        self.frame_size = self._im.size
        self.frame_duration_ms = self._read_frame_duration()
        self.duration_ms = self.frame_count * self.frame_duration_ms
        self._cursor = 0
        self._cover_key: tuple[int, int] | None = None
        self._cover_geom: tuple[int, int, int, int] | None = None
        self._cover_layer: Image.Image | None = None

    def _read_frame_duration(self) -> int:
        try:
            self._im.seek(0)
            self._im.load()
            duration = int(self._im.info.get("duration", 84) or 84)
            return max(20, min(500, duration))
        except Exception:
            return 84

    def frame_at(self, index: int, size: tuple[int, int]) -> Image.Image:
        """返回按 cover 裁切到 ``size`` 的 RGB 帧。"""
        index = int(index) % self.frame_count
        dst_w, dst_h = max(1, int(size[0])), max(1, int(size[1]))
        key = (dst_w, dst_h)
        if key != self._cover_key:
            self._cover_key = key
            self._cover_geom = cover_geometry(self.frame_size[0], self.frame_size[1], dst_w, dst_h)
            self._cover_layer = None
        # 顺序播放时按前向 seek 更快；跳帧时直接定位。
        self._im.seek(index)
        frame = self._im.convert("RGB")
        scaled_w, scaled_h, left, top = self._cover_geom or (dst_w, dst_h, 0, 0)
        if (scaled_w, scaled_h) == (dst_w, dst_h) and not left and not top:
            return frame
        # 一次完成「缩放 + 居中裁切」：在源图坐标里取对应窗口，避免多一次大图 crop。
        src_w, src_h = self.frame_size
        sx0 = left * src_w / float(scaled_w)
        sy0 = top * src_h / float(scaled_h)
        sx1 = (left + dst_w) * src_w / float(scaled_w)
        sy1 = (top + dst_h) * src_h / float(scaled_h)
        return frame.resize((dst_w, dst_h), Image.Resampling.BILINEAR, box=(sx0, sy0, sx1, sy1))

    def close(self) -> None:
        try:
            self._im.close()
        except Exception:
            pass


def load_still(
    relative: Path | str,
    size: tuple[int, int],
    *,
    fallback_lit: bool = True,
    resample: int = Image.Resampling.LANCZOS,
) -> Image.Image:
    """载入静帧并铺满窗口；若资产缺失则使用程序化兜底背景。"""
    path = ambient_asset(relative)
    if path.is_file():
        try:
            with Image.open(path) as im:
                return cover_image(im.convert("RGB"), size, resample=resample)
        except Exception:
            pass
    return render_fallback_backdrop(size[0], size[1], lit=fallback_lit)


def render_fallback_backdrop(width: int, height: int, lit: bool = True) -> Image.Image:
    """Cel-shaded 松林夜色兜底图；资产可用时不会出现在成品里。"""
    w, h = max(200, int(width)), max(150, int(height))
    key = (w, h, lit)
    cached = _FALLBACK_CACHE.get(key)
    if cached is not None:
        return cached.copy()

    img = Image.new("RGB", (w, h), "#08110F")
    px = img.load()
    # 夜空竖直渐变：墨青 → 近地平线处带一点松绿与暖光
    top = (6, 14, 14)
    mid = (10, 24, 22)
    bottom = (20, 30, 22)
    for y in range(h):
        t = y / max(1, h - 1)
        if t < 0.55:
            u = t / 0.55
            c = tuple(int(top[i] + (mid[i] - top[i]) * u) for i in range(3))
        else:
            u = (t - 0.55) / 0.45
            c = tuple(int(mid[i] + (bottom[i] - mid[i]) * u) for i in range(3))
        for x in range(w):
            px[x, y] = c

    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    def glow(cx: float, cy: float, rx: float, radius_fraction: float, color: tuple[int, int, int, int]) -> None:
        g = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(g)
        gd.ellipse((cx - rx, cy - rx * radius_fraction, cx + rx, cy + rx * radius_fraction), fill=color)
        g = g.filter(ImageFilter.GaussianBlur(radius=max(16, w // 9)))
        layer.alpha_composite(g)

    # 远处山脊与暖色地平线余晖
    glow(w * 0.5, h * 0.88, w * 0.48, 0.42, (210, 112, 54, 46 if lit else 26))
    rng = random.Random(20261226)
    ridge = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ridge)
    base = h * 0.79
    pts = [(0, h)]
    for i in range(0, 25):
        x = w * i / 24.0
        y = base - h * 0.08 * math.sin(i * 0.52 + 0.7) - h * 0.04 * math.sin(i * 1.37)
        pts.append((x, y))
    pts.append((w, h))
    rd.polygon(pts, fill=(10, 24, 22, 255))
    layer.alpha_composite(ridge)

    # 松树剪影（左右前景 + 远处小树）
    def draw_pine(draw: ImageDraw.ImageDraw, x: float, base_y: float, tree_h: float, spread: float, color: tuple[int, int, int, int]) -> None:
        trunk_w = max(2.0, spread * 0.1)
        draw.rectangle((x - trunk_w / 2, base_y - tree_h * 0.78, x + trunk_w / 2, base_y), fill=color)
        tiers = 5
        for i in range(tiers):
            frac = i / (tiers - 1)
            tip_y = base_y - tree_h * (0.35 + 0.66 * frac)
            bot_y = base_y - tree_h * (0.2 + 0.45 * frac)
            half = spread * (0.94 - 0.66 * frac)
            droop = tree_h * 0.055
            points = [
                (x, tip_y),
                (x + half * 0.55, (tip_y + bot_y) * 0.5),
                (x + half, bot_y),
                (x + half * 0.38, bot_y - droop * 0.55),
                (x, bot_y + droop * 0.25),
                (x - half * 0.38, bot_y - droop * 0.55),
                (x - half, bot_y),
                (x - half * 0.55, (tip_y + bot_y) * 0.5),
            ]
            draw.polygon(points, fill=color)

    far = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(far)
    for xfrac, bh, th, sp in [
        (0.04, 0.80, 0.26, 0.045), (0.12, 0.80, 0.34, 0.055), (0.20, 0.81, 0.25, 0.042),
        (0.76, 0.81, 0.27, 0.047), (0.86, 0.80, 0.36, 0.058), (0.95, 0.80, 0.30, 0.052),
        (0.30, 0.82, 0.17, 0.032), (0.66, 0.82, 0.19, 0.034),
    ]:
        draw_pine(fd, w * xfrac, h * bh, h * th, w * sp, (12, 30, 26, 235))
    layer.alpha_composite(far)

    near = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    nd = ImageDraw.Draw(near)
    for xfrac, bh, th, sp in [
        (-0.02, 1.02, 0.58, 0.095), (0.09, 1.02, 0.68, 0.1), (0.95, 1.02, 0.62, 0.095),
        (1.05, 1.02, 0.74, 0.105),
    ]:
        draw_pine(nd, w * xfrac, h * bh, h * th, w * sp, (5, 13, 11, 255))
    # 地面
    ground_y = h * 0.885
    nd.polygon([(0, h), (0, ground_y + h * 0.02), (w * 0.28, ground_y + h * 0.012), (w * 0.52, ground_y + h * 0.03), (w * 0.78, ground_y + h * 0.01), (w, ground_y + h * 0.025), (w, h)], fill=(6, 13, 10, 255))
    layer.alpha_composite(near)

    # 星空（固定种子）
    star = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(star)
    for _ in range(120):
        sx = rng.uniform(0, w)
        sy = rng.uniform(0, h * 0.62)
        sr = rng.choice([0.6, 0.8, 1.0, 1.3, 1.7])
        alpha = int(rng.uniform(60, 210) * (1 - sy / (h * 0.75)))
        sd.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(244, 230, 202, max(25, alpha)))
    layer.alpha_composite(star)

    if lit:
        # 兜底篝火：暖色光斑 + 三簇火焰轮廓（正式资产为 Blender 渲染）
        fx, fy = w * 0.52, h * 0.88
        glow(fx, fy - h * 0.12, w * 0.23, 1.0, (244, 139, 70, 86))
        fl = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        fl_d = ImageDraw.Draw(fl)
        fscale = min(w, h)
        outer = [
            (fx, fy - fscale * 0.31), (fx + fscale * 0.055, fy - fscale * 0.12),
            (fx + fscale * 0.10, fy - fscale * 0.03), (fx + fscale * 0.065, fy + fscale * 0.01),
            (fx, fy + fscale * 0.025), (fx - fscale * 0.065, fy + fscale * 0.01),
            (fx - fscale * 0.095, fy - fscale * 0.055), (fx - fscale * 0.045, fy - fscale * 0.13),
        ]
        fl_d.polygon(outer, fill=(255, 137, 68, 230))
        inner = [
            (fx + fscale * 0.015, fy - fscale * 0.21), (fx + fscale * 0.055, fy - fscale * 0.08),
            (fx + fscale * 0.05, fy - fscale * 0.005), (fx, fy + fscale * 0.02),
            (fx - fscale * 0.05, fy - fscale * 0.01), (fx - fscale * 0.035, fy - fscale * 0.1),
        ]
        fl_d.polygon(inner, fill=(255, 212, 136, 245))
        layer.alpha_composite(fl)

    out = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    _FALLBACK_CACHE[key] = out.copy()
    return out


def iter_scene_files() -> Iterable[Path]:
    for rel in (WEBP_PATH, POSTER_PATH, DUSK_PATH):
        yield ambient_asset(rel)


if __name__ == "__main__":  # pragma: no cover - 手工检查用
    for path in iter_scene_files():
        print(path, path.exists(), path.stat().st_size if path.exists() else "-")
    if has_campfire_loop():
        anim = CampfireAnimation()
        print("frames", anim.frame_count, "duration_ms", anim.duration_ms, "size", anim.frame_size)
        anim.frame_at(0, (900, 600)).save(".tmp/ambient_probe.png")
