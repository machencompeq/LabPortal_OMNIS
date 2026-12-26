"""把 mesh.py 做的人放進 Blender：網格、皮膚和布的材質、一根一根的髮絲、照片的光、照片的相機。照著照片把顏色修到一樣，存成 .blend，再算幾張圖。

    blender -b --factory-startup -P blender_person.py -- --mesh gen/mesh --out 資料夾
            [--rounds 4] [--turn 36] [--spin 0,45,90,180] [--head 0,45,90,180] [--samples 128] [--max-side 1600] [--no-hair]

平常由流程交給開著視窗的 Blender 跑（blender_live.py）；上面那一行是不開視窗的跑法。
寫出 person.blend、從每張照片的相機算的 photo_00.png…、改好顏色的 skin.png 和 rest.png、person.json（每一輪跟照片差幾階）；
有 --turn 就再多兩圈轉盤：mesh/turn_000.png…（整個人）和 mesh_head/turn_000.png…（頭），轉的方向跟 blender_build.py 的轉盤一樣。

mesh.py 的座標是 x 往右、y 往下、z 往前；這裡換成 Blender 的（Z 朝上、人面向 -Y），相機跟著一起換，所以從照片的相機算出來的圖還是疊得上照片。
頭髮底下那一層皮往裡縮幾公釐、調暗，只用來擋住頭皮，看得到的是髮絲。
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import mathutils
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import blender_live as L  # noqa: E402
import blender_views as V  # noqa: E402
import colmap_io as C  # noqa: E402
import few_geo as G  # noqa: E402
import mesh as M  # noqa: E402
import tune as T  # noqa: E402

UP = mathutils.Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))       # x, y 往下, z 往前 → Blender 的 x, z, -y
UNDER = 0.006                                                                          # 公尺。頭髮底下那一層往裡縮多少
FACE_M, BODY_M = 0.42, 1.15                                                            # 頭的那一圈，畫面上下涵蓋幾公尺；整個人的那一圈，涵蓋身高的幾倍


def upright(p: np.ndarray) -> np.ndarray:
    return np.stack([p[:, 0], p[:, 2], -p[:, 1]], 1).astype(np.float32)


def nodes(name: str):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    return m, m.node_tree, next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def put(node, values: dict) -> None:
    """有這個輸入就填。Blender 每一版的名字可能差一點。"""
    for k, v in values.items():
        if k in node.inputs:
            node.inputs[k].default_value = v


def picture(tree, path: Path, socket):
    t = tree.nodes.new("ShaderNodeTexImage")
    t.image = bpy.data.images.load(str(path), check_existing=True)
    t.interpolation = "Cubic"
    tree.links.new(t.outputs["Color"], socket)
    return t


def skin(folder: Path):
    """皮膚：光鑽進去再散出來，紅的走最遠。毛孔照片看不到，用程式做兩層細胞紋。數值是 2026-12 做 v3 人像時對著照片調的。"""
    m, tree, b = nodes("皮膚")
    try:
        b.subsurface_method = "RANDOM_WALK_SKIN"
    except TypeError:
        b.subsurface_method = "RANDOM_WALK"
    put(b, {"Roughness": .52, "IOR": 1.4, "Subsurface Weight": 1.0, "Subsurface Radius": (1.0, .36, .17), "Subsurface Scale": .0032, "Subsurface Anisotropy": .8, "Subsurface IOR": 1.4, "Coat Weight": .06, "Coat Roughness": .28})
    picture(tree, folder / "skin.png", b.inputs["Base Color"])
    at, bump, add = tree.nodes.new("ShaderNodeTexCoord"), tree.nodes.new("ShaderNodeBump"), tree.nodes.new("ShaderNodeMath")
    for i, size in enumerate((.0008, .00043)):
        cells = tree.nodes.new("ShaderNodeTexVoronoi")
        cells.inputs["Scale"].default_value = 1 / size
        tree.links.new(at.outputs["Object"], cells.inputs["Vector"])
        tree.links.new(cells.outputs["Distance"], add.inputs[i])
    put(bump, {"Strength": .12, "Distance": .00008})
    tree.links.new(add.outputs[0], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def cloth(folder: Path):
    m, tree, b = nodes("衣服")
    put(b, {"Roughness": .88, "Specular IOR Level": .25, "Sheen Weight": .08, "Sheen Roughness": .5})
    picture(tree, folder / "rest.png", b.inputs["Base Color"])
    return m


def under(folder: Path):
    """髮絲底下那一層：同樣的顏色，暗一點，不反光。"""
    m, tree, b = nodes("頭髮底")
    dark = tree.nodes.new("ShaderNodeVectorMath")
    dark.operation = "SCALE"
    dark.inputs["Scale"].default_value = .45
    picture(tree, folder / "rest.png", dark.inputs[0])
    tree.links.new(dark.outputs[0], b.inputs["Base Color"])
    put(b, {"Roughness": 1.0, "Specular IOR Level": 0.0})
    return m


def lock():
    """髮絲。顏色跟著每一個點走（取自照片），不是整頭同一個顏色。"""
    m = bpy.data.materials.new("髮絲")
    m.use_nodes = True
    tree = m.node_tree
    tree.nodes.clear()
    b, out, color = (tree.nodes.new(k) for k in ("ShaderNodeBsdfHairPrincipled", "ShaderNodeOutputMaterial", "ShaderNodeAttribute"))
    b.model, b.parametrization = "CHIANG", "COLOR"
    color.attribute_name = "rgb"
    put(b, {"Roughness": .3, "Radial Roughness": .42, "Coat": 0.0, "IOR": 1.45, "Random Roughness": .2, "Random Color": .04})
    tree.links.new(color.outputs["Vector"], b.inputs["Color"])
    tree.links.new(b.outputs[0], out.inputs["Surface"])
    return m


def person(folder: Path, hair: bool):
    """網格 → 物件「人」。"""
    with np.load(folder / "person.npz") as z:
        g = {k: z[k] for k in ("v", "q", "uv", "kind", "sheet", "light", "seen", "size")}
    v, q, kind = g["v"], g["q"], g["kind"]
    if hair:                                                                           # 頭髮底下那一層往裡縮，越靠近髮際縮越少
        deep = (kind == 1).astype(np.float32)[:, None]
        for _ in range(8):
            deep = np.minimum(M.even(deep, M.sides(q)), deep)
        v = v - M.facing(v, q)[1] * deep * UNDER
    corner = np.ones(q.shape, bool)
    corner[:, 3] = q[:, 3] != q[:, 2]                                                  # 第四個角重複的是三角形
    me = bpy.data.meshes.new("人")
    me.vertices.add(len(v))
    me.vertices.foreach_set("co", upright(v).ravel())
    me.loops.add(int(corner.sum()))
    me.loops.foreach_set("vertex_index", q[corner].astype(np.int32))
    me.polygons.add(len(q))
    me.polygons.foreach_set("loop_start", (np.cumsum(corner.sum(1)) - corner.sum(1)).astype(np.int32))
    face = np.sort(kind[q], 1)[:, 1]
    me.materials.append(skin(folder))
    me.materials.append(cloth(folder) if (folder / "rest.png").is_file() else None)
    me.materials.append(under(folder) if hair else me.materials[1])
    me.polygons.foreach_set("material_index", np.where(face == 1, 2, g["sheet"]).astype(np.int32))
    uv = me.uv_layers.new(name="貼圖").data
    uv.foreach_set("uv", (g["uv"][corner] * (1, -1) + (0, 1)).astype(np.float32).ravel())
    for name, kind_, a in (("kind", "INT", kind.astype(np.int32)), ("light", "FLOAT", g["light"])):
        me.attributes.new(name, kind_, "POINT").data.foreach_set("value", a)
    me.update()
    if me.validate():
        print("網格有不合規矩的面，Blender 自己修掉了")
    me.shade_smooth()
    o = bpy.data.objects.new("人", me)
    bpy.context.scene.collection.objects.link(o)
    return o, g


def strands(path: Path):
    """髮絲 → 物件「頭髮」。"""
    with np.load(path) as z:
        s = {k: z[k] for k in z.files}
    if not len(s["sizes"]):
        return None, None
    c = bpy.data.hair_curves.new("頭髮")
    c.add_curves(s["sizes"].astype(int).tolist())
    c.points.foreach_set("position", upright(s["points"]).ravel())
    c.attributes.new("radius", "FLOAT", "POINT").data.foreach_set("value", s["radius"].astype(np.float32))
    c.attributes.new("rgb", "FLOAT_VECTOR", "POINT")
    dye(c, T.linear(s["rgb"]))
    c.materials.append(lock())
    o = bpy.data.objects.new("頭髮", c)
    bpy.context.scene.collection.objects.link(o)
    return o, s


def dye(c, rgb: np.ndarray) -> None:
    c.attributes["rgb"].data.foreach_set("vector", rgb.astype(np.float32).ravel())
    c.update_tag()


def pixels(image) -> np.ndarray:
    """Blender 的圖 → H×W×4，0 到 1，第一列在上面。"""
    a = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(image.size[1], image.size[0], -1)[::-1]


def opened(path: Path) -> np.ndarray:
    im = bpy.data.images.load(str(path), check_existing=False)
    a = pixels(im)
    bpy.data.images.remove(im)
    return a


def fitted(a: np.ndarray, w: int, h: int) -> np.ndarray:
    """照片縮成跟算圖一樣大。先整數倍取平均，再補到剛好。"""
    k = max(1, min(a.shape[0] // h, a.shape[1] // w))
    return G.enlarge(a if k == 1 else T.shrunk(a[: a.shape[0] // k * k, : a.shape[1] // k * k], k), h, w)


def sun(sc, path: Path) -> None:
    """照片的光：四周 24 盞柔光合成的一張環境圖。"""
    w = bpy.data.worlds.new("照片的光")
    sc.world, w.use_nodes = w, True
    tree = w.node_tree
    back = next(n for n in tree.nodes if n.type == "BACKGROUND")
    t = tree.nodes.new("ShaderNodeTexEnvironment")
    t.image = bpy.data.images.load(str(path), check_existing=True)
    tree.links.new(t.outputs["Color"], back.inputs["Color"])


def match(sc, shoot, g: dict, photos: dict, hair, folder: Path, out: Path, rounds: int, notes: list):
    """照著照片把顏色修到一樣：算一輪、跟照片比、補在貼圖和髮絲上，做 rounds 輪，最後再算一次。shoot(名字) 從那張照片的相機算一張；photos 是 名字 → (相機, 照片)。
    每一輪跟照片差幾階寫進 notes，最後一個是修完的。"""
    files = {s: next((im for im in bpy.data.images if Path(im.filepath).name == f"{name}.png"), None) for s, name in enumerate(M.SHEETS)}
    first = {s: pixels(im).copy() for s, im in files.items() if im}
    job = T.Tuner(g, list(photos.values()), hair and hair[1])
    for i in range(rounds + 1):
        got = dict(zip([*photos][::-1], [shoot(n) for n in [*photos][::-1]]))                  # 第一張放最後，存檔時相機停在主要那一張
        got = [got[n] for n in photos]
        notes.append(job.off(got))
        yield f"照著照片修顏色，修了 {i} 輪：差 " + "、".join(f"{k} {v:g} 階" for k, v in notes[-1].items())
        if i == rounds:
            return
        job.step(got, T.WIDE[min(i, len(T.WIDE) - 1)])
        for s, a in first.items():
            a = np.dstack([job.texture(s, a[..., :3]), a[..., 3]])
            im = files[s]
            im.pixels.foreach_set(a[::-1].astype(np.float32).ravel())
            im.filepath_raw, im.file_format = str(out / Path(im.filepath).name), "PNG"
            im.save()
        if hair:
            dye(hair[0].data, T.linear(hair[1]["rgb"]) * np.exp(job.lock))


def around(cam, middle, tall: float, az: float, dist: float) -> None:
    """從 az 度（0 是正面、90 是人的左手邊）平視 middle，畫面上下涵蓋 tall 公尺。"""
    a = math.radians(az)
    cam.location = (middle[0] + dist * math.sin(a), middle[1] - dist * math.cos(a), middle[2])
    cam.rotation_euler = (math.pi / 2, 0, a)
    cam.data.sensor_fit, cam.data.shift_x, cam.data.shift_y = "VERTICAL", 0, 0
    cam.data.sensor_height = 24
    cam.data.lens = 24 * dist / tall


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mesh", type=Path, required=True, help="mesh.py 寫的資料夾")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rounds", type=int, default=len(T.WIDE), help="照著照片修幾輪顏色")
    ap.add_argument("--turn", type=int, default=0, help="整個人和頭各轉一圈，一圈幾張")
    ap.add_argument("--spin", default="", help="整個人從這幾個角度各算一張")
    ap.add_argument("--head", default="", help="頭從這幾個角度各算一張")
    ap.add_argument("--samples", type=int, default=128)
    ap.add_argument("--max-side", type=int, default=1600)
    ap.add_argument("--no-hair", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if argv is None else argv)
    a.out.mkdir(parents=True, exist_ok=True)
    cams, views = C.read_cameras(a.mesh / "photos"), {v["name"]: v for v in C.read_images(a.mesh / "photos")}

    sc = L.fresh_scene()
    print(L.look(sc, "CYCLES", a.samples))
    sc.render.film_transparent = True
    sc.render.image_settings.file_format, sc.render.image_settings.color_mode = "PNG", "RGBA"
    grown = not a.no_hair and (a.mesh / "hair.npz").is_file()
    _, g = person(a.mesh, grown)
    yield "網格放好了"
    hair = strands(a.mesh / "hair.npz") if grown else (None, None)
    hair = hair if hair[0] else None
    sun(sc, a.mesh / "environment.hdr")
    cam = bpy.data.objects.new("照片相機", bpy.data.cameras.new("照片相機"))
    sc.collection.objects.link(cam)
    sc.camera = cam

    def stand(n):
        c = cams[views[n]["camera_id"]]
        w, h = V.place(cam, views[n], c, min(1.0, a.max_side / max(c["w"], c["h"])), sc)
        off = V.drift(cam, views[n], c, sc)
        if off > .5:
            raise SystemExit(f"「{n}」的相機換算不準（差 {off:.2f} 像素），停下來")
        cam.matrix_world = UP @ cam.matrix_world
        return w, h

    def shoot(n):
        stand(n)
        sc.render.filepath = str(a.out / n)
        bpy.ops.render.render(write_still=True)
        return opened(a.out / n)
    photos, notes = {}, []
    for n in views:
        c, R = cams[views[n]["camera_id"]], C.rotation(views[n]["q"])
        w, h = stand(n)
        photos[n] = G.Cam(R, -R.T @ np.array(views[n]["t"]), c["fx"] * w / c["w"], w, h, c["cx"] * w / c["w"], c["cy"] * h / c["h"]), fitted(opened(a.mesh / "photos" / n), w, h)
    stand(next(iter(views)))
    L.show(sc)
    yield "頭髮、光、相機放好了"
    yield from match(sc, shoot, g, photos, hair, a.mesh, a.out, a.rounds, notes)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(a.out / "person.blend"), compress=True)
    (a.out / "person.json").write_text(json.dumps({"照片": [*views], "每一輪差幾階": notes}, ensure_ascii=False, indent=1), encoding="utf-8")
    yield "存檔了"
    v, on = upright(g["v"]), M.head(g["q"], g["kind"])
    other = bpy.data.objects.new("繞著看", bpy.data.cameras.new("繞著看"))
    sc.collection.objects.link(other)
    sc.camera = other
    sc.render.pixel_aspect_x = sc.render.pixel_aspect_y = 1.0
    top = v[on] if on.any() else v
    rings = {"mesh": ((v.min(0) + v.max(0)) / 2, BODY_M * float(np.ptp(v[:, 2])), .75, 4.0),                    # 看哪裡、上下涵蓋幾公尺、寬除以高、離多遠
             "mesh_head": ((top.min(0) + top.max(0)) / 2, max(FACE_M, 1.1 * float(np.ptp(top[:, 2]))) if on.any() else FACE_M, .8, 1.6)}

    def look(ring, az, path):
        middle, tall, wide, dist = rings[ring]
        around(other, middle, tall, az, dist)
        sc.render.resolution_x, sc.render.resolution_y = round(wide * a.max_side), a.max_side
        sc.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
    for ring, word, angles in (("mesh", "spin", a.spin), ("mesh_head", "head", a.head)):
        for az in [float(k) for k in angles.split(",") if k]:
            look(ring, az, a.out / f"{word}_{az:+04.0f}.png")
            yield f"{word} {az:+.0f} 度"
    for ring in rings:
        for i in range(a.turn):
            look(ring, -360 * i / a.turn, a.out / ring / f"turn_{i:03d}.png")
            yield f"轉盤 {ring} {i + 1}/{a.turn}"


if __name__ == "__main__":
    L.finish(main())
