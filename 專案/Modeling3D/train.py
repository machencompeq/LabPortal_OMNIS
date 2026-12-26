"""高斯潑濺訓練：先向顯卡仲裁器借顯卡，再跑訓練工具（Brush），同時記下花多久、顯存最高用多少。

    python train.py <工作資料夾> --brush <brush_app 執行檔>
    python train.py <工作資料夾> --brush <...> --start 20000        接著上次存到的步數繼續

<工作資料夾>/train/ 裡要有 images/（畫面）和 sparse/（COLMAP 算出的相機位置）。成品和 stats.json 放在 <工作資料夾>/out/。
畫面的長邊超過 1,440 時不要直接給它，會算成全黑（tiles.py 有寫為什麼）：先切成小塊放在 tiles/，再加 --data tiles。run.py 都這樣做。
每 8 張留 1 張不拿來訓練，訓練完由 Brush 算出這些畫面放在 out/eval_<步數>/，再用 compare.py 跟原圖比。

train/ 和 out/ 分開是必要的：Brush 會把資料夾裡找到的 .ply 當成訓練的起點（2026-12-24 實測），
舊的成品如果放在同一個資料夾，新的訓練就不是從頭開始。接著跑時，這支程式會把上次的成品複製成訓練資料旁邊的 init.ply，明確指定起點。

Brush 0.3.0 還有一個限制：圖檔小於 16,387 位元組就讀不了，而且整批不收（2026-12-24 實測）。
這支程式開跑前會把太小的 PNG 補一段空白註記，畫面不變。

顯卡規則見 專案/ComputeQueue/docx/GPU使用規則.md：租約最長一小時，所以這裡 55 分鐘就停，下次用 --start 接著跑。

結束碼：0 跑完；2 資料夾不對；3 仲裁器沒開；4 借不到顯卡；5 租約到了先停（用 --start 接著跑）；
6 顯存快滿了（解析度或點數上限要調低）；7 跑到一半當掉（多半也是顯存不夠）；
8 輪到了但空的顯存不夠這個解析度用（別的程式佔著；調低 --max-resolution 或關掉那個程式）；1 一開始就失敗。
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ComputeQueue"))

import gpu_guard  # noqa: E402
LIMIT_S = 55 * 60
HEADROOM_MIB = 300          # 顯存只剩這麼多就算快滿：再多會溢到一般記憶體，速度掉很多
FULL = "顯存快滿了"
TOO_SMALL = 16387           # Brush 0.3.0 讀不了比這個小的圖檔（2026-12-24 實測，一個位元組一個位元組試出來的；跟圖有幾個像素無關）
PAD_TO = 32 * 1024          # 太小的補到這麼大，留一點餘裕
NEED = [(3840, 10000), (2880, 8500), (2160, 7000), (1920, 6500), (1440, 5500), (1080, 4500)]      # （訓練解析度, 要借多少顯存 MiB）。2026-12-25 量 200 萬點：3840 用 7,859、2880 用 6,704、2160 用 5,251；再多留一點


def need_mib(resolution: int) -> int:
    """這個訓練解析度要借多少顯存。表上沒有的大小照大一級的算，寧可多借。"""
    return next((mib for r, mib in reversed(NEED) if r >= resolution), NEED[0][1])


def vram_mib() -> int | None:
    """顯卡現在用了多少顯存（MiB）。沒有 nvidia-smi 就回 None。"""
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(p.stdout.split()[0]) if p.returncode == 0 and p.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def vram_total_mib() -> int | None:
    """這張顯卡總共多少顯存（MiB）。"""
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(p.stdout.split()[0]) if p.returncode == 0 and p.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def pad_small_images(images: Path) -> int:
    """太小的 PNG 檔在結尾前補一段空白的文字註記，補到訓練工具讀得了的大小。畫面一個像素都不變。回傳補了幾張。

    會遇到的情況：去背後大片透明、或畫面本來就很小，PNG 壓得很小。整個資料夾只要有一張讀不了，訓練工具就整批不收。
    """
    n = 0
    for f in sorted(images.glob("*.png")):
        size = f.stat().st_size
        if size >= TOO_SMALL:
            continue
        b = f.read_bytes()
        if b[:8] != b"\x89PNG\r\n\x1a\n" or b[-12:-4] != b"\0\0\0\0IEND":        # 不是正常結尾的 PNG：不亂動
            continue
        body = b"pad\0" + b" " * max(0, PAD_TO - size - 16)
        f.write_bytes(b[:-12] + struct.pack(">I", len(body)) + b"tEXt" + body + struct.pack(">I", zlib.crc32(b"tEXt" + body) & 0xFFFFFFFF) + b[-12:])
        n += 1
    return n


# 點長得密（訓練工具預設 0.00004、0.1）。臉要用：皮膚的對比很低，門檻高的時候一顆點要管十幾個像素，毛孔畫不出來，還會長出針狀的亮條。
# 2026-12-25 同樣 10,000 步，皮膚的細紋理：0.00002 時留下 20%，0.000005 時 84%（照片自己是 96%）
DENSE = ["--growth-grad-threshold", "0.000005", "--growth-select-fraction", "0.3"]


def matted(images: Path) -> bool:
    """這批畫面有沒有去背過（PNG 帶著透明度）。只讀檔頭。"""
    for f in images.glob("*.png"):
        with open(f, "rb") as s:
            b = s.read(26)
        if len(b) == 26 and b[25] in (4, 6):
            return True
    return False


def command(brush: str, data: Path, out: Path, steps: int, start: int, max_res: int, max_splats: int = 0, dense: bool = False, matted: bool = False) -> list[str]:
    cmd = [brush, str(data), "--total-steps", str(steps), "--eval-split-every", "8", "--eval-every", str(steps), "--eval-save-to-disk",
           "--export-every", str(max(1000, steps // 6)), "--export-path", str(out), "--max-resolution", str(max_res),
           "--growth-stop-iter", str(int(steps * (0.4 if dense else 0.5)))]                      # 後半段不再長新的點，讓長出來的學好
    return (cmd + (DENSE if dense else []) + (["--match-alpha-weight", "1.0"] if matted else []) + (["--max-splats", str(max_splats)] if max_splats else [])
            + (["--start-iter", str(start)] if start else []))


def run(cmd: list[str], out: Path, lease: dict | None, probe=vram_mib, limit_s: float = LIMIT_S, tick: float = 5.0, vram_limit: int | None = None) -> dict:
    """跑訓練，每隔 tick 秒量一次顯存、看一次租約。回傳統計。
    vram_limit：顯存連續三次量到都超過這個數字就停（快滿了，再跑會變很慢或當掉）。"""
    out.mkdir(parents=True, exist_ok=True)
    began, peak, why, full = time.monotonic(), None, "", 0
    with open(out / "train.log", "ab") as log:
        # 在輸出資料夾裡跑：訓練工具會在目前資料夾留快取，不要留在 repo 裡
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=out)
        while p.poll() is None:
            v = probe()
            peak = v if peak is None else max(peak, v or 0)
            full = full + 1 if vram_limit and v and v >= vram_limit else 0
            if lease and lease.get("lost"):
                why = "租約被收回"
            elif full >= 3:
                why = FULL
            elif time.monotonic() - began > limit_s:
                why = "快到租約上限"
            if why:
                p.terminate()
                try:
                    p.wait(30)
                except subprocess.TimeoutExpired:
                    p.kill()
                break
            time.sleep(tick)
    done = sorted((int(f.stem.split("_")[1]) for f in out.glob("export_*.ply") if f.stem.split("_")[1].isdigit()), reverse=True)
    stats = {"seconds": round(time.monotonic() - began, 1), "vram_peak_mib": peak, "exit": p.returncode, "stopped": why, "last_export": done[0] if done else 0}
    (out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    return stats


def main(argv=None, lease_fn=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="借顯卡跑高斯潑濺訓練")
    ap.add_argument("data")
    ap.add_argument("--brush", required=True)
    ap.add_argument("--data", dest="folder", default="train", help="訓練資料是工作資料夾裡的哪一個：train 是整張畫面，tiles 是切好的小塊")
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--start", type=int, default=0, help="從第幾步接著跑")
    ap.add_argument("--max-resolution", type=int, default=1920)
    ap.add_argument("--max-splats", type=int, default=0, help="點數上限；0 是用訓練工具的預設")
    ap.add_argument("--dense", action="store_true", help="點長得密，細節多很多，練得比較慢")
    ap.add_argument("--vram-limit-mib", type=int, default=-1, help="顯存用到這個數字就停；-1 是自動（總顯存減 300），0 是不管")
    ap.add_argument("--need-mib", type=int, default=0, help="要借多少顯存；0 是照解析度自動")
    ap.add_argument("--wait", type=float, default=900, help="最多等顯卡幾秒")
    ap.add_argument("--no-gate", action="store_true", help="仲裁器沒開時不看舊規則直接跑（要自己確認沒有別人在用顯卡）")
    a = ap.parse_args(argv)
    work = Path(a.data).resolve()
    brush = str(Path(a.brush).resolve()) if Path(a.brush).exists() else a.brush
    data, out = work / a.folder, work / "out"
    if not (data / "images").is_dir() or not (data / "sparse").is_dir():
        print(f"工作資料夾裡要有 {a.folder}/images/ 和 {a.folder}/sparse/（COLMAP 的結果）")
        return 2
    stray = [p for p in data.rglob("*.ply") if p != data / "init.ply"]
    if stray:
        print(f"{a.folder}/ 裡有別的模型檔（{stray[0].name}），訓練工具會把它當成起點。先搬走再跑")
        return 2
    padded = pad_small_images(data / "images")
    if padded:
        print(f"有 {padded} 張圖檔太小，訓練工具讀不了，已經補到讀得了的大小（畫面沒有變）")
    if a.start:
        last = out / f"export_{a.start}.ply"
        if not last.exists():
            print(f"找不到第 {a.start} 步的成品（out/{last.name}），沒辦法接著跑")
            return 2
        shutil.copyfile(last, data / "init.ply")              # 明確指定從上次的成品接著訓練
    else:
        (data / "init.ply").unlink(missing_ok=True)
    try:
        with gpu_guard.borrow("3D 人像訓練", a.need_mib or need_mib(a.max_resolution), a.wait, lease_fn, a.no_gate) as lease:
            limit = a.vram_limit_mib
            if limit < 0:
                total = vram_total_mib()
                limit = total - HEADROOM_MIB if total else 0
            stats = run(command(brush, data, out, a.steps, a.start, a.max_resolution, a.max_splats, a.dense, matted(data / "images")), out, lease, vram_limit=limit or None)
    except gpu_guard.Busy as e:
        print(e)
        return 8 if isinstance(e, gpu_guard.Short) else 4
    print(f"花了 {stats['seconds'] / 60:.1f} 分鐘，顯存最高 {stats['vram_peak_mib']} MiB，存到第 {stats['last_export']} 步")
    if stats["stopped"] == FULL:
        print("顯存快滿了，先停下來。把 --max-resolution 或 --max-splats 調低再從頭跑")
        return 6
    if stats["stopped"]:
        print(f"{stats['stopped']}，先停下來。接著跑：加 --start {stats['last_export']}")
        return 5
    if stats["exit"] and stats["seconds"] > 60:
        print("訓練工具跑到一半當掉，多半是顯存不夠。看 out/train.log；把 --max-resolution 或 --max-splats 調低再從頭跑")
        return 7
    return 0 if stats["exit"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
