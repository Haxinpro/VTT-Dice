# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Haxinpro
"""Builds the tavern-table decoration props with Blender / Cycles and exports each as a web-ready .glb with baked textures.

Props (scene/props/<name>.glb): candle, potion_red, potion_blue, potion_green, vial, coins (pile), coin (single), tankard, goblet.
Each prop stands on y = 0 with its origin at the centre of its base (1 unit = 2.2 cm), +Y up. The procedural colours are
baked (Cycles EMIT bake of every material's base colour) into one JPEG atlas per prop; metal / satin / matte
differences are carried by constant metalness and roughness on a few materials that share the atlas. Glass, liquids and flat colours (seals, ruby, foam)
stay plain materials named `glass` and `liquid_red|blue|green|amber`; the candle flame is a separate node named "flame"
(crossed soft cards, material `flame`, origin at the flame foot).

Run from the repo root (always cap the threads):
  blender -b -t 8 -P tools/props3d.py -- --all --out scene/props
  blender -b -t 8 -P tools/props3d.py -- --prop tankard --out scene/props [--tex 1024] [--device cpu]
  blender -b -t 8 -P tools/props3d.py -- --prop candle,goblet --out scene/props
  blender -b -t 8 -P tools/props3d.py -- --sheet scene/props --out target/scratch/props/sheet.png      (contact sheet of the exported .glb files)
  blender -b -t 8 -P tools/props3d.py -- --sheet scene/props --only tankard --out tankard.png           (one prop, three views)

The contract with the demo is docs/table-scene.md. Intermediate files (atlases as .jpg, flame picture) go to --scratch
(default target/scratch/props)."""
import argparse
import json
import math
import random
import struct
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

# Written into every exported .glb (asset.copyright, asset.extras), see stamp_glb. The models are assets (CC BY 4.0); this script stays GPL.
COPYRIGHT = "\u00a9 Haxinpro"
LICENCE = "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)"     # LICENSE-ASSETS.md
REPO_URL = "https://github.com/Haxinpro/VTT-Dice"


# --------------------------------------------------------------------------- scene helpers
def link(obj):
    bpy.context.scene.collection.objects.link(obj)
    return obj


def group(name, scale=(1, 1, 1)):
    """An empty that parents the parts of one prop and carries its scale."""
    e = bpy.data.objects.new(name, None)
    e.scale = scale
    return link(e)


def adopt(parent, *objs):
    for o in objs:
        o.parent = parent


def sharpen(bm, deg=30):
    """Hard edges where neighbouring faces differ by more than deg."""
    for e in bm.edges:
        if len(e.link_faces) == 2:
            a, b = e.link_faces
            if a.normal.dot(b.normal) < math.cos(math.radians(deg)):
                e.smooth = False


def mesh_obj(name, bm, mats=(), smooth=True):
    if smooth:
        for f in bm.faces:
            f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    return link(bpy.data.objects.new(name, me))


def lathe(name, prof, seg=32, sharp=(), mats=(), smooth=True, add_to=None):
    """Surface of revolution about Z. prof = [(r, z), ...] from the bottom centre up the outer wall and back inward.
    Indices in `sharp` become hard edge rings."""
    bm = add_to if add_to is not None else bmesh.new()
    rings = []
    for r, z in prof:
        if r < 1e-6:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / seg), r * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)])
    for k in range(len(rings) - 1):
        A, B = rings[k], rings[k + 1]
        if len(A) == 1 and len(B) == 1:
            continue
        for i in range(seg):
            j = (i + 1) % seg
            if len(A) == 1:
                bm.faces.new((A[0], B[j], B[i]))
            elif len(B) == 1:
                bm.faces.new((A[i], A[j], B[0]))
            else:
                bm.faces.new((A[i], A[j], B[j], B[i]))
    for k in sharp:
        R = rings[k]
        if len(R) > 1:
            for i in range(seg):
                e = bm.edges.get((R[i], R[(i + 1) % seg]))
                if e:
                    e.smooth = False
    if add_to is not None:
        return bm
    return mesh_obj(name, bm, mats, smooth)


def tube(name, pts, radius, seg=8, mats=(), bm=None, caps=True):
    """Round bar swept along a polyline; radius is a float or one value per point."""
    own = bm is None
    bm = bm if bm is not None else bmesh.new()
    P = [Vector(p) for p in pts]
    rad = radius if isinstance(radius, (list, tuple)) else [radius] * len(P)
    tang = [(P[min(i + 1, len(P) - 1)] - P[max(i - 1, 0)]).normalized() for i in range(len(P))]
    n0 = tang[0].orthogonal().normalized()
    rings = []
    for i, p in enumerate(P):
        t = tang[i]
        n0 = (n0 - t * n0.dot(t)).normalized()
        b0 = t.cross(n0)
        rings.append([bm.verts.new(p + (n0 * math.cos(2 * math.pi * k / seg) + b0 * math.sin(2 * math.pi * k / seg)) * rad[i]) for k in range(seg)])
    faces = []
    for i in range(len(P) - 1):
        for k in range(seg):
            m = (k + 1) % seg
            faces.append(bm.faces.new((rings[i][k], rings[i][m], rings[i + 1][m], rings[i + 1][k])))
    if caps:
        faces.append(bm.faces.new(rings[0][::-1]))
        faces.append(bm.faces.new(rings[-1]))
    bmesh.ops.recalc_face_normals(bm, faces=faces)
    return mesh_obj(name, bm, mats) if own else bm


class MB:
    """Mesh builder: shaped primitives with per-part materials in one bmesh."""

    def __init__(self):
        self.bm = bmesh.new()
        self.mats = []

    def mi(self, m):
        if m not in self.mats:
            self.mats.append(m)
        return self.mats.index(m)

    def _tag(self, verts, mat):
        i = self.mi(mat)
        for f in {f for v in verts for f in v.link_faces}:
            f.material_index = i

    def sphere(self, c, r, mat, u=14, v=9, rot=None):
        rx, ry, rz = (r, r, r) if isinstance(r, (int, float)) else r
        M = Matrix.Translation(c) @ (rot.to_4x4() if rot is not None else Matrix.Identity(4)) @ Matrix.Diagonal((rx, ry, rz, 1))
        self._tag(bmesh.ops.create_uvsphere(self.bm, u_segments=u, v_segments=v, radius=1.0, matrix=M)["verts"], mat)

    def cyl(self, a, b, r0, r1, mat, seg=12):
        a, b = Vector(a), Vector(b)
        d = b - a
        M = Matrix.Translation((a + b) / 2) @ Vector((0, 0, 1)).rotation_difference(d.normalized()).to_matrix().to_4x4()
        self._tag(bmesh.ops.create_cone(self.bm, cap_ends=True, cap_tris=False, segments=seg, radius1=r0, radius2=r1, depth=d.length, matrix=M)["verts"], mat)

    def box(self, c, size, mat, rot=None, bevel=0.0):
        M = Matrix.Translation(c) @ (rot.to_4x4() if rot is not None else Matrix.Identity(4)) @ Matrix.Diagonal((*size, 1))
        res = bmesh.ops.create_cube(self.bm, size=1.0, matrix=M)
        self._tag(res["verts"], mat)
        if bevel > 0:
            edges = {e for v in res["verts"] for e in v.link_edges}
            bmesh.ops.bevel(self.bm, geom=list(edges), offset=bevel, segments=2, affect="EDGES")

    def _append(self, bm2, mat, c=(0, 0, 0), rot=None):
        bmesh.ops.transform(bm2, matrix=Matrix.Translation(c) @ (rot.to_4x4() if rot is not None else Matrix.Identity(4)), verts=bm2.verts)
        me = bpy.data.meshes.new("t")
        bm2.to_mesh(me)
        bm2.free()
        before = len(self.bm.verts)
        self.bm.from_mesh(me)
        bpy.data.meshes.remove(me)
        self.bm.verts.ensure_lookup_table()
        self._tag(list(self.bm.verts)[before:], mat)

    def lathe(self, prof, c, mat, seg=20, sharp=(), rot=None):
        bm2 = bmesh.new()
        lathe("x", prof, seg=seg, sharp=sharp, add_to=bm2)
        self._append(bm2, mat, c, rot)

    def tube(self, pts, radius, mat, seg=8):
        bm2 = bmesh.new()
        tube("t", pts, radius, seg, bm=bm2)
        self._append(bm2, mat)

    def finish(self, name, hard=38):
        bm = self.bm
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bm.edges.ensure_lookup_table()
        sharpen(bm, hard)
        for f in bm.faces:
            f.smooth = True
        o = mesh_obj(name, bm, self.mats, smooth=False)
        return o


def polar(name, rows, seg=32, mats=(), smooth=True, sy=1.0, bm=None):
    """Surface through rows of f(theta) -> (r, z[, cx, cy]) from the bottom/outside to the top/inside.
    A row whose radius is ~0 collapses to one vertex (pole)."""
    own = bm is None
    bm = bm if bm is not None else bmesh.new()
    rings = []
    for f in rows:
        pts = [f(2 * math.pi * i / seg) for i in range(seg)]
        if all(p[0] < 1e-6 for p in pts):
            p = pts[0]
            rings.append([bm.verts.new((p[2] if len(p) > 2 else 0.0, (p[3] if len(p) > 3 else 0.0) * sy, p[1]))])
            continue
        ring = []
        for i, p in enumerate(pts):
            th = 2 * math.pi * i / seg
            cx = p[2] if len(p) > 2 else 0.0
            cy = p[3] if len(p) > 3 else 0.0
            ring.append(bm.verts.new((cx + p[0] * math.cos(th), cy + p[0] * math.sin(th) * sy, p[1])))
        rings.append(ring)
    for k in range(len(rings) - 1):
        A, B = rings[k], rings[k + 1]
        if len(A) == 1 and len(B) == 1:
            continue
        for i in range(seg):
            j = (i + 1) % seg
            if len(A) == 1:
                bm.faces.new((A[0], B[j], B[i]))
            elif len(B) == 1:
                bm.faces.new((A[i], A[j], B[0]))
            else:
                bm.faces.new((A[i], A[j], B[j], B[i]))
    return mesh_obj(name, bm, mats, smooth) if own else bm


def add_emblem(bm, pts, z0, z1, fan=True):
    """Relief on top: cap + side walls + base. fan=True needs a shape that is star-shaped about the origin (triangle fans);
    fan=False takes any simple CCW outline (n-gon cap and base; z1 < z0 builds a relief that points down)."""
    n = len(pts)
    if not fan:
        cap = [bm.verts.new((x, y, z1)) for x, y in pts]
        base = [bm.verts.new((x, y, z0)) for x, y in pts]
        fs = [bm.faces.new(cap), bm.faces.new(base[::-1])]
        for i in range(n):
            j = (i + 1) % n
            fs.append(bm.faces.new((base[i], base[j], cap[j], cap[i])))
        bmesh.ops.recalc_face_normals(bm, faces=fs)
        return
    c = bm.verts.new((0, 0, z1))
    cap = [bm.verts.new((x, y, z1)) for x, y in pts]
    base = [bm.verts.new((x, y, z0)) for x, y in pts]
    fs = []
    for i in range(n):
        j = (i + 1) % n
        fs.append(bm.faces.new((c, cap[i], cap[j])))
        fs.append(bm.faces.new((base[i], base[j], cap[j], cap[i])))
    cb = bm.verts.new((0, 0, z0))
    for i in range(n):
        j = (i + 1) % n
        fs.append(bm.faces.new((cb, base[j], base[i])))
    bmesh.ops.recalc_face_normals(bm, faces=fs)


def r_at(prof, z):
    """Radius of an (r, z) profile polyline at height z."""
    for (r0, z0), (r1, z1) in zip(prof, prof[1:]):
        if z1 > z0 and z0 <= z <= z1:
            return r0 + (r1 - r0) * (z - z0) / (z1 - z0)
    return prof[-1][0]


def strip(name, pts, widths, thicks, mats=(), nsec=12, p=3.0):
    """Flat-ish bar swept along a polyline in the XZ plane; superellipse section (width along Y, thickness in-plane)."""
    bm = bmesh.new()
    rings = []
    P = [Vector(q) for q in pts]
    for i, q in enumerate(P):
        t = (P[min(i + 1, len(P) - 1)] - P[max(i - 1, 0)]).normalized()
        n = Vector((t.z, 0, -t.x))
        ring = []
        for k in range(nsec):
            ph = 2 * math.pi * k / nsec
            c, s_ = math.cos(ph), math.sin(ph)
            c = math.copysign(abs(c) ** (2 / p), c)
            s_ = math.copysign(abs(s_) ** (2 / p), s_)
            ring.append(bm.verts.new(q + n * c * thicks[i] / 2 + Vector((0, 1, 0)) * s_ * widths[i] / 2))
        rings.append(ring)
    fs = []
    for i in range(len(P) - 1):
        for k in range(nsec):
            m = (k + 1) % nsec
            fs.append(bm.faces.new((rings[i][k], rings[i][m], rings[i + 1][m], rings[i + 1][k])))
    fs.append(bm.faces.new(rings[0][::-1]))
    fs.append(bm.faces.new(rings[-1]))
    bmesh.ops.recalc_face_normals(bm, faces=fs)
    return mesh_obj(name, bm, mats)


def helix(r, z0, z1, turns, n_per_turn=10, a0=0.0):
    n = int(turns * n_per_turn)
    return [(r * math.cos(a0 + 2 * math.pi * turns * i / n), r * math.sin(a0 + 2 * math.pi * turns * i / n), z0 + (z1 - z0) * i / n) for i in range(n + 1)]


def applied(obj):
    """Bakes the object's modifiers into its mesh."""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    obj.modifiers.clear()
    obj.data = me


# --------------------------------------------------------------------------- shader node helpers
def N(nt, kind, **props):
    n = nt.nodes.new(kind)
    for k, v in props.items():
        setattr(n, k, v)
    return n


def ramp(nt, stops):
    r = N(nt, "ShaderNodeValToRGB")
    cr = r.color_ramp
    while len(cr.elements) < len(stops):
        cr.elements.new(0.5)
    for el, (p, c) in zip(cr.elements, stops):
        el.position = p
        el.color = (*c[:3], 1.0)
    return r


def mth(nt, op, a=None, b=None, c=None):
    n = N(nt, "ShaderNodeMath", operation=op)
    for i, v in enumerate((a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def mulc(nt, a, b):
    n = N(nt, "ShaderNodeMix", data_type="RGBA", blend_type="MULTIPLY")
    n.inputs[0].default_value = 1.0
    nt.links.new(a, n.inputs[6])
    nt.links.new(b, n.inputs[7])
    return n.outputs[2]


def mixc(nt, fac, a, b):
    n = N(nt, "ShaderNodeMix", data_type="RGBA", blend_type="MIX")
    if isinstance(fac, (int, float)):
        n.inputs[0].default_value = fac
    else:
        nt.links.new(fac, n.inputs[0])
    for i, v in ((6, a), (7, b)):
        if isinstance(v, tuple):
            n.inputs[i].default_value = (*v[:3], 1.0)
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[2]


def noise(nt, vec, scale, detail=2.0, rough=0.5):
    n = N(nt, "ShaderNodeTexNoise", noise_dimensions="3D")
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    nt.links.new(vec, n.inputs["Vector"])
    return n.outputs["Fac"]


def mapping(nt, vec, scale=(1, 1, 1), rot=(0, 0, 0)):
    n = N(nt, "ShaderNodeMapping")
    n.inputs["Scale"].default_value = scale
    n.inputs["Rotation"].default_value = rot
    nt.links.new(vec, n.inputs["Vector"])
    return n.outputs["Vector"]


def mat_base(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = N(nt, "ShaderNodeOutputMaterial")
    bsdf = N(nt, "ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m, nt, bsdf


def bump_from(nt, bsdf, height, strength, dist):
    b = N(nt, "ShaderNodeBump")
    b.inputs["Strength"].default_value = strength
    b.inputs["Distance"].default_value = dist
    nt.links.new(height, b.inputs["Height"])
    nt.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])


def plain_material(name, color, rough=0.8, emit=None, emit_strength=0.0):
    m, nt, bsdf = mat_base(name)
    bsdf.inputs["Base Color"].default_value = (*color[:3], 1)
    bsdf.inputs["Roughness"].default_value = rough
    if emit is not None:
        bsdf.inputs["Emission Color"].default_value = (*emit[:3], 1)
        bsdf.inputs["Emission Strength"].default_value = emit_strength
    return m


def glass_material(name, color, rough=0.02, ior=1.45, emit=0.0, transmit=True):
    m, nt, bsdf = mat_base(name)
    bsdf.inputs["Base Color"].default_value = (*color[:3], 1)
    bsdf.inputs["Transmission Weight"].default_value = 1.0 if transmit else 0.0
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["IOR"].default_value = ior
    if emit:
        bsdf.inputs["Emission Color"].default_value = (*color[:3], 1)
        bsdf.inputs["Emission Strength"].default_value = emit
    return m


def metal_material(name, color, rough=0.32, bump=0.0, dark=0.7, grain=0.0, tarn_scale=3.0):
    """Metal with a slow tarnish (patches darker by `dark`) and optional fine grain."""
    m, nt, bsdf = mat_base(name)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = rough
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, tc.outputs["Object"], 40.0, 3.0, 0.6)
    if bump:
        bump_from(nt, bsdf, n, bump, 0.01)
    tarn = ramp(nt, [(0.35, (0.0,) * 3), (0.7, (1.0,) * 3)])
    nt.links.new(noise(nt, tc.outputs["Object"], tarn_scale, 3.0, 0.5), tarn.inputs["Fac"])
    col = mixc(nt, tarn.outputs["Color"], tuple(v * dark for v in color), color)
    if grain:
        gr = ramp(nt, [(0.3, (1.0 - grain,) * 3), (0.7, (1.0 + grain * 0.5,) * 3)])
        nt.links.new(noise(nt, tc.outputs["Object"], 55.0, 4.0, 0.6), gr.inputs["Fac"])
        col = mulc(nt, col, gr.outputs["Color"])
    nt.links.new(col, bsdf.inputs["Base Color"])
    return m


def wood_material(name, W, grain="x", staves=0):
    """Long straight fine grain along object x or z; with `staves` the grain tone changes per stave around z."""
    m, nt, bsdf = mat_base(name)
    tc = N(nt, "ShaderNodeTexCoord")
    sep = N(nt, "ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    vec = tc.outputs["Object"]
    if grain == "z":
        vec = mapping(nt, vec, rot=(0, math.radians(90), 0))
    fib1 = noise(nt, mapping(nt, vec, (0.035, 1.0, 1.0)), 14.0, 4.0, 0.55)
    fib2 = noise(nt, mapping(nt, vec, (0.02, 1.0, 1.0)), 70.0, 2.0, 0.5)
    tone = noise(nt, mapping(nt, vec, (0.08, 1.0, 1.0)), 0.9, 2.0, 0.5)
    bands = N(nt, "ShaderNodeTexWave", wave_type="BANDS", bands_direction="Y", wave_profile="SIN")
    bands.inputs["Scale"].default_value = 2.4
    bands.inputs["Distortion"].default_value = 0.35
    bands.inputs["Detail"].default_value = 0.0
    nt.links.new(mapping(nt, vec, (0.05, 1.0, 1.0)), bands.inputs["Vector"])
    t = mth(nt, "MULTIPLY", fib1, 0.45)
    t = mth(nt, "MULTIPLY_ADD", fib2, 0.25, t)
    t = mth(nt, "MULTIPLY_ADD", bands.outputs["Color"], 0.12, t)
    f = mth(nt, "MULTIPLY_ADD", tone, 0.18, t)
    hw = W["hw"]
    mid = tuple((d_ + l_) / 2 for d_, l_ in zip(W["dark"], W["light"]))
    rp = ramp(nt, [(0.5 - hw, W["dark"]), (0.5, mid), (0.5 + hw, W["light"])])
    nt.links.new(f, rp.inputs["Fac"])
    col = rp.outputs["Color"]
    pr = ramp(nt, [(0.55, (W["pore"],) * 3), (0.66, (1.0, 1.0, 1.0))])
    nt.links.new(noise(nt, mapping(nt, vec, (0.02, 1.0, 1.0)), 60.0, 1.0, 0.5), pr.inputs["Fac"])
    col = mulc(nt, col, pr.outputs["Color"])
    stave_h = None
    if staves:
        ang = mth(nt, "MULTIPLY", mth(nt, "ARCTAN2", sep.outputs["Y"], sep.outputs["X"]), staves / (2 * math.pi))
        fr = mth(nt, "FRACT", ang)
        dist = mth(nt, "MINIMUM", fr, mth(nt, "SUBTRACT", 1.0, fr))
        sm = ramp(nt, [(0.0, (0.15,) * 3), (0.03, (1.0,) * 3)])
        nt.links.new(dist, sm.inputs["Fac"])
        wns = N(nt, "ShaderNodeTexWhiteNoise", noise_dimensions="1D")
        nt.links.new(mth(nt, "FLOOR", ang), wns.inputs["W"])
        col = mulc(nt, col, sm.outputs["Color"])
        col = mulc(nt, col, mth(nt, "MULTIPLY_ADD", wns.outputs["Value"], 0.3, 0.85))
        stave_h = mth(nt, "MULTIPLY", sm.outputs["Color"], 0.04)
    ao = N(nt, "ShaderNodeAmbientOcclusion")
    ao.inputs["Distance"].default_value = 0.3
    gr = ramp(nt, [(0.0, (0.5, 0.5, 0.5)), (1.0, (1.0, 1.0, 1.0))])
    nt.links.new(ao.outputs["AO"], gr.inputs["Fac"])
    nt.links.new(mulc(nt, col, gr.outputs["Color"]), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = W["rough"]
    bump_from(nt, bsdf, mth(nt, "ADD", fib1, stave_h) if stave_h is not None else fib1, 0.07, 0.01)
    return m


# --------------------------------------------------------------------------- materials
def m_wax():
    m, nt, b = mat_base("wax")
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, tc.outputs["Object"], 18.0, 3.0, 0.5)
    rp = ramp(nt, [(0.3, (0.80, 0.66, 0.42)), (0.7, (0.90, 0.78, 0.54))])
    nt.links.new(n, rp.inputs["Fac"])
    # darker where the wax is thin near the dish, light and warm higher up
    sep = N(nt, "ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    vg = ramp(nt, [(0.1, (0.80, 0.74, 0.66)), (0.6, (1.0, 1.0, 1.0))])
    nt.links.new(sep.outputs["Z"], vg.inputs["Fac"])
    nt.links.new(mulc(nt, rp.outputs["Color"], vg.outputs["Color"]), b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.4
    return m


def m_cork():
    m, nt, b = mat_base("cork")
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, tc.outputs["Object"], 40.0, 4.0, 0.6)
    r = ramp(nt, [(0.3, (0.30, 0.18, 0.08)), (0.7, (0.52, 0.34, 0.17))])
    nt.links.new(n, r.inputs["Fac"])
    nt.links.new(r.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.9
    return m


def m_coin(name="coin", shade=1.0, rough=0.3):
    """Gold; per-coin tarnish comes from the `tint` vertex attribute (0..1), wear from object-space noise."""
    m, nt, b = mat_base(name)
    tc = N(nt, "ShaderNodeTexCoord")
    at = N(nt, "ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="tint")
    wear = noise(nt, tc.outputs["Object"], 14.0, 4.0, 0.6)
    tarn = mth(nt, "MULTIPLY_ADD", wear, 0.6, mth(nt, "MULTIPLY", at.outputs["Fac"], 0.85))
    rp = ramp(nt, [(p, tuple(v * shade for v in c)) for p, c in ((0.35, (0.98, 0.72, 0.24)), (0.75, (0.66, 0.43, 0.12)), (1.1, (0.34, 0.22, 0.07)))])
    nt.links.new(tarn, rp.inputs["Fac"])
    nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = rough
    return m


def m_parchment():
    m, nt, b = mat_base("parchment")
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, tc.outputs["Object"], 14.0, 4.0, 0.55)
    rp = ramp(nt, [(0.25, (0.55, 0.42, 0.24)), (0.7, (0.82, 0.70, 0.46))])
    nt.links.new(n, rp.inputs["Fac"])
    nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.85
    return m


def m_twine():
    m, nt, b = mat_base("twine")
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, mapping(nt, tc.outputs["Object"], (1, 1, 3.0)), 80.0, 2.0, 0.5)
    rp = ramp(nt, [(0.3, (0.38, 0.28, 0.15)), (0.7, (0.62, 0.50, 0.30))])
    nt.links.new(n, rp.inputs["Fac"])
    nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.95
    return m


class Mats(dict):
    """Materials made on first use, so a prop file only holds the materials it needs (clean names, no .001 copies)."""

    def __init__(self, factories):
        super().__init__()
        self.factories = factories

    def __missing__(self, key):
        self[key] = self.factories[key]()
        return self[key]


def prop_materials():
    P = plain_material
    f = {
        "brass": lambda: metal_material("brass", (0.95, 0.66, 0.28), rough=0.28, bump=0.08, dark=0.62),
        "wax": m_wax,
        "wick": lambda: P("wick", (0.015, 0.014, 0.014), 0.9),
        "ember_tip": lambda: P("ember_tip", (0.7, 0.18, 0.03), 0.8),
        "cork": m_cork,
        "glass": lambda: glass_material("glass", (0.90, 0.96, 0.94), 0.03, 1.5),
        "liq_red": lambda: P("liquid_red", (0.75, 0.025, 0.03), 0.12, emit=(0.75, 0.025, 0.03), emit_strength=0.45),
        "liq_blue": lambda: P("liquid_blue", (0.05, 0.22, 0.85), 0.12, emit=(0.05, 0.22, 0.85), emit_strength=0.45),
        "liq_green": lambda: P("liquid_green", (0.1, 0.7, 0.1), 0.12, emit=(0.1, 0.7, 0.1), emit_strength=0.4),
        "liq_gold": lambda: P("liquid_amber", (0.95, 0.6, 0.08), 0.12, emit=(0.95, 0.6, 0.08), emit_strength=0.45),
        "liq_ale": lambda: P("liquid_amber", (0.85, 0.42, 0.05), 0.1, emit=(0.85, 0.42, 0.05), emit_strength=0.2),
        "seal_red": lambda: P("seal_red", (0.28, 0.015, 0.02), 0.3),
        "seal_black": lambda: P("seal_black", (0.025, 0.025, 0.03), 0.3),
        "seal_green": lambda: P("seal_green", (0.03, 0.14, 0.05), 0.3),
        "twine": m_twine,
        "parchment": m_parchment,
        "coin": m_coin,
        "coin_field": lambda: m_coin("coin_field", 0.5, 0.45),         # darker recessed field makes the emblem read
        "wood_stave": lambda: wood_material("tankard_wood", dict(dark=(0.17, 0.085, 0.035), light=(0.46, 0.27, 0.11), hw=0.15, pore=0.55, rough=0.55), "z", staves=16),
        "wood_handle": lambda: wood_material("tankard_hdl", dict(dark=(0.14, 0.07, 0.03), light=(0.36, 0.2, 0.085), hw=0.15, pore=0.6, rough=0.5), "z"),
        "wood_dark": lambda: wood_material("tankard_lining", dict(dark=(0.10, 0.05, 0.02), light=(0.24, 0.13, 0.055), hw=0.15, pore=0.6, rough=0.5), "x"),
        "iron": lambda: metal_material("iron", (0.20, 0.20, 0.22), rough=0.45, bump=0.6, dark=0.6, grain=0.25),
        "iron_rivet": lambda: metal_material("iron_rivet", (0.28, 0.28, 0.30), rough=0.36, bump=0.2, dark=0.7),
        "foam": lambda: P("foam", (0.85, 0.78, 0.62), 0.85),
        "pewter": lambda: metal_material("pewter", (0.80, 0.80, 0.82), rough=0.26, bump=0.1, dark=0.7),
        # tankard lid: darker, hammered, tarnished pewter (the polished colour read too bright and flat)
        "pewter_lid": lambda: metal_material("pewter_lid", (0.56, 0.56, 0.54), rough=0.34, bump=0.3, dark=0.78, grain=0.22, tarn_scale=7.0),
        "ruby": lambda: P("ruby", (0.9, 0.02, 0.05), 0.08),
        "wine": lambda: P("liquid_red", (0.32, 0.01, 0.02), 0.08, emit=(0.32, 0.01, 0.02), emit_strength=0.2),
    }
    return Mats(f)


# Material class for the bake: (kind, roughness). kind: "plain" keeps the material as is; the rest share one atlas.
CLASSES = {
    "brass": ("metal", 0.3), "pewter": ("metal", 0.28), "pewter_lid": ("metal", 0.4), "iron": ("metal", 0.45), "iron_rivet": ("metal", 0.36),
    "coin": ("metal", 0.3), "coin_field": ("metal", 0.45), "wax": ("satin", 0.45), "wood_stave": ("satin", 0.55), "wood_handle": ("satin", 0.5), "wood_dark": ("satin", 0.5),
    "cork": ("matte", 0.9), "twine": ("matte", 0.95),
    "parchment": ("matte", 0.85),
}


def mat_class(mat):
    """(kind, roughness) of a prop material by its Blender name; None = stays a plain material."""
    n = mat.name.split(".")[0]
    if n == "glass" or n.startswith(("liquid_", "seal_")) or n in ("wick", "ember_tip", "ruby", "foam"):
        return None                                  # constant colours stay plain materials: thin slivers would smear in the atlas
    for key, cls in CLASSES.items():
        if mat is MATS.get(key):
            return cls
    return ("satin", 0.55)


MATS = {}


# --------------------------------------------------------------------------- candle
def _drop(th, ph, sc):
    return sc * (0.10 * (1 + math.sin(2 * th + ph[0])) + 0.07 * (1 + math.sin(3 * th + ph[1])) + 0.03 * (1 + math.sin(5 * th + ph[2])))


def candle(m, h=3.0):
    """Brass chamberstick (dish with rolled rim, socket collar, finger loop), dripping wax candle with bent wick.
    Returns (group, parts, flame foot (local), flame height)."""
    g = group("candle", (0.9,) * 3)
    brass = m["brass"]
    rnd = random.Random(21)
    ph = [rnd.uniform(0, 6.28) for _ in range(3)]
    dish = lathe("dish", [(0, 0), (0.70, 0), (0.78, 0.025), (1.0, 0.13), (1.12, 0.21), (1.15, 0.255), (1.11, 0.285), (1.03, 0.265), (0.97, 0.20), (0.82, 0.12),
                          (0.62, 0.105), (0.55, 0.15), (0.54, 0.235), (0.47, 0.245), (0.43, 0.20), (0.43, 0.10), (0, 0.10)], seg=32, sharp=(4, 5, 8, 9, 10, 12), mats=[brass])
    a, b = 0.45, 0.36
    loop = [(0.98 + a - a * math.cos(2 * math.pi * k / 24), 0, 0.2 + b + b * math.sin(2 * math.pi * k / 24)) for k in range(25)]
    ring = tube("loop", loop, 0.055, seg=8, mats=[brass], caps=False)
    mb0 = MB()
    mb0.box((1.0, 0, 0.2), (0.3, 0.2, 0.07), brass, bevel=0.015)
    thumb = mb0.finish("tab")
    z0 = 0.105
    sc = min(1.0, h / 1.9)
    R0 = 0.355

    def top_of(th):
        return z0 + h - _drop(th, ph, sc)

    zc = z0 + h - 0.38 * sc - 0.08
    rows = [lambda th: (0.0, z0), lambda th: (R0 * 0.93, z0)]
    for i in range(10):
        fr = i / 9
        rows.append(lambda th, fr=fr: (R0 * (1.0 + 0.03 * math.sin(5 * th + ph[0] + fr * 5) * (0.3 + fr) + (0.04 if fr < 0.08 else 0.0)), z0 + 0.02 + (top_of(th) - z0 - 0.02) * fr))
    rows.append(lambda th: (R0 * 0.97, top_of(th) + 0.012))
    rows.append(lambda th: (R0 * 0.88, top_of(th) - 0.018))
    for rf, mix in ((0.70, 0.45), (0.46, 0.78), (0.24, 0.96)):
        rows.append(lambda th, rf=rf, mix=mix: (R0 * rf, top_of(th) * (1 - mix) + zc * mix))
    rows.append(lambda th: (0.0, zc))
    wax = polar("wax", rows, seg=36, mats=[m["wax"]])
    # drips: chunky rounded runnels with a bead at the end, half sunk into the candle
    mb = MB()
    for k in range(6):
        a_ = ph[0] + k * 1.9 + rnd.uniform(-0.3, 0.3)
        ln = rnd.uniform(0.35, 0.85) * h * 0.5 + 0.3
        ztop = top_of(a_)
        pts, rad = [], []
        n_ = 12
        wd = rnd.uniform(0.9, 1.15)
        for s_ in range(n_ + 1):
            t = s_ / n_
            zz = ztop + 0.05 - (ln + 0.05) * t
            rr = R0 * (0.80 + 0.17 * min(1.0, t / 0.12))
            pts.append((rr * math.cos(a_ + 0.05 * t), rr * math.sin(a_ + 0.05 * t), zz))
            base = 0.085 * wd * (1.0 - 0.3 * t)
            bulb = 0.12 * wd * math.sqrt(max(0.0, 1 - ((t - 0.84) / 0.19) ** 2)) if t > 0.65 else 0.0
            rad.append(max(base * (1 - 0.8 * max(0.0, (t - 0.95) / 0.05)), bulb) + 0.004)
        mb.tube(pts, rad, m["wax"], seg=8)
    wickh = 0.2
    mb.tube([(0, 0, zc - 0.05), (0, 0, zc + 0.09), (0.012, 0, zc + 0.17), (0.05, 0, zc + wickh + 0.04), (0.09, 0, zc + wickh + 0.02)], [0.02, 0.019, 0.017, 0.015, 0.01], m["wick"], seg=6)
    mb.sphere((0.092, 0, zc + wickh + 0.02), 0.02, m["ember_tip"], u=6, v=4)
    drips = mb.finish("drips")

    # wax pool on the dish: lobed puddle with a rounded edge, rising into a meniscus at the candle foot
    def lobe(th):
        return max(0.64, 0.8 * (1 + 0.14 * math.sin(2 * th + ph[1]) + 0.10 * math.sin(3 * th + ph[2]) + 0.06 * math.sin(5 * th + ph[0])))

    def pr(k, dz):
        def f(th):
            ro = lobe(th)
            ri = 0.50
            return (ri + (ro - ri) * k, 0.12 + dz)
        return f

    pool = polar("pool", [pr(1.0, 0.0), pr(0.995, 0.03), pr(0.96, 0.062), pr(0.88, 0.085), pr(0.7, 0.10), pr(0.5, 0.125), pr(0.3, 0.17), pr(0.12, 0.225),
                          lambda th: (0.42, 0.252), lambda th: (0.0, 0.252)], seg=36, mats=[m["wax"]])
    fz = zc + wickh + 0.05
    parts = [dish, ring, thumb, wax, drips, pool]
    adopt(g, *parts)
    return g, parts, (0.085, 0.0, fz), 1.0


# --------------------------------------------------------------------------- bottles
def bottle(outer, fill, liq, m, scale, wall=0.085, cork_h=0.35, seal="seal_red", tag=True, tie=None, seg=32, tag_w=0.34, tag_h=0.46, name="bottle"):
    g = group(name, (scale,) * 3)
    top_z = outer[-1][1]
    r_lip = outer[-1][0]
    floor = 0.2                                   # thick glass base
    prof_o = list(outer[:-1]) + [(r_lip, top_z - 0.15), (r_lip + 0.05, top_z - 0.10), (r_lip + 0.058, top_z - 0.02), (r_lip + 0.035, top_z + 0.025), (r_lip - 0.01, top_z + 0.03)]
    inner = []
    for r, z in outer[1:-1]:
        inner.append((max(r - wall, 0.03), max(z, floor)))
    inner.append((r_lip - wall, top_z - 0.15))
    ded = [inner[0]]
    for p in inner[1:]:
        if abs(p[1] - ded[-1][1]) > 1e-4 or abs(p[0] - ded[-1][0]) > 1e-4:
            ded.append(p)
    inner = ded
    prof = prof_o + [(r_lip - wall, top_z + 0.03)] + inner[::-1] + [(0, floor)]
    gl = lathe("glass", prof, seg=seg, sharp=(len(prof_o) - 3,), mats=[m["glass"]])
    liq_prof = [(0, floor + 0.005)]
    for r, z in inner:
        if z >= fill:
            break
        liq_prof.append((r - 0.014, z))
    rw = r_at(inner, fill) - 0.014
    liq_prof += [(rw, fill + 0.004), (rw, fill + 0.04), (rw * 0.95, fill + 0.016), (rw * 0.75, fill + 0.004), (rw * 0.4, fill + 0.0005), (0, fill)]
    liquid = lathe("liquid", liq_prof, seg=seg, mats=[liq])
    cr = r_lip - wall - 0.012
    cork = lathe("cork", [(0, top_z - 0.18), (cr, top_z - 0.18), (cr + 0.01, top_z - 0.1), (cr + 0.035, top_z + 0.05), (cr + 0.04, top_z + cork_h * 0.55), (cr + 0.02, top_z + cork_h),
                          (cr - 0.04, top_z + cork_h + 0.035), (0, top_z + cork_h + 0.035)], seg=20, sharp=(5, 6), mats=[m["cork"]])
    parts = [gl, liquid, cork]
    rnd = random.Random(sum(ord(c) for c in name) + int(top_z * 10))
    ph = [rnd.uniform(0, 6.28) for _ in range(3)]

    def Rg(z):
        return (r_lip + 0.058) if z > top_z - 0.12 else r_at(prof_o, z)

    def zb(th):
        return top_z - 0.16 - 0.30 * max(0.0, math.sin(3 * th + ph[0])) ** 3 - 0.12 * max(0.0, math.sin(5 * th + ph[1])) ** 2

    srows = [lambda th: (Rg(zb(th)) + 0.015, zb(th))]
    for k in range(1, 6):
        srows.append(lambda th, k=k: (Rg(zb(th) + (top_z - 0.08 - zb(th)) * k / 5) + 0.036 + 0.02 * math.sin(math.pi * k / 5), zb(th) + (top_z - 0.08 - zb(th)) * k / 5))
    srows += [lambda th: (r_lip + 0.09, top_z), lambda th: (r_lip + 0.06, top_z + 0.07), lambda th: (cr + 0.065, top_z + 0.13), lambda th: (cr + 0.03, top_z + 0.14)]
    parts.append(polar("seal", srows, seg=28, mats=[m[seal]]))
    # twine tie + knot + dangling tag
    mb = MB()
    tz = tie if tie is not None else top_z - 0.62
    rt = Rg(tz) + 0.022
    mb.tube(helix(rt, tz - 0.06, tz + 0.1, 3.0, 10, a0=-1.2), 0.017, m["twine"], seg=5)
    kn = (rt * math.cos(-math.pi / 2), rt * math.sin(-math.pi / 2), tz + 0.02)
    mb.sphere(kn, 0.04, m["twine"], u=7, v=5)
    mb.tube([kn, (kn[0] + 0.05, kn[1] - 0.03, kn[2] - 0.18), (kn[0] + 0.07, kn[1] - 0.05, kn[2] - 0.3)], [0.014, 0.012, 0.009], m["twine"], seg=4)
    mb.tube([kn, (kn[0] - 0.06, kn[1] - 0.02, kn[2] - 0.1), (kn[0] - 0.1, kn[1] - 0.04, kn[2] - 0.2)], [0.014, 0.012, 0.009], m["twine"], seg=4)
    parts.append(mb.finish("twine"))
    if tag:
        bm = bmesh.new()
        nu, nv = 4, 5
        gv = []
        for j in range(nv + 1):
            tv = j / nv
            row = []
            for i in range(nu + 1):
                u = i / nu * 2 - 1
                wv = tag_w / 2 * (1 - 0.22 * (1 - tv) ** 2 * (abs(u) ** 2.5))
                row.append(bm.verts.new((u * wv + kn[0] + 0.05 * tv, kn[1] - 0.07 - 0.2 * tv * tv + 0.02 * u * u, kn[2] - 0.09 - tag_h * tv)))
            gv.append(row)
        for j in range(nv):
            for i in range(nu):
                bm.faces.new((gv[j][i], gv[j + 1][i], gv[j + 1][i + 1], gv[j][i + 1]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        tg = mesh_obj("tag", bm, [m["parchment"]])
        mod = tg.modifiers.new("Solid", "SOLIDIFY")
        mod.thickness = 0.012
        mod.offset = 0
        parts.append(tg)
    adopt(g, *parts)
    return g, parts


def potion_red(m):
    o = [(0, 0), (0.50, 0), (0.60, 0.07), (0.66, 0.35), (0.62, 0.8), (0.46, 1.15), (0.28, 1.38), (0.23, 1.55), (0.22, 1.9), (0.22, 2.06)]
    return bottle(o, 0.95, m["liq_red"], m, 1.3, cork_h=0.32, seal="seal_red", tie=1.5, name="potion_red")


def potion_blue(m):
    o = [(0, 0), (0.52, 0), (0.58, 0.06), (0.58, 1.85), (0.46, 2.15), (0.24, 2.4), (0.18, 2.55), (0.18, 3.05), (0.18, 3.2)]
    return bottle(o, 2.0, m["liq_blue"], m, 1.2, cork_h=0.34, seal="seal_black", tie=2.55, tag_w=0.3, tag_h=0.4, name="potion_blue")


def potion_green(m):
    o = [(0, 0), (0.72, 0), (0.82, 0.09), (0.84, 0.5), (0.64, 0.8), (0.32, 1.0), (0.25, 1.25), (0.24, 2.3), (0.24, 2.45)]
    return bottle(o, 0.8, m["liq_green"], m, 1.1, cork_h=0.3, seal="seal_green", tie=1.7, name="potion_green")


def vial(m):
    o = [(0, 0), (0.30, 0), (0.35, 0.06), (0.36, 0.85), (0.30, 1.08), (0.18, 1.2), (0.16, 1.5), (0.16, 1.62)]
    return bottle(o, 0.55, m["liq_gold"], m, 1.3, wall=0.06, cork_h=0.22, seal="seal_green", tag=False, tie=1.25, seg=24, name="vial")


# --------------------------------------------------------------------------- coins
def coin_template(m, design, seg=14):
    """Low-detail coin (rim + sunken field) with a raised emblem on top; design 2 has concentric ridges instead."""
    bm = bmesh.new()
    prof = [(0, 0.0), (0.45, 0.0), (0.5, 0.025), (0.5, 0.085), (0.465, 0.10), (0.41, 0.10), (0.38, 0.078), (0.0, 0.078)]
    if design == 2:
        prof = prof[:7] + [(0.27, 0.078), (0.245, 0.09), (0.18, 0.09), (0.155, 0.078), (0.0, 0.078)]
    lathe("c", prof, seg=seg, sharp=(2, 3, 4, 5, 6), add_to=bm)
    pts = None
    if design == 0:
        pts = [((0.26 if i % 2 == 0 else 0.1) * math.cos(math.pi * i / 4 + math.pi / 2), (0.26 if i % 2 == 0 else 0.1) * math.sin(math.pi * i / 4 + math.pi / 2)) for i in range(8)]
    elif design == 1:
        pts = [(-0.15, -0.10), (0.15, -0.10), (0.17, 0.10), (0.09, 0.015), (0.0, 0.15), (-0.09, 0.015), (-0.17, 0.10)]
    if pts:
        add_emblem(bm, pts, 0.074, 0.092)
    sharpen(bm, 35)
    me = bpy.data.meshes.new(f"coin{design}")
    bm.to_mesh(me)
    bm.free()
    return me


def coin_pile(m, seed=3):
    """~45 coins as ONE mesh: heaped pile, a tidy stack, two leaners, scattered coins and one on edge."""
    tmpl = [coin_template(m, d) for d in range(3)]
    rnd = random.Random(seed)
    T = 0.10
    bm = bmesh.new()
    spans = []                                      # (first vertex, last vertex + 1, tint) per coin

    def put(d, loc, euler=None, mat=None, flip=False):
        before = len(bm.verts)
        bm.from_mesh(tmpl[d])
        bm.verts.ensure_lookup_table()
        M = Matrix.Translation(loc) @ (mat.to_4x4() if mat is not None else Euler(euler or (0, 0, 0)).to_matrix().to_4x4())
        if flip:
            M = M @ Matrix.Translation((0, 0, T)) @ Matrix.Rotation(math.pi, 4, "X")
        bmesh.ops.transform(bm, matrix=M, verts=list(bm.verts)[before:])
        spans.append((before, len(bm.verts), rnd.random()))

    def add(x, y, z, rx, ry, rz, d=None):
        put(rnd.randrange(3) if d is None else d, (x, y, z), (rx, ry, rz), flip=(rx == 0 and rnd.random() < 0.5))

    layers = [(9, 1.0), (7, 0.78), (5, 0.54), (3, 0.32), (1, 0.0)]
    z = 0.0
    for n, rad in layers:
        for k in range(n):
            a = 2 * math.pi * k / n + rnd.uniform(-0.4, 0.4)
            rr = rad * rnd.uniform(0.55, 1.0) if n > 1 else 0.0
            tx, ty = rnd.uniform(-0.09, 0.09), rnd.uniform(-0.09, 0.09)
            add(rr * math.cos(a), rr * math.sin(a), z + abs(tx) * 0.5 + abs(ty) * 0.5, tx, ty, rnd.uniform(0, 6.28))
        z += T * 0.82
    for i in range(7):
        add(1.45 + rnd.uniform(-0.03, 0.03), 0.4 + rnd.uniform(-0.03, 0.03), i * T, 0, 0, rnd.uniform(0, 6.28), d=i % 3)
    for ang, base_xy, tl in ((2.6, (1.45, 0.4), 66), (0.2, (-0.2, -0.1), 58)):
        c = math.radians(tl)
        px, py = base_xy[0] + 0.62 * math.cos(ang), base_xy[1] + 0.62 * math.sin(ang)
        R = Matrix.Rotation(c, 3, Vector((-math.sin(ang), math.cos(ang), 0)))
        put(1, (px, py, 0.5 * math.sin(c) + 0.06), mat=R)
    spots = [(-1.0, -0.8), (0.3, -1.25), (1.3, -1.0), (-0.8, 1.15), (2.2, 0.9), (0.9, -1.7), (-1.5, 0.3), (0.6, 1.5), (2.3, -0.4), (1.7, 1.6)]
    for k, (x, y) in enumerate(spots):
        if k == 4:
            add(x, y, 0.505, math.radians(88), 0, rnd.uniform(0, 6.28))
        elif k == 7:
            add(x, y, 0.0, 0, 0, 0)
            add(x + 0.18, y + 0.08, T * 0.9, 0.03, 0.02, 1.0)
        else:
            add(x, y, 0.0, rnd.uniform(-0.03, 0.03) if k % 3 == 0 else 0, 0, rnd.uniform(0, 6.28))
    # centre the pile's footprint on the origin
    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    bmesh.ops.translate(bm, verts=list(bm.verts), vec=(-(min(xs) + max(xs)) / 2, -(min(ys) + max(ys)) / 2, -min(v.co.z for v in bm.verts)))
    lay = bm.verts.layers.float.new("tint")
    bm.verts.ensure_lookup_table()
    for a, b, t in spans:
        for i in range(a, b):
            bm.verts[i][lay] = t
    for f in bm.faces:
        f.material_index = 0
    for me in tmpl:
        bpy.data.meshes.remove(me)
    o = mesh_obj("coins", bm, [m["coin"]], smooth=False)
    for p in o.data.polygons:
        p.use_smooth = True
    g = group("coins")
    adopt(g, o)
    return g, [o]


def coin(m, seg=64):
    """One round coin (0.95 across, 0.12 thick) lying flat: raised rim, reeded edge, a star on the top face and a crown
    (original simple designs) on the bottom face. Origin = centre of the bottom face."""
    R, T = 0.475, 0.12
    bm = bmesh.new()
    prof = [(0, 0.045), (0.35, 0.045), (0.40, 0.0), (0.45, 0.0), (R, 0.02), (R, T - 0.02), (0.45, T), (0.40, T), (0.35, T - 0.045), (0, T - 0.045)]
    lathe("c", prof, seg=seg, sharp=(2, 3, 6, 7), add_to=bm)
    for v in bm.verts:                                   # reeding: every second edge vertex sits a little inside
        r = math.hypot(v.co.x, v.co.y)
        if abs(r - R) < 1e-5:
            if round(math.atan2(v.co.y, v.co.x) / (2 * math.pi) * seg) % 2:
                v.co.x *= 0.982
                v.co.y *= 0.982
    star = [((0.29 if i % 2 == 0 else 0.12) * math.cos(math.pi * i / 5 + math.pi / 2), (0.29 if i % 2 == 0 else 0.12) * math.sin(math.pi * i / 5 + math.pi / 2)) for i in range(10)]
    crown = [(-0.22, -0.12), (0.22, -0.12), (0.24, 0.14), (0.12, 0.02), (0.0, 0.18), (-0.12, 0.02), (-0.24, 0.14)]
    add_emblem(bm, star, T - 0.05, T - 0.012)
    add_emblem(bm, crown, 0.05, 0.012, fan=False)
    sharpen(bm, 35)
    for f in bm.faces:
        f.smooth = not all(abs(math.hypot(v.co.x, v.co.y) - R) < R * 0.02 for v in f.verts)     # flat-shaded reeds
    tint = bm.verts.layers.float.new("tint")
    for v in bm.verts:
        v[tint] = 0.3
    for f in bm.faces:                                   # recessed field (flat discs inside the rim) gets the darker material
        if all(math.hypot(v.co.x, v.co.y) < 0.36 and (abs(v.co.z - 0.045) < 1e-4 or abs(v.co.z - (T - 0.045)) < 1e-4) for v in f.verts):
            f.material_index = 1
    o = mesh_obj("coin", bm, [m["coin"], m["coin_field"]], smooth=False)
    g = group("coin")
    adopt(g, o)
    return g, [o]


# --------------------------------------------------------------------------- tankard
def tankard(m, scale=0.9):
    """Tapered oak stave tankard, forged iron bands with domed rivets, carved handle on riveted straps, dark hammered pewter
    domed lid on a hinge with an upright thumb lever (lid slightly open)."""
    g = group("tankard", (scale,) * 3)
    H = 5.2
    R0, R1 = 1.62, 1.30

    def rad(z):
        return R0 + (R1 - R0) * z / H

    NS = 16
    bm = bmesh.new()
    rows_z = [0.0, 0.25, 1.4, 2.6, 3.8, 4.7, H]
    rnd = random.Random(2)
    gap = 0.005
    for s in range(NS):
        a0 = 2 * math.pi * s / NS + gap
        a1 = 2 * math.pi * (s + 1) / NS - gap
        off = rnd.uniform(-0.012, 0.012)
        zlo = rnd.uniform(0.0, 0.06)
        cols = []
        for a, dr in ((a0, -0.035), ((a0 + a1) / 2, 0.0), (a1, -0.035)):
            col = []
            for k, z in enumerate(rows_z):
                zz = max(z, zlo) if k == 0 else (z if k < len(rows_z) - 1 else z - rnd.uniform(0.0, 0.05))
                rr = rad(zz) + dr + off
                col.append(bm.verts.new((rr * math.cos(a), rr * math.sin(a), zz)))
            cols.append(col)
        for ci in range(2):
            for k in range(len(rows_z) - 1):
                bm.faces.new((cols[ci][k], cols[ci + 1][k], cols[ci + 1][k + 1], cols[ci][k + 1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    sharpen(bm, 25)
    body = mesh_obj("staves", bm, [m["wood_stave"]])
    inner = lathe("lining", [(0, 0.35), (rad(0.4) - 0.17, 0.35), (rad(H) - 0.14, H - 0.02), (rad(H) - 0.01, H - 0.03), (rad(H) - 0.02, 0.25), (rad(0.1) - 0.07, 0.0), (0, 0.0)], seg=32, mats=[m["wood_dark"]])
    topring = lathe("toprim", [(rad(H) - 0.17, H - 0.03), (rad(H) - 0.01, H - 0.03), (rad(H) - 0.025, H), (rad(H) - 0.15, H)], seg=NS * 2, mats=[m["wood_stave"]])
    mb = MB()

    def band(z0, z1):
        r0, r1 = rad(z0) + 0.02, rad(z1) + 0.02
        mb.lathe([(r0 - 0.03, z0), (r0 + 0.055, z0), (r0 + 0.07, z0 + 0.03), (r1 + 0.07, z1 - 0.03), (r1 + 0.055, z1), (r1 - 0.03, z1)], (0, 0, 0), m["iron"], seg=48, sharp=(1, 2, 3, 4))
        zc = (z0 + z1) / 2
        for i in range(9):
            a = 2 * math.pi * i / 9 + 0.35 + (0.07 if i % 2 else -0.05)
            rr = rad(zc) + 0.09
            mb.sphere((rr * math.cos(a), rr * math.sin(a), zc), (0.11, 0.11, 0.09), m["iron_rivet"], u=8, v=5)

    band(0.38, 0.92)
    band(3.55, 4.1)
    mb.lathe([(rad(H - 0.2), H - 0.34), (rad(H - 0.2) + 0.045, H - 0.34), (rad(H - 0.2) + 0.05, H - 0.2), (rad(H - 0.2), H - 0.2)], (0, 0, 0), m["iron"], seg=48, sharp=(1, 2))
    bands = mb.finish("bands")
    P0, P1, P2, P3 = Vector((rad(4.6) - 0.05, 0, 4.55)), Vector((3.45, 0, 4.7)), Vector((3.5, 0, 1.4)), Vector((rad(1.0) - 0.05, 0, 0.95))
    hp, hw, ht = [], [], []
    nh = 24
    for i in range(nh + 1):
        t = i / nh
        hp.append(tuple((1 - t) ** 3 * P0 + 3 * (1 - t) ** 2 * t * P1 + 3 * (1 - t) * t ** 2 * P2 + t ** 3 * P3))
        hw.append(0.62 - 0.14 * math.sin(math.pi * t) + 0.05 * math.sin(i * 1.3) * math.sin(math.pi * t))
        ht.append(0.5 - 0.1 * math.sin(math.pi * t) + 0.05 * (1 - t))
    hdl = strip("handle", hp, hw, ht, mats=[m["wood_handle"]], nsec=10, p=3.2)
    mb = MB()
    for zc, hh in ((4.45, 0.72), (1.0, 0.6)):
        xr = rad(zc) + 0.07
        mb.box((xr + 0.17, 0, zc), (0.17, 0.5, hh), m["iron"], bevel=0.02)
        mb.box((xr - 0.05, 0, zc), (0.12, 0.5, hh), m["iron"], bevel=0.02)
        for dz in (-hh * 0.28, hh * 0.28):
            mb.sphere((xr + 0.29, 0, zc + dz), (0.07, 0.07, 0.07), m["iron_rivet"], u=8, v=5)
    hx, hz = rad(H) + 0.28, H + 0.08
    mb.box((hx - 0.1, 0, H - 0.2), (0.34, 0.4, 0.55), m["iron"], bevel=0.02)
    mb.cyl((hx, -0.3, hz), (hx, 0.3, hz), 0.1, 0.1, m["iron"], seg=10)
    straps = mb.finish("straps")
    ale = lathe("ale", [(0, 4.55), (rad(4.55) - 0.14, 4.55), (rad(4.7) - 0.14, 4.78), (0, 4.78)], seg=32, mats=[m["liq_ale"]])
    foam = lathe("foam", [(0, 4.74), (rad(4.7) - 0.14, 4.74), (rad(4.7) - 0.13, 4.88), (rad(4.9) - 0.4, 5.0), (0.6, 5.04), (0, 5.05)], seg=32, mats=[m["foam"]])
    # lid: shallow dome with a rolled rim and a beaded ring, thumb lever; built with the hinge at its local origin
    lr = rad(H) + 0.1
    lid_prof = [(0, 0.0), (lr * 0.6, 0.0), (lr, 0.02), (lr + 0.1, 0.07), (lr + 0.1, 0.13), (lr, 0.15), (lr * 0.97, 0.2), (lr * 0.86, 0.3), (lr * 0.74, 0.38), (lr * 0.66, 0.405), (lr * 0.60, 0.40),
                (lr * 0.5, 0.45), (lr * 0.35, 0.52), (0.0, 0.58)]
    lid = lathe("lid", lid_prof, seg=36, sharp=(2, 4), mats=[m["pewter_lid"]])
    mbl = MB()
    mbl.tube([(lr - 0.1, 0, 0.1), (lr + 0.5, 0, 0.12), (lr + 0.95, 0, 0.35), (lr + 1.0, 0, 0.9)], [0.2, 0.17, 0.15, 0.12], m["pewter_lid"], seg=8)
    mbl.box((lr + 0.1, 0, 0.09), (0.3, 0.45, 0.14), m["pewter_lid"], bevel=0.02)
    lug = mbl.finish("lever")
    for o in (lid, lug):
        o.data.transform(Matrix.Translation((-lr - 0.1, 0, -0.04)))
        o.location = (hx, 0, hz)
        o.rotation_euler = (0, math.radians(15), 0)
    parts = [body, inner, topring, bands, hdl, straps, ale, foam, lid, lug]
    adopt(g, *parts)
    return g, parts


# --------------------------------------------------------------------------- goblet
def goblet(m):
    """Polished pewter goblet: beaded foot, knopped stem with set ruby, bowl with a brass band of diamond inlays and rubies."""
    g = group("goblet", (0.85, 0.85, 1.0))
    prof = [(0, 0), (1.0, 0), (1.07, 0.05), (1.06, 0.12), (0.98, 0.16), (0.84, 0.2), (0.55, 0.34), (0.32, 0.5), (0.22, 0.62), (0.17, 0.85), (0.2, 0.95), (0.34, 1.05), (0.36, 1.18), (0.34, 1.3), (0.2, 1.42),
            (0.16, 1.6), (0.18, 1.85), (0.3, 1.95), (0.7, 2.18), (1.1, 2.6), (1.27, 3.1), (1.36, 3.55), (1.4, 4.15), (1.45, 4.42), (1.4, 4.47), (1.32, 4.4), (1.3, 4.15), (1.25, 3.55), (1.1, 2.95), (0.62, 2.35), (0.0, 2.2)]
    cup = lathe("cup", prof, seg=40, sharp=(1, 3, 4, 10, 13, 24, 25, 26), mats=[m["pewter"]])
    wine = lathe("wine", [(0, 3.45), (1.22, 3.45), (1.23, 3.5), (1.1, 3.51), (0, 3.5)], seg=32, mats=[m["wine"]])
    mb = MB()
    zb = 3.18
    rb = r_at(prof[:21], zb)
    for dz in (-0.17, 0.17):
        mb.lathe([(rb, zb + dz - 0.05), (rb + 0.055, zb + dz - 0.05), (rb + 0.07, zb + dz), (rb + 0.055, zb + dz + 0.05), (rb, zb + dz + 0.05)], (0, 0, 0), m["brass"], seg=40, sharp=(1, 2, 3))
    rb2 = rb + 0.03
    for i in range(16):
        a = 2 * math.pi * i / 16 + 0.1
        n = Vector((math.cos(a), math.sin(a), 0.14)).normalized()
        Rm = n.to_track_quat("Z", "Y").to_matrix()
        c = (rb2 * math.cos(a), rb2 * math.sin(a), zb)
        if i % 4 == 0:
            mb.sphere((c[0] * 1.03, c[1] * 1.03, c[2]), (0.1, 0.1, 0.05), m["ruby"], u=10, v=6, rot=Rm)
            mb.lathe([(0.12, 0.0), (0.145, 0.0), (0.145, 0.04), (0.12, 0.055)], c, m["brass"], seg=10, sharp=(1, 2), rot=Rm)
        else:
            mb.sphere(c, (0.075, 0.115, 0.03), m["brass"], u=4, v=2, rot=Rm)
    mb.sphere((0.0, -0.37 * 0.98, 1.2), (0.09, 0.05, 0.09), m["ruby"], u=10, v=6, rot=Matrix.Rotation(math.pi / 2, 3, "X"))
    deco = mb.finish("deco")
    adopt(g, cup, wine, deco)
    return g, [cup, wine, deco]


# --------------------------------------------------------------------------- flame
def flame_picture(path, w=128, h=256):
    """Soft teardrop flame as RGBA (straight alpha): blue foot, orange body, yellow-white core, leaning tip."""
    v = (np.arange(h)[::-1] + 0.5) / h                      # 0 at the foot (bottom row), 1 at the tip
    x = (np.arange(w) + 0.5) / w
    X, V = np.meshgrid(x, v)
    X = X - 0.03 * V ** 2                                     # tip leans to +x like the bent wick
    hw = 0.44 * np.sin(np.pi * np.clip(V, 0, 1) ** 0.55) * (1 - V) ** 0.35
    d = np.abs(X - 0.5) / np.maximum(hw, 1e-3)
    a = np.clip(1 - d, 0, 1) ** 0.8 * np.clip(1 - V, 0, 1) ** 0.3 * (hw > 1e-3)
    core = np.clip(1 - d, 0, 1) ** 2.0 * np.clip(1 - V * 1.2, 0, 1) ** 0.8
    foot = np.clip(1 - V / 0.14, 0, 1) ** 1.5
    col = np.zeros((h, w, 3))
    base = np.array([1.0, 0.42, 0.07])
    hot = np.array([1.0, 0.93, 0.62])
    blue = np.array([0.25, 0.4, 1.0])
    col[:] = base * (1 - core[..., None]) + hot * core[..., None]
    col = col * (1 - 0.7 * foot[..., None]) + blue * 0.7 * foot[..., None]
    img = bpy.data.images.new("flame", w, h, alpha=True)
    rgba = np.concatenate([col, np.clip(a, 0, 1)[..., None]], axis=2)[::-1]      # image rows start at the bottom
    img.pixels.foreach_set(rgba.astype(np.float32).ravel())
    img.filepath_raw = str(path)
    img.file_format = "PNG"
    img.save()
    return img


def flame_object(img, foot, height, scale, width=0.5):
    """Three crossed vertical cards (soft picture) named "flame"; origin at the flame foot (prop space)."""
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")
    hs, ws = height * scale, width * scale
    for k in range(3):
        a = math.pi * k / 3
        dx, dy = math.cos(a) * ws / 2, math.sin(a) * ws / 2
        vs = [bm.verts.new(p) for p in ((-dx, -dy, 0), (dx, dy, 0), (dx, dy, hs), (-dx, -dy, hs))]
        f = bm.faces.new(vs)
        for lp, uvc in zip(f.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
            lp[uv].uv = uvc
    m, nt, bsdf = mat_base("flame")
    tex = N(nt, "ShaderNodeTexImage", image=img, extension="CLIP")
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    bsdf.inputs["Emission Strength"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = 1.0
    m.surface_render_method = "BLENDED"
    o = mesh_obj("flame", bm, [m], smooth=False)
    o.location = Vector(foot) * scale
    return o


# --------------------------------------------------------------------------- bake and export
def setup_cycles(device, samples):
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    s.cycles.samples = samples
    s.cycles.use_denoising = False
    s.cycles.device = "CPU"
    used = "CPU"
    if device != "cpu":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = kind
                prefs.get_devices()
                if any(d.type == kind for d in prefs.devices):
                    for d in prefs.devices:
                        d.use = d.type == kind
                    s.cycles.device = "GPU"
                    used = kind
                    break
            except Exception:
                continue
    return used


def flatten(parts):
    """Applies modifiers and parent transforms to the meshes, drops the empties and joins everything into one object."""
    bpy.context.view_layer.update()
    meshes = [o for o in parts if o.type == "MESH"]
    mws = {o: o.matrix_world.copy() for o in meshes}
    for o in meshes:
        if o.modifiers:
            applied(o)
        o.parent = None
        o.matrix_world = Matrix.Identity(4)
        o.data.transform(mws[o])
    for e in [o for o in bpy.data.objects if o.type == "EMPTY"]:
        bpy.data.objects.remove(e)
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
    return bpy.context.view_layer.objects.active


def bake_copy(mat, img):
    """Copy of mat that outputs its base colour as emission and has `img` as the active image node (for the EMIT bake)."""
    c = mat.copy()
    nt = c.node_tree
    out = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial")
    bsdf = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    em = nt.nodes.new("ShaderNodeEmission")
    sock = bsdf.inputs["Base Color"]
    if sock.is_linked:
        nt.links.new(sock.links[0].from_socket, em.inputs["Color"])
    else:
        em.inputs["Color"].default_value = sock.default_value
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.nodes.active = tex
    tex.select = True
    return c


def unwrap_baked(body, baked_slots):
    """Smart UV project of only the faces in the given material slots (the rest keep zero UVs and use no texture space)."""
    bpy.ops.object.select_all(action="DESELECT")
    body.select_set(True)
    bpy.context.view_layer.objects.active = body
    if not body.data.uv_layers:
        body.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.mesh.select_all(action="DESELECT")
    for i in baked_slots:
        body.active_material_index = i
        bpy.ops.object.material_slot_select()
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.008, scale_to_bounds=True)
    bpy.ops.object.mode_set(mode="OBJECT")


def bake_and_assign(body, name, size, scratch):
    """Unwraps, bakes the base colours into one atlas and swaps the baked materials for a few shared textured ones."""
    me = body.data
    orig = list(me.materials)
    cls = [mat_class(mm) for mm in orig]
    baked = [i for i, c in enumerate(cls) if c]
    unwrap_baked(body, baked)
    img = bpy.data.images.new(f"{name}_color", size, size, alpha=False)
    dummy = bpy.data.images.new("dummy", 4, 4, alpha=False)
    for i, mm in enumerate(orig):
        me.materials[i] = bake_copy(mm, img if cls[i] else dummy)
    bpy.ops.object.select_all(action="DESELECT")
    body.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.bake(type="EMIT", margin=max(2, size // 128), margin_type="EXTEND", use_clear=True)
    # atlas to a JPEG on disk (the exporter then embeds the file as is)
    path = Path(scratch) / f"{name}_color.jpg"
    sc = bpy.context.scene
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 90
    img.save_render(str(path), scene=sc)
    tex_img = bpy.data.images.load(str(path))
    tex_img.colorspace_settings.name = "sRGB"
    # final materials: one per (kind, roughness) class, all sharing the atlas; plain materials stay as they are
    final, slot_of = [], {}
    for i, c in enumerate(cls):
        key = c if c else ("plain", orig[i].name)
        if key not in slot_of:
            if c:
                kind, rough = c
                mt = bpy.data.materials.new(f"{kind}_{int(rough * 100):02d}")
                mt.use_nodes = True
                nt = mt.node_tree
                b = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
                t = nt.nodes.new("ShaderNodeTexImage")
                t.image = tex_img
                nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
                b.inputs["Metallic"].default_value = 1.0 if kind == "metal" else 0.0
                b.inputs["Roughness"].default_value = rough
                final.append(mt)
            else:
                final.append(orig[i])
            slot_of[key] = len(final) - 1
    remap = [slot_of[c if c else ("plain", orig[i].name)] for i, c in enumerate(cls)]
    idx = [remap[p.material_index] for p in me.polygons]
    me.materials.clear()                                   # clearing resets the polygon indices, so set them afterwards
    for mt in final:
        me.materials.append(mt)
    me.polygons.foreach_set("material_index", idx)
    me.update()
    return path, [mt.name for mt in final]


def stamp_glb(path):
    """Writes copyright, licence and source into the .glb's asset block (only the JSON chunk is rewritten)."""
    data = Path(path).read_bytes()
    size, _ = struct.unpack_from("<I4s", data, 12)
    doc = json.loads(data[20:20 + size].decode("utf-8"))
    doc["asset"].update(copyright=COPYRIGHT, extras={"licence": LICENCE, "source": REPO_URL})
    text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    text += b" " * (-len(text) % 4)
    rest = data[20 + size:]
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest)) + struct.pack("<I4s", len(text), b"JSON") + text + rest)


def describe(path):
    """Bounding box (glTF Y-up, node translations applied), triangles, images and size of an exported .glb."""
    data = Path(path).read_bytes()
    size, _ = struct.unpack_from("<I4s", data, 12)
    doc = json.loads(data[20:20 + size].decode("utf-8"))
    lo, hi, tris = [1e9] * 3, [-1e9] * 3, 0
    nodes = doc["nodes"]
    info = {"nodes": {}}
    for n in nodes:
        if "mesh" not in n:
            continue
        t = n.get("translation", [0, 0, 0])
        s = n.get("scale", [1, 1, 1])
        nlo, nhi = [1e9] * 3, [-1e9] * 3
        ntri = 0
        for pr in doc["meshes"][n["mesh"]]["primitives"]:
            acc = doc["accessors"][pr["attributes"]["POSITION"]]
            for i in range(3):
                nlo[i] = min(nlo[i], acc["min"][i] * s[i] + t[i])
                nhi[i] = max(nhi[i], acc["max"][i] * s[i] + t[i])
            ntri += doc["accessors"][pr["indices"]]["count"] // 3 if "indices" in pr else acc["count"] // 3
        info["nodes"][n.get("name", "?")] = {"translation": t, "min": [round(v, 3) for v in nlo], "max": [round(v, 3) for v in nhi], "tris": ntri}
        if n.get("name") != "flame":
            lo = [min(a, b) for a, b in zip(lo, nlo)]
            hi = [max(a, b) for a, b in zip(hi, nhi)]
            tris += ntri
    info.update(bytes=len(data), min=[round(v, 3) for v in lo], max=[round(v, 3) for v in hi], size=[round(b - a, 3) for a, b in zip(lo, hi)], tris=tris,
                materials=[mt["name"] for mt in doc["materials"]], images=[(im.get("mimeType"), doc["bufferViews"][im["bufferView"]]["byteLength"]) for im in doc.get("images", [])])
    return info


def export_glb(objs, out):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    kw = dict(filepath=str(out), export_format="GLB", use_selection=True, export_yup=True, export_apply=True, export_normals=True, export_cameras=False,
              export_lights=False, export_image_format="AUTO", export_jpeg_quality=90)
    for extra in ({"export_draco_mesh_compression_enable": False}, {}):
        try:
            bpy.ops.export_scene.gltf(**kw, **extra)
            break
        except TypeError:
            continue
    stamp_glb(out)


# name -> (builder, atlas size, flame?)
PROPS = {
    "candle": (candle, 512),
    "potion_red": (potion_red, 512),
    "potion_blue": (potion_blue, 512),
    "potion_green": (potion_green, 512),
    "vial": (vial, 512),
    "coins": (coin_pile, 512),
    "coin": (coin, 512),
    "tankard": (tankard, 1536),
    "goblet": (goblet, 512),
}


def make_prop(name, out, scratch, tex, device):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    used = setup_cycles(device, 48)
    global MATS
    m = MATS = prop_materials()
    build, size = PROPS[name]
    res = build(m)
    g, parts = res[0], res[1]
    flame = None
    if name == "candle":
        scale = g.scale[0]
        foot, fh = res[2], res[3]
    body = flatten(parts)
    body.name = name
    body.data.name = name
    atlas, mats = bake_and_assign(body, name, tex or size, scratch)
    objs = [body]
    if name == "candle":
        img = flame_picture(Path(scratch) / "flame.png")
        flame = flame_object(img, foot, fh, scale)
        objs.append(flame)
    glb = Path(out) / f"{name}.glb"
    glb.parent.mkdir(parents=True, exist_ok=True)
    export_glb(objs, glb)
    info = describe(glb)
    print(f"PROP {name} device={used} materials={mats} -> {json.dumps(info)}")
    if flame is not None:
        f = flame.location
        print(f"FLAME {name} foot(three)=({f.x:.3f}, {f.z:.3f}, {-f.y:.3f}) light(three)=({f.x:.3f}, {f.z + 0.45:.3f}, {-f.y:.3f})")
    return info


# --------------------------------------------------------------------------- contact sheet
def render_sheet(src, names, out, cols, res, samples, device):
    """Re-imports the exported .glb files and renders them side by side with Cycles."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    used = setup_cycles(device, samples)
    sc = bpy.context.scene
    sc.cycles.use_denoising = True
    sc.view_settings.view_transform = "Standard"
    sc.render.resolution_x, sc.render.resolution_y = res
    items = []
    for n in names:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(Path(src) / f"{n}.glb"))
        new = [o for o in bpy.data.objects if o not in before]
        mesh = [o for o in new if o.type == "MESH"]
        pts = [o.matrix_world @ Vector(c) for o in mesh for c in o.bound_box]
        w = max(p.x for p in pts) - min(p.x for p in pts)
        items.append((n, new, w, min(p.x for p in pts), max(p.z for p in pts)))
    rows = [items[i:i + cols] for i in range(0, len(items), cols)]
    gap, y = 1.4, 0.0
    maxx = 0
    for r in rows:
        x = 0.0
        rh = max(i[4] for i in r)
        for n, objs, w, mnx, _ in r:
            roots = [o for o in objs if o.parent is None]
            for o in roots:
                o.location.x += x - mnx
                o.location.y += y
            x += w + gap
        maxx = max(maxx, x)
        y -= rh * 0.6 + 1.5
    # ground (felt) and light
    W, D = maxx + 6, abs(y) + 8
    bpy.ops.mesh.primitive_plane_add(size=1, location=(maxx / 2 - 0.7, y / 2 + 1.5, -0.001))
    gnd = bpy.context.active_object
    gnd.scale = (W * 1.4, D * 1.4, 1)
    gm = plain_material("felt", (0.04, 0.12, 0.06), 1.0)
    gnd.data.materials.append(gm)
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy = 3.0
    sun.angle = 0.1
    so = link(bpy.data.objects.new("sun", sun))
    so.rotation_euler = (math.radians(50), 0, math.radians(-25))
    ar = bpy.data.lights.new("fill", "AREA")
    ar.energy = 600
    ar.size = 12
    ao = link(bpy.data.objects.new("fill", ar))
    ao.location = (maxx / 2, -15, 14)
    ao.rotation_euler = (math.radians(50), 0, 0)
    wd = bpy.data.worlds.new("w")
    wd.use_nodes = True
    wd.node_tree.nodes["Background"].inputs[0].default_value = (0.35, 0.37, 0.45, 1)
    wd.node_tree.nodes["Background"].inputs[1].default_value = 0.7
    sc.world = wd
    cam = bpy.data.cameras.new("cam")
    cam.lens = 70
    co = link(bpy.data.objects.new("cam", cam))
    sc.camera = co
    elev = math.radians(32)
    fov = 2 * math.atan(36 / (2 * cam.lens))
    if len(items) == 1:                                     # close-up of one prop
        hh = items[0][4]
        centre = Vector((maxx / 2 - 0.7, 0.0, hh * 0.5))
        ext = max(maxx, hh * 1.2) * 1.15
    else:
        centre = Vector((maxx / 2 - 0.7, y / 2 + 1.0, 1.6))
        ext = max(maxx, (D - 6) * 1.6)
    dist = (ext / 2) / math.tan(fov / 2)
    co.location = centre + Vector((0, -math.cos(elev), math.sin(elev))) * dist
    co.rotation_euler = (math.radians(90) - elev, 0, 0)
    sc.render.filepath = str(out)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.render.render(write_still=True)
    print(f"sheet={out} device={used}")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(description="Tavern table props: Blender generator for the web demo")
    p.add_argument("--all", action="store_true", help="build every prop")
    p.add_argument("--prop", default="", help="comma separated prop names: " + ", ".join(PROPS))
    p.add_argument("--out", default="scene/props", help="output folder for the .glb files (the PNG file for --sheet)")
    p.add_argument("--scratch", default="target/scratch/props", help="folder for atlases and the flame picture")
    p.add_argument("--tex", type=int, default=0, help="atlas size override (default per prop)")
    p.add_argument("--device", default="auto", choices=["auto", "cpu", "gpu"])
    p.add_argument("--sheet", default="", help="render a contact sheet of the .glb files in this folder to --out")
    p.add_argument("--only", default="", help="with --sheet: comma separated prop names")
    p.add_argument("--cols", type=int, default=4)
    p.add_argument("--res", default="1800x900")
    p.add_argument("--samples", type=int, default=64)
    a = p.parse_args(argv)
    Path(a.scratch).mkdir(parents=True, exist_ok=True)
    if a.sheet:
        names = [n for n in (a.only.split(",") if a.only else PROPS) if n]
        rx, ry = (int(v) for v in a.res.split("x"))
        render_sheet(a.sheet, names, a.out, a.cols if len(names) > 1 else 1, (rx, ry), a.samples, a.device)
        return
    names = list(PROPS) if a.all else [n for n in a.prop.split(",") if n]
    if not names or any(n not in PROPS for n in names):
        sys.exit(f"give --all or --prop with names from: {', '.join(PROPS)}")
    for n in names:
        make_prop(n, a.out, a.scratch, a.tex, a.device)


if __name__ == "__main__":
    main()
