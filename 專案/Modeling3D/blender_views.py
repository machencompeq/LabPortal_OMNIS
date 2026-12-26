"""從「拍照時的那幾台相機」把模型再算一次，拿來跟原照片疊在一起比（疊圖驗收）。

    blender -b --factory-startup -P blender_views.py -- --subject 人像.ply --sparse 相機資料夾 --names a.png,b.png --out 資料夾 [--max-side 1600]

平常由流程交給開著視窗的 Blender 跑（blender_live.py）；上面那一行是不開視窗的跑法。

模型照原本的座標放進來，不轉、不縮放，所以算出來的圖跟照片應該完全疊得上。背景是透明的。
高斯潑濺的顏色照訓練工具的方式疊（splat_color.py），量到的顏色差才是模型的，不是 Blender 換算出來的。
相機檔是 COLMAP 格式、沒有鏡頭變形（PINHOLE）。每台相機擺好之後會自己驗一次：拿幾個點用 Blender 和用公式各投影一次，
差超過半個像素就停下來，免得相機換算錯了還拿去比。
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import mathutils
import numpy as np
from bpy_extras.object_utils import world_to_camera_view

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import blender_live as L  # noqa: E402
import colmap_io as C  # noqa: E402
import splat_color  # noqa: E402

FLIP = mathutils.Matrix.Diagonal((1, -1, -1, 1))            # COLMAP 的相機看向 +Z、Y 朝下；Blender 看向 -Z、Y 朝上
SENSOR = 36.0


def place(cam, view: dict, c: dict, scale: float, sc) -> tuple[int, int]:
    """把 Blender 的相機擺成這一張照片的相機。回傳算圖的寬高。"""
    R = mathutils.Matrix(C.rotation(view["q"]).tolist())
    w2c = mathutils.Matrix.Translation(mathutils.Vector(view["t"])) @ R.to_4x4()
    cam.matrix_world = w2c.inverted() @ FLIP
    w, h = max(1, round(c["w"] * scale)), max(1, round(c["h"] * scale))
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
    sc.render.pixel_aspect_x, sc.render.pixel_aspect_y = 1.0, c["fx"] / c["fy"]
    cam.data.sensor_fit, cam.data.sensor_width = "HORIZONTAL", SENSOR
    cam.data.lens = c["fx"] * SENSOR / c["w"]
    cam.data.shift_x = -(c["cx"] - c["w"] / 2) / c["w"]
    cam.data.shift_y = (c["cy"] - c["h"] / 2) / c["w"] * (c["fy"] / c["fx"])
    cam.data.clip_start, cam.data.clip_end = 0.01, 1000
    bpy.context.view_layer.update()
    return w, h


def drift(cam, view: dict, c: dict, sc) -> float:
    """同一批點，用 Blender 投影和用公式投影差幾個像素（照片原本的解析度）。"""
    R, t = C.rotation(view["q"]), np.asarray(view["t"], float)
    rng = np.random.default_rng(0)
    local = np.column_stack([rng.uniform(-0.4, 0.4, 12), rng.uniform(-0.4, 0.4, 12), rng.uniform(1.5, 4.0, 12)])     # 相機前面的點
    worst = 0.0
    for p in local:
        world = R.T @ (p - t)
        u = c["fx"] * p[0] / p[2] + c["cx"]
        v = c["fy"] * p[1] / p[2] + c["cy"]
        ndc = world_to_camera_view(sc, cam, mathutils.Vector(world.tolist()))
        worst = max(worst, math.hypot(ndc.x * c["w"] - u, (1 - ndc.y) * c["h"] - v))
    return worst


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", required=True)
    ap.add_argument("--sparse", required=True)
    ap.add_argument("--names", required=True, help="要算哪幾張，逗號分開（相機檔裡的檔名）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-side", type=int, default=1600, help="算圖長邊上限；照片比這個大就等比例縮小")
    ap.add_argument("--engine", default="CYCLES")
    ap.add_argument("--samples", type=int, default=128)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if argv is None else argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cams, views = C.read_cameras(Path(a.sparse)), {v["name"]: v for v in C.read_images(Path(a.sparse))}
    names = [n for n in a.names.split(",") if n]
    missing = [n for n in names if n not in views]
    if missing:
        raise SystemExit(f"相機檔裡沒有「{missing[0]}」")

    sc = L.fresh_scene()
    before = set(sc.objects)
    bpy.ops.wm.ply_import(filepath=a.subject)
    new = [o for o in sc.objects if o not in before]
    if not new:
        raise SystemExit("人像檔案裡沒有可以用的模型：" + a.subject)
    paints = [(o, splat_color.Paint(o.data)) for o in new if splat_color.is_splat(o)]
    cam = bpy.data.objects.new("照片相機", bpy.data.cameras.new("照片相機"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    said = L.look(sc, a.engine, a.samples)                      # 跟擺場景用同一份設定；顏色用 Standard，跟照片比才準
    if said:
        print(said)
    if paints:
        sc.view_settings.view_transform = "Raw"                 # 每個點已經換成螢幕數值，輸出時不能再轉一次
        sc.cycles.use_denoising = False                         # 高斯點本來就沒什麼雜點，去雜訊只會抹掉細紋理
    sc.render.film_transparent = True
    sc.render.image_settings.file_format, sc.render.image_settings.color_mode = "PNG", "RGBA"
    L.show(sc)

    done = []
    for n in names:
        v = views[n]
        c = cams[v["camera_id"]]
        if c["model"] != "PINHOLE":
            raise SystemExit(f"「{n}」的相機帶著鏡頭變形（{c['model']}），要先校正過才能比")
        scale = min(1.0, a.max_side / max(c["w"], c["h"]))
        w, h = place(cam, v, c, scale, sc)
        off = drift(cam, v, c, sc)
        if off > 0.5:
            raise SystemExit(f"「{n}」的相機換算不準（差 {off:.2f} 像素），停下來。這是程式的問題，不是拍攝的問題")
        for o, paint in paints:
            paint.aim(cam.matrix_world.translation, o.matrix_world)
        sc.render.filepath = str(out / (Path(n).stem + ".png"))
        bpy.ops.render.render(write_still=True)
        done.append({"名稱": Path(n).stem, "寬": w, "高": h, "縮放": round(scale, 4), "相機換算誤差_px": round(off, 4)})
        yield f"照片相機 {len(done)}/{len(names)}"
    for _, paint in paints:                                     # 視窗還開著：留給人看的是原本的模型和原本的顏色設定
        paint.restore()
    sc.view_settings.view_transform = "Standard"
    (out / "views.json").write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    print("從照片的相機算好了：", len(done), "張")


if __name__ == "__main__":
    L.finish(main())
