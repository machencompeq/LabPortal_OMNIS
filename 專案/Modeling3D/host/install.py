"""在顯卡主機（或自己的電腦）裝好寫實人像建模要用的工具，並用玩具資料把整條流程跑一遍。

    python host/install.py check      這台機器夠不夠：顯卡、顯存、記憶體、硬碟、Python 套件、工具
    python host/install.py fetch      下載工具、核對 sha256、解壓縮
    python host/install.py deps       裝 Python 套件（裝在現在這個 Python 上；要隔開，先自己開一個虛擬環境再跑）
    python host/install.py smoke      用玩具資料跑一遍整條流程，印出數字
    python host/install.py all        上面四步照順序做，有一步沒過就停
    python host/install.py where      印出工具裝在哪裡

fetch 預設抓一定要有的四樣（Blender、Brush、COLMAP、去背模型）。其他的要自己加旗標：
    --with-points    MediaPipe 的特徵點和分區模型（只用處理器）
    --with-few       補角度和看懂人的模型：只有 1 到 19 張照片時要用（約 57 GB）
    --with-models    網格路的大模型（Hunyuan3D-2mini，約 4 GB）
    --only 名稱      只抓清單裡的某一項（可以重複給）
這幾類的檔案格式或授權，要負責人先同意才下載，原因寫在 host/tools.json 每一項的「注意」。

工具和下載檔放在 repo 外面：Windows 是 %LOCALAPPDATA%\\OMNIS\\Modeling3D，用 --home 或環境變數 OMNIS_M3D_HOME 可以改。
清單在 host/tools.json。每個檔案下載後都核對大小和 sha256；清單上沒有官方 sha256 的，第一次下載時記下來，之後每次核對同一個值。
這支程式只用 Python 內建的功能，不用先裝任何套件。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "ComputeQueue"))

import locate  # noqa: E402

HOSTS = {"download.blender.org", "github.com", "huggingface.co", "storage.googleapis.com"}     # 只從這幾個官方來源下載
PACKAGES = [("numpy", "numpy"), ("PIL", "pillow"), ("scipy", "scipy"), ("cv2", "opencv")]            # （import 的名稱, 顯示的名稱）。opencv 有好幾種安裝包，裝哪一種都叫 cv2
OTHER_OPENCV = ("opencv-python", "opencv-python-headless", "opencv-contrib-python-headless")   # 跟 mediapipe 指定的 opencv-contrib-python 不能同時裝
NEED_FREE_GB = 20                                   # 工具約 3 GB，一次人像的工作資料夾約 5 到 15 GB
SMOKE_MIN_DB = 20.0                                 # 玩具資料訓練 2000 步至少要有這個相似度，低於它就是哪裡接錯了
KIT_MIB, KIT_WAIT_S = 2000, 600                     # 固定工具自我檢查要借的顯存、最多等顯卡幾秒
WASH = HERE / "to_safetensors.py"                   # 舊格式的模型檔用它洗成 safetensors（另一個程序、有 PyTorch 的 Python）
GATE_WAIT_S = 20                                    # 問仲裁器有沒有開最多等幾秒：它回答前要先問 nvidia-smi 和 Ollama，處理器滿載時會慢


class Fail(Exception):
    """這一步沒過。訊息是要給人看的。"""


def manifest() -> list[dict]:
    return json.loads((HERE / "tools.json").read_text(encoding="utf-8"))["工具"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def save_installed(h: Path, rec: dict) -> None:
    h.mkdir(parents=True, exist_ok=True)
    tmp = h / "installed.json.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, h / "installed.json")


def download(url: str, dst: Path, size: int | None, opener=urllib.request.urlopen) -> None:
    """下載到 dst。中斷過就接著抓（.part 檔留著）。"""
    u = urlparse(url)
    if u.scheme != "https" or u.hostname not in HOSTS:
        raise Fail(f"這個網址不在允許的官方來源裡：{u.hostname}")
    part = dst.with_name(dst.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if size and have > size:
        part.unlink()
        have = 0
    if not (size and have == size):
        req = urllib.request.Request(url, headers={"User-Agent": "omnis-install", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with opener(req, timeout=60) as r:
                if have and getattr(r, "status", 200) != 206:          # 對方不支援接著抓：從頭來
                    have = 0
                total = size or (have + int(r.headers.get("Content-Length") or 0)) or None
                last = time.monotonic()
                with open(part, "ab" if have else "wb") as f:
                    for block in iter(lambda: r.read(1 << 20), b""):
                        f.write(block)
                        have += len(block)
                        if time.monotonic() - last > 5:
                            last = time.monotonic()
                            print(f"    {have / 1e6:,.0f} MB" + (f" / {total / 1e6:,.0f} MB" if total else ""), flush=True)
        except (urllib.error.URLError, OSError) as e:
            raise Fail(f"下載中斷：{e}。再跑一次會從中斷的地方接著抓") from e
    os.replace(part, dst)


def unpack(archive: Path, dst: Path) -> None:
    """解壓縮到一個全新的資料夾。壓縮檔裡的路徑要是往外跑的（.. 或絕對路徑）就整包不收。"""
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        base = tmp.resolve()
        for n in z.namelist():
            target = (tmp / n).resolve()
            if base != target and base not in target.parents:
                shutil.rmtree(tmp, ignore_errors=True)
                raise Fail(f"壓縮檔裡有往外跑的路徑（{n}），不解壓縮")
        z.extractall(tmp)
    shutil.rmtree(dst, ignore_errors=True)
    os.replace(tmp, dst)


def wanted(items: list[dict], a) -> list[dict]:
    if a.only:
        unknown = [n for n in a.only if n not in [t["名稱"] for t in items]]
        if unknown:
            raise Fail(f"清單裡沒有「{unknown[0]}」。有的是：" + "、".join(t["名稱"] for t in items))
        return [t for t in items if t["名稱"] in a.only]
    flags = {"--with-points": a.with_points, "--with-models": a.with_models, "--with-few": a.with_few}
    return [t for t in items if t["預設"] or flags.get(t.get("旗標"), False)]


def files(t: dict) -> list[dict]:
    """這一項要下載哪些檔案。多半是一個；去背那一項是三個模型、十幾個檔，各放各的資料夾。
    有寫「轉檔」的，官方只有 PyTorch 的舊格式：下載的是「轉檔」裡那個原檔，洗成 safetensors 才放進去；「大小」和「sha256」是洗好的那一份。"""
    return t.get("檔案") or [{"網址": t["網址"], "大小": t["大小"], "sha256": t["sha256"], "放在": t["執行檔"]}]


def put(src: Path, dst: Path) -> None:
    """放一份到 dst。同一顆硬碟就用硬連結：幾十 GB 的模型不用真的再佔一份空間。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def cached(url: str) -> Path | None:
    """這台用 Hugging Face 的工具抓過同一個版本的同一個檔就回它的位置，不用重抓（拿來以後照樣核對 sha256）。"""
    u = urlparse(url)
    part = u.path.strip("/").split("/", 4)                               # 組織/模型/resolve/版本/檔案
    if u.hostname != "huggingface.co" or len(part) != 5 or part[2] != "resolve":
        return None
    base = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    file = base / f"models--{part[0]}--{part[1]}" / "snapshots" / part[3] / part[4]
    return file if file.is_file() else None


def wash(name: str, f: dict, dst: Path, opener) -> None:
    """官方只給舊格式的模型：抓原檔、核對，再用另一個程序洗成 safetensors（只准讀數字、不連網、不載入使用者自己裝的套件）。洗完原檔就刪掉。"""
    python = locate.torch_python()
    if not python:
        raise Fail(f"{name} 有一個檔要先轉格式，轉檔要有 PyTorch。先裝好生圖服務的環境（專案/LOCALLLM/imagegen），或用環境變數 OMNIS_M3D_TORCH_PYTHON 指過去")
    raw = dst.with_name(dst.name + ".raw")
    one_file(name, f["轉檔"], raw, None, opener)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "HF_"))}
    done = subprocess.run([python, "-I", "-X", "utf8", str(WASH), str(raw), str(dst)], env={**env, "HF_HUB_OFFLINE": "1"}, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise Fail(f"{name} 轉格式沒有成功：{(done.stderr.strip() or done.stdout.strip() or '沒有說原因').splitlines()[-1][:300]}")
    raw.unlink()


def one_file(name: str, f: dict, dst: Path, pinned: str | None, opener) -> str:
    """抓一個檔案，核對大小和 sha256，回 sha256。對不上的刪掉、不裝；對的留在下載資料夾，下次不用重抓。"""
    want = f["sha256"] or pinned
    got = sha256(dst) if dst.exists() and dst.stat().st_size == f["大小"] else None
    if got is None or want and got != want:                                 # 還沒有；或是同一個位置放著上一版的檔案，大小剛好一樣
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.unlink(missing_ok=True)
        have = None if f.get("轉檔") else cached(f["網址"])
        if f.get("轉檔"):
            wash(name, f, dst, opener)
        elif have and have.stat().st_size == f["大小"]:
            put(have, dst)
        else:
            download(f["網址"], dst, f["大小"], opener)
        if dst.stat().st_size != f["大小"]:
            dst.unlink()
            raise Fail(f"{name} 的檔案大小跟清單不一樣，已經刪掉。再跑一次；還是不一樣就是官方換了檔案，要重新核對清單")
        got = sha256(dst)
    if want and got != want:
        dst.unlink()
        raise Fail(f"{name} 的 sha256 對不上（要 {want[:12]}…，拿到 {got[:12]}…），已經刪掉，不要用")
    if not want:
        print(f"    官方沒有公布 sha256。這次算出來是 {got}，已經記下來，之後每次核對這個值")
    return got


def fetch(a, opener=urllib.request.urlopen) -> int:
    if sys.platform != "win32" and not a.any_system:
        raise Fail("清單只有 Windows 的檔案。這台不是 Windows，工具要自己裝，再用 run.py 的 --blender、--brush、--colmap 指過去")
    h = locate.home(a.home)
    (h / "dl").mkdir(parents=True, exist_ok=True)
    rec = locate.installed(h)
    for t in wanted(manifest(), a):
        name, exe_rel = t["名稱"], t["執行檔"]
        place = h / "tools" / f"{name}-{t['版本'][:12].replace(' ', '_').replace('/', '_')}"
        exe = place / exe_rel
        old = rec.get(name)
        if old and old.get("版本") == t["版本"] and Path(old["路徑"]).exists() and not a.again:
            print(f"✓ {t['顯示']}（裝過了）")
            continue
        if t.get("注意"):
            print(f"  注意：{t['注意']}")
        free = shutil.disk_usage(h).free
        if free < t["大小"] * (2.5 if t["解壓縮"] else 1.1):
            raise Fail(f"硬碟空間不夠放 {t['顯示']}（要 {t['大小'] * 2.5 / 1e9:.1f} GB，剩 {free / 1e9:.1f} GB）")
        print(f"▶ {t['顯示']} {t['版本'][:12]}（{t['大小'] / 1e6:,.0f} MB）", flush=True)
        got = {}
        for f in files(t):
            if t.get("檔案"):                                                # 好幾個檔：檔名會一樣，照要放的位置分資料夾
                file = h / "dl" / name / f["放在"]
            else:
                file = h / "dl" / Path(urlparse(f["網址"]).path).name
                if name.startswith("hunyuan3d"):                            # 不同模型的檔名可能一樣，各放各的資料夾
                    file = h / "dl" / name / file.name
            got[f["放在"]] = file, one_file(t["顯示"], f, file, (old or {}).get("sha256"), opener)
        if t["解壓縮"]:
            unpack(got[exe_rel][0], place)
        else:                                                               # 全部都核對過才開始放
            for rel, (file, _) in got.items():
                put(file, place / rel)
        if not exe.exists():
            raise Fail(f"解開之後找不到 {exe_rel}，清單可能要更新")
        rec[name] = {"版本": t["版本"], "sha256": got[exe_rel][1], "路徑": str(exe), "時間": time.strftime("%Y-%m-%d %H:%M")}
        save_installed(h, rec)
        print(f"✓ {t['顯示']}")
    print("下載和核對都做完了。接著跑：python host/install.py deps")
    return 0


def gpu() -> dict | None:
    """顯卡的名稱、驅動、顯存。沒有 nvidia-smi 回 None。"""
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15)
        name, driver, total, used = [v.strip() for v in p.stdout.strip().splitlines()[0].split(",")]
        return {"名稱": name, "驅動": driver, "顯存_MiB": int(total), "已用_MiB": int(used)}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def ram_gb() -> tuple[float, float] | None:
    """（總共, 空著）幾 GB。"""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
            s = Status()
            s.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.total / 2 ** 30, s.free / 2 ** 30
        info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        return int(info["MemTotal"].split()[0]) / 2 ** 20, int(info["MemAvailable"].split()[0]) / 2 ** 20
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def packages() -> dict[str, str | None]:
    """要用的套件各是哪一版；沒裝是 None。"""
    got = {}
    for mod, name in PACKAGES + [("mediapipe", "mediapipe"), ("pi_heif", "pi-heif")]:
        try:
            got[name] = str(getattr(importlib.import_module(mod), "__version__", "有"))
        except Exception:                                      # 裝壞的套件 import 時什麼錯都可能丟
            got[name] = None
    return got


def ollama_loaded() -> list[str] | None:
    """對話用的模型現在有哪些還在顯存裡。Ollama 沒開回 None。"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=2) as r:
            return [m.get("name", "?") for m in json.load(r).get("models", [])]
    except (OSError, ValueError):
        return None


def gate_open() -> bool:
    try:
        from gpu_lease import gate_status
        return gate_status(GATE_WAIT_S) is not None
    except ImportError:
        return False


def facts(h: Path) -> dict:
    """這台機器的狀況。不含電腦名稱、使用者名稱、路徑，可以直接貼到 issue。"""
    ram, pk = ram_gb(), packages()
    return {"系統": sys.platform, "Python": sys.version.split()[0], "顯卡": gpu(),
            "記憶體_GB": None if ram is None else {"總共": round(ram[0], 1), "空著": round(ram[1], 1)},
            "硬碟空著_GB": round(shutil.disk_usage(h if h.exists() else h.anchor or ".").free / 1e9, 1),
            "套件": pk, "去背的 Python": locate.torch_python() is not None, "顯卡仲裁器": gate_open(), "Ollama 顯存裡的模型": ollama_loaded(),
            "工具": {n: r["版本"] for n, r in locate.installed(h).items() if Path(r["路徑"]).exists()}}


def check(a) -> int:
    h = locate.home(a.home)
    f = facts(h)
    bad, soft = [], []
    g = f["顯卡"]
    if g:
        print(f"✓ 顯示卡    {g['名稱']}，顯存 {g['顯存_MiB']:,} MiB（現在用了 {g['已用_MiB']:,}），驅動 {g['驅動']}")
        if g["顯存_MiB"] < 8000:
            soft.append("顯存不到 8 GB，訓練會降到比較低的畫質")
    else:
        print("△ 顯示卡    找不到 NVIDIA 顯卡（nvidia-smi 跑不起來）")
        soft.append("沒有 NVIDIA 顯卡：流程跑得動但很慢，也量不到顯存、不會自動降畫質")
    if f["記憶體_GB"]:
        print(f"✓ 記憶體    {f['記憶體_GB']['總共']} GB，空著 {f['記憶體_GB']['空著']} GB")
        if f["記憶體_GB"]["空著"] < 6:
            soft.append("空著的記憶體不到 6 GB，算相機位置和高解析訓練可能不夠")
    print(f"{'✓' if f['硬碟空著_GB'] >= NEED_FREE_GB else '✗'} 硬碟      空著 {f['硬碟空著_GB']} GB（建議 {NEED_FREE_GB} GB 以上）")
    if f["硬碟空著_GB"] < NEED_FREE_GB:
        bad.append("硬碟空間不夠")
    ok_py = sys.version_info >= (3, 10)
    print(f"{'✓' if ok_py else '✗'} Python    {f['Python']}")
    if not ok_py:
        bad.append("Python 要 3.10 以上")
    missing = [n for _, n in PACKAGES if not f["套件"][n]]
    print(("✗ 套件      還沒裝：" + "、".join(missing)) if missing else "✓ 套件      " + "、".join(f"{n} {f['套件'][n]}" for _, n in PACKAGES))
    if missing:
        bad.append("套件沒裝齊：python host/install.py deps")
    print(f"✓ HEIC      pi-heif {f['套件']['pi-heif']}" if f["套件"]["pi-heif"] else "△ HEIC      沒裝 pi-heif，讀不了 iPhone 的 HEIC 照片：python host/install.py deps")
    print("✓ 去背      用生圖服務的 Python 環境跑" if f["去背的 Python"] else
          "△ 去背      找不到生圖服務的 Python 環境（專案/LOCALLLM/imagegen 的 .venv）。不去背也能跑，但臉會粗很多，背景要靠裁切拿掉")
    print(f"{'✓' if f['套件']['mediapipe'] else '△'} 特徵點    " + (f"mediapipe {f['套件']['mediapipe']}" if f["套件"]["mediapipe"] else "沒裝 mediapipe（疊圖時量臉上的點和分區、網格路對位照片要用：python host/install.py deps）"))
    print("✓ 顯卡仲裁器 有開，用顯卡的步驟會排隊借" if f["顯卡仲裁器"] else "△ 顯卡仲裁器 沒開。會照「沒有仲裁器」的規則跑：對話用的模型還在顯存裡就等，剩餘顯存夠才上")
    if f["Ollama 顯存裡的模型"]:
        print("△ Ollama    顯存裡還有模型：" + "、".join(f["Ollama 顯存裡的模型"]) + "（閒置幾分鐘會自己卸載）")
    need = [t for t in manifest() if t["預設"]]
    for t in need:
        have = t["名稱"] in f["工具"]
        print(f"{'✓' if have else '✗'} {t['顯示']}" + (f"  {f['工具'][t['名稱']][:12]}" if have else "  還沒裝：python host/install.py fetch"))
        if not have:
            bad.append(f"{t['顯示']} 還沒裝")
    extra = [t["顯示"] for t in manifest() if not t["預設"] and t["名稱"] in f["工具"]]
    if extra:
        print("  另外裝了：" + "、".join(extra))
    for s in soft:
        print("  提醒：" + s)
    if a.json:
        print(json.dumps(f, ensure_ascii=False, indent=1))
    if bad:
        print("還不能跑：" + "；".join(bad))
        return 1
    print("可以跑了。接著：python host/install.py smoke")
    return 0


def distributions() -> set[str]:
    """這個 Python 裝了哪些套件（pip 上的名稱，小寫）。"""
    try:
        from importlib import metadata
        return {(d.metadata["Name"] or "").lower().replace("_", "-") for d in metadata.distributions()}
    except Exception:
        return set()


def plan_deps(lines: list[str], have: set[str]) -> tuple[list[str], list[str]]:
    """requirements.txt 這次要裝哪幾行，還有跳過的原因（一項一句）。已經裝著的東西不去動它，免得把別的專案弄壞。"""
    skip, why = [], []
    others = [n for n in OTHER_OPENCV if n in have]
    if others and "opencv-contrib-python" not in have:
        skip += ["opencv", "mediapipe"]
        why.append(f"這個 Python 已經裝了 {'、'.join(others)}。mediapipe 指定要 opencv-contrib-python，同一個環境裝兩種 opencv 會互相蓋掉，"
                   "所以這次不裝 mediapipe（流程照常跑，只是少了臉上特徵點和分區的數字）。要用特徵點：開一個乾淨的虛擬環境再跑 deps，"
                   f"或先跑 `python -m pip uninstall -y {' '.join(others)}` 再跑一次 deps。")
    keep = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#") and not (skip and ln.lstrip().startswith(tuple(skip)))]
    return keep, why


def deps(a) -> int:
    keep, why = plan_deps((HERE / "requirements.txt").read_text(encoding="utf-8").splitlines(), distributions())
    for w in why:
        print("△ " + w)
    with tempfile.TemporaryDirectory() as d:                    # 寫成檔案再交給 pip：行尾的註解和「只在某個系統裝」的條件，pip 只在檔案裡認
        req = Path(d) / "requirements.txt"
        req.write_text("\n".join(keep) + "\n", encoding="utf-8")
        code = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(req)]).returncode
    print("套件裝好了。接著：python host/install.py check" if code == 0 else "套件沒有裝完，往上看 pip 印的錯誤")
    return code


def smoke(a) -> int:
    h = locate.home(a.home)
    blender, brush = locate.tool("blender", h), locate.tool("brush", h)
    if not blender or not brush:
        raise Fail("Blender 或 Brush 還沒裝：python host/install.py fetch")
    shot, work = h / "smoke" / "photo", h / "smoke" / "work"
    photo = shot / "images" / "f000.png"
    if a.fresh or not photo.is_file():
        shutil.rmtree(h / "smoke", ignore_errors=True)
        print("▶ 做一張玩具「照片」（一顆猴子頭的正面）", flush=True)
        p = subprocess.run([blender, "-b", "--factory-startup", "-P", str(HERE / "toy_scene.py"), "--", str(shot), "--views", "2", "--size", "512"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode or not photo.is_file():
            raise Fail("Blender 沒有把玩具照片做出來：\n" + (p.stdout + p.stderr)[-800:])
    colmap = locate.tool("colmap", h)
    colmap_ok = None
    if colmap:
        try:
            colmap_ok = subprocess.run([colmap, "help"], capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            colmap_ok = False
        print("✓ COLMAP 能執行" if colmap_ok else "✗ COLMAP 不能執行（可能被防護軟體擋住）。真的拍攝資料要靠它算相機位置，這一項要先排除")
    cmd = [sys.executable, str(ROOT / "run.py"), str(photo), "--out", str(work), "--generator", str(HERE / "toy_generator.py"), "--gen-views", "28", "--gen-vram-mib", "0",
           "--home", str(h), "--steps", str(a.steps), "--body", "半身", "--height-m", "1.2", "--turntable", "12", "--turn-width", "640", "--width", "640", "--blender-mode", a.blender_mode]
    print("▶ 跑整條照片路（一張照片 → 補角度 → 錨點 → 訓練 → 裁切 → 比分 → 算圖 → 疊圖 → 成果頁）。補角度用的是假的生成工具", flush=True)
    start = time.monotonic()
    code = subprocess.run(cmd).returncode
    minutes = round((time.monotonic() - start) / 60, 1)
    rep = {}
    if (work / "report.json").exists():
        rep = json.loads((work / "report.json").read_text(encoding="utf-8"))
    score = (rep.get("比分") or {}).get("平均_dB")
    lay = rep.get("疊圖") if isinstance(rep.get("疊圖"), dict) else {}
    turn = len(list((work / "out" / "render" / "turn").glob("turn_*.jpg")))
    flow_ok = code == 0 and score is not None and score >= SMOKE_MIN_DB and turn == 12 and (work / "out" / "成果.html").exists()
    print("▶ 網格路的固定工具自我檢查（EEVEE 和 Cycles 各一次）", flush=True)
    kit = kit_check(blender, h, a.blender_mode)
    passed = flow_ok and kit["過關"]
    summary = {"通過": passed, "分鐘": minutes, "步數": a.steps, "相似度_dB": score, "訓練": rep.get("訓練"), "疊圖": lay.get("總結"),
               "轉盤張數": turn, "固定工具": kit, "Blender 模式": a.blender_mode, "COLMAP 能執行": colmap_ok, "機器": facts(h)}
    (h / "smoke" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n===== 試跑結果（可以整段貼到 issue，裡面沒有路徑和電腦名稱）=====")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if passed and lay and rep.get("疊圖", {}).get("過關") != rep.get("疊圖", {}).get("張數"):
        print("\n（玩具模型只訓練幾千步，很粗，疊圖沒過門檻是正常的。這裡只看流程接不接得起來；門檻是給真的照片用的。）")
    if passed:
        print(f"\n通過。成果頁在工作資料夾的 out/成果.html，用瀏覽器打開看。\n接著放真的資料：python run.py <照片、照片資料夾或影片> --out <工作資料夾> --height-m <身高>")
        return 0
    if flow_ok:
        print("\n沒有通過：整條流程跑完了，但網格路的固定工具自我檢查沒過：" + json.dumps(kit, ensure_ascii=False))
        return 1
    print("\n沒有通過：" + ("流程中途停了，往上看停在哪一步" if code else f"相似度 {score} dB 不到 {SMOKE_MIN_DB}，或成果沒有出齊"))
    return 1


def kit_check(blender: str, h: Path, mode: str) -> dict:
    """網格路那組固定工具（blender_kit.py）在這台的 Blender 上跑一次自我檢查，兩種算圖引擎各一次。
    材質的設定名稱、匯出的格式每一版 Blender 都可能改，裝好就先對一次；Cycles 那一次順便記下它用的是顯卡還是處理器。"""
    import blender_live
    import gpu_guard
    out = h / "smoke" / "kit"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    result, session, opened = {"過關": True}, None, False
    try:
        with gpu_guard.borrow("3D 人像：固定工具自我檢查", KIT_MIB, KIT_WAIT_S):
            if mode == "live":
                opened = not blender_live.Session(h / "live").alive()
                session = blender_live.Session.open(blender, h)
            for label, engine in (("EEVEE", "BLENDER_EEVEE"), ("Cycles", "CYCLES")):
                rep, why = out / engine / "report.json", ""
                try:
                    blender_live.run_script(blender, "blender_kit", ["--report", rep, "selftest", "--out", out / engine, "--engine", engine],
                                            session=session, log=out / f"{engine}.log", timeout=900)
                except blender_live.LiveError as e:
                    why = str(e).strip().splitlines()[0][:200] if str(e).strip() else "沒有跑完"
                d = json.loads(rep.read_text(encoding="utf-8")) if rep.exists() else {}
                result[label] = {"過關": bool(d.get("過關")), "沒過的項目": [c["項目"] for c in d.get("檢查", []) if not c["過"]],
                                 "算圖用": (d.get("各工具", {}).get("shot", {}) or {}).get("說明") or ("顯卡（EEVEE 本來就用顯卡）" if d else "")}
                if not d:
                    result[label]["原因"] = why or "沒有產生結果"
                result["過關"] = result["過關"] and bool(d.get("過關"))
    except (gpu_guard.Busy, blender_live.LiveError) as e:
        return {"過關": False, "原因": str(e)}
    finally:
        if session is not None and opened:              # 這一步自己開的視窗自己關；本來就開著的不動
            try:
                session.run(blender_live.QUIT, [], timeout=120)
            except blender_live.LiveError:
                pass
    return result


def where(a) -> int:
    h = locate.home(a.home)
    print(f"工具資料夾：{h}")
    for n, r in locate.installed(h).items():
        print(f"  {n:22s} {r['版本'][:12]:13s} {r['路徑']}" + ("" if Path(r["路徑"]).exists() else "   ← 檔案不見了，重新 fetch"))
    return 0


def main(argv=None, opener=urllib.request.urlopen) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="裝好寫實人像建模要用的工具，並試跑一遍")
    ap.add_argument("what", choices=["check", "fetch", "deps", "smoke", "all", "where"])
    ap.add_argument("--home", help="工具資料夾（預設在 repo 外面）")
    ap.add_argument("--with-points", action="store_true", help="連 MediaPipe 的特徵點模型一起抓")
    ap.add_argument("--with-few", action="store_true", help="連補角度和看懂人的模型一起抓（約 57 GB）")
    ap.add_argument("--with-models", action="store_true", help="連網格路的大模型一起抓（約 4 GB）")
    ap.add_argument("--only", action="append", help="只抓清單裡的這一項")
    ap.add_argument("--again", action="store_true", help="裝過了也重新抓、重新核對")
    ap.add_argument("--any-system", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true", help="check 時多印一份可以貼到 issue 的 JSON")
    ap.add_argument("--steps", type=int, default=2000, help="試跑時訓練幾步")
    ap.add_argument("--fresh", action="store_true", help="試跑時重做玩具資料")
    ap.add_argument("--blender-mode", choices=["live", "background"], default="live", help="試跑時 Blender 開不開視窗。live 會跳出視窗，看得到模型")
    a = ap.parse_args(argv)
    try:
        if a.what == "check":
            return check(a)
        if a.what == "fetch":
            return fetch(a, opener)
        if a.what == "deps":
            return deps(a)
        if a.what == "smoke":
            return smoke(a)
        if a.what == "where":
            return where(a)
        for step in (fetch, deps, check, smoke):
            code = step(a, opener) if step is fetch else step(a)
            if code:
                return code
        return 0
    except Fail as e:
        print(f"停下來了：{e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
