"""高斯潑濺訓練：先向顯卡仲裁器借顯卡，再跑訓練工具（Brush），同時記下花多久、顯存最高用多少。

    python train.py <資料夾> --brush <brush_app 執行檔>
    python train.py <資料夾> --brush <...> --start 20000        接著上次存到的步數繼續

資料夾裡要有 images/（照片）和 sparse/0/（COLMAP 算出的相機位置）。成品和 stats.json 放在 <資料夾>/out。
每 8 張留 1 張不拿來訓練，訓練完由 Brush 算出這些畫面放在 out/eval_<步數>/，再用 compare.py 跟原圖比。

顯卡規則見 專案/ComputeQueue/docx/GPU使用規則.md：租約最長一小時，所以這裡 55 分鐘就停，下次用 --start 接著跑。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ComputeQueue"))
LIMIT_S = 55 * 60


def vram_mib() -> int | None:
    """顯卡現在用了多少顯存（MiB）。沒有 nvidia-smi 就回 None。"""
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(p.stdout.split()[0]) if p.returncode == 0 and p.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def command(brush: str, data: Path, out: Path, steps: int, start: int, max_res: int) -> list[str]:
    cmd = [brush, str(data), "--total-steps", str(steps), "--eval-split-every", "8", "--eval-every", str(steps), "--eval-save-to-disk",
           "--export-every", str(max(1000, steps // 6)), "--export-path", str(out), "--max-resolution", str(max_res)]
    return cmd + (["--start-iter", str(start)] if start else [])


def run(cmd: list[str], out: Path, lease: dict | None, probe=vram_mib, limit_s: float = LIMIT_S, tick: float = 5.0) -> dict:
    """跑訓練，每隔 tick 秒量一次顯存、看一次租約。回傳統計。"""
    out.mkdir(parents=True, exist_ok=True)
    began, peak, why = time.monotonic(), None, ""
    with open(out / "train.log", "ab") as log:
        # 在輸出資料夾裡跑：訓練工具會在目前資料夾留快取，不要留在 repo 裡
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=out)
        while p.poll() is None:
            v = probe()
            peak = v if peak is None else max(peak, v or 0)
            if lease and lease.get("lost"):
                why = "租約被收回"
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
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="借顯卡跑高斯潑濺訓練")
    ap.add_argument("data")
    ap.add_argument("--brush", required=True)
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--start", type=int, default=0, help="從第幾步接著跑")
    ap.add_argument("--max-resolution", type=int, default=1920)
    ap.add_argument("--need-mib", type=int, default=14000, help="要借多少顯存")
    ap.add_argument("--wait", type=float, default=900, help="最多等顯卡幾秒")
    ap.add_argument("--no-gate", action="store_true", help="仲裁器沒開時也照跑（要自己確認沒有別人在用顯卡）")
    a = ap.parse_args(argv)
    data = Path(a.data).resolve()
    brush = str(Path(a.brush).resolve()) if Path(a.brush).exists() else a.brush
    out = data / "out"
    if not (data / "images").is_dir() or not (data / "sparse").is_dir():
        print("資料夾裡要有 images/ 和 sparse/（COLMAP 的結果）")
        return 2
    if lease_fn is None:
        from gpu_lease import gpu_lease as lease_fn
    with lease_fn("3D 人像訓練", a.need_mib, a.wait, project="Modeling3D") as lease:
        if lease is None and not a.no_gate:
            print("顯卡仲裁器沒有開。確認沒有別人在用顯卡後，加 --no-gate 再跑一次")
            return 3
        if lease is not None and not lease.get("ok"):
            print("借不到顯卡：" + str(lease.get("reason", "")))
            return 4
        stats = run(command(brush, data, out, a.steps, a.start, a.max_resolution), out, lease)
    print(f"花了 {stats['seconds'] / 60:.1f} 分鐘，顯存最高 {stats['vram_peak_mib']} MiB，存到第 {stats['last_export']} 步")
    if stats["stopped"]:
        print(f"{stats['stopped']}，先停下來。接著跑：加 --start {stats['last_export']}")
        return 5
    return 0 if stats["exit"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
