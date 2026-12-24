"""在 Blender 裡照 layout.json 擺出場景，量回每樣東西真正的位置（measured.json），存檔，需要的話算圖。

    blender -b --factory-startup -P blender_build.py -- --layout layout.json --out 資料夾 [--subject 人像.ply] [--render]

layout.json 由 planner.py 產生，裡面只有外框、相機、背景、光。這支程式不讀模型寫的任何原文，也不執行外來的程式。
高斯潑濺（.ply）要 Blender 5.3 以上；沒給人像檔就放一個替身。
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import mathutils

LOOKS = {  # 顏色、粗糙度、金屬
    "wood": ((0.52, 0.36, 0.22), 0.55, 0), "dark_wood": ((0.16, 0.10, 0.07), 0.5, 0), "concrete": ((0.48, 0.48, 0.46), 0.85, 0),
    "plaster": ((0.86, 0.84, 0.80), 0.9, 0), "metal": ((0.62, 0.63, 0.65), 0.3, 1), "fabric": ((0.35, 0.38, 0.45), 0.95, 0),
    "black": ((0.02, 0.02, 0.02), 0.5, 0), "white": ((0.92, 0.92, 0.90), 0.6, 0),
}
MOODS = {"soft": ((1.0, 1.0, 1.0), 1.0), "warm": ((1.0, 0.92, 0.82), 0.95), "cool": ((0.84, 0.91, 1.0), 0.95)}
TABLE_TOP, LEG = 0.04, 0.05


def material(name, color, rough, metal):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m


def cube(size, center):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    o = bpy.context.object
    o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return o


def join(parts, name):
    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    if len(parts) > 1:
        bpy.ops.object.join()
    o = bpy.context.object
    o.name = name
    return o


def prop(b):
    """做一樣道具。原點在它的中心，回傳物件。"""
    w, d, h = b["size"]
    c = b["center"]
    if b["kind"] == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=1, location=c)
        o = bpy.context.object
        o.scale = (w, d, h)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        bpy.ops.object.shade_smooth()
    elif b["kind"] == "table":
        parts = [cube((w, d, TABLE_TOP), (c[0], c[1], c[2] + h / 2 - TABLE_TOP / 2))]
        for sx in (-1, 1):
            for sy in (-1, 1):
                parts.append(cube((LEG, LEG, h - TABLE_TOP), (c[0] + sx * (w / 2 - LEG), c[1] + sy * (d / 2 - LEG), c[2] - TABLE_TOP / 2)))
        o = join(parts, b["name"])
        bpy.context.scene.cursor.location = c
        bpy.ops.object.origin_set(type="ORIGIN_CURSOR")
    else:
        o = cube((w, d, h), c)
    o.name = b["name"]
    if b["kind"] != "cylinder":
        bev = o.modifiers.new("邊角", "BEVEL")        # 一點點倒角，邊緣才有高光
        bev.width, bev.segments = min(0.006, min(w, d, h) * 0.08), 3
    o.rotation_euler[2] = math.radians(b["turn"])
    look = LOOKS.get(b.get("material") or "plaster", LOOKS["plaster"])
    o.data.materials.append(material("材質-" + (b.get("material") or "plaster"), *look))
    return o


def world_box(o):
    dg = bpy.context.evaluated_depsgraph_get()
    e = o.evaluated_get(dg)
    pts = [e.matrix_world @ mathutils.Vector(c) for c in e.bound_box]
    return [min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]


def stand_in(b):
    """還沒有真的人像時的替身：頭、脖子、肩膀，大小跟人像外框一樣。"""
    w, d, h = b["size"]
    x, y, z0 = b["center"][0], b["center"][1], b["min"][2]
    parts = []
    for kind, size, zc in (("sphere", (min(w, d) * 0.72, d * 0.8, h * 0.44), 0.78), ("cyl", (min(w, d) * 0.3, min(w, d) * 0.3, h * 0.2), 0.5),
                           ("sphere", (w, d, h * 0.8), 0.0)):
        if kind == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.5, location=(x, y, z0 + h * zc))
        else:
            bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.5, depth=1, location=(x, y, z0 + h * zc))
        o = bpy.context.object
        o.scale = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        parts.append(o)
    o = join(parts, "subject")
    bpy.ops.object.mode_set(mode="EDIT")            # 肩膀那顆球只留上半，底部切平貼在檯面上
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.bisect(plane_co=(x, y, z0), plane_no=(0, 0, 1), clear_inner=True, use_fill=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.shade_smooth()
    o.data.materials.append(material("材質-替身", (0.62, 0.6, 0.58), 0.7, 0))
    return o


def subject(b, path):
    """匯入人像，縮放到外框的高度，底部中心對齊。"""
    if not path:
        return stand_in(b)
    before = set(bpy.context.scene.objects)
    if path.lower().endswith(".ply"):
        bpy.ops.wm.ply_import(filepath=path)
    elif path.lower().endswith(".spz"):
        bpy.ops.wm.spz_import(filepath=path)
    else:
        bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.context.scene.objects if o not in before and o.type in ("MESH", "POINTCLOUD")]
    if not new:
        raise SystemExit("人像檔案裡沒有可以用的模型：" + path)
    o = join(new, "subject") if len(new) > 1 else new[0]
    o.name = "subject"
    lo, hi = world_box(o)
    s = b["size"][2] / max(hi[2] - lo[2], 1e-6)
    o.scale = [v * s for v in o.scale]
    bpy.context.view_layer.update()
    lo, hi = world_box(o)
    o.location += mathutils.Vector((b["center"][0] - (lo[0] + hi[0]) / 2, b["center"][1] - (lo[1] + hi[1]) / 2, b["min"][2] - lo[2]))
    o.rotation_euler[2] += math.radians(b["turn"])
    return o


def backdrop(kind, color, boxes):
    rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    rgb = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]     # #rrggbb 是螢幕色，Blender 要線性值
    mat = material("材質-背景", rgb, 0.9, 0)
    back = max(b["max"][1] for b in boxes) + 1.2
    half = max(4.0, max(abs(v) for b in boxes for v in (b["min"][0], b["max"][0])) + 3)
    top = max(3.0, max(b["max"][2] for b in boxes) + 1.5)
    verts, faces, r, n = [], [], 0.8, 12
    profile = [(-half, 0.0)]                                    # (y, z)：地面 → 圓弧 → 牆
    if kind == "sweep":
        profile += [(back - r + r * math.sin(a), r - r * math.cos(a)) for a in [math.pi / 2 * i / n for i in range(n + 1)]] + [(back, top)]
    else:
        profile += [(back, 0.0)] + ([(back, top)] if kind == "wall" else [])
    for y, z in profile:
        verts += [(-half, y, z), (half, y, z)]
    faces = [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(profile) - 1)]
    me = bpy.data.meshes.new("背景")
    me.from_pydata(verts, [], faces)
    o = bpy.data.objects.new("背景", me)
    bpy.context.scene.collection.objects.link(o)
    for p in me.polygons:
        p.use_smooth = kind == "sweep"
    me.materials.append(mat)
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--subject")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--engine", default="BLENDER_EEVEE")       # 試跑時 EEVEE 算高斯潑濺比 Cycles 接近訓練工具的樣子
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--width", type=int, default=960)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    lay, out = json.loads(Path(a.layout).read_text(encoding="utf-8")), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    made = {}
    for b in lay["boxes"]:
        made[b["name"]] = subject(b, a.subject) if b["name"] == "subject" else prop(b)
    backdrop(lay["backdrop"]["kind"], lay["backdrop"]["color"], lay["boxes"])
    tint, power = MOODS[lay["light"]["mood"]]
    w = bpy.data.worlds.new("環境")
    sc.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs[0].default_value, bg.inputs[1].default_value = (*tint, 1), 0.3 * power
    c = lay["camera"]
    key = bpy.data.objects.new("主光", bpy.data.lights.new("主光", "AREA"))
    reach = max(1.0, c["focus_m"] * 0.8)                      # 燈跟著鏡頭遠近走，亮度照距離平方補回來
    key.data.size, key.data.energy, key.data.color = reach * 0.7, 16 * power * reach * reach, tint
    key.location = (c["look_at"][0] - 0.6 * reach, c["look_at"][1] - 0.7 * reach, c["look_at"][2] + 0.55 * reach)
    key.rotation_euler = (mathutils.Vector(c["look_at"]) - key.location).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(key)
    cam = bpy.data.objects.new("相機", bpy.data.cameras.new("相機"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.location = c["location"]
    cam.rotation_euler = (mathutils.Vector(c["look_at"]) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens, cam.data.sensor_width = c["lens_mm"], 36
    cam.data.dof.use_dof, cam.data.dof.focus_distance, cam.data.dof.aperture_fstop = True, c["focus_m"], c["fstop"]
    bpy.context.view_layer.update()
    measured = []
    for b in lay["boxes"]:
        lo, hi = world_box(made[b["name"]])
        measured.append({"name": b["name"], "kind": b["kind"], "on": b["on"], "min": lo, "max": hi,
                         "center": [(lo[k] + hi[k]) / 2 for k in range(3)], "size": [hi[k] - lo[k] for k in range(3)]})
    (out / "measured.json").write_text(json.dumps(measured, ensure_ascii=False, indent=1), encoding="utf-8")
    sc.render.engine = a.engine
    if a.engine == "CYCLES":
        sc.cycles.samples = a.samples
    sc.view_settings.view_transform = "Standard"                # AgX 會把膚色和亮部壓暗，高斯潑濺要用 Standard 顏色才準
    sc.render.resolution_x, sc.render.resolution_y = a.width, int(a.width * 2 / 3)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "scene.blend"))
    if a.render:
        sc.render.image_settings.file_format = "PNG"
        sc.render.filepath = str(out / "render.png")
        bpy.ops.render.render(write_still=True)
    print("擺好了：", len(measured), "樣東西")


if __name__ == "__main__":
    main()
