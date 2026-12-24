"""做一組「位置已知」的玩具拍攝資料，拿來試整條流程接不接得起來。不含任何真人資料。

    blender -b --factory-startup -P toy_scene.py -- <輸出資料夾> [--views 28] [--size 256] [--samples 12]

畫的是一顆有花紋的猴子頭放在格子地板上，相機繞兩圈（平視、略高）。寫出：
    images/f000.png …        每一張畫面
    sparse/0/cameras.txt     COLMAP 文字格式的相機（沒有鏡頭變形）
    sparse/0/images.txt      每張畫面的相機位置
    sparse/0/points3D.txt    起始點（猴子頭的表面加地板上的點）
這只證明程式和工具接得起來，數字不代表人像的品質。
"""
import argparse
import math
import random
import sys
from pathlib import Path

import bpy
import mathutils


def textured(name, node, **inputs):
    """一個帶程式花紋的材質：花紋越多，訓練工具越容易對上。"""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    shader = nt.nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value = 0.8
    tex = nt.nodes.new(node)
    for k, v in inputs.items():
        tex.inputs[k].default_value = v
    nt.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
    return m


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--views", type=int, default=28, help="總共幾張，分成兩圈")
    ap.add_argument("--size", type=int, default=256, help="畫面邊長（像素）")
    ap.add_argument("--samples", type=int, default=12)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if argv is None else argv)
    out = Path(a.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "sparse" / "0").mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    bpy.ops.mesh.primitive_monkey_add(size=1.2, location=(0, 0, 0.75))
    head = bpy.context.object
    bpy.ops.object.shade_smooth()
    head.data.materials.append(textured("頭", "ShaderNodeTexVoronoi", Scale=9))
    bpy.ops.mesh.primitive_plane_add(size=3)
    bpy.context.object.data.materials.append(textured("地板", "ShaderNodeTexChecker", Scale=10, Color1=(0.8, 0.3, 0.2, 1), Color2=(0.9, 0.9, 0.85, 1)))
    world = bpy.data.worlds.new("環境")
    sc.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.9, 0.9, 1)
    sun = bpy.data.objects.new("太陽", bpy.data.lights.new("太陽", "SUN"))
    sun.data.energy, sun.rotation_euler = 2.5, (0.7, 0.2, 0.5)
    sc.collection.objects.link(sun)
    cam = bpy.data.objects.new("相機", bpy.data.cameras.new("相機"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.lens, cam.data.sensor_width = 35, 36
    sc.render.engine = "CYCLES"                                   # 用處理器也算得出來，每台機器結果一樣
    sc.cycles.samples, sc.cycles.use_denoising = a.samples, False
    sc.render.resolution_x = sc.render.resolution_y = a.size
    sc.view_settings.view_transform = "Standard"
    sc.render.image_settings.file_format = "PNG"

    look, per_ring, poses = mathutils.Vector((0, 0, 0.7)), a.views // 2, []
    flip = mathutils.Matrix.Diagonal((1, -1, -1, 1))             # Blender 的相機看向 -Z、Y 朝上；COLMAP 看向 +Z、Y 朝下
    for elev in (10, 35):
        for k in range(per_ring):
            ang = 2 * math.pi * k / per_ring + (0.2 if elev > 20 else 0) - math.pi / 2     # 第一張在正面（-Y 那一側）
            e, r = math.radians(elev), 3.6
            cam.location = look + mathutils.Vector((r * math.cos(e) * math.cos(ang), r * math.cos(e) * math.sin(ang), r * math.sin(e)))
            cam.rotation_euler = (look - cam.location).to_track_quat("-Z", "Y").to_euler()
            bpy.context.view_layer.update()
            name = f"f{len(poses):03d}.png"
            sc.render.filepath = str(out / "images" / name)
            bpy.ops.render.render(write_still=True)
            w2c = (cam.matrix_world @ flip).inverted()
            poses.append((name, w2c.to_quaternion(), w2c.to_translation()))

    f = 0.5 * a.size / math.tan(cam.data.angle_x / 2)
    sp = out / "sparse" / "0"
    (sp / "cameras.txt").write_text(f"# cameras\n1 PINHOLE {a.size} {a.size} {f} {f} {a.size / 2} {a.size / 2}\n", encoding="utf-8")
    with open(sp / "images.txt", "w", encoding="utf-8") as o:
        o.write("# images\n")
        for i, (name, q, t) in enumerate(poses, 1):
            o.write(f"{i} {q.w} {q.x} {q.y} {q.z} {t.x} {t.y} {t.z} 1 {name}\n\n")

    bpy.context.view_layer.objects.active = head                  # 起始點：細分過的猴子頭表面，加地板上隨機的點
    head.select_set(True)
    bpy.ops.object.modifier_add(type="SUBSURF")
    bpy.ops.object.modifier_apply(modifier=head.modifiers[-1].name)
    pts = [head.matrix_world @ v.co for v in head.data.vertices]
    random.seed(1)
    pts += [mathutils.Vector((random.uniform(-1.5, 1.5), random.uniform(-1.5, 1.5), 0)) for _ in range(1500)]
    with open(sp / "points3D.txt", "w", encoding="utf-8") as o:
        o.write("# points\n")
        for i, p in enumerate(pts, 1):
            o.write(f"{i} {p.x} {p.y} {p.z} 180 170 160 0.5\n")
    print(f"玩具資料做好了：{len(poses)} 張畫面、{len(pts)} 個起始點")


if __name__ == "__main__":
    main()
