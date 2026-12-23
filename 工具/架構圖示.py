"""用 Blender 算出總覽頁「系統架構」的立體圖示（照片質感的 PNG，背景透明）。

整張場景圖（總覽頁現在用這個）不要直接跑這支，跑：
    python 工具/專案總覽.py --scene <blender 執行檔>
它會把架構資料整理好交給這支，算出 docs/圖/架構/場景.jpg 與 場景.json（每個方塊在圖上的位置）。

單張小圖（場景圖過期時的備用）用法，Blender 可攜版或安裝版都行，不用開畫面：
    blender -b --python 工具/架構圖示.py -- --out docs/圖/架構
    blender -b --python 工具/架構圖示.py -- --only server-ok gpu-go --samples 64   # 只算幾張、快速預覽

圖示 × 色調：server、db、router、gpu、cloud、people、person、phone × ok（青綠）、go（藍）、no（灰）、ext（土色）。
只算 專案總覽.json 架構圖真的用到的組合（見 USED）。每張 CPU 算約 1 到 2 分鐘。
算完 工具/專案總覽.py 會自動改用這些 PNG；沒有 PNG 的組合退回 SVG 小圖。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
TONES = {   # 跟 system.css 的色票同一家：主體色、暗部
    "ok": ((0.055, 0.486, 0.525), (0.03, 0.30, 0.33)),
    "go": ((0.184, 0.373, 0.620), (0.10, 0.22, 0.40)),
    "no": ((0.604, 0.639, 0.678), (0.40, 0.43, 0.47)),
    "ext": ((0.663, 0.557, 0.400), (0.45, 0.36, 0.24)),
}
USED = ["server-ok", "server-go", "server-no", "db-ok", "router-ok", "router-go", "gpu-ok", "gpu-go",
        "cloud-ext", "people-ok", "person-ok", "phone-no"]


# ── 小工具 ──────────────────────────────────────────────────────────────
def srgb(c):
    """0–1 sRGB → 線性，Blender 的顏色欄位吃線性值。"""
    return tuple((v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in c) + (1.0,)


def material(name, color, *, metallic=0.0, roughness=0.45, coat=0.0, emission=None, strength=0.0,
             subsurface=0.0, anisotropic=0.0, transmission=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    want = {"Base Color": srgb(color), "Metallic": metallic, "Roughness": roughness, "Coat Weight": coat,
            "Subsurface Weight": subsurface, "Anisotropic": anisotropic, "Transmission Weight": transmission}
    if emission:
        want.update({"Emission Color": srgb(emission), "Emission Strength": strength})
    for key, val in want.items():
        if key in bsdf.inputs:   # 不同版本的欄位名稱略有差，沒有的就跳過
            bsdf.inputs[key].default_value = val
    if subsurface and "Subsurface Radius" in bsdf.inputs:
        bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.6, 0.4)
    return mat


def bevel(obj, width=0.03, segments=5):
    mod = obj.modifiers.new("bevel", "BEVEL")
    mod.width, mod.segments, mod.limit_method = width, segments, "ANGLE"
    mod.harden_normals = True
    smooth(obj, 35)


def smooth(obj, angle=35):
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    try:
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(angle))
    except Exception:
        try:
            bpy.ops.object.shade_smooth()
        except Exception:
            pass
    obj.select_set(False)


def box(name, size, loc, mat, bev=0.03, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    o = bpy.context.object
    o.name, o.scale = name, size
    bpy.ops.object.transform_apply(scale=True)
    o.data.materials.append(mat)
    if bev:
        bevel(o, bev)
    return o


def cyl(name, r, h, loc, mat, bev=0.03, verts=96, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=h, location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    if bev:
        bevel(o, bev)
    else:
        smooth(o)
    return o


def ball(name, r, loc, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=r, location=loc)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    smooth(o, 60)
    return o


def blobs(name, parts, mat, resolution=0.06):
    """幾顆球融在一起（metaball），做雲和人形最自然。parts = [(x, y, z, 半徑), …]"""
    mb = bpy.data.metaballs.new(name)
    mb.resolution, mb.render_resolution = resolution, resolution
    for x, y, z, r in parts:
        el = mb.elements.new()
        el.co, el.radius = (x, y, z), r
    o = bpy.data.objects.new(name, mb)
    bpy.context.collection.objects.link(o)
    mb.materials.append(mat)
    return o


# ── 七種圖示 ──────────────────────────────────────────────────────────────
def server(tone):
    body, dark = TONES[tone]
    steel = material("steel", (0.78, 0.80, 0.82), metallic=1.0, roughness=0.32, anisotropic=0.6)
    paint = material("paint", body, roughness=0.38, coat=0.4)
    bezel = material("bezel", (0.10, 0.11, 0.12), roughness=0.55)
    mesh = material("mesh", (0.05, 0.05, 0.06), roughness=0.9)
    green = material("led-g", (0.2, 1.0, 0.4), emission=(0.3, 1.0, 0.45), strength=6)
    amber = material("led-a", (1.0, 0.7, 0.2), emission=(1.0, 0.65, 0.2), strength=5)
    for k, z in enumerate((0.32, 0.98)):          # 兩台 2U 機箱疊起來
        box(f"chassis{k}", (2.3, 1.6, 0.6), (0, 0, z), paint, 0.025)
        box(f"front{k}", (2.26, 0.06, 0.52), (0, -0.82, z), material(f"trim{k}", dark, roughness=0.3, coat=0.5), 0.015)
        for i in range(3):                        # 三個硬碟抽取匣
            box(f"bay{k}{i}", (0.5, 0.04, 0.36), (-0.78 + i * 0.56, -0.86, z), bezel, 0.01)
            box(f"handle{k}{i}", (0.42, 0.03, 0.06), (-0.78 + i * 0.56, -0.885, z - 0.12), steel, 0.008)
        box(f"vent{k}", (0.42, 0.03, 0.38), (0.88, -0.86, z), mesh, 0.01)
        for i in range(3):                        # 指示燈
            cyl(f"led{k}{i}", 0.03, 0.02, (0.72 + i * 0.1, -0.885, z + 0.2), green if i < 2 else amber, 0, 24, (math.pi / 2, 0, 0))
    for x in (-1.2, 1.2):                         # 機櫃耳朵
        box(f"ear{x}", (0.1, 0.05, 1.4), (x, -0.8, 0.7), steel, 0.01)


def db(tone):
    body, dark = TONES[tone]
    gloss = material("gloss", body, roughness=0.22, coat=1.0)
    rim = material("rim", (0.85, 0.86, 0.88), metallic=1.0, roughness=0.25)
    for k in range(3):
        z = 0.26 + k * 0.6
        cyl(f"disk{k}", 1.05, 0.5, (0, 0, z), gloss, 0.06)
        cyl(f"ring{k}", 1.06, 0.05, (0, 0, z + 0.27), rim, 0.012)


def router(tone):
    body, dark = TONES[tone]
    shell = material("shell", body, roughness=0.3, coat=0.6)
    top = material("top", (0.09, 0.10, 0.11), roughness=0.2, coat=0.8)
    glow = material("glow", (0.7, 1.0, 1.0), emission=(0.55, 0.95, 1.0), strength=3.5)
    steel = material("steel", (0.75, 0.77, 0.80), metallic=1.0, roughness=0.3)
    cyl("puck", 1.3, 0.42, (0, 0, 0.21), shell, 0.08)
    cyl("face", 1.08, 0.04, (0, 0, 0.44), top, 0.01)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.82, minor_radius=0.035, location=(0, 0, 0.465), major_segments=128)
    ring = bpy.context.object
    ring.data.materials.append(glow)
    smooth(ring, 60)
    for a in (-0.35, 0.35):                       # 兩根短天線
        cyl(f"ant{a}", 0.05, 0.9, (a, 0.9, 0.75), steel, 0.015, 32, (math.radians(-18), 0, 0))
        ball(f"tip{a}", 0.07, (a, 0.9 + 0.9 * 0.5 * math.sin(math.radians(18)), 0.75 + 0.45 * math.cos(math.radians(18))), shell)


def gpu(tone):
    body, dark = TONES[tone]
    shroud = material("shroud", body, roughness=0.35, coat=0.5)
    pcb = material("pcb", (0.05, 0.16, 0.09), roughness=0.5)
    black = material("black", (0.06, 0.06, 0.07), roughness=0.6)
    alu = material("alu", (0.80, 0.82, 0.85), metallic=1.0, roughness=0.28, anisotropic=0.5)
    gold = material("gold", (1.0, 0.78, 0.35), metallic=1.0, roughness=0.3)
    rot = (math.radians(90), 0, 0)                # 顯示卡立起來擺，看得到風扇
    box("pcb", (2.6, 0.04, 1.1), (0, 0.18, 0.65), pcb, 0.005)
    box("shroud", (2.7, 0.3, 1.15), (0, 0, 0.66), shroud, 0.04)
    box("backplate", (2.6, 0.03, 1.08), (0, 0.37, 0.66), alu, 0.005)
    box("fingers", (1.3, 0.05, 0.1), (-0.4, 0.18, 0.06), gold, 0.005)
    box("bracket", (0.08, 0.4, 1.25), (1.4, 0.1, 0.66), alu, 0.01)
    for x in (-0.6, 0.6):
        cyl(f"recess{x}", 0.5, 0.06, (x, -0.14, 0.66), black, 0.01, 96, rot)
        cyl(f"hub{x}", 0.16, 0.08, (x, -0.17, 0.66), shroud, 0.02, 48, rot)
        for i in range(9):                        # 九片扇葉：先扭一個角度，再繞風扇軸排一圈
            ang = i * 2 * math.pi / 9
            box(f"blade{x}{i}", (0.34, 0.02, 0.12), (x + 0.27 * math.cos(ang), -0.155, 0.66 + 0.27 * math.sin(ang)),
                black, 0.004, (math.radians(28), -ang, 0))

def to_mesh(obj):
    """metaball 轉成一般網格：相機才框得準，也才能打平滑。"""
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.convert(target="MESH")
    smooth(bpy.context.object, 80)
    return bpy.context.object


def cloud(tone):
    body, dark = TONES[tone]
    soft = material("soft", tuple(min(1, v * 0.16 + 0.86) for v in body), roughness=0.42, subsurface=0.3,
                    emission=tuple(min(1, v * 0.3 + 0.7) for v in body), strength=0.22)
    z = 1.05                                      # 浮在半空，影子落在下面才像雲
    to_mesh(blobs("cloud", [(0, 0, z + 0.25, 0.8), (-0.8, 0, z, 0.62), (0.85, 0, z + 0.02, 0.66), (0.3, 0.1, z + 0.62, 0.62),
                            (-0.35, -0.1, z + 0.5, 0.56), (1.35, 0, z - 0.1, 0.44), (-1.3, 0, z - 0.1, 0.42),
                            (0.1, -0.3, z - 0.05, 0.6), (0.2, 0.3, z - 0.05, 0.6)], soft, 0.05)).rotation_euler = (0, 0, math.radians(38))   # 長邊正對相機


def figure(x, y, scale, mat, name):
    """西洋棋兵那種人形：圓頭加上寬肩窄腰的身體。"""
    s = scale
    ball(f"{name}-head", 0.42 * s, (x, y, 1.56 * s), mat)
    bpy.ops.mesh.primitive_cone_add(vertices=96, radius1=0.78 * s, radius2=0.40 * s, depth=1.15 * s, location=(x, y, 0.60 * s))
    torso = bpy.context.object
    torso.name = f"{name}-body"
    torso.data.materials.append(mat)
    bevel(torso, 0.22 * s, 10)


def people(tone):
    body, dark = TONES[tone]
    figure(0.55, 0.55, 0.92, material("back", dark, roughness=0.32, coat=0.6), "p2")
    figure(-0.45, -0.35, 1.0, material("front", body, roughness=0.32, coat=0.6), "p1")


def person(tone):
    body, dark = TONES[tone]
    figure(0, 0, 1.05, material("skin", body, roughness=0.32, coat=0.6), "p1")
    cyl("badge", 0.13, 0.03, (0.2, -0.62, 0.75), material("badge", (0.95, 0.8, 0.35), metallic=1.0, roughness=0.25), 0.008, 48, (math.radians(72), 0, 0))


def phone(tone):
    body, dark = TONES[tone]
    frame_m = material("frame", body, metallic=1.0, roughness=0.28)
    glass = material("glass", (0.02, 0.025, 0.03), roughness=0.08, coat=1.0)
    red = material("rec", (1.0, 0.2, 0.2), emission=(1.0, 0.18, 0.15), strength=5)
    wave = material("wave", (0.6, 0.95, 1.0), emission=(0.5, 0.9, 1.0), strength=2.5)
    tilt = (math.radians(-14), 0, math.radians(-12))          # 往後靠一點，像立在桌上
    parent = bpy.data.objects.new("phone", None)
    bpy.context.collection.objects.link(parent)
    parts = [box("body", (1.05, 0.12, 2.1), (0, 0, 1.08), frame_m, 0.05),
             box("screen", (0.95, 0.02, 1.98), (0, -0.065, 1.08), glass, 0.008),
             cyl("rec", 0.17, 0.02, (0, -0.08, 0.5), red, 0, 48, (math.pi / 2, 0, 0)),
             box("island", (0.3, 0.02, 0.08), (0, -0.08, 1.92), material("island", (0, 0, 0), roughness=0.3), 0.008)]
    for i, h in enumerate((0.18, 0.42, 0.7, 0.34, 0.56, 0.24, 0.48)):   # 螢幕上的聲波
        parts.append(box(f"bar{i}", (0.06, 0.015, h), (-0.33 + i * 0.11, -0.08, 1.25), wave, 0.004))
    for o in parts:
        o.parent = parent
    parent.rotation_euler = tilt


BUILD = {"phone": phone, "server": server, "db": db, "router": router, "gpu": gpu, "cloud": cloud, "people": people, "person": person}


# ── 攝影棚：燈光、地板陰影、相機、輸出 ──────────────────────────────────────
def studio(samples):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    try:
        sc.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    sc.render.film_transparent = True
    sc.render.resolution_x = sc.render.resolution_y = 288
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    for name, look in (("AgX", "AgX - Punchy"), ("Filmic", "High Contrast")):
        try:
            sc.view_settings.view_transform, sc.view_settings.look = name, look
            break
        except Exception:
            continue
    world = bpy.data.worlds.new("studio")
    sc.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0.75, 0.80, 0.86, 1), 0.32   # 淡藍天光，映在金屬上才像真的

    def lamp(name, loc, energy, size, color=(1, 1, 1), shadow=True):
        data = bpy.data.lights.new(name, "AREA")
        data.energy, data.size, data.color = energy, size, color
        data.use_shadow = shadow
        o = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(o)
        o.location = loc
        direction = Vector((0, 0, 0.7)) - Vector(loc)
        o.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    lamp("key", (2.5, -4.0, 6.5), 520, 2.4, (1.0, 0.96, 0.9))
    lamp("fill", (-5, -3, 3), 110, 4.0, (0.9, 0.95, 1.0), shadow=False)
    lamp("rim", (-1.5, 5, 4.5), 330, 2.0, (0.95, 0.98, 1.0), shadow=False)

    bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
    floor = bpy.context.object
    floor.name = "floor"
    floor.is_shadow_catcher = True             # 只留影子，地板本身透明

    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens = 60
    cam = bpy.data.objects.new("cam", cam_data)
    bpy.context.collection.objects.link(cam)
    sc.camera = cam
    cam.location = (4.6, -5.8, 4.2)
    target = bpy.data.objects.new("aim", None)
    bpy.context.collection.objects.link(target)
    target.location = (0, 0, 0.7)
    con = cam.constraints.new("TRACK_TO")
    con.target, con.track_axis, con.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
    return sc, floor, cam


def frame(cam, floor):
    """把相機拉到剛好框住物件（留一點邊）。"""
    bpy.ops.object.select_all(action="DESELECT")
    for o in bpy.context.scene.objects:
        if o.type in {"MESH", "META"} and o is not floor:
            o.select_set(True)
    try:
        bpy.ops.view3d.camera_to_view_selected()
        cam.data.lens *= 0.74   # 留邊，影子才不會被裁掉
    except Exception:
        pass


# ── 整張場景：把架構資料排成一個立體沙盤 ─────────────────────────────────
CX, DY, SLAB, ELEV = 4.1, 6.9, 0.14, 40      # 欄距、排距、底板厚度、相機仰角
TURN = math.radians(-30)                     # 每個物件自己轉一點，正面的相機才看得到側面
BIGGER = {"person": 1.15, "people": 1.15, "phone": 1.2, "cloud": 0.95}


def layout(spec):
    """算每個節點的位置。超過四個的欄拆成前後兩排，圖才不會太高。回傳（節點字典、每排屬於哪一欄）。"""
    cols, owner = [], []
    for lane in range(len(spec["欄"])):
        items = [n for n in spec["節點"] if n["欄"] == lane]
        half = math.ceil(len(items) / 2)
        for part in ([items[:half], items[half:]] if len(items) > 4 else [items]):
            cols.append(part)
            owner.append(lane)
    framed = {lane for box_ in spec["框"] for lane in box_["欄"]}
    for ci, part in enumerate(cols):
        for k, n in enumerate(part):
            n["X"], n["Y"], n["col"] = ci * CX, ((len(part) - 1) / 2 - k) * DY, ci
    return {n["代號"]: n for n in spec["節點"]}, owner


def place(n):
    """蓋一個節點的物件，整組搬到它的位置。"""
    before = set(bpy.data.objects)
    BUILD[n["圖"]](n["tone"])
    root = bpy.data.objects.new("node-" + n["代號"], None)
    bpy.context.collection.objects.link(root)
    for o in bpy.data.objects:
        if o not in before and o is not root and o.parent is None:
            o.parent = root
    root.location = (n["X"], n["Y"], SLAB)
    root.rotation_euler = (0, 0, TURN)
    root.scale = (BIGGER.get(n["圖"], 1.0),) * 3


def tube(name, pts, radius, mat, dashed=False):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", radius, 5, True
    runs = [pts[i:i + 3] for i in range(0, len(pts) - 2, 5)] if dashed else [pts]
    for run in runs:
        sp = cu.splines.new("POLY")
        sp.points.add(len(run) - 1)
        for i, q in enumerate(run):
            sp.points[i].co = (q[0], q[1], q[2], 1)
    o = bpy.data.objects.new(name, cu)
    bpy.context.collection.objects.link(o)
    cu.materials.append(mat)
    return o


def cable(a, b, nodes):
    """兩個節點之間的線。地上走得通就貼地走，會撞到別的物件就從空中跨過去。回傳取樣點。"""
    reach, z = 1.5, SLAB + 0.06
    if a["col"] == b["col"]:                     # 同一排：從右邊繞
        p0, p3 = Vector((a["X"] + reach, a["Y"], z)), Vector((b["X"] + reach, b["Y"], z))
        p1, p2 = p0 + Vector((1.1, 0, 0)), p3 + Vector((1.1, 0, 0))
    else:
        s = 1 if b["X"] > a["X"] else -1
        p0, p3 = Vector((a["X"] + s * reach, a["Y"], z)), Vector((b["X"] - s * reach, b["Y"], z))
        pull = Vector((s * abs(p3.x - p0.x) / 2, 0, 0))
        p1, p2 = p0 + pull, p3 - pull
    pts = [((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + (t ** 3) * p3
           for t in (i / 48 for i in range(49))]
    others = [n for n in nodes.values() if n is not a and n is not b]
    if any((Vector((q.x, q.y)) - Vector((n["X"], n["Y"]))).length < 1.55 for q in pts for n in others):
        A, B = Vector((a["X"], a["Y"], z)), Vector((b["X"], b["Y"], z))
        along = (B - A).normalized()
        A, B = A + along * 1.2, B - along * 1.2
        top = 2.7 + 0.11 * (B - A).length
        pts = [A.lerp(B, t) + Vector((0, 0, top * 4 * t * (1 - t))) for t in (i / 48 for i in range(49))]
        return pts, True
    return pts, False


def scene(a):
    spec = json.loads(Path(a.scene).read_text(encoding="utf-8"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sc, floor, cam = studio(a.samples)
    floor.scale = (6, 6, 1)
    for o in [o for o in bpy.data.objects if o.type == "LIGHT" or o.name == "aim"]:
        bpy.data.objects.remove(o)               # 小圖用的攝影棚燈太近，整個場景改用太陽光
    for c in list(cam.constraints):
        cam.constraints.remove(c)
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy, sun.angle, sun.color = 3.6, math.radians(14), (1.0, 0.97, 0.92)
    lamp = bpy.data.objects.new("sun", sun)
    bpy.context.collection.objects.link(lamp)
    lamp.rotation_euler = Vector((0.5, 0.42, -1)).to_track_quat("-Z", "Y").to_euler()
    bg = sc.world.node_tree.nodes["Background"]
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0.86, 0.90, 0.96, 1), 0.95
    sc.view_settings.exposure = 0.55            # 白色底板要夠亮，才跟頁面的白接得上

    nodes, owner = layout(spec)
    for n in nodes.values():
        place(n)

    # 底板：每個「框」一塊，沒有框的節點各站一個小圓台
    slab_m = material("slab", (0.97, 0.93, 0.85), roughness=0.5)
    trim_m = material("trim", (0.80, 0.74, 0.64), roughness=0.4)
    pad_m = material("pad", (1.0, 1.0, 1.0), roughness=0.45)
    frames, framed = [], set()
    for box_ in spec["框"]:
        inside = [n for n in nodes.values() if n["欄"] in box_["欄"]]
        framed.update(n["代號"] for n in inside)
        x0, x1 = min(n["X"] for n in inside) - 1.85, max(n["X"] for n in inside) + 1.85
        y0, y1 = min(n["Y"] for n in inside) - 3.0, max(n["Y"] for n in inside) + 3.3   # 後面多留一條放框的名稱
        box("slab", (x1 - x0, y1 - y0, SLAB), ((x0 + x1) / 2, (y0 + y1) / 2, SLAB / 2), slab_m, 0.05)
        box("slab-trim", (x1 - x0 + 0.1, y1 - y0 + 0.1, SLAB * 0.45), ((x0 + x1) / 2, (y0 + y1) / 2, SLAB * 0.22), trim_m, 0.02)
        frames.append({"名": box_["名"], "p": (x0 + 0.4, y1 - 0.75, SLAB), "q": (x1 - 0.4, y1 - 0.75, SLAB), "box": (x0, y0, x1, y1)})
    for n in nodes.values():
        if n["代號"] not in framed:
            cyl("pad-" + n["代號"], 1.55, SLAB, (n["X"], n["Y"], SLAB / 2), pad_m, 0.04)

    # 線
    dark = material("cable", (0.13, 0.15, 0.18), roughness=0.42, coat=0.3)
    sky = material("arc", (0.055, 0.486, 0.525), roughness=0.25, coat=0.8, emission=(0.055, 0.486, 0.525), strength=0.35)
    faint = material("planned", (0.60, 0.63, 0.67), roughness=0.5)
    edges = []
    for src, dst, label, planned in spec["線"]:
        pts, flying = cable(nodes[src], nodes[dst], nodes)
        mat = faint if planned else sky if flying else dark
        tube("cable-%s-%s" % (src, dst), pts[:-3], 0.05 if flying else 0.06, mat, dashed=planned)
        tip, aim = pts[-1], (pts[-1] - pts[-4]).normalized()
        bpy.ops.mesh.primitive_cone_add(vertices=32, radius1=0.2, radius2=0, depth=0.5, location=tip - aim * 0.25)
        head = bpy.context.object
        head.rotation_euler = Vector((0, 0, 1)).rotation_difference(aim).to_euler()
        head.data.materials.append(mat)
        smooth(head, 40)
        edges.append({"from": src, "to": dst, "label": label, "pts": pts})

    # 相機：正面俯視的正交鏡頭，算好範圍剛好框住全部（下方多留一段給標籤）
    cam.data.type = "ORTHO"
    cam.rotation_euler = (math.radians(90 - ELEV), 0, 0)
    bpy.context.view_layer.update()
    rot = cam.rotation_euler.to_matrix()
    right, up, back = rot.col[0], rot.col[1], rot.col[2]
    seen = [Vector((n["X"] + dx, n["Y"] + dy, z)) for n in nodes.values() for dx in (-1.7, 1.7) for dy in (-1.3, 1.3) for z in (0, 2.9)]
    seen += [q for e in edges for q in e["pts"]]
    seen += [Vector((f["box"][i], f["box"][j], 0)) for f in frames for i in (0, 2) for j in (1, 3)]
    xs, ys = [q.dot(right) for q in seen], [q.dot(up) for q in seen]
    x0, x1, y0, y1 = min(xs) - 0.9, max(xs) + 0.9, min(ys) - 1.7, max(ys) + 1.0
    w, h = x1 - x0, y1 - y0
    cam.location = right * ((x0 + x1) / 2) + up * ((y0 + y1) / 2) + back * 90
    cam.data.ortho_scale, cam.data.clip_end = w, 400
    W = a.width
    Hh = round(W * h / w)
    sc.render.resolution_x, sc.render.resolution_y = W, Hh

    def px(q):
        q = Vector(q)
        return [round((q.dot(right) - x0) / w * W, 1), round((y1 - q.dot(up)) / h * Hh, 1)]

    shot = {"hash": spec["hash"], "width": W, "height": Hh, "unit": round(W / w, 2), "nodes": {}, "edges": [], "frames": [], "lanes": []}
    for n in nodes.values():
        corners = [px((n["X"] + dx, n["Y"] + dy, z)) for dx in (-1.5, 1.5) for dy in (-1.1, 1.1) for z in (SLAB, 2.6)]
        shot["nodes"][n["代號"]] = {"foot": px((n["X"], n["Y"] - 1.2, SLAB)),
                                    "box": [min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)]}
    for e in edges:
        shot["edges"].append({"from": e["from"], "to": e["to"], "label": e["label"],
                              "pts": [px(q) for q in e["pts"][::3]], "mid": px(e["pts"][24])})
    for f in frames:
        shot["frames"].append({"名": f["名"], "at": px(f["p"]), "w": round(px(f["q"])[0] - px(f["p"])[0])})
    for lane, name in enumerate(spec["欄"]):
        mine = [n for n in nodes.values() if n["欄"] == lane]
        shot["lanes"].append({"名": name, "x": px(((min(n["X"] for n in mine) + max(n["X"] for n in mine)) / 2, 0, 0))[0]})

    sc.render.filepath = str(out / "場景.png")
    try:
        bpy.ops.render.render(write_still=True)
    except RuntimeError as exc:                  # 記憶體不夠時通常是降噪那一步倒掉：關掉降噪、多算幾倍取樣再來一次
        if "memory" not in str(exc).lower():
            raise
        print("記憶體不夠，改成不降噪、取樣加倍重算", flush=True)
        sc.cycles.use_denoising, sc.cycles.samples = False, a.samples * 4
        bpy.ops.render.render(write_still=True)
    (out / "場景.json").write_text(json.dumps(shot, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("算好了", sc.render.filepath, W, Hh, flush=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "圖" / "架構"))
    ap.add_argument("--only", nargs="*", default=None, help="只算這些，例如 server-ok gpu-go")
    ap.add_argument("--samples", type=int, default=160)
    ap.add_argument("--scene", help="整張場景圖的資料檔，由 專案總覽.py --scene 產生")
    ap.add_argument("--width", type=int, default=1600)
    a = ap.parse_args(argv)
    if a.scene:
        return scene(a)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for key in (a.only or USED):
        icon, tone = key.split("-")
        sc, floor, cam = studio(a.samples)
        BUILD[icon](tone)
        frame(cam, floor)
        sc.render.filepath = str(out / f"{key}.png")
        bpy.ops.render.render(write_still=True)
        print("算好了", sc.render.filepath, flush=True)


if __name__ == "__main__":
    main()
