"""沉浸模式与「松间夜营」视觉资产测试。

覆盖：配置持久化、Blender 篝火动图的资产契约与无缝循环、封面裁切、
降级背景、品牌图标/线性图标与毛玻璃渲染器的基本不变量。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

import ambient
from config import AppConfig, ConfigStore
from dashboard import (
    _format_compact,
    _immersive_dial_size,
    _pick_monitor_rect,
    _render_dial_halo,
    _today_cn,
)
from win_monitor import MonitorRect
from ui_kit import (
    FONT_DISPLAY,
    FONT_ZH,
    _load_pil_font,
    _resolve_pil_font_file,
    render_brand_icon_image,
    render_frosted_panel,
    render_line_icon,
    render_scene_shade,
    render_text_layer,
)

ICON_NAMES = [
    "flame", "sparkles", "arrow_up", "pause", "play", "refresh", "reset",
    "maximize", "file", "tray", "power", "close", "check", "sliders",
    "leaf", "book", "shield", "moon", "clock", "pine", "chevron_down",
]


class ImmersiveConfigTests(unittest.TestCase):
    def test_default_is_off_for_calm_background(self) -> None:
        self.assertFalse(AppConfig().immersive_mode)

    def test_roundtrip_persists_immersive_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(Path(tmp))
            cfg = AppConfig(immersive_mode=True, window_width=1120, window_height=760)
            store.save_config(cfg)
            loaded = store.load_config()
            self.assertTrue(loaded.immersive_mode)
            self.assertEqual((loaded.window_width, loaded.window_height), (1120, 760))

    def test_legacy_config_without_field_defaults_to_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(Path(tmp))
            legacy = {"sit_limit_minutes": 45, "play_sound": True}
            store.config_path.write_text(json.dumps(legacy), encoding="utf-8")
            loaded = store.load_config()
            self.assertEqual(loaded.sit_limit_minutes, 45)
            self.assertFalse(loaded.immersive_mode)

    def test_sanitize_coerces_truthy_value(self) -> None:
        cfg = AppConfig(immersive_mode=1)  # type: ignore[arg-type]
        self.assertIs(cfg.sanitize().immersive_mode, True)


class AmbientMathTests(unittest.TestCase):
    def test_cover_geometry_preserves_center(self) -> None:
        sw, sh, left, top = ambient.cover_geometry(900, 600, 1120, 760)
        self.assertGreaterEqual(sw, 1120)
        self.assertGreaterEqual(sh, 760)
        self.assertEqual(left, (sw - 1120) // 2)
        self.assertEqual(top, (sh - 760) // 2)
        # 3:2 源图铺 1120x760：宽度撑满、上下略裁
        self.assertEqual(sw, 1140)
        self.assertEqual(sh, 760)
        self.assertEqual(left, 10)
        self.assertEqual(top, 0)

    def test_cover_image_outputs_requested_size(self) -> None:
        src = Image.new("RGB", (900, 600), (20, 40, 30))
        out = ambient.cover_image(src, (780, 560), resample=Image.Resampling.BILINEAR)
        self.assertEqual(out.size, (780, 560))

    def test_fallback_backdrop_is_deterministic_and_correct_size(self) -> None:
        a = ambient.render_fallback_backdrop(360, 220, lit=True)
        b = ambient.render_fallback_backdrop(360, 220, lit=True)
        self.assertEqual(a.size, (360, 220))
        self.assertEqual(a.mode, "RGB")
        self.assertEqual(a.tobytes(), b.tobytes())
        dark = ambient.render_fallback_backdrop(360, 220, lit=False)
        self.assertNotEqual(a.tobytes(), dark.tobytes())

    def test_load_still_falls_back_when_asset_missing(self) -> None:
        out = ambient.load_still(Path("definitely-missing-backdrop.png"), (420, 260))
        self.assertEqual(out.size, (420, 260))


class CampfireAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.loop_path = ambient.ambient_asset(ambient.WEBP_PATH)
        if not cls.loop_path.is_file():
            raise unittest.SkipTest("Blender 篝火动图资产尚未生成")

    def test_loop_contract(self) -> None:
        self.assertEqual(self.loop_path.suffix.lower(), ".webp")
        with Image.open(self.loop_path) as im:
            self.assertEqual(im.size, (900, 600))
            self.assertEqual(im.format, "WEBP")
            self.assertGreaterEqual(getattr(im, "n_frames", 1), 72)
            self.assertEqual(getattr(im, "n_frames", 1), 96)
        anim = ambient.CampfireAnimation(self.loop_path)
        try:
            self.assertEqual(anim.frame_size, (900, 600))
            self.assertGreaterEqual(anim.duration_ms, 7000)
            self.assertLessEqual(anim.duration_ms, 9000)
            self.assertGreaterEqual(anim.frame_duration_ms, 70)
            self.assertLessEqual(anim.frame_duration_ms, 100)
        finally:
            anim.close()

    def test_poster_and_dusk_are_high_resolution(self) -> None:
        for relative in (ambient.POSTER_PATH, ambient.DUSK_PATH):
            path = ambient.ambient_asset(relative)
            self.assertTrue(path.is_file(), f"missing {relative}")
            with Image.open(path) as im:
                self.assertEqual(im.size, (1440, 960))
                self.assertIn(im.format, ("PNG", "WEBP", "JPEG"))
        #  dusk 必须是「火未点燃」，整体亮度应低于点亮海报
        poster = ambient.cover_image(Image.open(ambient.ambient_asset(ambient.POSTER_PATH)).convert("RGB"), (360, 240))
        dusk = ambient.cover_image(Image.open(ambient.ambient_asset(ambient.DUSK_PATH)).convert("RGB"), (360, 240))
        self.assertGreater(sum(ImageStat.Stat(poster).mean), sum(ImageStat.Stat(dusk).mean))

    def test_animation_frames_decode_and_cover(self) -> None:
        anim = ambient.CampfireAnimation(self.loop_path)
        try:
            f0 = anim.frame_at(0, (780, 560))
            mid = anim.frame_at(anim.frame_count // 2, (780, 560))
            self.assertEqual(f0.size, (780, 560))
            self.assertEqual(mid.size, (780, 560))
            diff = ImageChops.difference(f0, mid)
            self.assertGreater(sum(ImageStat.Stat(diff).mean), 0.25)
        finally:
            anim.close()

    def test_loop_seam_is_continuous(self) -> None:
        anim = ambient.CampfireAnimation(self.loop_path)
        try:
            n = anim.frame_count
            g = [anim.frame_at(i, (300, 200)) for i in (0, 1, n - 2, n - 1)]

            def delta(a: Image.Image, b: Image.Image) -> float:
                return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean)

            seam = delta(g[3], g[0])          # 末帧 → 首帧
            adjacent = delta(g[0], g[1])      # 普通相邻帧
            adjacent2 = delta(g[2], g[3])
            baseline = max(adjacent, adjacent2, 0.2)
            self.assertLess(seam, baseline * 2.8, f"loop seam jump {seam:.3f} vs adjacent {baseline:.3f}")
        finally:
            anim.close()


class UIKitRenderTests(unittest.TestCase):
    def test_brand_icon_has_rounded_transparent_corners_and_opaque_center(self) -> None:
        for size in (16, 32, 64, 256):
            icon = render_brand_icon_image(size)
            self.assertEqual(icon.size, (size, size))
            self.assertEqual(icon.mode, "RGBA")
            self.assertEqual(icon.getpixel((0, 0))[3], 0)
            self.assertGreater(icon.getpixel((size // 2, size // 2))[3], 200)

    def test_line_icons_render_non_empty(self) -> None:
        for name in ICON_NAMES:
            icon = render_line_icon(name, 18, "#F5EAD8")
            self.assertEqual(icon.size, (18, 18))
            self.assertEqual(icon.mode, "RGBA")
            self.assertIsNotNone(icon.getchannel("A").getbbox(), name)

    def test_frosted_panel_translucency_and_border(self) -> None:
        panel = render_frosted_panel(320, 180, 20, alpha=196)
        self.assertEqual(panel.size, (320, 180))
        self.assertEqual(panel.mode, "RGBA")
        center = panel.getpixel((160, 90))
        self.assertGreater(center[3], 140)
        self.assertLess(center[3], 250)
        self.assertEqual(panel.getpixel((0, 0))[3], 0)

    def test_scene_shade_is_darker_at_top_and_stage(self) -> None:
        shade = render_scene_shade(400, 300, top_height=70, bottom_height=90)
        self.assertEqual(shade.size, (400, 300))
        self.assertEqual(shade.mode, "RGBA")
        self.assertGreater(shade.getpixel((200, 2))[3], 80)
        self.assertGreater(shade.getpixel((200, 297))[3], 80)
        self.assertLess(shade.getpixel((200, 150))[3], 20)

    def test_immersive_font_files_resolve_for_noto_and_yahei(self) -> None:
        if _resolve_pil_font_file(FONT_DISPLAY, True) is None:
            self.skipTest("本机未找到可用的中文衬线字体文件")
        for family, bold in ((FONT_DISPLAY, True), (FONT_DISPLAY, False), (FONT_ZH, True), (FONT_ZH, False)):
            font = _load_pil_font(family, 48, bold)
            self.assertIsNotNone(font, f"{family} bold={bold}")
            self.assertGreater(font.getbbox("23:20")[2], 10)

    def test_text_layer_is_supersampled_antialiased_and_transparent(self) -> None:
        layer = render_text_layer(
            420,
            300,
            [
                ("23:20", FONT_DISPLAY, 64, True, "#FFF6E6", 210, 120),
                ("实时累计中", FONT_ZH, 14, True, "#C8DBA4", 210, 210),
            ],
            dpi=96.0,
            supersample=3,
        )
        self.assertIsNotNone(layer)
        self.assertEqual(layer.size, (420, 300))
        self.assertEqual(layer.mode, "RGBA")
        alpha = layer.getchannel("A")
        self.assertEqual(alpha.getpixel((0, 0)), 0)
        # 3× 超采样 + LANCZOS 缩小：边缘必须出现大量中间 alpha，而不是 0/255 硬切。
        histogram = alpha.histogram()
        soft_edge_pixels = sum(histogram[1:255])
        self.assertGreater(soft_edge_pixels, 250, "text edge has no antialiasing gradient")
        self.assertGreater(alpha.getextrema()[1], 200)
        ink = layer.getbbox()
        self.assertIsNotNone(ink)
        self.assertGreater(ink[2] - ink[0], 120)
        self.assertGreater(ink[3] - ink[1], 90)

    def test_text_layer_returns_none_when_font_missing_for_tk_fallback(self) -> None:
        from unittest import mock

        with mock.patch("ui_kit._load_pil_font", return_value=None):
            layer = render_text_layer(200, 100, [("23:20", FONT_DISPLAY, 40, True, "#FFF6E6", 100, 50)])
        self.assertIsNone(layer)


class DashboardHelperTests(unittest.TestCase):
    def test_compact_duration_format(self) -> None:
        self.assertEqual(_format_compact(0), "0s")
        self.assertEqual(_format_compact(18), "18s")
        self.assertEqual(_format_compact(42 * 60), "42m")
        self.assertEqual(_format_compact(3 * 3600 + 12 * 60), "3h 12m")
        self.assertEqual(_format_compact(3600 + 5 * 60 + 59), "1h 05m")

    def test_today_label_has_chinese_month_and_weekday(self) -> None:
        label = _today_cn()
        self.assertIn("月", label)
        self.assertIn("周", label)

    def test_immersive_dial_scales_with_screen_and_stays_bounded(self) -> None:
        self.assertEqual(_immersive_dial_size(1920, 1080) % 8, 0)
        self.assertGreater(_immersive_dial_size(1920, 1080), _immersive_dial_size(1366, 768))
        self.assertGreaterEqual(_immersive_dial_size(800, 600), 200)
        self.assertLessEqual(_immersive_dial_size(3840, 2160), 760)

    def test_immersive_monitor_picks_largest_overlap(self) -> None:
        mons = [
            MonitorRect(0, 0, 1920, 1080, True),
            MonitorRect(1920, 0, 2560, 1440, False),
        ]
        self.assertEqual(_pick_monitor_rect(1950, 100, 1000, 700, mons), (1920, 0, 2560, 1440))
        self.assertEqual(_pick_monitor_rect(100, 100, 1000, 700, mons), (0, 0, 1920, 1080))
        self.assertEqual(_pick_monitor_rect(10, 20, 800, 600, []), (0, 0, 800, 600))

    def test_immersive_halo_is_translucent_soft_disc(self) -> None:
        halo = _render_dial_halo(320)
        self.assertEqual(halo.size, (320, 320))
        self.assertEqual(halo.mode, "RGBA")
        self.assertGreater(halo.getpixel((160, 160))[3], 100)
        self.assertEqual(halo.getpixel((1, 1))[3], 0)


if __name__ == "__main__":
    unittest.main()
