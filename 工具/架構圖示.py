"""用 Blender 算出總覽頁「系統架構」的立體圖示（照片質感的 PNG，背景透明）。

用法（Blender 可攜版或安裝版都行，不用開畫面）：
    blender -b --python 工具/架構圖示.py -- --out docs/圖/架構
    blender -b --python 工具/架構圖示.py -- --only server-ok gpu-go --samples 64   # 只算幾張、快速預覽

圖示 × 色調：server、db、router、gpu、cloud、people、person、phone × ok（青綠）、go（藍）、no（灰）、ext（土色）。
只算 專案總覽.json 架構圖真的用到的組合（見 USED）。每張 CPU 算約 1 到 2 分鐘。
算完 工具/專案總覽.py 會自動改用這些 PNG；沒有 PNG 的組合退回 SVG 小圖。
"""
from __future__ import annotations

import argparse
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


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "圖" / "架構"))
    ap.add_argument("--only", nargs="*", default=None, help="只算這些，例如 server-ok gpu-go")
    ap.add_argument("--samples", type=int, default=160)
    a = ap.parse_args(argv)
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
