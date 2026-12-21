# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Haxinpro
"""Builds the hexagonal gaming table (3 themes) and the tavern room of the browser dice demo with Blender / Cycles.

Run headless from the repo root (always cap the threads):
  blender -b -t 8 -P tools/tavern3d.py -- table --theme A [--tex 2048] [--felt 1024] [--samples 24]   -> scene/table_A.glb (theme A walnut + green felt, B honey oak + burgundy, C ebony + navy; wood atlas --tex, base atlas --tex / 2, felt atlases --felt)
  blender -b -t 8 -P tools/tavern3d.py -- room [--tex 2048] [--samples 384]             -> scene/room.glb (lighting baked into 3 atlases + the painted outside view, material baked_outside)
      atlas size = --tex x ATLAS_MULT: floor 2.0, walls 1.5, props 1.5 (4096 / 3072 / 3072 px at the default --tex 2048); backdrop 4096 x 1024
  blender -b -t 8 -P tools/tavern3d.py -- room --lite [--tex 1024] [--samples 128]      -> scene/room_lite.glb (same room and lights, small clutter skipped; --tex 1024 gives 2048 / 1536 / 1536 px atlases, backdrop 2048 x 512)
  blender -b -t 8 -P tools/tavern3d.py -- layout                                         -> scene/layout.json (props, minis, colliders, lights)
  blender -b -t 8 -P tools/tavern3d.py -- check                                          -> re-imports the glbs, prints the measured coordinates
  blender -b -t 8 -P tools/tavern3d.py -- render --out shot.png [--table A] [--cam table|tray] [--samples 96]   (QA render of the exported glbs)

Everything is modelled in the concept's frame (Z up, tray at Blender y = -23.1, rail top z = 0) and moved by (0, +23.1, +0.5) on
export, so that the tray felt centre is the glTF origin with the felt top at y = 0 (see docs/table-scene.md).
Materials are procedural while modelling. For the web they are baked into images: the table gets its albedo (Cycles DIFFUSE colour pass), the
room gets its full lighting (Cycles COMBINED pass, tone mapped with the scene's AgX view so the demo can draw it unlit with toneMapped = false).
Every exported .glb is stamped with the copyright, the CC BY 4.0 licence and the repo URL (asset.copyright, asset.extras; the script itself stays GPL).
1 unit is about 2.2 cm."""
import argparse
import json
import math
import random
import struct
import sys
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parent.parent
SCENE_DIR = ROOT / "scene"
SCRATCH = ROOT / "target" / "scratch" / "tavern"
SHIFT = Vector((0.0, 23.1, 0.5))          # concept frame -> contract frame (Blender axes)
# Written into every exported .glb (asset.copyright, asset.extras), see stamp_glb. The models are assets (CC BY 4.0); this script stays GPL.
COPYRIGHT = "\u00a9 Haxinpro"
LICENCE = "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)"     # LICENSE-ASSETS.md
REPO_URL = "https://github.com/Haxinpro/VTT-Dice"


# ----------------------------------------------------------------------------- mesh + material helpers
def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def link(obj, coll=None):
    (coll or bpy.context.scene.collection).objects.link(obj)
    return obj


def unlink(obj):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)


def modifier(obj, kind, **kw):
    m = obj.modifiers.new(kind.title(), kind)
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def finish_wood(obj, bevel=0.06, seg=2):
    modifier(obj, "BEVEL", width=bevel, segments=seg, limit_method="ANGLE", angle_limit=math.radians(35))
    modifier(obj, "WEIGHTED_NORMAL", keep_sharp=True)
    return obj


def hex_pts(a):
    """Regular hexagon with apothem a, one flat side facing -Y; counter-clockwise from the (+x,-y) vertex."""
    R = a / math.cos(math.pi / 6)
    return [(R * math.cos(math.radians(-60 + 60 * i)), R * math.sin(math.radians(-60 + 60 * i))) for i in range(6)]


def rrect_pts(w, d, r, seg=6):
    r = max(min(r, w / 2 - 1e-4, d / 2 - 1e-4), 0.0)
    if r <= 1e-4:
        return [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    pts = []
    for cx, cy, a0 in ((w / 2 - r, -d / 2 + r, -90), (w / 2 - r, d / 2 - r, 0), (-w / 2 + r, d / 2 - r, 90), (-w / 2 + r, -d / 2 + r, 180)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def circle_pts(r, n=40):
    return [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def round_poly(pts, radii, seg=5):
    """Round selected corners (index -> radius) of a CCW polygon with circular arcs."""
    out = []
    n = len(pts)
    for i, p in enumerate(pts):
        r = radii.get(i, 0.0)
        if r <= 0:
            out.append(p)
            continue
        a, b = Vector(pts[i - 1]), Vector(p)
        c = Vector(pts[(i + 1) % n])
        u, v = (a - b).normalized(), (c - b).normalized()
        ang = math.acos(max(-1, min(1, u.dot(v))))
        t = r / math.tan(ang / 2)
        p0, p1 = b + u * t, b + v * t
        bis = (u + v).normalized()
        centre = b + bis * (r / math.sin(ang / 2))
        s, e = (p0 - centre), (p1 - centre)
        a0 = math.atan2(s.y, s.x)
        a1 = math.atan2(e.y, e.x)
        d = a1 - a0
        while d > math.pi:
            d -= 2 * math.pi
        while d < -math.pi:
            d += 2 * math.pi
        for k in range(seg + 1):
            q = a0 + d * k / seg
            out.append((centre.x + r * math.cos(q), centre.y + r * math.sin(q)))
    return out


def sharpen(bm, deg=30):
    """Hard edges where neighbouring faces differ by more than deg (keeps rounded corners smooth, long walls flat)."""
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


def prism(name, pts, z0, z1, cx=0.0, cy=0.0, cap_top=True, smooth=True, mats=()):
    bm = bmesh.new()
    lo = [bm.verts.new((cx + x, cy + y, z0)) for x, y in pts]
    hi = [bm.verts.new((cx + x, cy + y, z1)) for x, y in pts]
    n = len(pts)
    bm.faces.new(lo[::-1])
    if cap_top:
        bm.faces.new(hi)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    sharpen(bm)
    return mesh_obj(name, bm, mats, smooth)


def loft_hex(name, a, rings, mats=()):
    """Hexagonal slab through rings [(scale, z), ...] bottom to top (scale 1 = apothem a)."""
    base = hex_pts(a)
    bm = bmesh.new()
    rv = [[bm.verts.new((x * s, y * s, z)) for x, y in base] for s, z in rings]
    bm.faces.new(rv[0][::-1])
    bm.faces.new(rv[-1])
    for k in range(len(rv) - 1):
        for i in range(6):
            j = (i + 1) % 6
            bm.faces.new((rv[k][i], rv[k][j], rv[k + 1][j], rv[k + 1][i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    sharpen(bm, 40)
    return mesh_obj(name, bm, mats)


def lathe(name, prof, seg=32, sharp=(), mats=(), cx=0.0, cy=0.0, cz=0.0, smooth=True, add_to=None):
    """Surface of revolution about Z. prof = [(r, z), ...] traversed with the material on the left
    (bottom centre -> outer wall up -> top inward). Indices in `sharp` become hard edge rings."""
    bm = add_to or bmesh.new()
    rings = []
    for r, z in prof:
        if r < 1e-6:
            rings.append([bm.verts.new((cx, cy, cz + z))])
        else:
            rings.append([bm.verts.new((cx + r * math.cos(2 * math.pi * i / seg), cy + r * math.sin(2 * math.pi * i / seg), cz + z)) for i in range(seg)])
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
    """Round bar swept along a polyline; radius is a float or a list (one per point)."""
    own = bm is None
    bm = bm or bmesh.new()
    P = [Vector(p) for p in pts]
    rad = radius if isinstance(radius, (list, tuple)) else [radius] * len(P)
    tang = []
    for i in range(len(P)):
        a = P[max(i - 1, 0)]
        b = P[min(i + 1, len(P) - 1)]
        tang.append((b - a).normalized())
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
    """Mesh builder for room props and fittings: shaped primitives with per-part materials in one bmesh."""

    def __init__(self):
        self.bm = bmesh.new()
        self.mats = []

    def mi(self, m):
        if m not in self.mats:
            self.mats.append(m)
        return self.mats.index(m)

    def _tag(self, verts, mat):
        i = self.mi(mat)
        fs = {f for v in verts for f in v.link_faces}
        for f in fs:
            f.material_index = i
        return fs

    def sphere(self, c, r, mat, u=14, v=9, rot=None):
        rx, ry, rz = (r, r, r) if isinstance(r, (int, float)) else r
        M = Matrix.Translation(c) @ (rot.to_4x4() if rot is not None else Matrix.Identity(4)) @ Matrix.Diagonal((rx, ry, rz, 1))
        res = bmesh.ops.create_uvsphere(self.bm, u_segments=u, v_segments=v, radius=1.0, matrix=M)
        self._tag(res["verts"], mat)

    def cyl(self, a, b, r0, r1, mat, seg=12, caps=True):
        a, b = Vector(a), Vector(b)
        d = b - a
        L = d.length
        R = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_matrix().to_4x4()
        M = Matrix.Translation((a + b) / 2) @ R
        res = bmesh.ops.create_cone(self.bm, cap_ends=caps, cap_tris=False, segments=seg, radius1=r0, radius2=r1, depth=L, matrix=M)
        self._tag(res["verts"], mat)

    def box(self, c, size, mat, rot=None, bevel=0.0):
        sx, sy, sz = size
        M = Matrix.Translation(c) @ (rot.to_4x4() if rot is not None else Matrix.Identity(4)) @ Matrix.Diagonal((sx, sy, sz, 1))
        res = bmesh.ops.create_cube(self.bm, size=1.0, matrix=M)
        fs = self._tag(res["verts"], mat)
        if bevel > 0:
            edges = {e for f in fs for e in f.edges}
            bmesh.ops.bevel(self.bm, geom=list(edges), offset=bevel, segments=2, affect="EDGES")

    def lathe(self, prof, c, mat, seg=20, sharp=(), rot=None):
        bm2 = bmesh.new()
        lathe("x", prof, seg=seg, sharp=sharp, add_to=bm2)
        M = Matrix.Translation(c) @ (rot.to_4x4() if rot is not None else Matrix.Identity(4))
        bmesh.ops.transform(bm2, matrix=M, verts=bm2.verts)
        me = bpy.data.meshes.new("t")
        bm2.to_mesh(me)
        bm2.free()
        before = len(self.bm.verts)
        self.bm.from_mesh(me)
        bpy.data.meshes.remove(me)
        self.bm.verts.ensure_lookup_table()
        self._tag(list(self.bm.verts)[before:], mat)

    def tube(self, pts, radius, mat, seg=8):
        before = len(self.bm.verts)
        tube("t", pts, radius, seg, bm=self.bm)
        self.bm.verts.ensure_lookup_table()
        self._tag(list(self.bm.verts)[before:], mat)

    def finish(self, name, hard=38, loc=(0, 0, 0)):
        bm = self.bm
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bm.edges.ensure_lookup_table()
        for e in bm.edges:
            if len(e.link_faces) == 2:
                a, b = e.link_faces
                if a.normal.dot(b.normal) < math.cos(math.radians(hard)):
                    e.smooth = False
        for f in bm.faces:
            f.smooth = True
        o = mesh_obj(name, bm, self.mats, smooth=False)
        o.location = loc
        return o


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


def noise(nt, vec, scale, detail=2.0, rough=0.5, dist=0.0):
    n = N(nt, "ShaderNodeTexNoise", noise_dimensions="3D")
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    n.inputs["Distortion"].default_value = dist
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


def wood_material(name, W, grain="x", planks=False, plank_w=4.5, joint_l=50.0, staves=0, detail=False):
    """Long straight fine grain. grain: x / y / z (world-ish axis in object space) or hex (follows each side of the hexagon).
    detail: table wood with visible mitre joints (hex), worn light edges and a strong relief for the normal bake."""
    m, nt, bsdf = mat_base(name)
    tc = N(nt, "ShaderNodeTexCoord")
    sep = N(nt, "ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    vec = tc.outputs["Object"]
    piece = joint = None
    if grain == "hex":
        th = mth(nt, "ARCTAN2", sep.outputs["Y"], sep.outputs["X"])
        s = mth(nt, "FLOOR", mth(nt, "DIVIDE", mth(nt, "ADD", th, 2.0944), 1.0472))
        cz = N(nt, "ShaderNodeCombineXYZ")
        nt.links.new(mth(nt, "MULTIPLY", s, -1.0472), cz.inputs["Z"])
        mp = N(nt, "ShaderNodeMapping")
        nt.links.new(vec, mp.inputs["Vector"])
        nt.links.new(cz.outputs[0], mp.inputs["Rotation"])
        wn = N(nt, "ShaderNodeTexWhiteNoise", noise_dimensions="1D")
        nt.links.new(s, wn.inputs["W"])
        off = N(nt, "ShaderNodeVectorMath", operation="SCALE")
        nt.links.new(wn.outputs["Color"], off.inputs[0])
        off.inputs["Scale"].default_value = 40.0
        ad = N(nt, "ShaderNodeVectorMath", operation="ADD")
        nt.links.new(mp.outputs["Vector"], ad.inputs[0])
        nt.links.new(off.outputs[0], ad.inputs[1])
        vec = ad.outputs[0]
        piece = wn.outputs["Value"]
        if detail:                                       # distance (units) to the nearest mitre joint of the six rail pieces
            fr = mth(nt, "FRACT", mth(nt, "DIVIDE", mth(nt, "ADD", th, 2.0944), 1.0472))
            dang = mth(nt, "MULTIPLY", mth(nt, "MINIMUM", fr, mth(nt, "SUBTRACT", 1.0, fr)), 1.0472)
            rad = mth(nt, "SQRT", mth(nt, "ADD", mth(nt, "MULTIPLY", sep.outputs["X"], sep.outputs["X"]), mth(nt, "MULTIPLY", sep.outputs["Y"], sep.outputs["Y"])))
            jr = ramp(nt, [(0.0, (0.18,) * 3), (0.05, (1.0,) * 3)])
            nt.links.new(mth(nt, "MULTIPLY", dang, rad), jr.inputs["Fac"])
            joint = jr.outputs["Color"]
    elif grain == "y":
        vec = mapping(nt, vec, rot=(0, 0, math.radians(90)))
    elif grain == "z":
        vec = mapping(nt, vec, rot=(0, math.radians(90), 0))

    seam = rnd_v = None
    if planks:
        py = mth(nt, "DIVIDE", sep.outputs["Y"], plank_w)
        idy, fy = mth(nt, "FLOOR", py), mth(nt, "FRACT", py)
        wn1 = N(nt, "ShaderNodeTexWhiteNoise", noise_dimensions="1D")
        nt.links.new(idy, wn1.inputs["W"])
        px = mth(nt, "DIVIDE", mth(nt, "ADD", sep.outputs["X"], mth(nt, "MULTIPLY", wn1.outputs["Value"], joint_l)), joint_l)
        idx, fx = mth(nt, "FLOOR", px), mth(nt, "FRACT", px)
        cz = N(nt, "ShaderNodeCombineXYZ")
        nt.links.new(idx, cz.inputs["X"])
        nt.links.new(idy, cz.inputs["Y"])
        cz.inputs["Z"].default_value = 7.0
        wn2 = N(nt, "ShaderNodeTexWhiteNoise", noise_dimensions="3D")
        nt.links.new(cz.outputs["Vector"], wn2.inputs["Vector"])
        rnd_v = wn2.outputs["Value"]
        off = N(nt, "ShaderNodeVectorMath", operation="SCALE")
        nt.links.new(wn2.outputs["Color"], off.inputs[0])
        off.inputs["Scale"].default_value = 60.0
        add = N(nt, "ShaderNodeVectorMath", operation="ADD")
        nt.links.new(vec, add.inputs[0])
        nt.links.new(off.outputs[0], add.inputs[1])
        vec = add.outputs[0]
        ey = mth(nt, "MULTIPLY", mth(nt, "MINIMUM", fy, mth(nt, "SUBTRACT", 1.0, fy)), plank_w)
        ex = mth(nt, "MULTIPLY", mth(nt, "MINIMUM", fx, mth(nt, "SUBTRACT", 1.0, fx)), joint_l)
        d = mth(nt, "MINIMUM", ey, ex)
        sr = ramp(nt, [(0.0, (0.03,) * 3), (0.07, (1.0,) * 3)])
        nt.links.new(d, sr.inputs["Fac"])
        seam = sr.outputs["Color"]

    fib1 = noise(nt, mapping(nt, vec, (0.035, 1.0, 1.0)), 14.0, 4.0, 0.55)       # visible streaks
    fib2 = noise(nt, mapping(nt, vec, (0.02, 1.0, 1.0)), 70.0, 2.0, 0.5)        # fine fibres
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
    por = noise(nt, mapping(nt, vec, (0.02, 1.0, 1.0)), 60.0, 1.0, 0.5)
    pr = ramp(nt, [(0.55, (W["pore"],) * 3), (0.66, (1.0, 1.0, 1.0))])
    nt.links.new(por, pr.inputs["Fac"])
    col = mulc(nt, col, pr.outputs["Color"])
    if piece is not None:                                  # each rail piece a slightly different tone
        col = mulc(nt, col, mth(nt, "MULTIPLY_ADD", piece, 0.22, 0.89))
    if planks:
        col = mulc(nt, col, mth(nt, "MULTIPLY_ADD", rnd_v, 0.5, 0.75))
        col = mulc(nt, col, seam)
        sc = None
        for rz, sx, sy in ((0.5, 0.15, 2.0), (-1.0, 0.17, 2.4)):
            vor = N(nt, "ShaderNodeTexVoronoi", feature="DISTANCE_TO_EDGE", voronoi_dimensions="3D")
            vor.inputs["Scale"].default_value = 1.0
            nt.links.new(mapping(nt, tc.outputs["Object"], (sx, sy, 1.0), (0, 0, rz)), vor.inputs["Vector"])
            line = ramp(nt, [(0.0, (1.0,) * 3), (0.03, (0.0,) * 3)])
            nt.links.new(vor.outputs["Distance"], line.inputs["Fac"])
            mk2 = ramp(nt, [(0.5, (0.0,) * 3), (0.64, (1.0,) * 3)])
            nt.links.new(noise(nt, mapping(nt, tc.outputs["Object"], (0.07, 0.07, 1.0), (0, 0, rz)), 1.3, 2.0, 0.5), mk2.inputs["Fac"])
            s1 = mth(nt, "MULTIPLY", line.outputs["Color"], mk2.outputs["Color"])
            sc = s1 if sc is None else mth(nt, "ADD", sc, s1)
        col = mulc(nt, col, mth(nt, "MULTIPLY_ADD", sc, 1.1, 1.0))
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
    col = mulc(nt, col, gr.outputs["Color"])
    if joint is not None:
        col = mulc(nt, col, joint)
    if detail:                                           # worn rounded edges: lighter bare wood on convex edges
        wao = N(nt, "ShaderNodeAmbientOcclusion", inside=True)
        wao.inputs["Distance"].default_value = 0.12
        wm = ramp(nt, [(0.55, (1.0,) * 3), (0.95, (0.0,) * 3)])
        nt.links.new(wao.outputs["AO"], wm.inputs["Fac"])
        col = mixc(nt, mth(nt, "MULTIPLY", wm.outputs[0], 0.6), col, tuple(min(v * 1.5 + 0.03, 1.0) for v in W["light"]))
    nt.links.new(col, bsdf.inputs["Base Color"])
    rd = 0.09 if detail else 0.05
    rr = ramp(nt, [(0.35, (W["rough"] - rd,) * 3), (0.65, (W["rough"] + rd,) * 3)])
    nt.links.new(fib2, rr.inputs["Fac"])
    nt.links.new(rr.outputs["Color"], bsdf.inputs["Roughness"])
    normal = None
    if planks:
        h = mth(nt, "MULTIPLY_ADD", rnd_v, 0.02, mth(nt, "MULTIPLY", seam, 0.03))
        b1 = N(nt, "ShaderNodeBump")
        b1.inputs["Strength"].default_value = 1.0
        b1.inputs["Distance"].default_value = 1.0
        nt.links.new(h, b1.inputs["Height"])
        normal = b1.outputs["Normal"]
    b2 = N(nt, "ShaderNodeBump")
    b2.inputs["Strength"].default_value = 0.9 if detail else 0.07
    b2.inputs["Distance"].default_value = 0.02 if detail else 0.01
    hh = mth(nt, "ADD", fib1, stave_h) if stave_h is not None else fib1
    if joint is not None:                                # joints are grooves
        hh = mth(nt, "ADD", hh, mth(nt, "MULTIPLY", joint, 0.9))
    nt.links.new(hh, b2.inputs["Height"])
    if normal is not None:
        nt.links.new(normal, b2.inputs["Normal"])
    nt.links.new(b2.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def metal_material(name, color, rough=0.32, aniso=0.0, radial=False, bump=0.0):
    m, nt, bsdf = mat_base(name)
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = rough
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, mapping(nt, tc.outputs["Object"], (1.0, 1.0, 0.04) if radial else (1, 1, 1)), 40.0, 3.0, 0.6)
    if bump:
        b = N(nt, "ShaderNodeBump")
        b.inputs["Strength"].default_value = bump
        b.inputs["Distance"].default_value = 0.01
        nt.links.new(n, b.inputs["Height"])
        nt.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])
    if aniso:
        bsdf.inputs["Anisotropic"].default_value = aniso
        tg = N(nt, "ShaderNodeTangent", direction_type="RADIAL", axis="Z")
        nt.links.new(tg.outputs["Tangent"], bsdf.inputs["Tangent"])
    tarn = ramp(nt, [(0.35, (0.0,) * 3), (0.7, (1.0,) * 3)])
    nt.links.new(noise(nt, tc.outputs["Object"], 3.0, 3.0, 0.5), tarn.inputs["Fac"])
    nt.links.new(mixc(nt, tarn.outputs["Color"], tuple(v * 0.7 for v in color), color), bsdf.inputs["Base Color"])
    return m


def plain_material(name, color, rough=0.8, emit=None, emit_strength=0.0, metal=0.0, alpha=None):
    m, nt, bsdf = mat_base(name)
    bsdf.inputs["Base Color"].default_value = (*color[:3], 1)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if emit is not None:
        bsdf.inputs["Emission Color"].default_value = (*emit[:3], 1)
        bsdf.inputs["Emission Strength"].default_value = emit_strength
    return m


def stone_material(name, base=(0.30, 0.27, 0.23), scale=0.9, row=3.0):
    """Rough stone blocks with mortar and per-block tone."""
    m, nt, bsdf = mat_base(name)
    tc = N(nt, "ShaderNodeTexCoord")
    br = N(nt, "ShaderNodeTexBrick", offset=0.5, offset_frequency=2, squash=1.0, squash_frequency=2)
    nt.links.new(tc.outputs["Object"], br.inputs["Vector"])
    br.inputs["Scale"].default_value = scale
    br.inputs["Mortar Size"].default_value = 0.025
    br.inputs["Mortar Smooth"].default_value = 0.3
    br.inputs["Bias"].default_value = 0.0
    br.inputs["Brick Width"].default_value = 1.6
    br.inputs["Row Height"].default_value = 0.75
    br.inputs["Color1"].default_value = (*[v * 1.25 for v in base], 1)
    br.inputs["Color2"].default_value = (*[v * 0.7 for v in base], 1)
    br.inputs["Mortar"].default_value = (*[v * 0.45 for v in base], 1)
    wob = noise(nt, tc.outputs["Object"], 2.2, 5.0, 0.6)
    wr = ramp(nt, [(0.3, (0.65, 0.65, 0.62)), (0.75, (1.15, 1.12, 1.05))])
    nt.links.new(wob, wr.inputs["Fac"])
    col = mulc(nt, br.outputs["Color"], wr.outputs["Color"])
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.88
    b = N(nt, "ShaderNodeBump")
    b.inputs["Strength"].default_value = 0.8
    b.inputs["Distance"].default_value = 0.05
    h = mth(nt, "MULTIPLY_ADD", noise(nt, tc.outputs["Object"], 18.0, 5.0, 0.6), 0.4, mth(nt, "MULTIPLY", br.outputs["Fac"], 0.8))
    nt.links.new(h, b.inputs["Height"])
    nt.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def rug_material(name, hw=56.0, hh=43.0):
    """Worn woven rug (object space centred): muted field with a diamond lattice, ochre inner band, indigo border with
    a diamond row, warp/weft fibre noise and traffic wear."""
    m, nt, bsdf = mat_base(name)
    tc = N(nt, "ShaderNodeTexCoord")
    sep = N(nt, "ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    x, y = sep.outputs["X"], sep.outputs["Y"]
    u = mth(nt, "ABSOLUTE", mth(nt, "DIVIDE", x, hw))
    v = mth(nt, "ABSOLUTE", mth(nt, "DIVIDE", y, hh))
    d = mth(nt, "MAXIMUM", u, v)
    along = mth(nt, "GREATER_THAN", v, u)                      # 1 on the long edges (band runs along x)
    sa = mth(nt, "ADD", mth(nt, "MULTIPLY", x, along), mth(nt, "MULTIPLY", y, mth(nt, "SUBTRACT", 1.0, along)))

    def dia(s, t, k_s, k_t, thr):
        fx = mth(nt, "FRACT", mth(nt, "MULTIPLY", s, k_s))
        fy = mth(nt, "FRACT", mth(nt, "MULTIPLY", t, k_t))
        dd = mth(nt, "ADD", mth(nt, "ABSOLUTE", mth(nt, "SUBTRACT", fx, 0.5)), mth(nt, "ABSOLUTE", mth(nt, "SUBTRACT", fy, 0.5)))
        return mth(nt, "LESS_THAN", dd, thr)

    c_field = (0.085, 0.036, 0.028)
    c_field2 = (0.105, 0.045, 0.034)
    c_ochre = (0.15, 0.10, 0.045)
    c_border = (0.035, 0.038, 0.048)
    c_cream = (0.20, 0.17, 0.11)
    c_rust = (0.11, 0.045, 0.03)
    field = mixc(nt, dia(x, y, 0.12, 0.12 * hw / hh * 1.0, 0.36), c_field, c_field2)
    # medallion ring
    xs, ys = mth(nt, "DIVIDE", x, hw * 0.55), mth(nt, "DIVIDE", y, hh * 0.55)
    rr = mth(nt, "ADD", mth(nt, "MULTIPLY", xs, xs), mth(nt, "MULTIPLY", ys, ys))
    ring = mth(nt, "MULTIPLY", mth(nt, "GREATER_THAN", rr, 0.55), mth(nt, "LESS_THAN", rr, 0.8))
    field = mixc(nt, ring, field, c_ochre)
    border_dia = mixc(nt, dia(sa, d, 0.35, 28.0, 0.34), c_border, c_rust)
    stops = [(0.0, field), (0.70, c_cream), (0.725, c_ochre), (0.78, c_ochre), (0.80, c_cream), (0.805, border_dia), (0.93, border_dia), (0.945, c_cream), (0.96, c_border)]
    # piecewise-constant selection by d
    col = field
    for lo, c in ((0.70, c_cream), (0.715, c_ochre), (0.80, c_cream), (0.81, border_dia), (0.935, c_cream), (0.95, c_border)):
        col = mixc(nt, mth(nt, "GREATER_THAN", d, lo), col, c)
    outside = mth(nt, "GREATER_THAN", d, 0.995)
    col = mixc(nt, outside, col, c_border)
    # wear: faded patches + fibre noise
    wear = ramp(nt, [(0.45, (0.0,) * 3), (0.78, (1.0,) * 3)])
    nt.links.new(noise(nt, tc.outputs["Object"], 0.06, 4.0, 0.55), wear.inputs["Fac"])
    grey = (0.16, 0.13, 0.10)
    col = mixc(nt, mth(nt, "MULTIPLY", wear.outputs["Color"], 0.45), col, grey)
    warp = noise(nt, mapping(nt, tc.outputs["Object"], (1.0, 0.12, 1.0)), 60.0, 2.0, 0.55)
    weft = noise(nt, mapping(nt, tc.outputs["Object"], (0.12, 1.0, 1.0)), 60.0, 2.0, 0.55)
    fib = mth(nt, "MULTIPLY_ADD", warp, 0.5, mth(nt, "MULTIPLY", weft, 0.5))
    tone = ramp(nt, [(0.25, (0.72,) * 3), (0.75, (1.12,) * 3)])
    nt.links.new(fib, tone.inputs["Fac"])
    nt.links.new(mulc(nt, col, tone.outputs["Color"]), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 1.0
    bsdf.inputs["Sheen Weight"].default_value = 0.3
    bb = N(nt, "ShaderNodeBump")
    bb.inputs["Strength"].default_value = 0.7
    bb.inputs["Distance"].default_value = 0.01
    nt.links.new(fib, bb.inputs["Height"])
    nt.links.new(bb.outputs["Normal"], bsdf.inputs["Normal"])
    return m


# ----------------------------------------------------------------------------- the table (concept frame)
APO = 30.0                 # outer apothem (60 across flats)
RAIL_W = 5.0
VAULT_APO = APO - RAIL_W   # 25
TOP_T = 3.0                # slab thickness, rail top at z = 0
FELT_Z = -2.5              # vault felt surface
FLOOR_Z = -33.0
BLOCK_W, BLOCK_D = 19.2, 11.5
BLOCK_Y0 = -APO            # station block: outer edge flush with the table edge
BLOCK_Y1 = BLOCK_Y0 + BLOCK_D
TRAY_W, TRAY_D = 9.0, 6.8
HOLD_Y = -27.75            # holder row centre line
TRAY_Y = -23.1             # tray centre
TRAY_FELT_Z = -0.5
SLOT_GAP, SLOT_DEPTH = 0.15, 0.30       # holder: pitch 1.75
SLOT_W = [1.6] * 10                  # ten equal square slots
LINE_T = 0.04              # felt lining thickness
RAIL_POCKET_W, RAIL_POCKET_D, RAIL_POCKET_DEPTH = 7.0, 3.0, 0.6
RING_IN_R = 1.70
RING_FLOOR = -2.30

THEMES = {
    "A": dict(wood=dict(dark=(0.028, 0.012, 0.006), light=(0.115, 0.055, 0.026), hw=0.15, pore=0.5, rough=0.5), felt=(0.010, 0.115, 0.042)),
    "B": dict(wood=dict(dark=(0.30, 0.135, 0.040), light=(0.62, 0.36, 0.13), hw=0.15, pore=0.62, rough=0.5), felt=(0.17, 0.012, 0.028)),
    "C": dict(wood=dict(dark=(0.0050, 0.0034, 0.0024), light=(0.034, 0.022, 0.014), hw=0.15, pore=0.5, rough=0.42), felt=(0.008, 0.020, 0.115)),
}


def side_pt(k, t, r=APO - RAIL_W / 2):
    """World xy + yaw (long axis along the side) of the point at tangent offset t on side k (0 = front, then counter-clockwise)."""
    a = math.radians(-90 + 60 * k)
    n = Vector((math.cos(a), math.sin(a)))
    tau = Vector((-math.sin(a), math.cos(a)))
    p = n * r + tau * t
    return p.x, p.y, a + math.pi / 2


def xform(pts, ang, cx=0.0, cy=0.0):
    c, s = math.cos(ang), math.sin(ang)
    return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]


def vault_outline():
    hp = hex_pts(VAULT_APO)
    notch = [(-BLOCK_W / 2, -VAULT_APO), (-BLOCK_W / 2, BLOCK_Y1), (BLOCK_W / 2, BLOCK_Y1), (BLOCK_W / 2, -VAULT_APO)]
    # hp[5] is the front-left vertex; the notch follows it, then back to hp[0]
    pts = hp[1:] + [hp[0]]          # start at (R,0), go CCW ... end at front-right vertex hp[0]
    # rebuild: hp order CCW: 0 (x+,y-) 1 (x+,0) 2 (x+,y+) 3 (x-,y+) 4 (x-,0) 5 (x-,y-) ; front side runs 5 -> 0
    out = [hp[0], hp[1], hp[2], hp[3], hp[4], hp[5]] + notch
    radii = {i: 0.3 for i in range(6)}   # nearly sharp: the demo's physics uses six straight walls
    radii[7] = 0.25
    radii[8] = 0.25
    return round_poly(out, radii, seg=6)


def felt_cup(name, pts, z0, z1, cx, cy, mat, t=LINE_T):
    o = prism(name, pts, z0, z1, cx, cy, cap_top=False, mats=[mat])
    modifier(o, "SOLIDIFY", thickness=t, offset=-1, use_even_offset=True)
    return o


def cutter(coll, name, pts, z0, z1, cx=0.0, cy=0.0):
    o = prism(name, pts, z0, z1, cx, cy)
    unlink(o)
    coll.objects.link(o)
    o.hide_render = True
    o.display_type = "WIRE"
    return o


# ----------------------------------------------------------------------------- weave + printed mat textures (numpy)
def weave_tile(n=512, threads=16, seed=3):
    """Periodic plain-weave height map (n x n, 0..1) with a little fibre fuzz; tiles seamlessly."""
    rng = np.random.default_rng(seed)
    u = (np.arange(n) + 0.5) / n * threads
    X, Y = np.meshgrid(u, u)
    ix, iy = np.floor(X).astype(int), np.floor(Y).astype(int)
    fx, fy = X - ix, Y - iy
    px = np.sqrt(np.clip(1 - (2 * fx - 1) ** 2, 0, 1))        # thread running along y: round across x
    py = np.sqrt(np.clip(1 - (2 * fy - 1) ** 2, 0, 1))
    h = np.where((ix + iy) % 2 == 0, 0.62 + 0.38 * px, 0.25 + 0.4 * py)
    f = np.fft.fftfreq(n)
    k2 = f[:, None] ** 2 + f[None, :] ** 2
    fuzz = np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * np.exp(-k2 * 900.0)).real
    fuzz /= fuzz.std() + 1e-9
    return np.clip(h + 0.07 * fuzz, 0.0, 1.0).astype(np.float32)


def normal_from_height(h, strength):
    """Tangent-space normal map (RGB 0..1) from a periodic height map."""
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5 * strength
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5 * strength
    n = np.stack([-gx, -gy, np.ones_like(h)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n * 0.5 + 0.5


def np_image(name, rgb, srgb=True, alpha=False):
    """Blender 8-bit image from a float array (h, w, 3): sRGB colour, or Non-Color data (normal maps)."""
    h, w = rgb.shape[:2]
    im = bpy.data.images.new(name, w, h, alpha=False)
    im.colorspace_settings.name = "sRGB" if srgb else "Non-Color"
    rgba = np.concatenate([rgb, np.ones((h, w, 1), rgb.dtype)], -1).astype(np.float32)
    im.pixels.foreach_set(rgba.ravel())
    return im


def save_image(im, path, fmt="JPEG", quality=90):
    """Write an image as is (no view transform) and load the file back (keeps the colour space)."""
    sc = bpy.context.scene
    sc.view_settings.view_transform = "Standard" if im.colorspace_settings.name == "sRGB" else "Raw"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = 0.0
    s = sc.render.image_settings
    s.file_format, s.color_mode, s.quality = fmt, "RGB", quality
    im.save_render(str(path), scene=sc)
    out = bpy.data.images.load(str(path))
    out.colorspace_settings.name = im.colorspace_settings.name
    return out


def srgb_encode(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def zoom_bilinear(a, n):
    """Bilinear upsample of a square array to n x n."""
    m = a.shape[0]
    t = (np.arange(n) + 0.5) / n * m - 0.5
    i0 = np.clip(np.floor(t).astype(int), 0, m - 2)
    w = np.clip(t - i0, 0, 1).astype(np.float32)
    rows = a[i0] * (1 - w)[:, None] + a[i0 + 1] * w[:, None]
    return rows[:, i0] * (1 - w) + rows[:, i0 + 1] * w


RUNES = [    # invented glyphs: strokes (x0, y0, x1, y1) in a box x +-0.5, y +-1
    [(0, -1, 0, 1), (0, 0.9, 0.45, 0.35)],
    [(0, -1, 0, 1), (-0.45, 0.5, 0, 0), (0.45, 0.5, 0, 0)],
    [(-0.4, -1, -0.4, 1), (-0.4, 1, 0.4, 0.3), (0.4, 0.3, -0.4, -0.4)],
    [(-0.4, -1, 0.4, 1), (0.4, -1, -0.4, 1)],
    [(0, -1, 0, 1), (0, 1, 0.45, 0.45), (0.45, 0.45, 0, -0.1)],
    [(-0.4, -1, 0, 0), (0, 0, -0.4, 1), (0, -1, 0, 1)],
    [(-0.4, -1, -0.4, 1), (0.4, -1, 0.4, 1), (-0.4, 0, 0.4, 0.5)],
    [(0, -1, 0, 1), (-0.4, 0.6, 0.4, 0.1), (-0.4, -0.1, 0.4, -0.6)],
    [(-0.4, 1, 0.4, 1), (0, 1, 0, -1), (-0.4, -1, 0.4, -1)],
    [(0, -1, 0.4, 0), (0.4, 0, 0, 1), (0, 1, -0.4, 0), (-0.4, 0, 0, -1)],
    [(-0.4, -1, 0, 1), (0, 1, 0.4, -1), (-0.2, -0.1, 0.2, -0.1)],
]


def seg_dist(x, y, x0, y0, x1, y1):
    """Distance from points (x, y) to the segment (x0, y0)-(x1, y1)."""
    dx, dy = x1 - x0, y1 - y0
    t = np.clip(((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy + 1e-12), 0, 1)
    return np.hypot(x - (x0 + t * dx), y - (y0 + t * dy))


def printed_mat(color, n=4096, ext=29.0):
    """The vault's printed play mat (original design): rune border, compass rose, corner ornaments and a faint coast-line map.
    color = theme felt colour (linear). Returns (sRGB array n x n x 3, rows = +y up). Covers [-ext, ext] on both axes."""
    px = 2 * ext / n
    aa = px * 1.3
    g = (np.arange(n, dtype=np.float32) + 0.5) * px - ext
    X = np.broadcast_to(g[None, :], (n, n))
    Y = np.broadcast_to(g[:, None], (n, n))
    ang6 = np.radians(-90 + 60 * np.arange(6))
    dots = np.stack([X * math.cos(a) + Y * math.sin(a) for a in ang6])
    D = dots.max(0)                                     # hexagon distance (apothem metric)
    K = dots.argmax(0)
    R = np.hypot(X, Y)
    TH = np.arctan2(Y, X)

    def line(d0, w, field=D):
        return 1.0 - smooth(w / 2 - aa, w / 2 + aa, np.abs(field - d0))

    light = np.zeros((n, n), np.float32)
    dark = np.zeros((n, n), np.float32)
    # border bands
    for d0, w in ((24.35, 0.34), (23.75, 0.09), (20.55, 0.09), (20.0, 0.26)):
        light = np.maximum(light, line(d0, w))
    # rune band
    band = (D > 20.9) & (D < 23.4)
    idx = np.nonzero(band)
    xs, ys, ds, ks = X[idx], Y[idx], D[idx], K[idx]
    a_k = ang6[ks]
    t = -np.sin(a_k) * xs + np.cos(a_k) * ys
    P = 1.35
    cell = np.floor(t / P).astype(np.int64)
    a = t - (cell + 0.5) * P
    b = ds - 22.15
    h = (cell * 2654435761 + ks.astype(np.int64) * 40503 + 12345) % 1000003
    gid = h % (len(RUNES) + 3)
    ok = np.abs(t) < (0.577 * ds - 1.1)
    rune = np.zeros(len(xs), np.float32)
    xsx, ysx = 0.30, 0.62
    for j, strokes in enumerate(RUNES):
        sel = (gid == j) & ok
        if not sel.any():
            continue
        dmin = np.full(sel.sum(), 9.0, np.float32)
        for (x0, y0, x1, y1) in strokes:
            dmin = np.minimum(dmin, seg_dist(a[sel], b[sel], x0 * xsx, y0 * ysx, x1 * xsx, y1 * ysx))
        rune[sel] = 1.0 - smooth(0.05 - aa, 0.05 + aa, dmin)
    light[idx] = np.maximum(light[idx], rune)
    # compass rose
    dth = np.abs(((TH - math.pi / 2 + math.pi / 4) % (math.pi / 2)) - math.pi / 4)            # angle to the nearest N/E/S/W direction
    dth2 = np.abs((TH % (math.pi / 2)) - math.pi / 4)                          # to the nearest diagonal
    main = 9.8 * np.clip(1 - dth / 0.30, 0, 1)
    diag = 5.6 * np.clip(1 - dth2 / 0.34, 0, 1)
    star = np.maximum(main, diag)
    sm = np.clip((star - R) / aa * 0.5 + 0.5, 0, 1) * (R > 0.0)
    side = (np.sin(TH * 4) > 0)                                                               # alternate half-points shaded
    light = np.maximum(light, sm * (~side))
    dark = np.maximum(dark, sm * side * 0.85)
    for r0, w in ((1.6, 0.1), (11.4, 0.16), (12.1, 0.07), (4.2, 0.07)):
        light = np.maximum(light, line(r0, w, R) * (0.9 if r0 > 5 else 0.6))
    tick = 1.0 - smooth(0.012, 0.012 + aa / 12.0, np.abs(((TH / (math.pi / 36) + 0.5) % 1.0) - 0.5) * (math.pi / 36))
    major = 1.0 - smooth(0.02, 0.02 + aa / 12.0, np.abs(((TH / (math.pi / 4) + 0.5) % 1.0) - 0.5) * (math.pi / 4))
    ring = (R > 11.4) & (R < 12.1)
    light = np.maximum(light, tick * ring * 0.8)
    light = np.maximum(light, major * ((R > 11.0) & (R < 13.0)) * 0.9)
    # corner ornaments at the six hexagon corners
    for i in range(6):
        va = math.radians(-60 + 60 * i)
        cx, cy = 25.3 * math.cos(va), 25.3 * math.sin(va)
        rx, ry = X - cx, Y - cy
        rr = np.hypot(rx, ry)
        th = np.arctan2(ry, rx)
        orn = np.maximum(line(0.95, 0.09, rr), line(0.25, 0.3, rr))
        spokes = (1.0 - smooth(0.03, 0.03 + aa, np.abs(((th * 3 / math.pi + 0.5) % 1.0) - 0.5) * (math.pi / 3) * rr)) * (rr < 1.35) * (rr > 0.3)
        light = np.maximum(light, np.maximum(orn, spokes) * (rr < 1.6))
    # faint coast-line map between the rose and the border
    rng = np.random.default_rng(7)
    m = 512
    f = np.fft.fftfreq(m)
    k2 = f[:, None] ** 2 + f[None, :] ** 2
    fld = np.fft.ifft2(np.fft.fft2(rng.standard_normal((m, m))) * np.exp(-k2 * 2 * (math.pi * 17) ** 2)).real
    fld = (fld / fld.std()).astype(np.float32)
    gy, gx = np.gradient(fld, 2 * ext / m)
    gm = np.hypot(gx, gy) + 1e-3
    region = smooth(13.5, 16.5, R) * (1.0 - smooth(18.8, 19.6, D))
    land = np.clip(zoom_bilinear(fld, n) * 6.0 + 0.5, 0, 1)
    for lvl, w, al in ((0.0, 0.10, 0.55), (-0.45, 0.05, 0.22), (-0.9, 0.05, 0.14)):
        dist = zoom_bilinear(np.abs(fld - lvl) / gm, n)
        light = np.maximum(light, (1.0 - smooth(w / 2 - aa, w / 2 + aa, dist)) * al * region)
    # compose in linear colour
    c = np.array(color, np.float32)
    ink_l = c * 0.30 + np.array((0.62, 0.50, 0.28), np.float32) * 0.70
    ink_d = c * 0.35
    low = zoom_bilinear(rng.standard_normal((64, 64)).astype(np.float32), n)
    mott = 1.0 + 0.05 * low + 0.045 * (land - 0.5) * region
    col = c[None, None, :] * mott[..., None]
    col = col + (ink_l - col) * (np.clip(light, 0, 1) * 0.82)[..., None]
    col = col + (ink_d - col) * (np.clip(dark, 0, 1) * 0.7)[..., None]
    return srgb_encode(col).astype(np.float32)


def vault_images(theme, tag):
    """(colour image 4096, tiled cloth normal image) of the printed vault mat."""
    col = printed_mat(THEMES[theme]["felt"])
    ci = save_image(np_image(f"mat_{tag}", col), SCRATCH / f"table_{tag}_vault.jpg", "JPEG", 90)
    nrm = normal_from_height(weave_tile(512, 16, 5), 1.4)
    ni = save_image(np_image("mat_normal", nrm, srgb=False), SCRATCH / "vault_weave_normal.png", "PNG")
    return ci, ni


def felt_woven_material(name, color, tile, wear=False, centre=(0.0, 0.0), thread=0.09):
    """Fine woven felt for the tray / pockets / slots: weave height tile mapped by object coordinates, slight nap, optional darker wear in the middle."""
    m, nt, b = mat_base(name)
    tc = N(nt, "ShaderNodeTexCoord")
    sep = N(nt, "ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    sc = 1.0 / (thread * 16)
    cv = N(nt, "ShaderNodeCombineXYZ")
    nt.links.new(mth(nt, "MULTIPLY", sep.outputs["X"], sc), cv.inputs["X"])
    nt.links.new(mth(nt, "MULTIPLY", sep.outputs["Y"], sc), cv.inputs["Y"])
    wt = N(nt, "ShaderNodeTexImage", image=tile, interpolation="Linear")
    nt.links.new(cv.outputs["Vector"], wt.inputs["Vector"])
    hgt = wt.outputs["Color"]
    nap = noise(nt, tc.outputs["Object"], 90.0, 3.0, 0.6)
    wide = noise(nt, tc.outputs["Object"], 2.4, 2.0, 0.5)
    s = mth(nt, "MULTIPLY_ADD", nap, 0.35, wide)
    lo = tuple(v * 0.7 for v in color)
    hi = tuple(min(v * 1.35, 1.0) for v in color)
    rp = ramp(nt, [(0.2, lo), (0.9, hi)])
    nt.links.new(s, rp.inputs["Fac"])
    col = mulc(nt, rp.outputs["Color"], ramp_from(nt, hgt, 0.78, 1.12))      # threads: darker in the gaps
    if wear:
        dx = mth(nt, "SUBTRACT", sep.outputs["X"], centre[0])
        dy = mth(nt, "SUBTRACT", sep.outputs["Y"], centre[1])
        r = mth(nt, "SQRT", mth(nt, "ADD", mth(nt, "MULTIPLY", dx, dx), mth(nt, "MULTIPLY", dy, dy)))
        wr = ramp(nt, [(0.0, (0.62,) * 3), (4.6, (1.0,) * 3)])
        nt.links.new(r, wr.inputs["Fac"])
        col = mulc(nt, col, wr.outputs["Color"])
    ao = N(nt, "ShaderNodeAmbientOcclusion")
    ao.inputs["Distance"].default_value = 0.6
    gr = ramp(nt, [(0.0, (0.4,) * 3), (1.0, (1.0,) * 3)])
    nt.links.new(ao.outputs["AO"], gr.inputs["Fac"])
    nt.links.new(mulc(nt, col, gr.outputs["Color"]), b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.95
    bump = N(nt, "ShaderNodeBump")
    bump.inputs["Strength"].default_value = 1.0
    bump.inputs["Distance"].default_value = 0.012
    nt.links.new(hgt, bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def ramp_from(nt, fac, lo, hi):
    """Colour ramp lo..hi driven by a 0..1 value."""
    r = ramp(nt, [(0.0, (lo,) * 3), (1.0, (hi,) * 3)])
    nt.links.new(fac, r.inputs["Fac"])
    return r.outputs["Color"]



def table_mats(T, simple=False):
    """(wood, wood_leg, wood_beam, felt, steel, felt_tray) materials; simple = flat colours (shadow caster of the room bake)."""
    if simple:
        c = tuple(0.5 * (a + b) for a, b in zip(T["wood"]["dark"], T["wood"]["light"]))
        w = plain_material("t_wood", c, 0.55)
        f = plain_material("t_felt", T["felt"], 1.0)
        return w, w, w, f, plain_material("t_steel", (0.5, 0.5, 0.52), 0.4, metal=1.0), f
    steel = metal_material("steel", (0.78, 0.80, 0.84), rough=0.34, aniso=0.6, radial=True, bump=0.25)
    h = weave_tile(512, 16, 3)
    tile = np_image("weave_h", np.repeat(h[..., None], 3, -1), srgb=False)
    return (wood_material("wood", T["wood"], "hex", detail=True), wood_material("wood_leg", T["wood"], "z", detail=True),
            wood_material("wood_beam", T["wood"], "x", detail=True), felt_woven_material("felt", T["felt"], tile), steel,
            felt_woven_material("felt_tray", T["felt"], tile, wear=True, centre=(0.0, TRAY_Y)))


def build_table(T, simple=False):
    """Rail slab with every recess, felt linings, vault felt, cup rings, apron, legs, stretchers. Returns a dict of the parts."""
    wood, wood_leg, wood_beam, felt, steel, felt_tray = table_mats(T, simple)
    parts = dict(wood=[], wood_base=[], felt=[], vault=[], metal=[])
    # slab: rounded top edge, cut by every recess
    rings = [(1.0, TOP_T * -1), (1.0, -0.55)]
    for ang in (30, 60, 90):
        a = math.radians(ang)
        d = 0.55 * (1 - math.cos(a))
        rings.append(((APO - d) / APO, -0.55 + 0.55 * math.sin(a)))
    slab = loft_hex("slab", APO, rings, mats=[wood])
    coll = bpy.data.collections.new("cutters")
    bpy.context.scene.collection.children.link(coll)
    coll.hide_render = True
    coll.hide_viewport = True
    cutter(coll, "vault", vault_outline(), FELT_Z - 0.12, 1.0)
    lin = []
    # tray pocket (felt inner size exactly 9.0 x 6.8)
    tw, td = TRAY_W + 2 * LINE_T, TRAY_D + 2 * LINE_T
    tray_pts = rrect_pts(tw, td, 0.32 + LINE_T, 7)
    cutter(coll, "tray", tray_pts, TRAY_FELT_Z - LINE_T - 0.1, 1.0, 0, TRAY_Y)
    lin.append(felt_cup("tray_felt", tray_pts, TRAY_FELT_Z - LINE_T, -0.02, 0, TRAY_Y, felt_tray))
    # holder slots
    total = sum(SLOT_W) + SLOT_GAP * (len(SLOT_W) - 1)
    x = -total / 2
    slots = []
    for i, w in enumerate(SLOT_W):
        xc = x + w / 2
        pts = rrect_pts(w + 2 * LINE_T, w + 2 * LINE_T, 0.15 + LINE_T, 4)
        cutter(coll, f"slot{i}", pts, -SLOT_DEPTH - LINE_T - 0.06, 1.0, xc, HOLD_Y)
        lin.append(felt_cup(f"slot_felt{i}", pts, -SLOT_DEPTH - LINE_T, -0.02, xc, HOLD_Y, felt))
        slots.append(dict(i=i, cx=xc, cy=HOLD_Y, w=w, floor=-SLOT_DEPTH))
        x += w + SLOT_GAP
    # rail pockets + cup rings on the five non-front sides
    rings_pos, pockets, ring_objs = [], [], []
    for k in range(1, 6):
        px, py, ang = side_pt(k, -6.0)
        pts = xform(rrect_pts(RAIL_POCKET_W + 2 * LINE_T, RAIL_POCKET_D + 2 * LINE_T, 0.25, 4), ang)
        cutter(coll, f"pocket{k}", pts, -RAIL_POCKET_DEPTH - LINE_T - 0.06, 1.0, px, py)
        lin.append(felt_cup(f"pocket_felt{k}", pts, -RAIL_POCKET_DEPTH - LINE_T, -0.02, px, py, felt))
        pockets.append((px, py, ang))
        cx, cy, _ = side_pt(k, 5.0)
        cutter(coll, f"ring{k}", circle_pts(RING_IN_R + 0.1, 40), -2.55, 1.0, cx, cy)
        prof = [(0, -2.45), (RING_IN_R + 0.1, -2.45), (RING_IN_R + 0.1, 0.0), (RING_IN_R + 0.3, 0.0), (RING_IN_R + 0.3, 0.03), (RING_IN_R + 0.22, 0.05),
                (RING_IN_R + 0.06, 0.05), (RING_IN_R, 0.03), (RING_IN_R, RING_FLOOR + 0.05), (RING_IN_R - 0.05, RING_FLOOR), (0, RING_FLOOR)]
        ring_objs.append(lathe(f"ring{k}", prof, seg=40, sharp=(3, 4, 7, 8), mats=[steel], cx=cx, cy=cy))
        rings_pos.append((cx, cy))
    modifier(slab, "BOOLEAN", operation="DIFFERENCE", solver="EXACT", operand_type="COLLECTION", collection=coll)
    finish_wood(slab, 0.05, 2)
    # vault felt floor (flush against the walls, below the rail top)
    vfelt = prism("vault_felt", vault_outline(), FELT_Z - 0.3, FELT_Z, mats=[felt])
    for v in vfelt.data.vertices:
        v.co.x *= 1.002
        v.co.y *= 1.002
    modifier(vfelt, "BEVEL", width=0.01, segments=2, limit_method="ANGLE", angle_limit=math.radians(35))
    # apron, legs, stretchers
    apron = loft_hex("apron", 27.4, [(1.0, -9.0), (1.0, -TOP_T + 0.2)], mats=[wood])
    finish_wood(apron, 0.1, 2)
    legs = []
    for i in range(6):
        va = math.radians(-60 + 60 * i)
        u = Vector((math.cos(va), math.sin(va), 0))
        v = Vector((-math.sin(va), math.cos(va), 0))
        c = u * 28.9
        bm = bmesh.new()
        top, bot = 1.75, 1.2
        zt, zb = -TOP_T + 0.1, FLOOR_Z
        vt = [bm.verts.new(c + u * su * top + v * sv * top + Vector((0, 0, zt))) for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        vb = [bm.verts.new(c + u * su * bot + v * sv * bot + Vector((0, 0, zb))) for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        bm.faces.new(vt)
        bm.faces.new(vb[::-1])
        for a in range(4):
            b = (a + 1) % 4
            bm.faces.new((vb[a], vb[b], vt[b], vt[a]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        lg = mesh_obj(f"leg{i}", bm, [wood_leg])
        finish_wood(lg, 0.1, 2)
        legs.append(lg)
    beams = []
    for i in range(3):
        b = prism(f"beam{i}", rrect_pts(57.0, 1.7, 0.1, 2), -27.5 + 0.03 * i, -25.7 + 0.03 * i, mats=[wood_beam])
        b.rotation_euler = (0, 0, math.radians(-60 + 60 * i))
        finish_wood(b, 0.08, 2)
        beams.append(b)
    parts["wood"] = [slab]
    parts["wood_base"] = [apron] + legs + beams
    parts["felt"] = lin
    parts["vault"] = [vfelt]
    parts["metal"] = ring_objs
    parts.update(slots=slots, rings=rings_pos, pockets=pockets)
    return parts



# ----------------------------------------------------------------------------- room pieces from the concept
def lamp(name, kind, loc, aim, watts, color, **kw):
    ld = bpy.data.lights.new(name, kind)
    ld.energy = watts
    ld.color = color
    for k, v in kw.items():
        setattr(ld, k, v)
    o = link(bpy.data.objects.new(name, ld))
    o.location = loc
    if aim is not None:
        o.rotation_euler = (Vector(aim) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return o


def box(name, x0, x1, y0, y1, z0, z1, mat, bevel=0.0, side_mat=None):
    o = prism(name, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1, mats=[mat] + ([side_mat] if side_mat else []))
    if side_mat:
        for p in o.data.polygons:
            if abs(p.normal.x) > 0.5:
                p.material_index = 1
    if bevel:
        modifier(o, "BEVEL", width=bevel, segments=2, limit_method="ANGLE", angle_limit=math.radians(35))
        modifier(o, "WEIGHTED_NORMAL", keep_sharp=True)
    return o


def stone_mat(axis, base=(0.30, 0.27, 0.23), scale=0.6):
    m = stone_material(f"stone_{axis}", base, scale)
    nt = m.node_tree
    tc = [n for n in nt.nodes if n.bl_idname == "ShaderNodeTexCoord"][0]
    mp = N(nt, "ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = {"xz": (math.pi / 2, 0, 0), "yz": (math.pi / 2, math.pi / 2, 0)}.get(axis, (0, 0, 0))   # xy = horizontal faces
    for l in list(tc.outputs["Object"].links):
        if l.to_node.bl_idname == "ShaderNodeTexBrick":
            nt.links.new(mp.outputs["Vector"], l.to_socket)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    return m


def char_material():
    """Charred log: black bark with glowing cracks (voronoi edges) and grey ash patches."""
    m, nt, b = mat_base("char")
    tc = N(nt, "ShaderNodeTexCoord")
    vor = N(nt, "ShaderNodeTexVoronoi", feature="DISTANCE_TO_EDGE", voronoi_dimensions="3D")
    vor.inputs["Scale"].default_value = 0.5
    nt.links.new(mapping(nt, tc.outputs["Object"], (0.5, 1.6, 1.6)), vor.inputs["Vector"])
    crack = ramp(nt, [(0.0, (1, 1, 1)), (0.05, (0, 0, 0))])
    nt.links.new(vor.outputs["Distance"], crack.inputs["Fac"])
    mask = ramp(nt, [(0.5, (0, 0, 0)), (0.68, (1, 1, 1))])
    nt.links.new(noise(nt, tc.outputs["Object"], 0.6, 3.0, 0.6), mask.inputs["Fac"])
    glow = mulc(nt, crack.outputs["Color"], mask.outputs["Color"])
    ash = ramp(nt, [(0.55, (0, 0, 0)), (0.75, (1, 1, 1))])
    nt.links.new(noise(nt, tc.outputs["Object"], 2.2, 4.0, 0.6), ash.inputs["Fac"])
    base = mixc(nt, ash.outputs["Color"], (0.012, 0.010, 0.009), (0.12, 0.115, 0.11))
    nt.links.new(base, b.inputs["Base Color"])
    em = mixc(nt, glow, (0, 0, 0), (1.0, 0.28, 0.04))
    nt.links.new(em, b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = 1.2
    b.inputs["Roughness"].default_value = 0.92
    bb = N(nt, "ShaderNodeBump")
    bb.inputs["Strength"].default_value = 0.9
    bb.inputs["Distance"].default_value = 0.15
    nt.links.new(mth(nt, "ADD", noise(nt, tc.outputs["Object"], 3.0, 5.0, 0.6), mth(nt, "MULTIPLY", crack.outputs["Color"], -0.5)) if False else noise(nt, tc.outputs["Object"], 3.0, 5.0, 0.6), bb.inputs["Height"])
    nt.links.new(bb.outputs["Normal"], b.inputs["Normal"])
    return m


def charred_log(name, L, r, seed, mat):
    """Rough log along local X: lumpy radius, a split end, ring-shaped end grain."""
    from mathutils import noise as mn
    rnd = random.Random(seed)
    bm = bmesh.new()
    nl, ns = 16, 14
    rings = []
    for i in range(nl + 1):
        t = i / nl
        x = -L / 2 + L * t
        ring = []
        for k in range(ns):
            a = 2 * math.pi * k / ns
            n = mn.noise(Vector((x * 0.35 + seed, math.cos(a) * 1.2, math.sin(a) * 1.2)))
            rr = r * (1.0 + 0.16 * n + 0.04 * math.sin(a * 3 + seed)) * (1.0 - 0.1 * (t - 0.5) ** 2 * 4)
            if i in (0, nl):
                rr *= 0.97
            ring.append(bm.verts.new((x, rr * math.cos(a), rr * math.sin(a))))
        rings.append(ring)
    for i in range(nl):
        for k in range(ns):
            m = (k + 1) % ns
            bm.faces.new((rings[i][k], rings[i][m], rings[i + 1][m], rings[i + 1][k]))
    for ring, flip in ((rings[0], True), (rings[-1], False)):
        c = bm.verts.new((ring[0].co.x, 0, 0))
        for k in range(ns):
            m = (k + 1) % ns
            bm.faces.new((c, ring[m], ring[k]) if flip else (c, ring[k], ring[m]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return mesh_obj(name, bm, [mat])


def build_barrels(R):
    """Three standing barrels (~90 cm / 41 u tall, 50 cm wide) at the back end of the bar, near the back-right corner. Built at the origin, then moved,
    so the stave texture follows each barrel's own axis."""
    z0 = R["z0"]
    wood = wood_material("barrel", dict(dark=(0.10, 0.055, 0.025), light=(0.30, 0.17, 0.075), hw=0.15, pore=0.6, rough=0.6), "z", staves=20)
    head = wood_material("barrel_head", dict(dark=(0.12, 0.065, 0.03), light=(0.34, 0.2, 0.09), hw=0.15, pore=0.6, rough=0.6), "x")
    iron = metal_material("barrel_iron", (0.24, 0.24, 0.26), rough=0.5, bump=0.4)
    out = []
    for i, (x, y, r, h) in enumerate(((137.0, 135.0, 11.0, 41.0), (137.0, 111.0, 11.0, 41.0), (115.0, 139.0, 9.5, 36.0))):     # (x, y, belly radius, height)
        prof = [(0, 0), (r * 0.84, 0), (r * 0.88, 0.5), (r * 0.97, h * 0.3), (r, h * 0.5), (r * 0.97, h * 0.7), (r * 0.88, h - 0.5), (r * 0.84, h), (r * 0.80, h - 0.6), (r * 0.80, h - 1.1)]
        b = lathe(f"barrel{i}", prof, seg=44, sharp=(1, 7), mats=[wood])
        top = lathe(f"barrel_head{i}", [(r * 0.80, h - 1.1), (r * 0.80, h - 0.65), (0, h - 0.7)], seg=44, mats=[head])
        mb = MB()
        for zf, rr in ((0.09, 0.87), (0.21, 0.955), (0.79, 0.955), (0.91, 0.87)):
            z, rb = h * zf, r * rr
            mb.lathe([(rb - 0.2, z - 0.8), (rb + 0.4, z - 0.8), (rb + 0.55, z - 0.6), (rb + 0.55, z + 0.6), (rb + 0.4, z + 0.8), (rb - 0.2, z + 0.8)], (0, 0, 0), iron, seg=44, sharp=(1, 2, 3, 4))
        for o in (b, top, mb.finish(f"hoops{i}")):
            o.location = (x, y, z0)
            out.append(o)
    return out


def mug(name, x, y, z, mats, yaw=0.0, r=1.9, h=5.5, flip=False):
    """Mug / tankard (12 cm tall by default) standing on z; flip = upside down, its base at z and the rim h below."""
    mb = MB()
    mb.lathe([(0, 0), (r * 0.92, 0), (r, 0.1), (r * 1.04, h), (r * 0.94, h), (r * 0.9, 0.35), (0, 0.35)], (0, 0, 0), mats["body"], seg=20, sharp=(1, 2, 3))
    mb.tube([(r * 1.0, 0, h * 0.78), (r + 1.0, 0, h * 0.8), (r + 1.2, 0, h * 0.35), (r * 0.98, 0, h * 0.2)], 0.25, mats["body"], seg=6)
    o = mb.finish(name)
    o.location = (x, y, z)
    o.rotation_euler = (math.pi if flip else 0.0, 0, yaw)
    return o


def shield_and_sword(x, y, z, s=1.8):
    """Round wooden shield (iron rim and boss, painted quarters, 0.9 m scale) plus a plain sword behind it, hung on the left wall: boss and blade face +x.
    (x, z) = the wall plane / shield centre height, y = along the wall. s scales the 1-unit-model (shield radius 5.4 -> ~10 u = 43 cm)."""
    out = []
    m, nt, b = mat_base("shield_paint")
    tc = N(nt, "ShaderNodeTexCoord")
    sp = N(nt, "ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sp.inputs["Vector"])
    q = mth(nt, "MULTIPLY", mth(nt, "GREATER_THAN", sp.outputs["X"], 0.0), mth(nt, "GREATER_THAN", sp.outputs["Y"], 0.0))
    q2 = mth(nt, "MULTIPLY", mth(nt, "LESS_THAN", sp.outputs["X"], 0.0), mth(nt, "LESS_THAN", sp.outputs["Y"], 0.0))
    qq = mth(nt, "ADD", q, q2)
    wear = noise(nt, tc.outputs["Object"], 6.0, 4.0, 0.6)
    col = mixc(nt, qq, (0.30, 0.05, 0.04), (0.55, 0.45, 0.28))
    col = mixc(nt, mth(nt, "MULTIPLY", wear, 0.5), col, (0.10, 0.06, 0.04))
    nt.links.new(col, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.7
    r = 5.4
    sh = lathe("shield", [(0, 0), (r, 0), (r + 0.1, 0.2), (r * 0.7, 0.9), (r * 0.3, 1.6), (0.0, 1.9)], seg=40, mats=[m])
    rimm = metal_material("shield_iron", (0.24, 0.24, 0.26), rough=0.45, bump=0.4)
    ring = tube("shield_rim", [(r * math.cos(2 * math.pi * k / 40), r * math.sin(2 * math.pi * k / 40), 0.12) for k in range(41)], 0.22, seg=8, mats=[rimm], caps=False)
    boss = lathe("shield_boss", [(0, 1.8), (1.2, 1.7), (1.35, 2.1), (0.9, 2.7), (0.0, 3.0)], seg=24, sharp=(1,), mats=[rimm])
    for o in (sh, ring, boss):
        o.rotation_euler = (0, math.pi / 2, 0)       # local +z (dome) -> +x, into the room
        o.scale = (s, s, s)
        o.location = (x + 0.3, y, z)
        out.append(o)
    # sword: blade, guard, grip, pommel (thin along x), crossed behind the shield
    mbs = MB()
    steel = metal_material("blade", (0.7, 0.72, 0.76), rough=0.3, bump=0.05)
    leath = plain_material("grip", (0.10, 0.05, 0.03), 0.7)
    mbs.box((0, 0, 8.5), (0.22, 0.9, 17.0), steel, bevel=0.05)
    mbs.box((0, 0, -0.3), (0.5, 5.2, 0.5), rimm, bevel=0.05)
    mbs.cyl((0, 0, -0.6), (0, 0, -3.6), 0.28, 0.26, leath, seg=8)
    mbs.sphere((0, 0, -4.0), 0.5, rimm, u=8, v=6)
    sw = mbs.finish("sword")
    sw.scale = (s, s, s)
    sw.location = (x + 0.2, y + 3.5 * s, z - 3.0 * s)
    sw.rotation_euler = (math.radians(-38), 0, 0)    # blade leans toward +y
    out.append(sw)
    return out


def ember_material():
    m, nt, b = mat_base("ember")
    tc = N(nt, "ShaderNodeTexCoord")
    n = noise(nt, tc.outputs["Object"], 3.0, 4.0, 0.6)
    rp = ramp(nt, [(0.4, (0.01, 0.008, 0.007)), (0.55, (0.012, 0.01, 0.01))])
    nt.links.new(n, rp.inputs["Fac"])
    nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
    em = ramp(nt, [(0.60, (0, 0, 0)), (0.72, (1.0, 0.25, 0.03))])
    nt.links.new(noise(nt, tc.outputs["Object"], 1.6, 4.0, 0.65), em.inputs["Fac"])
    nt.links.new(em.outputs["Color"], b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = 0.5
    b.inputs["Roughness"].default_value = 0.9
    return m


LAMP_OFF = {0: (0.0, -4.0), 1: (4.0, 0.0), 2: (-4.0, 0.0), 3: (0.0, 4.0)}      # lantern axis -> light offset from the lantern (into the room)


def lantern(name, x, y, z, axis, br=True):
    """Lantern: black iron cage with a glowing core. axis = wall it hangs on: 0 back, 1 left, 2 right, 3 front (br=False: stands free, no bracket)."""
    iron = plain_material("lantern_iron", (0.012, 0.012, 0.013), 0.45, metal=0.6)
    glow = plain_material("lantern_glow", (1.0, 0.6, 0.2), 0.5, emit=(1.0, 0.58, 0.2), emit_strength=18.0)
    mb = MB()
    mb.box((0, 0, 0), (3.6, 3.6, 0.5), iron, bevel=0.05)
    mb.sphere((0, 0, 3.0), (1.1, 1.1, 2.2), glow, u=10, v=8)
    for sx in (-1, 1):
        for sy in (-1, 1):
            mb.cyl((sx * 1.6, sy * 1.6, 0.2), (sx * 1.6, sy * 1.6, 5.6), 0.12, 0.12, iron, seg=6)
    mb.cyl((0, 0, 5.4), (0, 0, 7.2), 2.4, 0.3, iron, seg=4)
    mb.sphere((0, 0, 7.5), 0.35, iron, u=8, v=6)
    mb.box((0, 0, 5.5), (3.6, 3.6, 0.3), iron, bevel=0.05)
    o = mb.finish(name)
    o.location = (x, y, z - 3.0)
    if not br:
        return [o]
    # bracket to the wall
    if axis == 0:
        b = box(f"{name}_br", x - 0.4, x + 0.4, y, y + 4.0, z + 1.5, z + 2.3, iron)
    elif axis == 1:
        b = box(f"{name}_br", x - 4.0, x, y - 0.4, y + 0.4, z + 1.5, z + 2.3, iron)
    elif axis == 2:
        b = box(f"{name}_br", x, x + 4.0, y - 0.4, y + 0.4, z + 1.5, z + 2.3, iron)
    else:
        b = box(f"{name}_br", x - 0.4, x + 0.4, y - 4.0, y, z + 1.5, z + 2.3, iron)
    return [o, b]


# ----------------------------------------------------------------------------- walls with openings + windows
WALL_T = 6.0         # wall shell thickness (outside the room planes)
WIN_M = 1.6          # stone reveal width around the view opening
# (wall, centre along the wall, width, sill z, head z, columns, rows); open frames (no glass), the view goes to the painted backdrop
# sills at z = 8 (~90 cm above the floor); the two left windows (70 x 120 cm) flank the fireplace at y = 0 with >= 15 u of wall to the chimney breast / mantel
WINDOWS = [("left", -75.0, 32.0, 8.0, 62.0, 2, 2), ("left", 75.0, 32.0, 8.0, 62.0, 2, 2), ("back", -10.0, 70.0, 8.0, 44.0, 3, 1)]


def window_holes():
    """Wall openings per wall name: (a0, a1, z0, z1) incl. the reveal."""
    out = {}
    for wl, c, w, z0, z1, _, _ in WINDOWS:
        out.setdefault(wl, []).append((c - w / 2 - WIN_M, c + w / 2 + WIN_M, z0 - WIN_M, z1 + WIN_M))
    return out


def wall(nm, ax, lo, hi, d0, d1, layers, holes, bevel=0.0):
    """Wall slab (long axis `ax`, depth d0..d1) as boxes around its openings.
    layers = [(suffix, z0, z1, mat)]; holes = [(a0, a1, z0, z1)] (a = coordinate along ax)."""
    out = []
    for suf, za, zb, mat in layers:
        segs, cur = [], lo
        for a0, a1, h0, h1 in sorted(h for h in holes if h[2] < zb and h[3] > za):
            segs.append((cur, a0, za, zb))
            if h0 > za:
                segs.append((a0, a1, za, h0))
            if h1 < zb:
                segs.append((a0, a1, h1, zb))
            cur = a1
        segs.append((cur, hi, za, zb))
        for k, (s0, s1, t0, t1) in enumerate(segs):
            if s1 - s0 < 1e-3 or t1 - t0 < 1e-3:
                continue
            name = f"{nm}_{suf}{k}" if suf else f"{nm}_{k}"
            out.append(box(name, s0, s1, d0, d1, t0, t1, mat, bevel) if ax == "x" else box(name, d0, d1, s0, s1, t0, t1, mat, bevel))
    return out


def came_bar(mb, P, along, norm, a, b, mat):
    """Lead came between two (u, v) points of a window pane: a thin box rotated in the wall plane (depth 0.25, visible width 0.3)."""
    du, dv = b[0] - a[0], b[1] - a[1]
    L = math.hypot(du, dv)
    e1 = (along * du + Vector((0, 0, 1)) * dv) / L
    e3 = e1.cross(norm)
    mb.box(P((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, -2.0), (L + 0.12, 0.25, 0.3), mat, rot=Matrix((e1, norm, e3)).transposed())


def build_windows(R, fm, cm, sx, sy, sxy):
    """Open windows (WINDOWS): stone reveal as deep as the wall, dark timber frame with mullions, diamond lattice of cames (lite: a plain 2 x 2 mullion cross),
    a cool moonlight area lamp outside."""
    out = []
    for i, (wl, c, w, z0, z1, nc, nr) in enumerate(WINDOWS):
        if LITE:
            nc = nr = 2
        left = wl == "left"
        along = Vector((0, 1, 0)) if left else Vector((1, 0, 0))
        norm = Vector((1, 0, 0)) if left else Vector((0, 1, 0))

        def P(u, v, d):                                   # (along the wall, height, depth into the room) -> world
            return Vector((R["x0"] + d, u, v)) if left else Vector((u, R["y1"] - d, v))

        def bx(name, u0, u1, v0, v1, d0, d1, mat, bev=0.0):
            a, b = P(u0, v0, d0), P(u1, v1, d1)
            return box(name, min(a.x, b.x), max(a.x, b.x), min(a.y, b.y), max(a.y, b.y), v0, v1, mat, bev)

        u0, u1, m, h = c - w / 2, c + w / 2, WIN_M, z1 - z0
        jm = sx if left else sy                           # jamb faces look along the wall: the matching stone plane
        out += [bx(f"win_sill{i}", u0 - m, u1 + m, z0 - m, z0, -WALL_T, 1.5, sxy, 0.15), bx(f"win_head{i}", u0 - m, u1 + m, z1, z1 + m, -WALL_T, 0.0, sxy),
                bx(f"win_jamb{i}a", u0 - m, u0, z0, z1, -WALL_T, 0.0, jm), bx(f"win_jamb{i}b", u1, u1 + m, z0, z1, -WALL_T, 0.0, jm)]
        fw, mw, d0, d1 = 1.5, 1.2, -2.8, -1.1             # frame bar width, mullion width, frame depth range
        out += [bx(f"win_frame{i}a", u0, u1, z0, z0 + fw, d0, d1, fm, 0.08), bx(f"win_frame{i}b", u0, u1, z1 - fw, z1, d0, d1, fm, 0.08),
                bx(f"win_frame{i}c", u0, u0 + fw, z0 + fw, z1 - fw, d0, d1, fm, 0.08), bx(f"win_frame{i}d", u1 - fw, u1, z0 + fw, z1 - fw, d0, d1, fm, 0.08)]
        cols = [u0 + w * k / nc for k in range(1, nc)]
        rows = [z0 + h * k / nr for k in range(1, nr)]
        for k, uk in enumerate(cols):
            out.append(bx(f"win_mull{i}_{k}", uk - mw / 2, uk + mw / 2, z0 + fw, z1 - fw, d0, d1, fm, 0.06))
        for k, vk in enumerate(rows):
            out.append(bx(f"win_trans{i}_{k}", u0 + fw, u1 - fw, vk - mw / 2, vk + mw / 2, d0, d1, fm, 0.06))
        ue = [u0 + fw] + [x for uk in cols for x in (uk - mw / 2, uk + mw / 2)] + [u1 - fw]
        ve = [z0 + fw] + [x for vk in rows for x in (vk - mw / 2, vk + mw / 2)] + [z1 - fw]
        mb = None if LITE else MB()
        for pu0, pu1 in ([] if LITE else zip(ue[0::2], ue[1::2])):
            for pv0, pv1 in zip(ve[0::2], ve[1::2]):
                nW, nH = max(1, round((pu1 - pu0) / 5.0)), max(1, round((pv1 - pv0) / 7.5))      # diamonds across / up
                Wd, Hd = (pu1 - pu0) / nW, (pv1 - pv0) / nH
                for k in range(-nW, nH + nW + 1):
                    for sgn in (1, -1):                   # rising / falling diagonals, clipped to the pane
                        t0, t1 = (max(0, -k), min(nW, nH - k)) if sgn > 0 else (max(0, k - nH), min(nW, k))
                        if sgn < 0 and k < 0 or t1 - t0 < 1e-3:
                            continue
                        pt = lambda t: (pu0 + t * Wd, pv0 + (k + sgn * t) * Hd)
                        came_bar(mb, P, along, norm, pt(t0), pt(t1), cm)
        if mb:
            out.append(mb.finish(f"win_came{i}", hard=60))
        lamp(f"window_light{i}", "AREA", P(c, (z0 + z1) / 2, -9.0), P(c, -18.0, 70.0), POWER["window_wide" if w > 40 else "window"], (0.45, 0.6, 1.0), shape="RECTANGLE", size=w, size_y=h * 0.9)
    return out


def stool(name, x, y, leg_m, seat_m):
    zt = -12.5
    seat = prism(f"{name}_seat", circle_pts(6.0, 28), zt - 1.6, zt, x, y, mats=[seat_m])
    modifier(seat, "BEVEL", width=0.25, segments=2, limit_method="ANGLE", angle_limit=math.radians(35))
    objs = [seat]
    for k in range(3):
        a = 2 * math.pi * k / 3 + 0.4
        bm = bmesh.new()
        tube(f"{name}_leg", [(x + 3.8 * math.cos(a), y + 3.8 * math.sin(a), zt - 1.5), (x + 5.2 * math.cos(a), y + 5.2 * math.sin(a), -33.0)], [0.7, 0.55], seg=8, mats=[leg_m], bm=bm)
        objs.append(mesh_obj(f"{name}_leg{k}", bm, [leg_m]))
    return objs


# ----------------------------------------------------------------------------- the tavern (concept frame)
ROOM = dict(x0=-150.0, x1=150.0, y0=-150.0, y1=150.0, z0=-33.0, z1=84.0)   # table centre = origin; ceiling >= 80 above the rail
POWER = dict(chandelier=40000.0, fire=2800.0, fire2=900.0, lantern=2600.0, window=4200.0, window_wide=6500.0)
CHAND_POS = (0.0, 100.0, 50.0)           # visible chandelier (wheel 60 cm, rim 1.8 m above the floor): outside the camera's orbit sphere (radius 75), between the two back tables
FP_Y = 0.0                               # fireplace centre along the left wall (opening faces +x)
FP_W, FP_H, FP_D = 55.0, 41.0, 18.0      # opening width / height (120 x 90 cm) and how far the chimney breast protrudes into the room
FP_HEARTH = 3.0                          # firebox floor / hearth stone height above the room floor
FIRE_POS = (ROOM["x0"] + 14.0, FP_Y, ROOM["z0"] + 14.0)       # main fire lamp = layout.json lights.fire
LITE = False                             # `room --lite`: simpler clutter, set by cmd_room
BAND = dict(r=230.0, a0=55.0, a1=225.0, z0=-55.0, z1=115.0)       # outside backdrop: arc (degrees from +x) around the table, z range
BACKDROP_BAKE_STRENGTH = 1.0             # emission of the backdrop while baking (moonlit sky spills a little light in)
KEY_LIGHT = (0.0, -3.0, 38.0)            # chandelier spot (concept frame) = layout.json lights.chandelier
FIRE_BAKE_STRENGTH = 4.0                 # flame emission while baking (exported with strength 1)


def fire_texture():
    """Emission texture of the flames: u = facing (0 silhouette .. 1 centre), v 0..0.5 body (foot to tip), 0.5..1 core. Colour already holds the soft alpha (drawn additive)."""
    W, H = 64, 256
    img = np.zeros((H, W, 4), np.float32)

    def lerp(stops, t):
        for (p0, c0), (p1, c1) in zip(stops[:-1], stops[1:]):
            if t <= p1:
                f = (t - p0) / max(p1 - p0, 1e-6)
                return [a + (b - a) * f for a, b in zip(c0, c1)]
        return list(stops[-1][1])

    body = [(0.0, (1.0, 0.55, 0.12)), (0.4, (1.0, 0.32, 0.04)), (0.8, (0.9, 0.12, 0.01)), (1.0, (0.5, 0.03, 0.0))]
    core = [(0.0, (1.0, 0.92, 0.65)), (0.5, (1.0, 0.6, 0.2)), (1.0, (1.0, 0.35, 0.08))]
    for j in range(H):
        v = (j + 0.5) / H
        t, stops, a_lo, a_hi, gain = (v * 2, body, 0.04, 0.62, 1.5) if v < 0.5 else ((v - 0.5) * 2, core, 0.25, 1.0, 1.0)
        tip = 1.0 if t < 0.55 else 1.0 - 0.65 * (t - 0.55) / 0.45
        c = lerp(stops, t)
        for i in range(W):
            u = (i + 0.5) / W
            a = (a_lo + (a_hi - a_lo) * u) * tip * gain
            img[j, i] = (min(c[0] * a, 1.0), min(c[1] * a, 1.0), min(c[2] * a, 1.0), 1.0)
    im = bpy.data.images.new("fire_tex", W, H, alpha=False)
    im.pixels.foreach_set(img.ravel())
    p = SCRATCH / "fire_tex.png"
    im.filepath_raw = str(p)
    im.file_format = "PNG"
    im.save()
    return bpy.data.images.load(str(p))


def fire_material(img):
    """Emissive `fire` material (black base, emission = the flame texture)."""
    m, nt, b = mat_base("fire")
    b.inputs["Base Color"].default_value = (0, 0, 0, 1)
    b.inputs["Roughness"].default_value = 1.0
    t = N(nt, "ShaderNodeTexImage", image=img)
    nt.links.new(t.outputs["Color"], b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = 1.0
    return m


def flame_obj(name, h, w, mat, bend=(0.0, 0.0), wob=0.0, seg=12, rows=14, flat=0.85, phase=0.0, v0=0.0, v1=0.5):
    """Curved, tapered teardrop flame, widest low with a curled tip. UV: u = |sin theta| (0 at the silhouette), v = height."""
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    uvs = {}
    rings = []
    for k in range(rows + 1):
        t = k / rows
        if k in (0, rows):                       # poles: base and tip
            cx = 0.0 if k == 0 else bend[0] + wob * math.sin(4.0 + phase)
            cy = 0.0 if k == 0 else bend[1]
            v = bm.verts.new((cx, cy * flat, h * t))
            uvs[v] = (0.5, v0 + (v1 - v0) * t)
            rings.append([v])
            continue
        prof = math.sin(min(1.0, t * 1.9 + 0.05) * math.pi / 2) ** 0.8 * (1 - t) ** 0.75
        ring = []
        for i in range(seg):
            th = 2 * math.pi * i / seg
            r = w * prof * (1.0 + 0.08 * math.sin(th * 3 + phase) * t)
            cx = bend[0] * t ** 2 + wob * math.sin(t * 4.0 + phase) * t
            cy = bend[1] * t ** 2
            v = bm.verts.new((cx + r * math.cos(th), cy + r * math.sin(th) * flat, h * t))
            uvs[v] = (abs(math.sin(th)), v0 + (v1 - v0) * t)
            ring.append(v)
        rings.append(ring)
    for k in range(len(rings) - 1):
        A, B = rings[k], rings[k + 1]
        for i in range(seg):
            j = (i + 1) % seg
            if len(A) == 1:
                bm.faces.new((A[0], B[j], B[i]))
            else:
                bm.faces.new((A[i], A[j], B[0]) if len(B) == 1 else (A[i], A[j], B[j], B[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        for lp in f.loops:
            lp[uvl].uv = uvs[lp.vert]
    o = mesh_obj(name, bm, [mat])
    o.visible_shadow = False
    return o


def build_fire(R, fmat):
    """Hearth on the left wall, opening facing +x: coal bed, charred logs, ember bits, layered flame tongues (material `fire`) and the fire lights.
    Positions are (u along the wall, d depth from the wall). Flames are authored with local x along the wall and y toward the wall, so they turn 90 deg about z.
    Returns (solid objects, flame objects)."""
    z0, wx = R["z0"], R["x0"]
    floor_z = z0 + FP_HEARTH + 0.3
    d0 = FP_D / 2
    P = lambda u, d, z: (wx + d, FP_Y + u, z)
    objs = []
    char = char_material()
    ember = ember_material()
    rnd = random.Random(21)
    mb = MB()
    for i in range(60):
        u, d = rnd.gauss(0, 9.5), d0 + rnd.gauss(0, 3.4)
        if abs(u) > 24 or not 2.0 < d < FP_D - 1.5:
            continue
        s = rnd.uniform(1.0, 2.0)
        mb.sphere(P(u, d, floor_z + 0.5 + rnd.uniform(0, 0.6)), (s * 1.2, s, s * 0.7), ember, u=8, v=5)
    objs.append(mb.finish("coal_bed", hard=60))
    for i, (u, dy, z, r, L, yaw, tilt) in enumerate(((-1.3, 0.8, 3.2, 3.2, 34, 6, 2), (2.6, -2.6, 3.0, 3.0, 31, -9, -3), (-0.6, -0.9, 7.8, 2.8, 29, 3, 4), (9.0, 1.6, 2.6, 2.3, 17, 38, 0))):
        lo = charred_log(f"log{i}", L, r, 3 + i * 5, char)
        lo.location = P(u, d0 - dy, floor_z + z)
        lo.rotation_euler = (0, math.radians(tilt), math.radians(yaw + 90))       # log axis along the wall
        objs.append(lo)
    mb = MB()
    glow = plain_material("ember_bit", (0.1, 0.02, 0.0), 0.7, emit=(1.0, 0.25, 0.03), emit_strength=3.5)
    for i in range(10):
        mb.sphere(P(rnd.uniform(-24, 28), rnd.uniform(2.5, FP_D - 2.0), floor_z + 0.3 + (0.0 if i < 8 else rnd.uniform(0.2, 0.8))), rnd.uniform(0.18, 0.4), glow, u=6, v=4)
    objs.append(mb.finish("ember_bits"))
    # flame tongues: soft outer, orange body, white-yellow core
    rnd = random.Random(8)
    zb = floor_z + 6.0
    flames = []
    tongues = 12
    for i in range(tongues):
        t = (i / (tongues - 1)) * 2 - 1
        u = t * 13.0 + rnd.uniform(-1.2, 1.2)
        dy = rnd.uniform(-2.4, 2.4)
        h = 7.5 + 10.5 * math.exp(-(t / 0.55) ** 2) + rnd.uniform(0, 3.5)
        w = 1.7 + 1.4 * math.exp(-(t / 0.6) ** 2) + rnd.uniform(0, 0.4)
        bend = (rnd.uniform(-2.8, 2.8) - t * 2.2, rnd.uniform(-1.0, 1.4))
        wob = rnd.uniform(0.2, 0.9)
        ph = rnd.uniform(0, 6)
        z_ = zb + rnd.uniform(-1.2, 0.3)
        for k, (hh, ww, v0, v1) in enumerate(((h, w, 0.0, 0.5), (h * 0.8, w * 0.72, 0.0, 0.5), (h * 0.52, w * 0.42, 0.5, 1.0))):
            f = flame_obj(f"tongue{i}_{k}", hh, ww, fmat, bend=(bend[0] * hh / h, bend[1] * hh / h), wob=wob, phase=ph, v0=v0, v1=v1)
            f.location = P(u, d0 - dy, z_ - 0.2 * k)
            f.rotation_euler = (0, 0, math.pi / 2)            # local x (along the wall) -> +y, local y (toward the wall) -> -x
            flames.append(f)
    lamp("fire", "POINT", FIRE_POS, None, POWER["fire"], (1.0, 0.42, 0.12), shadow_soft_size=3.0)
    lamp("fire_up", "POINT", P(0, 10.0, z0 + 20), None, POWER["fire2"], (1.0, 0.5, 0.2), shadow_soft_size=4.0)
    lamp("fire_spill", "AREA", P(0, FP_D + 2.0, z0 + 9), P(0, FP_D + 34.0, z0), 800.0, (1.0, 0.45, 0.14), shape="RECTANGLE", size=40.0, size_y=14.0)
    return objs, flames


def chandelier(x, y, z, R, fmat, s=1.6):
    """Hanging iron wheel with six candles on a chain up to the ceiling; built at 1:1 of a small model and scaled by s (wheel 60 cm, candles 10 cm). Returns (solid object, flame objects)."""
    iron = metal_material("chand_iron", (0.10, 0.10, 0.11), rough=0.5, bump=0.5)
    wax = plain_material("chand_wax", (0.8, 0.72, 0.5), 0.5)
    mb = MB()
    rad = 8.5
    mb.tube([(rad * math.cos(2 * math.pi * k / 32), rad * math.sin(2 * math.pi * k / 32), 0) for k in range(33)], 0.42, iron, seg=8)
    mb.tube([(rad * 0.55 * math.cos(2 * math.pi * k / 24), rad * 0.55 * math.sin(2 * math.pi * k / 24), 0.9) for k in range(25)], 0.25, iron, seg=6)
    flames = []
    for k in range(6):
        a = 2 * math.pi * k / 6 + 0.2
        cx, cy = rad * math.cos(a), rad * math.sin(a)
        mb.tube([(rad * 0.3 * math.cos(a), rad * 0.3 * math.sin(a), 0.9), (cx * 0.8, cy * 0.8, 0.5), (cx, cy, 0.2)], 0.2, iron, seg=6)
        mb.lathe([(0, 0), (1.5, 0), (1.55, 0.2), (1.2, 0.5), (0.5, 0.45), (0.45, 0.2), (0, 0.25)], (cx, cy, 0.3), iron, seg=14, sharp=(2,))
        mb.cyl((cx, cy, 0.5), (cx, cy, 0.5 + 3.0 - k * 0.15), 0.62, 0.6, wax, seg=12)
        mb.sphere((cx, cy, 0.5 + 3.0 - k * 0.15), (0.62, 0.62, 0.18), wax, u=10, v=4)
        flames.append((cx, cy, 3.6 - k * 0.15))
    for k in range(3):
        a = 2 * math.pi * k / 3 + 0.5
        mb.tube([(rad * math.cos(a), rad * math.sin(a), 0.2), (rad * 0.6 * math.cos(a), rad * 0.6 * math.sin(a), 8), (0, 0, 18)], 0.17, iron, seg=5)
    top = (R["z1"] - z + 2.0) / s
    mb.tube([(0, 0, 18), (0, 0, top)], 0.22, iron, seg=5)
    for zz in range(0, int(top - 20), 2):
        mb.sphere((0, 0, 20 + zz), (0.5, 0.2, 0.5), iron, u=6, v=4)
    mb.sphere((0, 0, 18), 0.9, iron, u=8, v=6)
    o = mb.finish("chandelier")
    o.location = (x, y, z)
    o.scale = (s, s, s)
    fl = []
    for i, (cx, cy, cz) in enumerate(flames):
        for kk, (hh, ww, v0, v1) in enumerate(((1.7, 0.36, 0.0, 0.5), (1.0, 0.2, 0.5, 1.0))):
            f = flame_obj(f"chfl{i}{kk}", hh * s, ww * s, fmat, bend=(0.12 * s, 0), seg=10, rows=10, phase=i, v0=v0, v1=v1)
            f.location = (x + cx * s, y + cy * s, z + cz * s)
            fl.append(f)
    lamp("chandelier_flames", "POINT", (x, y, z + 5.0 * s), None, 500.0, (1.0, 0.62, 0.3), shadow_soft_size=3.0)
    return o, fl


def candle(name, x, y, z, fmat, wax):
    """Table candle: wax stub, two flame meshes (material `fire`) and a small warm light. Returns (objects, flames); lite keeps only the light."""
    if LITE:
        lamp(f"{name}_light", "POINT", (x, y, z + 4.5), None, 90.0, (1.0, 0.62, 0.3), shadow_soft_size=0.5)
        return [], []
    mb = MB()
    mb.cyl((0, 0, 0), (0, 0, 3.0), 0.62, 0.6, wax, seg=10)
    mb.sphere((0, 0, 3.0), (0.62, 0.62, 0.18), wax, u=10, v=4)
    o = mb.finish(name)
    o.location = (x, y, z)
    fl = []
    for kk, (hh, ww, v0, v1) in enumerate(((1.7, 0.36, 0.0, 0.5), (1.0, 0.2, 0.5, 1.0))):
        f = flame_obj(f"{name}_fl{kk}", hh, ww, fmat, bend=(0.1, 0), seg=10, rows=10, phase=x, v0=v0, v1=v1)
        f.location = (x, y, z + 3.1)
        fl.append(f)
    lamp(f"{name}_light", "POINT", (x, y, z + 4.5), None, 90.0, (1.0, 0.62, 0.3), shadow_soft_size=0.5)
    return [o], fl


def bar_stool(name, x, y, wood, seat, top=0.2):
    """Tall bar stool: seat top at z = 0.2 (75 cm above the floor), four splayed legs and a foot ring."""
    mb = MB()
    mb.lathe([(0, 0), (5.4, 0), (5.7, 0.35), (5.7, 1.7), (5.0, 2.2), (0, 2.3)], (x, y, top - 2.3), seat, seg=24, sharp=(1, 2, 3))
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        mb.cyl((x + 3.6 * math.cos(a), y + 3.6 * math.sin(a), top - 2.2), (x + 5.8 * math.cos(a), y + 5.8 * math.sin(a), -33.0), 0.75, 0.6, wood, seg=8)
    mb.tube([(x + 4.7 * math.cos(2 * math.pi * k / 20), y + 4.7 * math.sin(2 * math.pi * k / 20), -17.0) for k in range(21)], 0.35, wood, seg=6)
    return mb.finish(name)


BAR = dict(x0=96.0, x1=109.5, y0=-95.0, y1=65.0, flap=35.0, back=138.5)   # right-wall bar: counter front / back / ends, flap start (+y end), back-bar front


def build_bar(R, fmat, beam_m, post_m, mugm, claym):
    """Bar on the right wall (the room lies toward -x). Counter x 96..109.5 (30 cm), y -95..65, top z = 15 (106 cm), panelled front, lift-up flap at the +y end, brass foot rail
    (20 cm), five bar stools, a beam with eight hanging tankards, two lanterns. Behind it a 29 u (64 cm) aisle and the back bar on the wall: cabinet (top 90 cm) carrying four kegs
    on a cradle (brass taps toward the room), three bottle shelves, stacked mugs. Lite: ~8 bottles, no tankards / mugs. Returns (objects, flames)."""
    z0, X1, out = R["z0"], R["x1"], []
    c0, c1, by0, by1, fl, bb = (BAR[k] for k in ("x0", "x1", "y0", "y1", "flap", "back"))
    wd = lambda dk, lt: dict(dark=dk, light=lt, hw=0.15, pore=0.6, rough=0.6)
    body_m = wood_material("bar_body", wd((0.035, 0.02, 0.01), (0.11, 0.065, 0.03)), "x")
    panel_m = wood_material("bar_panel", wd((0.06, 0.034, 0.016), (0.18, 0.10, 0.045)), "z")
    top_y = wood_material("bar_top_y", wd((0.08, 0.045, 0.02), (0.24, 0.14, 0.065)), "y")
    brass = metal_material("brass", (0.62, 0.42, 0.14), rough=0.3, bump=0.05)
    iron = metal_material("keg_iron", (0.24, 0.24, 0.26), rough=0.5, bump=0.4)
    rnd = random.Random(11)
    # counter: carcass, top slab + flap (top at z = 15), raised front panels
    out.append(box("bar_body", c0 + 2.5, c1 - 1.0, by0 + 0.5, fl, z0, 11.4, body_m, 0.2))
    out.append(box("bar_top", c0, c1, by0, fl - 0.3, 11.4, 15, top_y, 0.35))
    out.append(box("bar_flap", c0, c1, fl + 0.3, by1, 11.4, 15, top_y, 0.35))      # nothing under the flap: the barkeeper lifts it and steps through
    n, gap = 6, 1.4
    pw = (fl - by0 - 2.0 - (n + 1) * gap) / n
    for k in range(n):
        y = by0 + 1.0 + gap + k * (pw + gap)
        out.append(box(f"bar_panel{k}", c0 + 2.0, c0 + 2.5, y, y + pw, -27, 8.5, panel_m, 0.12))
    out.append(box("bar_panel_end", c0 + 3.5, c1 - 2.0, by0, by0 + 0.5, -27, 8.5, panel_m, 0.12))
    mb = MB()                                                            # flap fittings: two hinge barrels on the counter side, a pull knob
    for x in (c0 + 3.0, c1 - 7.0):
        mb.cyl((x, fl, 15.25), (x + 3.0, fl, 15.25), 0.45, 0.45, brass, seg=8)
        mb.box((x + 1.5, fl, 15.05), (3.4, 3.0, 0.15), brass)
    mb.sphere((c0 + 1.8, by1 - 4.0, 15.3), 0.6, brass, u=8, v=6)
    out.append(mb.finish("bar_flapfit"))
    # brass foot rail, 20 cm above the floor, on arms from the counter front
    rx, ra, rb = c0 - 4.0, by0 + 6.0, fl - 5.0
    out.append(tube("bar_rail", [(rx, ra, -24.0), (rx, rb, -24.0)], 0.9, seg=10, mats=[brass]))
    mb = MB()
    for y in (-88.0, -50.0, -12.0, 28.0):
        mb.cyl((c0 + 2.0, y, -24.0), (rx, y, -24.0), 0.5, 0.5, brass, seg=8)
    for y in (-88.0, -50.0, -12.0, 28.0, ra, rb):
        mb.sphere((rx, y, -24.0), 1.0, brass, u=8, v=6)
    out.append(mb.finish("bar_railposts"))
    leather = plain_material("bar_seat", (0.09, 0.04, 0.025), 0.7)
    for i, y in enumerate((-86.0, -58.0, -30.0, -2.0, 26.0)):             # 28 u (62 cm) apart, seat edge ~19 cm from the counter edge
        out.append(bar_stool(f"bar_stool{i}", c0 - 14.0, y, post_m, leather))
    # beam over the counter (bottom 1.95 m) hung from the ceiling, tankards on hooks
    out.append(box("bar_hookbeam", c0 + 5.0, c0 + 11.0, -90.0, 56.0, 56, 60.5, beam_m, 0.25))
    for i, y in enumerate((-88.5, 54.5)):
        out.append(box(f"bar_hang{i}", c0 + 7.1, c0 + 8.9, y - 0.9, y + 0.9, 60.5, R["z1"], post_m, 0.05))
    if not LITE:
        mb = MB()
        for i in range(8):
            y, r, h = -80.0 + 17.0 * i, 2.1, 6.2                          # tankard 14 cm tall
            x = c0 + 6.2
            zb = 56.0 - 2.4 - 0.8 * h
            out.append(mug(f"bar_tankard{i}", x, y, zb, mugm if i % 3 else claym, yaw=rnd.uniform(-0.2, 0.2), r=r, h=h))
            mb.tube([(x + r + 0.9, y, 56.0), (x + r + 0.9, y, zb + 0.8 * h + 0.2)], 0.2, iron, seg=5)
        out.append(mb.finish("bar_hooks"))
        for i, (y, mm) in enumerate(((-72.0, mugm), (-44.0, claym), (12.0, mugm))):      # mugs on the counter in front of the stools
            out.append(mug(f"bar_mug{i}", c0 + 4.0, y, 15.0, mm, yaw=0.6 * i + 0.4))
    for i, y in enumerate((-62.0, 14.0)):                                 # two standing lanterns: the warm pool on the counter
        out += lantern(f"lantern_bar{i}", c0 + 6.5, y, 18.0, 0, br=False)
        lamp(f"lantern_bar{i}_light", "POINT", (c0 + 6.5, y, 21.0), None, POWER["lantern"], (1.0, 0.62, 0.28), shadow_soft_size=1.2)
    co, cf = candle("bar_candle", c0 + 6.5, -24.0, 15.0, fmat, plain_material("chand_wax", (0.8, 0.72, 0.5), 0.5))
    out += co
    # back bar: cabinet (top 8 = 90 cm) with a deeper top slab and four front panels
    out.append(box("bar_cab", bb, X1, -88.0, 58.0, z0, 6.4, body_m, 0.2))
    out.append(box("bar_cabtop", bb - 4.5, X1, -89.0, 59.0, 6.4, 8.0, top_y, 0.3))
    pw = (146.0 - 5 * gap) / 4
    for k in range(4):
        y = -88.0 + gap + k * (pw + gap)
        out.append(box(f"bar_cabpanel{k}", bb - 0.5, bb, y, y + pw, -28, 2.5, panel_m, 0.12))
    # four kegs (40 x 55 cm) lie along the wall on a two-rail cradle; the taps sit in the belly and face the room
    # (a keg turned toward the room would stick 25 u into the aisle, so the axis runs along y)
    xc, zc, rk, L = X1 - 9.0, 17.1, 9.0, 25.0
    for k, dx in enumerate((-5.0, 5.0)):
        out.append(box(f"bar_cradle{k}", xc + dx - 1.4, xc + dx + 1.4, -63.0, 57.0, 8.0, 9.6, beam_m, 0.1))
    for k, y in enumerate((-33.0, -3.0, 27.0)):
        out.append(box(f"bar_wedge{k}", xc - 6.0, xc + 6.0, y - 1.7, y + 1.7, 9.6, 14.0, post_m, 0.1))
    keg_w = wood_material("keg", dict(dark=(0.10, 0.055, 0.025), light=(0.30, 0.17, 0.075), hw=0.15, pore=0.6, rough=0.6), "z", staves=16)
    tp = lambda p: (p[0], -p[2], p[1])        # world offset from the keg centre -> keg-local coords (turned -90 deg about x: local z = +y, local y = -z)
    for i, y in enumerate((-48.0, -18.0, 12.0, 42.0)):
        mb = MB()
        mb.lathe([(0, 0), (rk * 0.84, 0), (rk * 0.88, 0.4), (rk * 0.97, L * 0.3), (rk, L * 0.5), (rk * 0.97, L * 0.7), (rk * 0.88, L - 0.4), (rk * 0.84, L), (0, L)], (0, 0, -L / 2), keg_w, seg=32, sharp=(1, 7))
        for zf, rr in ((0.12, 0.88), (0.26, 0.97), (0.74, 0.97), (0.88, 0.88)):
            z, rh = L * zf - L / 2, rk * rr
            mb.lathe([(rh - 0.2, z - 0.5), (rh + 0.3, z - 0.5), (rh + 0.4, z - 0.38), (rh + 0.4, z + 0.38), (rh + 0.3, z + 0.5), (rh - 0.2, z + 0.5)], (0, 0, 0), iron, seg=32, sharp=(1, 2, 3, 4))
        for pts, rad in (([(-rk + 0.6, 0, -1.0), (-rk - 3.0, 0, -1.0)], 0.6), ([(-rk - 3.0, 0, -1.0), (-rk - 3.0, 0, -3.6)], 0.5), ([(-rk - 1.2, 0, -1.0), (-rk - 1.2, 0, 1.8)], 0.28)):
            mb.tube([tp(p) for p in pts], rad, brass, seg=8)               # tap: spout, down-turned nozzle, lever
        mb.sphere(tp((-rk - 1.2, 0, 2.0)), 0.55, brass, u=8, v=6)
        o = mb.finish(f"bar_keg{i}")
        o.rotation_euler = (-math.pi / 2, 0, 0)
        o.location = (xc, y, zc)
        out.append(o)
    # three shelves above the kegs (1.4 / 1.75 / 2.1 m); bottles <= 14 u tall clear the next shelf and the ceiling beams (z 78)
    sz = (30.0, 46.0, 62.0)
    for k, z in enumerate(sz):
        out.append(box(f"bar_shelf{k}", X1 - 8.5, X1, -89.0, 59.0, z, z + 1.2, beam_m, 0.1))
    for k, y in enumerate((-88.0, -51.5, -15.0, 21.5, 58.0)):
        out.append(box(f"bar_upright{k}", X1 - 8.5, X1, y - 0.7, y + 0.7, sz[0], sz[2] + 1.2, post_m, 0.1))
    gl = {n_: plain_material(f"bottle_{n_}", c, 0.7 if n_ == "clay" else 0.12) for n_, c in
          (("green", (0.02, 0.07, 0.03)), ("amber", (0.30, 0.12, 0.02)), ("blue", (0.02, 0.05, 0.22)), ("clear", (0.45, 0.55, 0.50)), ("clay", (0.28, 0.19, 0.11)), ("red", (0.22, 0.03, 0.03)))}
    shapes = {                       # profile(r, h): bottom centre -> up, closed top
        "wine": lambda r, h: [(0, 0), (r, 0), (r + 0.05, 0.5), (r + 0.05, h * 0.58), (r * 0.5, h * 0.74), (r * 0.3, h * 0.84), (r * 0.3, h * 0.96), (r * 0.4, h), (0, h)],
        "flask": lambda r, h: [(0, 0), (r * 0.6, 0), (r * 0.92, h * 0.1), (r, h * 0.32), (r * 0.82, h * 0.58), (r * 0.42, h * 0.78), (r * 0.3, h * 0.84), (r * 0.3, h * 0.96), (r * 0.4, h), (0, h)],
        "jug": lambda r, h: [(0, 0), (r * 0.8, 0), (r, h * 0.15), (r * 1.02, h * 0.45), (r * 0.8, h * 0.75), (r * 0.45, h * 0.86), (r * 0.4, h * 0.97), (r * 0.52, h), (0, h)]}
    kinds = (("wine", "green"), ("wine", "amber"), ("wine", "red"), ("flask", "amber"), ("flask", "clear"), ("flask", "blue"), ("jug", "clay"), ("wine", "green"))
    bms = {}

    def bottle(x, y, z):             # wine 26-31 cm, flasks and jugs 25-28 cm
        sh, mt = rnd.choice(kinds)
        r, h = {"wine": (rnd.uniform(1.5, 1.7), rnd.uniform(12.2, 14.0)), "flask": (rnd.uniform(2.0, 2.4), rnd.uniform(11.4, 12.6)), "jug": (rnd.uniform(2.2, 2.6), rnd.uniform(11.4, 12.6))}[sh]
        if mt not in bms:
            bms[mt] = bmesh.new()
        lathe("b", shapes[sh](r, h), seg=14, cx=x, cy=y, cz=z, add_to=bms[mt])

    mug_y = (-58.0, 6.0, 40.0)                                           # stacked mugs on the lowest shelf
    nb = 0
    for k, z in enumerate(sz):
        y = -80.0
        while y < 56.0 and not (LITE and nb >= 8):
            if LITE or not (k == 0 and any(abs(y - g) < 7.2 for g in mug_y)):
                bottle(X1 - 4.0, y, z + 1.2)
                nb += 1
            y += rnd.uniform(46.0, 56.0) if LITE else rnd.uniform(5.4, 7.4)
    for mt, bm in bms.items():
        out.append(mesh_obj(f"bar_bottle_{mt}", bm, [gl[mt]]))
    if not LITE:
        for i, g in enumerate(mug_y):                                    # two upright mugs and one upside down on their rims
            for s in (-1, 1):
                out.append(mug(f"bar_smug{i}{s + 1}", X1 - 4.0, g + 2.2 * s, sz[0] + 1.2, mugm if s > 0 else claym, yaw=math.pi + rnd.uniform(-0.4, 0.4)))
            out.append(mug(f"bar_smug{i}t", X1 - 4.0, g, sz[0] + 1.2 + 11.0, mugm, yaw=math.pi + rnd.uniform(-0.4, 0.4), flip=True))
    return out, cf


def side_table(name, x, y, zt, wood, r=13.0):
    """Small round table (57 cm), top at zt, three splayed legs."""
    mb = MB()
    mb.lathe([(0, 0), (r, 0), (r + 0.3, 0.3), (r + 0.3, 1.3), (r - 0.7, 1.6), (0, 1.6)], (x, y, zt - 1.6), wood, seg=32, sharp=(1, 2, 3))
    for k in range(3):
        a = 2 * math.pi * k / 3 + 0.5
        mb.cyl((x + 0.45 * r * math.cos(a), y + 0.45 * r * math.sin(a), zt - 1.6), (x + 0.7 * r * math.cos(a), y + 0.7 * r * math.sin(a), -33.0), 1.2, 0.9, wood, seg=8)
    return mb.finish(name)


def plank_table(name, cx, cy, wood, post, L=72.0, D=36.0):
    """Empty plank table (160 x 80 cm, top at z = 1 = 75 cm), long axis along x, with a bench (seat 45 cm) along each long side. Names start with `tab_`."""
    zt, zs, out = 1.0, -12.5, []
    lx, ly = L / 2 - 5.0, D / 2 - 3.2                                     # leg post centres
    out.append(box(f"{name}_top", cx - L / 2, cx + L / 2, cy - D / 2, cy + D / 2, zt - 1.8, zt, wood, 0.2))
    for k, (sx, sy) in enumerate(((-1, -1), (-1, 1), (1, -1), (1, 1))):
        out.append(box(f"{name}_leg{k}", cx + sx * lx - 1.6, cx + sx * lx + 1.6, cy + sy * ly - 1.6, cy + sy * ly + 1.6, -33.0, zt - 1.8, post, 0.1))
    for k, sy in enumerate((-1, 1)):
        out.append(box(f"{name}_str{k}", cx - lx, cx + lx, cy + sy * ly - 0.8, cy + sy * ly + 0.8, -23.0, -21.2, wood, 0.1))             # stretcher
        out.append(box(f"{name}_apr{k}", cx - lx, cx + lx, cy + sy * ly - 0.8, cy + sy * ly + 0.8, zt - 5.8, zt - 1.8, wood, 0.1))      # apron under the top
        by = cy + sy * 24.5
        out.append(box(f"{name}_bench{k}", cx - L / 2 + 1.0, cx + L / 2 - 1.0, by - 5.7, by + 5.7, zs - 1.6, zs, wood, 0.15))
        for j, sx in enumerate((-1, 1)):
            out.append(box(f"{name}_bleg{k}{j}", cx + sx * lx - 0.8, cx + sx * lx + 0.8, by - 4.7, by + 4.7, -33.0, zs - 1.6, post, 0.08))
    return out


def build_door(R, post_m):
    """Plank door (100 x 200 cm) with a timber frame, iron straps and a ring pull on the front wall (behind the player), centred at x = 0. Lite: no straps, ring, plate."""
    y0, z0, out = R["y0"], R["z0"], []
    door_m = wood_material("door", dict(dark=(0.07, 0.04, 0.02), light=(0.20, 0.12, 0.06), hw=0.14, pore=0.7, rough=0.6), "z")
    iron = metal_material("door_iron", (0.16, 0.16, 0.17), rough=0.55, bump=0.4)
    hw, top = 22.5, 58.0
    for k in range(6):                                                       # six planks with thin dark gaps between them
        x = -hw + k * (2 * hw / 6)
        out.append(box(f"door_plank{k}", x + 0.2, x + 2 * hw / 6 - 0.2, y0, y0 + 1.6, z0, top, door_m, 0.08))
    out.append(box("door_gap", -hw, hw, y0, y0 + 0.9, z0, top, plain_material("door_gap", (0.01, 0.008, 0.006), 0.9)))
    for nm, x0, x1 in (("door_jamb_l", -hw - 4, -hw), ("door_jamb_r", hw, hw + 4)):
        out.append(box(nm, x0, x1, y0, y0 + 3.2, z0, top + 4, post_m, 0.2))
    out.append(box("door_lintel", -hw - 6, hw + 6, y0, y0 + 3.6, top, top + 5, post_m, 0.25))
    out.append(box("door_sill", -hw - 3, hw + 3, y0, y0 + 4, z0, z0 + 1.2, post_m, 0.2))
    if LITE:
        return out
    for k, z in enumerate((z0 + 14, top - 14)):                               # strap hinges across the planks
        out.append(box(f"door_strap{k}", -hw + 1, hw - 6, y0 + 1.6, y0 + 2.1, z - 1.3, z + 1.3, iron, 0.1))
    out.append(tube("door_ring", [(hw - 9 + 2.2 * math.cos(a), y0 + 2.6, 15 + 2.2 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 17)], 0.35, mats=[iron]))       # pull at 105 cm
    out.append(box("door_plate", hw - 11, hw - 7, y0 + 1.6, y0 + 2.2, 13, 17, iron, 0.1))
    return out


def build_side(R, fmat, beam_m, post_m, mugm, claym):
    """Furniture and clutter outside the table's orbit: a small round table (candle + mug) with two low stools in each front corner (the left one clear of the fireplace),
    two empty plank tables with benches on the back wall, a firewood stack beside the fireplace, crates and sacks in the back-left corner.
    Lite: no mugs, firewood, crates, sacks (candles keep only their lights)."""
    z0, out, fl = R["z0"], [], []
    wax = plain_material("chand_wax", (0.8, 0.72, 0.5), 0.5)
    for i, (x, y, mm, sts) in enumerate(((-120.0, -115.0, mugm, ((-98.0, -115.0), (-120.0, -138.0))), (126.0, -122.0, claym, ((103.0, -122.0), (126.0, -143.0))))):
        out.append(side_table(f"side_table{i}", x, y, 1.0, beam_m))                  # 75 cm
        co, cf = candle(f"side_candle{i}", x + 3.0, y + 2.0, 1.0, fmat, wax)
        out += co
        fl += cf
        if not LITE:
            out.append(mug(f"side_mug{i}", x - 5.0, y - 3.0, 1.0, mm, yaw=0.5 + i))
        for j, (sx, sy) in enumerate(sts):
            out += stool(f"side_stool{i}{j}", sx, sy, post_m, beam_m)
    out += plank_table("tab_a", -88.0, 108.0, beam_m, post_m) + plank_table("tab_b", 62.0, 108.0, beam_m, post_m)
    if LITE:
        return out, fl
    # firewood stack on the left wall south of the fireplace: logs 35 cm long, axis toward the room, stacked 4-3-2
    logm = plain_material("pile_log", (0.12, 0.075, 0.04), 0.9)
    rnd = random.Random(4)
    mb = MB()
    wx = R["x0"]
    for row, n in enumerate((4, 3, 2)):
        for k in range(n):
            y = FP_Y - 49.0 + (k - (n - 1) / 2) * 4.6 + rnd.uniform(-0.2, 0.2)
            z = z0 + 2.4 + row * 4.0
            ln = rnd.uniform(15.0, 17.5)
            mb.cyl((wx + 0.5, y, z), (wx + 0.5 + ln, y, z), rnd.uniform(2.1, 2.3), rnd.uniform(2.1, 2.3), logm, seg=9)
    out.append(mb.finish("pile_wood"))
    # crates (banded 40 cm boxes, one stacked, one turned) and sacks (~45 cm) in the back-left corner
    crate_m = wood_material("crate", dict(dark=(0.07, 0.04, 0.02), light=(0.20, 0.12, 0.06), hw=0.15, pore=0.6, rough=0.7), "x")
    mb = MB()
    for x, y, z, s, h, yaw in ((-140.5, 136.0, z0, 18.0, 16.0, 0.0), (-140.0, 135.0, z0 + 16.0, 13.0, 12.0, 0.5), (-141.0, 113.0, z0, 16.0, 14.0, 0.2)):
        rot = Matrix.Rotation(yaw, 3, "Z")
        mb.box((x, y, z + h / 2), (s, s, h), crate_m, rot=rot, bevel=0.2)
        for zz in (z + 1.0, z + h - 1.0):
            mb.box((x, y, zz), (s + 0.5, s + 0.5, 1.6), crate_m, rot=rot, bevel=0.1)
    out.append(mb.finish("crate_set"))
    sackm = plain_material("sack", (0.30, 0.24, 0.14), 0.95)
    mb = MB()
    for x, y in ((-142.0, 96.0), (-133.0, 93.0), (-140.0, 86.0)):
        mb.sphere((x, y, z0 + 8.0), (6.2, 6.2, 8.2), sackm, u=12, v=8)
        mb.cyl((x, y, z0 + 14.8), (x, y, z0 + 18.4), 2.8, 1.8, sackm, seg=10)
        mb.sphere((x, y, z0 + 18.8), 2.2, sackm, u=8, v=6)
    out.append(mb.finish("sack_set"))
    return out, fl


# ----------------------------------------------------------------------------- the view outside (painted backdrop)
def outside_image(W=4096, H=1024, seed=7):
    """Painted dusk view for the backdrop band: sRGB array (H, W, 3), row 0 = bottom. Deep blue-violet sky to an amber-rose horizon, streaky clouds, faint stars,
    a moon with halo, layered hills, a pine line, a small village (lit windows, one smoking chimney) and a dark meadow (bottom rows are one flat colour)."""
    rng = np.random.default_rng(seed)
    C = lambda *c: np.array(c, np.float32)
    X = ((np.arange(W, dtype=np.float32) + 0.5) / W)[None, :]
    V = ((np.arange(H, dtype=np.float32) + 0.5) / H)[:, None]
    sky = [(0.0, C(0.97, 0.62, 0.36)), (0.40, C(0.96, 0.52, 0.38)), (0.46, C(0.80, 0.38, 0.45)), (0.56, C(0.50, 0.28, 0.55)), (0.70, C(0.22, 0.17, 0.46)), (0.85, C(0.09, 0.10, 0.31)), (1.0, C(0.04, 0.05, 0.19))]
    img = np.empty((H, W, 3), np.float32)
    for k in range(3):
        img[:, :, k] = np.interp(V[:, 0], [s[0] for s in sky], [s[1][k] for s in sky])[:, None]
    img += (np.exp(-((X - 0.66) / 0.28) ** 2) * np.exp(-((V - 0.41) / 0.09) ** 2))[..., None] * C(0.20, 0.10, 0.02)      # sunset glow
    kx, ky = np.fft.fftfreq(W)[None, :], np.fft.fftfreq(H)[:, None]

    def fnoise(sx, sy):                                      # smooth gaussian random field, correlation lengths sx, sy px
        n = np.fft.ifft2(np.fft.fft2(rng.standard_normal((H, W))) * np.exp(-2.0 * np.pi ** 2 * ((kx * sx) ** 2 + (ky * sy) ** 2))).real
        return ((n - n.mean()) / (n.std() + 1e-9)).astype(np.float32)

    cm = (smooth(0.2, 1.1, fnoise(160, 12)) * smooth(0.40, 0.50, V) * (1.0 - smooth(0.70, 0.92, V)) * 0.55)[..., None]      # long thin clouds
    img[:] = img * (1 - cm) + (C(0.88, 0.45, 0.45) + (C(0.30, 0.22, 0.45) - C(0.88, 0.45, 0.45)) * smooth(0.45, 0.72, V)[..., None]) * cm

    def blob(cx, cy, r, col, a):                             # soft round smudge (halos, smoke, window glow)
        x0, x1, y0, y1 = max(int(cx - 3 * r), 0), min(int(cx + 3 * r) + 1, W), max(int(cy - 3 * r), 0), min(int(cy + 3 * r) + 1, H)
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        w = (a * np.exp(-((xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2) / (r * r)))[..., None]
        sub = img[y0:y1, x0:x1]
        sub[:] = sub * (1 - w) + col * w

    n_st = 450                                               # faint stars in the upper sky
    sx_, sy_ = rng.integers(0, W, n_st), rng.integers(int(0.56 * H), H - 2, n_st)
    sb = rng.uniform(0.2, 0.8, n_st) * smooth(0.56, 0.80, (sy_ + 0.5) / H)
    for dx, dy, wt in ((0, 0, 1.0), (1, 0, 0.3), (-1, 0, 0.3), (0, 1, 0.3), (0, -1, 0.3)):
        np.add.at(img, (sy_ + dy, np.clip(sx_ + dx, 0, W - 1)), C(1.0, 0.96, 0.88) * (sb * wt)[:, None].astype(np.float32))
    mx, my, Rm = 0.82 * W, 0.52 * H, 56.0                    # moon: halo, then disc with faint mottling
    blob(mx, my, 340.0, C(0.55, 0.62, 0.95), 0.12)
    blob(mx, my, 120.0, C(0.60, 0.66, 0.95), 0.35)
    S = 840
    x0, y0 = int(mx) - S // 2, int(my) - S // 2
    yy, xx = np.mgrid[y0:y0 + S, x0:x0 + S].astype(np.float32)
    d = np.hypot(xx + 0.5 - mx, yy + 0.5 - my)
    a = (1.0 - smooth(Rm - 1.5, Rm + 1.5, d))[..., None]
    mott = zoom_bilinear(rng.random((9, 9)).astype(np.float32), S)[..., None]
    sub = img[y0:y0 + S, x0:x0 + S]
    sub[:] = sub * (1 - a) + C(0.97, 0.95, 0.86) * (1 - 0.12 * mott) * (1 - 0.12 * (d / Rm) ** 2)[..., None] * a

    def ridge(base, amps, s):                                # rolling ridge line (v units) per column
        r = np.random.default_rng(s)
        return base + sum(a_ * np.sin(2 * np.pi * f * X[0] + r.uniform(0, 6.28)) for f, a_ in amps).astype(np.float32)

    def layer(h, col, rim=None, depth=0.10):                 # filled silhouette below the ridge, darker toward the bottom, warm rim on top
        dd = h[None, :] - V
        cov = np.clip(dd * H + 0.5, 0.0, 1.0)[..., None]
        c = col * (1.0 - 0.28 * np.clip(dd / depth, 0.0, 1.0)[..., None])
        if rim is not None:
            c = c + rim * np.exp(-np.clip(dd * H, 0.0, None) / 9.0)[..., None]
        img[:] = img * (1 - cov) + c * cov

    layer(ridge(0.415, ((3, .018), (7.3, .009), (17, .004)), 1), C(0.52, 0.35, 0.49), C(0.22, 0.10, 0.02))
    mid = ridge(0.385, ((2.1, .025), (5.7, .012), (13, .006)), 2)
    layer(mid, C(0.33, 0.23, 0.41), C(0.14, 0.07, 0.02))
    near = ridge(0.35, ((1.3, .028), (4.1, .014), (11, .007)), 3)
    layer(near, C(0.19, 0.15, 0.31), C(0.07, 0.035, 0.015))
    crest = ridge(0.31, ((1.7, .02), (5.3, .01), (12, .005)), 4)
    th = np.zeros(W, np.float32)                             # pine line along the crest (px above it), thin where the village stands
    xs = np.arange(W)
    for _ in range(900):
        cx = rng.uniform(0, W)
        if 0.69 < cx / W < 0.81 and rng.random() < 0.85:
            continue
        ht = rng.uniform(14, 40)
        hw = ht * rng.uniform(0.22, 0.32)
        lo, hi = int(max(cx - hw, 0)), int(min(cx + hw, W - 1)) + 1
        s = 1 - np.abs(xs[lo:hi] - cx) / hw
        th[lo:hi] = np.maximum(th[lo:hi], ht * (0.5 * s + 0.5 * np.ceil(s * 4) / 4))
    layer(crest + th / H, C(0.03, 0.04, 0.085))
    layer(crest, C(0.075, 0.08, 0.16))
    for _ in range(14):                                      # far lights on the hill faces
        x = int(rng.integers(0, W))
        y = near[x] * H - rng.uniform(12, 30)
        if y > (crest[x] + th[x] / H) * H + 6:
            blob(x, y, 9.0, C(1.0, 0.6, 0.2), 0.20)
            blob(x, y, 2.2, C(1.0, 0.82, 0.45), 0.9)

    def house(u, wpx, wh, rh, lit, chim=False):              # gabled house on the crest: wall, roof, lit windows (+ chimney); returns the chimney top
        gx = int(u * W)
        base = int(crest[gx] * H) - 3
        x0, x1 = gx - wpx // 2, gx + wpx // 2
        ys, xs_ = np.arange(base, base + wh + rh + 16), np.arange(x0 - 10, x1 + 10)
        YY, XX = ys[:, None], xs_[None, :]
        sub = img[ys[0]:ys[-1] + 1, xs_[0]:xs_[-1] + 1]
        sub[(XX >= x0) & (XX < x1) & (YY < base + wh)] = C(0.14, 0.10, 0.15)
        tt = np.clip((YY - (base + wh)) / rh, 0.0, 1.0)
        sub[(np.abs(XX - gx) <= (wpx / 2 + 4) * (1.0 - tt)) & (YY >= base + wh - 1) & (YY <= base + wh + rh)] = C(0.07, 0.05, 0.10)
        if chim:
            cx = gx + int(wpx * 0.2)
            sub[(XX >= cx) & (XX < cx + 6) & (YY >= base + wh + 2) & (YY <= base + wh + rh + 6)] = C(0.08, 0.06, 0.11)
        for j in range(lit):
            wx, wy = x0 + 8 + j * (wpx // 2 - 2), base + 6
            sub[(XX >= wx) & (XX < wx + 4) & (YY >= wy) & (YY < wy + 7)] = C(1.0, 0.76, 0.38)
            sub += (np.exp(-((XX - wx - 2) ** 2 + (YY - wy - 3) ** 2) / 70.0) * 0.30)[..., None] * C(1.0, 0.55, 0.15)
        return gx + int(wpx * 0.2) + 3, base + wh + rh + 7

    sm = None
    for u, wpx, wh, rh, lit, ch in ((0.700, 54, 26, 22, 1, False), (0.722, 66, 30, 26, 2, True), (0.748, 48, 24, 20, 1, False), (0.772, 60, 28, 24, 2, False),
                                    (0.795, 52, 24, 20, 1, False), (0.350, 56, 26, 22, 1, False)):
        r_ = house(u, wpx, wh, rh, lit, ch)
        sm = r_ if ch else sm
    for i in range(14):                                      # chimney smoke drifting up and right
        blob(sm[0] + i * 4.5 + 5 * math.sin(i * 0.8), sm[1] + i * 13, 6 + i * 2.4, C(0.52, 0.42, 0.58), 0.30 * (1 - i / 14) ** 1.4)
    layer(ridge(0.20, ((2.2, .010), (6.1, .005)), 5), C(0.035, 0.045, 0.085), C(0.02, 0.012, 0.01), depth=0.08)      # meadow in front
    w = np.clip((0.12 - V) / 0.05, 0.0, 1.0)[..., None]
    img[:] = img * (1 - w) + C(0.025, 0.03, 0.05) * w        # bottom rows: one flat colour (silhouette uv target)
    return np.clip(img, 0.0, 1.0)


def build_outside(pic):
    """Backdrop band (cylinder arc around the table, uv = the painted picture, emissive) plus dark silhouettes (fence, three pines) outside the windows.
    One object with two materials while baking; cmd_room swaps both for `baked_outside` (silhouettes use a flat dark pixel of the picture)."""
    B = BAND
    glow, nt, b = mat_base("outside_glow")
    b.inputs["Base Color"].default_value = (0, 0, 0, 1)
    nt.links.new(N(nt, "ShaderNodeTexImage", image=pic).outputs["Color"], b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = BACKDROP_BAKE_STRENGTH
    dark = plain_material("outside_dark", (0.006, 0.008, 0.014), 0.9)
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    n = 120
    cols = []
    for i in range(n + 1):
        th = math.radians(B["a0"] + (B["a1"] - B["a0"]) * i / n)
        x, y = B["r"] * math.cos(th), B["r"] * math.sin(th)
        cols.append((bm.verts.new((x, y, B["z0"])), bm.verts.new((x, y, B["z1"]))))
    for i in range(n):
        f = bm.faces.new((cols[i][0], cols[i][1], cols[i + 1][1], cols[i + 1][0]))       # faces the table
        for lp, uv in zip(f.loops, ((1 - i / n, 0.0), (1 - i / n, 1.0), (1 - (i + 1) / n, 1.0), (1 - (i + 1) / n, 0.0))):
            lp[uvl].uv = uv                                   # u grows to the right as seen from inside
    band = mesh_obj("outside_band", bm, [glow], smooth=False)
    mb = MB()
    for k in range(25):                                       # fence beyond the left wall
        mb.box((-166, -90 + 7 * k, -18), (1.6, 1.6, 30), dark)
    for z in (-12.0, -22.0):
        mb.box((-166, -3.5, z), (1.0, 175.0, 1.4), dark)
    for x, y, h in ((-64.0, 195.0, 78.0), (44.0, 200.0, 66.0), (-200.0, 80.0, 70.0)):
        s = h / 48.0
        mb.lathe([(0, 0), (1.2 * s, 0), (1.2 * s, 12 * s), (9 * s, 12 * s), (2.5 * s, 26 * s), (7 * s, 24 * s), (2.0 * s, 36 * s), (5 * s, 34 * s), (0, 48 * s)], (x, y, -35.0), dark, seg=10)
    sil = mb.finish("outside_sil")
    sil.data.uv_layers.new(name="UVMap").data.foreach_set("uv", np.tile(np.array([0.5, 0.02], np.float32), len(sil.data.loops)))
    only([band, sil])
    bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    o.name = "outside"
    return o


def build_tavern(fmat):
    """Walls with window openings, floor, ceiling, timber, fireplace (left wall), windows, bar (right wall), two back tables, side tables, firewood, crates, barrels, sconces,
    stools, rug, wall shield. Returns (solid objects, flame objects)."""
    R = ROOM
    walnut = dict(dark=(0.045, 0.026, 0.012), light=(0.15, 0.09, 0.04), hw=0.15, pore=0.6, rough=0.6)
    plank = dict(dark=(0.09, 0.055, 0.03), light=(0.26, 0.17, 0.09), hw=0.14, pore=0.7, rough=0.6)
    floor_m = wood_material("floor", plank, "x", planks=True, plank_w=4.6, joint_l=46.0)
    beam_m = wood_material("beam", walnut, "x")
    post_m = wood_material("post", walnut, "z")
    plaster = plain_material("plaster", (0.30, 0.25, 0.18), 0.95)
    sx = stone_mat("xz")
    sy = stone_mat("yz")
    sxy = stone_mat("xy")
    soot = plain_material("soot", (0.012, 0.010, 0.009), 0.9)
    frame_m = wood_material("winframe", dict(dark=(0.025, 0.014, 0.007), light=(0.085, 0.048, 0.024), hw=0.15, pore=0.6, rough=0.6), "x")
    came_m = plain_material("came", (0.02, 0.02, 0.024), 0.6, metal=0.4)
    objs = []
    W0, W1, Y0, Y1 = R["x0"], R["x1"], R["y0"], R["y1"]
    objs.append(box("floor", W0 - 6, W1 + 6, Y0 - 6, Y1 + 6, R["z0"] - 1.0, R["z0"], floor_m))
    objs.append(box("ceiling", W0, W1, Y0, Y1, R["z1"], R["z1"] + 3, beam_m))
    stone_top, plaster_mid = 24.0, 50.0
    holes = window_holes()
    lay = lambda st: [("stone", R["z0"], stone_top, st), ("plaster", stone_top, plaster_mid, plaster), ("plaster_hi", plaster_mid, R["z1"] + 3, plaster)]
    for nm, y0, y1 in (("back", Y1, Y1 + WALL_T), ("front", Y0 - WALL_T, Y0)):
        objs += wall(nm, "x", W0 - WALL_T, W1 + WALL_T, y0, y1, lay(sx), holes.get(nm, []))
    for nm, x0, x1 in (("left", W0 - WALL_T, W0), ("right", W1, W1 + WALL_T)):
        objs += wall(nm, "y", Y0, Y1, x0, x1, lay(sy), holes.get(nm, []))
    # timber: rail beams along the walls at the stone/plaster line (cut at the windows), posts, ceiling beams
    rail = lambda m: [("", stone_top, stone_top + 5, m)]
    objs += wall("beam_back", "x", W0, W1, Y1 - 3, Y1, rail(beam_m), holes.get("back", []), 0.2)
    objs += wall("beam_front", "x", W0, W1, Y0, Y0 + 3, rail(beam_m), [], 0.2)
    objs += wall("beam_left", "y", Y0, Y1, W0, W0 + 3, rail(post_m), holes.get("left", []), 0.2)
    objs += wall("beam_right", "y", Y0, Y1, W1 - 3, W1, rail(post_m), [], 0.2)
    for i, x in enumerate((-150, -80, 31, 150)):       # back posts: corners, left of and right of the wide window
        objs.append(box(f"post_b{i}", x - 3, x + 3, Y1 - 4, Y1, R["z0"], R["z1"], post_m, 0.2))
    for i, y in enumerate((-150, -112, 112, 150)):     # left posts: clear of the windows (+-75) and the fireplace (0); right posts clear of the bar / barrels
        objs.append(box(f"post_l{i}", W0, W0 + 4, y - 3, y + 3, R["z0"], R["z1"], post_m, 0.2))
    for i, y in enumerate((-150, -112, 80, 150)):
        objs.append(box(f"post_r{i}", W1 - 4, W1, y - 3, y + 3, R["z0"], R["z1"], post_m, 0.2))
    for i, y in enumerate((-108, -54, 0, 54, 108)):
        objs.append(box(f"cbeam{i}", W0, W1, y - 4, y + 4, R["z1"] - 6, R["z1"], beam_m, 0.3))
    # worn woven rug under the table
    rug = prism("rug", rrect_pts(112.0, 86.0, 5.0, 5), R["z0"], R["z0"] + 0.18, mats=[rug_material("rug", 56.0, 43.0)])
    rug.location = (0, -6, 0)
    modifier(rug, "BEVEL", width=0.06, segments=1, limit_method="ANGLE", angle_limit=math.radians(35))
    objs.append(rug)
    # fireplace on the left wall at y = FP_Y, opening (55 x 41 u = 120 x 90 cm) facing +x: jambs, chimney breast 18 deep, mantel at z = 28 (1.35 m), a narrower chimney up
    # to the ceiling, hearth stone in front. Stone faces: normal x -> yz brick plane (sy), the rest xz (sx); the breast keeps all its faces (rule fp_*, no keep())
    wx, zt, hw = W0, R["z1"], FP_W / 2
    xf, hz, zo, zm = wx + FP_D, R["z0"] + FP_HEARTH, R["z0"] + FP_HEARTH + FP_H, 28.0       # breast front, firebox floor, opening top, mantel top
    stone = lambda nm, x1, y0, y1, z0_, z1_, m=sx, b=0.15: box(nm, wx, x1, FP_Y + y0, FP_Y + y1, z0_, z1_, m, b, side_mat=sy)
    objs += [stone("fp_jamb_a", xf, -hw - 10, -hw, R["z0"], zo), stone("fp_jamb_b", xf, hw, hw + 10, R["z0"], zo),
             stone("fp_breast", xf, -hw - 10, hw + 10, zo, zm - 2.2), stone("fp_chimney", wx + 13.0, -30.0, 30.0, zm - 2.2, zt),
             stone("fp_hearth", wx + 34.0, -38.0, 38.0, R["z0"], hz, sxy, 0.2)]
    objs.append(box("fp_mantel", wx, xf + 4.0, FP_Y - 42.0, FP_Y + 42.0, zm - 2.2, zm, beam_m, 0.3))
    for k, sg in enumerate((-1, 1)):
        objs.append(box(f"fp_corbel{k}", xf, xf + 3.2, FP_Y + sg * 36.0 - 2.0, FP_Y + sg * 36.0 + 2.0, zm - 6.5, zm - 2.2, beam_m, 0.2))
    objs.append(box("fp_back", wx - 0.1, wx + 0.5, FP_Y - hw, FP_Y + hw, hz, zo, soot))                        # soot lining of the firebox
    objs.append(box("fp_floor", wx, xf, FP_Y - hw, FP_Y + hw, hz, hz + 0.3, soot))
    objs.append(box("fp_lining_a", wx, xf, FP_Y - hw, FP_Y - hw + 0.4, hz, zo, soot))
    objs.append(box("fp_lining_b", wx, xf, FP_Y + hw - 0.4, FP_Y + hw, hz, zo, soot))
    solids, flames = build_fire(R, fmat)
    objs += solids
    objs += build_barrels(R)
    objs += build_windows(R, frame_m, came_m, sx, sy, sxy)
    mugm = dict(body=metal_material("mug_pewter", (0.7, 0.7, 0.72), rough=0.3, bump=0.1))
    claym = dict(body=plain_material("mug_clay", (0.22, 0.12, 0.07), 0.6))
    bo, bf = build_bar(R, fmat, beam_m, post_m, mugm, claym)
    so, sf = build_side(R, fmat, beam_m, post_m, mugm, claym)
    objs += bo + so
    # front door + wall sconce lanterns at 1.7 m (axis = wall: 0 back, 1 left, 2 right, 3 front; two flank the door)
    objs += build_door(R, post_m)
    for i, (x, y, z, ax) in enumerate(((-62.0, Y1 - 4, 44.0, 0), (49.0, Y1 - 4, 44.0, 0), (W0 + 4, -130.0, 44.0, 1), (W0 + 4, 130.0, 44.0, 1), (W1 - 4, -130.0, 44.0, 2),
                                       (-44.0, R["y0"] + 4, 44.0, 3), (44.0, R["y0"] + 4, 44.0, 3))):
        objs += lantern(f"lantern{i}", x, y, z, ax)
        dx, dy = LAMP_OFF[ax]
        lamp(f"lantern{i}_light", "POINT", (x + dx, y + dy, z), None, POWER["lantern"], (1.0, 0.62, 0.28), shadow_soft_size=1.2)
    for i, (x, y) in enumerate(((-80, -24), (-84, 28))):           # two low stools by the table, outside its orbit
        objs += stool(f"stool{i}", x, y, post_m, beam_m)
    objs += shield_and_sword(wx + 13.0, FP_Y, 45.0)       # on the chimney above the mantel, facing +x
    ch, chf = chandelier(*CHAND_POS, R, fmat)
    objs.append(ch)
    return objs, flames + chf + bf + sf


def room_lights():
    """The lights of the bake (the chandelier spot is the demo's key light too, see layout.json)."""
    w = bpy.data.worlds.new("w")
    bpy.context.scene.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.06, 0.09, 1.0)
    w.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6
    lamp("chandelier", "SPOT", KEY_LIGHT, (0, 0, 0), POWER["chandelier"], (1.0, 0.72, 0.46), spot_size=math.radians(92), spot_blend=0.8, shadow_soft_size=3.0)
    lamp("floor_fill", "AREA", (0, -95.0, -4.0), (0, -5.0, -16.0), 9000.0, (1.0, 0.68, 0.42), shape="RECTANGLE", size=70.0, size_y=26.0)
    lamp("floor_fill_back", "AREA", (0, 100.0, 0.0), (0, 40.0, -20.0), 5000.0, (1.0, 0.68, 0.42), shape="RECTANGLE", size=90.0, size_y=26.0)
    for i, x in enumerate((-75.0, 75.0)):
        lamp(f"corner_lamp{i}", "POINT", (x, -55.0, 40.0), None, 5200.0, (1.0, 0.68, 0.38), shadow_soft_size=3.0)
    washes = ((-122, -110), (-122, -40), (-122, 40), (-122, 110), (122, -118), (122, 112),                 # soft wall washes ~28 from the walls so no side goes black
              (-90, -122), (0, -122), (90, -122), (-105, 122), (60, 122))                                   # (the fireplace wall also gets the fire lamps, the right wall the bar lights)
    for i, (x, y) in enumerate(washes):
        lamp(f"wash{i}", "POINT", (x, y, 48.0), None, 7000.0, (1.0, 0.66, 0.36), shadow_soft_size=4.0)
    c0 = BAR["x0"]
    for i, y in enumerate((-62.0, -5.0, 50.0)):                                                              # warm pool on the counter, between the lanterns and the tankard beam
        lamp(f"bar_pool{i}", "POINT", (c0 + 4.0, y, 36.0), None, 5200.0, (1.0, 0.64, 0.34), shadow_soft_size=3.0)
    for i, y in enumerate((-55.0, 20.0)):                                                                    # aisle: lights the bottle shelves and the keg taps from the front
        lamp(f"bar_back{i}", "POINT", (BAR["x1"] + 12.0, y, 50.0), None, 4500.0, (1.0, 0.62, 0.32), shadow_soft_size=3.0)
    lamp("chandelier_wide", "AREA", (0, -12.0, 34.0), (0, 0.0, -6.0), 2500.0, (1.0, 0.75, 0.5), shape="DISK", size=30.0)


# ----------------------------------------------------------------------------- baking pipeline
def only(objs):
    """Select exactly these objects (the first becomes active)."""
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def fix_slots(me):
    """Booleans leave empty material slots (the cutters have none): faces of an empty slot take the first real material."""
    mats = list(me.materials)
    real = [m for m in mats if m is not None]
    if len(real) == len(mats) or not real:
        return
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", mi)
    remap = np.array([real.index(m) if m is not None else 0 for m in mats], np.int32)
    me.polygons.foreach_set("material_index", remap[np.minimum(mi, len(mats) - 1)])
    me.materials.clear()
    for m in real:
        me.materials.append(m)


def finalize(o, keep=None):
    """Apply modifiers, store local coords in the point attribute `oco`, move the mesh to world space, drop faces nobody sees.
    keep: normal -> bool for shell boxes (only the faces facing into the room stay); else downward faces below camera height go."""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    old = o.data
    o.modifiers.clear()
    o.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    fix_slots(me)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    at = me.attributes.new("oco", "FLOAT_VECTOR", "POINT")
    at.data.foreach_set("vector", co)
    me.transform(o.matrix_world)
    o.matrix_world = Matrix.Identity(4)
    bm = bmesh.new()
    bm.from_mesh(me)
    bad = []
    for f in bm.faces:
        n, c = f.normal, f.calc_center_median()
        if keep is not None:
            if not keep(n):
                bad.append(f)
        elif n.z < -0.6 and c.z < 12.0:
            bad.append(f)
    if bad:
        bmesh.ops.delete(bm, geom=bad, context="FACES")
    bm.to_mesh(me)
    bm.free()
    return o


def freeze_material(m, done):
    """Object texture coordinates -> the frozen `oco` attribute, so the material survives joining objects."""
    if m is None or m.name in done or not m.use_nodes:
        return
    done.add(m.name)
    nt = m.node_tree
    attr = None
    for tc in [n for n in nt.nodes if n.bl_idname == "ShaderNodeTexCoord"]:
        for l in list(tc.outputs["Object"].links):
            if attr is None:
                attr = N(nt, "ShaderNodeAttribute", attribute_name="oco", attribute_type="GEOMETRY")
            to = l.to_socket
            nt.links.remove(l)
            nt.links.new(attr.outputs["Vector"], to)


def uv_area(me):
    """Total UV area of the active layer."""
    n = len(me.loops)
    uv = np.empty(n * 2, np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2).astype(np.float64)
    ls = np.empty(len(me.polygons), np.int32)
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    pol = np.repeat(np.arange(len(ls)), lt)
    idx = np.arange(n)
    nxt = ls[pol] + (idx - ls[pol] + 1) % lt[pol]
    cr = uv[idx, 0] * uv[nxt, 1] - uv[nxt, 0] * uv[idx, 1]
    return float(np.abs(np.bincount(pol, weights=cr, minlength=len(ls))).sum() * 0.5), uv


def unwrap(items, name, margin=0.003, shape="AABB"):
    """items = [(obj, density)]. Smart UV per object, scaled to its relative texel density, joined and packed into one atlas square."""
    for o, d in items:
        me = o.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        only([o])
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(70), island_margin=0.0, scale_to_bounds=False)
        bpy.ops.object.mode_set(mode="OBJECT")
        ua, uv = uv_area(me)
        wa = sum(p.area for p in me.polygons)
        k = d / math.sqrt(max(ua, 1e-12) / max(wa, 1e-12))
        me.uv_layers.active.data.foreach_set("uv", (uv * k).astype(np.float32).ravel())
        me.update()
    objs = [o for o, _ in items]
    only(objs)
    bpy.ops.object.join()
    j = bpy.context.view_layer.objects.active
    j.name = name
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, margin=margin, shape_method=shape, scale=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    return j


def setup_cycles(samples):
    """Cycles on the best GPU (OptiX, CUDA, else CPU). Returns the device name."""
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    c = sc.cycles
    c.samples = samples
    c.use_denoising = False
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces = 12, 4, 4, 4
    c.sample_clamp_indirect = 10.0
    c.device = "CPU"
    used = "CPU"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                c.device = "GPU"
                used = kind
                break
        except Exception:
            continue
    return used


def bake(obj, size, kind, filt, name):
    """Bake `kind` of the joined atlas object into a new float image (every material gets the image as its active target)."""
    img = bpy.data.images.new(name, size, size, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Linear Rec.709"
    for m in obj.data.materials:
        nt = m.node_tree
        t = N(nt, "ShaderNodeTexImage", image=img)
        nt.nodes.active = t
    only([obj])
    bpy.ops.object.bake(type=kind, pass_filter=filt, margin=6, margin_type="EXTEND", use_clear=True)
    ua, _ = uv_area(obj.data)
    wa = sum(p.area for p in obj.data.polygons)
    log(f"{name}: average texel density {size * math.sqrt(ua / wa):.1f} px/unit over {wa:.0f} unit2")
    return img


def save_jpeg(img, path, transform="Standard", exposure=0.0, quality=92):
    """Save a float image through the scene's view transform as JPEG and reload it as an sRGB image."""
    sc = bpy.context.scene
    sc.view_settings.view_transform = transform
    sc.view_settings.look = "None"
    sc.view_settings.exposure = exposure
    sc.display_settings.display_device = "sRGB"
    s = sc.render.image_settings
    s.file_format, s.quality, s.color_mode = "JPEG", quality, "RGB"
    img.save_render(str(path), scene=sc)
    out = bpy.data.images.load(str(path))
    out.colorspace_settings.name = "sRGB"
    return out


def tex_material(name, img, rough=1.0, metal=0.0):
    """Principled material with an albedo image (what the glTF exporter turns into a PBR material)."""
    if name in bpy.data.materials:                         # the procedural source material keeps the plain name until now
        bpy.data.materials[name].name = name + "_proc"
    m, nt, b = mat_base(name)
    if img is not None:
        t = N(nt, "ShaderNodeTexImage", image=img)
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m


def set_single_material(o, mat):
    """Replace every slot of o by one material."""
    me = o.data
    me.materials.clear()
    me.materials.append(mat)
    idx = np.zeros(len(me.polygons), np.int32)
    me.polygons.foreach_set("material_index", idx)


def stamp_glb(path):
    """Writes copyright, licence and source into the .glb's asset block (only the JSON chunk is rewritten, the binary chunk is copied unchanged)."""
    data = Path(path).read_bytes()
    magic, version, _ = struct.unpack_from("<4sII", data, 0)
    size, kind = struct.unpack_from("<I4s", data, 12)
    if magic != b"glTF" or version != 2 or kind != b"JSON":
        sys.exit(f"{path} is not a glTF 2 binary")
    doc = json.loads(data[20:20 + size].decode("utf-8"))
    doc["asset"].update(copyright=COPYRIGHT, extras={"licence": LICENCE, "source": REPO_URL})
    text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    text += b" " * (-len(text) % 4)
    rest = data[20 + size:]
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest)) + struct.pack("<I4s", len(text), b"JSON") + text + rest)


def export_glb(objs, path, normals=True, jpeg_quality=92):
    """Binary glTF, +Y up, modifiers applied, no cameras / lights, images embedded. Meshes are moved to the contract frame first."""
    for o in objs:
        o.data.transform(Matrix.Translation(SHIFT))
    only(objs)
    props = bpy.ops.export_scene.gltf.get_rna_type().properties
    want = dict(filepath=str(path), export_format="GLB", use_selection=True, export_apply=True, export_yup=True, export_cameras=False,
                export_lights=False, export_image_format="AUTO", export_jpeg_quality=jpeg_quality, export_materials="EXPORT",
                export_texcoords=True, export_normals=normals, export_tangents=False, export_extras=False, export_animations=False)
    bpy.ops.export_scene.gltf(**{k: v for k, v in want.items() if k in props})
    for o in objs:
        o.data.transform(Matrix.Translation(-SHIFT))
    stamp_glb(path)
    return Path(path).stat().st_size


def tri_count(objs):
    return sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in objs)


def log(*a):
    print("[tavern3d]", *a, flush=True)


# ----------------------------------------------------------------------------- table command
TABLE_DENS = {"slab": 1.0, "apron": 0.8, "leg": 1.0, "beam": 0.6, "tray_felt": 3.0, "slot_felt": 2.0, "pocket_felt": 1.5}


def dens_of(name):
    for k, v in TABLE_DENS.items():
        if name.startswith(k):
            return v
    return 1.0


def table_keep_cull(o):
    """Faces that can never be seen: undersides and the caps buried in the slab."""
    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bad = [f for f in bm.faces if f.normal.z < -0.95 or (f.normal.z > 0.95 and -3.05 < f.calc_center_median().z < -2.5)]
    if bad:
        bmesh.ops.delete(bm, geom=bad, context="FACES")
    bm.to_mesh(me)
    bm.free()


def pbr_material(name, color=None, normal=None, mr=None, rough=1.0, metal=0.0, normal_strength=1.0, normal_repeat=None):
    """Principled material with colour / normal / metallic-roughness images (what the glTF exporter turns into PBR textures)."""
    if name in bpy.data.materials:
        bpy.data.materials[name].name = name + "_proc"
    m, nt, b = mat_base(name)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if color is not None:
        nt.links.new(N(nt, "ShaderNodeTexImage", image=color).outputs["Color"], b.inputs["Base Color"])
    if normal is not None:
        t = N(nt, "ShaderNodeTexImage", image=normal)
        if normal_repeat:
            mp = N(nt, "ShaderNodeMapping")
            mp.inputs["Scale"].default_value = (normal_repeat, normal_repeat, 1.0)
            nt.links.new(N(nt, "ShaderNodeTexCoord").outputs["UV"], mp.inputs["Vector"])
            nt.links.new(mp.outputs["Vector"], t.inputs["Vector"])
        nm = N(nt, "ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = normal_strength
        nt.links.new(t.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    if mr is not None:
        sp = N(nt, "ShaderNodeSeparateColor")
        nt.links.new(N(nt, "ShaderNodeTexImage", image=mr).outputs["Color"], sp.inputs["Color"])
        nt.links.new(sp.outputs["Green"], b.inputs["Roughness"])
        nt.links.new(sp.outputs["Blue"], b.inputs["Metallic"])
    return m


def planar_uv(o, ext):
    """UV = world xy mapped from [-ext, ext] to 0..1 (the vault mat is one flat polygon)."""
    me = o.data
    me.uv_layers.new(name="UVMap")
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    vi = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", vi)
    uv = (co[vi][:, :2] + ext) / (2 * ext)
    me.uv_layers.active.data.foreach_set("uv", uv.astype(np.float32).ravel())


def bake_data(j, size, kind, name, **kw):
    """Bake a data pass (NORMAL / ROUGHNESS) into a Non-Color float image; returns the numpy array (size, size, 4)."""
    img = bpy.data.images.new(name, size, size, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    for m in j.data.materials:
        nt = m.node_tree
        nt.nodes.active = N(nt, "ShaderNodeTexImage", image=img)
    only([j])
    bpy.ops.object.bake(type=kind, margin=6, margin_type="EXTEND", use_clear=True, **kw)
    return img


def cmd_table(a):
    t0 = time.time()
    reset()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    T = THEMES[a.theme]
    P = build_table(T)
    cutters = [o for o in bpy.data.collections["cutters"].objects]
    done = set()
    groups = {}
    for grp in ("wood", "wood_base", "felt", "vault", "metal"):
        items = []
        for o in P[grp]:
            finalize(o, (lambda n: n.z > 0.98) if grp == "vault" else (lambda n: True))
            if grp.startswith("wood"):
                table_keep_cull(o)
            for m in o.data.materials:
                freeze_material(m, done)
            items.append((o, dens_of(o.name)))
        groups[grp] = items
    for c in cutters:
        bpy.data.objects.remove(c, do_unlink=True)
    dev = setup_cycles(a.samples)
    out = {}
    tag = a.theme
    for grp, size in (("wood", a.tex), ("wood_base", a.tex // 2), ("felt", a.felt)):
        j = unwrap(groups[grp], f"table_{grp}", 0.004, "CONCAVE")
        t1 = time.time()
        col = save_jpeg(bake(j, size, "DIFFUSE", {"COLOR"}, f"{grp}_albedo_{tag}"), SCRATCH / f"table_{tag}_{grp}.jpg", quality=90)
        ni = bake_data(j, size, "NORMAL", f"{grp}_normal_{tag}")
        nrm = save_image(ni, SCRATCH / f"table_{tag}_{grp}_normal.jpg", "JPEG", 88)
        mr = None
        if grp.startswith("wood"):                          # glTF metallicRoughness: G = roughness, B = metal (0), at half size
            ri = bake_data(j, size, "ROUGHNESS", f"{grp}_rough_{tag}")
            px = np.empty(size * size * 4, np.float32)
            ri.pixels.foreach_get(px)
            r = px.reshape(size, size, 4)[..., 0]
            r = r.reshape(size // 2, 2, size // 2, 2).mean((1, 3))
            mr = save_image(np_image(f"{grp}_mr_{tag}", np.stack([np.ones_like(r), np.clip(r, 0, 1), np.zeros_like(r)], -1), srgb=False), SCRATCH / f"table_{tag}_{grp}_mr.jpg", "JPEG", 94)
        set_single_material(j, pbr_material(grp, col, nrm, mr, rough=T["wood"]["rough"] if grp.startswith("wood") else 0.95))
        out[grp] = j
        log(f"{grp}: atlas {size}px (colour + normal{' + roughness' if mr else ''}) baked in {time.time() - t1:.1f}s on {dev}, {tri_count([j])} tris")
    vo = groups["vault"][0][0]
    vo.name = "table_vault"
    planar_uv(vo, 29.0)
    t1 = time.time()
    ci, ni = vault_images(a.theme, tag)
    set_single_material(vo, pbr_material("felt_print", ci, ni, None, rough=0.92, normal_strength=1.0, normal_repeat=58.0 / 1.2))
    out["vault"] = vo
    log(f"vault mat: {ci.size[0]}px printed colour + tiled cloth normal in {time.time() - t1:.1f}s")
    only([o for o, _ in groups["metal"]])
    bpy.ops.object.join()
    metal = bpy.context.view_layer.objects.active
    metal.name = "table_metal"
    set_single_material(metal, tex_material("metal", None, 0.34, 1.0))
    metal.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.78, 0.80, 0.84, 1.0)
    out["metal"] = metal
    path = SCENE_DIR / f"table_{a.theme}.glb"
    size = export_glb([out["wood"], out["wood_base"], out["felt"], out["vault"], out["metal"]], path, jpeg_quality=90)
    log(f"theme {a.theme}: {path} {size / 1e6:.2f} MB, tris {tri_count(out.values())}, total {time.time() - t1 + (t1 - t0):.1f}s")


# ----------------------------------------------------------------------------- room command
# name pattern -> (atlas, relative texel density, keep(normal) for shell boxes or None); first match wins
IN_Z = lambda n: n.z > 0.5
RULES = [
    ("floor", "floor", 4.5, IN_Z), ("rug", "floor", 6.0, None),
    ("ceiling", "walls", 0.4, lambda n: n.z < -0.5),
] + [(f"{w}_{p}*", "walls", d, k) for w, k in (("back", lambda n: n.y < -0.5), ("front", lambda n: n.y > 0.5), ("left", lambda n: n.x > 0.5), ("right", lambda n: n.x < -0.5))
     for p, d in (("stone", 6.0), ("plaster_hi", 1.0), ("plaster", 4.0))] + [      # wall boxes around the window openings (name_<layer><n>): only room-facing faces stay; plaster_hi before plaster
    ("cbeam*", "walls", 1.5, None), ("beam_*", "walls", 5.0, None), ("post_*", "walls", 5.0, None), ("fp_*", "walls", 9.0, None),
    ("win_came*", "walls", 3.0, None), ("win_*", "walls", 5.0, None),                                 # window reveal, frame, mullions, cames
    ("chandelier", "props", 6.0, None), ("stool*", "props", 8.0, None), ("lantern*", "props", 12.0, None),
    ("bar_bottle*", "props", 14.0, None), ("bar_*", "props", 8.0, None),                              # bar on the right wall
    ("side_*", "props", 8.0, None), ("tab_*", "props", 8.0, None), ("door*", "props", 6.0, None), ("pile*", "props", 8.0, None), ("crate*", "props", 8.0, None), ("sack*", "props", 8.0, None),
    ("barrel*", "props", 8.0, None), ("hoops*", "props", 8.0, None), ("shield*", "props", 12.0, None), ("sword", "props", 12.0, None),
    ("coal_bed", "props", 12.0, None), ("log*", "props", 12.0, None), ("ember_bits", "props", 12.0, None),             # fireplace contents
]
ATLAS_MULT = {"floor": 2.0, "walls": 1.5, "props": 1.5}      # atlas size = --tex x this (4096 / 3072 / 3072 px at --tex 2048)


def classify(name):
    import fnmatch
    for pat, atlas, dens, keep in RULES:
        if fnmatch.fnmatch(name, pat):
            return atlas, dens, keep
    return "props", 12.0, None


def cmd_room(a):
    global LITE
    LITE = a.lite
    tag = "_lite" if LITE else ""
    a.tex = a.tex or (1024 if LITE else 2048)                 # lite: half-size atlases, fewer samples
    a.samples = a.samples or (128 if LITE else 384)
    t0 = time.time()
    reset()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    img = fire_texture()
    fmat = fire_material(img)
    fmat.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = FIRE_BAKE_STRENGTH
    objs, flames = build_tavern(fmat)
    room_lights()
    sky = outside_image()
    if LITE:                                                  # 2048 x 512: 2 x 2 box filter of the full picture (the painting is drawn in pixel units)
        sky = sky.reshape(512, 2, 2048, 2, 3).mean((1, 3), dtype=np.float32)
    pic = save_image(np_image("outside_src", sky), SCRATCH / f"outside{tag}.jpg", "JPEG", min(a.quality, 86))
    outside = build_outside(pic)                  # emissive while baking (spills moon-sky light), exported as baked_outside
    build_table(THEMES["A"], simple=True)          # shadow caster only, never exported
    done = set()
    groups = {"floor": [], "walls": [], "props": []}
    for o in objs:
        atlas, dens, keep = classify(o.name)
        finalize(o, keep)
        if not o.data.polygons:
            bpy.data.objects.remove(o, do_unlink=True)
            continue
        for m in o.data.materials:
            freeze_material(m, done)
        groups[atlas].append((o, dens))
    for f in flames:                                  # flames stay separate: material `fire`, not baked
        f.data.transform(f.matrix_world)
        f.matrix_world = Matrix.Identity(4)
    only(flames)
    bpy.ops.object.join()
    fire = bpy.context.view_layer.objects.active
    fire.name = "fire_flames"
    dev = setup_cycles(a.samples)
    out = []
    for atlas in ("floor", "walls", "props"):
        j = unwrap(groups[atlas], f"room_{atlas}")
        t1 = time.time()
        size = int(a.tex * ATLAS_MULT[atlas])
        im = bake(j, size, "COMBINED", {"DIRECT", "INDIRECT", "DIFFUSE", "GLOSSY", "EMIT"}, f"baked_{atlas}")
        jp = save_jpeg(im, SCRATCH / f"room_{atlas}{tag}.jpg", "AgX", a.exposure, a.quality)
        set_single_material(j, tex_material(f"baked_{atlas}", jp, 1.0))
        out.append(j)
        log(f"{atlas}: atlas {size}px baked in {time.time() - t1:.1f}s on {dev}, {tri_count([j])} tris")
    fire.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.0
    set_single_material(outside, tex_material("baked_outside", pic, 1.0))      # the painted picture as is (drawn unlit, already display colours)
    path = SCENE_DIR / f"room{tag}.glb"
    size = export_glb(out + [fire, outside], path, normals=False, jpeg_quality=a.quality)
    log(f"room{tag}: {path} {size / 1e6:.2f} MB, tris {tri_count(out)} + fire {tri_count([fire])}, total {time.time() - t0:.1f}s")


# ----------------------------------------------------------------------------- layout.json
def three(x, y_blender, z):
    """Concept-frame (x, y, z up) -> contract frame (three.js: x, up, toward the player)."""
    return [round(x, 3), round(z + SHIFT.z, 3), round(-(y_blender + SHIFT.y), 3)]


def cmd_layout(a):
    rail, vault = 0.5, -2.0

    def on_rail(k, t):
        x, y, _ = side_pt(k, t)
        return three(x, y, 0.0)

    def in_ring(k):
        x, y, _ = side_pt(k, 5.0)
        return three(x, y, RING_FLOOR)

    def prop(name, file, pos, yaw, **kw):
        d = dict(name=name, file=file, pos=pos, yaw=yaw)
        d.update(kw)
        return d

    def loose_coins(vy):
        """14 loose coins around the old coin spot: stacks of 4 / 3 / 2 plus 5 flat ones (flat centres >= 1.0 apart)."""
        rnd = random.Random(5)
        z0 = three(0, -9.5, 0)[2]
        stacks = [(-14.6, z0 + 0.2, 4), (-13.4, z0 - 0.4, 3), (-15.2, z0 - 0.9, 2)]
        singles = [(-12.6, z0 + 0.4), (-14.0, z0 + 1.6), (-16.2, z0 + 0.6), (-16.6, z0 - 1.6), (-13.2, z0 - 2.2)]
        out, n = [], 0
        for x, z, cnt in stacks:
            for k in range(cnt):
                n += 1
                out.append(prop(f"coin_{n}", "props/coin.glb", [round(x + rnd.uniform(-0.04, 0.04), 3), round(vy + k * 0.121, 3), round(z + rnd.uniform(-0.04, 0.04), 3)], round(rnd.uniform(0, 6.283), 3)))
        for x, z in singles:
            n += 1
            out.append(prop(f"coin_{n}", "props/coin.glb", [x, vy, round(z, 3)], round(rnd.uniform(0, 6.283), 3)))
        return out

    holders = []
    for k in range(1, 6):                       # cup rings in the rail: seat = floor top of the ring, r = inner radius
        hx, hy, hz = in_ring(k)
        holders.append({"pos": [hx, hy, hz], "r": RING_IN_R})
    props = [
        prop("candle", "props/candle.glb", on_rail(3, 13.0), 0.0),
        prop("candle_2", "props/candle.glb", on_rail(2, -13.5), 1.0),
        prop("candle_3", "props/candle.glb", on_rail(5, 12.5), 2.0),
        prop("potion_red", "props/potion_red.glb", on_rail(3, -13.5), 0.5),
        prop("potion_blue", "props/potion_blue.glb", on_rail(4, -13.0), 1.2),
        prop("potion_green", "props/potion_green.glb", on_rail(4, 12.5), 2.0),
        prop("vial", "props/vial.glb", [-10.0, vault, three(0, -6.0, 0)[2]], 0.7),
        *loose_coins(vault),
        prop("tankard", "props/tankard.glb", in_ring(3), 0.6),
        prop("goblet", "props/goblet.glb", in_ring(2), 0.0),
        # minis on the vault felt, 6-12 units behind the station (its back edge is z = -4.6)
        prop("warden", "minis/warden.glb", [-3.0, vault, -14.5], 0.0, height=1.6),
        prop("wizard", "minis/wizard.glb", [3.2, vault, -14.0], 0.0, height=1.75),
        prop("goblin", "minis/goblin.glb", [0.4, vault, -10.8], math.pi, height=1.35),     # faces -z, toward the two heroes
        prop("dragon", "minis/dragon.glb", [9.0, vault, -21.0], -0.844, height=3.25),     # across from the heroes, turned toward them (footprint ~5 x 2.7)
    ]
    layout = {
        "version": 1,
        "tableCenter": [0, 0.5, -23.1],
        "props": props,
        "holders": holders,
        "colliders": {"railTop": rail, "vaultFelt": vault, "vaultApothem": VAULT_APO, "outerApothem": APO, "station": {"x": [-9.6, 9.6], "z": [-4.6, 6.9]}},
        "lights": {"chandelier": three(*KEY_LIGHT), "fire": three(*FIRE_POS), "candles": []},
    }
    p = SCENE_DIR / "layout.json"
    p.write_text(json.dumps(layout, indent=2) + "\n")
    log("wrote", p)


# ----------------------------------------------------------------------------- check + render
def import_glb(path):
    """Import a glb; returns the new mesh objects."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    return [o for o in bpy.data.objects if o not in before and o.type == "MESH"]


def verts3(objs):
    """World vertices of the meshes in three.js axes (x, y up, z) as an (n, 3) array."""
    out = []
    for o in objs:
        m = np.array(o.matrix_world)
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", co)
        w = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        out.append(np.stack([w[:, 0], w[:, 2], -w[:, 1]], 1))
    return np.concatenate(out)


def runs(vals, gap=0.02):
    """Contiguous runs of sorted values -> list of (lo, hi)."""
    vals = np.sort(np.unique(np.round(vals, 3)))
    res, lo, prev = [], vals[0], vals[0]
    for v in vals[1:]:
        if v - prev > gap:
            res.append((lo, prev))
            lo = v
        prev = v
    res.append((lo, prev))
    return res


def cmd_check(a):
    for th in ("A", "B", "C"):
        p = SCENE_DIR / f"table_{th}.glb"
        if not p.exists():
            continue
        reset()
        objs = import_glb(p)
        by = {o.name.split(".")[0]: o for o in objs}
        log(f"--- {p.name}: {p.stat().st_size / 1e6:.2f} MB, meshes {sorted(by)}, tris {tri_count(objs)}")
        for o in objs:
            log("   ", o.name, "materials", [m.name for m in o.data.materials], "images", sorted({(n.image.name, n.image.size[0], n.image.size[1]) for m in o.data.materials for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage" and n.image}))
        w = verts3([o for k, o in by.items() if "wood" in k])
        f = verts3([o for k, o in by.items() if "felt" in k and "vault" not in k])
        v = verts3([by["table_vault"]])
        top = w[w[:, 1] > -0.6]
        log(f"rail top y = {w[:, 1].max():.3f}; floor (lowest wood) y = {w[:, 1].min():.3f}")
        log(f"hexagon (rim verts): x {top[:, 0].min():.2f}..{top[:, 0].max():.2f}, z {top[:, 2].min():.2f}..{top[:, 2].max():.2f} -> centre z {(top[:, 2].min() + top[:, 2].max()) / 2:.2f}, apothem {(top[:, 2].max() - top[:, 2].min()) / 2:.2f}")
        tray = f[(np.abs(f[:, 0]) < 5) & (np.abs(f[:, 2]) < 3.6) & (f[:, 1] > -0.1)]
        rim = tray[tray[:, 1] > 0.4]
        inner = lambda a_: sorted(set(np.round(np.abs(a_), 3)))
        log(f"tray felt rim |x| {inner(rim[:, 0])[-3:]} |z| {inner(rim[:, 2])[-3:]} (the outer shell is 0.04 larger); floor y values {sorted(set(np.round(tray[tray[:, 1] < 0.1][:, 1], 3)))}")
        slot = f[(np.abs(f[:, 2] - 4.65) < 0.9) & (np.abs(f[:, 1] - 0.2) < 0.01)]
        cl = runs(slot[:, 0], 0.1)
        cen = [round(float((cl[i][0] + cl[i + 1][1]) / 2), 3) for i in range(0, len(cl) - 1, 2)]
        zc = (slot[:, 2].min() + slot[:, 2].max()) / 2
        log(f"holder slots: floor y {slot[:, 1].mean():.3f}, z centre {zc:.3f}, z span {slot[:, 2].max() - slot[:, 2].min():.3f}, x span of first slot {cl[1][1] - cl[0][0]:.3f}, x centres {cen}")
        log(f"vault felt: y min/max {v[:, 1].min():.3f}/{v[:, 1].max():.3f}, x {v[:, 0].min():.2f}..{v[:, 0].max():.2f}, z {v[:, 2].min():.2f}..{v[:, 2].max():.2f}")
        # rail inner walls: hex distance (apothem metric, table centre z = -23.1) of wood verts at the felt level and at the rail top
        P = np.stack([w[:, 0], -(w[:, 2] + 23.1)], 1)
        hd = np.max([np.abs(P[:, 0] * math.cos(ang) + P[:, 1] * math.sin(ang)) for ang in np.radians([90, 30, -30])], 0)
        lo = w[(np.abs(w[:, 1] + 2.12) < 0.01) & (hd > 24.9) & (hd < 25.1) & (np.abs(w[:, 0]) > 10.5)]
        hi = w[(w[:, 1] > 0.4) & (w[:, 1] < 0.47) & (hd > 24.9) & (hd < 25.1) & (np.abs(w[:, 0]) > 10.5)]
        log(f"rail inner wall: wall verts at y=-2.12 (below the felt) on apothem 25: {len(lo)}; at y 0.4..0.47 (top bevel start) on apothem 25: {len(hi)}")
    for p in (SCENE_DIR / "room.glb", SCENE_DIR / "room_lite.glb"):
        if not p.exists():
            continue
        reset()
        objs = import_glb(p)
        v = verts3(objs)
        log(f"--- {p.name}: {p.stat().st_size / 1e6:.2f} MB, tris {tri_count(objs)}")
        for o in objs:
            log("   ", o.name, [m.name for m in o.data.materials], sorted({(n.image.name, n.image.size[0]) for m in o.data.materials for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage" and n.image}))
        fl = verts3([o for o in objs if o.name.startswith("room_floor")])
        log(f"room bounds x {v[:, 0].min():.1f}..{v[:, 0].max():.1f}  y {v[:, 1].min():.1f}..{v[:, 1].max():.1f}  z {v[:, 2].min():.1f}..{v[:, 2].max():.1f}; floor top y {fl[:, 1].max():.2f}")
        walls = verts3([o for o in objs if o.name.startswith("room_walls")])
        sel = walls[walls[:, 1] < 25]
        log(f"inner wall planes (verts at table-top height): x {sel[:, 0].min():.1f} / {sel[:, 0].max():.1f}, z {sel[:, 2].min():.1f} / {sel[:, 2].max():.1f}; table centre (0, -23.1); ceiling verts y max {walls[:, 1].max():.1f}")


def cam_to(cam, pos3, tgt3, fov):
    """Place a camera by three.js coordinates."""
    b = lambda p: Vector((p[0], -p[2], p[1]))
    cam.location = b(pos3)
    cam.rotation_euler = (b(tgt3) - b(pos3)).to_track_quat("-Z", "Y").to_euler()
    cam.data.sensor_fit = "VERTICAL"
    cam.data.angle_y = math.radians(fov)
    cam.data.clip_start, cam.data.clip_end = 0.05, 1000.0


def cmd_render(a):
    reset()
    sc = bpy.context.scene
    objs = import_glb(SCENE_DIR / f"table_{a.table}.glb")
    if a.room:
        for o in import_glb(SCENE_DIR / "room.glb"):
            for m in o.data.materials:
                nt = m.node_tree
                bsdf = nt.nodes.get("Principled BSDF")
                if bsdf is None:
                    continue
                tex = bsdf.inputs["Base Color"].links[0].from_node if bsdf.inputs["Base Color"].links else None
                emi = bsdf.inputs["Emission Color"].links[0].from_node if bsdf.inputs["Emission Color"].links else None
                out = nt.nodes.get("Material Output")
                e = N(nt, "ShaderNodeEmission")
                src = tex if m.name.startswith("baked_") else emi
                if src is not None:
                    nt.links.new(src.outputs["Color"], e.inputs["Color"])
                e.inputs["Strength"].default_value = 1.0 if m.name.startswith("baked_") else 4.0
                nt.links.new(e.outputs["Emission"], out.inputs["Surface"])
    ld = bpy.data.lights.new("key", "SPOT")
    ld.energy, ld.spot_size, ld.spot_blend, ld.shadow_soft_size = 40000.0, math.radians(92), 0.8, 3.0
    ld.color = (1.0, 0.72, 0.46)
    k = bpy.data.objects.new("key", ld)
    sc.collection.objects.link(k)
    k.location = Vector((0.0, 20.1, 38.5))
    k.rotation_euler = (Vector((0, 23.1, 0.5)) - k.location).to_track_quat("-Z", "Y").to_euler()
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    if a.cam == "tray":
        d = Vector((0, 0.84, 0.54)).normalized() * 13.0
        cam_to(cam, (d.x, d.y, d.z), (0, 0, 0), 38.0)
    else:
        el, yaw = math.radians(a.pitch), math.radians(a.yaw)
        c = Vector((0, 0.5, -23.1))
        h = a.dist * math.cos(el)
        cam_to(cam, (c.x + h * math.sin(yaw), c.y + a.dist * math.sin(el), c.z + h * math.cos(yaw)), (c.x, c.y - 3, c.z), 46.0)
    dev = setup_cycles(a.samples)
    sc.cycles.use_denoising = True
    sc.render.resolution_x, sc.render.resolution_y = 1600, 900
    sc.view_settings.view_transform = "Standard"
    sc.render.filepath = str(a.out)
    t0 = time.time()
    bpy.ops.render.render(write_still=True)
    log(f"render {a.out} on {dev} in {time.time() - t0:.1f}s")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="tavern3d.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("table")
    t.add_argument("--theme", choices=list(THEMES), required=True)
    t.add_argument("--tex", type=int, default=2048, help="wood atlas size")
    t.add_argument("--felt", type=int, default=1024, help="tray / pocket / slot felt atlas size")
    t.add_argument("--samples", type=int, default=24)
    r = sub.add_parser("room")
    r.add_argument("--tex", type=int, default=None, help="base atlas size (default 2048, lite 1024)")
    r.add_argument("--samples", type=int, default=None, help="Cycles samples (default 384, lite 128)")
    r.add_argument("--lite", action="store_true", help="write scene/room_lite.glb: same room and lights, small clutter skipped, half-size atlases and backdrop")
    r.add_argument("--exposure", type=float, default=0.7)
    r.add_argument("--quality", type=int, default=88)
    sub.add_parser("layout")
    sub.add_parser("check")
    q = sub.add_parser("render")
    q.add_argument("--out", required=True)
    q.add_argument("--table", default="A")
    q.add_argument("--cam", choices=["table", "tray"], default="table")
    q.add_argument("--samples", type=int, default=64)
    q.add_argument("--pitch", type=float, default=40.0)
    q.add_argument("--yaw", type=float, default=0.0, help="degrees, 0 = camera on the player side (+z)")
    q.add_argument("--dist", type=float, default=66.0)
    q.add_argument("--no-room", dest="room", action="store_false")
    a = ap.parse_args(argv)
    {"table": cmd_table, "room": cmd_room, "layout": cmd_layout, "check": cmd_check, "render": cmd_render}[a.cmd](a)


if __name__ == "__main__":
    main()
