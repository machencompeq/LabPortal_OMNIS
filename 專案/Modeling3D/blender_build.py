"""在 Blender 裡照 layout.json 擺出場景，量回每樣東西真正的位置（measured.json），存檔，需要的話算圖。

    blender -b --factory-startup -P blender_build.py -- --layout layout.json --out 資料夾 [--subject 人像.ply] [--render] [--turntable 36]

平常不是這樣直接叫，而是由 planner.build() 交給開著視窗的 Blender 跑（blender_live.py），邊擺邊看得到；上面那一行是不開視窗的跑法。
兩種跑法用同一份設定，算出來的圖一樣。main() 每做完一段交回一次（yield），開著視窗時畫面才來得及更新。

layout.json 由 planner.py 產生，裡面只有外框、相機、背景、光。這支程式不讀模型寫的任何原文，也不執行外來的程式。
高斯潑濺（.ply）要 Blender 5.3 以上；沒給人像檔就放一個替身。
人像檔旁邊有同名的 .json（crop.py 寫的）時，照裡面的旋轉把人擺正。
人像是高斯潑濺時，人和背景分兩次算再疊起來（Shutter），顏色才會跟訓練工具算的一樣。
--turntable N：人像原地轉一圈算 N 張（turn_000.jpg 起），給網頁上拖著轉來看。
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

import bpy
import mathutils
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import blender_live as L  # noqa: E402
import crop  # noqa: E402
import splat_color  # noqa: E402

LOOKS = {  # 顏色、粗糙度、金屬
    "wood": ((0.52, 0.36, 0.22), 0.55, 0), "dark_wood": ((0.16, 0.10, 0.07), 0.5, 0), "concrete": ((0.48, 0.48, 0.46), 0.85, 0),
    "plaster": ((0.86, 0.84, 0.80), 0.9, 0), "metal": ((0.62, 0.63, 0.65), 0.3, 1), "fabric": ((0.35, 0.38, 0.45), 0.95, 0),
    "black": ((0.02, 0.02, 0.02), 0.5, 0), "white": ((0.92, 0.92, 0.90), 0.6, 0),
}
MOODS = {"soft": ((1.0, 1.0, 1.0), 1.0), "warm": ((1.0, 0.92, 0.82), 0.95), "cool": ((0.84, 0.91, 1.0), 0.95)}
TABLE_TOP, LEG = 0.04, 0.05
ENV_POWER = float(os.environ.get("OMNIS_M3D_ENV_POWER", "0.12"))     # 環境圖的亮度（在玩具場景上調的：背景不能過曝成一片白）
KEY_POWER = float(os.environ.get("OMNIS_M3D_KEY_POWER", "16"))      # 主光的亮度。兩個都可以用環境變數改，方便到顯卡主機再對一次
BACK_SAMPLES = 64          # 背景那一張取樣幾次：只有平滑的背景和影子，不用多
FILM_H = 24.0              # 取景照「底片高 24mm」算（scene_spec.camera），直的橫的畫面都一樣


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
    """這樣東西在場景裡佔的範圍。用真的點量：物件歪著時，拿它的外框轉過來會比真的大。
    高斯潑濺照 crop.extent 量，飄在外面的幾顆點不算；點少到量不出厚度時才用外框（含每顆點自己的大小）。"""
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    turn, move = np.array(e.matrix_world.to_3x3()), np.array(e.matrix_world.translation)
    pts = np.empty(len(e.data.vertices) * 3) if e.type == "MESH" else np.array(e.bound_box, float).ravel()
    if e.type == "MESH":
        e.data.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3) @ turn.T
    lo, hi = pts.min(0), pts.max(0)
    if splat_color.is_splat(o):
        a, b = crop.extent(splat_color.places(o), turn)
        if (b > a).all():
            lo, hi = a, b
    return (lo + move).tolist(), (hi + move).tolist()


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
    note = Path(path).with_suffix(".json")
    stand = mathutils.Matrix(json.loads(note.read_text(encoding="utf-8"))["rotation"]).to_4x4() if note.exists() else o.matrix_world.copy()
    o.matrix_world = mathutils.Matrix.Rotation(math.radians(b["turn"]), 4, "Z") @ stand      # 先擺正、轉好方向，再量大小和對位置
    bpy.context.view_layer.update()
    lo, hi = world_box(o)
    s = b["size"][2] / max(hi[2] - lo[2], 1e-6)
    o.scale = [v * s for v in o.scale]
    bpy.context.view_layer.update()
    lo, hi = world_box(o)
    o.location += mathutils.Vector((b["center"][0] - (lo[0] + hi[0]) / 2, b["center"][1] - (lo[1] + hi[1]) / 2, b["min"][2] - lo[2]))
    return o


class Shutter:
    """算一張圖、存成檔案。

    人是高斯潑濺時分兩次算（為什麼：splat_color.py）：
      背景：道具和背景，用平常的光和顏色；人不入鏡，但還是會落影子
      人  ：每個點換成這台相機看到的螢幕數值，透明背景；站在他前面的道具照樣擋得住他
    最後用螢幕數值疊起來。人是網格或替身時照平常一次算完。用完要 close()，場景才會回到原來的樣子。
    """

    def __init__(self, sc, person, out: Path, engine: str, samples: int):
        self.sc, self.person, self.engine, self.samples, self.tmp = sc, person, engine, samples, out / "_layer.png"
        self.others = [o for o in sc.objects if o.type == "MESH" and o is not person]
        self.paint = splat_color.Paint(person.data) if splat_color.is_splat(person) else None
        self.back = None

    def shoot(self, path: Path, kind: str = "PNG", quality: int = 90, same_back: bool = False) -> None:
        """same_back：背景跟上一張一模一樣（相機沒動、場景裡只有人在轉），不用重算。"""
        if self.paint is None:
            s = self.sc.render.image_settings
            s.file_format, s.color_mode, s.quality = kind, "RGB", quality
            self.sc.render.filepath = str(path)
            bpy.ops.render.render(write_still=True)
            return
        if self.back is None or not same_back:
            self.back = self._layer(False)
        bpy.context.view_layer.update()
        self.paint.aim(self.sc.camera.matrix_world.translation, self.person.matrix_world)
        whole = splat_color.over(self._layer(True), self.back)
        h, w = whole.shape[:2]
        im = bpy.data.images.new("疊好的", w, h, alpha=False)
        im.pixels.foreach_set(whole.ravel())
        im.file_format = kind
        im.save(filepath=str(path), quality=quality)
        bpy.data.images.remove(im)

    def _layer(self, person: bool) -> np.ndarray:
        """算其中一張，讀回來（高, 寬, 4），0 到 1 的螢幕數值。"""
        self._only(person)
        r = self.sc.render
        r.image_settings.file_format, r.image_settings.color_mode, r.filepath = "PNG", "RGBA", str(self.tmp)
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(str(self.tmp))
        im.colorspace_settings.name = "Non-Color"
        a = np.empty(im.size[0] * im.size[1] * 4, np.float32)
        im.pixels.foreach_get(a)
        a = a.reshape(im.size[1], im.size[0], 4)
        bpy.data.images.remove(im)
        return a

    def _only(self, person: bool | None) -> None:
        """person：真的是只算人、假的是只算背景、None 是兩個都算（平常的樣子）。"""
        L.look(self.sc, self.engine, BACK_SAMPLES if person is False else self.samples)
        if person:
            self.sc.view_settings.view_transform = "Raw"         # 每個點已經換成螢幕數值，輸出時不能再轉一次
            self.sc.cycles.use_denoising = False                 # 高斯點本來就沒什麼雜點，去雜訊只會抹掉細紋理
        self.person.visible_camera, self.sc.render.film_transparent = person is not False, bool(person)
        for o in self.others:
            o.is_holdout = bool(person)

    def close(self) -> None:
        if self.paint is None:
            return
        self._only(None)
        self.paint.restore()
        self.tmp.unlink(missing_ok=True)


def turntable(sc, o, center, n, out, width, height, shutter, alone=False):
    """人像繞著 center（x, y）轉一圈，算 n 張。相機、燈、背景都不動。每算完一張交回一次。
    alone：場景裡除了背景只有人，人怎麼轉背景都一樣，所以背景只算一次；有道具時人的影子會落在上面，每一張都重算。"""
    pivot = bpy.data.objects.new("轉盤", None)
    pivot.location = (center[0], center[1], 0)
    sc.collection.objects.link(pivot)
    bpy.context.view_layer.update()
    o.parent, o.matrix_parent_inverse = pivot, pivot.matrix_world.inverted()
    sc.render.resolution_x, sc.render.resolution_y = width, height
    for i in range(n):
        pivot.rotation_euler[2] = 2 * math.pi * i / n
        shutter.shoot(out / f"turn_{i:03d}.jpg", "JPEG", 92, same_back=alone and i > 0)
        yield f"轉盤 {i + 1}/{n}"
    pivot.rotation_euler[2] = 0


def world(sc, tint, power) -> str:
    """環境光。用 Blender 內附的攝影棚環境圖（CC0）照亮道具和背景，反光和陰影才有層次；鏡頭直接看到的地方還是單色。
    找不到那張圖就整個用單色。高斯潑濺的人像自己帶著拍攝時的光，不受這裡影響。回傳用了哪一種。"""
    w = bpy.data.worlds.new("環境")
    sc.world = w
    w.use_nodes = True
    nt = w.node_tree
    flat = nt.nodes["Background"]
    flat.inputs[0].default_value, flat.inputs[1].default_value = (*tint, 1), 0.3 * power
    folder = bpy.utils.system_resource("DATAFILES", path="studiolights/world")
    pic = Path(folder) / "studio.exr" if folder else None
    if not (pic and pic.is_file()):
        return "單色"
    env, lit = nt.nodes.new("ShaderNodeTexEnvironment"), nt.nodes.new("ShaderNodeBackground")
    env.image = bpy.data.images.load(str(pic), check_existing=True)
    lit.inputs[1].default_value = ENV_POWER * power
    nt.links.new(env.outputs["Color"], lit.inputs["Color"])
    seen, mix = nt.nodes.new("ShaderNodeLightPath"), nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(seen.outputs["Is Camera Ray"], mix.inputs[0])
    nt.links.new(lit.outputs[0], mix.inputs[1])              # 照亮東西：用環境圖
    nt.links.new(flat.outputs[0], mix.inputs[2])             # 鏡頭直接看到：單色
    nt.links.new(mix.outputs[0], nt.nodes["World Output"].inputs["Surface"])
    return "攝影棚環境圖"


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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--subject")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--engine", default="CYCLES")              # 2026-12-26 比過：耳朵、脖子、髮絲 EEVEE 是糊的，Cycles 跟照片一樣清楚
    ap.add_argument("--samples", type=int, default=128)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--aspect", type=float, default=1.5, help="畫面的寬除以高。橫的 3:2 是 1.5，直的 3:4 是 0.75")
    ap.add_argument("--turntable", type=int, default=0)
    ap.add_argument("--turn-width", type=int, default=640)
    ap.add_argument("--no-blend", action="store_true", help="不另存 scene.blend（模型很大時，每一圈轉盤都存一份很佔空間）")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if argv is None else argv)
    lay, out = json.loads(Path(a.layout).read_text(encoding="utf-8")), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sc = L.fresh_scene()
    made = {}
    for b in lay["boxes"]:
        made[b["name"]] = subject(b, a.subject) if b["name"] == "subject" else prop(b)
    yield "東西放進來了"
    backdrop(lay["backdrop"]["kind"], lay["backdrop"]["color"], lay["boxes"])
    tint, power = MOODS[lay["light"]["mood"]]
    print("環境光：" + world(sc, tint, power))
    c = lay["camera"]
    key = bpy.data.objects.new("主光", bpy.data.lights.new("主光", "AREA"))
    reach = max(1.0, c["focus_m"] * 0.8)                      # 燈跟著鏡頭遠近走，亮度照距離平方補回來
    key.data.size, key.data.energy, key.data.color = reach * 0.7, KEY_POWER * power * reach * reach, tint
    key.location = (c["look_at"][0] - 0.6 * reach, c["look_at"][1] - 0.7 * reach, c["look_at"][2] + 0.55 * reach)
    key.rotation_euler = (mathutils.Vector(c["look_at"]) - key.location).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(key)
    cam = bpy.data.objects.new("相機", bpy.data.cameras.new("相機"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.location = c["location"]
    cam.rotation_euler = (mathutils.Vector(c["look_at"]) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens, cam.data.sensor_fit, cam.data.sensor_height = c["lens_mm"], "VERTICAL", FILM_H
    cam.data.dof.use_dof, cam.data.dof.focus_distance, cam.data.dof.aperture_fstop = c["fstop"] > 0, c["focus_m"], c["fstop"] or 8.0       # 0 是不開景深
    bpy.context.view_layer.update()
    measured = []
    for b in lay["boxes"]:
        lo, hi = world_box(made[b["name"]])
        measured.append({"name": b["name"], "kind": b["kind"], "on": b["on"], "min": lo, "max": hi,
                         "center": [(lo[k] + hi[k]) / 2 for k in range(3)], "size": [hi[k] - lo[k] for k in range(3)]})
    (out / "measured.json").write_text(json.dumps(measured, ensure_ascii=False, indent=1), encoding="utf-8")
    said = L.look(sc, a.engine, a.samples)
    if said:
        print(said)
    sc.render.resolution_x, sc.render.resolution_y = a.width, max(2, round(a.width / a.aspect))
    L.show(sc)
    if not a.no_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(out / "scene.blend"), copy=True)
    yield "場景擺好了"
    if a.render or a.turntable:
        shutter = Shutter(sc, made["subject"], out, a.engine, a.samples)
        if a.render:
            shutter.shoot(out / "render.png")
            yield "特寫算好了"
        if a.turntable:
            center = c.get("pivot") or next(b for b in lay["boxes"] if b["name"] == "subject")["center"][:2]
            yield from turntable(sc, made["subject"], center, a.turntable, out, a.turn_width, max(2, round(a.turn_width / a.aspect)), shutter, alone=len(lay["boxes"]) == 1)
        shutter.close()
    print("擺好了：", len(measured), "樣東西")


if __name__ == "__main__":
    L.finish(main())
