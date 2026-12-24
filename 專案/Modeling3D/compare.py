"""驗收用：把「原本拍的」和「模型從同一個位置算出來的」並排，算相似度。要 Pillow 和 numpy。

    python compare.py <原圖資料夾> <算圖資料夾> --out <輸出資料夾>

兩邊用檔名（不含副檔名）配對。輸出 pair-<n>.jpg（左原圖、右算圖）和 scores.json。
相似度用 PSNR（dB，越高越像）。大小不同時，把算圖縮放到原圖大小再比。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

EXT = (".png", ".jpg", ".jpeg")


def psnr(a, b) -> float:
    import numpy as np
    mse = float(((np.asarray(a, dtype=float) - np.asarray(b, dtype=float)) ** 2).mean())
    return 99.0 if mse == 0 else round(10 * math.log10(255 ** 2 / mse), 2)


def compare(src: Path, got: Path, out: Path, width: int = 640) -> dict:
    from PIL import Image
    out.mkdir(parents=True, exist_ok=True)
    mine = {f.stem: f for f in sorted(got.iterdir()) if f.suffix.lower() in EXT}
    rows = []
    for f in sorted(src.iterdir()):
        if f.suffix.lower() not in EXT or f.stem not in mine:
            continue
        a = Image.open(f).convert("RGB")
        b = Image.open(mine[f.stem]).convert("RGB").resize(a.size, Image.LANCZOS)
        n = len(rows) + 1
        h = round(a.height * width / a.width)
        sheet = Image.new("RGB", (width * 2, h))
        sheet.paste(a.resize((width, h), Image.LANCZOS), (0, 0))
        sheet.paste(b.resize((width, h), Image.LANCZOS), (width, 0))
        sheet.save(out / f"pair-{n}.jpg", quality=88)             # 新開一張圖再存，不帶原檔的拍攝資訊
        rows.append({"n": n, "name": f.stem, "psnr": psnr(a, b)})
    scores = [r["psnr"] for r in rows]
    result = {"pairs": rows, "count": len(rows), "mean": round(sum(scores) / len(scores), 2) if scores else None,
              "worst": min(rows, key=lambda r: r["psnr"]) if rows else None}
    (out / "scores.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="原圖和算圖並排，算相似度")
    ap.add_argument("src")
    ap.add_argument("got")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    r = compare(Path(a.src), Path(a.got), Path(a.out))
    if not r["count"]:
        print("兩個資料夾裡沒有檔名相同的圖")
        return 1
    for p in r["pairs"]:
        print(f"第 {p['n']} 張 {p['name']}：{p['psnr']} dB")
    print(f"平均 {r['mean']} dB，最差第 {r['worst']['n']} 張 {r['worst']['psnr']} dB。並排圖在 {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
