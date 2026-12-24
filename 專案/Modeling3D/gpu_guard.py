"""借顯卡。有顯卡仲裁器就向它借；仲裁器沒開就照舊規則自己看一次。

規則在 ComputeQueue/docx/GPU使用規則.md：
    仲裁器開著    向它借整張卡（語言模型會先讓出來），做完馬上還。
    仲裁器沒開    舊規則：語言模型沒有載在顯卡上，而且空的顯存 ≥ 這一步要的 + 1 GiB，才能用；不然就等，等到時間到就放棄。
    這台沒有 NVIDIA 顯卡（例如只有內建顯示）   沒有共用的東西要讓，直接做。

去背、訓練、算圖都從這裡借，三個地方的行為才會一樣。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ComputeQueue"))

SPARE_MIB = 1024            # 舊規則：除了這一步要的，還要多空這麼多
POLL_S = 10.0               # 舊規則等的時候，每隔幾秒看一次


class Busy(Exception):
    """借不到顯卡。訊息是要給人看的。"""


class Short(Busy):
    """輪到了，可是空的顯存不夠：別的程式佔著（例如開著的 Blender 視窗）。再等也不會變多，要嘛關掉它，要嘛換省一點的設定。"""


TOO_LITTLE = ("顯存不夠", "顯存只空著")          # 仲裁器（gpu_gate.py）和下面舊規則講「空的顯存不夠」時的開頭


def _busy(said: str, why: str) -> Busy:
    return (Short if why.startswith(TOO_LITTLE) else Busy)(said)


def vram_free_mib() -> int | None:
    """顯卡現在空著多少顯存（MiB）。沒有 nvidia-smi（沒有 NVIDIA 顯卡）就回 None。"""
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(p.stdout.split()[0]) if p.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def ollama_loaded() -> list[str]:
    """Ollama 現在載在顯卡上的模型名稱。Ollama 沒開就是空的。"""
    host = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    url = (host if "://" in host else "http://" + host).rstrip("/") + "/api/ps"
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=5) as r:      # 本機的服務，不走代理伺服器
            return [m.get("name", "?") for m in json.load(r).get("models", []) if m.get("size_vram", 1)]
    except (OSError, ValueError):
        return []


def old_rule(need_mib: int, free=None, loaded=None) -> str:
    """仲裁器沒開時的舊規則。現在可以用就回空字串，不行就回原因。"""
    f = (free or vram_free_mib)()
    if f is None:
        return ""
    names = (loaded or ollama_loaded)()
    if names:
        return f"語言模型還載在顯卡上（{names[0]}）"
    if f < need_mib + SPARE_MIB:
        return f"顯存只空著 {f} MiB，這一步要 {need_mib} MiB 再多留 {SPARE_MIB}"
    return ""


@contextmanager
def borrow(job: str, need_mib: int, wait_s: float, lease_fn=None, no_gate: bool = False, rule=None, sleep=time.sleep, clock=time.monotonic):
    """借到了才進得去。裡面拿到的是租約（仲裁器開著時）或 None（仲裁器沒開）。借不到就丟 Busy；
    其中「輪到了但空的顯存不夠」是 Short，外層可以改用省一點的設定再借。

    no_gate：仲裁器沒開時連舊規則都不看，直接做（要自己確認沒有別人在用顯卡）。
    長時間的工作每做完一段要看 租約["lost"]：True 代表被收回了，要馬上停手。
    """
    if lease_fn is None:
        from gpu_lease import gpu_lease as lease_fn
    rule = rule or old_rule
    with lease_fn(job, need_mib, wait_s, project="Modeling3D") as lease:
        if lease is not None and not lease.get("ok"):
            why = str(lease.get("reason", ""))
            raise _busy("借不到顯卡：" + why, why)
        if lease is None and not no_gate:
            end, why = clock() + wait_s, rule(need_mib)
            if why:
                print(f"顯卡仲裁器沒有開，照舊規則等顯卡空出來：{why}", flush=True)
            while why and clock() < end:
                sleep(min(POLL_S, max(0.0, end - clock())))
                why = rule(need_mib)
            if why:
                raise _busy(f"等了 {wait_s:.0f} 秒顯卡還是沒空：{why}。確定沒有別人在用的話，加 --no-gate 再跑一次", why)
        yield lease
