"""切小塊：每張畫面只取人那一塊，切成長邊不超過 SIDE 的小塊，再交給訓練工具。解析度不變，人身上一個像素都不少。

為什麼不能整張直接給（Brush 0.3.0，2026-12-25 實測）：
1. 它一次算一張畫面，「點 × 16×16 小格」的配對超過大約 1,678 萬就算不出來：整張變黑，沒有任何錯誤訊息，照樣跑完。
   54 萬個點時，長邊 3,838 的畫面 7 張黑了 6 張，大半的步數都白跑。
2. 點要不要再長，看的是每個像素平均下來的誤差。畫面越大，同一顆點分到的越少，點長不出來，細節就出不來。
切成小塊以後，這兩件事都跟照片多大無關，顯存也只看點數。

每一塊都是自己的一台相機：位置和焦距跟原本一樣，只有中心點搬家。編號也要各自不同，
訓練工具用編號認畫面，編號一樣的只會留下最後一塊。
"""
from __future__ import annotations

import json
import math
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import colmap_io as C

SIDE = 1440           # 一塊最長幾個像素
LAP = 64              # 相鄰兩塊重疊幾個像素
MARGIN = 48           # 人的四周多留幾個像素：要看得到「這裡沒有東西」，輪廓外面才不會長出雜點
LITTLE = 0.001        # 人在這一塊裡佔不到這個比例，就不用這一塊
SEEN = 8              # 不透明度（0 到 255）超過這個值才算有人


def _cuts(a: int, b: int, side: int, lap: int) -> list[tuple[int, int]]:
    """從 a 到 b 平均切成幾段，每段不超過 side，相鄰兩段至少重疊 lap。"""
    n = max(1, math.ceil((b - a - lap) / (side - lap)))
    step = (b - a - lap) / n
    return [(a + math.floor(i * step), b if i == n - 1 else a + math.floor(i * step) + min(side, math.ceil(step) + lap)) for i in range(n)]


def _order(t: dict) -> tuple:
    """訓練工具照檔名排，每 8 塊留 1 塊不學、拿來比分。同一個部位的排在一起，每個部位才會剛好少八分之一，不會有哪一處完全沒學到。
    真照片（錨點）放了好幾份，同一塊的那幾份排在一起，每一塊都會留一份來比。"""
    if C.is_anchor(t["畫面"]):
        who, _, copy = Path(t["畫面"]).stem.rpartition("_")
        return 0, who, t["列"], t["行"], copy
    return 1, "", t["列"], t["行"], t["畫面"]


def write(src: Path, dst: Path, top: int = 0, side: int = 0, lap: int = LAP, margin: int = MARGIN) -> dict[str, dict]:
    """src（images/ 和 sparse/）切成小塊放到 dst（images/、sparse/0/、tiles.json）。原本在 dst 裡的先清掉。
    top 是整張畫面的長邊上限，比它大的先縮小再切；0 是不縮。side 不給就用 SIDE。沒有去背過的畫面整張都用。
    回傳每一塊是哪張畫面的哪裡：{檔名: {"畫面": 原本的檔名, "在哪": [左, 上, 右, 下]}}，位置是縮小之後的像素。"""
    from PIL import Image
    src, dst, side = Path(src), Path(dst), side or SIDE
    sparse = C.find_sparse(src)
    cams, images = C.read_cameras(sparse), [im for im in C.read_images(sparse) if (src / "images" / im["name"]).is_file()]
    shutil.rmtree(dst, ignore_errors=True)
    (dst / "images").mkdir(parents=True)

    def opened(im: dict):
        with Image.open(src / "images" / im["name"]) as pic:
            pic.load()
        k = top / max(pic.size) if top else 1.0
        return pic.resize((max(1, round(pic.width * k)), max(1, round(pic.height * k))), Image.LANCZOS) if k < 1 else pic

    def places(im: dict) -> list[dict]:
        """這張畫面要切哪幾塊。"""
        pic = opened(im)
        body = np.asarray(pic.getchannel("A")) > SEEN if "A" in pic.getbands() else np.ones((pic.height, pic.width), bool)
        ys, xs = np.nonzero(body.any(1))[0], np.nonzero(body.any(0))[0]
        if not len(ys):
            return []
        x0, y0, x1, y1 = max(0, int(xs[0]) - margin), max(0, int(ys[0]) - margin), min(pic.width, int(xs[-1]) + 1 + margin), min(pic.height, int(ys[-1]) + 1 + margin)
        return [{"畫面": im["name"], "在哪": [c, a, d, b], "列": i, "行": j, "圖": pic.size, "im": im}
                for i, (a, b) in enumerate(_cuts(y0, y1, side, lap)) for j, (c, d) in enumerate(_cuts(x0, x1, side, lap)) if body[a:b, c:d].mean() >= LITTLE]
    with ThreadPoolExecutor(8) as ex:
        todo = sorted((t for ts in ex.map(places, images) for t in ts), key=_order)
        small, views, by = {}, [], {}
        for n, t in enumerate(todo):
            im, (x0, y0, x1, y1), name = t["im"], t["在哪"], f"{n:05d}_{Path(t['畫面']).stem}.png"
            c = cams[im["camera_id"]]
            sx, sy = t["圖"][0] / c["w"], t["圖"][1] / c["h"]
            small[n + 1] = {"model": "PINHOLE", "w": x1 - x0, "h": y1 - y0, "fx": c["fx"] * sx, "fy": c["fy"] * sy, "cx": c["cx"] * sx - x0, "cy": c["cy"] * sy - y0}
            views.append({"id": n + 1, "q": im["q"], "t": im["t"], "camera_id": n + 1, "name": name})
            by.setdefault(im["name"], (im, []))[1].append((name, t["在哪"]))

        def save(one) -> None:
            pic = opened(one[0])
            for name, box in one[1]:
                pic.crop(tuple(box)).save(dst / "images" / name, compress_level=1)
        list(ex.map(save, by.values()))
    C.write_text(dst / "sparse" / "0", small, views, *C.read_points(sparse))
    note = {v["name"]: {"畫面": t["畫面"], "在哪": t["在哪"]} for v, t in zip(views, todo)}
    (dst / "tiles.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    return note


def read(dst: Path) -> dict[str, dict]:
    """write() 當時回傳的那一份。還沒切過就是空的。"""
    f = Path(dst) / "tiles.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
