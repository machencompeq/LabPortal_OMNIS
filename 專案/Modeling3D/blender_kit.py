"""網格路用的固定工具：把每次都一樣的苦工各寫成一個指令，語言模型（地端或 Claude Code）只要給名稱和數字，不用每次自己寫 Blender 程式。

    blender -b --factory-startup -P blender_kit.py -- <工具> [參數…] [--blend 開哪個檔] [--save 存到哪] [--report 結果.json]
    python blender_live.py run blender_kit -- <工具> [參數…]          # 交給開著視窗的 Blender，邊做邊看得到

工具：
    base      載入人體素模（.glb .gltf .obj .fbx .ply .stl），縮放到身高、腳底貼地、站在原點
    refs      把正面、側面、背面的參考圖立在場景裡，各配一台跟圖一樣大的正交相機
    lights    三點燈（主光、補光、輪廓光）加環境光，跟著場景的相機擺
    skin      皮膚材質：次表面散射；顏色、法線、粗糙度貼圖有給就接，沒給法線就用程式做毛孔等級的細紋
    garment   照身體上的一塊區域做一件貼身的衣服：複製那一塊、貼著身體往外推一點、加厚度、上布料材質
    shot      照場景裡的相機一台一台算圖，或讓模型原地轉一圈
    export    匯出成別的軟體能開的檔（glb fbx obj usd ply stl）
    selftest  自己做一個假人把上面每一樣跑一次、量數字。裝好之後用它確認這台電腦的 Blender 版本對得上

每個工具做完都把量到的數字寫進 --report（也會印出來），呼叫的人看數字就知道做對了沒，不用看圖。
背景模式每叫一次是一個新的 Blender，所以用 --blend 接著上一步的檔案做；開著視窗時場景本來就留著，可以不給。
開 .blend 檔時一律不執行檔案裡夾帶的程式。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

try:
    import bpy
    import bmesh
    import mathutils
    from mathutils.bvhtree import BVHTree
except ImportError:                                  # 在 Blender 外面只用得到下面那些純計算的函式（測試會用）
    bpy = None

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

TOOLS = ("base", "refs", "lights", "skin", "garment", "shot", "export", "selftest")
MESH_EXT = (".glb", ".gltf", ".obj", ".fbx", ".ply", ".stl")
FORMATS = ("glb", "fbx", "obj", "usd", "ply", "stl")
LIGHTS = ("主光", "補光", "輪廓光")
KEY_POWER = 16.0                                     # 主光每平方公尺距離給的瓦數，跟 blender_build 的主光同一個算法
MOODS = {"soft": (1.0, 1.0, 1.0), "warm": (1.0, 0.92, 0.82), "cool": (0.84, 0.91, 1.0)}
# 參考圖的三個方向：（名稱, 相機站在哪個方向, 圖和相機的旋轉角度：繞 X、繞 Z）。人面向 -Y（Blender 的正面視圖）
VIEWS = {"front": ("正面", (0, -1), (90, 0)), "back": ("背面", (0, 1), (90, 180)),
         "side_left": ("側面", (1, 0), (90, 90)),       # 照片裡的人臉朝畫面左邊：相機在人的左手邊（+X）
         "side_right": ("側面", (-1, 0), (90, -90))}    # 臉朝畫面右邊：相機在 -X
# 布料：（粗糙度, 絨毛感, 絨毛粗糙度, 織紋的細緻度（每公尺幾條）, 織紋的深淺）
FABRICS = {"lycra": (0.42, 0.25, 0.35, 2600.0, 0.05), "cotton": (0.85, 0.5, 0.6, 1400.0, 0.2),
           "denim": (0.8, 0.3, 0.5, 900.0, 0.45), "knit": (0.9, 0.6, 0.7, 500.0, 0.6)}
SKIN_RADIUS = (1.0, 0.2, 0.1)                        # 光在皮膚裡散開的距離比例：紅的走最遠，所以耳朵、指縫透光時偏紅
WELD_M = 2e-6                                        # 兩個頂點離這麼近（公尺）就當成同一個
PORE_PER_M = 3800.0                                  # 毛孔的密度：每公尺幾個（大約 0.26 公釐一個）


# ───────────────────────── 純計算（不用 Blender 也能跑） ─────────────────────────

def linear(color: str) -> tuple:
    """#rrggbb（螢幕上看到的顏色）換成 Blender 要的線性值。"""
    c = color.lstrip("#")
    if len(c) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in c):
        raise ValueError(f"顏色要寫成 #rrggbb，收到的是「{color}」")
    rgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb)


def ref_frame(width: int, height: int, height_m: float, fill: float = 1.0, feet: float | None = None) -> dict:
    """一張參考圖要立多大、多高，腳底才會剛好在地面（z = 0）、人剛好是 height_m 高。
    fill：圖裡的人佔圖高的幾成（頭頂到腳底）。feet：腳底離圖的下緣佔圖高的幾成；不給就當人上下置中。"""
    if not (0 < fill <= 1):
        raise ValueError("--fill 要在 0 到 1 之間（圖裡的人佔圖高的幾成）")
    feet = (1 - fill) / 2 if feet is None else feet
    if not (0 <= feet <= 1 - fill + 1e-9):
        raise ValueError("--feet 加上 --fill 超過整張圖了")
    tall = height_m / fill                            # 整張圖在場景裡的高度
    wide = tall * width / height
    return {"高": tall, "寬": wide, "中心高度": tall / 2 - feet * tall,
            "顯示大小": max(tall, wide),              # Blender 的圖片空物件：長的那一邊等於顯示大小
            "正交比例": max(tall, wide)}              # 正交相機：畫面長的那一邊在場景裡的長度


def three_point(center, height: float, toward=(0.0, -1.0), key: float = 1.0, fill: float = 0.4, rim: float = 0.8, power: float = 1.0) -> list:
    """三盞燈各放哪、多大、多亮。toward 是「從模型看向相機」在地面上的方向（預設相機在正面 -Y）。
    主光在相機左前方偏上；補光在右邊、低、面積大（陰影才不會死黑）；輪廓光在右後上方，把頭髮和肩膀的邊勾出來。"""
    tx, ty = toward
    n = math.hypot(tx, ty) or 1.0
    tx, ty = tx / n, ty / n
    d = max(1.2, height * 1.6)
    watts = KEY_POWER * power * d * d
    out = []
    for name, turn, lift, ratio, size in ((LIGHTS[0], -40, 35, key, 0.7 * d), (LIGHTS[1], 55, 5, fill, 1.1 * d), (LIGHTS[2], 145, 40, rim, 0.4 * d)):
        a, e = math.radians(turn), math.radians(lift)
        x, y = tx * math.cos(a) - ty * math.sin(a), tx * math.sin(a) + ty * math.cos(a)        # 從相機的方向往旁邊轉 turn 度
        out.append({"名稱": name, "位置": [center[0] + d * x * math.cos(e), center[1] + d * y * math.cos(e), center[2] + d * math.sin(e)],
                    "大小": size, "瓦數": watts * ratio, "看向": list(center)})
    return out


def in_band(z: float, lo: float, hi: float, bottom: float, top: float) -> bool:
    """高度 z 是不是落在身高的 lo 到 hi 之間（0 是腳底、1 是頭頂）。"""
    t = (z - bottom) / max(top - bottom, 1e-9)
    return lo <= t <= hi


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="blender_kit", description="網格路的固定工具")
    ap.add_argument("--blend", help="先開這個 .blend 檔再做（背景模式接著上一步做的時候用）")
    ap.add_argument("--save", help="做完存成這個 .blend 檔；不給而有 --blend 就存回原檔")
    ap.add_argument("--report", help="把量到的數字寫到這個 JSON 檔")
    sub = ap.add_subparsers(dest="tool", required=True, metavar="工具")

    p = sub.add_parser("base", help="載入人體素模")
    p.add_argument("--mesh", required=True, help="素模檔：" + " ".join(MESH_EXT))
    p.add_argument("--height-m", type=float, default=1.65)
    p.add_argument("--name", default="身體")
    p.add_argument("--keep", action="store_true", help="場景裡原本的東西留著（預設先清空）")
    p.add_argument("--no-weld", action="store_true", help="不要把位置完全重疊的頂點合起來（預設會合：很多匯出檔每個面的頂點是分開的，不合的話表面是一片一片的）")

    p = sub.add_parser("refs", help="參考圖和正交相機")
    p.add_argument("--front", help="正面的圖")
    p.add_argument("--side", help="側面的圖")
    p.add_argument("--back", help="背面的圖")
    p.add_argument("--side-faces", choices=["左", "右"], default="左", help="側面那張圖裡，人臉朝畫面的左邊還是右邊")
    p.add_argument("--height-m", type=float, default=1.65)
    p.add_argument("--fill", type=float, default=1.0, help="圖裡的人佔圖高的幾成")
    p.add_argument("--feet", type=float, help="腳底離圖的下緣佔圖高的幾成；不給就當上下置中")
    p.add_argument("--opacity", type=float, default=0.5)
    p.add_argument("--distance-m", type=float, default=4.0, help="相機離人多遠（正交相機不影響大小，只要不要站在模型裡面）")

    p = sub.add_parser("lights", help="三點燈加環境光")
    p.add_argument("--target", help="照著哪個物件擺；不給就照場景裡所有的模型")
    p.add_argument("--mood", choices=sorted(MOODS), default="soft")
    p.add_argument("--key", type=float, default=1.0)
    p.add_argument("--fill", type=float, default=0.4, help="補光是主光的幾倍")
    p.add_argument("--rim", type=float, default=0.8, help="輪廓光是主光的幾倍")
    p.add_argument("--power", type=float, default=1.0, help="整組一起調亮調暗")
    p.add_argument("--no-world", action="store_true", help="不要動環境光")

    p = sub.add_parser("skin", help="皮膚材質")
    p.add_argument("--object", required=True)
    p.add_argument("--tone", default="#c9967a", help="沒有顏色貼圖時的膚色")
    p.add_argument("--color-map")
    p.add_argument("--normal-map")
    p.add_argument("--rough-map")
    p.add_argument("--sss", type=float, default=1.0, help="次表面散射的比重，0 到 1")
    p.add_argument("--scale-mm", type=float, default=6.0, help="光在皮膚裡散開的距離（公釐）；越大越透、越像蠟")
    p.add_argument("--rough", type=float, default=0.42)
    p.add_argument("--pores", type=float, default=0.35, help="程式做的毛孔細紋多明顯，0 是不要")

    p = sub.add_parser("garment", help="照一塊區域做貼身的衣服")
    p.add_argument("--body", required=True, help="穿在哪個物件上")
    p.add_argument("--name", default="衣服")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--group", help="用身體上這個頂點群組圈出來的那一塊")
    g.add_argument("--band", type=float, nargs=2, metavar=("從", "到"), help="用身高的幾成到幾成（0 是腳底、1 是頭頂）")
    g.add_argument("--selected", action="store_true", help="用現在在視窗裡選起來的那些面（只有開著視窗時能用）")
    p.add_argument("--offset-mm", type=float, default=1.5, help="離皮膚多遠")
    p.add_argument("--thickness-mm", type=float, default=0.8)
    p.add_argument("--fabric", choices=sorted(FABRICS), default="lycra")
    p.add_argument("--color", default="#1b3a6b")

    p = sub.add_parser("shot", help="照相機算圖，或原地轉一圈")
    p.add_argument("--out", required=True)
    p.add_argument("--cameras", default="all", help="要算哪幾台，用逗號分開；all 是全部。場景裡沒有相機就自動放一台正面的")
    p.add_argument("--engine", choices=["CYCLES", "BLENDER_EEVEE"], default="CYCLES")
    p.add_argument("--samples", type=int, default=256)
    p.add_argument("--width", type=int, default=1600, help="沒有參考圖尺寸的相機用這個寬度")
    p.add_argument("--aspect", type=float, default=0.75, help="寬除以高")
    p.add_argument("--transparent", action="store_true", help="背景透明（要跟照片疊圖時用）")
    p.add_argument("--turntable", type=int, default=0, help="原地轉一圈算幾張（turn_000.jpg 起）")
    p.add_argument("--target", help="轉盤轉哪個物件；不給就轉場景裡所有的模型")

    p = sub.add_parser("export", help="匯出")
    p.add_argument("--out", required=True)
    p.add_argument("--formats", default="glb", help="用逗號分開：" + " ".join(FORMATS))
    p.add_argument("--objects", default="all", help="要匯出哪幾個物件，用逗號分開；all 是所有模型")
    p.add_argument("--name", default="人像", help="檔名（不含副檔名）")

    p = sub.add_parser("selftest", help="自己做一個假人，把每一樣跑一次")
    p.add_argument("--out", required=True)
    p.add_argument("--engine", choices=["CYCLES", "BLENDER_EEVEE"], default="BLENDER_EEVEE")
    return ap


# ───────────────────────── 在 Blender 裡：共用 ─────────────────────────

def _fail(text: str):
    raise SystemExit(text)


def _obj(name: str):
    o = bpy.data.objects.get(name)
    if o is None:
        _fail(f"場景裡沒有叫「{name}」的物件。現在有：" + "、".join(sorted(x.name for x in bpy.context.scene.objects)[:20]))
    return o


def _meshes(names: str | None = None) -> list:
    """要處理的模型。給名稱就照名稱；不給就是場景裡所有的網格（參考用的和轉盤的支點不算）。"""
    if names and names != "all":
        got = [_obj(n.strip()) for n in names.split(",") if n.strip()]
        if any(o.type != "MESH" for o in got):
            _fail("只能指定網格物件")
        return got
    got = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.get("omnis_ref")]
    if not got:
        _fail("場景裡還沒有模型。先用 base 載入素模")
    return got


def world_box(objs) -> tuple:
    """幾個物件（算過修改器之後）在世界座標的外框：（最小, 最大）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in objs:
        e = o.evaluated_get(dg)
        pts += [e.matrix_world @ mathutils.Vector(c) for c in e.bound_box]
    return [min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]


def _only(objs) -> None:
    """只選這幾個，第一個當作用中的物件。"""
    if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def _set(node, values: dict) -> list:
    """把一組輸入值填進節點；這個版本的 Blender 沒有的名稱收集起來回報，不要默默略過。"""
    missing = []
    for name, v in values.items():
        if name in node.inputs:
            node.inputs[name].default_value = v
        else:
            missing.append(name)
    return missing


def _image(path: str, data: bool = False):
    p = Path(path)
    if not p.is_file():
        _fail(f"找不到圖檔：{path}")
    img = bpy.data.images.load(str(p), check_existing=True)
    if data:
        img.colorspace_settings.name = "Non-Color"   # 法線、粗糙度是數字不是顏色，不能做顏色轉換
    return img


def _round(v, n: int = 4):
    """數字取到小數第 n 位；清單、Blender 的向量就一個一個取。"""
    if isinstance(v, (int, float)):
        return round(float(v), n)
    return [_round(float(x) if not hasattr(x, "__len__") else x, n) for x in v]


# ───────────────────────── 工具 ─────────────────────────

def tool_base(a) -> dict:
    import blender_live as L
    path = Path(a.mesh)
    if path.suffix.lower() not in MESH_EXT or not path.is_file():
        _fail(f"素模檔要是 {' '.join(MESH_EXT)} 其中一種，而且檔案要在：{a.mesh}")
    if not a.keep:
        L.fresh_scene()
    before = set(bpy.context.scene.objects)
    ext, fp = path.suffix.lower(), str(path)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=fp)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=fp)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=fp)
    elif ext == ".ply":
        bpy.ops.wm.ply_import(filepath=fp)
    else:
        bpy.ops.wm.stl_import(filepath=fp)
    new = [o for o in bpy.context.scene.objects if o not in before]
    parts = [o for o in new if o.type == "MESH"]
    if not parts:
        _fail("這個檔案裡沒有網格：" + a.mesh)
    extras = [o.name for o in new if o.type != "MESH"]            # 先記名稱：合併之後，被併掉的物件就不能再碰了
    _only(parts)
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")      # 骨架、空物件帶著的位移先留在模型身上，再把它們拿掉
    if len(parts) > 1:
        bpy.ops.object.join()
    body = bpy.context.view_layer.objects.active
    for name in extras:
        if name in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[name], do_unlink=True)
    old = bpy.data.objects.get(a.name)
    if old is not None and old != body:                           # 同名的舊模型：換掉，不要變成「身體.001」
        bpy.data.objects.remove(old, do_unlink=True)
    body.name = a.name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    lo, hi = world_box([body])
    tall = hi[2] - lo[2]
    if tall < 1e-6:
        _fail("這個模型沒有高度（可能是躺著的，或單位不對）")
    s = a.height_m / tall
    body.scale = (s, s, s)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    lo, hi = world_box([body])
    body.location = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
    welded = 0
    if not a.no_weld:                                             # 只合「同一個位置」的（2 微米內），不會把真的分開的地方黏起來
        bm = bmesh.new()
        bm.from_mesh(body.data)
        count = len(bm.verts)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=WELD_M)
        welded = count - len(bm.verts)
        bm.to_mesh(body.data)
        bm.free()
        body.data.update()
    bpy.ops.object.shade_smooth()
    lo, hi = world_box([body])
    me = body.data
    return {"物件": body.name, "頂點": len(me.vertices), "面": len(me.polygons), "合起來的重疊頂點": welded, "最小": _round(lo), "最大": _round(hi),
            "有貼圖座標": bool(me.uv_layers), "頂點群組": [g.name for g in body.vertex_groups], "材質": [m.name for m in me.materials if m]}


def tool_refs(a) -> dict:
    sc = bpy.context.scene
    given = [("front", a.front), ("side_left" if a.side_faces == "左" else "side_right", a.side), ("back", a.back)]
    given = [(k, p) for k, p in given if p]
    if not given:
        _fail("至少要給一張：--front、--side 或 --back")
    made = []
    for key, path in given:
        label, (dx, dy), (rx, rz) = VIEWS[key]
        img = _image(path)
        w, h = img.size
        try:
            f = ref_frame(w, h, a.height_m, a.fill, a.feet)
        except ValueError as e:
            _fail(str(e))
        for old in (bpy.data.objects.get("參考圖-" + label), bpy.data.objects.get("相機-" + label)):
            if old is not None:                      # 同一個方向再擺一次：換掉舊的，不要疊兩份
                bpy.data.objects.remove(old, do_unlink=True)
        ref = bpy.data.objects.new("參考圖-" + label, None)
        ref.empty_display_type, ref.data, ref.empty_display_size = "IMAGE", img, f["顯示大小"]
        ref.location, ref.rotation_euler = (0, 0, f["中心高度"]), (math.radians(rx), 0, math.radians(rz))
        ref.empty_image_depth, ref.empty_image_side = "BACK", "FRONT"          # 永遠畫在模型後面、只從正確的那一面看得到
        ref.use_empty_image_alpha, ref.color = True, (1, 1, 1, a.opacity)
        ref.show_empty_image_perspective = False                                # 只在正交視圖出現，轉著看的時候不擋路
        ref["omnis_ref"] = True
        sc.collection.objects.link(ref)
        cam = bpy.data.objects.new("相機-" + label, bpy.data.cameras.new("相機-" + label))
        cam.data.type, cam.data.ortho_scale = "ORTHO", f["正交比例"]
        cam.location, cam.rotation_euler = (dx * a.distance_m, dy * a.distance_m, f["中心高度"]), (math.radians(rx), 0, math.radians(rz))
        cam.data.clip_start, cam.data.clip_end = 0.01, a.distance_m * 4
        cam["omnis_w"], cam["omnis_h"] = w, h         # 這台相機算圖要用的尺寸：跟參考圖一樣大，疊起來才對得上
        sc.collection.objects.link(cam)
        made.append({"方向": label, "參考圖": ref.name, "相機": cam.name, "圖": [w, h], "場景裡的高": _round(f["高"]), "場景裡的寬": _round(f["寬"]),
                     "中心高度": _round(f["中心高度"]), "正交比例": _round(f["正交比例"])})
    if sc.camera is None:
        sc.camera = bpy.data.objects[made[0]["相機"]]
    return {"擺了": made, "場景相機": sc.camera.name}


def tool_lights(a) -> dict:
    sc = bpy.context.scene
    lo, hi = world_box(_meshes(a.target))
    center = [(lo[k] + hi[k]) / 2 for k in range(3)]
    toward = (0.0, -1.0)
    if sc.camera is not None:
        v = (sc.camera.location.x - center[0], sc.camera.location.y - center[1])
        if math.hypot(*v) > 1e-6:
            toward = v
    tint, made = MOODS[a.mood], []
    for spec in three_point(center, hi[2] - lo[2], toward, a.key, a.fill, a.rim, a.power):
        old = bpy.data.objects.get(spec["名稱"])
        if old is not None:
            bpy.data.objects.remove(old, do_unlink=True)
        o = bpy.data.objects.new(spec["名稱"], bpy.data.lights.new(spec["名稱"], "AREA"))
        o.data.size, o.data.energy, o.data.color = spec["大小"], spec["瓦數"], tint
        o.location = spec["位置"]
        o.rotation_euler = (mathutils.Vector(spec["看向"]) - o.location).to_track_quat("-Z", "Y").to_euler()
        sc.collection.objects.link(o)
        made.append({"名稱": o.name, "位置": _round(o.location), "瓦數": _round(o.data.energy, 1), "大小": _round(o.data.size, 2)})
    said = "沒動"
    if not a.no_world:
        import blender_build as B
        said = B.world(sc, tint, a.power)
    return {"燈": made, "環境光": said, "照著": _round(center)}


def tool_skin(a) -> dict:
    o = _obj(a.object)
    if o.type != "MESH":
        _fail("皮膚材質只能上在網格物件")
    m = bpy.data.materials.new("皮膚")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    try:
        b.subsurface_method = "RANDOM_WALK_SKIN"     # 專門給皮膚的散射算法
    except TypeError:
        b.subsurface_method = "RANDOM_WALK"
    try:
        tone = linear(a.tone)
    except ValueError as e:
        _fail(str(e))
    missing = _set(b, {"Base Color": (*tone, 1), "Roughness": a.rough, "IOR": 1.4, "Specular IOR Level": 0.5, "Subsurface Weight": a.sss,
                       "Subsurface Radius": SKIN_RADIUS, "Subsurface Scale": a.scale_mm / 1000.0, "Subsurface IOR": 1.4, "Subsurface Anisotropy": 0.8,
                       "Sheen Weight": 0.06, "Sheen Roughness": 0.45})       # 一點點絨毛感：臉頰邊緣逆光時那一圈柔光
    uv = bool(o.data.uv_layers)
    used = []
    if (a.color_map or a.normal_map or a.rough_map) and not uv:
        _fail("這個模型沒有貼圖座標（UV），貼圖接不上。先展開 UV，或不要給貼圖")
    if a.color_map:
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = _image(a.color_map)
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
        used.append("顏色貼圖")
    if a.rough_map:
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = _image(a.rough_map, data=True)
        nt.links.new(t.outputs["Color"], b.inputs["Roughness"])
        used.append("粗糙度貼圖")
    bump_from = None
    if a.normal_map:
        t, nm = nt.nodes.new("ShaderNodeTexImage"), nt.nodes.new("ShaderNodeNormalMap")
        t.image = _image(a.normal_map, data=True)
        nt.links.new(t.outputs["Color"], nm.inputs["Color"])
        bump_from = nm.outputs["Normal"]
        used.append("法線貼圖")
    if a.pores > 0:                                  # 毛孔：照片的解析度看不到，用細胞紋路做凹點，再疊一層大一點的起伏
        coord, cells, uneven = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeTexVoronoi"), nt.nodes.new("ShaderNodeTexNoise")
        cells.inputs["Scale"].default_value, uneven.inputs["Scale"].default_value = PORE_PER_M, PORE_PER_M / 14
        mix, bump = nt.nodes.new("ShaderNodeMath"), nt.nodes.new("ShaderNodeBump")
        mix.operation = "ADD"
        for n in (cells, uneven):
            nt.links.new(coord.outputs["Object"], n.inputs["Vector"])         # 用物件座標：不管有沒有展 UV、縫在哪，毛孔大小都一樣
        nt.links.new(cells.outputs["Distance"], mix.inputs[0])
        nt.links.new(uneven.outputs[0], mix.inputs[1])
        nt.links.new(mix.outputs[0], bump.inputs["Height"])
        missing += _set(bump, {"Strength": a.pores, "Distance": 0.00012})
        if bump_from is not None:
            nt.links.new(bump_from, bump.inputs["Normal"])
        bump_from = bump.outputs["Normal"]
        used.append("程式做的毛孔")
    if bump_from is not None:
        nt.links.new(bump_from, b.inputs["Normal"])
    o.data.materials.clear()
    o.data.materials.append(m)
    return {"物件": o.name, "材質": m.name, "散射算法": b.subsurface_method, "用了": used, "這個版本沒有的設定": missing,
            "散射比重": _round(b.inputs["Subsurface Weight"].default_value) if "Subsurface Weight" in b.inputs else None,
            "散射距離_公尺": _round(b.inputs["Subsurface Scale"].default_value, 5) if "Subsurface Scale" in b.inputs else None}


def _fabric(name: str, kind: str, color: str):
    rough, sheen, sheen_rough, per_m, depth = FABRICS[kind]
    m = bpy.data.materials.new("布料-" + name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    missing = _set(b, {"Base Color": (*linear(color), 1), "Roughness": rough, "Sheen Weight": sheen, "Sheen Roughness": sheen_rough, "IOR": 1.5})
    coord, wave_a, wave_b = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeTexWave"), nt.nodes.new("ShaderNodeTexWave")
    wave_a.bands_direction, wave_b.bands_direction = "X", "Z"                 # 兩個方向的細條紋疊成織紋
    mix, bump = nt.nodes.new("ShaderNodeMath"), nt.nodes.new("ShaderNodeBump")
    mix.operation = "ADD"
    for n in (wave_a, wave_b):
        n.inputs["Scale"].default_value = per_m
        nt.links.new(coord.outputs["Object"], n.inputs["Vector"])
    nt.links.new(wave_a.outputs["Fac"], mix.inputs[0])
    nt.links.new(wave_b.outputs["Fac"], mix.inputs[1])
    nt.links.new(mix.outputs[0], bump.inputs["Height"])
    missing += _set(bump, {"Strength": depth, "Distance": 0.0002})
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m, missing


def tool_garment(a) -> dict:
    body = _obj(a.body)
    if body.type != "MESH":
        _fail("衣服只能做在網格物件上")
    try:
        linear(a.color)
    except ValueError as e:
        _fail(str(e))
    if a.selected and bpy.app.background:
        _fail("--selected 要在開著視窗的 Blender 裡用（背景模式沒有「選起來」這件事）。改用 --group 或 --band")
    _only([body])                                    # 回到物件模式，編輯中選的面才會寫回網格
    bm = bmesh.new()
    bm.from_mesh(body.data)
    lo, hi = world_box([body])
    if a.group:
        g = body.vertex_groups.get(a.group)
        if g is None:
            _fail(f"「{body.name}」沒有叫「{a.group}」的頂點群組。現在有：" + ("、".join(x.name for x in body.vertex_groups) or "沒有任何群組"))
        layer = bm.verts.layers.deform.verify()
        keep = [f for f in bm.faces if all(v[layer].get(g.index, 0.0) >= 0.5 for v in f.verts)]
        how = f"頂點群組 {a.group}"
    elif a.band:
        low, high = sorted(a.band)
        keep = [f for f in bm.faces if in_band((body.matrix_world @ f.calc_center_median()).z, low, high, lo[2], hi[2])]
        how = f"身高的 {low:g} 到 {high:g}"
    else:
        keep = [f for f in bm.faces if f.select]
        how = "視窗裡選起來的面"
    if not keep:
        bm.free()
        _fail(f"用「{how}」沒有圈到任何一個面")
    kept, share = set(keep), len(keep) / max(len(bm.faces), 1)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in kept], context="FACES")
    me = bpy.data.meshes.new(a.name)
    bm.to_mesh(me)
    bm.free()
    old = bpy.data.objects.get(a.name)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    o = bpy.data.objects.new(a.name, me)
    o.matrix_world = body.matrix_world.copy()
    bpy.context.scene.collection.objects.link(o)
    me.materials.clear()
    mat, missing = _fabric(a.name, a.fabric, a.color)
    me.materials.append(mat)
    for p in me.polygons:
        p.use_smooth = True
    wrap = o.modifiers.new("貼身", "SHRINKWRAP")     # 貼著身體表面往外推一點，才不會穿進皮膚
    wrap.target, wrap.wrap_method, wrap.wrap_mode, wrap.offset = body, "NEAREST_SURFACEPOINT", "ABOVE_SURFACE", a.offset_mm / 1000.0
    thick = o.modifiers.new("厚度", "SOLIDIFY")
    thick.thickness, thick.offset, thick.use_even_offset, thick.use_rim = a.thickness_mm / 1000.0, 1.0, True, True      # 只往外長，不往皮膚那邊長
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    tree, inv = BVHTree.FromObject(body, dg), body.matrix_world.inverted()
    ev = o.evaluated_get(dg)
    shape = ev.to_mesh()
    gaps = []
    for v in shape.vertices:
        hit = tree.find_nearest(inv @ (ev.matrix_world @ v.co))
        if hit[0] is not None:
            gaps.append(hit[3])
    faces = len(shape.polygons)
    ev.to_mesh_clear()
    glo, ghi = world_box([o])
    return {"物件": o.name, "穿在": body.name, "圈法": how, "面": len(me.polygons), "佔身體的幾成": _round(share, 3), "加厚之後的面": faces, "布料": a.fabric, "材質": mat.name,
            "離皮膚最近_公釐": _round(min(gaps) * 1000, 3), "離皮膚最遠_公釐": _round(max(gaps) * 1000, 3),
            "最小": _round(glo), "最大": _round(ghi), "這個版本沒有的設定": missing}


def tool_shot(a):
    """每算完一張交回一次（開著視窗時畫面才會更新）。最後一個交回來的是結果。"""
    import blender_live as L
    sc, out = bpy.context.scene, Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    said = L.look(sc, a.engine, a.samples)
    cams = [o for o in sc.objects if o.type == "CAMERA"]
    if a.cameras != "all":
        cams = [_obj(n.strip()) for n in a.cameras.split(",") if n.strip()]
        if any(c.type != "CAMERA" for c in cams):
            _fail("--cameras 裡有不是相機的物件")
    lo, hi = world_box(_meshes(a.target))
    center, tall = [(lo[k] + hi[k]) / 2 for k in range(3)], hi[2] - lo[2]
    if not cams:                                     # 沒有相機：放一台正面的，85mm，剛好把整個模型框進來
        cam = bpy.data.objects.new("相機-自動", bpy.data.cameras.new("相機-自動"))
        cam.data.lens, cam.data.sensor_fit, cam.data.sensor_height = 85.0, "VERTICAL", 24.0
        need = max(tall, (hi[0] - lo[0]) / a.aspect) * 1.12
        cam.location = (center[0], center[1] - need * 85.0 / 24.0, center[2])
        cam.rotation_euler = (math.radians(90), 0, 0)
        sc.collection.objects.link(cam)
        cams = [cam]
    sc.render.film_transparent = bool(a.transparent)
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA" if a.transparent else "RGB"
    L.show(sc)
    shots = []
    for cam in cams:
        sc.camera = cam
        w, h = (int(cam["omnis_w"]), int(cam["omnis_h"])) if "omnis_w" in cam else (a.width, max(2, round(a.width / a.aspect)))
        sc.render.resolution_x, sc.render.resolution_y = w, h
        sc.render.filepath = str(out / (cam.name + ".png"))
        bpy.ops.render.render(write_still=True)
        shots.append({"相機": cam.name, "檔案": cam.name + ".png", "尺寸": [w, h]})
        yield f"算好 {cam.name}（{w}×{h}）"
    frames = 0
    if a.turntable:
        objs = _meshes(a.target)
        pivot = bpy.data.objects.new("轉盤", None)
        pivot.location = (center[0], center[1], 0)
        sc.collection.objects.link(pivot)
        bpy.context.view_layer.update()
        for o in objs:
            if o.parent is None:
                o.parent, o.matrix_parent_inverse = pivot, pivot.matrix_world.inverted()
        sc.camera = cams[0]
        w, h = a.width, max(2, round(a.width / a.aspect))
        sc.render.resolution_x, sc.render.resolution_y = w, h
        sc.render.film_transparent = False
        sc.render.image_settings.file_format = "JPEG"
        sc.render.image_settings.color_mode, sc.render.image_settings.quality = "RGB", 92
        for i in range(a.turntable):
            pivot.rotation_euler[2] = 2 * math.pi * i / a.turntable
            sc.render.filepath = str(out / f"turn_{i:03d}.jpg")
            bpy.ops.render.render(write_still=True)
            frames += 1
            yield f"轉盤 {i + 1}/{a.turntable}"
        pivot.rotation_euler[2] = 0
        for o in objs:                               # 轉完把支點拿掉，模型留在原地
            if o.parent == pivot:
                world = o.matrix_world.copy()
                o.parent = None
                o.matrix_world = world
        bpy.data.objects.remove(pivot, do_unlink=True)
    yield {"算圖": shots, "轉盤張數": frames, "引擎": a.engine, "取樣": a.samples, "說明": said}


def tool_export(a) -> dict:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    kinds = [k.strip().lower() for k in a.formats.split(",") if k.strip()]
    bad = [k for k in kinds if k not in FORMATS]
    if bad or not kinds:
        _fail("--formats 只收：" + " ".join(FORMATS))
    objs = _meshes(a.objects)
    _only(objs)
    files = []
    for k in kinds:
        fp = str(out / f"{a.name}.{k}")
        if k == "glb":
            bpy.ops.export_scene.gltf(filepath=fp, export_format="GLB", use_selection=True, export_apply=True)
        elif k == "fbx":
            bpy.ops.export_scene.fbx(filepath=fp, use_selection=True, use_mesh_modifiers=True)
        elif k == "obj":
            bpy.ops.wm.obj_export(filepath=fp, export_selected_objects=True, apply_modifiers=True)
        elif k == "usd":
            bpy.ops.wm.usd_export(filepath=fp, selected_objects_only=True)
        elif k == "ply":
            bpy.ops.wm.ply_export(filepath=fp, export_selected_objects=True, apply_modifiers=True)
        else:
            bpy.ops.wm.stl_export(filepath=fp, export_selected_objects=True, apply_modifiers=True)
        size = Path(fp).stat().st_size if Path(fp).is_file() else 0
        if not size:
            _fail(f"{k} 沒有匯出成功")
        files.append({"檔案": f"{a.name}.{k}", "大小": size})
    return {"物件": [o.name for o in objs], "匯出": files}


# ───────────────────────── 自我檢查 ─────────────────────────

def _run(argv: list) -> dict:
    """在同一個 Blender 裡叫另一個工具，回它的結果。"""
    a = parser().parse_args([str(v) for v in argv])
    got = TOOL[a.tool](a)
    if hasattr(got, "__next__"):
        last = None
        for last in got:
            pass
        return last
    return got


def _dummy(path: Path) -> None:
    """一個假人：拉長的球當身體、上面一顆小球當頭，兩個物件，大小不對（1.93 公尺）、也沒有站在原點。存成 glb，用來確認 base 會把它合併、擺正。"""
    import blender_live as L
    L.fresh_scene()
    parts = []
    for size, z in (((0.42, 0.27, 1.7), 0.85), ((0.2, 0.22, 0.26), 1.8)):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=48, radius=0.5, location=(3.0, -2.0, z + 5.0))
        o = bpy.context.object
        o.scale = size
        parts.append(o)
    _only(parts)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True)


def _pixels(path: Path):
    """讀一張圖：（高, 寬, 4）的陣列，第 0 列是圖的最下面那一列。"""
    import numpy as np
    img = bpy.data.images.load(str(path))
    w, h = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
    bpy.data.images.remove(img)
    return px


def tool_selftest(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    checks, rep = [], {}

    def ok(name: str, passed: bool, detail=""):
        checks.append({"項目": name, "過": bool(passed), "量到": detail})

    _dummy(out / "dummy.glb")
    b = rep["base"] = _run(["base", "--mesh", out / "dummy.glb", "--height-m", "1.65", "--name", "身體"])
    ok("素模的兩個物件合成一個、每個面分開的頂點合起來了", b["頂點"] == 2 * (64 * 47 + 2) and b["合起來的重疊頂點"] > 0, f"{b['頂點']} 個頂點，合掉 {b['合起來的重疊頂點']} 個")
    ok("素模縮放到身高、腳底貼地、站在原點", abs(b["最大"][2] - 1.65) < 1e-3 and abs(b["最小"][2]) < 1e-3
       and abs(b["最小"][0] + b["最大"][0]) < 1e-3 and abs(b["最小"][1] + b["最大"][1]) < 1e-3, f"最小 {b['最小']}，最大 {b['最大']}")
    yield "base 做完"
    for name, size in (("front", (300, 400)), ("side", (200, 400))):
        img = bpy.data.images.new(name, *size)
        img.filepath_raw, img.file_format = str(out / f"{name}.png"), "PNG"
        img.save()
    r = rep["refs"] = _run(["refs", "--front", out / "front.png", "--side", out / "side.png", "--height-m", "1.65", "--fill", "0.9", "--feet", "0.04"])
    front = r["擺了"][0]
    ok("參考圖的大小和高度", abs(front["場景裡的高"] - 1.65 / 0.9) < 1e-3 and abs(front["場景裡的寬"] - 1.65 / 0.9 * 0.75) < 1e-3
       and abs(front["中心高度"] - (1.65 / 0.9) * (0.5 - 0.04)) < 1e-3 and len(r["擺了"]) == 2, str(front))
    cam = bpy.data.objects[front["相機"]]
    ok("正交相機跟參考圖一樣大", cam.data.type == "ORTHO" and abs(cam.data.ortho_scale - front["場景裡的高"]) < 1e-3 and cam["omnis_w"] == 300, _round(cam.data.ortho_scale))
    yield "refs 做完"
    li = rep["lights"] = _run(["lights", "--mood", "warm"])
    watts = {x["名稱"]: x["瓦數"] for x in li["燈"]}
    ok("三盞燈的比例", len(watts) == 3 and abs(watts["補光"] / watts["主光"] - 0.4) < 1e-3 and abs(watts["輪廓光"] / watts["主光"] - 0.8) < 1e-3, str(watts))
    key, rim = bpy.data.objects["主光"], bpy.data.objects["輪廓光"]
    ok("主光在相機那一側、輪廓光在背後", key.location.y < 0 and rim.location.y > 0, f"主光 y {key.location.y:.2f}，輪廓光 y {rim.location.y:.2f}")
    sk = rep["skin"] = _run(["skin", "--object", "身體", "--tone", "#c9967a"])
    ok("皮膚材質的設定這個版本都有", not sk["這個版本沒有的設定"] and sk["散射算法"] == "RANDOM_WALK_SKIN" and sk["散射比重"] == 1.0, str(sk["這個版本沒有的設定"]) + " " + sk["散射算法"])
    g = rep["garment"] = _run(["garment", "--body", "身體", "--name", "泳裝", "--band", "0.45", "0.6", "--offset-mm", "1.5", "--thickness-mm", "0.8", "--fabric", "lycra"])
    ok("衣服沒有穿進身體", g["面"] > 0 and g["離皮膚最近_公釐"] >= 1.0, f"最近 {g['離皮膚最近_公釐']} 公釐")
    ok("衣服貼身（沒有飄開）", g["離皮膚最遠_公釐"] <= 1.5 + 0.8 + 1.0, f"最遠 {g['離皮膚最遠_公釐']} 公釐")
    ok("布料材質的設定這個版本都有", not g["這個版本沒有的設定"], str(g["這個版本沒有的設定"]))
    yield "lights、skin、garment 做完"
    s = rep["shot"] = _run(["shot", "--out", out / "shots", "--engine", a.engine, "--samples", "8", "--width", "96", "--turntable", "3"])
    sizes = {x["相機"]: x["尺寸"] for x in s["算圖"]}
    px = _pixels(out / "shots" / "相機-正面.png")
    lit = float(px[..., :3].mean())
    row = lambda z: int((z - (front["中心高度"] - front["場景裡的高"] / 2)) / front["場景裡的高"] * px.shape[0])      # 場景裡的高度 → 圖的第幾列
    cloth, skin = px[row(1.65 * 0.525), px.shape[1] // 2, :3], px[row(1.65 * 0.25), px.shape[1] // 2, :3]
    ok("衣服在圖上看得到（藍的），沒穿衣服的地方是膚色", cloth[2] > cloth[0] * 1.3 and skin[0] > skin[2] * 1.15,
       f"衣服那一點的紅綠藍 {_round(cloth, 2)}，皮膚那一點 {_round(skin, 2)}")
    ok("每台相機都算出圖、尺寸跟參考圖一樣", sizes == {"相機-正面": [300, 400], "相機-側面": [200, 400]} and s["轉盤張數"] == 3
       and all((out / "shots" / f"turn_{i:03d}.jpg").is_file() for i in range(3)), str(sizes))
    ok("算出來的圖不是全黑也沒有整片過曝", 0.02 < lit < 0.9, f"平均亮度 {lit:.3f}")
    yield "shot 做完"
    e = rep["export"] = _run(["export", "--out", out / "export", "--formats", ",".join(FORMATS), "--name", "假人"])
    ok("六種格式都匯出了", len(e["匯出"]) == len(FORMATS) and all(x["大小"] > 0 for x in e["匯出"]), str({x["檔案"]: x["大小"] for x in e["匯出"]}))
    back = _run(["base", "--mesh", out / "export" / "假人.glb", "--height-m", "1.65", "--name", "讀回來", "--keep"])
    ok("匯出的 glb 讀得回來", back["頂點"] > 0, f"{back['頂點']} 個頂點")
    yield {"過關": all(c["過"] for c in checks), "Blender": bpy.app.version_string, "檢查": checks, "各工具": rep}


TOOL = {"base": tool_base, "refs": tool_refs, "lights": tool_lights, "skin": tool_skin, "garment": tool_garment, "shot": tool_shot,
        "export": tool_export, "selftest": tool_selftest}


def main(argv=None):
    """每做完一段交回一次。背景模式由 blender_live.finish() 一口氣跑完。"""
    a = parser().parse_args(sys.argv[sys.argv.index("--") + 1:] if argv is None else [str(v) for v in argv])
    if a.blend:
        if not Path(a.blend).is_file():
            _fail(f"找不到 .blend 檔：{a.blend}")
        bpy.ops.wm.open_mainfile(filepath=str(a.blend), load_ui=False, use_scripts=False)      # 不執行檔案裡夾帶的程式
        yield "檔案開好了"
    got = TOOL[a.tool](a)
    result = got
    if hasattr(got, "__next__"):
        for step in got:
            if isinstance(step, dict):
                result = step
            else:
                yield step
    target = a.save or a.blend
    if target:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(target), copy=not bpy.app.background)        # 開著視窗時存一份副本，視窗裡的檔名不變
    text = json.dumps({"工具": a.tool, **result}, ensure_ascii=False, indent=1)
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(text, encoding="utf-8")
    print(text)
    if a.tool == "selftest" and not result["過關"]:
        _fail("自我檢查沒有全過：" + "；".join(c["項目"] for c in result["檢查"] if not c["過"]))
    yield f"{a.tool} 做完了"


if __name__ == "__main__":
    import blender_live as L
    L.finish(main())
