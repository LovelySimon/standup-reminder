#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pinewood Nights — post-processor for the Blender campfire render.

Takes the raw Eevee PNGs from .tmp/campfire (which are intentionally a little
flat, with no bloom and no stars in the sky beyond simple dots) and produces:

  assets/ambient/campfire_loop.webp   900x600, 96 frames, 12 fps, 8 s seamless loop
  assets/ambient/campfire_poster.png  1440x960 lit poster
  assets/ambient/campfire_dusk.png    1440x960 unlit / embers dusk version
  assets/ambient/campfire_loop.gif    600x400 preview (optional)
  .tmp/campfire/contact_sheet.jpg      8-frame QA contact sheet
  .tmp/campfire/qa.json                measured stats + loop-seam check

Everything is deterministic and loop-safe: the procedural smoke/mist is sampled
from FFT-periodic tiles with integer-period drift and the grain is seeded per
frame from a cyclic index.

Requires numpy + Pillow (the DSH workspace runtime provides both):
  C:\\Users\\Administrator\\.dsh\\dsh-runtimes\\dsh-primary-runtime\\dependencies\\python\\python.exe
      tools/blender/postprocess_campfire.py --mode all

Modes: preview | stills | loop | gif | contact | all
"""

import os
import sys
import json
import math
import time
import argparse

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.path.join(ROOT, ".tmp", "campfire")
FRAMES_DIR = os.path.join(WORK, "frames")
ASSETS_DIR = os.path.join(ROOT, "assets", "ambient")
META_PATH = os.path.join(WORK, "meta.json")
QA_PATH = os.path.join(WORK, "qa.json")

OUT_W, OUT_H = 900, 600
N_FRAMES = 96
FPS = 12
TAU = math.tau


# ---------------------------------------------------------------------------
#  small numeric helpers
# ---------------------------------------------------------------------------
def clamp(x, a=0.0, b=1.0):
    return np.clip(x, a, b)


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a + 1e-12), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def load_raw(path, size):
    """Load raw render, downscale with Lanczos, return float RGB [0,1]."""
    im = Image.open(path).convert("RGB")
    if im.size != size:
        im = im.resize(size, Image.LANCZOS)
    return im


def to_float(im):
    return np.asarray(im, dtype=np.float32) / 255.0


def to_image(arr):
    a = np.clip(arr, 0.0, 1.0) * 255.0 + 0.5
    return Image.fromarray(a.astype(np.uint8), "RGB")


def blur_im(im, sigma):
    if sigma <= 0.01:
        return im
    return im.filter(ImageFilter.GaussianBlur(float(sigma)))


def blur_float(arr, sigma):
    """RGB float blur via PIL (8-bit intermediate; only used for soft glow layers)."""
    if sigma <= 0.01:
        return arr
    im = to_image(arr)
    return to_float(blur_im(im, sigma))


def periodic_noise(h, w, seed, fx=0.020, fy=0.008, octaves=2):
    """Smooth, tileable noise field built by FFT filtering (period = image size)."""
    rng = np.random.default_rng(seed)
    fx_axis = np.fft.fftfreq(w)[None, :]
    fy_axis = np.fft.fftfreq(h)[:, None]
    out = np.zeros((h, w), dtype=np.float64)
    amp = 1.0
    for o in range(octaves):
        wn = rng.standard_normal((h, w))
        F = np.fft.fft2(wn)
        fxx = fx * (2.0 ** o)
        fyy = fy * (2.0 ** o)
        filt = np.exp(-((fx_axis / fxx) ** 2 + (fy_axis / fyy) ** 2))
        layer = np.real(np.fft.ifft2(F * filt))
        layer /= (layer.std() + 1e-9)
        out += amp * layer
        amp *= 0.55
    out = (out - out.mean()) / (out.std() + 1e-9)
    # map to a pleasant 0..1 range (most mass between 0.15 and 0.85)
    out = 0.5 + 0.30 * np.clip(out / 1.6, -1.6, 1.6)
    return out.astype(np.float32)


class PostContext:
    def __init__(self, meta, W, H, mode="fire", seed=20261226, t=0.0):
        self.meta = meta
        self.W, self.H = W, H
        self.s = H / 600.0  # pixel scale relative to the 900x600 reference
        self.mode = mode
        self.t = t
        self.seed = seed
        ys, xs = np.mgrid[0:H, 0:W]
        self.X = (xs + 0.5) / W
        self.Y = (ys + 0.5) / H
        xs_n = self.X.astype(np.float32)
        ys_n = self.Y.astype(np.float32)
        self.xs = xs_n
        self.ys = ys_n
        # precomputed static masks
        self.focus_mask = self._focus_mask()
        self.vignette = self._vignette()
        self.static_mul = self._static_mul()
        # periodic tiles for smoke / mist (built once per resolution+seed)
        self.smoke_tile = periodic_noise(H, W, seed + 11, fx=0.020, fy=0.0085, octaves=2)
        self.mist_tile = periodic_noise(H, W, seed + 23, fx=0.0055, fy=0.016, octaves=2)
        self.smoke_tile2 = periodic_noise(H, W, seed + 37, fx=0.034, fy=0.014, octaves=2)

    # ---- static masks -----------------------------------------------------
    def _focus_mask(self):
        xs, ys = self.xs, self.ys
        # focus column around the fire (covers the full flame + logs + ring)
        mx = (xs - 0.515) / 0.245
        my = (ys - 0.715) / 0.30
        r = np.sqrt(mx * mx + my * my)
        col = 1.0 - smoothstep(0.72, 1.28, r)
        # bottom stage strip (stones, front log, seat log + mug, foreground tufts)
        sx = 1.0 - smoothstep(0.26, 0.40, np.abs(xs - 0.51))
        sy = smoothstep(0.795, 0.875, ys)
        stage = sx * sy
        # left seat-log island
        r2 = np.sqrt(((xs - 0.315) / 0.11) ** 2 + ((ys - 0.885) / 0.07) ** 2)
        seat = 1.0 - smoothstep(0.7, 1.3, r2)
        # keep the tent reasonably crisp, with its rim falling off into the soft forest
        t = self.meta.get("tent_bbox", [0.65, 0.51, 0.82, 0.71])
        tcx = (t[0] + t[2]) * 0.5
        tcy = (t[1] + t[3]) * 0.5
        trx = (t[2] - t[0]) * 0.72
        try_ = (t[3] - t[1]) * 0.72
        r3 = np.sqrt(((xs - tcx) / trx) ** 2 + ((ys - tcy) / try_) ** 2)
        tent_m = 0.88 * (1.0 - smoothstep(0.70, 1.30, r3))
        return clamp(np.maximum(np.maximum(col, stage), np.maximum(seat * 0.9, tent_m)))

    def _vignette(self):
        xs, ys = self.xs, self.ys
        rx = (xs - 0.50) * 1.04
        ry = (ys - 0.52) * 1.04
        r = np.sqrt(rx * rx * 0.92 + ry * ry)
        v = 1.0 - 0.36 * smoothstep(0.50, 1.12, r)
        return v.astype(np.float32)

    def _static_mul(self):
        xs, ys = self.xs, self.ys
        if self.mode == "dusk":
            top = 0.62 + 0.38 * smoothstep(0.02, 0.34, ys)
        else:
            top = 0.60 + 0.40 * smoothstep(0.02, 0.34, ys)
        side = 0.82 + 0.18 * smoothstep(0.0, 0.21, xs) * smoothstep(0.0, 0.21, 1.0 - xs)
        return (top * side * self.vignette).astype(np.float32)

    # ---- layers -----------------------------------------------------------
    def soft_focus(self, img):
        """Selective depth-of-field in post (the Eevee camera is left sharp on purpose):
        background gets progressively softer away from the fire; the fire, ring, front log
        and bottom stage stay crisp."""
        s = self.s
        xs, ys = self.xs, self.ys
        if self.mode == "dusk":
            b1 = blur_float(img, 1.5 * s)
            b2 = blur_float(img, 4.6 * s)
            dist = np.sqrt(((xs - 0.62) / 0.42) ** 2 + ((ys - 0.75) / 0.36) ** 2)
            far = smoothstep(0.55, 1.45, dist)
            keep = 0.18 + 0.82 * self._dusk_focus()
        else:
            b1 = blur_float(img, 1.45 * s)
            b2 = blur_float(img, 4.1 * s)
            dist = np.sqrt(((xs - 0.515) / 0.42) ** 2 + ((ys - 0.76) / 0.40) ** 2)
            far = smoothstep(0.62, 1.62, dist)
            keep = self.focus_mask
        bg = b1 * (1.0 - far[..., None]) + b2 * far[..., None]
        out = img * keep[..., None] + bg * (1.0 - keep[..., None])
        return out

    def _dusk_focus(self):
        xs, ys = self.xs, self.ys
        m = np.zeros_like(xs)
        for (cx, cy, rx, ry, amt) in [
            (0.735, 0.585, 0.12, 0.115, 1.0),   # tent + lantern
            (0.52, 0.86, 0.22, 0.12, 0.85),     # fire ring / logs
            (0.52, 0.90, 0.5, 0.10, 0.6),       # bottom stage
        ]:
            r = np.sqrt(((xs - cx) / rx) ** 2 + ((ys - cy) / ry) ** 2)
            m = np.maximum(m, amt * (1.0 - smoothstep(0.70, 1.25, r)))
        return clamp(m)

    def atmosphere(self, img):
        xs, ys, t = self.xs, self.ys, self.t
        out = img.copy()
        # --- cool horizon mist band (helps the distant pines separate)
        if self.mode == "dusk":
            band_y = 0.48
            band_s = 0.11
            strength = 0.20
            tint = np.array([0.30, 0.52, 0.60], dtype=np.float32)
        else:
            band_y = 0.535
            band_s = 0.085
            strength = 0.16
            tint = np.array([0.34, 0.58, 0.62], dtype=np.float32)
        # periodic drift: sample the mist tile with a shift of one period per loop in x, slowly in y
        h, w = self.H, self.W
        yi = (np.arange(h)[:, None] + t * h * 0.20) % h
        xi = (np.arange(w)[None, :] - t * w * 0.35) % w
        yi = yi.astype(np.int32)
        xi = xi.astype(np.int32)
        n = self.mist_tile[yi, xi]
        # less mist in the fire's hot core
        r_fire = np.sqrt(((xs - 0.515) / 0.20) ** 2 + ((ys - 0.60) / 0.22) ** 2)
        keepout = 1.0 - 0.55 * (1.0 - smoothstep(0.6, 1.5, r_fire))
        band = np.exp(-(((ys - band_y) / band_s) ** 2))
        side = 0.72 + 0.28 * smoothstep(0.05, 0.28, np.abs(xs - 0.52))
        a = strength * band * side * keepout * (0.45 + 0.85 * n)
        a = np.clip(a, 0.0, 0.5)
        # screen-ish blend of cool mist
        out = out * (1.0 - a[..., None] * 0.55) + tint[None, None, :] * a[..., None] * 0.55
        # --- warm smoke wisps rising above the flame (loop-periodic drift)
        if self.mode != "dusk":
            v = (ys * 2.1 + t * 0.9) % 1.0  # two vertical periods + one full period drift per loop
            u = (xs * 1.35 - t * 0.35 + 0.018 * np.sin(TAU * (ys * 1.6 + t))) % 1.0
            rows = np.clip((v * (h - 1)).astype(np.int32), 0, h - 1)
            cols = np.clip((u * (w - 1)).astype(np.int32), 0, w - 1)
            n1 = self.smoke_tile[rows, cols]
            # finer wisps drift a little faster (2 periods per loop) - still periodic
            v2 = (ys * 3.1 + t * 2.0) % 1.0
            u2 = (xs * 2.0 - t * 0.6) % 1.0
            rows2 = np.clip((v2 * (h - 1)).astype(np.int32), 0, h - 1)
            cols2 = np.clip((u2 * (w - 1)).astype(np.int32), 0, w - 1)
            n2 = self.smoke_tile2[rows2, cols2]
            # plume centre leans gently to the right and sways periodically
            cx = 0.515 + 0.075 * np.clip((0.56 - ys) / 0.40, 0.0, 1.0) + 0.013 * np.sin(TAU * (ys * 1.3 + t))
            width = 0.030 + 0.085 * np.clip((0.62 - ys) / 0.42, 0.0, 1.0)
            gx = np.exp(-(((xs - cx) / width) ** 2))
            gy = np.exp(-(((ys - 0.365) / 0.145) ** 2)) * (1.0 - 0.55 * smoothstep(0.42, 0.56, ys))
            plume = gx * gy
            dens = plume * clamp(0.15 + 0.95 * n1 + 0.35 * (n2 - 0.5), 0.0, 1.4)
            a_s = dens * 0.21
            scol = np.array([0.78, 0.66, 0.52], dtype=np.float32)
            out = out + scol[None, None, :] * a_s[..., None]
            # thin warm haze that hugs the flame (keeps the glow airy, not blobby)
            r_f = np.sqrt(((xs - 0.515) / 0.13) ** 2 + ((ys - 0.70) / 0.22) ** 2)
            haze = np.exp(-(r_f ** 2) * 1.6)
            out = out + np.array([1.0, 0.46, 0.16], dtype=np.float32)[None, None, :] * (haze * 0.055 * (0.92 + 0.08 * math.sin(TAU * (3 * t + 0.2))))[..., None]
        return out

    def bloom(self, img):
        xs, ys, t = self.xs, self.ys, self.t
        lum = 0.2126 * img[..., 0] + 0.7152 * img[..., 1] + 0.0722 * img[..., 2]
        if self.mode == "dusk":
            thr = 0.56
            knee = 0.44
            strength = 0.56
        else:
            thr = 0.69
            knee = 0.31
            strength = 0.42
        w = clamp((lum - thr) / knee, 0.0, 1.0) ** 1.35
        # keep faint warm pixels from blooming too much: bloom mostly bright cores
        hi = img * w[..., None]
        # bloom is computed at half res for speed and a softer kernel
        hw, hh = max(8, self.W // 2), max(8, self.H // 2)
        hi_im = to_image(hi).resize((hw, hh), Image.BILINEAR)
        comps = []
        for sig, wt in [(1.5, 0.55), (5.0, 0.36), (13.5, 0.26)]:
            b = blur_im(hi_im, sig * self.s * 0.5)
            up = b.resize((self.W, self.H), Image.BILINEAR)
            comps.append(to_float(up) * wt)
        bl = comps[0] + comps[1] + comps[2]
        # warm bias so glows feel like firelight / lantern rather than white
        bl = bl * np.array([1.04, 0.94, 0.82], dtype=np.float32)[None, None, :]
        out = 1.0 - (1.0 - clamp(img)) * (1.0 - clamp(bl * strength))
        # --- extra additive atmospheric glows
        if self.mode != "dusk":
            # fire air glow, flickering subtly in sync with the flame
            flick = 1.0 + 0.045 * math.sin(TAU * (3 * t + 0.1)) + 0.03 * math.sin(TAU * (5 * t + 0.35)) + 0.02 * math.sin(TAU * (8 * t + 0.7))
            r = np.sqrt(((xs - 0.513) / 0.185) ** 2 + ((ys - 0.735) / 0.20) ** 2)
            glow = np.exp(-(r ** 2) * 1.7)
            out = out + np.array([1.0, 0.44, 0.15], dtype=np.float32)[None, None, :] * (glow * 0.054 * flick)[..., None]
            # ground bounce: a wide low warm pool on the clearing
            r2 = np.sqrt(((xs - 0.515) / 0.38) ** 2 + ((ys - 0.88) / 0.13) ** 2)
            pool = np.exp(-(r2 ** 2) * 1.5) * (1.0 - 0.55 * smoothstep(0.30, 0.55, xs))
            out = out + np.array([1.0, 0.44, 0.16], dtype=np.float32)[None, None, :] * (pool * 0.038 * flick)[..., None]
        # --- moon halo
        try:
            mx, my = self.meta["moon"]
            rm = np.sqrt(((xs - mx) / 0.021) ** 2 + ((ys - my) / 0.021) ** 2)
            halo = np.exp(-(rm ** 2) * 1.4)
            halo_w = 0.18 if self.mode == "dusk" else 0.12
            out = out + np.array([0.72, 0.82, 0.96], dtype=np.float32)[None, None, :] * (halo * halo_w)[..., None]
            # faint larger cool aura around the moon
            rbig = np.sqrt(((xs - mx) / 0.085) ** 2 + ((ys - my) / 0.085) ** 2)
            out = out + np.array([0.40, 0.52, 0.66], dtype=np.float32)[None, None, :] * (np.exp(-(rbig ** 2) * 1.6) * 0.035)[..., None]
        except Exception:
            pass
        # --- warm lantern / tent halo
        try:
            lx, ly = self.meta["lantern"]
            rl = np.sqrt(((xs - lx) / 0.030) ** 2 + ((ys - ly) / 0.030) ** 2)
            out = out + np.array([1.0, 0.60, 0.28], dtype=np.float32)[None, None, :] * (np.exp(-(rl ** 2) * 1.8) * 0.075)[..., None]
        except Exception:
            pass
        return clamp(out)

    def grade(self, img):
        x = clamp(img)
        lum = 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
        if self.mode == "dusk":
            # cool, quiet grade for the unlit version
            x = x * 0.5 + (x * x * (3.0 - 2.0 * x)) * 0.5
            lum = 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
            x = lum[..., None] + (x - lum[..., None]) * 1.08
            sh = (1.0 - lum) ** 2
            hi = lum ** 2
            x = x + sh[..., None] * np.array([-0.008, 0.014, 0.028], dtype=np.float32) * 0.9
            x = x + hi[..., None] * np.array([0.022, 0.006, -0.014], dtype=np.float32) * 0.7
            x = x + np.array([0.006, 0.011, 0.015], dtype=np.float32)
        else:
            # filmic, rich but controlled: keep deep teal shadows and amber highlights
            x = x * 0.68 + (x * x * (3.0 - 2.0 * x)) * 0.32
            lum = 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
            x = lum[..., None] + (x - lum[..., None]) * 1.13
            sh = (1.0 - lum) ** 2
            hi = lum ** 2
            # teal lift in the shadows, amber warmth in the highlights
            x = x + sh[..., None] * np.array([-0.010, 0.011, 0.024], dtype=np.float32) * 0.85
            x = x + hi[..., None] * np.array([0.034, 0.012, -0.012], dtype=np.float32) * 0.8
            x = x + np.array([0.004, 0.008, 0.011], dtype=np.float32)
            # gentle S contrast after lift
            x = clamp(x)
            x = x * 0.86 + (x * x * (3.0 - 2.0 * x)) * 0.14
        return clamp(x)

    def finish(self, img, seed):
        """Vignette, top darkening, grain, final clip."""
        x = clamp(img)
        x = x * self.static_mul[..., None]
        # fine film grain (luminance + a touch of chroma), seeded per frame
        rng = np.random.default_rng(seed)
        sigma = (0.0125 if self.mode != "dusk" else 0.0115) * (600.0 / self.H) ** 0.55
        g = rng.standard_normal((self.H, self.W, 1)).astype(np.float32)
        g2 = rng.standard_normal((self.H, self.W, 3)).astype(np.float32)
        # grain is weighted a little stronger in the shadows/mids, lighter in the hot cores
        lum = 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
        wgt = 0.55 + 0.65 * (1.0 - smoothstep(0.35, 0.95, lum))
        x = x + (g * 0.78 + g2 * 0.22) * sigma * wgt[..., None]
        return clamp(x)

    def process(self, raw_img, seed, t):
        self.t = t
        img = to_float(raw_img)
        img = self.soft_focus(img)
        img = self.atmosphere(img)
        img = self.bloom(img)
        img = self.grade(img)
        img = self.finish(img, seed)
        return to_image(img)


# ---------------------------------------------------------------------------
#  processing entry points
# ---------------------------------------------------------------------------
def get_ctx(meta, size, mode, seed=20261226):
    return PostContext(meta, size[0], size[1], mode=mode, seed=seed, t=0.0)


def process_preview(args, meta):
    raw = os.path.join(WORK, "preview_dusk.png" if args.preview_dusk else "preview.png")
    out = os.path.join(WORK, "preview_dusk_post.png" if args.preview_dusk else "preview_post.png")
    im = load_raw(raw, (OUT_W, OUT_H))
    ctx = get_ctx(meta, (OUT_W, OUT_H), "dusk" if args.preview_dusk else "fire")
    res = ctx.process(im, seed=1234, t=float(args.preview_t))
    res.save(out, quality=95)
    print("preview post ->", out)


def process_stills(args, meta):
    os.makedirs(ASSETS_DIR, exist_ok=True)
    for kind, raw_name, out_name in [("fire", "raw_poster.png", "campfire_poster.png"), ("dusk", "raw_dusk.png", "campfire_dusk.png")]:
        raw = os.path.join(WORK, raw_name)
        if not os.path.exists(raw):
            print("missing", raw, "- skip")
            continue
        size = (1440, 960)
        im = load_raw(raw, size)
        ctx = get_ctx(meta, size, kind)
        res = ctx.process(im, seed=4242 if kind == "fire" else 5151, t=float(meta.get("poster_t", 0.375)))
        outp = os.path.join(ASSETS_DIR, out_name)
        res.save(outp, optimize=True)
        print("still ->", outp, res.size, "%d bytes" % os.path.getsize(outp))


def process_loop(args, meta):
    os.makedirs(ASSETS_DIR, exist_ok=True)
    frames = []
    t0 = time.time()
    for i in range(N_FRAMES):
        rawp = os.path.join(FRAMES_DIR, "raw_%04d.png" % i)
        if not os.path.exists(rawp):
            raise SystemExit("missing loop frame: %s" % rawp)
        im = load_raw(rawp, (OUT_W, OUT_H))
        ctx = get_ctx(meta, (OUT_W, OUT_H), "fire")
        res = ctx.process(im, seed=1000 + i, t=i / N_FRAMES)
        frames.append(res)
        if (i + 1) % 12 == 0:
            print("post frame %d/%d  (%.1fs)" % (i + 1, N_FRAMES, time.time() - t0), flush=True)
    # ---- WebP animation: 12 fps -> 32*84ms + 64*83ms = 8000ms total
    durs = [84 if (i % 3 == 0) else 83 for i in range(N_FRAMES)]
    outp = os.path.join(ASSETS_DIR, "campfire_loop.webp")
    frames[0].save(outp, save_all=True, append_images=frames[1:], duration=durs, loop=0,
                   quality=int(args.webp_quality), method=int(args.webp_method), allow_mixed=False)
    print("loop ->", outp, "%d bytes" % os.path.getsize(outp))
    # ---- optional GIF preview (480x320, 96 frames, 80/90ms alternating = 8000ms)
    if not args.no_gif:
        gp = os.path.join(ASSETS_DIR, "campfire_loop.gif")
        gf = []
        for f in frames:
            gf.append(f.resize((480, 320), Image.LANCZOS))
        gd = [80, 90, 80, 80, 90, 80] * (N_FRAMES // 6)
        gf[0].save(gp, save_all=True, append_images=gf[1:], duration=gd, loop=0, optimize=True,
                   disposal=2, palette=Image.ADAPTIVE, colors=128)
        print("gif ->", gp, "%d bytes" % os.path.getsize(gp))
    return frames


def make_contact_sheet(args, meta, frames=None):
    """8 evenly spaced frames in a 4x2 sheet at 450x300 per tile."""
    if frames is None:
        frames = []
        for i in [0, 12, 24, 36, 48, 60, 72, 84]:
            p = os.path.join(FRAMES_DIR, "raw_%04d.png" % i)
            im = load_raw(p, (OUT_W, OUT_H))
            ctx = get_ctx(meta, (OUT_W, OUT_H), "fire")
            frames.append(ctx.process(im, seed=1000 + i, t=i / N_FRAMES))
    ids = [0, 12, 24, 36, 48, 60, 72, 84]
    tw, th = 450, 300
    sheet = Image.new("RGB", (tw * 4, th * 2), (4, 8, 10))
    for k, f in enumerate(frames):
        tile = f.resize((tw, th), Image.LANCZOS)
        sheet.paste(tile, ((k % 4) * tw, (k // 4) * th))
    outp = os.path.join(WORK, "contact_sheet.jpg")
    sheet.save(outp, quality=92)
    print("contact sheet ->", outp, sheet.size)
    return outp


# ---------------------------------------------------------------------------
#  QA: WebP validation + stats + loop seam
# ---------------------------------------------------------------------------
def luminance(np_img):
    return 0.2126 * np_img[..., 0] + 0.7152 * np_img[..., 1] + 0.0722 * np_img[..., 2]


def qa_all(args, meta):
    report = {}
    webp = os.path.join(ASSETS_DIR, "campfire_loop.webp")
    if os.path.exists(webp):
        im = Image.open(webp)
        n = getattr(im, "n_frames", 1)
        durs = []
        for i in range(n):
            im.seek(i)
            im.load()  # Pillow exposes WebP per-frame duration only after decoding the frame
            durs.append(im.info.get("duration", 0))
        im.seek(0)
        frames = []
        for i in range(n):
            im.seek(i)
            frames.append(np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0)
        H, W = frames[0].shape[:2]
        diffs = []
        for i in range(1, n):
            diffs.append(float(np.abs(frames[i] - frames[i - 1]).mean()))
        seam = float(np.abs(frames[0] - frames[-1]).mean())
        # second seam check on 4x downsampled frames (insensitive to film grain, sensitive to motion)
        small = [np.asarray(Image.fromarray((np.clip(f, 0, 1) * 255).astype(np.uint8)).resize((225, 150), Image.BILINEAR),
                            dtype=np.float32) / 255.0 for f in frames]
        sdiffs = [float(np.abs(small[i] - small[i - 1]).mean()) for i in range(1, n)]
        sseam = float(np.abs(small[0] - small[-1]).mean())
        luma_frames = [luminance(f) for f in frames]
        mean_l = float(np.mean([l.mean() for l in luma_frames]))
        top25 = float(np.mean([l[: int(H * 0.25)].mean() for l in luma_frames]))
        stage = float(np.mean([l[int(H * 0.84):].mean() for l in luma_frames]))
        flame = np.mean([l[int(H * 0.48): int(H * 0.85), int(W * 0.38): int(W * 0.66)].mean() for l in luma_frames])
        frac_bright = float(np.mean([(l > 0.93).mean() for l in luma_frames]))
        # how much the fire region flickers
        fire_l = [float(l[int(H * 0.5): int(H * 0.85), int(W * 0.40): int(W * 0.64)].mean()) for l in luma_frames]
        report["webp"] = {
            "path": webp, "bytes": os.path.getsize(webp), "size": [W, H], "n_frames": n,
            "durations_ms": {"min": min(durs), "max": max(durs), "sum": int(sum(durs)), "unique": sorted(set(durs))},
            "loop": im.info.get("loop", None), "format": im.format,
        }
        report["loop_seam"] = {
            "absdiff_last_to_first": round(seam, 5),
            "absdiff_adjacent_mean": round(float(np.mean(diffs)), 5),
            "absdiff_adjacent_min": round(float(np.min(diffs)), 5),
            "absdiff_adjacent_max": round(float(np.max(diffs)), 5),
            "absdiff_adjacent_median": round(float(np.median(diffs)), 5),
            "seam_ratio_vs_adjacent_mean": round(seam / (float(np.mean(diffs)) + 1e-9), 3),
            "seam_within_adjacent_range": bool(seam <= float(np.max(diffs)) * 1.15),
            "downsampled_absdiff_last_to_first": round(sseam, 6),
            "downsampled_adjacent_mean": round(float(np.mean(sdiffs)), 6),
            "downsampled_adjacent_min": round(float(np.min(sdiffs)), 6),
            "downsampled_adjacent_max": round(float(np.max(sdiffs)), 6),
            "downsampled_seam_ratio": round(sseam / (float(np.mean(sdiffs)) + 1e-9), 3),
            "downsampled_seam_within_range": bool(sseam <= float(np.max(sdiffs)) * 1.12),
        }
        report["luma_stats"] = {
            "mean": round(mean_l, 4), "top25_mean": round(top25, 4), "stage_mean": round(stage, 4),
            "flame_region_mean": round(float(flame), 4), "fraction_luma_gt_0.93": round(frac_bright, 5),
            "fire_region_series_min": round(min(fire_l), 4), "fire_region_series_max": round(max(fire_l), 4),
        }
    # stills
    stills = {}
    for name in ["campfire_poster.png", "campfire_dusk.png"]:
        p = os.path.join(ASSETS_DIR, name)
        if os.path.exists(p):
            im = Image.open(p).convert("RGB")
            a = np.asarray(im, dtype=np.float32) / 255.0
            l = luminance(a)
            H, W = l.shape
            stills[name] = {
                "size": list(im.size), "bytes": os.path.getsize(p),
                "mean_luma": round(float(l.mean()), 4),
                "top25_mean": round(float(l[: int(H * 0.25)].mean()), 4),
                "edge_mean": round(float(np.mean(np.concatenate([l[: int(H * 0.06)].ravel(), l[:, : int(W * 0.04)].ravel(), l[:, -int(W * 0.04):].ravel()]))), 4),
                "max_luma": round(float(l.max()), 4),
            }
    report["stills"] = stills
    gif = os.path.join(ASSETS_DIR, "campfire_loop.gif")
    if os.path.exists(gif):
        g = Image.open(gif)
        report["gif"] = {"size": list(g.size), "n_frames": getattr(g, "n_frames", 1), "bytes": os.path.getsize(gif),
                         "duration": g.info.get("duration")}
    report["meta"] = {k: meta.get(k) for k in ["fire_base", "flame_tip", "horizon_y", "tent_bbox", "moon", "lantern", "stars", "sparks", "fireflies", "flame_tongues"]}
    with open(QA_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main():
    ap = argparse.ArgumentParser(description="Post-process the Pinewood Nights campfire render.")
    ap.add_argument("--mode", default="all", choices=["preview", "stills", "loop", "gif", "contact", "qa", "all"])
    ap.add_argument("--preview-t", type=float, default=0.375)
    ap.add_argument("--preview-dusk", action="store_true")
    ap.add_argument("--webp-quality", type=int, default=88)
    ap.add_argument("--webp-method", type=int, default=5)
    ap.add_argument("--no-gif", action="store_true")
    args = ap.parse_args()
    with open(META_PATH, encoding="utf-8") as f:
        meta = json.load(f)
    os.makedirs(WORK, exist_ok=True)
    t0 = time.time()
    if args.mode == "preview":
        process_preview(args, meta)
    if args.mode == "stills":
        process_stills(args, meta)
    if args.mode == "loop":
        process_loop(args, meta)
    if args.mode == "gif":
        process_loop(args, meta)
    if args.mode == "contact":
        if args.preview_dusk:
            raw = load_raw(os.path.join(WORK, "preview_dusk.png"), (OUT_W, OUT_H))
            ctx = get_ctx(meta, (OUT_W, OUT_H), "dusk")
            img = ctx.process(raw, seed=77, t=args.preview_t)
            img.save(os.path.join(WORK, "preview_dusk_post.png"))
            print("dusk preview ->", os.path.join(WORK, "preview_dusk_post.png"))
        else:
            make_contact_sheet(args, meta)
    if args.mode == "qa":
        qa_all(args, meta)
    if args.mode == "all":
        process_stills(args, meta)
        frames = process_loop(args, meta)
        make_contact_sheet(args, meta, frames=[frames[i] for i in [0, 12, 24, 36, 48, 60, 72, 84]])
        qa_all(args, meta)
    print("post done in %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
