#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pinewood Nights — procedural Blender campfire scene for standup-reminder.

Builds a complete "松间夜营" night campsite from scratch (no external assets):
terrain, campfire (stone ring, crossed charred logs, embers, layered animated
flame meshes, sparks), layered 3D pine forest, glowing canvas tent, grass,
moon, stars, fireflies, lights, camera.

Then renders:
  * 96 loop frames (12 fps, 8 s, seamless because every animated quantity is a
    periodic function of t = frame / 96)
  * a high-res lit poster frame
  * a high-res dusk (fire unlit) frame for normal mode
and writes .tmp/campfire/meta.json for the Pillow/numpy post-processor.

Usage (run from the repo root):
  D:\\blender\\blender.exe -b --factory-startup --python tools/blender/build_campfire.py -- --mode preview
  D:\\blender\\blender.exe -b --factory-startup --python tools/blender/build_campfire.py -- --mode all
  python tools/blender/postprocess_campfire.py

Modes: preview | build | loop | poster | dusk | all
"""

import bpy
import bmesh
import math
import random
import sys
import os
import json
import time
import argparse

from mathutils import Vector, Matrix, Euler, Quaternion
from mathutils import noise as mnoise
from bpy_extras.object_utils import world_to_camera_view

TAU = math.tau
PI = math.pi

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.path.join(ROOT, ".tmp", "campfire")
FRAMES_DIR = os.path.join(WORK, "frames")
ASSETS_DIR = os.path.join(ROOT, "assets", "ambient")
BLEND_PATH = os.path.join(ASSETS_DIR, "campfire_scene.blend")
META_PATH = os.path.join(WORK, "meta.json")

OUT_W, OUT_H = 900, 600
ASPECT = OUT_W / OUT_H
LOOP_FRAMES = 96
FPS = 12

# Camera: low, slightly wide, fire placed at ~(0.52, 0.88), flame tip ~0.52
CAM_POS = Vector((-0.30, -5.60, 1.45))
CAM_TARGET = Vector((0.115, 8.0, 2.11))
FOCUS_POINT = Vector((0.0, 0.0, 0.75))

# Fire geometry anchors (world, metres)
FIRE_BED_Z = 0.42
TENT_POS = Vector((4.25, 10.95, 0.0))
TENT_YAW = math.radians(-40.0)
TENT_HALF_W = 1.02
TENT_H = 1.92
TENT_LEN = 2.15

# Render aspect fixed 3:2; loop defaults to 1.5x supersampling, stills 1.5x.
LOOP_SCALE = 1.5
STILL_SCALE = 1.5
POSTER_T = 0.375

# ----------------------------------------------------------------------------
# Globals populated during build
# ----------------------------------------------------------------------------
DYN = {}          # name -> ShaderNodeValue (animated shader values)
LIGHTS = {}       # name -> (light_object, base_energy, flicker spec)
FLAME_TONGUES = []
SPARKS = []
FIREFLIES = []
STARS = []
BARK_LOGS = []
RNG = random.Random(20261226)


def log(*a):
    print("[campfire]", *a, flush=True)


def srgb(r, g, b):
    """sRGB 0..255 -> linear RGB tuple."""
    return tuple((max(0.0, min(255.0, v)) / 255.0) ** 2.2 for v in (r, g, b))


# ============================================================================
#  Node helpers
# ============================================================================
def new_mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    return m, nt, out


def principled(nt):
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    return b


def link(nt, a, b):
    nt.links.new(a, b)


def mathn(nt, op, a, b=None, c=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    for i, val in enumerate((a, b, c)):
        if val is None:
            continue
        if isinstance(val, bpy.types.NodeSocket):
            nt.links.new(val, n.inputs[i])
        else:
            n.inputs[i].default_value = float(val)
    return n.outputs[0]


def maprange(nt, val, fmin, fmax, tmin, tmax, clamp=True):
    n = nt.nodes.new("ShaderNodeMapRange")
    n.clamp = clamp
    if isinstance(val, bpy.types.NodeSocket):
        nt.links.new(val, n.inputs[0])
    else:
        n.inputs[0].default_value = float(val)
    n.inputs[1].default_value = fmin
    n.inputs[2].default_value = fmax
    n.inputs[3].default_value = tmin
    n.inputs[4].default_value = tmax
    return n.outputs[0]


def ramp(nt, fac, stops, interp="LINEAR"):
    n = nt.nodes.new("ShaderNodeValToRGB")
    n.color_ramp.interpolation = interp
    els = n.color_ramp.elements
    for i, (pos, col) in enumerate(stops):
        el = els[i] if i < 2 else els.new(pos)
        el.position = pos
        if len(col) == 3:
            col = (*col, 1.0)
        el.color = col
    if isinstance(fac, bpy.types.NodeSocket):
        nt.links.new(fac, n.inputs[0])
    else:
        n.inputs[0].default_value = float(fac)
    return n.outputs[0]


def vec_combine(nt, x, y, z):
    n = nt.nodes.new("ShaderNodeCombineXYZ")
    for i, v in enumerate((x, y, z)):
        if isinstance(v, bpy.types.NodeSocket):
            nt.links.new(v, n.inputs[i])
        else:
            n.inputs[i].default_value = float(v)
    return n.outputs[0]


def noise3(nt, vec, scale=1.0, detail=4.0, rough=0.55, distortion=0.0, lac=2.0):
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.noise_dimensions = "3D"
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    n.inputs["Lacunarity"].default_value = lac
    n.inputs["Distortion"].default_value = distortion
    if isinstance(vec, bpy.types.NodeSocket):
        nt.links.new(vec, n.inputs["Vector"])
    return n


def voronoi3(nt, vec, scale=1.0, randomness=1.0, feature="F1"):
    n = nt.nodes.new("ShaderNodeTexVoronoi")
    n.voronoi_dimensions = "3D"
    n.feature = feature
    n.distance = "EUCLIDEAN"
    n.inputs["Scale"].default_value = scale
    n.inputs["Randomness"].default_value = randomness
    if isinstance(vec, bpy.types.NodeSocket):
        nt.links.new(vec, n.inputs["Vector"])
    return n


def mixrgb(nt, fac, c1, c2, blend="MIX"):
    n = nt.nodes.new("ShaderNodeMixRGB")
    n.blend_type = blend
    for name, val in (("Factor", fac), ("Color1", c1), ("Color2", c2)):
        sock = n.inputs[name]
        if isinstance(val, bpy.types.NodeSocket):
            nt.links.new(val, sock)
        elif isinstance(val, (tuple, list)):
            sock.default_value = (*val[:3], 1.0)
        else:
            sock.default_value = float(val)
    return n.outputs[0]


def bump_from(nt, height, strength=0.3, distance=0.02, normal=None):
    b = nt.nodes.new("ShaderNodeBump")
    b.inputs["Strength"].default_value = strength
    b.inputs["Distance"].default_value = distance
    if isinstance(height, bpy.types.NodeSocket):
        nt.links.new(height, b.inputs["Height"])
    else:
        b.inputs["Height"].default_value = float(height)
    if normal is not None:
        nt.links.new(normal, b.inputs["Normal"])
    return b.outputs[0]


def dyn_value(nt, name, default):
    n = nt.nodes.new("ShaderNodeValue")
    n.name = name
    n.label = name
    n.outputs[0].default_value = default
    DYN[name] = n
    return n.outputs[0]


# ============================================================================
#  Materials
# ============================================================================
MATS = {}


def build_materials():
    # --- Ground: dark forest soil, moss patches, ashy clearing around the fire
    m, nt, out = new_mat("MAT_Ground")
    b = principled(nt)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    pos = geo.outputs["Position"]
    nb = noise3(nt, pos, scale=0.62, detail=5.0, rough=0.62, distortion=0.3)
    nf = noise3(nt, pos, scale=11.0, detail=6.0, rough=0.68)
    nsm = noise3(nt, pos, scale=2.6, detail=3.0, rough=0.55)
    base = ramp(nt, nb.outputs["Factor"], [
        (0.33, srgb(62, 48, 33)),
        (0.46, srgb(74, 57, 38)),
        (0.52, srgb(47, 48, 28)),
        (0.63, srgb(39, 51, 27)),
        (0.74, srgb(57, 47, 31)),
    ], interp="EASE")
    # tiny darker organic noise breakup
    base2 = mixrgb(nt, maprange(nt, nf.outputs["Factor"], 0.35, 0.72, 0.0, 0.55), base, srgb(24, 22, 16))
    # ash mask: radial distance from the fire bed
    sub = nt.nodes.new("ShaderNodeVectorMath")
    sub.operation = "SUBTRACT"
    nt.links.new(pos, sub.inputs[0])
    sub.inputs[1].default_value = (0.0, 0.0, 0.30)
    ln = nt.nodes.new("ShaderNodeVectorMath")
    ln.operation = "LENGTH"
    nt.links.new(sub.outputs[0], ln.inputs[0])
    ashmask = maprange(nt, ln.outputs["Value"], 0.48, 1.55, 1.0, 0.0)
    ashmask = mathn(nt, "MULTIPLY", ashmask, 0.9)
    ashcol = mixrgb(nt, nsm.outputs["Factor"], srgb(25, 23, 21), srgb(46, 40, 34))
    base3 = mixrgb(nt, ashmask, base2, ashcol)
    nt.links.new(base3, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.93
    b.inputs["Specular IOR Level"].default_value = 0.28
    bmp = bump_from(nt, nf.outputs["Factor"], strength=0.55, distance=0.035)
    nt.links.new(bmp, b.inputs["Normal"])
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["ground"] = m

    # --- Rock: rounded river stones with mottling + moss
    m, nt, out = new_mat("MAT_Rock")
    b = principled(nt)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    pos = geo.outputs["Position"]
    n1 = noise3(nt, pos, scale=4.2, detail=5.0, rough=0.62)
    n2 = noise3(nt, pos, scale=17.0, detail=5.0, rough=0.66)
    n3 = noise3(nt, pos, scale=2.0, detail=2.0, rough=0.5)
    c = ramp(nt, n1.outputs["Factor"], [
        (0.32, srgb(58, 57, 54)),
        (0.45, srgb(104, 100, 92)),
        (0.58, srgb(80, 77, 70)),
        (0.72, srgb(44, 43, 41)),
    ], interp="EASE")
    c = mixrgb(nt, maprange(nt, n3.outputs["Factor"], 0.55, 0.72, 0.0, 0.35), c, srgb(46, 54, 34))
    c = mixrgb(nt, maprange(nt, n2.outputs["Factor"], 0.4, 0.8, 0.0, 0.45), c, srgb(28, 26, 24))
    nt.links.new(c, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.74
    b.inputs["Specular IOR Level"].default_value = 0.45
    bmp = bump_from(nt, n2.outputs["Factor"], strength=0.65, distance=0.025)
    nt.links.new(bmp, b.inputs["Normal"])
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["rock"] = m

    # --- Charred firewood with glowing cracks (DYN_Char emission multiplier)
    m, nt, out = new_mat("MAT_CharWood")
    b = principled(nt)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (12.0, 2.6, 12.0)
    nt.links.new(obj, mp.inputs["Vector"])
    barkn = noise3(nt, mp.outputs["Vector"], scale=1.0, detail=6.0, rough=0.7)
    mp2 = nt.nodes.new("ShaderNodeMapping")
    mp2.inputs["Scale"].default_value = (9.5, 3.6, 9.5)
    nt.links.new(obj, mp2.inputs["Vector"])
    vor = voronoi3(nt, mp2.outputs["Vector"], scale=1.0, randomness=1.0)
    crack = ramp(nt, vor.outputs["Distance"], [
        (0.0, (1.0, 1.0, 1.0)),
        (0.085, (0.68, 0.68, 0.68)),
        (0.19, (0.0, 0.0, 0.0)),
    ], interp="EASE")
    # break the cracks up with broad noise so some areas are colder
    geoch = nt.nodes.new("ShaderNodeNewGeometry")
    maskn = noise3(nt, geoch.outputs["Position"], scale=2.7, detail=3.0, rough=0.58)
    crackmask = maprange(nt, maskn.outputs["Factor"], 0.34, 0.62, 0.10, 1.0)
    crack = mathn(nt, "MULTIPLY", crack, crackmask)
    # charred bark colour
    charc = ramp(nt, barkn.outputs["Factor"], [
        (0.3, srgb(26, 22, 18)),
        (0.5, srgb(48, 36, 26)),
        (0.68, srgb(84, 58, 37)),
    ], interp="EASE")
    nt.links.new(charc, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.82
    b.inputs["Specular IOR Level"].default_value = 0.35
    bmp = bump_from(nt, barkn.outputs["Factor"], strength=0.7, distance=0.035)
    nt.links.new(bmp, b.inputs["Normal"])
    ecol = ramp(nt, crack, [
        (0.0, (0.0, 0.0, 0.0)),
        (0.20, (0.50, 0.040, 0.004)),
        (0.55, (1.0, 0.21, 0.016)),
        (0.85, (1.0, 0.50, 0.10)),
        (1.0, (1.0, 0.68, 0.22)),
    ])
    nt.links.new(ecol, b.inputs["Emission Color"])
    dyn = dyn_value(nt, "DYN_Char", 1.0)
    estr = mathn(nt, "MULTIPLY", crack, 20.0)
    estr = mathn(nt, "MULTIPLY", estr, dyn)
    nt.links.new(estr, b.inputs["Emission Strength"])
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["charwood"] = m

    # --- Unburnt bark for the seat log / tent area
    m, nt, out = new_mat("MAT_Bark")
    b = principled(nt)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (11.0, 2.0, 11.0)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    bn = noise3(nt, mp.outputs["Vector"], scale=1.0, detail=6.0, rough=0.72)
    col = ramp(nt, bn.outputs["Factor"], [
        (0.3, srgb(30, 24, 18)),
        (0.5, srgb(55, 42, 29)),
        (0.7, srgb(78, 59, 39)),
    ], interp="EASE")
    nt.links.new(col, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.86
    bmp = bump_from(nt, bn.outputs["Factor"], strength=0.75, distance=0.035)
    nt.links.new(bmp, b.inputs["Normal"])
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["bark"] = m

    # --- Embers / coals (DYN_Ember)
    m, nt, out = new_mat("MAT_Ember")
    b = principled(nt)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    en = noise3(nt, tc.outputs["Object"], scale=5.0, detail=4.0, rough=0.65, distortion=0.4)
    en2 = noise3(nt, tc.outputs["Object"], scale=12.0, detail=3.0, rough=0.6)
    ec = ramp(nt, en.outputs["Factor"], [
        (0.28, (0.14, 0.012, 0.002)),
        (0.45, (0.50, 0.055, 0.007)),
        (0.6, (0.85, 0.19, 0.020)),
        (0.78, (1.0, 0.36, 0.060)),
        (0.95, (1.0, 0.56, 0.14)),
    ])
    nt.links.new(ec, b.inputs["Emission Color"])
    dyn = dyn_value(nt, "DYN_Ember", 1.0)
    estr = maprange(nt, en2.outputs["Factor"], 0.25, 0.75, 0.7, 4.2)
    estr = mathn(nt, "MULTIPLY", estr, dyn)
    nt.links.new(estr, b.inputs["Emission Strength"])
    b.inputs["Base Color"].default_value = (*srgb(22, 17, 13), 1.0)
    b.inputs["Roughness"].default_value = 0.9
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["ember"] = m

    # --- Flame: layered emissive sheets with soft alpha (UV.x across, UV.y up)
    m, nt, out = new_mat("MAT_Flame")
    m.surface_render_method = "BLENDED"
    m.use_backface_culling = False
    m.use_transparent_shadow = True
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "UVMap"
    su = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(uv.outputs[0], su.inputs[0])
    u, v = su.outputs[0], su.outputs[1]
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    rnd = oi.outputs["Random"]
    hots = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(oi.outputs["Color"], hots.inputs[0])
    hotR = hots.outputs[0]
    # ex = 1 - |2u-1|
    ex = mathn(nt, "SUBTRACT", 1.0, mathn(nt, "ABSOLUTE", mathn(nt, "SUBTRACT", mathn(nt, "MULTIPLY", u, 2.0), 1.0)), clamp=True)
    # two noises in UV space (per-tongue offset): broad + fine filaments
    nx = mathn(nt, "ADD", mathn(nt, "MULTIPLY", u, 3.6), mathn(nt, "MULTIPLY", rnd, 13.0))
    ny = mathn(nt, "ADD", mathn(nt, "MULTIPLY", v, 6.4), mathn(nt, "MULTIPLY", rnd, 7.0))
    nz = mathn(nt, "MULTIPLY", rnd, 3.0)
    nvec = vec_combine(nt, nx, ny, nz)
    nf = noise3(nt, nvec, scale=1.0, detail=5.0, rough=0.68, distortion=0.9)
    fac = nf.outputs["Factor"]
    nx2 = mathn(nt, "ADD", mathn(nt, "MULTIPLY", u, 8.8), mathn(nt, "MULTIPLY", rnd, 23.0))
    ny2 = mathn(nt, "ADD", mathn(nt, "MULTIPLY", v, 15.5), mathn(nt, "MULTIPLY", rnd, 11.0))
    nvec2 = vec_combine(nt, nx2, ny2, nz)
    nf2 = noise3(nt, nvec2, scale=1.0, detail=4.0, rough=0.62, distortion=0.4)
    fac2 = nf2.outputs["Factor"]
    fcomb = mathn(nt, "ADD", mathn(nt, "MULTIPLY", fac, 0.62), mathn(nt, "MULTIPLY", fac2, 0.38))
    # vertical ember gradient
    vprof = ramp(nt, v, [
        (0.0, (1.02, 1.02, 1.02)),
        (0.22, (1.0, 1.0, 1.0)),
        (0.48, (0.62, 0.62, 0.62)),
        (0.72, (0.31, 0.31, 0.31)),
        (0.90, (0.10, 0.10, 0.10)),
        (1.0, (0.015, 0.015, 0.015)),
    ], interp="EASE")
    e1 = mathn(nt, "POWER", ex, 1.88)
    nmod = mathn(nt, "ADD", 0.20, mathn(nt, "MULTIPLY", fcomb, 0.90))
    h1 = mathn(nt, "MULTIPLY", mathn(nt, "MULTIPLY", e1, vprof), nmod)
    e2 = mathn(nt, "POWER", ex, 1.40)
    h2 = mathn(nt, "MULTIPLY", mathn(nt, "MULTIPLY", hotR, 0.20), e2)
    h2 = mathn(nt, "MULTIPLY", h2, mathn(nt, "ADD", 0.50, mathn(nt, "MULTIPLY", vprof, 0.50)))
    heat = mathn(nt, "ADD", h1, h2, clamp=True)
    col = ramp(nt, heat, [
        (0.0, (0.10, 0.007, 0.001)),
        (0.16, (0.62, 0.050, 0.006)),
        (0.36, (1.0, 0.20, 0.022)),
        (0.56, (1.0, 0.42, 0.060)),
        (0.74, (1.0, 0.63, 0.15)),
        (0.90, (1.0, 0.79, 0.31)),
        (1.0, (1.0, 0.86, 0.46)),
    ])
    # alpha: soft feathered edges + tapered, waving tips + noise wisps
    a_edge = mathn(nt, "MULTIPLY", ex, 1.45, clamp=True)
    tip = maprange(nt, v, 0.52, 1.0, 1.0, 0.0)
    tip = mathn(nt, "POWER", tip, 1.0)
    basef = maprange(nt, v, 0.0, 0.05, 0.20, 1.0)
    an = mathn(nt, "ADD", 0.30, mathn(nt, "MULTIPLY", fcomb, 0.82), clamp=True)
    alpha = mathn(nt, "MULTIPLY", mathn(nt, "MULTIPLY", a_edge, tip), basef)
    alpha = mathn(nt, "MULTIPLY", alpha, an, clamp=True)
    emit = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(col, emit.inputs["Color"])
    dyn = dyn_value(nt, "DYN_Flame", 4.2)
    nt.links.new(dyn, emit.inputs["Strength"])
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    transp.inputs["Color"].default_value = (1, 1, 1, 1)
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(alpha, mix.inputs[0])
    nt.links.new(transp.outputs[0], mix.inputs[1])
    nt.links.new(emit.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    MATS["flame"] = m

    # --- Pine needles: 3 depth layers, per-tree tint via Object Info Color
    layers = {
        "near": (srgb(62, 90, 64), 0.72, 0.30),
        "mid": (srgb(56, 84, 76), 0.74, 0.32),
        "far": (srgb(62, 94, 102), 0.80, 0.30),
        "fg": (srgb(42, 60, 50), 0.74, 0.30),
    }
    for key, (colr, rough, spec) in layers.items():
        m, nt, out = new_mat("MAT_Needles_" + key)
        b = principled(nt)
        oi = nt.nodes.new("ShaderNodeObjectInfo")
        cc = nt.nodes.new("ShaderNodeMixRGB")
        cc.blend_type = "MULTIPLY"
        cc.inputs["Factor"].default_value = 1.0
        cc.inputs["Color1"].default_value = (*colr, 1.0)
        nt.links.new(oi.outputs["Color"], cc.inputs["Color2"])
        nt.links.new(cc.outputs[0], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = rough
        b.inputs["Specular IOR Level"].default_value = spec
        nt.links.new(b.outputs[0], out.inputs["Surface"])
        MATS["needles_" + key] = m

    # --- Trunks / branches
    for key, colr in {"near": srgb(74, 56, 40), "mid": srgb(60, 60, 56), "far": srgb(52, 64, 70), "fg": srgb(44, 38, 33)}.items():
        m, nt, out = new_mat("MAT_Trunk_" + key)
        b = principled(nt)
        oi = nt.nodes.new("ShaderNodeObjectInfo")
        cc = nt.nodes.new("ShaderNodeMixRGB")
        cc.blend_type = "MULTIPLY"
        cc.inputs["Factor"].default_value = 1.0
        cc.inputs["Color1"].default_value = (*colr, 1.0)
        nt.links.new(oi.outputs["Color"], cc.inputs["Color2"])
        nt.links.new(cc.outputs[0], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = 0.9
        b.inputs["Specular IOR Level"].default_value = 0.2
        nt.links.new(b.outputs[0], out.inputs["Surface"])
        MATS["trunk_" + key] = m

    # --- Grass blades (per-tuft tint via obj.color)
    m, nt, out = new_mat("MAT_Grass")
    b = principled(nt)
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    cc = nt.nodes.new("ShaderNodeMixRGB")
    cc.blend_type = "MULTIPLY"
    cc.inputs["Factor"].default_value = 1.0
    cc.inputs["Color1"].default_value = (*srgb(74, 78, 42), 1.0)
    nt.links.new(oi.outputs["Color"], cc.inputs["Color2"])
    nt.links.new(cc.outputs[0], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.72
    b.inputs["Specular IOR Level"].default_value = 0.32
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["grass"] = m

    # --- Dry seed heads / straw
    m, nt, out = new_mat("MAT_Straw")
    b = principled(nt)
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    cc = nt.nodes.new("ShaderNodeMixRGB")
    cc.blend_type = "MULTIPLY"
    cc.inputs["Factor"].default_value = 1.0
    cc.inputs["Color1"].default_value = (*srgb(150, 118, 66), 1.0)
    nt.links.new(oi.outputs["Color"], cc.inputs["Color2"])
    nt.links.new(cc.outputs[0], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.7
    b.inputs["Specular IOR Level"].default_value = 0.3
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["straw"] = m

    # --- Tent canvas: warm canvas diffusely lit + inner-glow emission gradient
    m, nt, out = new_mat("MAT_TentCanvas")
    b = principled(nt)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    so = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], so.inputs[0])
    ox, oy, oz = so.outputs[0], so.outputs[1], so.outputs[2]
    # localized warm glow: only the canvas near the hanging lantern / door opening is lit from inside
    lx = mathn(nt, "MULTIPLY", ox, 0.95)
    ly = mathn(nt, "MULTIPLY", mathn(nt, "SUBTRACT", oy, -0.72), 0.74)
    lz = mathn(nt, "MULTIPLY", mathn(nt, "SUBTRACT", oz, 1.02), 0.95)
    r2 = mathn(nt, "ADD", mathn(nt, "ADD", mathn(nt, "MULTIPLY", lx, lx), mathn(nt, "MULTIPLY", ly, ly)), mathn(nt, "MULTIPLY", lz, lz))
    r = mathn(nt, "SQRT", r2, clamp=True)
    glow = ramp(nt, r, [
        (0.00, (1.00, 1.00, 1.00)),
        (0.32, (0.86, 0.86, 0.86)),
        (0.72, (0.48, 0.48, 0.48)),
        (1.20, (0.22, 0.22, 0.22)),
        (1.85, (0.085, 0.085, 0.085)),
    ], interp="EASE")
    # cloth fold noise, stretched vertically so the canvas reads as hanging fabric
    foldv = vec_combine(nt, mathn(nt, "MULTIPLY", ox, 6.5), mathn(nt, "MULTIPLY", oy, 1.3), mathn(nt, "MULTIPLY", oz, 1.1))
    foldn = noise3(nt, foldv, scale=1.0, detail=4.0, rough=0.58, distortion=0.55)
    fold = mathn(nt, "ADD", 0.36, mathn(nt, "MULTIPLY", foldn.outputs["Factor"], 1.05))
    g1 = mathn(nt, "MULTIPLY", glow, fold)
    g1 = mathn(nt, "MULTIPLY", g1, 0.93)
    dyn = dyn_value(nt, "DYN_Tent", 1.0)
    g1 = mathn(nt, "MULTIPLY", g1, dyn)
    nt.links.new(g1, b.inputs["Emission Strength"])
    b.inputs["Emission Color"].default_value = (1.0, 0.38, 0.12, 1.0)
    # cloth diffuse colour: dark olive / ochre canvas
    cloth = ramp(nt, foldn.outputs["Factor"], [
        (0.3, srgb(46, 46, 33)),
        (0.55, srgb(72, 68, 47)),
        (0.75, srgb(56, 54, 38)),
    ], interp="EASE")
    nt.links.new(cloth, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.9
    b.inputs["Specular IOR Level"].default_value = 0.22
    bmp = bump_from(nt, foldn.outputs["Factor"], strength=0.6, distance=0.035)
    nt.links.new(bmp, b.inputs["Normal"])
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["canvas"] = m

    # --- Tent trim / poles / rope / pegs
    for key, colr, rough in [
        ("wood", srgb(72, 48, 28), 0.8),
        ("rope", srgb(126, 108, 76), 0.9),
        ("trim", srgb(50, 38, 26), 0.88),
    ]:
        m, nt, out = new_mat("MAT_Tent_" + key)
        b = principled(nt)
        b.inputs["Base Color"].default_value = (*colr, 1.0)
        b.inputs["Roughness"].default_value = rough
        nt.links.new(b.outputs[0], out.inputs["Surface"])
        MATS["tent_" + key] = m

    # --- Enamel mug (cream body, dark rim) + dark metal
    m, nt, out = new_mat("MAT_Enamel")
    b = principled(nt)
    b.inputs["Base Color"].default_value = (*srgb(196, 184, 160), 1.0)
    b.inputs["Roughness"].default_value = 0.28
    b.inputs["Specular IOR Level"].default_value = 0.55
    b.inputs["Coat Weight"].default_value = 0.4
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["enamel"] = m

    m, nt, out = new_mat("MAT_EnamelRim")
    b = principled(nt)
    b.inputs["Base Color"].default_value = (*srgb(40, 48, 54), 1.0)
    b.inputs["Roughness"].default_value = 0.35
    b.inputs["Metallic"].default_value = 0.6
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["enamel_rim"] = m

    m, nt, out = new_mat("MAT_Coffee")
    b = principled(nt)
    b.inputs["Base Color"].default_value = (*srgb(26, 15, 8), 1.0)
    b.inputs["Roughness"].default_value = 0.12
    b.inputs["Specular IOR Level"].default_value = 0.6
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["coffee"] = m

    # --- Hills / distant ridge: soft hazy teal emissive-ish silhouettes
    for key, basec, emc, ems in [
        ("hill_far", srgb(26, 44, 52), srgb(15, 34, 42), 1.05),
        ("hill_near", srgb(20, 36, 40), srgb(10, 26, 31), 0.90),
    ]:
        m, nt, out = new_mat("MAT_" + key)
        b = principled(nt)
        b.inputs["Base Color"].default_value = (*basec, 1.0)
        b.inputs["Roughness"].default_value = 1.0
        b.inputs["Emission Color"].default_value = (*emc, 1.0)
        b.inputs["Emission Strength"].default_value = ems
        nt.links.new(b.outputs[0], out.inputs["Surface"])
        MATS[key] = m

    # --- Tiny emissive bodies driven by Object Info Color: stars, sparks, fireflies
    for key, strength in [("star", 11.0), ("spark", 5.8), ("firefly", 14.0), ("lantern", 30.0)]:
        m, nt, out = new_mat("MAT_" + key)
        oi = nt.nodes.new("ShaderNodeObjectInfo")
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Strength"].default_value = strength
        nt.links.new(oi.outputs["Color"], em.inputs["Color"])
        nt.links.new(em.outputs[0], out.inputs["Surface"])
        MATS[key] = m
        if key == "lantern":
            DYN["lantern"] = m.node_tree.nodes["Emission"]

    # --- Moon
    m, nt, out = new_mat("MAT_Moon")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*srgb(255, 242, 214), 1.0)
    em.inputs["Strength"].default_value = 6.5
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    MATS["moon"] = m

    m, nt, out = new_mat("MAT_MoonOccluder")
    em = nt.nodes.new("ShaderNodeEmission")
    # matches world gradient around the moon elevation: dark teal
    em.inputs["Color"].default_value = (0.0042, 0.0115, 0.0165, 1.0)
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    MATS["moon_dark"] = m

    log("materials built")


# ============================================================================
#  Scene / camera / world
# ============================================================================
SCENE = None
CAMERA = None


def setup_scene(args):
    global SCENE, CAMERA
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    SCENE = sc
    sc.name = "PinewoodNights"
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.fps = FPS
    sc.render.fps_base = 1.0
    sc.frame_start = 1
    sc.frame_end = LOOP_FRAMES
    sc.render.resolution_x = OUT_W
    sc.render.resolution_y = OUT_H
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.image_settings.color_depth = "8"
    sc.render.image_settings.compression = 30
    sc.render.film_transparent = False
    sc.render.use_motion_blur = False
    sc.render.use_file_extension = True
    sc.render.threads_mode = "AUTO"

    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0

    ev = sc.eevee
    ev.taa_render_samples = int(args.samples or 32)
    ev.use_shadows = True
    ev.shadow_ray_count = 2
    ev.shadow_step_count = 6
    ev.shadow_resolution_scale = 1.0
    ev.use_raytracing = False
    ev.use_fast_gi = False
    ev.bokeh_max_size = 64.0
    ev.use_bokeh_jittered = True
    ev.bokeh_overblur = 6.0
    ev.light_threshold = 0.002
    ev.use_overscan = False

    # collection
    col = bpy.data.collections.new("PinewoodNights")
    sc.collection.children.link(col)
    sc["_root_collection"] = col.name

    # camera
    cd = bpy.data.cameras.new("CampfireCamera")
    cam = bpy.data.objects.new("CampfireCamera", cd)
    col.objects.link(cam)
    sc.camera = cam
    CAMERA = cam
    cam.location = CAM_POS
    d = CAM_TARGET - CAM_POS
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    cd.lens = 35.0
    cd.sensor_width = 36.0
    cd.sensor_fit = "HORIZONTAL"
    cd.clip_start = 0.05
    cd.clip_end = 500.0
    # Depth of field is added in post (so the far stars don't turn into giant bokeh balls);
    # the Blender camera itself stays sharp. Pass --dof to enable the Eevee camera DOF.
    cd.dof.use_dof = bool(getattr(args, "dof", False))
    cd.dof.focus_distance = (FOCUS_POINT - CAM_POS).length
    cd.dof.aperture_fstop = float(getattr(args, "fstop", 2.2))
    cd.dof.aperture_blades = 7
    cd.dof.aperture_ratio = 1.0

    # world: vertical gradient from deep teal zenith to a slightly lighter, misty horizon
    w = bpy.data.worlds.new("PinewoodNightSky")
    w.use_nodes = True
    sc.world = w
    nt = w.node_tree
    nt.nodes.clear()
    wo = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    cr = nt.nodes.new("ShaderNodeValToRGB")
    cr.color_ramp.interpolation = "EASE"
    stops = [
        (-0.55, (0.0018, 0.0040, 0.0050)),
        (-0.02, (0.0045, 0.0100, 0.0120)),
        (0.02, (0.0120, 0.0300, 0.0340)),
        (0.11, (0.0085, 0.0225, 0.0285)),
        (0.27, (0.0042, 0.0118, 0.0168)),
        (0.60, (0.0018, 0.0052, 0.0083)),
        (1.00, (0.0008, 0.0023, 0.0043)),
    ]
    els = cr.color_ramp.elements
    for i, (pos, c) in enumerate(stops):
        el = els[i] if i < 2 else els.new(pos)
        el.position = pos
        el.color = (*c, 1.0)
    nt.links.new(sep.outputs["Z"], cr.inputs[0])
    nt.links.new(cr.outputs[0], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 1.0
    nt.links.new(bg.outputs[0], wo.inputs[0])

    # focus helper
    emp = bpy.data.objects.new("Focus_Fire", None)
    emp.empty_display_size = 0.2
    emp.location = FOCUS_POINT
    col.objects.link(emp)
    cd.dof.focus_object = emp

    log("scene setup complete")


def root_col():
    return bpy.data.collections[SCENE["_root_collection"]]


# ============================================================================
#  Terrain
# ============================================================================
def terrain_z(x, y):
    """Analytic ground height. Fire mound at origin, gentle clearing, far rise."""
    r = math.hypot(x, y)
    mound = 0.30 * math.exp(-(r / 0.92) ** 2) + 0.07 * math.exp(-(r / 2.4) ** 2)
    flat = min(1.0, max(0.12, (r - 0.7) / 2.2))
    n1 = mnoise.noise(Vector((x * 0.55 + 3.1, y * 0.55 - 1.7, 0.3)))
    n2 = mnoise.noise(Vector((x * 1.7 + 8.2, y * 1.7 + 2.4, 4.1)))
    n3 = mnoise.noise(Vector((x * 4.3 - 2.0, y * 4.3 + 7.7, 9.3)))
    und = (0.24 * n1 + 0.075 * n2 + 0.022 * n3) * flat
    # tent pad: flatten around the tent
    dt = math.hypot(x - TENT_POS.x, (y - TENT_POS.y) * 1.2)
    pad = min(1.0, max(0.0, (dt - 1.1) / 1.8))
    und *= 0.25 + 0.75 * pad
    far = 0.022 * max(0.0, y - 8.0) ** 1.14
    # dip slightly at the very front so the foreground reads as a clearing edge
    front = -0.02 * min(1.0, max(0.0, (-y - 2.0) / 4.0))
    # baseline at tent pad ~ 0.16
    z = 0.025 + mound + und + far + front
    return z


def build_terrain():
    col = root_col()
    xs = [-17.0 + 34.0 * i / 168 for i in range(169)]
    ys = [-7.6 + 54.6 * j / 260 for j in range(261)]
    nx, ny = len(xs), len(ys)
    verts = []
    for y in ys:
        for x in xs:
            verts.append((x, y, terrain_z(x, y)))
    faces = []
    for j in range(ny - 1):
        row0 = j * nx
        row1 = (j + 1) * nx
        for i in range(nx - 1):
            a = row0 + i
            faces.append((a, a + 1, row1 + i + 1, row1 + i))
    me = bpy.data.meshes.new("Ground")
    me.from_pydata(verts, [], faces)
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new("Ground", me)
    col.objects.link(ob)
    me.materials.append(MATS["ground"])
    log("terrain built: %d verts" % len(verts))
    return ob


# ============================================================================
#  Generic mesh helpers
# ============================================================================
def mesh_object(name, verts, faces, mat=None, smooth=False, color=None, link_col=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    me.update()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    if link_col:
        root_col().objects.link(ob)
    if mat is not None:
        me.materials.append(mat)
    if color is not None:
        ob.color = color
    return ob


def blob_mesh(name, loc, scale, rot, mat, seed=0, subdiv=3, rough=0.18, flat_bottom=0.42, smooth=True, color=None):
    """Irregular organic blob from an icosphere, flattened at the bottom."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=1.0)
    seedv = Vector((seed * 3.17 + 0.7, seed * 1.31 - 2.2, seed * 0.53 + 5.1))
    for v in bm.verts:
        n = v.co.normalized()
        d = 1.0 + rough * (0.72 * mnoise.noise(n * 1.55 + seedv) + 0.42 * mnoise.noise(n * 3.9 + seedv * 1.7))
        p = n * d
        p = Vector((p.x * scale[0], p.y * scale[1], p.z * scale[2]))
        low = -flat_bottom * scale[2]
        if p.z < low:
            p.z = low + (p.z - low) * 0.35
        v.co = p
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    root_col().objects.link(ob)
    ob.location = loc
    ob.rotation_euler = rot
    me.materials.append(mat)
    if color is not None:
        ob.color = color
    return ob


def make_log(name, p0, p1, r0, r1, mat, seed=0, sides=10, segs=14, bend=0.05, rough=0.14, cap=True, color=None):
    p0 = Vector(p0)
    p1 = Vector(p1)
    axis = p1 - p0
    length = axis.length
    d = axis.normalized()
    rng = random.Random(seed)
    bendv = Vector((rng.uniform(-1, 1), 0.0, rng.uniform(-0.8, 0.8))) * bend * length
    sd = Vector((seed * 2.1, seed * 0.73, seed * 1.37))
    verts = []
    for i in range(segs + 1):
        t = i / segs
        yy = t * length
        cx = bendv.x * math.sin(PI * t)
        cz = bendv.z * math.sin(PI * t)
        rr = r0 * (1 - t) + r1 * t
        # knots: slight radius bulges
        rr *= 1 + 0.10 * math.sin(t * 9.0 + seed * 1.3)
        for k in range(sides):
            a = TAU * k / sides
            rn = 1 + rough * (0.7 * mnoise.noise(Vector((math.cos(a) * 1.8, yy * 2.6, math.sin(a) * 1.8)) + sd)
                              + 0.4 * mnoise.noise(Vector((math.cos(a) * 4.5, yy * 6.0, math.sin(a) * 4.5)) + sd))
            verts.append((cx + math.cos(a) * rr * rn, yy, cz + math.sin(a) * rr * rn))
    faces = []
    for i in range(segs):
        for k in range(sides):
            a = i * sides + k
            b = i * sides + (k + 1) % sides
            c = (i + 1) * sides + (k + 1) % sides
            dd = (i + 1) * sides + k
            faces.append((a, b, c, dd))
    if cap:
        # start cap (facing -Y)
        c0 = len(verts)
        verts.append((bendv.x * 0.0, 0.0, bendv.z * 0.0))
        for k in range(sides):
            faces.append((c0, (k + 1) % sides, k))
        c1 = len(verts)
        verts.append((bendv.x * math.sin(PI), length, bendv.z * math.sin(PI)))
        for k in range(sides):
            a = segs * sides + k
            b = segs * sides + (k + 1) % sides
            faces.append((c1, a, b))
    ob = mesh_object(name, verts, faces, mat=mat, smooth=False, color=color)
    for p in ob.data.polygons:
        p.use_smooth = True
    ob.location = p0
    ob.rotation_euler = d.to_track_quat("Y", "Z").to_euler()
    return ob


# ============================================================================
#  Campfire: stones, logs, embers, flame
# ============================================================================
def build_fire_ring():
    rng = random.Random(11)
    n = 13
    for i in range(n):
        # leave a gap at the front-centre of the ring so the charred front log and embers read clearly
        if i in (9, 10):
            continue
        ang = TAU * i / n + 0.16 + rng.uniform(-0.10, 0.10)
        rad = rng.uniform(0.84, 1.00)
        x = math.cos(ang) * rad
        y = math.sin(ang) * rad * 0.96
        # front stones a touch larger so the stage reads well
        frontness = max(0.0, -math.sin(ang))
        sx = rng.uniform(0.155, 0.245) * (1.0 + 0.16 * frontness)
        sz = rng.uniform(0.105, 0.185) * (1.0 + 0.12 * frontness)
        sy = sx * rng.uniform(0.76, 1.0)
        gz = terrain_z(x, y)
        loc = (x + rng.uniform(-0.03, 0.03), y + rng.uniform(-0.03, 0.03), gz + sz * 0.56)
        rot = (rng.uniform(-0.18, 0.18), rng.uniform(-0.2, 0.2), rng.uniform(0, TAU))
        blob_mesh("FireStone_%02d" % i, loc, (sx, sy, sz), rot, MATS["rock"], seed=i + 3,
                  subdiv=3, rough=0.26, flat_bottom=0.56)
    # a few smaller satellite stones around the ring, partly sunk
    for i in range(11):
        ang = rng.uniform(0, TAU)
        rad = rng.uniform(1.12, 1.70)
        x = math.cos(ang) * rad
        y = math.sin(ang) * rad
        if y < -0.55 and abs(x) < 0.48:
            continue
        s = rng.uniform(0.050, 0.125)
        gz = terrain_z(x, y)
        blob_mesh("LooseStone_%02d" % i, (x, y, gz + s * 0.52), (s * rng.uniform(1.0, 1.55), s, s * rng.uniform(0.52, 0.85)),
                  (rng.uniform(-0.2, 0.2), rng.uniform(-0.2, 0.2), rng.uniform(0, TAU)),
                  MATS["rock"], seed=40 + i, subdiv=2, rough=0.28, flat_bottom=0.55)
    log("fire ring built")


def build_logs_and_embers():
    rng = random.Random(23)

    def gz(x, y):
        return terrain_z(x, y)

    # two crossed base logs sitting on the mound
    make_log("Log_Base_A", (-0.70, -0.14, gz(-0.70, -0.14) + 0.155), (0.48, 0.09, gz(0.48, 0.09) + 0.155),
             0.102, 0.082, MATS["charwood"], seed=1, bend=0.035, segs=16)
    make_log("Log_Base_B", (0.64, -0.20, gz(0.64, -0.20) + 0.150), (-0.38, 0.22, gz(-0.38, 0.22) + 0.160),
             0.098, 0.078, MATS["charwood"], seed=2, bend=0.04, segs=16)
    # foreground charred log lying across the front gap of the ring, clearly visible in the stage
    make_log("Log_Front", (-0.78, -0.94, gz(-0.78, -0.94) + 0.078), (0.62, -0.90, gz(0.62, -0.90) + 0.074),
             0.098, 0.078, MATS["charwood"], seed=3, bend=0.040, segs=18)
    make_log("Log_FrontR", (0.66, -0.78, gz(0.66, -0.78) + 0.068), (1.16, -0.52, gz(1.16, -0.52) + 0.070),
             0.074, 0.056, MATS["charwood"], seed=4, bend=0.03, segs=12)
    # teepee logs leaning inward; tips are near the fire bed + 0.55..0.62 m
    tips = [
        ((-0.63, -0.38, gz(-0.63, -0.38) + 0.070), (-0.075, 0.02, 0.965), 0.088, 0.056, 0.035),
        ((0.655, -0.35, gz(0.655, -0.35) + 0.070), (0.085, -0.02, 0.985), 0.086, 0.058, 0.040),
        ((-0.42, 0.46, gz(-0.42, 0.46) + 0.070), (0.000, 0.07, 0.955), 0.080, 0.052, 0.035),
        ((0.44, 0.48, gz(0.44, 0.48) + 0.070), (-0.050, 0.00, 0.940), 0.078, 0.050, 0.035),
    ]
    for i, (a, b, r0, r1, bend) in enumerate(tips):
        make_log("Log_Teepee_%d" % i, a, b, r0, r1, MATS["charwood"], seed=10 + i, bend=bend, segs=15)
    # short burnt log on the ground to the right
    make_log("Log_Side", (1.02, -0.44, gz(1.02, -0.44) + 0.055), (1.46, -0.13, gz(1.46, -0.13) + 0.058),
             0.064, 0.048, MATS["charwood"], seed=21, bend=0.03, segs=10)
    # a few charred sticks poking out
    make_log("Stick_1", (-0.36, -0.48, gz(-0.36, -0.48) + 0.115), (0.34, -0.66, gz(0.34, -0.66) + 0.070),
             0.030, 0.018, MATS["charwood"], seed=31, segs=8, sides=6, bend=0.035)
    make_log("Stick_2", (0.22, 0.46, gz(0.22, 0.46) + 0.045), (0.60, 0.74, gz(0.60, 0.74) + 0.065),
             0.026, 0.015, MATS["charwood"], seed=32, segs=8, sides=6, bend=0.04)

    # ember / coal bed: irregular glowing chunks resting on the mound
    for i in range(40):
        ang = rng.uniform(0, TAU)
        rad = rng.uniform(0.02, 0.55)
        x = math.cos(ang) * rad
        y = math.sin(ang) * rad * 0.9
        s = rng.uniform(0.032, 0.088)
        blob_mesh("Ember_%02d" % i, (x, y, gz(x, y) + 0.038 + rng.uniform(-0.012, 0.045)),
                  (s * rng.uniform(0.9, 1.5), s * rng.uniform(0.9, 1.4), s * rng.uniform(0.55, 0.9)),
                  (rng.uniform(0, 3), rng.uniform(0, 3), rng.uniform(0, 6)), MATS["ember"],
                  seed=100 + i, subdiv=2, rough=0.28, flat_bottom=0.6)
    # flattened coal-bed blobs that read as glowing embers between the logs
    for i in range(9):
        ang = rng.uniform(0, TAU)
        rad = rng.uniform(0.06, 0.34)
        x = math.cos(ang) * rad
        y = math.sin(ang) * rad
        blob_mesh("CoalBed_%d" % i, (x, y, gz(x, y) + 0.030 + rng.uniform(-0.005, 0.020)),
                  (rng.uniform(0.15, 0.26), rng.uniform(0.13, 0.24), rng.uniform(0.040, 0.070)),
                  (0, 0, rng.uniform(0, 3)), MATS["ember"], seed=140 + i, subdiv=2, rough=0.25, flat_bottom=0.45)
    # a handful of larger, clearly glowing embers in the front gap (visible in the bottom stage)
    for i in range(10):
        x = rng.uniform(-0.50, 0.50)
        y = rng.uniform(-0.70, -0.30)
        if math.hypot(x, y) > 0.86:
            continue
        s = rng.uniform(0.045, 0.082)
        blob_mesh("GapEmber_%02d" % i, (x, y, gz(x, y) + 0.055 + rng.uniform(0.0, 0.035)),
                  (s * rng.uniform(1.0, 1.6), s * rng.uniform(0.9, 1.4), s * rng.uniform(0.55, 0.85)),
                  (rng.uniform(0, 3), rng.uniform(0, 3), rng.uniform(0, 6)), MATS["ember"],
                  seed=170 + i, subdiv=2, rough=0.26, flat_bottom=0.5)
    log("logs + embers built")


# ---------------------------------------------------------------------------
#  Animated flame tongues
# ---------------------------------------------------------------------------
class FlameTongue:
    """A camera-facing, procedurally deformed flame sheet with UV (across, up)."""

    def __init__(self, name, x, y, z0, H, W, yaw_deg, lean, phase, hot,
                 sway=0.085, nu=9, nv=24, f_sway=2, f_ripple=4):
        self.name = name
        self.x, self.y, self.z0 = x, y, z0
        self.H, self.W = H, W
        self.yaw = math.radians(yaw_deg)
        self.lean = lean
        self.phase = phase
        self.hot = hot
        self.sway = sway
        self.nu, self.nv = nu, nv
        self.f_sway = f_sway
        self.f_ripple = f_ripple
        rng = random.Random(name + str(round(phase * 1000)))
        self.p1 = phase
        self.p2 = phase * 1.73 + 0.35
        self.p3 = phase * 2.31 + 1.1
        self.p4 = phase * 0.87 + 2.3
        self.p5 = phase * 3.1 + 0.6
        self.sw1 = sway * rng.uniform(0.8, 1.25)
        self.sw2 = sway * rng.uniform(0.55, 0.95)
        self.sw3 = sway * rng.uniform(0.50, 0.92)
        self.k1 = rng.uniform(2.0, 3.6)
        self.k2 = rng.uniform(4.2, 6.4)
        self.k3 = rng.uniform(7.0, 10.0)
        self.fw = rng.choice([2, 3, 3, 4])
        self.fh = rng.choice([2, 2, 3])
        self.twist = rng.uniform(-0.22, 0.22)
        self.base_z = z0
        self._build_static()

    def _build_static(self):
        nu, nv = self.nu, self.nv
        verts = [(0.0, 0.0, 0.0)] * (nu * nv)
        faces = []
        for j in range(nv - 1):
            for i in range(nu - 1):
                a = j * nu + i
                faces.append((a, a + 1, a + nu + 1, a + nu))
        self.faces = faces
        me = bpy.data.meshes.new("Flame_" + self.name)
        me.from_pydata(verts, [], faces)
        me.update()
        uvl = me.uv_layers.new(name="UVMap")
        uvs = []
        for loop in me.loops:
            vi = loop.vertex_index
            uvs.extend([(vi % nu) / (nu - 1), (vi // nu) / (nv - 1)])
        uvl.data.foreach_set("uv", uvs)
        for p in me.polygons:
            p.use_smooth = True
        ob = bpy.data.objects.new("Flame_" + self.name, me)
        root_col().objects.link(ob)
        me.materials.append(MATS["flame"])
        ob.color = (self.hot, 0.0, 0.0, 1.0)
        ob.visible_shadow = False
        ob.visible_diffuse = False
        ob.visible_glossy = False
        self.obj = ob
        self.mesh = me
        self.verts = verts
        self.update(0.0)

    def update(self, t):
        nu, nv = self.nu, self.nv
        W, H, z0 = self.W, self.H, self.base_z
        ph = self.phase
        # global stretch
        hstretch = 1.0 + 0.075 * math.sin(TAU * (self.fh * t + ph * 0.9)) + 0.035 * math.sin(TAU * (2 * self.fh * t + ph * 1.7))
        h = H * hstretch
        a1 = self.sw1 * (0.9 + 0.35 * math.sin(TAU * (self.f_sway * t + ph)))
        a2 = self.sw2 * (0.8 + 0.3 * math.sin(TAU * (self.f_ripple * t + ph * 1.3)))
        a3 = self.sw3
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        ox, oy = self.x, self.y
        for j in range(nv):
            s = j / (nv - 1)
            # travelling waves upward: negative temporal phase => motion up the tongue
            wav = math.sin(TAU * (1.9 * s - self.f_sway * t) + ph * 5.3)
            wav2 = math.sin(TAU * (3.6 * s - self.f_ripple * t) + ph * 8.1 + 0.8)
            cx = (self.lean * s ** 1.45
                  + a1 * math.sin(TAU * (self.f_sway * t + ph) + self.k1 * s) * s ** 1.55
                  + a2 * math.sin(TAU * (self.f_ripple * t + ph * 0.61) + self.k2 * s) * s ** 2.2
                  + a3 * wav * s ** 2.1)
            # width profile: narrow at the base, bulging low, long taper to a point
            prof = ((1.0 - s ** 1.85) ** 1.02) * (0.40 + 0.66 * min(1.0, s / 0.19))
            wmod = (1.0 + 0.22 * wav + 0.13 * wav2
                    + 0.08 * math.sin(TAU * (2 * self.f_ripple * t + ph * 2.1)))
            halfw = W * prof * wmod * (1.0 + 0.07 * math.sin(TAU * (self.fh * t + ph * 1.9)))
            zz = z0 + (s ** 0.95) * h
            yloc = (0.055 * math.sin(TAU * (self.f_sway * t + ph * 1.3) + 2.0 * s)
                    + 0.035 * math.sin(TAU * (self.f_ripple * t + ph * 0.4) + 4.0 * s)) * s ** 1.4
            for i in range(nu):
                u = (i / (nu - 1)) * 2.0 - 1.0
                lx = cx + u * halfw + 0.045 * W * math.sin(TAU * (2.4 * s - self.f_ripple * t) + ph * 4.0) * u * (1.0 - abs(u)) * (0.3 + 0.7 * s)
                verts_idx = j * nu + i
                wx = ox + cy * lx - sy * yloc
                wy = oy + sy * lx + cy * yloc
                self.verts[verts_idx] = (wx, wy, zz)
        self.mesh.vertices.foreach_set("co", [c for v in self.verts for c in v])
        self.mesh.update()


def build_flames():
    global FLAME_TONGUES
    # (name, x, y, z0, height, width, yaw, lean, phase, hot, sway, f_sway, f_ripple)
    specs = [
        ("main",        0.005, -0.12, 0.46, 1.22, 0.230, -4.0,  0.045, 0.13, 0.56, 0.140, 2, 4),
        ("core",       -0.020, -0.26, 0.48, 0.82, 0.145,  5.0, -0.020, 0.57, 0.76, 0.065, 3, 5),
        ("left_tall",  -0.170, -0.14, 0.45, 0.80, 0.170, 12.0, -0.165, 0.31, 0.46, 0.125, 3, 4),
        ("right_tall",  0.195, -0.07, 0.45, 0.90, 0.180, -13.0, 0.185, 0.79, 0.48, 0.120, 2, 5),
        ("left_front", -0.290, -0.36, 0.43, 0.50, 0.140, 18.0, -0.230, 0.44, 0.38, 0.085, 3, 5),
        ("right_front", 0.305, -0.33, 0.43, 0.58, 0.150, -16.0, 0.220, 0.91, 0.38, 0.086, 3, 4),
        ("back_left",  -0.130,  0.10, 0.47, 0.74, 0.160, -8.0, -0.125, 0.66, 0.32, 0.095, 2, 4),
        ("back_right",  0.160,  0.13, 0.47, 0.78, 0.170, 10.0, 0.130, 0.22, 0.32, 0.095, 3, 4),
        ("small_l1",   -0.375, -0.10, 0.42, 0.24, 0.070, 26.0, -0.34, 0.36, 0.30, 0.050, 3, 6),
        ("small_r1",    0.390, -0.08, 0.42, 0.27, 0.075, -26.0, 0.34, 0.74, 0.30, 0.050, 3, 5),
        ("small_c1",    0.040, -0.44, 0.43, 0.27, 0.070,  2.0, 0.10, 0.84, 0.34, 0.040, 4, 6),
        ("small_l2",   -0.195, -0.43, 0.43, 0.25, 0.065, 10.0, -0.18, 0.14, 0.30, 0.040, 4, 6),
        ("small_r2",    0.230, -0.43, 0.43, 0.26, 0.065, -10.0, 0.18, 0.52, 0.30, 0.040, 4, 5),
        ("back_glow",   0.000,  0.21, 0.47, 0.56, 0.205,  0.0, 0.00, 0.95, 0.18, 0.070, 2, 4),
        ("back_tall",  -0.080,  0.17, 0.47, 0.74, 0.140, -4.0, -0.08, 0.48, 0.28, 0.100, 2, 4),
        ("back_tall2",  0.110,  0.19, 0.47, 0.72, 0.135,  5.0, 0.10, 0.86, 0.28, 0.095, 2, 5),
        ("mid_l",      -0.100, -0.28, 0.45, 0.55, 0.105, 7.0, -0.12, 0.05, 0.40, 0.062, 3, 6),
        ("mid_r",       0.120, -0.27, 0.45, 0.58, 0.110, -8.0, 0.10, 0.69, 0.40, 0.062, 3, 5),
    ]
    FLAME_TONGUES = []
    for sp in specs:
        name, x, y, z0, H, W, yaw, lean, phase, hot, sway, fs, fr = sp
        FLAME_TONGUES.append(FlameTongue(name, x, y, z0 + 0.02, H, W, yaw, lean, phase, hot, sway=sway, f_sway=fs, f_ripple=fr))
    log("flames built: %d tongues" % len(FLAME_TONGUES))


# ---------------------------------------------------------------------------
#  Sparks (looping respawn) and fireflies (looping drift + blink)
# ---------------------------------------------------------------------------
def make_ico_unit(name, mat):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    root_col().objects.link(ob)
    me.materials.append(mat)
    ob.visible_shadow = False
    return ob


def build_sparks():
    global SPARKS
    rng = random.Random(901)
    n = 52
    for i in range(n):
        ob = make_ico_unit("Spark_%02d" % i, MATS["spark"])
        big = rng.random() < 0.18
        base_r = rng.uniform(0.011, 0.020) if big else rng.uniform(0.0046, 0.0094)
        ang = rng.uniform(0, TAU)
        rad = rng.uniform(0.02, 0.48)
        data = {
            "x0": math.cos(ang) * rad, "y0": math.sin(ang) * rad * 0.85 - 0.12,
            "z0": rng.uniform(0.46, 1.05) + (0.20 if big else 0.0),
            "rise": rng.uniform(0.9, 2.05) * (0.80 + 0.35 * rng.random()),
            "off": rng.random(),
            "speed": rng.choice([1, 1, 2, 2, 2, 3]),  # loops per 8 s
            "windx": rng.uniform(0.18, 0.85),
            "windy": rng.uniform(-0.10, 0.35),
            "wob": rng.uniform(0.06, 0.26),
            "wobf": rng.choice([2, 3, 4]),
            "ph": rng.uniform(0, TAU),
            "ph2": rng.uniform(0, TAU),
            "r": base_r,
            "warm": rng.uniform(0.0, 1.0),
            "flickf": rng.choice([3, 4, 5, 6, 7]),
        }
        SPARKS.append((ob, data))
    log("sparks built: %d" % len(SPARKS))


def build_fireflies():
    global FIREFLIES
    rng = random.Random(733)
    spots = [
        (-3.35, 3.3, 0.95), (-2.55, 4.6, 1.45), (-1.95, 3.5, 0.85), (-3.9, 5.2, 1.65),
        (-2.2, 6.2, 1.2), (-4.4, 3.1, 0.7), (-1.6, 5.6, 1.9), (-3.05, 7.0, 1.3),
        (2.05, 4.4, 1.15), (2.75, 5.4, 1.7), (4.35, 5.3, 1.4), (5.3, 6.3, 1.9),
        (2.4, 7.3, 1.2), (6.2, 4.9, 1.0), (3.9, 7.9, 2.0), (1.6, 5.9, 0.8),
        (-0.9, 4.0, 1.7), (4.9, 8.6, 1.5),
    ]
    for i, (bx, by, bz) in enumerate(spots):
        ob = make_ico_unit("Firefly_%02d" % i, MATS["firefly"])
        data = {
            "base": Vector((bx, by, bz)),
            "ax": rng.uniform(0.16, 0.5), "ay": rng.uniform(0.12, 0.4), "az": rng.uniform(0.12, 0.35),
            "p1": rng.uniform(0, TAU), "p2": rng.uniform(0, TAU), "p3": rng.uniform(0, TAU),
            "p4": rng.uniform(0, TAU),
            "kx": rng.choice([1, 1, 2]), "ky": rng.choice([1, 2]), "kz": rng.choice([1, 2, 2]),
            "blinkf": rng.choice([2, 2, 3, 3, 4]),
            "p5": rng.uniform(0, TAU), "p6": rng.uniform(0, TAU),
            "r": rng.uniform(0.018, 0.028),
            "tint": (rng.uniform(0.0, 0.25), 1.0, rng.uniform(0.15, 0.45)),
        }
        FIREFLIES.append((ob, data))
    log("fireflies built: %d" % len(FIREFLIES))


# ============================================================================
#  Lights
# ============================================================================
def add_light(name, kind, loc, energy, color, radius=0.25, shadow=True, rot=None, angle=None, cutoff=None):
    ld = bpy.data.lights.new(name, kind)
    ld.energy = energy
    ld.color = color
    if kind in ("POINT", "SPOT"):
        ld.shadow_soft_size = radius
    if kind == "SUN" and angle is not None:
        ld.angle = angle
    if kind == "AREA":
        ld.shape = "DISK"
        ld.size = radius
    if cutoff is not None:
        ld.use_custom_distance = True
        ld.cutoff_distance = float(cutoff)
    ld.use_shadow = shadow
    ob = bpy.data.objects.new(name, ld)
    root_col().objects.link(ob)
    ob.location = loc
    if rot is not None:
        ob.rotation_euler = rot
    LIGHTS[name] = ob
    return ob


def build_lights():
    warm = (1.0, 0.43, 0.135)
    warm_core = (1.0, 0.34, 0.08)
    warm_high = (1.0, 0.50, 0.18)

    # Fire lights: layered for a soft, flickering, deep-warm pool.
    add_light("Fire_Main", "POINT", (0.0, -0.12, 0.78), 700.0, warm, radius=0.32, shadow=True)
    add_light("Fire_Core", "POINT", (0.0, -0.22, 0.52), 105.0, warm_core, radius=0.20, shadow=True)
    add_light("Fire_High", "POINT", (0.04, 0.02, 1.25), 300.0, warm_high, radius=0.50, shadow=True)
    add_light("Fire_FrontFill", "POINT", (0.0, -1.20, 0.42), 38.0, (1.0, 0.45, 0.16), radius=0.7, shadow=False)
    add_light("Fire_BackRim", "POINT", (0.10, 0.95, 0.55), 65.0, (1.0, 0.42, 0.13), radius=0.5, shadow=True)
    # extra warm reach so nearby pines / tent pick up firelight (shorter falloff, no shadows)
    add_light("Fire_TreeRim", "POINT", (0.05, 0.30, 1.65), 380.0, (1.0, 0.44, 0.14), radius=0.9, shadow=False, cutoff=17.0)

    # Moon key: cool rim from upper right / behind, and a faint second cool fill from the left.
    moon_dir = Vector((0.30, 0.88, 0.36)).normalized()  # direction light travels
    add_light("Moon_Key", "SUN", (20, 40, 30), 2.90, (0.48, 0.66, 1.0), shadow=True,
              rot=moon_dir.to_track_quat("-Z", "Y").to_euler(), angle=math.radians(5.0))
    fill_dir = Vector((-0.45, 0.55, 0.45)).normalized()
    add_light("Moon_Fill", "SUN", (-20, 20, 20), 0.85, (0.32, 0.52, 0.86), shadow=False,
              rot=fill_dir.to_track_quat("-Z", "Y").to_euler(), angle=math.radians(12.0))

    # Tent: interior lantern-light (no shadows so the canvas & ground pick up a soft spill) + lantern sphere
    tz = terrain_z(TENT_POS.x, TENT_POS.y)
    rotm = Matrix.Rotation(TENT_YAW, 4, "Z")

    def tlocal(lx, ly, lz):
        return TENT_POS + (rotm @ Vector((lx, ly, lz))) + Vector((0, 0, tz))

    lantern_pos = tlocal(0.02, -0.72, 1.06)
    add_light("Tent_Lantern", "POINT", lantern_pos, 36.0, (1.0, 0.56, 0.24), radius=0.10, shadow=False)
    add_light("Tent_Inner", "POINT", tlocal(0.0, 0.15, 0.95), 24.0, (1.0, 0.50, 0.20), radius=0.35, shadow=False)
    add_light("Tent_Spill", "POINT", tlocal(-0.35, -1.45, 0.70), 15.0, (1.0, 0.55, 0.24), radius=0.5, shadow=False)

    # Lantern sphere + top cap + hanging cord are added in build_tent()
    log("lights built")


# ============================================================================
#  Tent
# ============================================================================
def tent_world(local):
    tz = terrain_z(TENT_POS.x, TENT_POS.y)
    return TENT_POS + (Matrix.Rotation(TENT_YAW, 4, "Z") @ Vector(local)) + Vector((0, 0, tz))


def build_tent():
    tz = terrain_z(TENT_POS.x, TENT_POS.y)
    W, H, L = TENT_HALF_W, TENT_H, TENT_LEN
    verts = []
    faces = []

    # --- side canvas panels (sagging, wrinkled)
    ny, nc = 18, 9
    for side in (-1, 1):
        base = len(verts)
        for j in range(ny + 1):
            yy = -L / 2 + L * j / ny
            for i in range(nc + 1):
                s = i / nc
                x = side * W * s
                z = H * (1.0 - s)
                sag = 0.065 * math.sin(PI * s) * (0.55 + 0.45 * math.sin(PI * j / ny))
                wob = 0.035 * math.sin(PI * s) * math.sin(TAU * (j / ny) * 2.4 + 0.6 + side * 0.8)
                xx = x + side * wob * (0.35 + 0.65 * s)
                zz = z - sag + 0.02 * math.sin(PI * s) * math.sin(TAU * (j / ny) * 4.0 + 1.1)
                verts.append((xx, yy, zz))

        def idx(j, i):
            return base + j * (nc + 1) + i

        for j in range(ny):
            for i in range(nc):
                if side > 0:
                    faces.append((idx(j, i), idx(j, i + 1), idx(j + 1, i + 1), idx(j + 1, i)))
                else:
                    faces.append((idx(j, i), idx(j + 1, i), idx(j + 1, i + 1), idx(j, i + 1)))

    # --- back wall
    base = len(verts)
    verts += [(-W, L / 2 - 0.3, 0.01), (W, L / 2 - 0.3, 0.01), (0.0, L / 2 + 0.05, H * 0.985)]
    faces.append((base + 1, base, base + 2))

    # --- front door flaps: two narrow triangles left half-open, pulled to the sides
    rows = 10
    for side in (-1, 1):
        base = len(verts)
        for j in range(rows + 1):
            s = j / rows
            z = H * (1.0 - s) - 0.03 * math.sin(PI * s)
            a = W * (0.13 + 0.67 * (s ** 1.22))  # half width of the open doorway at this height
            for k in range(4):
                f = k / 3.0
                x = side * (a + (W - a) * f)
                # tied-back flaps bulge slightly outward and forward
                yy = -L / 2 - 0.035 - 0.10 * math.sin(PI * s) * (0.3 + 0.7 * f) - 0.02 * math.sin(PI * f)
                verts.append((x, yy, z - 0.025 * f * (0.4 + 0.6 * s)))
        def idx2(j, k):
            return base + j * 4 + k

        for j in range(rows):
            for k in range(3):
                if side > 0:
                    faces.append((idx2(j, k), idx2(j + 1, k), idx2(j + 1, k + 1), idx2(j, k + 1)))
                else:
                    faces.append((idx2(j, k), idx2(j, k + 1), idx2(j + 1, k + 1), idx2(j + 1, k)))

    canvas = mesh_object("Tent_Canvas", verts, faces, mat=MATS["canvas"], smooth=True)
    canvas.location = (TENT_POS.x, TENT_POS.y, tz)
    canvas.rotation_euler = (0, 0, TENT_YAW)

    # --- inner ground sheet
    fy, fx = 8, 6
    fv = []
    ff = []
    for j in range(fy + 1):
        yy = -L / 2 + 0.10 + (L - 0.2) * j / fy
        for i in range(fx + 1):
            xx = -W * 0.86 + 2 * W * 0.86 * i / fx
            fv.append((xx, yy, 0.03))
    for j in range(fy):
        for i in range(fx):
            a = j * (fx + 1) + i
            ff.append((a, a + fx + 1, a + fx + 2, a + 1))
    floor = mesh_object("Tent_Floor", fv, ff, mat=MATS["tent_trim"], smooth=False)
    floor.location = (TENT_POS.x, TENT_POS.y, tz)
    floor.rotation_euler = (0, 0, TENT_YAW)

    # --- bedroll inside (visible through the opening)
    m, nt, out = new_mat("MAT_Bedroll")
    b = principled(nt)
    b.inputs["Base Color"].default_value = (*srgb(116, 52, 38), 1.0)
    b.inputs["Roughness"].default_value = 0.92
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    MATS["bedroll"] = m
    br = blob_mesh("Tent_Bedroll", tent_world((0.28, 0.30, 0.17)), (0.34, 0.60, 0.15),
                   (0.0, 0.0, TENT_YAW + 0.15), m, seed=77, subdiv=2, rough=0.16, flat_bottom=0.5)
    # a pillow-ish bundle
    blob_mesh("Tent_Bundle", tent_world((-0.25, 0.45, 0.16)), (0.24, 0.30, 0.14),
              (0.0, 0.0, TENT_YAW - 0.3), m, seed=79, subdiv=2, rough=0.2, flat_bottom=0.5)

    # --- poles / ridge poles
    f_pole_b = tent_world((0.0, -L / 2 - 0.035, -0.12))
    f_pole_t = tent_world((0.0, -L / 2 - 0.035, H + 0.24))
    make_log("Tent_Pole_Front", f_pole_b, f_pole_t, 0.030, 0.023, MATS["tent_wood"], seed=201, sides=8, segs=8, bend=0.012, rough=0.08)
    b_pole_b = tent_world((0.0, L / 2 + 0.035, -0.10))
    b_pole_t = tent_world((0.0, L / 2 + 0.035, H + 0.20))
    make_log("Tent_Pole_Back", b_pole_b, b_pole_t, 0.030, 0.023, MATS["tent_wood"], seed=202, sides=8, segs=6, bend=0.010, rough=0.08)
    ridge_a = tent_world((0.0, -L / 2 - 0.16, H + 0.065))
    ridge_b = tent_world((0.0, L / 2 + 0.16, H + 0.060))
    make_log("Tent_RidgePole", ridge_a, ridge_b, 0.026, 0.026, MATS["tent_wood"], seed=203, sides=8, segs=8, bend=0.008, rough=0.08)

    # ridge seam cover (dark strip along the tent ridge)
    rv = []
    rf = []
    for j in range(15):
        yy = -L / 2 - 0.02 + (L + 0.04) * j / 14
        for k in range(3):
            frr = k / 2.0
            xx = (frr - 0.5) * 0.11
            zz = H + 0.030 - 0.03 * (1 - abs(2 * frr - 1) ** 2) * 0.4 + 0.018 * math.sin(j * 1.4)
            rv.append((xx, yy, zz))
    for j in range(14):
        for k in range(2):
            a = j * 3 + k
            rf.append((a, a + 1, a + 4, a + 3))
    seam = mesh_object("Tent_RidgeSeam", rv, rf, mat=MATS["tent_trim"], smooth=True)
    seam.location = (TENT_POS.x, TENT_POS.y, tz)
    seam.rotation_euler = (0, 0, TENT_YAW)

    # --- ropes + stakes
    ropes = [
        ((0.0, -L / 2 - 0.10, H + 0.16), (0.0, -L / 2 - 1.75, 0.05), 0.012),
        ((0.0, -L / 2 - 0.05, H + 0.05), (-W - 1.05, -L / 2 - 0.95, 0.05), 0.010),
        ((0.0, -L / 2 - 0.05, H + 0.05), (W + 1.00, -L / 2 - 1.05, 0.05), 0.010),
        ((0.0, L / 2 + 0.05, H + 0.05), (W + 1.15, L / 2 + 0.60, 0.05), 0.010),
    ]
    for i, (a, b, rr) in enumerate(ropes):
        wa = tent_world(a)
        wb = tent_world(b)
        make_log("Tent_Rope_%d" % i, wa, wb, rr, rr, MATS["tent_rope"], seed=220 + i, sides=5, segs=5, bend=0.035, rough=0.05)
        # stake
        peg_top = wb + Vector((0.0, 0.02, 0.16))
        peg_bot = wb + Vector((0.0, 0.0, -0.10))
        make_log("Tent_Peg_%d" % i, peg_bot, peg_top, 0.020, 0.013, MATS["tent_wood"], seed=230 + i, sides=6, segs=2, bend=0.0, rough=0.03)
    # a couple of side guy lines from the eave mids
    for i, side in enumerate((-1, 1)):
        wa = tent_world((side * W * 0.99, -L * 0.08, 0.06))
        wb = tent_world((side * (W + 0.85), -L * 0.12, 0.04))
        make_log("Tent_Rope_Side_%d" % i, wa, wb, 0.009, 0.009, MATS["tent_rope"], seed=240 + i, sides=5, segs=4, bend=0.02, rough=0.04)
        make_log("Tent_Peg_Side_%d" % i, wb + Vector((0, 0, -0.10)), wb + Vector((0, 0.02, 0.14)),
                 0.018, 0.012, MATS["tent_wood"], seed=250 + i, sides=6, segs=2, bend=0.0, rough=0.03)

    # --- hanging lantern (same spot as Tent_Lantern light, slightly below it)
    lp = LIGHTS["Tent_Lantern"].location.copy()
    lantern = make_ico_unit("Tent_Lantern_Globe", MATS["lantern"])
    lantern.location = lp + Vector((0.0, 0.0, -0.06))
    lantern.scale = (0.074, 0.074, 0.088)
    lantern.color = (1.0, 0.70, 0.36, 1.0)
    # little dark cap + hanging cord from the ridge
    cap_b = lp + Vector((0.0, 0.0, -0.005))
    cap_t = lp + Vector((0.0, 0.0, 0.045))
    make_log("Tent_Lantern_Cap", cap_b, cap_t, 0.040, 0.018, MATS["tent_trim"], seed=260, sides=10, segs=2, bend=0.0, rough=0.02)
    cord_a = lp + Vector((0.0, 0.0, 0.045))
    cord_b = tent_world((0.2, -0.72, 1.80))
    make_log("Tent_Lantern_Cord", cord_b, cord_a, 0.007, 0.007, MATS["tent_rope"], seed=261, sides=5, segs=3, bend=0.01, rough=0.02)

    log("tent built at world (%.2f, %.2f, %.2f)" % (TENT_POS.x, TENT_POS.y, tz))


# ============================================================================
#  Hills + sky (stars, crescent moon)
# ============================================================================
def build_hills():
    rng = random.Random(311)
    # (name, y_rows, height_fn, material)
    layers = [
        ("Hill_Far", [(46.0, -0.18), (60.0, 0.55), (72.0, 1.0), (86.0, 0.86), (104.0, 0.62)],
         lambda x: 4.2 + 1.25 * math.sin(x * 0.17 + 1.2) + 0.62 * math.sin(x * 0.44 + 0.4) + 0.34 * math.sin(x * 0.95 + 2.0), "hill_far"),
        ("Hill_Near", [(40.0, -0.16), (50.0, 0.72), (58.0, 1.0), (68.0, 0.9), (82.0, 0.66)],
         lambda x: 2.6 + 0.95 * math.sin(x * 0.24 + 2.2) + 0.55 * math.sin(x * 0.60 + 0.9) + 0.26 * math.sin(x * 1.35 + 0.2), "hill_near"),
    ]
    for name, rows, hfn, matkey in layers:
        xs = [-34.0 + 68.0 * i / 96 for i in range(97)]
        verts = []
        for (yy, hf) in rows:
            for x in xs:
                z = 0.02 + hfn(x) * hf + 0.10 * math.sin(x * 2.3 + yy * 0.1)
                verts.append((x, yy, z))
        faces = []
        nx = len(xs)
        for j in range(len(rows) - 1):
            for i in range(nx - 1):
                a = j * nx + i
                faces.append((a, a + 1, a + nx + 1, a + nx))
        mesh_object(name, verts, faces, mat=MATS[matkey], smooth=True)
    log("hills built")


MOON_AZ = math.radians(21.0)
MOON_EL = math.radians(15.8)
MOON_R = 90.0
MOON_WORLD = CAM_POS + Vector((math.sin(MOON_AZ) * math.cos(MOON_EL), math.cos(MOON_AZ) * math.cos(MOON_EL), math.sin(MOON_EL))) * MOON_R


def _disc_mesh(name, radius, mat, segs=48):
    verts = [(0.0, 0.0, 0.0)]
    for i in range(segs):
        a = TAU * i / segs
        verts.append((math.cos(a) * radius, math.sin(a) * radius, 0.0))
    faces = [(0, 1 + i, 1 + (i + 1) % segs) for i in range(segs)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    root_col().objects.link(ob)
    me.materials.append(mat)
    ob.visible_shadow = False
    ob.visible_diffuse = False
    ob.visible_glossy = False
    return ob


def build_sky():
    global STARS
    rng = random.Random(4242)
    # --- moon: bright disc + dark offset disc in front of it = crescent
    moon_dir = (MOON_WORLD - CAM_POS).normalized()
    q = (-moon_dir).to_track_quat("Z", "Y")
    r_moon = MOON_R * math.tan(math.radians(0.72))  # ~1.13 m -> ~23 px diameter at 900
    bright = _disc_mesh("Moon_Disc", r_moon, MATS["moon"])
    bright.location = MOON_WORLD
    bright.rotation_euler = q.to_euler()
    # occluder: smaller disc towards camera, offset upper-right in screen space
    up = (q @ Vector((0, 1, 0)))
    right = (q @ Vector((1, 0, 0)))
    occl_pos = MOON_WORLD + right * (0.47 * r_moon) + up * (0.40 * r_moon) - moon_dir * 0.6
    dark = _disc_mesh("Moon_Occluder", r_moon * 1.02, MATS["moon_dark"])
    dark.location = occl_pos
    dark.rotation_euler = q.to_euler()

    # --- stars: tiny emissive icospheres on a dome around the camera
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)
    sme = bpy.data.meshes.new("StarMesh")
    bm.to_mesh(sme)
    bm.free()
    for p in sme.polygons:
        p.use_smooth = True
    sme.materials.append(MATS["star"])
    STARS = []
    n = 112
    tint_palette = [(1.0, 0.94, 0.84), (0.86, 0.93, 1.0), (1.0, 1.0, 1.0), (0.80, 0.90, 1.0), (1.0, 0.88, 0.72)]
    moon_dir_v = (MOON_WORLD - CAM_POS).normalized()
    for i in range(n):
        az = math.radians(rng.uniform(-36.0, 42.0))
        el = math.radians(4.5 + 22.5 * (rng.random() ** 1.2))
        # sparser close to the horizon; the upper sky holds most of the stars
        if rng.random() > (0.18 + 0.82 * min(1.0, (el - math.radians(4.5)) / math.radians(12.0))):
            continue
        R = rng.uniform(150.0, 200.0)
        dirv = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
        P = CAM_POS + dirv * R
        # keep the moon area clean
        if dirv.dot(moon_dir_v) > math.cos(math.radians(4.5)):
            continue
        t = rng.random()
        if t < 0.82:
            rad = rng.uniform(0.072, 0.135)
            base = rng.uniform(0.16, 0.48)
        elif t < 0.97:
            rad = rng.uniform(0.135, 0.195)
            base = rng.uniform(0.44, 0.68)
        else:
            rad = rng.uniform(0.195, 0.27)
            base = rng.uniform(0.70, 0.90)
        ob = bpy.data.objects.new("Star_%03d" % i, sme)
        root_col().objects.link(ob)
        ob.location = P
        ob.scale = (rad, rad, rad)
        ob.visible_shadow = False
        tint = rng.choice(tint_palette)
        tw_f = rng.choice([1, 2, 2, 3, 3, 4, 5])
        tw_ph = rng.uniform(0, 1)
        tw = rng.choice([0.04, 0.06, 0.08, 0.10, 0.30, 0.36, 0.42])
        STARS.append((ob, {"tint": tint, "base": base, "f": tw_f, "ph": tw_ph, "tw": tw}))
        ob.color = (tint[0] * base, tint[1] * base, tint[2] * base, 1.0)
    log("sky built: %d stars, moon at screen %s" % (len(STARS), proj(MOON_WORLD)))


# ============================================================================
#  Pine forest
# ============================================================================
def _add_blade(verts, faces, base, direction, length, width, rng, droop=0.3, twist=0.0):
    d = Vector(direction).normalized()
    up = Vector((0.0, 0.0, 1.0))
    side = d.cross(up)
    if side.length < 1e-4:
        side = Vector((1.0, 0.0, 0.0))
    side.normalize()
    if twist != 0.0:
        side = Matrix.Rotation(twist, 3, d) @ side
    p0 = base
    p1 = base + d * (0.42 * length) + Vector((0.0, 0.0, -droop * length * 0.16))
    p2 = base + d * (0.78 * length) + Vector((0.0, 0.0, -droop * length * 0.48))
    p3 = base + d * length + Vector((0.0, 0.0, -droop * length * 0.95))
    w0 = width * 0.50
    w1 = width * 0.98
    w2 = width * 0.72
    i0 = len(verts)
    verts.append(tuple(p0 - side * w0))
    verts.append(tuple(p0 + side * w0))
    verts.append(tuple(p1 - side * w1))
    verts.append(tuple(p1 + side * w1))
    verts.append(tuple(p2 - side * w2))
    verts.append(tuple(p2 + side * w2))
    verts.append(tuple(p3))
    faces.append((i0, i0 + 1, i0 + 3, i0 + 2))
    faces.append((i0 + 2, i0 + 3, i0 + 5, i0 + 4))
    faces.append((i0 + 4, i0 + 5, i0 + 6))


def _add_spray(verts, faces, base, az, length, rng, nb=9, spread=1.85, elev=-0.06,
               blade_w=0.062, droop=0.30, up_bias=0.0):
    """A fan of drooping needle-blades radiating around azimuth `az`."""
    for k in range(nb):
        f = -1.0 + 2.0 * k / max(1, nb - 1)
        ang = az + f * spread * 0.5 * rng.uniform(0.78, 1.12) + rng.uniform(-0.09, 0.09)
        el = elev + up_bias + rng.uniform(-0.20, 0.26) - 0.10 * abs(f)
        el = max(-0.62, min(1.15, el))
        d = Vector((math.cos(ang) * math.cos(el), math.sin(ang) * math.cos(el), math.sin(el)))
        ll = length * rng.uniform(0.66, 1.08) * (0.78 + 0.22 * (1.0 - abs(f)))
        ww = blade_w * rng.uniform(0.82, 1.25)
        b0 = base + d * rng.uniform(-0.10, 0.18) * length
        _add_blade(verts, faces, b0, d, ll, ww, rng, droop=droop * rng.uniform(0.7, 1.35), twist=rng.uniform(-0.55, 0.55))


def _add_bough(verts, faces, origin, az, L, elev, droop, rng, density=1.0, blade_w=0.062, tip_up=0.0):
    # side sub-boughs give the bough a feathery, branching structure
    sub_specs = [(0.38, -1), (0.64, 1)]
    for (tt, sgn) in sub_specs:
        if rng.random() < 0.78:
            p = origin + Vector((math.cos(az) * L * tt, math.sin(az) * L * tt,
                                 elev * L * tt - droop * L * tt ** 1.7))
            a2 = az + sgn * rng.uniform(0.50, 0.95)
            L2 = L * rng.uniform(0.36, 0.58)
            e2 = elev + rng.uniform(-0.05, 0.12)
            for t2 in (0.55, 1.0):
                p2 = p + Vector((math.cos(a2) * L2 * t2, math.sin(a2) * L2 * t2,
                                 e2 * L2 * t2 - droop * 0.9 * L2 * t2 ** 1.7))
                nb = max(4, int(round(6 * density)))
                _add_spray(verts, faces, p2, a2, min(0.66, 0.30 + 0.20 * L2) * rng.uniform(0.9, 1.15), rng,
                           nb=nb, spread=1.75, elev=e2 + 0.05, blade_w=blade_w * 0.92, droop=0.34)
    for tt in (0.44, 0.72, 0.93, 1.0):
        p = origin + Vector((math.cos(az) * L * tt, math.sin(az) * L * tt,
                             elev * L * tt - droop * L * tt ** 1.7))
        nb = max(5, int(round(9 * density)))
        sl = min(0.68, 0.29 + 0.21 * L) * rng.uniform(0.88, 1.15) * (0.76 + 0.30 * tt)
        _add_spray(verts, faces, p, az, sl, rng, nb=nb, spread=1.95, elev=elev + tip_up * tt + 0.04,
                   blade_w=blade_w, droop=0.30 + 0.14 * (1 - tt))


def _spruce_boughs(H, rng, density, start_frac=None):
    out = []
    n_tiers = max(5, int(round(H * 0.98 * (0.86 + 0.28 * rng.random()) * (0.68 + 0.32 * density))))
    start = H * (start_frac if start_frac is not None else rng.uniform(0.10, 0.17))
    top = H * 0.972
    for i in range(n_tiers):
        f = i / (n_tiers - 1)
        z = start + (top - start) * (f ** 0.93)
        prof = (1.0 - f) ** 0.80
        Lmax = H * (0.225 + 0.035 * rng.random()) * prof * rng.uniform(0.84, 1.08) + 0.22
        nb = max(4, int(round((5.4 + 1.9 * prof) * (0.55 + 0.45 * density))))
        az0 = rng.uniform(0, TAU)
        for j in range(nb):
            if rng.random() < 0.07:
                continue
            az = az0 + j * TAU / nb + rng.uniform(-0.26, 0.26)
            L = Lmax * rng.uniform(0.74, 1.07)
            elev = rng.uniform(-0.07, 0.10) + 0.16 * f
            droop = rng.uniform(0.20, 0.44) * (0.82 + 0.25 * (1 - f))
            out.append((z, az, L, elev, droop))
    return out


def _pine_boughs(H, rng, density):
    """Scots-pine style: bare lower trunk, irregular rounded crown."""
    out = []
    n_tiers = max(4, int(round(H * 0.52 * (0.8 + 0.4 * rng.random()) * (0.7 + 0.3 * density))))
    start = H * rng.uniform(0.50, 0.60)
    top = H * 0.965
    for i in range(n_tiers):
        f = i / (n_tiers - 1)
        z = start + (top - start) * (f ** 0.9)
        prof = (math.sin(PI * (0.16 + 0.80 * f))) ** 0.72
        Lmax = H * (0.30 + 0.05 * rng.random()) * prof * rng.uniform(0.8, 1.15)
        nb = max(3, int(round(4.2 * (0.6 + 0.4 * prof) * (0.6 + 0.4 * density))))
        az0 = rng.uniform(0, TAU)
        for j in range(nb):
            az = az0 + j * TAU / nb + rng.uniform(-0.45, 0.45)
            L = Lmax * rng.uniform(0.7, 1.12)
            elev = rng.uniform(0.02, 0.22) + 0.10 * f
            droop = rng.uniform(0.14, 0.34)
            out.append((z, az, L, elev, droop))
    return out


def _trunk_local(H, r0, rng, leanx, leany, segs=10, sides=8):
    verts = []
    faces = []
    sd = Vector((rng.uniform(0, 10), rng.uniform(0, 10), rng.uniform(0, 10)))
    for i in range(segs + 1):
        t = i / segs
        z = t * H * 0.975
        cx = leanx * H * t ** 1.8
        cy = leany * H * t ** 1.8
        rr = (r0 * (1.0 - 0.93 * t) ** 0.95 + 0.010)
        rr *= 1.0 + 0.50 * math.exp(-t * 17.0)
        for k in range(sides):
            a = TAU * k / sides
            rn = rr * (1.0 + 0.10 * mnoise.noise(Vector((math.cos(a) * 2.0, t * 7.0, math.sin(a) * 2.0)) + sd))
            verts.append((cx + math.cos(a) * rn, cy + math.sin(a) * rn, z))
    for i in range(segs):
        for k in range(sides):
            a = i * sides + k
            b = i * sides + (k + 1) % sides
            c = (i + 1) * sides + (k + 1) % sides
            d = (i + 1) * sides + k
            faces.append((a, b, c, d))
    return verts, faces


def build_pine(name, x, y, H, style, seed, layer, density=1.0, leanx=None, leany=None, tip_up=0.0):
    rng = random.Random(seed + 1000)
    zg = terrain_z(x, y)
    if leanx is None:
        leanx = rng.uniform(-0.035, 0.035)
    if leany is None:
        leany = rng.uniform(-0.035, 0.035)
    colspec = {
        "fg": ((0.52, 0.52, 0.52, 1.0), "fg"),
        "near": ((0.88, 0.90, 0.88, 1.0), "near"),
        "mid": ((0.86, 0.92, 0.95, 1.0), "mid"),
        "far": ((0.95, 1.0, 1.05, 1.0), "far"),
    }[layer]
    obj_col, matkey = colspec
    # per-tree brightness / hue jitter
    b = rng.uniform(0.74, 1.12)
    obj_col = (obj_col[0] * b, obj_col[1] * b, obj_col[2] * b, 1.0)

    # --- trunk
    r0 = max(0.045, H * rng.uniform(0.013, 0.020) + 0.03)
    tsegs = 12 if layer in ("fg", "near") else (7 if layer == "mid" else 4)
    tsides = 10 if layer in ("fg", "near") else (7 if layer == "mid" else 6)
    tv, tf = _trunk_local(H, r0, rng, leanx, leany, segs=tsegs, sides=tsides)
    trunk = mesh_object("Pine_%s_Trunk" % name, tv, tf, mat=MATS["trunk_" + matkey], smooth=True, color=obj_col)
    trunk.location = (x, y, zg)

    # --- foliage
    if style == "pine":
        boughs = _pine_boughs(H, rng, density)
    else:
        boughs = _spruce_boughs(H, rng, density)
    blade_w = {"fg": 0.074, "near": 0.064, "mid": 0.074, "far": 0.088}[layer]
    verts = []
    faces = []
    for (z, az, L, elev, droop) in boughs:
        cx = leanx * H * (z / H) ** 1.8
        cy = leany * H * (z / H) ** 1.8
        origin = Vector((cx + math.cos(az) * r0 * 0.5, cy + math.sin(az) * r0 * 0.5, z))
        _add_bough(verts, faces, origin, az, L, elev, droop, rng, density=min(1.0, density + 0.12), blade_w=blade_w, tip_up=tip_up)
    # apex sprays
    topz = H * 0.955
    for k in range(7):
        az = k * TAU / 7 + rng.uniform(-0.3, 0.3)
        org = Vector((leanx * H + rng.uniform(-0.08, 0.08), leany * H + rng.uniform(-0.08, 0.08), topz - rng.uniform(0.0, 0.35)))
        _add_spray(verts, faces, org, az, 0.34 + 0.20 * rng.random(), rng, nb=6, spread=1.6,
                   elev=0.85 + rng.uniform(-0.2, 0.25), blade_w=blade_w * 0.9, droop=0.22)
    _add_spray(verts, faces, Vector((leanx * H, leany * H, H * 0.975)), 0.0, 0.46, rng, nb=5, spread=1.2,
               elev=1.18, blade_w=blade_w * 0.85, droop=0.15)
    ob = mesh_object("Pine_%s_Needles" % name, verts, faces, mat=MATS["needles_" + matkey], smooth=False, color=obj_col)
    ob.location = (x, y, zg)
    return ob


def build_forest():
    # (name, x, y, H, style, layer, density, seed, tip_up)
    trees = [
        # --- foreground framing boughs, dark and close
        ("FG_L", -5.10, 2.85, 13.5, "spruce", "fg", 0.92, 1, 0.10),
        ("FG_R", 6.75, 4.00, 12.5, "spruce", "fg", 0.92, 2, 0.08),
        ("FG_L2", -6.20, 5.20, 11.5, "spruce", "fg", 0.85, 3, 0.05),
        ("FG_R2", 7.20, 5.00, 10.8, "spruce", "fg", 0.85, 4, 0.05),
        # --- near / midground trees around the clearing
        ("M_L1", -3.20, 6.20, 10.5, "spruce", "near", 1.0, 11, 0.10),
        ("M_L2", -1.80, 9.80, 8.8, "spruce", "near", 1.0, 12, 0.10),
        ("M_L3", -4.90, 8.80, 12.5, "spruce", "near", 0.96, 13, 0.08),
        ("M_L4", -6.90, 11.00, 13.0, "spruce", "mid", 0.85, 14, 0.06),
        ("M_L5", -3.40, 15.50, 11.2, "spruce", "mid", 0.85, 15, 0.06),
        ("M_L6", -5.40, 14.00, 12.0, "spruce", "mid", 0.85, 16, 0.06),
        ("M_L7", -1.70, 19.50, 7.2, "spruce", "mid", 0.75, 17, 0.04),
        ("M_R1", 7.90, 7.20, 11.0, "spruce", "near", 0.98, 21, 0.08),
        ("M_R2", 9.20, 13.20, 10.0, "spruce", "mid", 0.82, 22, 0.05),
        ("M_R3", 11.40, 20.50, 12.5, "spruce", "mid", 0.80, 23, 0.05),
        ("M_R4", 12.00, 18.00, 13.0, "spruce", "mid", 0.80, 24, 0.05),
        ("M_R5", 8.60, 9.00, 9.5, "spruce", "near", 0.92, 25, 0.06),
        ("M_C1", 2.95, 15.60, 6.6, "spruce", "mid", 0.82, 31, 0.04),
        ("M_C2", 4.55, 6.40, 3.9, "spruce", "near", 0.95, 32, 0.08),
        ("M_C3", -1.36, 3.30, 2.5, "spruce", "near", 0.92, 33, 0.08),
        # --- far treeline / side masses (bluish, hazy)
        ("F_L1", -8.60, 17.00, 13.0, "spruce", "far", 0.55, 41, 0.03),
        ("F_L2", -10.60, 21.00, 14.0, "spruce", "far", 0.55, 42, 0.03),
        ("F_L3", -7.00, 31.00, 12.5, "spruce", "far", 0.55, 43, 0.03),
        ("F_L4", -9.50, 27.00, 13.5, "spruce", "far", 0.55, 44, 0.03),
        ("F_L5", -11.50, 33.00, 13.0, "spruce", "far", 0.52, 45, 0.02),
        ("F_L6", -3.50, 40.00, 8.8, "spruce", "far", 0.55, 46, 0.02),
        ("F_L7", -5.80, 42.00, 10.5, "spruce", "far", 0.52, 47, 0.02),
        ("F_C1", -1.50, 43.50, 7.6, "spruce", "far", 0.50, 48, 0.02),
        ("F_C2", 0.40, 43.50, 7.8, "spruce", "far", 0.50, 49, 0.02),
        ("F_C3", 2.40, 41.00, 8.4, "spruce", "far", 0.50, 50, 0.02),
        ("F_C4", 4.30, 44.00, 7.9, "spruce", "far", 0.50, 51, 0.02),
        ("F_C5", 5.20, 40.00, 8.6, "spruce", "far", 0.50, 52, 0.02),
        ("F_R1", 7.50, 38.00, 10.8, "spruce", "far", 0.55, 53, 0.02),
        ("F_R2", 9.80, 42.00, 12.5, "spruce", "far", 0.55, 54, 0.02),
        ("F_R3", 17.00, 35.00, 12.0, "spruce", "far", 0.55, 55, 0.02),
        ("F_R4", 15.80, 31.00, 13.0, "spruce", "far", 0.55, 56, 0.03),
        ("F_R5", 14.60, 26.50, 13.0, "spruce", "far", 0.55, 57, 0.03),
        ("F_R6", 10.20, 31.00, 10.0, "spruce", "far", 0.55, 58, 0.02),
        ("F_R7", 17.50, 24.00, 13.0, "spruce", "far", 0.55, 59, 0.03),
        # a couple of scots pines for species variety
        ("P_L1", -6.40, 9.40, 11.0, "pine", "mid", 0.85, 61, 0.05),
        ("P_R1", 9.40, 22.00, 12.5, "pine", "mid", 0.78, 62, 0.04),
    ]
    for (name, x, y, H, style, layer, density, seed, tip_up) in trees:
        build_pine(name, x, y, H, style, seed, layer, density=density, tip_up=tip_up)
    log("forest built: %d trees" % len(trees))


# ============================================================================
#  Ground cover: grass, seed stalks, seat log + mug
# ============================================================================
def _grass_blade(verts, faces, base, az, length, lean, width, rng):
    d = Vector((math.cos(az), math.sin(az), 0.0))
    side = Vector((-math.sin(az), math.cos(az), 0.0))
    nseg = 4
    pts = []
    for k in range(nseg + 1):
        t = k / nseg
        h = length * (t - 0.18 * (lean ** 1.6) * t ** 2.2)
        off = lean * length * (t ** 1.9) + 0.05 * length * math.sin(t * 4.0 + rng.uniform(0, 6)) * t
        pts.append(Vector((base.x + d.x * off, base.y + d.y * off, base.z + length * t * (0.95 - 0.12 * lean * t))))
    i0 = len(verts)
    for k in range(nseg + 1):
        t = k / nseg
        ww = width * (1.0 - t) ** 0.72
        ww = max(0.0012, ww)
        verts.append(tuple(pts[k] - side * ww))
        verts.append(tuple(pts[k] + side * ww))
    for k in range(nseg):
        a = i0 + k * 2
        faces.append((a, a + 1, a + 3, a + 2))
    # tip
    verts.append(tuple(pts[-1] + Vector((0, 0, 0.025 * length))))
    tip = len(verts) - 1
    faces.append((i0 + nseg * 2, i0 + nseg * 2 + 1, tip))


def _sweep_tube(verts, faces, pts, radius, sides=6):
    """Simple tube along a polyline (for mug handle)."""
    base = len(verts)
    for i, p in enumerate(pts):
        if i == 0:
            t = (pts[1] - pts[0]).normalized()
        elif i == len(pts) - 1:
            t = (pts[-1] - pts[-2]).normalized()
        else:
            t = (pts[i + 1] - pts[i - 1]).normalized()
        a = Vector((0, 0, 1)) if abs(t.z) < 0.9 else Vector((1, 0, 0))
        u = t.cross(a).normalized()
        v = t.cross(u).normalized()
        for k in range(sides):
            ang = TAU * k / sides
            verts.append(tuple(p + (u * math.cos(ang) + v * math.sin(ang)) * radius))
    for i in range(len(pts) - 1):
        for k in range(sides):
            a = base + i * sides + k
            b = base + i * sides + (k + 1) % sides
            c = base + (i + 1) * sides + (k + 1) % sides
            d = base + (i + 1) * sides + k
            faces.append((a, b, c, d))


def build_grass():
    rng = random.Random(5151)
    verts = []
    faces = []
    # scatter tufts, avoiding fire bed and tent footprint
    nt = 560
    for i in range(nt):
        if i < 34:
            # tall tufts near foreground edges
            x = rng.choice([-1, 1]) * rng.uniform(1.2, 3.2) + rng.uniform(-0.3, 0.3)
            y = rng.uniform(-2.9, -1.3)
            hgt = rng.uniform(0.34, 0.62)
            nb = rng.randint(6, 10)
        else:
            x = rng.uniform(-7.2, 8.2)
            y = rng.uniform(-3.4, 11.5)
            r = math.hypot(x, y)
            if r < 1.22:
                continue
            if math.hypot(x - TENT_POS.x, y - TENT_POS.y) < 1.55:
                continue
            # density falls off near the fire / far background
            if rng.random() > (0.45 + 0.55 * min(1.0, r / 4.0)):
                continue
            hgt = rng.uniform(0.12, 0.36) * (0.85 + 0.3 * rng.random())
            if y > 7.0:
                hgt *= 0.8
            nb = rng.randint(4, 8)
        gz = terrain_z(x, y)
        for k in range(nb):
            a = rng.uniform(0, TAU)
            off = rng.uniform(0.0, 0.09)
            bx = x + math.cos(a) * off
            by = y + math.sin(a) * off
            bz = terrain_z(bx, by) - 0.015
            _grass_blade(verts, faces, Vector((bx, by, bz)), rng.uniform(0, TAU), hgt * rng.uniform(0.62, 1.18),
                         rng.uniform(0.18, 0.68), rng.uniform(0.006, 0.013), rng)
    grass = mesh_object("Grass", verts, faces, mat=MATS["grass"], smooth=False, color=(0.9, 0.9, 0.88, 1))
    log("grass built: %d verts" % len(verts))

    # --- tall dry seed stalks (oat-grass wisps) in the bottom corners
    rng = random.Random(6262)
    stalk_verts = []
    stalk_faces = []
    seed_verts = []
    seed_faces = []
    clusters = [
        (-2.55, -1.35, 8, 0.62, 1.05), (-1.72, -2.25, 6, 0.55, 0.95), (-3.35, -0.85, 6, 0.50, 0.9),
        (-0.95, -2.85, 5, 0.45, 0.8),
        (1.85, -1.55, 7, 0.58, 1.0), (2.62, -2.45, 6, 0.52, 0.95), (3.30, -0.95, 5, 0.45, 0.85),
        (1.32, -2.95, 4, 0.42, 0.78),
    ]
    for (cx, cy, cnt, hmin, hmax) in clusters:
        for k in range(cnt):
            bx = cx + rng.uniform(-0.28, 0.28)
            by = cy + rng.uniform(-0.22, 0.22)
            gz = terrain_z(bx, by) - 0.02
            hh = rng.uniform(hmin, hmax)
            az = rng.uniform(0, TAU)
            lean = rng.uniform(0.10, 0.42)
            # stalk as a thin 3-sided tube: rebuild with blade-like strip (flat ribbon is fine at this scale)
            _grass_blade(stalk_verts, stalk_faces, Vector((bx, by, gz)), az, hh, lean, 0.0045, rng)
            # seed head: 5-8 small ovoids along the top fifth, following the lean
            d = Vector((math.cos(az), math.sin(az), 0.0))
            for s_i in range(rng.randint(5, 8)):
                tt = rng.uniform(0.74, 1.04)
                hx = bx + d.x * (lean * hh * (tt ** 1.9))
                hy = by + d.y * (lean * hh * (tt ** 1.9))
                hz = gz + hh * tt * (0.95 - 0.12 * lean * tt)
                r = rng.uniform(0.013, 0.024)
                # ovoid as 6-sided bipyramid-ish blob: reuse low-poly ellipsoid via ico? build tiny octahedron
                iv = len(seed_verts)
                ang_off = rng.uniform(0, TAU)
                # 6 verts: ±x-ish, ±y-ish, poles; elongated along stalk
                ex = Vector((d.x, d.y, 0.22)).normalized()
                ey = Vector((-d.y, d.x, 0.0))
                ez = Vector((-d.x * 0.2, -d.y * 0.2, 1.0)).normalized()
                hl = rng.uniform(0.028, 0.05)
                c = Vector((hx, hy, hz)) + ez * rng.uniform(-0.03, 0.03) + ey * rng.uniform(-0.012, 0.012)
                vs = [c + ez * hl, c - ez * hl, c + ey * r * 1.3, c - ey * r * 1.3, c + ex * r, c - ex * r]
                seed_verts += [tuple(v) for v in vs]
                seed_faces += [(iv, iv + 2, iv + 4), (iv, iv + 4, iv + 3), (iv, iv + 3, iv + 5), (iv, iv + 5, iv + 2),
                               (iv + 1, iv + 4, iv + 2), (iv + 1, iv + 3, iv + 4), (iv + 1, iv + 5, iv + 3), (iv + 1, iv + 2, iv + 5)]
    mesh_object("SeedStalks", stalk_verts, stalk_faces, mat=MATS["straw"], smooth=False, color=(0.82, 0.74, 0.58, 1))
    mesh_object("SeedHeads", seed_verts, seed_faces, mat=MATS["straw"], smooth=True, color=(0.92, 0.82, 0.62, 1))
    log("seed stalks built")


def build_props():
    rng = random.Random(707)
    # --- seat log (unburnt) left of the fire, catching the firelight
    p0 = Vector((-1.52, -0.56, terrain_z(-1.52, -0.56) + 0.145))
    p1 = Vector((-0.66, -0.96, terrain_z(-0.66, -0.96) + 0.160))
    make_log("Seat_Log", p0, p1, 0.158, 0.136, MATS["bark"], seed=301, sides=14, segs=18, bend=0.035, rough=0.13)
    # small chopping block / stump on the left edge
    p2 = Vector((-2.42, -0.38, terrain_z(-2.42, -0.38) + 0.115))
    p3 = Vector((-2.42, -0.38, terrain_z(-2.42, -0.38) + 0.36))
    make_log("Stump", p2, p3, 0.185, 0.155, MATS["bark"], seed=303, sides=14, segs=8, bend=0.02, rough=0.12)

    # --- enamel mug resting on the seat log
    top_t = 0.62
    mx = p0.x + (p1.x - p0.x) * top_t
    my = p0.y + (p1.y - p0.y) * top_t
    mz = (p0.z + (p1.z - p0.z) * top_t) + 0.135
    mug_base = Vector((mx + 0.02, my - 0.01, mz - 0.005))
    m, nt, out = new_mat("MAT_MugBody")
    b = principled(nt)
    b.inputs["Base Color"].default_value = (*srgb(192, 180, 156), 1.0)
    b.inputs["Roughness"].default_value = 0.28
    b.inputs["Specular IOR Level"].default_value = 0.55
    b.inputs["Coat Weight"].default_value = 0.35
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    # stack two materials on one mesh: body + coffee top
    # build mug as lathe: outer wall, rim, inner wall, coffee surface
    segs = 28
    r_out, r_in, hh, thick = 0.050, 0.043, 0.102, 0.004
    mv = []
    mf = []
    def ring(r, z, n=segs):
        return [(math.cos(TAU * k / n) * r, math.sin(TAU * k / n) * r, z) for k in range(n)]
    rings = [ring(r_out * 0.92, 0.0), ring(r_out, 0.012), ring(r_out, hh - 0.004), ring(r_out - thick * 0.5, hh + 0.002),
             ring(r_in + 0.002, hh + 0.001), ring(r_in, hh - 0.008), ring(r_in * 0.96, 0.016)]
    for rg in rings:
        mv += rg
    nrings = len(rings)
    for i in range(nrings - 1):
        for k in range(segs):
            a = i * segs + k
            bb = i * segs + (k + 1) % segs
            cc = (i + 1) * segs + (k + 1) % segs
            dd = (i + 1) * segs + k
            mf.append((a, bb, cc, dd))
    # bottom cap
    mf.append(tuple(reversed(range(segs))))
    # coffee surface at 76% height
    cz = hh * 0.76
    coffee_c = len(mv)
    mv.append((0.0, 0.0, cz))
    cr = ring(r_in * 0.995, cz)
    cbase = len(mv)
    mv += cr
    for k in range(segs):
        mf.append((coffee_c, cbase + k, cbase + (k + 1) % segs))
    # split faces: those touching coffee disk -> material slot 1 (coffee); rest body
    coffee_face_start = nrings * segs - segs  # not exact; mark faces from index `len(mf)-segs` on
    me = bpy.data.meshes.new("Mug")
    me.from_pydata(mv, [], mf)
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(MATS["enamel"])
    me.materials.append(MATS["coffee"])
    # coffee disk faces are the last `segs` faces
    for fi in range(len(me.polygons) - segs, len(me.polygons)):
        me.polygons[fi].material_index = 1
    mug = bpy.data.objects.new("Mug", me)
    root_col().objects.link(mug)
    mug.location = mug_base
    mug.rotation_euler = (0, 0, math.radians(38))
    # rim stripe: a slightly larger dark band around the top
    rv = []
    rf = []
    rr0, rr1 = r_out + 0.0018, r_out + 0.0022
    z0, z1 = hh - 0.018, hh - 0.005
    for k in range(segs):
        a = TAU * k / segs
        ca, sa = math.cos(a), math.sin(a)
        rv += [(ca * rr0, sa * rr0, z0), (ca * rr1, sa * rr1, z0), (ca * rr1, sa * rr1, z1), (ca * rr0, sa * rr0, z1)]
    for k in range(segs):
        a = k * 4
        b2 = ((k + 1) % segs) * 4
        rf += [(a, a + 1, b2 + 1, b2), (a + 1, a + 2, b2 + 2, b2 + 1), (a + 2, a + 3, b2 + 3, b2 + 2), (a + 3, a, b2, b2 + 3)]
    rim = mesh_object("Mug_Rim", rv, rf, mat=MATS["enamel_rim"], smooth=True)
    rim.location = mug_base
    rim.rotation_euler = (0, 0, math.radians(38))
    # handle: arc on the +X side (in mug local space)
    hv = []
    hf = []
    hpts = []
    for i in range(11):
        t = i / 10.0
        ang = -PI * 0.42 + t * PI * 0.84
        hpts.append(Vector((r_out + 0.006 + math.cos(ang) * 0.036, 0.0, hh * 0.58 + math.sin(ang) * 0.036)))
    _sweep_tube(hv, hf, hpts, 0.0072, sides=7)
    hnd = mesh_object("Mug_Handle", hv, hf, mat=MATS["enamel_rim"], smooth=True)
    hnd.location = mug_base
    hnd.rotation_euler = (0, 0, math.radians(38 + 70))

    # --- a few foreground rocks at the bottom corners (extra depth in the stage)
    rocks = [(-2.9, -2.5, 0.20), (-3.55, -1.9, 0.13), (3.05, -2.35, 0.17), (4.05, -1.7, 0.12),
             (-1.2, -3.15, 0.10), (1.05, -3.2, 0.09), (2.3, 3.6, 0.11), (-2.25, 2.1, 0.13)]
    for i, (x, y, s) in enumerate(rocks):
        gz = terrain_z(x, y)
        blob_mesh("FG_Rock_%d" % i, (x, y, gz + s * 0.52), (s * rng.uniform(1.05, 1.55), s * rng.uniform(0.85, 1.2), s * rng.uniform(0.55, 0.8)),
                  (rng.uniform(-0.2, 0.2), rng.uniform(-0.2, 0.2), rng.uniform(0, TAU)), MATS["rock"], seed=400 + i,
                  subdiv=2, rough=0.25, flat_bottom=0.55)
    log("props built")


# ============================================================================
#  Animation (everything is a periodic function of t in [0, 1) -> seamless loop)
# ============================================================================
LIGHT_BASE = {}
DUSK = False
_WORLD_BG = None


def update_time(t, dusk=False):
    global DUSK
    DUSK = dusk
    # --- shader animation multipliers
    fl = (1.0 + 0.055 * math.sin(TAU * (3 * t + 0.10)) + 0.038 * math.sin(TAU * (5 * t + 0.33))
          + 0.028 * math.sin(TAU * (7 * t + 0.71)) + 0.018 * math.sin(TAU * (11 * t + 0.19))
          + 0.012 * math.sin(TAU * (16 * t + 0.42)))
    DYN["DYN_Flame"].outputs[0].default_value = 4.2 * fl
    char = (1.0 + 0.17 * math.sin(TAU * (3 * t + 0.42)) + 0.10 * math.sin(TAU * (5 * t + 0.15))
            + 0.07 * math.sin(TAU * (9 * t + 0.63)))
    DYN["DYN_Char"].outputs[0].default_value = char * (0.055 if dusk else 1.0)
    emb = (1.0 + 0.15 * math.sin(TAU * (2 * t + 0.20)) + 0.09 * math.sin(TAU * (5 * t + 0.52))
           + 0.05 * math.sin(TAU * (9 * t + 0.33)))
    DYN["DYN_Ember"].outputs[0].default_value = emb * (0.24 if dusk else 1.0)
    DYN["DYN_Tent"].outputs[0].default_value = 1.0 + 0.035 * math.sin(TAU * (3 * t + 0.4)) + 0.02 * math.sin(TAU * (7 * t + 0.9))

    # --- flame mesh deformation
    for tg in FLAME_TONGUES:
        tg.update(t)

    # --- lights: every flicker term has an integer frequency => periodic over 8 s
    def fire_flick(ph, a=1.0):
        v = (1.0 + 0.080 * a * math.sin(TAU * (3 * t + 0.10 + ph))
             + 0.050 * a * math.sin(TAU * (5 * t + 0.35 + ph * 1.7))
             + 0.036 * a * math.sin(TAU * (8 * t + 0.70 + ph * 0.6))
             + 0.022 * a * math.sin(TAU * (13 * t + 0.20 + ph * 2.3))
             + 0.012 * a * math.sin(TAU * (19 * t + 0.55 + ph * 0.9)))
        return v

    if dusk:
        LIGHTS["Fire_Main"].data.energy = 0.0
        LIGHTS["Fire_Core"].data.energy = 2.2 * (1 + 0.2 * math.sin(TAU * (2 * t + 0.3)))
        LIGHTS["Fire_High"].data.energy = 0.0
        LIGHTS["Fire_FrontFill"].data.energy = 0.0
        LIGHTS["Fire_BackRim"].data.energy = 0.0
    else:
        LIGHTS["Fire_Main"].data.energy = LIGHT_BASE["Fire_Main"] * fire_flick(0.0, 1.0)
        LIGHTS["Fire_Core"].data.energy = LIGHT_BASE["Fire_Core"] * fire_flick(0.27, 1.25)
        LIGHTS["Fire_High"].data.energy = LIGHT_BASE["Fire_High"] * fire_flick(0.55, 0.8)
        LIGHTS["Fire_FrontFill"].data.energy = LIGHT_BASE["Fire_FrontFill"] * fire_flick(0.81, 0.9)
        LIGHTS["Fire_BackRim"].data.energy = LIGHT_BASE["Fire_BackRim"] * fire_flick(0.44, 0.9)

    tf = 1.0 + 0.035 * math.sin(TAU * (3 * t + 0.42)) + 0.02 * math.sin(TAU * (7 * t + 0.93))
    LIGHTS["Tent_Lantern"].data.energy = LIGHT_BASE["Tent_Lantern"] * tf
    LIGHTS["Tent_Inner"].data.energy = LIGHT_BASE["Tent_Inner"] * (1.0 + 0.04 * math.sin(TAU * (3 * t + 0.65)))
    LIGHTS["Tent_Spill"].data.energy = LIGHT_BASE["Tent_Spill"] * (1.0 + 0.04 * math.sin(TAU * (3 * t + 0.3)))
    moon_k = 1.25 if dusk else 1.0
    LIGHTS["Moon_Key"].data.energy = LIGHT_BASE["Moon_Key"] * moon_k
    LIGHTS["Moon_Fill"].data.energy = LIGHT_BASE["Moon_Fill"] * moon_k
    if _WORLD_BG is not None:
        _WORLD_BG.inputs["Strength"].default_value = 1.28 if dusk else 1.0

    # --- sparks: respawn loop; invisible at both ends of the cycle
    if dusk:
        for ob, d in SPARKS:
            ob.scale = (0.0, 0.0, 0.0)
    else:
        for ob, d in SPARKS:
            ph = (t * d["speed"] + d["off"]) % 1.0
            fade = math.sin(PI * ph) ** 1.25
            if fade < 0.02:
                ob.scale = (0.0, 0.0, 0.0)
                continue
            x = d["x0"] + d["windx"] * ph + d["wob"] * math.sin(TAU * (ph * d["wobf"] * 0.5) + d["ph"]) * (0.35 + 0.8 * ph)
            y = d["y0"] + d["windy"] * ph + d["wob"] * 0.6 * math.sin(TAU * (ph * d["wobf"] * 0.5) + d["ph2"])
            z = d["z0"] + d["rise"] * (ph ** 0.72) + 0.10 * math.sin(TAU * ph * 2.0 + d["ph"])
            flick = 0.72 + 0.28 * math.sin(TAU * (d["flickf"] * t + d["off"] * 3.7) + d["ph"])
            b = (fade ** 0.80) * flick
            warm = d["warm"]
            ob.location = (x, y, z)
            ob.color = (1.0 * b, (0.48 + 0.30 * warm) * b, (0.10 + 0.18 * warm) * b, 1.0)
            s = d["r"] * (0.55 + 0.65 * fade)
            ob.scale = (s, s, s)

    # --- fireflies: slow looping drift + breathing blink
    for ob, d in FIREFLIES:
        bx, by, bz = d["base"]
        x = bx + d["ax"] * math.sin(TAU * (d["kx"] * t + d["p1"])) + 0.32 * d["ax"] * math.sin(TAU * (2 * t + d["p4"]) + 0.7)
        y = by + d["ay"] * math.sin(TAU * (d["ky"] * t + d["p2"])) + 0.25 * d["ay"] * math.sin(TAU * (3 * t + d["p4"]) + 1.9)
        z = bz + d["az"] * math.sin(TAU * (d["kz"] * t + d["p3"])) + 0.10 * math.sin(TAU * (2 * t + d["p1"]))
        pulse = (0.5 + 0.5 * math.sin(TAU * (d["blinkf"] * t + d["p5"]))) ** 3
        breathe = 0.5 + 0.5 * math.sin(TAU * (t + d["p6"]))
        b = 0.10 + 0.86 * (0.84 * pulse + 0.16 * breathe)
        ob.location = (x, y, z)
        tr, tg, tb = d["tint"]
        ob.color = (tr * b, tg * b, tb * b, 1.0)
        s = d["r"] * (0.72 + 0.42 * b)
        ob.scale = (s, s, s)

    # --- star twinkle (only a minority of stars shimmer noticeably; the sky stays clean)
    for ob, d in STARS:
        amp = d.get("tw", 0.08)
        tw = 1.0 - amp + amp * math.sin(TAU * (d["f"] * t + d["ph"]))
        r, g, b = d["tint"]
        k = d["base"] * tw * (0.58 if dusk else 1.0)
        ob.color = (r * k, g * k, b * k, 1.0)


def set_fire_mode(dusk):
    for tg in FLAME_TONGUES:
        tg.obj.hide_render = bool(dusk)
    for ob, d in SPARKS:
        ob.hide_render = bool(dusk)
    SCENE.view_settings.exposure = 0.32 if dusk else 0.0


# ============================================================================
#  Meta / QA helpers
# ============================================================================
def proj(p):
    bpy.context.view_layer.update()
    v = world_to_camera_view(SCENE, CAMERA, Vector(p))
    return [round(float(v.x), 5), round(float(1.0 - v.y), 5)]


def write_meta(extra=None):
    tz = terrain_z(TENT_POS.x, TENT_POS.y)
    # tent bbox
    tent_pts = [tent_world((sx * TENT_HALF_W, sy * TENT_LEN / 2, zz)) for sx in (-1, 1) for sy in (-1, 1) for zz in (0.0, TENT_H)]
    tproj = [proj(p) for p in tent_pts]
    xs = [p[0] for p in tproj]
    ys = [p[1] for p in tproj]
    lantern = tent_world((0.2, -1.02, 1.12))
    fire_pts = [(0.0, -0.95, terrain_z(0, -0.95)), (-0.95, 0.0, terrain_z(-0.95, 0)), (0.95, 0.0, terrain_z(0.95, 0)),
                (0.0, 0.95, terrain_z(0, 0.95))]
    fproj = [proj(p) for p in fire_pts]
    fwd = (CAM_TARGET - CAM_POS)
    fwd_h = Vector((fwd.x, fwd.y, 0.0)).normalized()
    horizon_pt = CAM_POS + fwd_h * 100.0
    meta = {
        "width": OUT_W, "height": OUT_H, "fps": FPS, "frames": LOOP_FRAMES, "duration_s": LOOP_FRAMES / FPS,
        "poster_t": POSTER_T,
        "fire_base": proj((0.0, 0.0, 0.30)),
        "fire_center": proj((0.0, 0.0, 0.72)),
        "flame_tip": proj((0.0, -0.05, 1.86)),
        "flame_left": proj((-0.50, -0.1, 0.85)),
        "flame_right": proj((0.52, -0.1, 0.85)),
        "horizon_y": proj(horizon_pt)[1],
        "tent_bbox": [round(min(xs), 5), round(min(ys), 5), round(max(xs), 5), round(max(ys), 5)],
        "tent_apex": proj(tent_world((0.0, 0.0, TENT_H))),
        "lantern": proj(lantern),
        "moon": proj(MOON_WORLD),
        "moon_radius_px": round(OUT_W * math.tan(math.radians(0.72)) / (2 * math.tan(math.radians(27.2))), 2),
        "focus": proj(FOCUS_POINT),
        "fire_bbox": [round(min(p[0] for p in fproj), 5), round(min(p[1] for p in fproj), 5),
                      round(max(p[0] for p in fproj), 5), round(max(p[1] for p in fproj), 5)],
        "stars": len(STARS), "sparks": len(SPARKS), "fireflies": len(FIREFLIES),
        "flame_tongues": len(FLAME_TONGUES),
    }
    if extra:
        meta.update(extra)
    os.makedirs(WORK, exist_ok=True)
    with open(META_PATH, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    log("meta written:", json.dumps({k: meta[k] for k in ("fire_base", "flame_tip", "tent_bbox", "lantern", "moon", "horizon_y")}))
    return meta


def save_blend():
    txt = bpy.data.texts.new("README_Campfire")
    txt.write(
        "Pinewood Nights — procedural campfire scene\n"
        "==========================================\n"
        "Everything here (terrain, stones, logs, embers, 16 animated flame sheets,\n"
        "sparks, 39 layered pines, glowing tent, grass, stars, moon, fireflies) is\n"
        "built from scratch by tools/blender/build_campfire.py.\n\n"
        "The animation is procedurally driven (no keyframes): every moving part is a\n"
        "periodic function of t = frame/96, which is what makes the 8 s loop seamless.\n"
        "Open the file to inspect / light / re-frame the scene; to re-render the loop\n"
        "and stills run:\n"
        "  D:\\blender\\blender.exe -b --factory-startup --python tools/blender/build_campfire.py -- --mode all\n"
        "  <python with numpy+Pillow> tools/blender/postprocess_campfire.py\n\n"
        "Camera: 35 mm, f/2.2, focused on Focus_Fire. Fire base ~ (0.52, 0.88).\n"
        "Dusk (unlit) state = flames/sparks hidden, fire lights off, embers dimmed.\n"
    )
    SCENE["campfire_notes"] = "Procedural loop. Rebuild with tools/blender/build_campfire.py --mode all"
    SCENE.frame_set(1)
    set_fire_mode(False)
    update_time(0.0)
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)
    log("blend saved:", BLEND_PATH)


# ============================================================================
#  Rendering
# ============================================================================
def configure_res(w, h):
    SCENE.render.resolution_x = int(w)
    SCENE.render.resolution_y = int(h)
    SCENE.render.resolution_percentage = 100


def render_frame(path, t, dusk, samples):
    set_fire_mode(dusk)
    update_time(t, dusk)
    SCENE.frame_set(int(round(t * LOOP_FRAMES)) + 1)
    SCENE.eevee.taa_render_samples = int(samples)
    SCENE.render.filepath = path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    t0 = time.time()
    bpy.ops.render.render(write_still=True)
    log("rendered %s  (t=%.3f, dusk=%s, samples=%d, %.2fs)" % (os.path.basename(path), t, dusk, samples, time.time() - t0))


def parse_frame_list(spec):
    if not spec:
        return list(range(LOOP_FRAMES))
    out = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out


def parse_args():
    argv = sys.argv
    argv = argv[argv.index("--") + 1:] if "--" in argv else []
    ap = argparse.ArgumentParser(description="Build + render the Pinewood Nights campfire scene.")
    ap.add_argument("--mode", default="preview", choices=["preview", "build", "loop", "poster", "dusk", "all"])
    ap.add_argument("--samples", type=int, default=None, help="TAA samples for every stage (overrides loop/still defaults)")
    ap.add_argument("--loop-samples", type=int, default=44)
    ap.add_argument("--still-samples", type=int, default=96)
    ap.add_argument("--loop-scale", type=float, default=LOOP_SCALE)
    ap.add_argument("--still-scale", type=float, default=STILL_SCALE)
    ap.add_argument("--frames", default=None, help="loop frame subset, e.g. 0-95 or 0,24,48,72")
    ap.add_argument("--poster-t", type=float, default=POSTER_T)
    ap.add_argument("--preview-t", type=float, default=POSTER_T)
    ap.add_argument("--preview-res", default="900x600")
    ap.add_argument("--preview-dusk", action="store_true")
    ap.add_argument("--preview-both", action="store_true")
    ap.add_argument("--no-blend", action="store_true")
    ap.add_argument("--fstop", type=float, default=2.2)
    ap.add_argument("--dof", action="store_true")
    return ap.parse_args(argv)


def build_all():
    global _WORLD_BG
    build_materials()
    build_terrain()
    build_hills()
    build_fire_ring()
    build_logs_and_embers()
    build_flames()
    build_sparks()
    build_sky()
    build_forest()
    build_grass()
    build_lights()
    build_tent()
    build_props()
    build_fireflies()
    for name, ob in LIGHTS.items():
        LIGHT_BASE[name] = ob.data.energy
    # world background node for dusk strength switch
    w = SCENE.world
    for n in w.node_tree.nodes:
        if n.bl_idname == "ShaderNodeBackground":
            _WORLD_BG = n
            break
    log("build complete, lights:", {k: round(v, 1) for k, v in LIGHT_BASE.items()})


def main():
    args = parse_args()
    os.makedirs(FRAMES_DIR, exist_ok=True)
    os.makedirs(ASSETS_DIR, exist_ok=True)
    t_all = time.time()
    setup_scene(args)
    build_all()
    log("scene built in %.1fs" % (time.time() - t_all))
    # everything is visible & normal fire state for the .blend
    set_fire_mode(False)
    update_time(0.0)
    meta_extra = {}
    write_meta(meta_extra)

    if args.mode in ("build", "loop", "poster", "dusk", "all") and not args.no_blend:
        save_blend()

    if args.mode == "preview":
        w, h = [int(v) for v in args.preview_res.split("x")]
        configure_res(w, h)
        samples = args.samples or 24
        if args.preview_dusk:
            render_frame(os.path.join(WORK, "preview_dusk.png"), args.preview_t, True, samples)
        else:
            render_frame(os.path.join(WORK, "preview.png"), args.preview_t, False, samples)
            if args.preview_both:
                render_frame(os.path.join(WORK, "preview_dusk.png"), args.preview_t, True, samples)
                set_fire_mode(False)
    if args.mode in ("loop", "all"):
        configure_res(round(OUT_W * args.loop_scale), round(OUT_H * args.loop_scale))
        samples = args.samples or args.loop_samples
        frames = parse_frame_list(args.frames)
        log("rendering %d loop frames at %dx%d, %d samples" % (len(frames), SCENE.render.resolution_x, SCENE.render.resolution_y, samples))
        for idx in frames:
            t = (idx % LOOP_FRAMES) / LOOP_FRAMES
            render_frame(os.path.join(FRAMES_DIR, "raw_%04d.png" % idx), t, False, samples)
    if args.mode in ("poster", "all"):
        configure_res(round(OUT_W * args.still_scale), round(OUT_H * args.still_scale))
        samples = args.still_samples if args.samples is None else args.samples
        render_frame(os.path.join(WORK, "raw_poster.png"), args.poster_t, False, samples)
    if args.mode in ("dusk", "all"):
        configure_res(round(OUT_W * args.still_scale), round(OUT_H * args.still_scale))
        samples = args.still_samples if args.samples is None else args.samples
        render_frame(os.path.join(WORK, "raw_dusk.png"), args.poster_t, True, samples)
        set_fire_mode(False)
    log("ALL DONE in %.1fs" % (time.time() - t_all))


if __name__ == "__main__":
    main()
