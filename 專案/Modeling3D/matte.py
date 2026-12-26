"""步驟 1：去背。每張畫面算出人的範圍，存成背景透明的 PNG。

    python matte.py <來源資料夾> <輸出資料夾> --model <去背模型的檔案>

來源是校正過鏡頭變形的畫面（PNG），輸出給訓練工具用，檔名一樣。來源不會被改。
訓練工具看到透明的地方就不會長東西（2026-12-24 實測），所以模型裡不會有房間，頭髮邊緣也比較乾淨。

真正在算的是 matte_net.py：找人、粗的範圍、髮絲等級的透明度，三個模型接起來。它要用有 PyTorch 的 Python（生圖服務那一個），
所以這支只負責找到那個 Python、向顯卡仲裁器借顯卡、把它叫起來。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ComputeQueue"))

import gpu_guard  # noqa: E402
import locate  # noqa: E402

NEED_MIB = 7500        # matte_net.py 要借多少。2026-12-26 換成大的那一組：PyTorch 配置到 6,250（一塊 1024×1024、半精度），一張 1.1 秒；CUDA 自己另外要 600
NO_PYTHON = 5         # 結束碼：這台沒有跑得動 .safetensors 模型的 Python


def main(argv=None, lease_fn=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="去背：畫面換成背景透明的 PNG")
    ap.add_argument("src", help="來源資料夾：校正過的畫面（PNG）")
    ap.add_argument("dst", help="輸出資料夾：去背後的畫面")
    ap.add_argument("--model", required=True, help="host/install.py 裝的 vitmatte/model.safetensors；另外兩個模型在它旁邊")
    ap.add_argument("--device", choices=("gpu", "cpu"), default="gpu")
    ap.add_argument("--side", type=int, default=0, help="人的那一塊最長照多大細看（像素）；0 是用 matte_net.py 的預設")
    ap.add_argument("--wait", type=float, default=600, help="顯卡被佔用時最多等幾秒")
    ap.add_argument("--no-gate", action="store_true", help="顯卡仲裁器沒開時不看舊規則直接跑")
    a = ap.parse_args(argv)
    py = locate.torch_python()
    if py is None:
        print("找不到有 PyTorch 的 Python，不能去背。裝好生圖服務的環境，或用環境變數 OMNIS_M3D_TORCH_PYTHON 指給我")
        return NO_PYTHON
    cmd = [py, "-X", "utf8", str(Path(__file__).with_name("matte_net.py")), str(Path(a.src).resolve()), str(Path(a.dst).resolve()),
           "--models", str(Path(a.model).resolve().parent.parent), "--device", "cpu" if a.device == "cpu" else "cuda", *(["--side", str(a.side)] if a.side else [])]
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONWARNINGS": "ignore"}
    if a.device == "cpu":
        return subprocess.run(cmd, env=env).returncode
    try:
        with gpu_guard.borrow("3D 人像去背", NEED_MIB, a.wait, lease_fn, a.no_gate):
            return subprocess.run(cmd, env=env).returncode
    except gpu_guard.Busy as e:
        print(f"{e}。或加 --device cpu 用處理器慢慢算")
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
