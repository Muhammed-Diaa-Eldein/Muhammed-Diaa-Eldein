"""Make a realistic pretend scan of a pretend apartment, rendered with Blender.

Nothing here comes from a real scanner or a real camera. A furnished flat is
modelled, then three things are produced from that one model so they agree
with each other the way a real job would:

    photos/          a 360 photo at every tripod stop, path-traced
    trajectory.txt   the scanner path with walking and tripod stops
    cloud.ply        what a LiDAR carried along that path would see

plus marks.txt, rig.json, job.json, and truth.json with the real answers
(true camera positions, and the true distance for every direction of every
photo in truth/depth_*.npy), so the pipeline's results can be checked.

Needs Blender as a Python module:   pip install bpy
Run:   python -m mantis_tour.sample_apartment <job folder> [--width 4096]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

H = 2.8                 # ceiling height
SCANNER_Z = 1.33
CAMERA_UP = 0.17

STOPS = [
    {"label": "Living room, by the window", "xy": (2.6, 0.95), "yaw": 60},
    {"label": "Living room", "xy": (3.4, 2.5), "yaw": 100},
    {"label": "Living room, dining corner", "xy": (2.7, 4.3), "yaw": -30},
    {"label": "Living room, by the door", "xy": (4.9, 2.45), "yaw": 95},
    {"label": "Kitchen", "xy": (2.7, 6.05), "yaw": -165},
    {"label": "Kitchen, by the fridge", "xy": (4.35, 6.55), "yaw": 170},
    {"label": "Hallway", "xy": (6.6, 2.45), "yaw": 0},
    {"label": "Hallway, bathroom door", "xy": (6.6, 1.4), "yaw": 180},
    {"label": "Bathroom", "xy": (8.45, 1.35), "yaw": -90},
    {"label": "Hallway, middle", "xy": (6.6, 3.9), "yaw": 30},
    {"label": "Hallway, bedroom door", "xy": (6.6, 5.45), "yaw": 45},
    {"label": "Bedroom", "xy": (8.2, 5.2), "yaw": 130},
    {"label": "Bedroom, by the window", "xy": (9.0, 4.4), "yaw": -140},
    {"label": "Entrance", "xy": (6.6, 7.0), "yaw": -90},
]
# the order the tripod is carried in; ("pass", i) walks through a stop without stopping
ORDER = [0, 1, 2, 4, 5, ("pass", 4), ("pass", 2), 3, 6, 7, 8, ("pass", 7), ("pass", 6),
         9, 10, 11, 12, ("pass", 11), ("pass", 10), 13]


# What an owner might add to this flat in the viewer: the same file the owner tools write.
SAMPLE_NOTES = {
    "format": "mantis-notes", "version": 1,
    "details": {"title": "Garden City apartment",
                "subtitle": "Two rooms, 80 m², on a high floor. Sample data made by computer."},
    "start": {"pano": "02-living-room", "yaw": 128.0, "pitch": -4.0},
    "places": {},
    "notes": [
        {"id": "n-window", "pano": "01-living-room-by-the-window", "position": [2.8, 0.03, 1.55], "normal": [0, 1, 0],
         "title": "South-facing window", "text": "3.2 m wide, with sun from late morning.", "link": ""},
        {"id": "n-tv", "pano": "02-living-room", "position": [5.88, 1.05, 1.12], "normal": [-1, 0, 0],
         "title": "TV point", "text": "Power and aerial sockets are behind the screen.", "link": ""},
        {"id": "n-chart", "pano": "02-living-room", "position": [3.97, 4.93, 1.86], "normal": [0, -1, 0],
         "title": "Sharpness chart", "text": "Zoom in and read the lines. The number is the letter height in millimetres.", "link": ""},
        {"id": "n-hob", "pano": "05-kitchen-by-the-fridge", "position": [4.05, 7.7, 0.95], "normal": [0, 0, 1],
         "title": "Induction hob", "text": "Four zones, with an extractor above.", "link": ""},
        {"id": "n-fridge", "pano": "05-kitchen-by-the-fridge", "position": [5.46, 7.27, 1.3], "normal": [-1, 0, 0],
         "title": "Fridge freezer", "text": "Stays with the apartment.", "link": ""},
        {"id": "n-shower", "pano": "09-bathroom", "position": [8.2, 2.03, 1.35],
         "title": "Walk-in shower", "text": "Rain head behind a frameless glass screen.", "link": ""},
        {"id": "n-wardrobe", "pano": "12-bedroom", "position": [8.35, 3.7, 1.5], "normal": [0, 1, 0],
         "title": "Built-in wardrobe", "text": "Three doors, full height.", "link": ""},
    ],
    "measures": [
        {"id": "m-opening", "pano": "02-living-room", "a": [2.0, 4.94, 1.0], "b": [3.4, 4.94, 1.0]},
        {"id": "m-wardrobe", "pano": "12-bedroom", "a": [7.3, 3.68, 1.0], "b": [9.4, 3.68, 1.0]},
    ],
}

# --------------------------------------------------------------------- scene

class Builder:
    def __init__(self):
        import bpy
        self.bpy = bpy
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.inside = bpy.data.collections.new("inside")
        self.outside = bpy.data.collections.new("outside")
        self.scene.collection.children.link(self.inside)
        self.scene.collection.children.link(self.outside)
        self.mats = {}
        self.rng = random.Random(11)

    # ---- materials

    def _principled(self, name):
        bpy = self.bpy
        m = bpy.data.materials.new(name)
        try:
            m.use_nodes = True
        except Exception:
            pass
        nt = m.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            nt.nodes.clear()
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            nt.links.new(bsdf.outputs[0], out.inputs[0])
        return m, nt, bsdf

    def mat(self, name, color=(0.8, 0.8, 0.8), rough=0.5, metal=0.0, emit=None, emit_strength=0.0,
            sheen=0.0, coat=0.0):
        if name in self.mats:
            return self.mats[name]
        m, nt, b = self._principled(name)
        b.inputs["Base Color"].default_value = (*color, 1)
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        if emit is not None:
            b.inputs["Emission Color"].default_value = (*emit, 1)
            b.inputs["Emission Strength"].default_value = emit_strength
        if sheen:
            b.inputs["Sheen Weight"].default_value = sheen
        if coat:
            b.inputs["Coat Weight"].default_value = coat
        m["lidar_color"] = list(color)
        self.mats[name] = m
        return m

    def _world_coords(self, nt, scale=(1, 1, 1), rot_z=0.0):
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = scale
        mp.inputs["Rotation"].default_value = (0, 0, rot_z)
        nt.links.new(geo.outputs["Position"], mp.inputs["Vector"])
        return mp.outputs["Vector"]

    def planks(self, name, c1, c2, rot_z=0.0, plank=(1.2, 0.14), rough=0.42):
        if name in self.mats:
            return self.mats[name]
        m, nt, b = self._principled(name)
        vec = self._world_coords(nt, rot_z=rot_z)
        br = nt.nodes.new("ShaderNodeTexBrick")
        br.offset = 0.37
        br.inputs["Color1"].default_value = (*c1, 1)
        br.inputs["Color2"].default_value = (*c2, 1)
        br.inputs["Mortar"].default_value = (c1[0] * 0.35, c1[1] * 0.35, c1[2] * 0.35, 1)
        br.inputs["Scale"].default_value = 1.0
        br.inputs["Mortar Size"].default_value = 0.0025
        br.inputs["Mortar Smooth"].default_value = 0.3
        br.inputs["Bias"].default_value = 0.0
        br.inputs["Brick Width"].default_value = plank[0]
        br.inputs["Row Height"].default_value = plank[1]
        nt.links.new(vec, br.inputs["Vector"])
        grain_vec = self._world_coords(nt, scale=(1.5, 28, 1), rot_z=rot_z)
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 3.0
        noise.inputs["Detail"].default_value = 6.0
        nt.links.new(grain_vec, noise.inputs["Vector"])
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 0.55
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.3
        ramp.color_ramp.elements[0].color = (0.55, 0.55, 0.55, 1)
        ramp.color_ramp.elements[1].position = 0.75
        ramp.color_ramp.elements[1].color = (1, 1, 1, 1)
        nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(br.outputs["Color"], mix.inputs["A"])
        nt.links.new(ramp.outputs["Color"], mix.inputs["B"])
        nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.25
        bump.inputs["Distance"].default_value = 0.002
        nt.links.new(br.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
        b.inputs["Roughness"].default_value = rough
        m["lidar_color"] = [(a + c) / 2 for a, c in zip(c1, c2)]
        self.mats[name] = m
        return m

    def tiles(self, name, color, grout, size=(0.6, 0.6), rough=0.25, offset=0.0, axis="xy", mortar=0.003):
        if name in self.mats:
            return self.mats[name]
        m, nt, b = self._principled(name)
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        vec = geo.outputs["Position"]
        if axis != "xy":
            sep = nt.nodes.new("ShaderNodeSeparateXYZ")
            comb = nt.nodes.new("ShaderNodeCombineXYZ")
            add = nt.nodes.new("ShaderNodeMath")
            nt.links.new(vec, sep.inputs[0])
            nt.links.new(sep.outputs["X"], add.inputs[0])       # walls: run along x+y, rows up z
            nt.links.new(sep.outputs["Y"], add.inputs[1])
            nt.links.new(add.outputs[0], comb.inputs["X"])
            nt.links.new(sep.outputs["Z"], comb.inputs["Y"])
            vec = comb.outputs[0]
        br = nt.nodes.new("ShaderNodeTexBrick")
        br.offset = offset
        br.inputs["Color1"].default_value = (*color, 1)
        br.inputs["Color2"].default_value = (color[0] * 0.95, color[1] * 0.95, color[2] * 0.95, 1)
        br.inputs["Mortar"].default_value = (*grout, 1)
        br.inputs["Scale"].default_value = 1.0
        br.inputs["Mortar Size"].default_value = mortar
        br.inputs["Bias"].default_value = 0.0
        br.inputs["Brick Width"].default_value = size[0]
        br.inputs["Row Height"].default_value = size[1]
        nt.links.new(vec, br.inputs["Vector"])
        nt.links.new(br.outputs["Color"], b.inputs["Base Color"])
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.3
        bump.inputs["Distance"].default_value = 0.002
        nt.links.new(br.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
        b.inputs["Roughness"].default_value = rough
        m["lidar_color"] = list(color)
        self.mats[name] = m
        return m

    def painted(self, name, colors, scale=2.5):
        """An abstract print for a picture frame: soft noise through a few colours."""
        m, nt, b = self._principled(name)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = 1.5
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.interpolation = "CONSTANT"
        els = ramp.color_ramp.elements
        els[0].position, els[0].color = 0.0, (*colors[0], 1)
        els[1].position, els[1].color = 0.42, (*colors[1], 1)
        for i, c in enumerate(colors[2:]):
            e = els.new(0.5 + 0.09 * i)
            e.color = (*c, 1)
        nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = 0.7
        m["lidar_color"] = list(colors[0])
        return m

    def sharpness_chart(self, lo, hi, y):
        """A printed chart on a wall facing -y: lines of text, each smaller than the one above.

        It shows how much detail of a photo really reaches the screen. The number at the start
        of each line is the height of its capital letters in millimetres.
        """
        import tempfile

        import bmesh
        from PIL import Image, ImageDraw, ImageFont
        bpy = self.bpy
        px = 3000                                            # dots per metre of print
        w, h = round((hi[0] - lo[0]) * px), round((hi[1] - lo[1]) * px)
        im = Image.new("RGB", (w, h), (247, 246, 241))
        g = ImageDraw.Draw(im)
        words = ["MANTIS", "GARDEN CITY", "SUNLIT ROOMS", "WALK RIGHT IN TODAY", "EVERY DETAIL STAYS SHARP",
                 "ZOOM IN UNTIL YOU CAN READ THIS", "THIS LINE NEEDS THE FULL SIZE PHOTO",
                 "ONLY THE SHARPEST TILES SHOW THIS LINE CLEARLY"]
        top = 0.05 * px
        for mm, text in zip((45, 30, 22, 16, 12, 9, 7, 5), words):
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", round(mm / 1000 * px / 0.729))   # capitals are 0.729 em
            g.text((0.04 * px, top + mm / 1000 * px), f"{mm}  {text}", font=font, fill=(22, 26, 24), anchor="ls")
            top += mm / 1000 * px + 0.022 * px
        for i, mm in enumerate((8, 6, 4, 3, 2)):             # stripes of that width, black and white
            x0 = (0.04 + i * 0.1) * px
            k, step = 0, mm / 1000 * px
            while (k + 1) * step < 0.08 * px:
                if k % 2 == 0:
                    g.rectangle((x0 + k * step, h - 0.15 * px, x0 + (k + 1) * step - 1, h - 0.05 * px), fill=(22, 26, 24))
                k += 1
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            im.save(f, "PNG")
        picture = bpy.data.images.load(f.name)
        picture.pack()
        Path(f.name).unlink()
        m, nt, bsdf = self._principled("chart")
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = picture
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 0.8
        m["lidar_color"] = [0.85, 0.85, 0.82]
        bm = bmesh.new()
        uv = bm.loops.layers.uv.new("uv")
        corners = [(lo[0], lo[1], 0, 0), (hi[0], lo[1], 1, 0), (hi[0], hi[1], 1, 1), (lo[0], hi[1], 0, 1)]
        face = bm.faces.new([bm.verts.new((x, y, z)) for x, z, _u, _v in corners])
        for loop, (_x, _z, u, v) in zip(face.loops, corners):
            loop[uv].uv = (u, v)
        self._obj("chart", bm, m)
        self.box("chart_back", (lo[0] - 0.012, y + 0.002, lo[1] - 0.012), (hi[0] + 0.012, y + 0.015, hi[1] + 0.012),
                 self.mats["black"], 0)

    def glass(self):
        if "glass" in self.mats:
            return self.mats["glass"]
        bpy = self.bpy
        m = bpy.data.materials.new("glass")
        try:
            m.use_nodes = True
        except Exception:
            pass
        nt = m.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        tr.inputs["Color"].default_value = (0.96, 0.98, 0.97, 1)
        gl = nt.nodes.new("ShaderNodeBsdfGlossy")
        gl.inputs["Roughness"].default_value = 0.02
        fr = nt.nodes.new("ShaderNodeFresnel")
        fr.inputs["IOR"].default_value = 1.45
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(fr.outputs[0], mix.inputs[0])
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(gl.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        m["lidar_color"] = [0.75, 0.82, 0.86]
        self.mats["glass"] = m
        return m

    # ---- shapes

    def _obj(self, name, bm, material, coll=None, smooth=False):
        bpy = self.bpy
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        if smooth:
            for p in me.polygons:
                p.use_smooth = True
        me.materials.append(material)
        ob = bpy.data.objects.new(name, me)
        (coll or self.inside).objects.link(ob)
        return ob

    def box(self, name, lo, hi, material, bevel=0.004, smooth=False, rot=0.0, pivot=None, coll=None,
            segments=2):
        import bmesh
        from mathutils import Matrix, Vector
        lo, hi = Vector(lo), Vector(hi)
        size, centre = hi - lo, (lo + hi) / 2
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=size, verts=bm.verts)
        if bevel and min(size) > bevel * 2.5:
            bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=segments if not smooth else 4,
                            affect="EDGES", profile=0.5)
        bmesh.ops.translate(bm, vec=centre, verts=bm.verts)
        if rot:
            p = Vector(pivot) if pivot is not None else centre
            bmesh.ops.rotate(bm, cent=p, matrix=Matrix.Rotation(math.radians(rot), 3, "Z"), verts=bm.verts)
        return self._obj(name, bm, material, coll, smooth)

    def cyl(self, name, xy, z0, z1, r, material, r_top=None, segments=40, smooth=True, coll=None):
        import bmesh
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=segments, radius1=r,
                              radius2=r if r_top is None else r_top, depth=z1 - z0)
        bmesh.ops.translate(bm, vec=(xy[0], xy[1], (z0 + z1) / 2), verts=bm.verts)
        ob = self._obj(name, bm, material, coll, smooth)
        if smooth:
            try:
                ob.data.set_sharp_from_angle(angle=math.radians(50))
            except Exception:
                pass
        return ob

    def ball(self, name, centre, r, material, scale=(1, 1, 1)):
        import bmesh
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=r)
        bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
        bmesh.ops.translate(bm, vec=centre, verts=bm.verts)
        return self._obj(name, bm, material, None, True)

    def curtain(self, name, axis, coord, s0, s1, z0, z1, material):
        """A hanging fabric panel with folds, lying along a wall."""
        import bmesh
        bm = bmesh.new()
        n = max(8, int((s1 - s0) / 0.02))
        rows = [z0, z1]
        grid = []
        for z in rows:
            row = []
            for i in range(n + 1):
                s = s0 + (s1 - s0) * i / n
                off = 0.035 * math.sin(i / n * (s1 - s0) / 0.11 * 2 * math.pi) + 0.012 * math.sin(i * 1.7)
                p = [0, 0, z]
                p[axis] = coord + off
                p[1 - axis] = s
                row.append(bm.verts.new(p))
            grid.append(row)
        for i in range(n):
            bm.faces.new((grid[0][i], grid[0][i + 1], grid[1][i + 1], grid[1][i]))
        return self._obj(name, bm, material, None, True)

    def light(self, name, kind, loc, energy, color=(1, 0.93, 0.84), size=0.12, rot=(0, 0, 0)):
        bpy = self.bpy
        ld = bpy.data.lights.new(name, kind)
        ld.energy = energy
        ld.color = color
        if kind == "AREA":
            ld.shape = "DISK"
            ld.size = size
        elif kind == "POINT":
            ld.shadow_soft_size = size
        ob = bpy.data.objects.new(name, ld)
        ob.location = loc
        ob.rotation_euler = rot
        self.inside.objects.link(ob)
        return ob

    def downlight(self, x, y, energy=16.0):
        fixture = self.mat("downlight", (1, 1, 1), emit=(1, 0.93, 0.82), emit_strength=9.0)
        self.cyl("downlight", (x, y), H - 0.012, H - 0.002, 0.055, fixture)
        self.cyl("downlight_ring", (x, y), H - 0.006, H - 0.001, 0.07, self.mat("white_trim", (0.9, 0.9, 0.9), 0.4))
        self.light("downlight_l", "AREA", (x, y, H - 0.03), energy, size=0.11)

    # ---- walls

    def wall(self, axis, c0, c1, a0, a1, openings=(), material=None, base=(True, True), top=H):
        """A wall slab from a0 to a1 along the other axis, with door and window holes.

        openings: (s0, s1, z0, z1). `base` says which faces get a skirting board.
        """
        material = material or self.mat("wall", (0.86, 0.845, 0.81), 0.75)
        skirt = self.mat("skirting", (0.9, 0.9, 0.88), 0.45)

        def slab(s0, s1, z0, z1):
            if s1 - s0 < 1e-4 or z1 - z0 < 1e-4:
                return
            lo, hi = [0, 0, z0], [0, 0, z1]
            lo[axis], hi[axis] = c0, c1
            lo[1 - axis], hi[1 - axis] = s0, s1
            self.box("wall", lo, hi, material, bevel=0)
            if z0 == 0 and c1 - c0 > 0.05:
                for face, c, d in ((0, c0, -1), (1, c1, +1)):
                    if not base[face]:
                        continue
                    lo2, hi2 = [0, 0, 0], [0, 0, 0.08]
                    lo2[axis], hi2[axis] = min(c, c + d * 0.012), max(c, c + d * 0.012)
                    lo2[1 - axis], hi2[1 - axis] = s0, s1
                    self.box("skirting", lo2, hi2, skirt, bevel=0.002)

        cursor = a0
        for s0, s1, z0, z1 in sorted(openings):
            slab(cursor, s0, 0.0, top)
            slab(s0, s1, 0.0, z0)
            slab(s0, s1, z1, top)
            cursor = s1
        slab(cursor, a1, 0.0, top)

    def door_frame(self, axis, c0, c1, s0, s1, z1=2.1):
        """Lining inside the opening and a flat trim around it on both wall faces."""
        trim = self.mat("door_trim", (0.9, 0.9, 0.88), 0.4)

        def piece(c_lo, c_hi, a_lo, a_hi, z_lo, z_hi):
            lo, hi = [0, 0, z_lo], [0, 0, z_hi]
            lo[axis], hi[axis] = c_lo, c_hi
            lo[1 - axis], hi[1 - axis] = a_lo, a_hi
            self.box("door_trim", lo, hi, trim, bevel=0.002)

        piece(c0, c1, s0, s0 + 0.012, 0, z1)
        piece(c0, c1, s1 - 0.012, s1, 0, z1)
        piece(c0, c1, s0, s1, z1 - 0.012, z1)
        for a, bb in ((c0 - 0.012, c0), (c1, c1 + 0.012)):
            piece(a, bb, s0 - 0.06, s0, 0, z1 + 0.06)
            piece(a, bb, s1, s1 + 0.06, 0, z1 + 0.06)
            piece(a, bb, s0, s1, z1, z1 + 0.06)

    def sheet(self, name, axis, coord, s0, s1, z0, z1, material):
        """A flat pane with no thickness (glass renders wrongly as a solid slab)."""
        import bmesh
        bm = bmesh.new()
        vs = []
        for s, z in ((s0, z0), (s1, z0), (s1, z1), (s0, z1)):
            p = [0, 0, z]
            p[axis], p[1 - axis] = coord, s
            vs.append(bm.verts.new(p))
        bm.faces.new(vs)
        return self._obj(name, bm, material)

    def door_leaf(self, hinge, length, angle, z1=2.08):
        """A door leaf hinged at `hinge` (x, y), swung open to `angle` degrees from +x."""
        wood = self.mat("door", (0.82, 0.80, 0.76), 0.45)
        x, y = hinge
        self.box("door_leaf", (x, y - 0.02, 0.01), (x + length, y + 0.02, z1), wood, bevel=0.004,
                 rot=angle, pivot=(x, y, 0))
        metal = self.mat("brushed_metal", (0.72, 0.72, 0.7), 0.3, 1.0)
        for side in (-0.055, 0.035):
            self.box("door_handle", (x + length - 0.16, y + side, 1.0), (x + length - 0.05, y + side + 0.02, 1.02),
                     metal, bevel=0.004, rot=angle, pivot=(x, y, 0))

    def window(self, axis, c0, c1, s0, s1, z0, z1, mullions=1, sill_inside=+1):
        frame = self.mat("window_frame", (0.2, 0.21, 0.22), 0.45)
        mid = (c0 + c1) / 2
        f = 0.05

        def bar(a0, a1, b0, b1):
            lo, hi = [0, 0, b0], [0, 0, b1]
            lo[axis], hi[axis] = mid - 0.035, mid + 0.035
            lo[1 - axis], hi[1 - axis] = a0, a1
            self.box("window_frame", lo, hi, frame, bevel=0.003)

        bar(s0, s1, z0, z0 + f)
        bar(s0, s1, z1 - f, z1)
        bar(s0, s0 + f, z0, z1)
        bar(s1 - f, s1, z0, z1)
        for i in range(mullions):
            s = s0 + (s1 - s0) * (i + 1) / (mullions + 1)
            bar(s - f / 2, s + f / 2, z0, z1)
        self.sheet("window_glass", axis, mid, s0 + f / 2, s1 - f / 2, z0 + f / 2, z1 - f / 2, self.glass())
        if z0 > 0.2:
            lo, hi = [0, 0, z0 - 0.03], [0, 0, z0]
            lo[axis], hi[axis] = (c0, c1 + 0.06) if sill_inside > 0 else (c0 - 0.06, c1)
            lo[1 - axis], hi[1 - axis] = s0 - 0.03, s1 + 0.03
            self.box("window_sill", lo, hi, self.mat("sill", (0.92, 0.92, 0.9), 0.35), bevel=0.004)

    def picture(self, axis, coord, facing, s0, s1, z0, z1, colors, scale=2.5):
        frame = self.mat("picture_frame", (0.12, 0.11, 0.1), 0.4)
        lo, hi = [0, 0, z0], [0, 0, z1]
        lo[axis], hi[axis] = sorted((coord, coord + facing * 0.025))
        lo[1 - axis], hi[1 - axis] = s0, s1
        self.box("picture_frame", lo, hi, frame, bevel=0.003)
        lo, hi = [0, 0, z0 + 0.04], [0, 0, z1 - 0.04]
        lo[axis], hi[axis] = sorted((coord + facing * 0.02, coord + facing * 0.028))
        lo[1 - axis], hi[1 - axis] = s0 + 0.04, s1 - 0.04
        self.box("picture", lo, hi, self.painted(f"print_{len(self.bpy.data.materials)}", colors, scale), bevel=0)

    def chair(self, x, y, facing, seat_mat, leg_mat):
        """A dining chair centred at (x, y); `facing` in degrees is where the sitter looks."""
        p = (x, y, 0)
        self.box("chair_seat", (x - 0.21, y - 0.21, 0.43), (x + 0.21, y + 0.21, 0.48), seat_mat, 0.012,
                 smooth=True, rot=facing, pivot=p)
        self.box("chair_back", (x - 0.23, y - 0.2, 0.48), (x - 0.2, y + 0.2, 0.86), seat_mat, 0.012,
                 smooth=True, rot=facing, pivot=p)
        for dx in (-0.18, 0.18):
            for dy in (-0.18, 0.18):
                self.box("chair_leg", (x + dx - 0.015, y + dy - 0.015, 0), (x + dx + 0.015, y + dy + 0.015, 0.43),
                         leg_mat, 0.003, rot=facing, pivot=p)


def build_scene():
    b = Builder()
    bpy = b.bpy
    wall_paint = b.mat("wall", (0.86, 0.845, 0.81), 0.75)
    white = b.mat("white", (0.9, 0.9, 0.88), 0.4)
    oak = b.mat("oak", (0.52, 0.36, 0.22), 0.42)
    walnut = b.mat("walnut", (0.2, 0.12, 0.075), 0.4)
    black = b.mat("black", (0.03, 0.03, 0.035), 0.35)
    metal = b.mat("brushed_metal", (0.72, 0.72, 0.7), 0.3, 1.0)
    brass = b.mat("brass", (0.78, 0.6, 0.32), 0.28, 1.0)
    sofa_f = b.mat("sofa_fabric", (0.34, 0.39, 0.37), 0.95, sheen=0.4)
    cushion_a = b.mat("cushion_a", (0.72, 0.45, 0.25), 0.95, sheen=0.4)
    cushion_b = b.mat("cushion_b", (0.82, 0.78, 0.7), 0.95, sheen=0.4)
    linen = b.mat("linen", (0.86, 0.84, 0.79), 0.95, sheen=0.3)
    ceramic = b.mat("ceramic", (0.93, 0.93, 0.92), 0.12, coat=0.5)

    # floors and ceiling
    wood = b.planks("floor_wood", (0.36, 0.22, 0.12), (0.46, 0.3, 0.17))
    k_tile = b.tiles("floor_kitchen", (0.4, 0.39, 0.36), (0.26, 0.26, 0.25), (0.6, 0.6), 0.3)
    b_tile = b.tiles("floor_bath", (0.3, 0.32, 0.33), (0.2, 0.2, 0.2), (0.3, 0.3), 0.35)
    b.box("floor_living", (-0.2, -0.2, -0.15), (6.0, 5.0, 0), wood, 0)
    b.box("floor_hall", (6.0, -0.2, -0.15), (7.2, 8.2, 0), wood, 0)
    b.box("floor_bedroom", (7.2, 3.0, -0.15), (10.2, 8.2, 0), wood, 0)
    b.box("floor_kitchen", (-0.2, 5.0, -0.15), (6.0, 8.2, 0), k_tile, 0)
    b.box("floor_bath", (7.2, -0.2, -0.15), (10.2, 3.0, 0), b_tile, 0)
    b.box("ceiling", (-0.2, -0.2, H), (10.2, 8.2, H + 0.15), b.mat("ceiling", (0.9, 0.9, 0.89), 0.8), 0)

    # outer walls (0.2 thick, outside the 10 x 8 footprint) with windows
    b.wall(1, -0.2, 0.0, -0.2, 10.2, [(1.2, 4.4, 0.45, 2.45)], base=(False, True))               # south
    b.wall(1, 8.0, 8.2, -0.2, 10.2, [(1.6, 3.4, 1.1, 2.1)], base=(True, False))                  # north
    b.wall(0, -0.2, 0.0, 0.0, 8.0, base=(False, True))                                            # west
    b.wall(0, 10.0, 10.2, 0.0, 8.0, [(0.9, 1.6, 1.5, 2.1), (4.2, 5.8, 0.75, 2.3)], base=(True, False))  # east
    b.window(1, -0.2, 0.0, 1.2, 4.4, 0.45, 2.45, mullions=2, sill_inside=+1)
    b.window(1, 8.0, 8.2, 1.6, 3.4, 1.1, 2.1, mullions=1, sill_inside=-1)
    b.window(0, 10.0, 10.2, 0.9, 1.6, 1.5, 2.1, mullions=0, sill_inside=-1)
    b.window(0, 10.0, 10.2, 4.2, 5.8, 0.75, 2.3, mullions=1, sill_inside=-1)

    # inner walls (0.1 thick) with door openings
    b.wall(1, 4.95, 5.05, 0.0, 6.0, [(2.0, 3.4, 0, 2.35)])                       # living | kitchen
    b.wall(0, 5.95, 6.05, 0.0, 8.0, [(2.0, 2.9, 0, 2.1)])                        # living, kitchen | hall
    b.wall(0, 7.15, 7.25, 0.0, 8.0, [(1.0, 1.8, 0, 2.1), (5.0, 5.9, 0, 2.1)])    # hall | bath, bedroom
    b.wall(1, 2.95, 3.05, 7.25, 10.0)                                            # bath | bedroom
    b.door_frame(1, 4.95, 5.05, 2.0, 3.4, 2.35)
    b.door_frame(0, 5.95, 6.05, 2.0, 2.9)
    b.door_frame(0, 7.15, 7.25, 1.0, 1.8)
    b.door_frame(0, 7.15, 7.25, 5.0, 5.9)
    b.door_leaf((5.93, 2.9), 0.86, 95)          # living door, open flat against the living-room wall
    b.door_leaf((7.27, 1.02), 0.76, -82)        # bathroom door, open into the bathroom
    b.door_leaf((7.27, 5.88), 0.86, 82)         # bedroom door, open into the bedroom
    # the front door, closed, at the north end of the hall
    b.box("front_door", (6.12, 7.96, 0.0), (7.08, 8.0, 2.1), b.mat("front_door", (0.16, 0.2, 0.19), 0.4), 0.004)
    b.box("front_door_handle", (6.95, 7.92, 1.0), (7.0, 7.96, 1.16), brass, 0.006)
    b.door_frame(1, 7.96, 8.0, 6.12, 7.08)

    # ---------------- living room
    b.box("accent_living", (0.0, 0.0, 0.08), (0.012, 4.95, H), b.mat("accent_l", (0.33, 0.4, 0.37), 0.8), 0)
    b.box("rug", (1.0, 1.15, 0), (3.5, 3.85, 0.012), b.mat("rug", (0.74, 0.7, 0.62), 1.0, sheen=0.6), 0.004)
    b.box("rug_band", (1.2, 1.35, 0.012), (3.3, 3.65, 0.014), b.mat("rug_band", (0.6, 0.55, 0.47), 1.0, sheen=0.6), 0)
    # sofa against the west wall, facing east
    b.box("sofa_base", (0.1, 1.35, 0.1), (1.05, 3.65, 0.4), sofa_f, 0.04, smooth=True)
    b.box("sofa_back", (0.1, 1.35, 0.35), (0.34, 3.65, 0.84), sofa_f, 0.05, smooth=True)
    b.box("sofa_arm", (0.1, 1.2, 0.1), (1.05, 1.42, 0.62), sofa_f, 0.05, smooth=True)
    b.box("sofa_arm", (0.1, 3.58, 0.1), (1.05, 3.8, 0.62), sofa_f, 0.05, smooth=True)
    for i in range(3):
        y0 = 1.44 + i * 0.715
        b.box("sofa_seat", (0.32, y0, 0.36), (1.08, y0 + 0.7, 0.5), sofa_f, 0.05, smooth=True)
        b.box("sofa_pad", (0.3, y0 + 0.02, 0.48), (0.5, y0 + 0.68, 0.86), sofa_f, 0.06, smooth=True)
    b.box("cushion", (0.46, 1.5, 0.5), (0.6, 1.92, 0.9), cushion_a, 0.06, smooth=True, rot=12, pivot=(0.5, 1.7, 0))
    b.box("cushion", (0.46, 3.1, 0.5), (0.6, 3.52, 0.9), cushion_b, 0.06, smooth=True, rot=-10, pivot=(0.5, 3.3, 0))
    for dx in (0.16, 0.99):
        for dy in (1.3, 3.7):
            b.cyl("sofa_leg", (dx, dy), 0, 0.1, 0.02, walnut, segments=12)
    # coffee table
    b.cyl("coffee_top", (2.05, 2.5), 0.36, 0.39, 0.45, walnut)
    for a in range(3):
        ang = a * 2.094 + 0.4
        b.cyl("coffee_leg", (2.05 + 0.33 * math.cos(ang), 2.5 + 0.33 * math.sin(ang)), 0, 0.36, 0.016, black, segments=12)
    b.cyl("bowl", (2.15, 2.4), 0.39, 0.45, 0.11, ceramic, r_top=0.16)
    b.box("book", (1.8, 2.5, 0.39), (2.02, 2.8, 0.415), b.mat("book_cover", (0.2, 0.3, 0.36), 0.6), 0.003, rot=20,
          pivot=(1.9, 2.65, 0))
    # tv wall (east wall of the living room, south of the door)
    b.box("tv_console", (5.5, 0.25, 0.12), (5.93, 1.85, 0.5), oak, 0.006)
    for i in range(3):
        b.box("tv_console_door", (5.49, 0.27 + i * 0.527, 0.14), (5.5, 0.77 + i * 0.527, 0.48), oak, 0.003)
    for y in (0.35, 1.75):
        b.box("tv_console_leg", (5.55, y - 0.02, 0), (5.88, y + 0.02, 0.12), black, 0.003)
    b.box("tv", (5.9, 0.45, 0.78), (5.94, 1.65, 1.47), b.mat("tv_screen", (0.012, 0.012, 0.015), 0.08), 0.004)
    b.cyl("vase", (5.72, 0.4), 0.5, 0.78, 0.05, b.mat("vase", (0.2, 0.33, 0.3), 0.25), r_top=0.035)
    # bookshelf on the north wall, west of the opening
    b.box("shelf_side", (0.25, 4.63, 0), (0.28, 4.94, 1.9), oak, 0.003)
    b.box("shelf_side", (1.62, 4.63, 0), (1.65, 4.94, 1.9), oak, 0.003)
    b.box("shelf_back", (0.25, 4.93, 0), (1.65, 4.945, 1.9), oak, 0)
    book_colors = [(0.55, 0.2, 0.16), (0.16, 0.26, 0.36), (0.78, 0.74, 0.66), (0.2, 0.33, 0.27), (0.75, 0.55, 0.22),
                   (0.1, 0.1, 0.11), (0.6, 0.6, 0.58), (0.42, 0.22, 0.3)]
    for level in range(6):
        z = 0.06 + level * 0.365
        b.box("shelf_board", (0.28, 4.63, z - 0.025), (1.62, 4.93, z), oak, 0.003)
        x = 0.31
        while x < 1.5 and level < 5:
            if b.rng.random() < 0.12:
                x += b.rng.uniform(0.08, 0.2)
                continue
            w, hgt = b.rng.uniform(0.022, 0.05), b.rng.uniform(0.19, 0.29)
            c = b.rng.choice(book_colors)
            b.box("book", (x, 4.7 + b.rng.uniform(0, 0.03), z), (x + w, 4.9, z + hgt),
                  b.mat(f"book_{book_colors.index(c)}", c, 0.6), 0.002)
            x += w + 0.002
    # floor lamp by the sofa
    b.cyl("lamp_base", (0.45, 4.15), 0, 0.02, 0.14, black)
    b.cyl("lamp_pole", (0.45, 4.15), 0.02, 1.45, 0.011, black, segments=12)
    shade = b.mat("lamp_shade", (0.92, 0.86, 0.72), 0.9, emit=(1, 0.8, 0.55), emit_strength=1.2)
    b.cyl("lamp_shade", (0.45, 4.15), 1.4, 1.68, 0.2, shade, r_top=0.15)
    b.light("lamp_bulb", "POINT", (0.45, 4.15, 1.5), 9, (1, 0.78, 0.52), size=0.06)
    # plant in the corner by the window
    pot = b.mat("pot", (0.75, 0.72, 0.66), 0.7)
    b.cyl("pot", (0.45, 0.5), 0, 0.42, 0.17, pot, r_top=0.21)
    b.cyl("soil", (0.45, 0.5), 0.39, 0.4, 0.19, b.mat("soil", (0.08, 0.06, 0.04), 1.0))
    leaf = b.mat("leaf", (0.09, 0.26, 0.1), 0.45)
    for i in range(11):
        ang, lean, tall = b.rng.uniform(0, 360), b.rng.uniform(0.02, 0.13), b.rng.uniform(0.5, 1.0)
        x, y = 0.45 + lean * math.cos(math.radians(ang)), 0.5 + lean * math.sin(math.radians(ang))
        ob = b.box("leaf", (x - 0.035, y - 0.004, 0.4), (x + 0.035, y + 0.004, 0.4 + tall), leaf, 0, rot=ang,
                   pivot=(x, y, 0))
        for v in ob.data.vertices:
            if v.co.z > 0.5:
                v.co.x = x + (v.co.x - x) * 0.12 + lean * 0.9 * math.cos(math.radians(ang))
                v.co.y = y + (v.co.y - y) * 0.12 + lean * 0.9 * math.sin(math.radians(ang))
    # curtains each side of the big window
    sheer = b.mat("curtain", (0.84, 0.82, 0.76), 0.95, sheen=0.3)
    b.curtain("curtain", 1, 0.09, 0.55, 1.2, 0.03, 2.62, sheer)
    b.curtain("curtain", 1, 0.09, 4.4, 5.05, 0.03, 2.62, sheer)
    b.box("curtain_rod", (0.45, 0.07, 2.62), (5.15, 0.095, 2.645), black, 0.004)
    # dining table and four chairs
    b.box("dining_top", (4.1, 3.7, 0.72), (5.5, 4.6, 0.76), oak, 0.006)
    for x in (4.17, 5.43):
        for y in (3.77, 4.53):
            b.box("dining_leg", (x - 0.025, y - 0.025, 0), (x + 0.025, y + 0.025, 0.72), oak, 0.004)
    chair_f = b.mat("chair_fabric", (0.25, 0.27, 0.27), 0.9, sheen=0.3)
    b.chair(4.45, 3.5, 90, chair_f, black)
    b.chair(5.15, 3.5, 90, chair_f, black)
    b.chair(4.45, 4.78, -90, chair_f, black)
    b.chair(5.15, 4.78, -90, chair_f, black)
    b.cyl("table_vase", (4.8, 4.15), 0.76, 0.98, 0.045, ceramic, r_top=0.03)
    b.sharpness_chart((3.62, 1.1), (4.32, 1.8), 4.93)
    b.cyl("pendant_cord", (4.8, 4.15), 1.78, H, 0.004, black, segments=8)
    b.cyl("pendant", (4.8, 4.15), 1.5, 1.78, 0.2, b.mat("pendant", (0.06, 0.06, 0.06), 0.4), r_top=0.03)
    b.cyl("pendant_glow", (4.8, 4.15), 1.5, 1.505, 0.185, b.mat("pendant_glow", (1, 1, 1), emit=(1, 0.82, 0.6),
                                                                 emit_strength=3.0))
    b.light("pendant_l", "AREA", (4.8, 4.15, 1.49), 12, (1, 0.82, 0.6), size=0.3)
    b.picture(0, 0.012, +1, 1.75, 3.25, 1.2, 2.1, [(0.82, 0.78, 0.7), (0.3, 0.4, 0.38), (0.75, 0.48, 0.28), (0.14, 0.2, 0.2)])
    b.picture(0, 5.95, -1, 4.0, 4.6, 1.15, 1.95, [(0.85, 0.83, 0.78), (0.2, 0.22, 0.24), (0.7, 0.6, 0.4)], 4.0)
    for x, y in ((1.5, 1.4), (1.5, 3.6), (3.6, 1.4), (3.6, 3.6), (5.0, 1.4)):
        b.downlight(x, y)

    # ---------------- kitchen (cabinets along the north wall)
    cab = b.mat("cabinet", (0.2, 0.26, 0.24), 0.45)
    top = b.mat("worktop", (0.88, 0.87, 0.84), 0.2)
    b.box("cab_plinth", (0.1, 7.45, 0), (4.95, 7.98, 0.1), black, 0)
    n_doors = 8
    w = (4.95 - 0.1) / n_doors
    for i in range(n_doors):
        x0 = 0.1 + i * w
        b.box("cab_base", (x0 + 0.002, 7.4, 0.1), (x0 + w - 0.002, 7.98, 0.88), cab, 0.004)
        b.box("cab_handle", (x0 + w / 2 - 0.07, 7.385, 0.8), (x0 + w / 2 + 0.07, 7.4, 0.812), brass, 0.003)
    b.box("worktop", (0.08, 7.37, 0.88), (4.97, 8.0, 0.92), top, 0.006)
    b.box("backsplash", (0.0, 7.985, 0.92), (6.0, 8.0, 1.5),
          b.tiles("backsplash", (0.86, 0.85, 0.8), (0.6, 0.6, 0.58), (0.15, 0.075), 0.15, offset=0.5, axis="xz"), 0)
    for x0, x1 in ((0.1, 1.4), (3.6, 4.95)):
        n = 2
        for i in range(n):
            a = x0 + i * (x1 - x0) / n
            b.box("cab_upper", (a + 0.002, 7.65, 1.5), (a + (x1 - x0) / n - 0.002, 7.98, 2.25), cab, 0.004)
    b.box("sink", (2.15, 7.5, 0.905), (2.85, 7.9, 0.925), metal, 0.004)
    b.box("sink_bowl", (2.2, 7.54, 0.9), (2.8, 7.86, 0.922), b.mat("sink_dark", (0.25, 0.25, 0.25), 0.3, 1.0), 0)
    b.cyl("tap", (2.5, 7.93), 0.92, 1.2, 0.012, metal, segments=12)
    b.box("tap_spout", (2.488, 7.78, 1.18), (2.512, 7.94, 1.2), metal, 0.006)
    b.box("hob", (3.75, 7.5, 0.92), (4.35, 7.9, 0.928), b.mat("hob", (0.02, 0.02, 0.02), 0.08), 0.002)
    b.box("hood", (3.7, 7.6, 1.5), (4.4, 7.98, 1.56), metal, 0.004)
    b.box("fridge", (5.02, 7.3, 0), (5.9, 7.97, 1.95), b.mat("fridge", (0.6, 0.61, 0.62), 0.32, 1.0), 0.008)
    b.box("fridge_gap", (5.02, 7.295, 0.72), (5.9, 7.3, 0.725), black, 0)
    b.box("fridge_handle", (5.08, 7.27, 0.85), (5.1, 7.3, 1.6), metal, 0.004)
    b.cyl("kettle", (1.0, 7.68), 0.92, 1.12, 0.08, b.mat("kettle", (0.75, 0.75, 0.74), 0.25, 1.0), r_top=0.065)
    b.box("board", (1.5, 7.9, 0.92), (1.9, 7.93, 1.22), oak, 0.004)
    for i, c in enumerate([(0.75, 0.2, 0.12), (0.8, 0.55, 0.1), (0.3, 0.45, 0.15)]):
        b.ball("fruit", (4.72 + 0.07 * i, 7.62 + 0.03 * (i % 2), 0.955), 0.035, b.mat(f"fruit_{i}", c, 0.4))
    # a small round table with two stools near the hall wall
    b.cyl("ktable_top", (5.05, 5.85), 0.72, 0.75, 0.42, b.mat("ktable", (0.9, 0.89, 0.86), 0.3))
    b.cyl("ktable_stem", (5.05, 5.85), 0.02, 0.72, 0.03, black, segments=16)
    b.cyl("ktable_base", (5.05, 5.85), 0, 0.02, 0.24, black)
    for x, y in ((4.42, 5.55), (5.3, 6.45)):
        b.cyl("stool_seat", (x, y), 0.44, 0.48, 0.17, oak)
        for a in range(3):
            ang = a * 2.094
            b.cyl("stool_leg", (x + 0.12 * math.cos(ang), y + 0.12 * math.sin(ang)), 0, 0.44, 0.012, black, segments=10)
    b.picture(0, 0.0, +1, 5.7, 6.7, 1.15, 1.85, [(0.86, 0.82, 0.72), (0.62, 0.36, 0.2), (0.25, 0.3, 0.22)], 3.0)
    for x, y in ((1.5, 6.3), (3.0, 6.3), (4.6, 6.3), (3.0, 7.3), (1.2, 7.3)):
        b.downlight(x, y)

    # ---------------- hallway
    b.box("hall_console", (6.25, 0.08, 0.74), (6.95, 0.38, 0.78), walnut, 0.005)
    for x in (6.28, 6.92):
        b.box("hall_console_leg", (x - 0.012, 0.1, 0), (x + 0.012, 0.36, 0.74), black, 0.003)
    b.cyl("hall_lamp_base", (6.42, 0.22), 0.78, 1.0, 0.045, ceramic, r_top=0.03)
    b.cyl("hall_lamp_shade", (6.42, 0.22), 1.0, 1.2, 0.11, shade, r_top=0.085)
    b.light("hall_lamp", "POINT", (6.42, 0.22, 1.08), 3, (1, 0.78, 0.52), size=0.04)
    mirror = b.mat("mirror", (0.9, 0.9, 0.9), 0.02, 1.0)
    b.box("hall_mirror_frame", (6.3, 0.0, 1.05), (6.9, 0.02, 1.85), brass, 0.004)
    b.box("hall_mirror", (6.32, 0.018, 1.07), (6.88, 0.024, 1.83), mirror, 0)
    b.box("runner", (6.28, 2.9, 0), (6.92, 6.3, 0.01), b.mat("runner", (0.2, 0.25, 0.24), 1.0, sheen=0.6), 0.003)
    b.box("shoe_cabinet", (6.06, 6.55, 0), (6.36, 7.75, 0.95), white, 0.005)
    for i in range(3):
        b.box("shoe_cabinet_door", (6.36, 6.57 + i * 0.39, 0.03), (6.368, 6.94 + i * 0.39, 0.93), white, 0.002)
    for i, z in enumerate((1.62, 1.62, 1.62)):
        b.box("hook", (7.11, 6.7 + i * 0.22, z), (7.15, 6.72 + i * 0.22, z + 0.03), brass, 0.004)
    b.box("coat", (7.03, 6.62, 0.95), (7.13, 6.82, 1.63), b.mat("coat", (0.22, 0.24, 0.3), 0.95, sheen=0.4), 0.04,
          smooth=True)
    b.picture(0, 6.05, +1, 3.9, 4.6, 1.2, 1.9, [(0.2, 0.28, 0.3), (0.84, 0.8, 0.7), (0.76, 0.5, 0.26)], 3.5)
    for y in (1.0, 2.9, 4.8, 6.9):
        b.downlight(6.6, y, 12)

    # ---------------- bathroom (tiled walls)
    wall_tile = b.tiles("bath_wall", (0.84, 0.85, 0.83), (0.66, 0.67, 0.66), (0.6, 0.3), 0.12, axis="xz")
    b.wall(1, 0.0, 0.01, 7.25, 10.0, material=wall_tile, base=(False, False))
    b.wall(1, 2.94, 2.95, 7.25, 10.0, material=wall_tile, base=(False, False))
    b.wall(0, 7.25, 7.26, 0.0, 2.95, [(1.0, 1.8, 0, 2.1)], material=wall_tile, base=(False, False))
    b.wall(0, 9.99, 10.0, 0.0, 2.95, [(0.9, 1.6, 1.5, 2.1)], material=wall_tile, base=(False, False))
    b.box("vanity", (8.0, 0.02, 0.3), (9.1, 0.5, 0.8), oak, 0.005)
    for i in range(2):
        b.box("vanity_drawer", (8.02 + i * 0.54, 0.5, 0.32), (8.54 + i * 0.54, 0.51, 0.78), oak, 0.003)
    b.box("vanity_top", (7.98, 0.01, 0.8), (9.12, 0.53, 0.83), top, 0.004)
    b.box("basin", (8.3, 0.1, 0.83), (8.8, 0.46, 0.95), ceramic, 0.03, smooth=True)
    b.box("basin_bowl", (8.34, 0.14, 0.9), (8.76, 0.42, 0.952), b.mat("basin_in", (0.8, 0.8, 0.8), 0.15), 0)
    b.cyl("basin_tap", (8.55, 0.06), 0.83, 1.05, 0.012, metal, segments=12)
    b.box("basin_spout", (8.54, 0.05, 1.03), (8.56, 0.2, 1.05), metal, 0.006)
    b.box("bath_mirror", (8.05, 0.011, 1.1), (9.05, 0.017, 1.95), mirror, 0)
    b.box("bath_mirror_frame", (8.03, 0.01, 1.08), (9.07, 0.014, 1.97), black, 0)
    b.light("mirror_light", "AREA", (8.55, 0.12, 2.05), 5, (1, 0.95, 0.9), size=0.5, rot=(math.radians(35), 0, 0))
    # toilet on the east wall
    b.box("cistern", (9.78, 2.0, 0.4), (9.98, 2.42, 0.82), ceramic, 0.02, smooth=True)
    b.ball("toilet_bowl", (9.52, 2.21, 0.25), 0.2, ceramic, (1.35, 0.95, 1.1))
    b.box("toilet_seat", (9.26, 2.02, 0.42), (9.78, 2.4, 0.45), ceramic, 0.015, smooth=True)
    # walk-in shower in the north-west corner
    b.box("shower_tray", (7.26, 2.05, 0), (8.5, 2.94, 0.04), ceramic, 0.008)
    b.sheet("shower_glass", 0, 8.5, 2.05, 2.94, 0.04, 2.05, b.glass())
    b.sheet("shower_glass", 1, 2.05, 7.9, 8.5, 0.04, 2.05, b.glass())
    b.box("shower_rail", (7.9, 2.04, 2.05), (8.51, 2.06, 2.07), metal, 0.003)
    b.box("shower_rail", (8.49, 2.04, 2.05), (8.51, 2.94, 2.07), metal, 0.003)
    b.cyl("shower_pipe", (7.3, 2.5), 1.0, 2.1, 0.012, metal, segments=12)
    b.cyl("shower_head", (7.42, 2.5), 2.08, 2.1, 0.11, metal)
    b.box("shower_arm", (7.3, 2.49, 2.09), (7.42, 2.51, 2.11), metal, 0.004)
    b.box("towel_rail", (9.1, 2.9, 1.2), (9.8, 2.92, 1.22), metal, 0.006)
    b.box("towel", (9.2, 2.87, 0.75), (9.65, 2.93, 1.24), b.mat("towel", (0.78, 0.72, 0.62), 1.0, sheen=0.5), 0.02,
          smooth=True)
    b.box("bath_mat", (8.6, 2.15, 0), (9.2, 2.6, 0.012), b.mat("bath_mat", (0.75, 0.74, 0.7), 1.0, sheen=0.6), 0.004)
    for x, y in ((8.0, 1.4), (9.2, 1.4), (7.9, 2.5)):
        b.downlight(x, y, 18)

    # ---------------- bedroom (bed head on the north wall)
    b.box("accent_wall", (7.25, 7.985, 0.08), (10.0, 8.0, H), b.mat("accent", (0.36, 0.44, 0.4), 0.8), 0)
    b.box("bed_frame", (7.9, 5.9, 0.08), (9.55, 7.97, 0.32), oak, 0.008)
    b.box("headboard", (7.85, 7.88, 0.08), (9.6, 7.97, 1.15), b.mat("headboard", (0.5, 0.46, 0.4), 0.95, sheen=0.4),
          0.03, smooth=True)
    b.box("mattress", (7.95, 5.95, 0.3), (9.5, 7.9, 0.52), linen, 0.05, smooth=True)
    b.box("duvet", (7.92, 5.92, 0.42), (9.53, 7.3, 0.6), b.mat("duvet", (0.8, 0.79, 0.76), 0.95, sheen=0.3), 0.07,
          smooth=True)
    b.box("throw", (7.9, 5.9, 0.5), (9.55, 6.45, 0.63), b.mat("throw", (0.62, 0.4, 0.26), 0.95, sheen=0.5), 0.05,
          smooth=True)
    for x in (8.02, 8.78):
        b.box("pillow", (x, 7.38, 0.5), (x + 0.68, 7.85, 0.7), linen, 0.09, smooth=True)
    b.box("pillow_front", (8.45, 7.25, 0.55), (9.0, 7.42, 0.88), cushion_a, 0.07, smooth=True)
    for x0 in (7.38, 9.57):
        b.box("nightstand", (x0, 7.55, 0.12), (x0 + 0.38, 7.95, 0.52), walnut, 0.006)
        b.box("nightstand_leg", (x0 + 0.03, 7.6, 0), (x0 + 0.35, 7.9, 0.12), black, 0.004)
        b.cyl("bed_lamp_base", (x0 + 0.19, 7.75), 0.52, 0.72, 0.035, brass, r_top=0.02)
        b.cyl("bed_lamp_shade", (x0 + 0.19, 7.75), 0.72, 0.9, 0.1, shade, r_top=0.075)
        b.light("bed_lamp", "POINT", (x0 + 0.19, 7.75, 0.8), 3, (1, 0.78, 0.52), size=0.04)
    # wardrobe on the south wall
    ward = b.mat("wardrobe", (0.86, 0.85, 0.82), 0.4)
    b.box("wardrobe", (7.3, 3.06, 0), (9.4, 3.66, 2.4), ward, 0.004)
    for i in range(3):
        b.box("wardrobe_door", (7.31 + i * 0.695, 3.66, 0.04), (7.995 + i * 0.695, 3.672, 2.38), ward, 0.003)
        b.box("wardrobe_handle", (7.93 + i * 0.695 - (0.6 if i == 2 else 0), 3.672, 0.95),
              (7.945 + i * 0.695 - (0.6 if i == 2 else 0), 3.69, 1.25), brass, 0.003)
    b.box("bed_rug", (7.5, 5.0, 0), (9.9, 6.6, 0.012), b.mat("bed_rug", (0.7, 0.67, 0.6), 1.0, sheen=0.6), 0.004)
    b.curtain("curtain", 0, 9.91, 3.75, 4.2, 0.03, 2.6, sheer)
    b.curtain("curtain", 0, 9.91, 5.8, 6.3, 0.03, 2.6, sheer)
    b.box("curtain_rod", (9.9, 3.7, 2.6), (9.925, 6.35, 2.625), black, 0.004)
    b.picture(0, 7.25, +1, 3.9, 4.7, 1.25, 1.95, [(0.84, 0.8, 0.72), (0.36, 0.44, 0.4), (0.7, 0.45, 0.28)], 3.0)
    for x, y in ((8.6, 4.3), (8.6, 5.6), (8.7, 6.9)):
        b.downlight(x, y, 12)

    # ---------------- outside: ground far below, and a ring of plain buildings
    ground = b.mat("ground", (0.12, 0.115, 0.1), 0.9)
    b.box("ground", (-300, -300, -10.5), (300, 300, -10), ground, 0, coll=b.outside)
    tones = [(0.42, 0.37, 0.3), (0.36, 0.32, 0.27), (0.48, 0.44, 0.38), (0.3, 0.27, 0.24), (0.4, 0.34, 0.26)]
    for i in range(46):
        ang = b.rng.uniform(0, 2 * math.pi)
        dist = b.rng.uniform(45, 160)
        cx, cy = 5 + dist * math.cos(ang), 4 + dist * math.sin(ang)
        wx, wy, tall = b.rng.uniform(12, 26), b.rng.uniform(12, 26), b.rng.uniform(5, 15 + dist * 0.1)
        c = b.rng.choice(tones)
        b.box("building", (cx - wx / 2, cy - wy / 2, -10), (cx + wx / 2, cy + wy / 2, -10 + tall),
              b.tiles(f"building_{tones.index(c)}", (0.1, 0.12, 0.14), c, (2.4, 3.0), 0.3, axis="xz", mortar=0.42),
              0, coll=b.outside)

    # daylight
    world = bpy.data.worlds.new("sky")
    b.scene.world = world
    try:
        world.use_nodes = True
    except Exception:
        pass
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    for attr, value in (("sun_disc", False), ("sun_elevation", math.radians(38)),
                        ("sun_rotation", math.radians(-25))):
        try:
            setattr(sky, attr, value)
        except Exception:
            pass
    bg.inputs["Strength"].default_value = 0.3
    nt.links.new(sky.outputs[0], bg.inputs["Color"])
    nt.links.new(bg.outputs[0], out.inputs["Surface"])
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy = 7.0
    sun.angle = math.radians(1.2)
    sun.color = (1, 0.95, 0.88)
    so = bpy.data.objects.new("sun", sun)
    # the sun sits to the south-west, 38 degrees up, so it comes in through the big window
    az, el = math.radians(-112), math.radians(38)
    from mathutils import Vector
    direction = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    so.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    b.scene.collection.objects.link(so)
    return b


# -------------------------------------------------------------------- render

def setup_render(b, width, samples):
    s = b.scene
    s.render.engine = "CYCLES"
    c = s.cycles
    c.device = "CPU"
    threads = int(__import__("os").environ.get("APT_THREADS", "0"))
    if threads:
        s.render.threads_mode = "FIXED"
        s.render.threads = threads
    c.samples = samples
    c.use_adaptive_sampling = False
    c.use_denoising = True
    try:
        c.denoiser = "OPENIMAGEDENOISE"
        c.denoising_input_passes = "RGB_ALBEDO_NORMAL"
        if width > 8192:                # cleaning a 120-megapixel picture is most of the work; this halves it
            c.denoising_prefilter = "FAST"
            c.denoising_quality = "BALANCED"
    except Exception:
        pass
    c.max_bounces = 5
    c.diffuse_bounces = 3
    c.glossy_bounces = 3
    c.transmission_bounces = 8
    c.transparent_max_bounces = 8
    c.sample_clamp_indirect = 8.0
    c.use_fast_gi = True                 # ambient light after two bounces: much faster, looks the same
    c.fast_gi_method = "REPLACE"
    c.ao_bounces_render = 3
    c.caustics_reflective = False
    c.caustics_refractive = False
    s.render.resolution_x = width
    s.render.resolution_y = width // 2
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "JPEG"
    s.render.image_settings.quality = 95
    for look in ("AgX - Medium High Contrast", "Medium High Contrast"):
        try:
            s.view_settings.view_transform = "AgX"
            s.view_settings.look = look
            break
        except Exception:
            continue
    s.view_settings.exposure = float(__import__("os").environ.get("APT_EXPOSURE", "0.38"))
    cam = b.bpy.data.cameras.new("pano")
    cam.type = "PANO"
    try:
        cam.panorama_type = "EQUIRECTANGULAR"
    except Exception:
        cam.cycles.panorama_type = "EQUIRECTANGULAR"
    cam.clip_start = 0.02
    ob = b.bpy.data.objects.new("pano", cam)
    s.collection.objects.link(ob)
    s.camera = ob
    return ob


def render_pano(b, cam, position, heading_deg, path, *, strip=2600, overlap=24):
    """heading: where the centre of the photo looks, degrees CCW from +x.

    A full-size photo (15520 x 7760) does not fit in memory in one go, so wide photos are
    rendered in upright strips that overlap a little and are blended together.
    """
    cam.location = position
    cam.rotation_euler = (math.radians(90), 0, math.radians(heading_deg - 90))
    r = b.scene.render
    width, height = r.resolution_x, r.resolution_y
    if width <= 8192:
        r.filepath = str(path)
        b.bpy.ops.render.render(write_still=True)
        return
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    path = Path(path)
    full = np.zeros((height, width, 3), np.uint8)
    r.use_border = r.use_crop_to_border = True
    r.use_persistent_data = True
    r.border_min_y, r.border_max_y = 0.0, 1.0
    fmt, r.image_settings.file_format = r.image_settings.file_format, "PNG"
    part = path.with_suffix(".strip.png")
    for x0 in range(0, width, strip):
        left, right = max(0, x0 - overlap), min(width, x0 + strip)
        r.border_min_x, r.border_max_x = left / width, right / width
        r.filepath = str(part)
        b.bpy.ops.render.render(write_still=True)
        got = np.asarray(Image.open(part).convert("RGB"))
        if got.shape[1] != right - left:
            raise RuntimeError(f"strip is {got.shape[1]} pixels wide, expected {right - left}")
        if left < x0:
            n = x0 - left
            k = np.linspace(0, 1, n, dtype=np.float32)[None, :, None]
            full[:, left:x0] = (full[:, left:x0] * (1 - k) + got[:, :n] * k + 0.5).astype(np.uint8)
            got = got[:, n:]
        full[:, x0:right] = got
    part.unlink()
    r.use_border = r.use_crop_to_border = False
    r.image_settings.file_format = fmt
    Image.fromarray(full).save(path, "JPEG", quality=95, subsampling=0)


# --------------------------------------------------------------------- lidar

def make_bvh(b):
    """One ray-casting structure for everything indoors, plus a colour per triangle."""
    from mathutils.bvhtree import BVHTree
    bpy = b.bpy
    dg = bpy.context.evaluated_depsgraph_get()
    verts, polys, colors = [], [], []
    for ob in b.inside.objects:
        if "glass" in ob.name:          # a laser scanner sees through clear glass
            continue
        if ob.type != "MESH":
            continue
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        base = len(verts)
        mw = ob.matrix_world
        verts.extend((mw @ v.co)[:] for v in me.vertices)
        mat = ob.data.materials[0] if ob.data.materials else None
        col = list(mat.get("lidar_color", (0.7, 0.7, 0.7))) if mat else [0.7, 0.7, 0.7]
        for t in me.loop_triangles:
            polys.append(tuple(base + i for i in t.vertices))
            colors.append(col)
        ev.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys, all_triangles=True), np.array(colors, np.float32)


def true_depth(bvh, position, heading_deg, width=1024):
    """Distance to the nearest surface for every direction of a photo (rows top to bottom)."""
    from mathutils import Vector
    height = width // 2
    out = np.zeros((height, width), np.float32)
    o = Vector(position)
    theta = (0.5 - (np.arange(width) + 0.5) / width) * 2 * np.pi + math.radians(heading_deg)
    phi = (0.5 - (np.arange(height) + 0.5) / height) * np.pi
    ct, st = np.cos(theta), np.sin(theta)
    for r in range(height):
        cp, sp = math.cos(phi[r]), math.sin(phi[r])
        for c in range(width):
            hit = bvh.ray_cast(o, Vector((cp * ct[c], cp * st[c], sp)), 60.0)
            out[r, c] = hit[3] if hit[0] is not None else 0.0
    return out


def scan(bvh, colors, traj, still, rng, *, rays_moving=3200, rays_still=260, noise=0.008,
         min_range=0.5, max_range=30.0):
    """What a 16-line LiDAR carried along the path would record.

    While it is carried the scanner is swept up and down, as people do to reach
    floors and ceilings. Each return gets a little range noise, and anything
    closer than the scanner's minimum range is lost.
    """
    from mathutils import Quaternion, Vector
    lines = np.radians(np.linspace(-20, 20, 16))
    pts, rgb = [], []
    n = len(traj.t)
    for i in range(n):
        q = traj.quat[i]
        rot = Quaternion((q[3], q[0], q[1], q[2]))
        if not still[i]:
            t = traj.t[i] - traj.t[0]
            sweep = Quaternion((0, 1, 0), math.radians(68) * math.sin(t * 2 * math.pi * 0.45)) @ \
                Quaternion((1, 0, 0), math.radians(30) * math.sin(t * 2 * math.pi * 0.31 + 1.0))
            rot = rot @ sweep
        o = Vector(traj.xyz[i])
        k = rays_still if still[i] else rays_moving
        az = rng.uniform(0, 2 * np.pi, k)
        el = lines[rng.integers(0, 16, k)] + rng.normal(0, math.radians(0.3), k)
        ce = np.cos(el)
        local = np.column_stack([ce * np.cos(az), ce * np.sin(az), np.sin(el)])
        for d in local:
            world = rot @ Vector(d)
            hit = bvh.ray_cast(o, world, max_range)
            if hit[0] is None or hit[3] < min_range:
                continue
            r = hit[3] + rng.normal(0, noise)
            pts.append((o + world * r)[:])
            rgb.append(colors[hit[2]])
    xyz = np.array(pts, np.float32)
    shade = rng.uniform(0.85, 1.0, len(xyz))[:, None]
    # material colours are linear light; a scanner's camera stores them as display values
    seen = np.clip(np.array(rgb, np.float32) * shade, 0, 1) ** (1 / 2.2)
    return xyz, (seen * 255).astype(np.uint8)


# ----------------------------------------------------------------------- job

def make_job(out_dir, *, width=4096, samples=24, seed=7, only=None, skip_render=False, log=print):
    from .cloud import Cloud, thin, write_ply
    from .rig import Rig
    from .simulate import walk_path
    from .trajectory import write_tum

    out = Path(out_dir)
    (out / "photos").mkdir(parents=True, exist_ok=True)
    (out / "truth").mkdir(exist_ok=True)
    rng = np.random.default_rng(seed)
    t0 = time.time()
    b = build_scene()
    log(f"scene built: {len(b.inside.objects)} objects indoors  ({time.time() - t0:.0f} s)")

    rig = Rig(camera_offset=(0.0, 0.0, CAMERA_UP), camera_yaw_deg=90.0, name="simulated rig")
    rig.save(out / "rig.json")
    traj, windows = walk_path(STOPS, rng, order=ORDER, scanner_height=SCANNER_Z, start=(2.0, 0.9))
    write_tum(out / "trajectory.txt", traj)

    camera_epoch = datetime(2027, 1, 10, 11, 30, 0, tzinfo=timezone.utc).timestamp()
    t_start = float(traj.t[0])
    truth, marks = [], []
    for i, st in enumerate(STOPS):
        w0, w1 = windows[i]
        cam_pos = (st["xy"][0], st["xy"][1], SCANNER_Z + CAMERA_UP)
        heading = (st["yaw"] + rig.camera_yaw_deg + 180.0) % 360.0 - 180.0
        shot = w0 + 6.0 + float(rng.uniform(0, 0.9))
        stamp = datetime.fromtimestamp(camera_epoch + (shot - t_start), tz=timezone.utc)
        name = f"IMG_{stamp:%Y%m%d_%H%M%S}_00_{i + 1:03d}.jpg"
        marks.append(w0 + 3.0)
        truth.append({"file": name, "label": st["label"], "position": list(cam_pos), "heading": heading,
                      "stop": [w0, w1]})

    bvh, colors = make_bvh(b)
    cams = np.array([p["position"] for p in truth])
    from mathutils import Vector
    for i, p in enumerate(truth):
        p["links"] = []
        for j in range(len(truth)):
            d = cams[j] - cams[i]
            dist = float(np.linalg.norm(d))
            if j == i or dist > 7.0:
                continue
            hit = bvh.ray_cast(Vector(cams[i]), Vector(d / dist), dist)
            if hit[0] is None:
                p["links"].append(truth[j]["file"])

    (out / "marks.txt").write_text(
        "# one scanner-clock time per photo stop\n" + "\n".join(f"{m:.3f}" for m in marks) + "\n", encoding="utf-8")
    info = {"clock_offset": t_start - camera_epoch, "floor_z": 0.0, "photos": truth,
            "note": "Simulated data. Not from a real scanner or a real camera."}
    (out / "truth.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    (out / "job.json").write_text(json.dumps({
        "title": "Garden City apartment", "client": "Sample data",
        "labels": {p["file"]: p["label"] for p in truth}}, indent=2), encoding="utf-8")

    (out / "annotations.json").write_text(json.dumps(SAMPLE_NOTES, indent=1), encoding="utf-8")

    if not (out / "cloud.ply").exists():
        t1 = time.time()
        still = np.zeros(len(traj.t), bool)
        for w0, w1 in windows.values():
            still |= (traj.t >= w0 - 1.5) & (traj.t <= w1 + 0.5)
        xyz, rgb = scan(bvh, colors, traj, still, rng)
        cloud = thin(Cloud(xyz=xyz, rgb=rgb), 0.008)
        write_ply(out / "cloud.ply", cloud)
        log(f"lidar: {len(xyz):,} returns, {len(cloud):,} kept  ({time.time() - t1:.0f} s)")

    todo = list(range(len(truth))) if only is None else [i for i in only if i < len(truth)]
    for i in todo:
        p = truth[i]
        dpath = out / "truth" / f"depth_{i + 1:03d}.npy"
        if not dpath.exists():
            np.save(dpath, true_depth(bvh, p["position"], p["heading"], 512).astype(np.float16))
    if not skip_render:
        cam = setup_render(b, width, samples)
        for i in todo:
            p = truth[i]
            target = out / "photos" / p["file"]
            if target.exists():
                continue
            t1 = time.time()
            render_pano(b, cam, p["position"], p["heading"], target)
            log(f"rendered {p['file']}  {p['label']}  ({time.time() - t1:.0f} s)")
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(description="Render the sample apartment job with Blender.")
    ap.add_argument("out", help="job folder to write")
    ap.add_argument("--width", type=int, default=4096, help="width of each 360 photo in pixels")
    ap.add_argument("--samples", type=int, default=24, help="render quality (light samples per pixel)")
    ap.add_argument("--only", type=int, nargs="*", default=None, help="render only these stops, in this order (1-based)")
    ap.add_argument("--skip-render", action="store_true", help="everything except the photos")
    args = ap.parse_args(argv)
    only = None if args.only is None else [i - 1 for i in args.only]
    make_job(args.out, width=args.width, samples=args.samples, only=only, skip_render=args.skip_render)
    print(f"Sample job written to {args.out}")


if __name__ == "__main__":
    main()
