"""3D 建模的網頁：手機從相簿上傳照片，排隊交給這台的流程（run.py）跑，看得到進度和成果。

    python web.py serve [--port 11439] [--key-file 鑰匙檔] [--site 外面的網址]      開網頁服務（只聽這台電腦自己）
    python web.py import <做好的工作資料夾> --name 名稱          把用指令跑好的成品放進網頁看

外面怎麼進來：手機 → VM 的 https（只限校內）→ 反向 SSH 通道 → 這裡（host/start-web.ps1 會一起開）。
照片、模型、算圖只存在這台：<放工具的地方>/jobs/<編號>/{input, work, job.json, run.log}。VM 只是轉送，不留檔。

誰看得到：要有鑰匙才進得來，鑰匙是一串亂碼，第一次開服務時產生，存在鑰匙檔裡。
登入後瀏覽器拿到一張有期限的票（HttpOnly），換一把鑰匙，舊的票全部失效。連續打錯會鎖一段時間。

一次只跑一件，其他排隊。電腦重開之後，跑到一半的會自己接著跑（run.py 記得做到哪一步）。
只用標準函式庫，不用另外裝套件。
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import locate  # noqa: E402

HOST, PORT = "127.0.0.1", 11439        # 只聽本機。外面一律從通道進來
BASE = "/m3d"
STEPS = ["補角度", "網格", "挑畫面", "相機位置", "去背", "錨點", "訓練", "裁切", "分段", "比分", "算圖", "疊圖", "成果頁"]     # 跟 run.py 同名、同順序（測試會對）
TRAIN_STEPS = 30_000          # 流程還沒決定要練幾步時先顯示這個，跟 run.py 的 FEWEST 一樣
PHOTOS = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")
VIDEOS = (".mp4", ".mov", ".m4v")
PHOTO_MAX, VIDEO_MAX, FILES_MAX = 60 << 20, 1000 << 20, 400          # 一張照片、一支影片最大多大；一次最多幾張
KEEP_FREE = 30 << 30                   # 磁碟至少留這麼多給別人
STAY_S = 90 * 86400                    # 登入一次可以用多久
TRIES, LOCK_S = 5, 15 * 60             # 打錯幾次鑰匙、鎖多久
JSON_MAX = 256 << 10
DESIGN = HERE.parent.parent / "designs" / "omnis-ui" / "source" / "system.css"        # 樣式直接用設計稿那一份，不另外抄
PAGES = {"": ("web.html", "text/html; charset=utf-8"), "web.js": ("web.js", "text/javascript; charset=utf-8"), "live.js": ("live.js", "text/javascript; charset=utf-8"), "m3d.css": ("web.css", "text/css; charset=utf-8")}
CSP = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
CSP_RESULT = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"      # 成果頁是一個檔案，程式寫在裡面


class Bad(Exception):
    """這個請求不能照做。帶著狀態碼和要給人看的話。"""

    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code = code


def free_bytes(p: Path) -> int:
    return shutil.disk_usage(p).free


def read_job(f: Path) -> dict:
    """讀一件工作的紀錄。Windows 上正好在換檔的那一瞬間讀不到，等一下再讀。"""
    for k in range(10):
        with contextlib.suppress(PermissionError):
            return json.loads(f.read_text(encoding="utf-8"))
        time.sleep(0.01 * (k + 1))
    return json.loads(f.read_text(encoding="utf-8"))


def alive(pid: int) -> bool:
    """這個程序還在不在。"""
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="replace").stdout
        return f'"{pid}"' in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def kill_tree(p: subprocess.Popen) -> None:
    """停掉流程和它開的訓練工具、Blender。"""
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(20)


def together() -> None:
    """Windows：這支程式不管怎麼結束（包括被硬停），它開的流程、訓練工具、Blender 都一起結束。

    不然重開服務之後，舊的流程還在跑，新的又從頭接著跑，兩個會同時寫一個資料夾、搶同一張顯卡。
    """
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes as T

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", T.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", T.DWORD), ("f", ctypes.c_size_t), ("g", T.DWORD), ("h", T.DWORD)]

    class Limits(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = T.HANDLE
    k.SetInformationJobObject.argtypes = [T.HANDLE, ctypes.c_int, ctypes.c_void_p, T.DWORD]
    k.AssignProcessToJobObject.argtypes = [T.HANDLE, T.HANDLE]
    job, lim = k.CreateJobObjectW(None, None), Limits()
    lim.Basic.LimitFlags = 0x2000                       # 最後一個把手關掉（也就是這支程式結束）時，裡面的程式全部結束
    if not (job and k.SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim)) and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        print(f"沒有綁成一組（{ctypes.get_last_error()}）。硬停這個服務時，要自己把流程停掉", file=sys.stderr, flush=True)


def gate_status() -> dict:
    """顯卡現在誰在用、誰在等。仲裁器沒開就說沒開。"""
    url = os.environ.get("GPU_GATE_URL", "http://127.0.0.1:11437") + "/status"
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=4) as r:
            d = json.load(r)
    except (OSError, ValueError):
        return {"on": False}
    now = d.get("lease") or None
    return {"on": True, "using": {"job": now.get("job", "?"), "mib": now.get("need_mib"), "held_s": now.get("held_s")} if now else None,
            "waiting": [{"job": p.get("job", "?") if isinstance(p, dict) else str(p)} for p in d.get("pending") or []]}


# ── 設定：網頁上能選的，每一項都對到 run.py 的一個參數 ─────────────────────────────

def _one_of(*vals):
    def f(v):
        if v not in vals:
            raise ValueError
        return str(v)
    return f


def _between(lo, hi, kind=int):
    def f(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError
        return f"{kind(v):g}" if kind is float else str(kind(v))
    return f


def _yes(v):
    if v is not True:
        raise ValueError
    return ""


OPTIONS = {
    "use": ("--input", _one_of("自動", "照片", "繞拍")), "body": ("--body", _one_of("全身", "半身")), "height_m": ("--height-m", _between(0.2, 2.5, float)),
    "max_resolution": ("--max-resolution", _one_of(3840, 2880, 2160, 1920, 1440, 1080)), "steps": ("--steps", _between(1000, 100_000)),
    "max_splats": ("--max-splats", _between(100_000, 10_000_000)), "want": ("--want", _between(20, 400)), "anchor_weight": ("--anchor-weight", _between(1, 40)),
    "no_parts": ("--no-parts", _yes), "part_steps": ("--part-steps", _between(1000, 100_000)), "many_cameras": ("--many-cameras", _yes),
    "blender": ("--blender-mode", _one_of("live", "background")), "keep_open": ("--keep-open", _yes), "engine": ("--engine", _one_of("eevee", "cycles")),
    "samples": ("--samples", _between(8, 1024)), "turntable": ("--turntable", _between(12, 180)), "turn_width": ("--turn-width", _between(400, 3000)),
    "width": ("--width", _between(400, 4000)), "views": ("--views", _between(1, 40)), "overlay_side": ("--overlay-side", _between(400, 3840)),
    "gen_views": ("--gen-views", _between(16, 96)), "gen_minutes": ("--gen-minutes", _between(5, 55)), "gen_vram": ("--gen-vram-mib", _between(1000, 16_000)),
    "strict": ("--strict", _yes), "force": ("--force", _yes), "wait": ("--wait", _between(0, 86_400)), "director": ("--director", _one_of("off", "local")),
}


def settings(given) -> dict:
    """只收上面表列的，值不對就說是哪一項。"""
    if not isinstance(given, dict):
        raise Bad(400, "設定的格式不對")
    for k, v in given.items():
        if k not in OPTIONS:
            raise Bad(400, f"沒有這個設定：{str(k)[:40]}")
        try:
            OPTIONS[k][1](v)
        except (ValueError, TypeError):
            raise Bad(400, f"「{k}」的值不能是 {str(v)[:40]}") from None
    return dict(given)


def arguments(chosen: dict) -> list[str]:
    out = []
    for k, v in chosen.items():
        flag, make = OPTIONS[k]
        text = make(v)
        out += [flag, text] if text else [flag]
    return out


# ── 十二步每一步顯示的字 ────────────────────────────────────────────────

def clock(s) -> str:
    return "" if s is None else f"{int(s) // 3600}:{int(s) % 3600 // 60:02d}:{int(s) % 60:02d}" if s >= 3600 else f"{int(s) // 60}:{int(s) % 60:02d}"


def _say(name: str, r: dict) -> tuple[str, str]:
    """（這一步的結果, 記號）。記號：skip 這次不用、fail 做完了但沒過關、空的就是正常。紀錄裡沒有的不寫。"""
    kind = (r.get("設定") or {}).get("來源")
    v = r.get({"挑畫面": "畫面", "相機位置": "角度"}.get(name, name))
    if name == "補角度":
        return (f"{v['照片']} 張照片補出 {v['補了幾張']} 張環繞畫面" + (f"。沒畫成的角度：{'、'.join(m['哪裡'] for m in v['沒畫成'])}" if v.get("沒畫成") else ""), "") if isinstance(v, dict) else ("這次不用：來源本身就繞了一圈", "skip") if v else ("", "")
    if name == "網格":
        if not isinstance(v, dict):
            return ("這次沒有這一步", "skip") if v is None else (v if v.startswith("沒有") else "這次不用：繞拍還沒有接這一段", "skip")
        last = (v.get("每一輪差幾階") or [{}])[-1]
        return "整個人一張網格，頭髮是一根一根的" + ("，放進 Blender" if v.get("Blender 檔") else "") + ("。照著照片修過顏色，還差 " + "、".join(f"{k} {n:g} 階" for k, n in last.items()) if last else ""), ""
    if name == "錨點" and not v:
        return "這次不用：沒有另外給真照片", "skip"
    if name == "分段" and isinstance(v, str):
        return "這次不用：" + (v[v.find("（") + 1:].rstrip("）") if "（" in v else v), "skip"
    if v is None:
        return "", ""
    if name == "挑畫面":
        n = (r.get("設定") or {}).get("張數")
        return (f"{n} 張留下 {v['留下']} 張" if kind == "繞拍" and n else f"挑出 {v['留下']} 張") + "".join("。" + t for t in v.get("注意") or []), ""
    if name == "相機位置":
        light = r.get("曝光") or {}
        return f"{v.get('畫面')} 張裡 {v.get('算得出位置')} 張算得出位置，繞一圈最大的缺口 {v.get('最大缺口')}°" + (f"。{v['鏡頭']} 種鏡頭或拍法，分開校正" if v.get("鏡頭") else "") + (f"。曝光差最多 {light['差最多_%']}%，已經拉平" if light.get("做") else ""), ""
    if name == "去背":
        return ("背景拿掉了", "") if v == "做了" else (f"這次不用：{v[v.find('（') + 1:].rstrip('）')}，背景靠裁切拿掉", "skip")
    if name == "錨點":
        rest = v.get("沒用上")
        return f"{v.get('照片')} 張真照片{'' if rest else '都'}對到同一個取景的那一格" + (f"。另外 {rest} 張姿勢或衣服不一樣，只當參考" if rest else ""), ""
    if name == "訓練":
        low = "；".join(f"{d['解析度']} {'借不到顯存' if '佔著' in d['原因'] else '裝不下'}" for d in v.get("降級") or [])
        return f"{v['步數']:,} 步，解析度 {v['解析度']}" + (f"。{low}，自己降了級" if low else ""), ""
    if name == "裁切":
        return f"留下 {v['留下'] / 1e4:.0f} 萬個點", ""
    if name == "分段":
        said, rest, top = [], dict(v), v.get("頭") or {}
        if "接回去" in top or (top and set(v) == {"頭"}):               # 頭是另外訓練再接回去的那一種（全身的近拍不夠時，頭可能只是其中一段）
            rest.pop("頭")
            said.append("頭另外訓練一個細的，接回身體" if top.get("做") else f"頭沒有另外做：{top.get('說明', '')}")
        did, no = [n for n, d in rest.items() if d.get("做")], [n for n, d in rest.items() if not d.get("做")]
        if rest:
            said.append("、".join(did) + "做了細節模型" if did else "其他幾段近拍不夠，沒做" if said else "近拍都不夠，只有一個模型")
        if did and no:
            said.append("、".join(no) + "近拍不夠，沒做")
        return "。".join(said), ""
    if name == "比分":
        return f"平均 {v['平均_dB']} dB" + (f"，最差的一張 {v['最差_dB']} dB" if v.get("最差_dB") is not None else ""), ""
    if name == "算圖":
        quick = r.get("即時")
        return (f"特寫 1 張；{'、'.join(v['轉盤'])}各 {v['每圈張數']} 張" if isinstance(v, dict) else str(v)) + (f"。即時看的有 {quick['點'] / 1e4:.0f} 萬個點" if isinstance(quick, dict) else ""), ""
    if name == "疊圖":
        return (f"{v['張數']} 張裡 {v['過關']} 張過關", "fail" if v["過關"] < v["張數"] else "") if isinstance(v, dict) else (str(v), "")
    return "寫好了", ""


def describe(report: dict, done: list, now: str, fail: str = "") -> list[dict]:
    rows, took = [], report.get("用時") or {}
    for name in STEPS:
        text, mark = _say(name, report) if name in done else ("", "")
        state = (mark or "done") if name in done else "fail" if name == fail else "now" if name == now else ""
        rows.append({"name": name, "state": state, "text": text, "time": clock(took.get(name)) if name in done and state != "skip" else ""})
    return rows


# ── 工作 ────────────────────────────────────────────────────────────

class App:
    """所有工作、鑰匙、和那一條做事的執行緒。"""

    def __init__(self, data: Path, key: str, runner: list[str] | None = None, gate=gate_status):
        self.root = Path(data) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.key, self.gate = key.encode(), gate
        self.runner = runner or [sys.executable, "-X", "utf8", str(HERE / "run.py")]
        self.lock, self.wake, self.closing = threading.RLock(), threading.Event(), False
        self.wrong: list[float] = []
        self.proc, self.running, self.stopping = None, None, ""
        self.thread = None
        self.sizes: dict[str, tuple] = {}

    # 登入
    def ticket(self, now: float | None = None) -> str:
        end = str(int((now or time.time()) + STAY_S))
        return end + "." + hmac.new(self.key, end.encode(), hashlib.sha256).hexdigest()

    def welcome(self, t: str) -> bool:
        end, _, sign = t.partition(".")
        if not end.isdigit() or int(end) < time.time():
            return False
        return hmac.compare_digest(sign, hmac.new(self.key, end.encode(), hashlib.sha256).hexdigest())

    def login(self, key) -> str:
        with self.lock:
            now = time.time()
            self.wrong = [t for t in self.wrong if now - t < LOCK_S]
            if len(self.wrong) >= TRIES:
                raise Bad(429, f"打錯太多次，{max(1, round((LOCK_S - now + self.wrong[0]) / 60))} 分鐘後再試")
            if not isinstance(key, str) or not hmac.compare_digest(key.strip().encode(), self.key):
                self.wrong.append(now)
                raise Bad(401, "鑰匙不對")
            self.wrong = []
        return self.ticket()

    # 存取
    def folder(self, jid: str) -> Path:
        if not re.fullmatch(r"[0-9]{8}-[0-9a-f]{12}", jid or "") or not (self.root / jid / "job.json").is_file():
            raise Bad(404, "沒有這一件")
        return self.root / jid

    def load(self, jid: str) -> dict:
        return read_job(self.folder(jid) / "job.json")

    def save(self, j: dict) -> None:
        f = self.root / j["id"] / "job.json"
        t = f.with_suffix(f".{threading.get_ident()}.tmp")
        t.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")
        for k in range(20):                          # Windows 上別人正在讀的那一瞬間換不過去，等一下再換
            try:
                os.replace(t, f)
                return
            except PermissionError:
                time.sleep(0.02 * (k + 1))
        os.replace(t, f)

    def jobs(self) -> list[dict]:
        out = []
        for f in self.root.glob("*/job.json"):
            with contextlib.suppress(OSError, ValueError):
                out.append(read_job(f))
        return sorted(out, key=lambda j: j["made"])

    # 上傳
    def make(self, body: dict) -> dict:
        files, name = body.get("files"), str(body.get("name") or "").strip()[:60] or "人像"
        if not isinstance(files, list) or not files:
            raise Bad(400, "還沒有選照片")
        if len(files) > FILES_MAX:
            raise Bad(413, f"一次最多 {FILES_MAX} 張")
        keep, total, video = [], 0, 0
        for i, f in enumerate(files):
            raw = str(f.get("name") or "") if isinstance(f, dict) else ""
            base = re.split(r"[\\/]", raw)[-1]
            ext, size = Path(base).suffix.lower(), f.get("size") if isinstance(f, dict) else None
            if ext not in PHOTOS + VIDEOS:
                raise Bad(400, f"不收這種檔案：{base[:60] or '（沒有名稱）'}。要照片或影片")
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                raise Bad(400, f"{base[:60]} 是空的")
            if size > (VIDEO_MAX if ext in VIDEOS else PHOTO_MAX):
                raise Bad(413, f"{base[:60]} 太大了")
            video += ext in VIDEOS
            total += size
            stem = re.sub(r"[^0-9A-Za-z_-]+", "_", Path(base).stem)[:40] or "photo"
            keep.append({"name": base[:120], "file": f"{i:03d}_{stem}{ext}", "size": size})       # 檔名由我們編：不會撞名、不會跑到別的資料夾
        if video and len(files) > 1:
            raise Bad(400, "影片一次只能放一支，也不能跟照片混著放")
        if free_bytes(self.root) - total < KEEP_FREE:
            raise Bad(507, "主機的空間不夠，先刪掉不要的")
        chosen = settings(body.get("settings") or {})
        with self.lock:
            j = {"id": time.strftime("%Y%m%d") + "-" + secrets.token_hex(6), "name": name, "made": time.time(), "state": "uploading", "files": keep, "settings": chosen,
                 "version": 1 + max((o["version"] for o in self.jobs() if o["name"] == name), default=0), "why": "", "redo": "", "queued": 0}
            (self.root / j["id"] / "input").mkdir(parents=True)
            self.save(j)
        return j

    def missing(self, j: dict) -> list[int]:
        d = self.root / j["id"] / "input"
        return [i for i, f in enumerate(j["files"]) if not (d / f["file"]).is_file()]

    def receive(self, jid: str, i: str, read, length: int) -> dict:
        j = self.load(jid)
        if not i.isdigit() or int(i) >= len(j["files"]):
            raise Bad(404, "沒有這一張")
        if j["state"] != "uploading":
            raise Bad(409, "這一件已經開始了，不能再加照片")
        f = j["files"][int(i)]
        if length != f["size"]:
            raise Bad(400, "傳上來的大小跟原本說的不一樣，重傳這一張")
        d = self.root / jid / "input"
        part = self.root / jid / f"{int(i):03d}.{secrets.token_hex(4)}.part"
        try:
            with open(part, "wb") as out:
                left = length
                while left:
                    b = read(min(left, 1 << 20))
                    if not b:
                        raise Bad(400, "傳到一半斷了，重傳這一張")
                    out.write(b)
                    left -= len(b)
            os.replace(part, d / f["file"])
        finally:
            part.unlink(missing_ok=True)
        return {"ok": True, "missing": len(self.missing(j))}

    # 排隊、停、刪
    def queue(self, jid: str, body: dict) -> dict:
        redo, more = body.get("redo") or "", settings(body.get("settings") or {})
        if redo and redo not in STEPS:
            raise Bad(400, "沒有這個步驟")
        with self.lock:
            j = self.load(jid)
            if j["state"] in ("queued", "running"):
                raise Bad(409, "這一件已經在排隊或正在跑")
            if not j["files"]:
                raise Bad(409, "這一件是用指令跑好放進來的，這裡沒有照片，不能重跑")
            gone = self.missing(j)
            if gone:
                raise Bad(409, f"還有 {len(gone)} 張沒傳完")
            j.update(state="queued", queued=time.time(), why="", redo=redo, settings={**j["settings"], **more})
            self.save(j)
        self.wake.set()
        return {"ok": True}

    def stop(self, jid: str) -> dict:
        with self.lock:
            j = self.load(jid)
            if j["state"] == "queued":
                self.save({**j, "state": "stopped", "why": "你按了停止"})
            elif self.running == jid and self.proc is not None:
                self.stopping = "你按了停止"
                kill_tree(self.proc)
            else:
                raise Bad(409, "這一件沒有在跑")
        return {"ok": True}

    def delete(self, jid: str) -> dict:
        with self.lock:
            d = self.folder(jid)
            if self.running == jid or self.load(jid)["state"] in ("queued", "running"):
                raise Bad(409, "正在跑或排隊中，先按停止再刪")
            shutil.rmtree(d)
        return {"ok": True}

    # 做事的那一條執行緒
    def start(self) -> None:
        for j in self.jobs():                       # 上次跑到一半電腦關了：放回隊伍最前面，接著跑
            if j["state"] == "running":
                self.save({**j, "state": "queued", "queued": 0})
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.closing = True
        self.wake.set()
        with self.lock:
            if self.proc is not None:
                kill_tree(self.proc)
        if self.thread:
            self.thread.join(30)

    def _loop(self) -> None:
        while not self.closing:
            todo = sorted((j for j in self.jobs() if j["state"] == "queued"), key=lambda j: j["queued"])
            if not todo:
                self.wake.wait(5)
                self.wake.clear()
                continue
            try:
                self._run(todo[0]["id"])
            except Exception as e:                      # 一件壞掉不能讓整個服務停下來
                print(f"工作 {todo[0]['id']} 出錯：{type(e).__name__}: {e}", file=sys.stderr, flush=True)
                with contextlib.suppress(Exception):
                    self.save({**self.load(todo[0]["id"]), "state": "stopped", "why": f"沒有跑起來：{e}"})
                time.sleep(1)

    def _run(self, jid: str) -> None:
        d = self.root / jid
        with self.lock:
            j = self.load(jid)
            if j["state"] != "queued" or self.closing:
                return
            video = [f["file"] for f in j["files"] if Path(f["file"]).suffix in VIDEOS]
            cmd = self.runner + [str(d / "input" / video[0] if video else d / "input"), "--out", str(d / "work")] + arguments({"body": "全身", **j["settings"]})
            if j["redo"] and (d / "work" / "run.json").is_file():
                cmd += ["--redo", j["redo"]]
            log = open(d / "run.log", "ab")
            log.write(f"\n── {time.strftime('%Y-%m-%d %H:%M:%S')} 開始\n".encode())
            log.flush()
            at = log.tell()
            self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=d, env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"))
            self.running, self.stopping = jid, ""
            self.save({**j, "state": "running", "redo": "", "from": j["redo"], "began": time.time(), "why": ""})
        try:
            code = self.proc.wait()
        finally:
            log.close()
            with self.lock:
                self.proc = self.running = None
        with self.lock:
            j = self.load(jid)
            if self.stopping:
                j.update(state="stopped", why=self.stopping)
            elif self.closing:                          # 服務要關了，不是工作的錯：下次開起來接著跑
                j.update(state="queued", queued=0)
            elif code == 0 or code == 3:
                j.update(state="done", why="", ended=time.time())
            else:
                with open(d / "run.log", "rb") as f:
                    f.seek(at)
                    said = [s.strip() for s in f.read().decode("utf-8", "replace").splitlines() if s.strip()]
                stop = next((s for s in reversed(said) if s.startswith("停在「")), "")
                j.update(state="stopped", why=stop or (said[-1][:300] if said else f"流程沒有跑起來（結束碼 {code}）"), ended=time.time())
            self.save(j)

    # 給網頁看的
    def progress(self, j: dict) -> dict:
        w = self.root / j["id"] / "work"
        state, noted = {"done": [], "report": {}}, 0.0
        with contextlib.suppress(OSError, ValueError):
            state, noted = json.loads((w / "run.json").read_text(encoding="utf-8")), (w / "run.json").stat().st_mtime
        done, rep = [n for n in STEPS if n in state.get("done", []) or j["state"] == "done"], state.get("report") or {}      # 做完的那一件，流程後來才加的步驟也算過了
        if j["state"] == "running" and j.get("from") in STEPS and noted < j["began"]:      # 從中間重做、還沒做完第一步：紀錄還是上一次的
            done = [n for n in done if STEPS.index(n) < STEPS.index(j["from"])]
        nxt = next((n for n in STEPS if n not in done), "")
        now, fail = (nxt if j["state"] == "running" else ""), (nxt if j["state"] == "stopped" and not j["why"].startswith("你按了") else "")
        out = {"steps": describe(rep, done, now, fail), "at": len(done) + (1 if now else 0), "report": rep}
        if now:                                         # 這一步做了多久：從上一步寫完紀錄（或這次開始）算起
            out["steps"][STEPS.index(now)]["time"] = clock(max(0, time.time() - max(noted, j["began"])))
        if now == "補角度" and len(j["files"]):
            out["steps"][0]["text"] = self._filling(w, j)
        if now == "訓練":
            out["training"] = self._training(w, j, rep)
            t = out["training"]
            row = out["steps"][STEPS.index("訓練")]
            row["text"] = (f"第 {t['step']:,} 步，共 {t['steps']:,} 步。" if t["step"] else "") + (f"解析度 {t['resolution']}" if t.get("resolution") else "等顯卡") + (f"：{'、'.join(map(str, t['tried']))} 裝不下，自己降了級" if t.get("tried") else "")
        return out

    def _filling(self, w: Path, j: dict) -> str:
        """補角度做到哪裡。生成工具每做完一段會在 gen.log 寫一行「進度 幾/幾 做什麼」。"""
        text = f"請生成工具從 {len(j['files'])} 張照片補出 {j['settings'].get('gen_views', 48)} 張環繞畫面。"
        with contextlib.suppress(OSError):
            if (w / "gen.log").stat().st_mtime >= j["began"]:
                got = re.findall(r"^進度 (\d+)/(\d+) (.{1,40})$", (w / "gen.log").read_text(encoding="utf-8", errors="replace"), re.M)
                if got:
                    return text + f"第 {got[-1][0]} 段，共 {got[-1][1]} 段：{got[-1][2]}"
        return text + "等顯卡"

    def _training(self, w: Path, j: dict, rep: dict) -> dict:
        """訓練到第幾步。訓練工具只有每隔幾千步存檔時才知道，中間照目前的速度推。"""
        steps = int(j["settings"].get("steps") or TRAIN_STEPS)
        out = {"step": 0, "steps": steps, "percent": 0}
        with contextlib.suppress(OSError, ValueError, KeyError, IndexError):
            note = w / "out" / "rung.json"
            r = json.loads(note.read_text(encoding="utf-8"))
            out["steps"] = steps = r.get("步數") or steps
            out.update(resolution=r["rung"][0], tried=[t["解析度"] for t in r.get("tried", [])])
            saves = sorted((int(re.sub(r"\D", "", f.stem)), f.stat().st_mtime) for f in (w / "out").glob("export_*.ply"))
            began = note.stat().st_mtime
            if saves:
                n, t = saves[-1]
                n0, t0 = saves[-2] if len(saves) > 1 else (0, began)
                rate = (n - n0) / max(1.0, t - t0)
                out["step"] = int(min(steps, n + 0.95 * min(rate * (time.time() - t), saves[0][0])))
                if rate > 0:
                    out["left_s"] = int((steps - out["step"]) / rate)
            out["percent"] = round(100 * out["step"] / steps)
        return out

    def brief(self, j: dict, all_jobs: list[dict]) -> dict:
        w = self.root / j["id"] / "work" / "out"
        p = self.progress(j)
        pic = next((x for x in ("render/turn_upper/turn_000.jpg", "render/turn/turn_000.jpg", "render/close/render.png") if (w / x).is_file()), "")
        return {"id": j["id"], "name": j["name"], "version": j["version"], "made": j["made"], "state": j["state"], "why": j["why"], "count": len(j["files"]) or (p["report"].get("設定") or {}).get("張數") or 0, "body": j["settings"].get("body", "全身"),
                "ahead": sum(o["state"] == "running" or o["state"] == "queued" and o["queued"] < j["queued"] for o in all_jobs if o["id"] != j["id"]) if j["state"] == "queued" else 0,
                "picture": pic, "steps": p["steps"], "at": p["at"], "training": p.get("training"), "overlay": p["report"].get("疊圖")}

    def detail(self, jid: str) -> dict:
        j = self.load(jid)
        L = self.jobs()
        d = self.root / jid
        w = d / "work"
        out = {**self.brief(j, L), "settings": j["settings"], "files": [{"name": f["name"], "size": f["size"]} for f in j["files"]], "missing": self.missing(j) if j["state"] == "uploading" else [], "gpu": self.gate(),
               "report": self.progress(j)["report"], "began": j.get("began"), "ended": j.get("ended"), "views": [], "overlays": [], "pairs": [], "downloads": [], "names": {}, "live": 0,
               "versions": [{"id": o["id"], "version": o["version"], "made": o["made"], "state": o["state"], "count": len(o["files"]), "bytes": self.size_of(o)} for o in reversed(L) if o["name"] == j["name"]]}
        with contextlib.suppress(OSError, ValueError):
            for v in json.loads((w / "out" / "render" / "views.json").read_text(encoding="utf-8")):
                shots = sorted(f.name for f in (w / "out" / "render" / v["資料夾"]).glob("turn_*.*"))
                if shots:
                    ring = w / "out" / "render" / v["資料夾"]
                    out["views"].append({"name": v["名稱"], "folder": v["資料夾"], "shots": shots, "small": all((ring / "s" / n).is_file() for n in shots)})      # small：有小張的，轉的時候用
        with contextlib.suppress(OSError):
            out["live"] = int((w / "out" / "live" / "live.json").stat().st_mtime)               # 即時看的小檔是哪一次做的；0 是沒有
        with contextlib.suppress(OSError, ValueError):
            for g in json.loads((w / "out" / "overlay" / "index.json").read_text(encoding="utf-8")):
                o = json.loads((w / "out" / "overlay" / g["代號"] / "overlay.json").read_text(encoding="utf-8"))
                out["overlays"].append({"id": g["代號"], "name": g["名稱"], "count": g["張數"], "passed": g["過關"], "gates": o.get("門檻"), "rows": o.get("每張") or o.get("rows") or []})
        with contextlib.suppress(OSError, ValueError):
            out["pairs"] = json.loads((w / "out" / "compare" / "scores.json").read_text(encoding="utf-8")).get("pairs", [])
        with contextlib.suppress(OSError, ValueError, AttributeError):      # 流程裡的畫面叫 f_0001，換回上傳時的檔名
            given = {f["file"]: f["name"] for f in j["files"]}
            for r in json.loads((w / "check.json").read_text(encoding="utf-8")).get("量測", []):
                out["names"][Path(r["file"]).stem] = given.get(r["from"], r["from"]) if isinstance(r["from"], str) else f"第 {r['from']:.1f} 秒"
        for label, p in (("Blender 檔（.blend）", "person/person.blend"), ("模型（.ply）", "subject.ply"), ("特寫算圖", "render/close/render.png"), ("成果頁", "成果.html")):
            f = w / "out" / p
            if f.is_file():
                out["downloads"].append({"name": label, "path": p, "bytes": f.stat().st_size})
        return out

    def size_of(self, j: dict) -> int:
        """這一件佔多少空間。做完、停下來的不會再變，算一次就好；還在動的一分鐘算一次。"""
        d = self.root / j["id"]
        mark, old = (j["state"], j.get("ended")), self.sizes.get(j["id"])
        if old and old[0] == mark and (j["state"] in ("done", "stopped") or time.time() - old[1] < 60):
            return old[2]
        n = 0
        for f in d.rglob("*"):
            with contextlib.suppress(OSError):          # 訓練中的暫存檔可能剛好不見
                n += f.stat().st_size if f.is_file() else 0
        self.sizes[j["id"]] = (mark, time.time(), n)
        return n

    def home(self) -> dict:
        L = self.jobs()
        used = sum(self.size_of(j) for j in L)
        photos = sum(f["size"] for j in L for f in j["files"])
        has = lambda name: bool(locate.tool(name, self.root.parent))  # noqa: E731
        few = has("generator") or bool(os.environ.get("OMNIS_M3D_GENERATOR")) or locate.few(self.root.parent) is not None
        return {"few_photos": few, "matte": has("matte"), "jobs": [self.brief(j, L) for j in reversed(L)], "bytes": used, "photo_bytes": photos, "free_bytes": free_bytes(self.root), "gpu": self.gate()}

    def result(self, jid: str, rest: str) -> Path:
        """成果檔。只給 work/out/ 裡面的檔案，走不出去。"""
        root = (self.folder(jid) / "work" / "out").resolve()
        parts = rest.split("/")
        if parts[0] != "out" or any(p in ("", ".", "..") or re.search(r'[\\:*?"<>|\x00-\x1f]', p) for p in parts):
            raise Bad(404, "沒有這個檔案")
        f = root.joinpath(*parts[1:]).resolve()
        if root not in f.parents or not f.is_file():
            raise Bad(404, "沒有這個檔案")
        return f


# ── 網頁 ────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "OMNIS", ""
    timeout = 300
    app: App

    def log_message(self, fmt, *args):                  # 不記網址，裡面有工作編號
        pass

    def reply(self, code: int, body, kind="application/json; charset=utf-8", headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        for k, v in {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": CSP, **dict(headers)}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_file(self, f: Path, kind: str, headers: dict):
        with open(f, "rb") as src:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(os.fstat(src.fileno()).st_size))
            for k, v in {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(src, self.wfile, 1 << 20)

    def take(self, n: int) -> bytes:
        b = self.rfile.read(n)
        self.got += len(b)
        return b

    def body(self) -> dict:
        n = self.length()
        if n > JSON_MAX:
            raise Bad(413, "內容太長")
        try:
            d = json.loads(self.take(n) or b"{}")
        except ValueError:
            raise Bad(400, "格式不對") from None
        if not isinstance(d, dict):
            raise Bad(400, "格式不對")
        return d

    def length(self) -> int:
        v = self.headers.get("Content-Length") or "0"
        if not v.isdigit():
            raise Bad(400, "格式不對")
        return int(v)

    def inside(self) -> bool:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "m3d" and self.app.welcome(v):
                return True
        return False

    def same_site(self) -> bool:
        """會改東西的請求，只收從這個網頁自己發出來的。"""
        o = self.headers.get("Origin")
        return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none") and (not o or urllib.parse.urlsplit(o).netloc == self.headers.get("Host"))

    def handle_any(self):
        self.got = 0
        try:
            self.route()
        except Bad as e:
            whole = self.drain()
            self.reply(e.code, {"error": str(e)}, headers={} if whole else {"Connection": "close"})
            self.close_connection = self.close_connection or not whole      # 沒收完的還卡在線上，這條連線不能再用
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            print(f"{self.command} 出錯：{type(e).__name__}: {e}", file=sys.stderr, flush=True)
            with contextlib.suppress(OSError):
                self.reply(500, {"error": "主機這邊出錯了，再試一次"}, headers={"Connection": "close"})
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = handle_any

    def drain(self) -> bool:
        """要退回的內容也先收完（不存）才回答。還在送就先回答的話，中間的轉送程式和防毒會把答案弄丟，對方只看到斷線，看不到原因。"""
        v = self.headers.get("Content-Length") or "0"
        left = int(v) - self.got if v.isdigit() else -1
        if not 0 <= left <= VIDEO_MAX:
            return False
        try:
            self.connection.settimeout(30)
            while left:
                b = self.rfile.read1(min(left, 1 << 20))
                if not b:
                    return False
                left -= len(b)
            self.connection.settimeout(self.timeout)
        except OSError:
            return False
        return True

    def route(self):
        path = urllib.parse.unquote(self.path.split("?")[0])
        read = self.command in ("GET", "HEAD")
        if path == BASE and read:
            return self.reply(301, b"", headers={"Location": BASE + "/"})
        if not path.startswith(BASE + "/"):
            raise Bad(404, "沒有這一頁")
        path = path[len(BASE) + 1:]
        if read and path == "omnis.css":
            return self.reply(200, DESIGN.read_bytes(), "text/css; charset=utf-8", {"Cache-Control": "no-cache"})
        if read and path in PAGES:
            name, kind = PAGES[path]
            return self.reply(200, (HERE / name).read_bytes(), kind, {"Cache-Control": "no-cache"})
        if not read and not self.same_site():
            raise Bad(403, "只收從這個網頁按的")
        if self.command == "POST" and path == "api/login":
            t = self.app.login(self.body().get("key"))
            return self.reply(200, {"ok": True}, headers={"Set-Cookie": f"m3d={t}; Path={BASE}/; Max-Age={STAY_S}; HttpOnly; Secure; SameSite=Strict"})
        if not self.inside():
            raise Bad(401, "要先登入")
        if self.command == "POST" and path == "api/logout":
            return self.reply(200, {"ok": True}, headers={"Set-Cookie": f"m3d=; Path={BASE}/; Max-Age=0; HttpOnly; Secure; SameSite=Strict"})
        return self.work(path.split("/"), path)

    def work(self, p: list[str], path: str):
        m, app = self.command, self.app
        if p[0] == "files" and m in ("GET", "HEAD") and len(p) > 2:
            f = app.result(p[1], "/".join(p[2:]))
            page = f.suffix == ".html"
            fixed = p[2:4] == ["out", "live"] and "?v=" in self.path                             # 即時看的小檔有 30 MB，網址帶著版本，同一版不用再抓
            h = {"Cache-Control": "private, no-cache" if page else "private, max-age=31536000, immutable" if fixed else "private, max-age=3600", "Content-Security-Policy": CSP_RESULT if page else CSP}
            if f.suffix in (".ply", ".blend"):
                h["Content-Disposition"] = "attachment; filename*=UTF-8''" + urllib.parse.quote(app.load(p[1])["name"] + f.suffix)
            return self.send_file(f, "text/html; charset=utf-8" if page else mimetypes.guess_type(f.name)[0] or "application/octet-stream", h)
        if p[:2] == ["api", "jobs"]:
            if len(p) == 2 and m == "GET":
                return self.reply(200, app.home())
            if len(p) == 2 and m == "POST":
                return self.reply(200, app.make(self.body()))
            if len(p) == 3 and m == "GET":
                return self.reply(200, app.detail(p[2]))
            if len(p) == 3 and m == "DELETE":
                return self.reply(200, app.delete(p[2]))
            if len(p) == 4 and m == "POST" and p[3] in ("start", "stop"):
                b = self.body()
                return self.reply(200, app.queue(p[2], b) if p[3] == "start" else app.stop(p[2]))
            if len(p) == 5 and m == "PUT" and p[3] == "files":
                return self.reply(200, app.receive(p[2], p[4], self.take, self.length()))
        raise Bad(404, "沒有這一頁")


def server(app: App, port: int = PORT) -> ThreadingHTTPServer:
    class S(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = os.name != "nt"                 # Windows 上打開的話，兩個服務會同時聽同一個埠

        def handle_error(self, request, client_address):       # 手機切換網路時斷線很常見，不用印一整串
            pass
    return S((HOST, port), type("H", (Handler,), {"app": app}))


def read_key(f: Path) -> str:
    """鑰匙檔沒有就產生一把。檔案裡第一個夠長的字串就是鑰匙，其他行可以寫說明。"""
    if f.is_file():
        for word in re.findall(r"[A-Za-z0-9_-]{16,}", f.read_text(encoding="utf-8-sig")):
            return word
    f.parent.mkdir(parents=True, exist_ok=True)
    k = secrets.token_urlsafe(18)
    f.write_text(f"3D 建模網頁的登入鑰匙（換一把：刪掉這個檔，重開服務）\n\n{k}\n", encoding="utf-8")
    return k


def qr(f: Path, site: str, key: str) -> None:
    """給手機掃的圖：打開網頁並直接登入。鑰匙放在 # 後面，瀏覽器不會把它送出去，網頁用完就從網址拿掉。"""
    import cv2
    code = cv2.QRCodeEncoder.create().encode(f"{site}#key={key}")
    code = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    k = max(1, -(-480 // code.shape[0]))
    f.write_bytes(cv2.imencode(".png", cv2.resize(code, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST))[1].tobytes())


def bring(data: Path, src: Path, name: str) -> str:
    """把用指令跑好的工作資料夾放進網頁。複製一份，原本的不動。"""
    state = json.loads((src / "run.json").read_text(encoding="utf-8"))
    rep = state.get("report") or {}
    app = App(data, "import-only-key-not-used")
    with app.lock:
        jid = time.strftime("%Y%m%d") + "-" + secrets.token_hex(6)
        d = app.root / jid
        (d / "input").mkdir(parents=True)
        shutil.copytree(src, d / "work", ignore=shutil.ignore_patterns("frames", "undistorted", "train", "tiles", "export_*.ply", "eval_*", "colmap", "target", "input"))
        s = rep.get("設定") or {}
        app.save({"id": jid, "name": name, "made": time.time(), "state": "done", "files": [], "settings": {"body": s.get("身體", "全身")}, "version": 1 + max((o["version"] for o in app.jobs() if o["name"] == name), default=0),
                  "why": "", "redo": "", "queued": 0})
    return jid


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="3D 建模的網頁服務")
    ap.add_argument("do", choices=["serve", "import"])
    ap.add_argument("src", nargs="?")
    ap.add_argument("--name", default="人像")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--home", help="照片和成品放哪裡。不給就跟工具放在一起")
    ap.add_argument("--key-file", help="登入鑰匙放在哪個檔。不給就放在照片旁邊")
    ap.add_argument("--site", help="外面看到的網址。給了就在鑰匙檔旁邊放一張給手機掃的圖，掃了直接登入")
    a = ap.parse_args(argv)
    data = locate.home(a.home)
    if a.do == "import":
        print("放進去了：" + bring(data, Path(a.src).resolve(), a.name))
        return 0
    f = Path(a.key_file).resolve() if a.key_file else data / "web-key.txt"
    key = read_key(f)
    if a.site:
        try:
            qr(f.with_name(f.stem + "-手機掃這張.png"), a.site, key)
        except (ImportError, OSError) as e:
            print(f"給手機掃的圖沒有做成：{e}", file=sys.stderr, flush=True)
    app = App(data, key)
    srv = server(app, a.port)                           # 先佔到埠才動工作：已經有一個服務在跑時，這裡就停
    together()
    app.start()
    print(f"開好了：http://{HOST}:{a.port}{BASE}/　鑰匙在 {f.name}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
