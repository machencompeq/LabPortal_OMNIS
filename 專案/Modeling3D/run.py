"""一個指令跑完寫實人像的整條流程：照片或影片進去，模型、疊圖驗收、360 度轉盤圖和一頁成果出來。

    python run.py <來源> [<來源> …] --out <工作資料夾> [--height-m 真人身高]

來源可以是下面任何一種，會自己分辨；要自己指定就加 --input 照片 或 --input 繞拍：
    一張或幾張照片（圖片檔，或放圖片的資料夾）  照片路：沒拍到的角度先請生成工具補出一圈畫面，真照片當成份量最重的「錨點」
    繞著人拍的照片（20 張以上）或影片          繞拍路：直接從畫面重建，不用生成
工具（Blender、訓練工具、COLMAP、去背模型、補角度的生成工具）先用 host/install.py 裝好，這裡會自己找到；
也可以用 --blender、--brush、--colmap、--matte、--generator 指定。

照片路的「補角度」是一支外掛的工具（要顯卡），流程這樣叫它：
    <工具> --photos <照片資料夾> --out <輸出資料夾> --views <張數> --body <全身|半身>
它要寫出 images/*.png、sparse/0/（COLMAP 格式、沒有鏡頭變形）、anchors.json（[{"photo": 照片檔名, "frame": 跟它同一個取景的那一格}]）。
也可以多給 sheet.jpg（照片、去背以後、它畫的樣子並排）、missed.json（哪些角度沒畫成）、beauty.json 和 beauty.jpg（照片拍得到的地方它改了多少），會放到網頁上。
host/toy_generator.py 是一支假的（不管給什麼都交出一顆猴子頭），只拿來試流程接不接得起來。

畫面和相機已經用別的工具做好的話：
    python run.py <畫面資料夾> --out <工作資料夾> --sparse <算好的相機資料夾> [--anchor <真照片> …]
--sparse：相機位置已經算好（COLMAP 格式、沒有鏡頭變形），不跑 COLMAP；畫面要是 PNG，檔名跟相機檔裡寫的一樣。
--anchor：把真照片當成最清楚、份量最重的一張放進訓練（可以給好幾次）。它要跟其中一格是同一個取景，解析度可以高很多。
          給了 --anchor，畫面也是全部照用、不挑；沒給 --sparse 的話相機位置由 COLMAP 算。

步驟：補角度 → 網格 → 挑畫面 → 相機位置 → 去背 → 錨點 → 訓練 → 裁切 → 分段 → 比分 → 算圖 → 疊圖 → 成果頁
做完的步驟記在 <工作資料夾>/run.json。中斷後再跑同一行，會從沒做完的那一步接著做；要從某一步重做：--redo <步驟名>。
數字在 <工作資料夾>/report.json，給人看的那一頁是 <工作資料夾>/out/成果.html（用瀏覽器打開）。

工作資料夾裡會有：
    photos/        照片路：轉正、重存過的照片
    gen/           照片路：生成工具補出來的畫面和相機。gen/mesh/ 是網格、髮絲、貼圖、照片的光
    frames/        挑出來的畫面
    colmap/        COLMAP 的工作區
    undistorted/   校正鏡頭變形後的畫面和相機
    train/         去背後的畫面和相機，整張的。裁切、找頭、疊圖都用這一份
    tiles/         把 train/ 切成小塊（tiles.py），給訓練工具看的。這裡不能放別的模型檔
    anchor/        有真照片當錨點時：轉正、去背後的真照片
    parts/         全身分段：每一段自己的訓練資料和成品
    out/           Blender 裡的人（person/person.blend）、訓練成品、裁好的人（subject.ply）、各段的細節模型（parts/）、比分（compare/）、算圖（render/）、疊圖（overlay/）、照片跟補出來的樣子並排（gen/）、成果.html

顯卡：去背、訓練、算圖各自借，一次只做一件、做完馬上還（顯卡仲裁器一小時會收回）。仲裁器沒開時照舊規則自己看（gpu_guard.py）。
訓練從這批畫面能用的最高解析度開始；顯存快滿、中途當掉或別的程式佔著顯存，就自動降一級從頭跑。最後用了哪一級、為什麼降，記在 report.json。
Blender 預設開著視窗跑（看得到模型被擺出來、轉盤一張一張算）；沒人在前面的排程用 --blender-mode background。

卡住或疊圖沒過時（director.py）：一定會寫一張交接單（<工作資料夾>/交接單.md）。
    --director local    地端的語言模型從固定選單挑一個動作，流程照做
    --director claude   直接叫這台電腦上的 Claude Code 照交接單改程式、重跑
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "ComputeQueue"))

import blender_live  # noqa: E402
import capture_check  # noqa: E402
import colmap_io as C  # noqa: E402
import compare  # noqa: E402
import crop  # noqa: E402
import director  # noqa: E402
import even  # noqa: E402
import gpu_guard  # noqa: E402
import head  # noqa: E402
import locate  # noqa: E402
import few_geo  # noqa: E402
import matte  # noqa: E402
import overlay  # noqa: E402
import parts  # noqa: E402
import planner  # noqa: E402
import report_page  # noqa: E402
import tiles  # noqa: E402
import train  # noqa: E402

RENDER_MIB = 4000                                  # 算圖借多少顯存。估的，還沒在顯卡主機量過
WANT = {"全身": 240, "半身": capture_check.WANT}    # 影片挑幾張畫面。全身要遠景加每一段的近拍，所以多挑
DEFAULT_HEIGHT = {"全身": 1.65, "半身": 0.6}        # 沒填 --height-m 時先用的高度（公尺）
ASPECT = {"全身": 0.75, "半身": 1.5}                # 算圖畫面的寬除以高：全身用直的 3:4，半身用橫的 3:2
# 取景：（名稱, 資料夾, 看向人像高度的幾成, 畫面上下涵蓋高度的幾成）。照「站著、手放下」抓的起始值
SHOTS = {"全身": [("全身", "turn", 0.5, 1.12), ("上半身", "turn_upper", 0.78, 0.5), ("臉", "turn_face", 0.925, 0.2)],
         "半身": [("半身", "turn", 0.5, 1.25), ("臉", "turn_face", 0.68, 0.55)]}
HERO = {"全身": (0.925, 0.22), "半身": (0.68, 0.55)}          # 特寫那一張的取景
PART_FRAME = 1.2                                   # 各段的轉盤：畫面上下涵蓋那一段高度的幾倍
PART_VIEWS = 4                                     # 各段拿幾張近拍來疊圖
MANY = 20                                          # 圖片有這麼多張以上就當成繞著拍的；比這少當成「照片」，要先補角度
GEN_VIEWS = 48                                     # 補角度時請生成工具交幾張
GEN_MIB = 13000, 10000, 8000                       # 補角度借多少顯存，借不到就試下一個。越多越快：放不下的部分留在主記憶體，輪到才搬
GEN_MINUTES = 55                                   # 補角度借一次顯卡最多做幾分鐘（顯卡仲裁器一小時會收回）。做不完就先還，再借一次接著做
GEN_AGAIN = 75                                     # 工具說「時間到了，還沒做完，做到一半的放在 gen/kept」的結束碼
READ_MIB = 6_500                                   # 量五官和分區（read_net.py）借多少顯存。2026-12-26 量的：PyTorch 最多佔 5,676，CUDA 自己另外要 600
MESH_MIB = 9_000                                   # 做網格（mesh.py）借多少顯存
MESH_TURN = 36                                     # 網格人的轉盤一圈幾張：整個人一圈、頭一圈
IMG = tuple(sorted(capture_check.PHOTO))
VIDEO = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm")


class Stop(Exception):
    """這一步沒過，整條流程停在這裡。訊息是要給人看的。"""


def sources(paths: list, want: str = "自動") -> tuple[str, list[Path]]:
    """來源是哪一種。回傳（"影片"、"繞拍" 或 "照片", 檔案清單）。want 是使用者指定的（自動、照片、繞拍）。"""
    ps = [Path(p).resolve() for p in paths]
    gone = [p for p in ps if not p.exists()]
    if gone:
        raise Stop(f"找不到來源：{gone[0].name}")
    if len(ps) == 1 and ps[0].is_file() and ps[0].suffix.lower() in VIDEO:
        if want == "照片":
            raise Stop("影片不能直接當成照片用。要用其中幾格，先存成圖片再給我")
        return "影片", ps
    files = []
    for p in ps:
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMG)
        elif p.suffix.lower() in IMG:
            files.append(p)
        else:
            raise Stop(f"看不懂這個來源：{p.name}。要給影片、圖片，或放圖片的資料夾（影片一次只能給一支）")
    if not files:
        raise Stop("來源裡沒有圖片")
    return ("繞拍" if len(files) >= MANY else "照片") if want == "自動" else want, files


def gather(files: list[Path], dst: Path) -> Path:
    """一張一張給的繞拍照片先收進一個資料夾（檔名照舊，撞名的加編號）。"""
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    for i, f in enumerate(files):
        name = f.name if not (dst / f.name).exists() else f"{f.stem}_{i}{f.suffix}"
        shutil.copyfile(f, dst / name)
    return dst


def generator(a) -> list[str]:
    """補角度的工具怎麼叫。.py 用 Python 跑（要用別的環境的 Python，設 OMNIS_M3D_GENERATOR_PYTHON），其他當成執行檔。"""
    g = a.generator or os.environ.get("OMNIS_M3D_GENERATOR") or locate.tool("generator", a.home)
    if not g:                                       # 沒有另外指定：用自己的 few.py
        mine = locate.few(a.home)
        if mine:
            return mine
        raise Stop("還沒有裝「補角度」的生成工具。只有一張或幾張照片時，要靠它把沒拍到的角度補出來，這一步只能在有顯卡的那台做。"
                   "先跑 python host/install.py fetch --with-few（約 39 GB），或用 --generator 指別的工具給我。要先試流程，可以用 host/toy_generator.py")
    g = Path(g)
    if not g.is_file():
        raise Stop(f"找不到補角度的工具：{g.name}")
    if g.suffix.lower() in (".cmd", ".bat"):
        raise Stop("補角度的工具不能是批次檔（參數經過它會被改掉）。給 .py 或執行檔")
    return [os.environ.get("OMNIS_M3D_GENERATOR_PYTHON") or sys.executable, str(g)] if g.suffix.lower() == ".py" else [str(g)]


def filling(a, w: Path, rep: dict) -> None:
    """照片路：照片沒拍到的角度，請生成工具補出一圈畫面（要顯卡）。繞拍的照片和影片本身就繞了一圈，不用補。"""
    if a.kind != "照片":
        rep["補角度"] = "不用（來源本身就繞了一圈）"
        return
    shots, gen = w / "photos", w / "gen"
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir(parents=True)
    sizes = []
    for i, f in enumerate(a.photos):
        try:
            im, _ = capture_check.open_photo(f)                       # 轉正、換成一般螢幕的顏色
            im.save(shots / f"p{i:02d}.png")                          # 重存一次，不帶拍攝資訊
            sizes.append(list(im.size))
        except OSError as e:
            raise Stop(f"第 {i + 1} 張照片打不開（{f.name}）：{e}") from e
    cmd = generator(a) + ["--photos", str(shots), "--out", str(gen), "--views", str(a.gen_views), "--body", a.body]
    kept, code, seen = gen / "kept", GEN_AGAIN, None
    if a.redo == "補角度" or not kept.is_dir():                         # kept 是上次做到一半的，工具自己會看能不能接；指名從這一步重做就不接
        shutil.rmtree(gen, ignore_errors=True)
    print(f"請生成工具從 {len(sizes)} 張照片補出 {a.gen_views} 張環繞畫面", flush=True)
    while code == GEN_AGAIN:
        with gpu(a, "3D 人像：補角度", a.gen_vram_mib, *(n for n in GEN_MIB if n < a.gen_vram_mib)) if a.gen_vram_mib > 0 else contextlib.nullcontext():
            try:
                with open(w / "gen.log", "ab") as log:
                    code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=a.gen_minutes * 60,          # 紀錄一律用 UTF-8 寫，交接單才讀得懂
                                          env=dict(os.environ, OMNIS_M3D_HOME=str(a.home), OMNIS_M3D_MINUTES=str(a.gen_minutes - 1), OMNIS_GPU_MIB=str(getattr(a, "lent", "")), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")).returncode
            except subprocess.TimeoutExpired:
                raise Stop(f"補角度做了 {a.gen_minutes:.0f} 分鐘還沒做完，先停下來。紀錄在 gen.log") from None
            except OSError as e:
                raise Stop(f"補角度的工具叫不起來：{e}") from e
        if code == GEN_AGAIN:
            now = {(p.name, p.stat().st_mtime_ns) for p in kept.glob("*")}
            if now == seen or not now:
                raise Stop("補角度借了一次顯卡，一張都來不及做完。把每次的時間加長（--gen-minutes），或等顯卡比較空的時候再跑")
            seen = now
            print("補角度做到一半時間到了，先把顯卡還回去，再借一次接著做", flush=True)
    if code:
        raise Stop(f"補角度的工具沒有跑完（結束碼 {code}），紀錄在 gen.log")
    got = sorted((gen / "images").glob("*.png")) if (gen / "images").is_dir() else []
    if C.find_sparse(gen) is None or len(got) < 8:
        raise Stop("補角度的工具跑完了，但沒有交出畫面和相機（要有 images/*.png 至少 8 張，和 sparse/0/）。紀錄在 gen.log")
    shutil.rmtree(kept, ignore_errors=True)
    rep["補角度"] = {"照片": len(sizes), "照片大小": sizes, "補了幾張": len(got), **drawn(w)}


def meshing(a, w: Path, rep: dict) -> None:
    """補好的人做成一張網格（mesh.py）、長出髮絲（hair.py）、放進 Blender 照著照片把顏色修到一樣（blender_person.py）。
    成品是 out/person/person.blend，也是 Claude 雕頭的起點；網頁上多兩圈轉盤。後面的訓練用不到它，做不成就寫明原因，流程照常。"""
    gen, mesh, out, log = w / "gen", w / "gen" / "mesh", w / "out" / "person", w / "mesh.log"
    models, python = locate.tool("read", a.home), locate.torch_python()
    for old in (mesh, out, *(w / "out" / "render" / folder for _, folder in MESH_RINGS)):
        shutil.rmtree(old, ignore_errors=True)
    if a.kind != "照片":
        rep["網格"] = "不用（繞拍還沒有接這一段）"
        return
    if not (gen / "model.pkl").is_file() or not models or not python:
        rep["網格"] = "沒有做（" + ("生成工具沒有留下每張圖的深度" if models and python else "沒有裝看懂人的模型，見 host/install.py --with-few") + "）"
        return
    print("把補好的人做成網格", flush=True)
    try:
        with gpu(a, "3D 人像：做網格", MESH_MIB):
            call([python, "-X", "utf8", HERE / "mesh.py", "--model", gen / "model.pkl", "--read", Path(models).parents[1], "--out", mesh], log)
        call([sys.executable, "-X", "utf8", HERE / "hair.py", "--mesh", mesh / "person.npz", "--out", mesh / "hair.npz"], log)
        rep["網格"] = {"Blender 檔": None}
        if a.blender:
            with on_card(a, "3D 人像：網格放進 Blender", rep) as s:
                blender_live.run_script(a.blender, "blender_person", ["--mesh", mesh, "--out", out, "--turn", MESH_TURN, "--samples", a.samples, "--max-side", a.overlay_side], session=s, log=log)
            rep["網格"] = {"Blender 檔": "person/person.blend", **json.loads((out / "person.json").read_text(encoding="utf-8")), "轉盤": mesh_rings(w)}
    except (Stop, blender_live.LiveError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"網格這次沒有做成：{e}", flush=True)
        rep["網格"] = f"沒有做成：{e}"


MESH_RINGS = ("網格：整個人", "mesh"), ("網格：頭", "mesh_head")      # （名稱, out/render/ 底下的資料夾）。Blender 算在 out/person/ 的同名資料夾


def mesh_rings(w: Path) -> list[dict]:
    """網格人的兩圈轉盤：Blender 算的是透明底，墊上攝影棚的灰色再存成網頁用的。先寫一份 views.json，訓練還在跑的時候網頁就看得到。"""
    from PIL import Image
    views, render = [], w / "out" / "render"
    for name, folder in MESH_RINGS:
        files = sorted((w / "out" / "person" / folder).glob("turn_*.png"))
        if not files:
            continue
        (render / folder).mkdir(parents=True, exist_ok=True)
        for f in files:
            with Image.open(f) as im:
                page = Image.new("RGBA", im.size, (118, 118, 120, 255))
                page.alpha_composite(im.convert("RGBA"))
            page.convert("RGB").save(render / folder / f"{f.stem}.jpg", quality=92)
        shutil.rmtree(files[0].parent, ignore_errors=True)
        small_frames(render / folder)
        views.append({"名稱": name, "資料夾": folder, "張數": len(files), "模型": "網格"})
    if views:
        (render / "views.json").write_text(json.dumps(views, ensure_ascii=False, indent=1), encoding="utf-8")
    return views


def drawn(w: Path) -> dict:
    """生成工具自己交代的：哪些角度沒畫成、為什麼（missed.json）、照片拍得到的地方它偷偷改了多少（beauty.json），
    和兩張並排的圖：照片、去背以後、它畫的樣子（sheet.jpg）；照片、它畫的、差在哪、換回照片以後（beauty.jpg）。沒交代就不寫。

    照片的內容可能在去背的時候被拿掉（手上的東西），或被繪圖模型改掉（血跡、傷口）。流程不檢查也不補救，只把圖放到 out/ 給人自己看。"""
    said, gen, dst = {}, w / "gen", w / "out" / "gen"
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError):
        rows = [{"哪裡": str(r["where"]), "原因": str(r["why"])} for r in json.loads((gen / "missed.json").read_text(encoding="utf-8"))]
        said.update({"沒畫成": rows} if rows else {})
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError):
        rows = [{"哪裡": str(r["where"]), "挪_毫米": [float(v) for v in r["挪_毫米"]], "顏色_階": [float(v) for v in r["顏色_階"]]} for r in json.loads((gen / "beauty.json").read_text(encoding="utf-8"))]
        said.update({"美化量": rows} if rows else {})
    for name, key in (("sheet.jpg", "並排"), ("beauty.jpg", "美化並排")):
        (dst / name).unlink(missing_ok=True)
        if (gen / name).is_file():
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(gen / name, dst / name)
            said[key] = f"gen/{name}"
    return said


def tool_env(exe) -> dict | None:
    """COLMAP 的 Windows 版原本要透過 COLMAP.bat 啟動，它只多設一個 QT_PLUGIN_PATH。
    這裡直接叫 bin/colmap.exe（參數不用再經過批次檔轉一手），所以那個變數由我們設。其他工具回傳 None，照原本的環境跑。"""
    plug = Path(str(exe)).resolve().parent.parent / "plugins"
    if not plug.is_dir():
        return None
    return dict(os.environ, QT_PLUGIN_PATH=os.pathsep.join(v for v in (str(plug), os.environ.get("QT_PLUGIN_PATH", "")) if v))


def call(cmd: list, log: Path) -> None:
    try:
        with open(log, "ab") as f:
            p = subprocess.run([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT, env=tool_env(cmd[0]))
    except OSError as e:
        raise Stop(f"{Path(str(cmd[0])).stem} 叫不起來：{e}") from e
    if p.returncode:
        raise Stop(f"{Path(str(cmd[0])).stem} {cmd[1]} 沒有跑完（結束碼 {p.returncode}），紀錄在 {log.name}")


def _gate(a) -> list[str]:
    return ["--no-gate"] if a.no_gate else []


def _step_of(p: Path) -> int:
    return int(re.sub(r"\D", "", p.name) or 0)


@contextmanager
def gpu(a, job: str, *sizes: int):
    """借顯卡。給好幾個大小的話，輪到了但空的顯存不夠時（別的程式開著）就改借下一個；只給自己會省著用的工作。借到多少記在 a.lent。"""
    for mib, less in zip(sizes, (*sizes[1:], 0)):
        got = False
        try:
            with gpu_guard.borrow(job, mib, a.wait, a.lease_fn, a.no_gate) as lease:
                got, a.lent = True, mib
                yield lease
                return
        except gpu_guard.Busy as e:
            if got or not isinstance(e, gpu_guard.Short) or not less:
                raise Stop(str(e)) from e
            print(f"{e}。改成省著用（{less} MiB），會慢一點", flush=True)


def window(a, rep: dict):
    """算圖用的 Blender。預設開著視窗（看得到）；指定背景模式、或視窗開不起來，就回 None，改用不開視窗的跑法。整次流程共用同一個。"""
    if a.blender_mode == "live" and getattr(a, "live", None) is None and not getattr(a, "live_failed", False):
        was = blender_live.Session(Path(a.home) / "live").alive()
        try:
            a.live, a.live_ours = blender_live.Session.open(a.blender, a.home), not was
        except (blender_live.LiveError, OSError) as e:
            a.live_failed = True
            print(f"Blender 的視窗開不起來（{e}），這次改用不開視窗的方式算", flush=True)
    s = getattr(a, "live", None)
    rep["算圖模式"] = "開著視窗" if s else "不開視窗（視窗開不起來）" if a.blender_mode == "live" else "不開視窗"
    return s


def close_window(a) -> None:
    """流程自己開的視窗，做完就關掉，顯存全部還回去。本來就開著的、或指定 --keep-open 的不關。"""
    s, a.live = getattr(a, "live", None), None
    if s is not None and getattr(a, "live_ours", False) and not a.keep_open:
        with contextlib.suppress(blender_live.LiveError, OSError):
            s.run(blender_live.QUIT, [], timeout=60)


SETTLE_S = 12                                      # 清掉場景以後，最多等這麼多秒讓顯存退回來


def settle(probe=None, sleep=time.sleep, clock=time.monotonic) -> None:
    """等顯存真的退回來：連續三次量到的都差不多才算。驅動程式要過一下才還，沒等就還顯卡，下一個人會因為不夠而借不到。"""
    probe, end, last, calm = probe or train.vram_mib, clock() + SETTLE_S, None, 0
    while clock() < end:
        now = probe()
        if now is None:
            return
        calm = calm + 1 if last is not None and abs(now - last) <= 64 else 0
        if calm >= 3 and clock() > end - SETTLE_S + 2:
            return
        last = now
        sleep(0.5)


@contextmanager
def on_card(a, job: str, rep: dict):
    """借顯卡做一件事，交出算圖用的 Blender。借到了才開視窗（視窗一開就佔顯存）；做完先把裡面的場景清掉、等顯存退回來，再還顯卡。
    一次租約只做一件，才不會超過一小時的上限。"""
    with gpu(a, job, RENDER_MIB):
        s = window(a, rep)
        try:
            yield s
        finally:
            if s is not None and not a.keep_open:
                with contextlib.suppress(blender_live.LiveError, OSError):
                    s.run(blender_live.CLEAR, [], timeout=120)
                settle()


SMALL_WIDTH = 720                                  # 轉盤的小張多寬。手機的螢幕剛好看得清楚，一張幾十 KB


def small_frames(ring: Path) -> bool:
    """幫一圈轉盤圖各做一張小的（放在 s/）。網頁轉的時候用小張，停下來才抓原本那一張。本來就不大的不做，回 False。"""
    from PIL import Image
    shutil.rmtree(ring / "s", ignore_errors=True)
    files = sorted(ring.glob("turn_*.jpg"))
    for f in files:
        with Image.open(f) as im:
            if im.width <= SMALL_WIDTH * 1.25:
                return False
            (ring / "s").mkdir(exist_ok=True)
            im.resize((SMALL_WIDTH, round(im.height * SMALL_WIDTH / im.width)), Image.LANCZOS).save(ring / "s" / f.name, quality=82, optimize=True, progressive=True)
    return bool(files)


def frames(a, w: Path, rep: dict) -> None:
    if a.sparse or a.anchor:                       # 生成的畫面，或相機已經照原本的檔名算好：不挑、不改名，全部照用
        got = sorted(a.src.glob("*.png")) if a.src.is_dir() else []
        if not got:
            raise Stop("用 --sparse 或 --anchor 時，來源要是放 PNG 畫面的資料夾（影片先拆成一張一張的 PNG）")
        shutil.rmtree(w / "frames", ignore_errors=True)
        (w / "frames").mkdir(parents=True)
        for f in got:
            shutil.copyfile(f, w / "frames" / f.name)
        rep["畫面"] = {"留下": len(got), "重拍": [], "注意": ["畫面全部照用，沒有再挑"]}
        (w / "check.json").write_text(json.dumps({"畫面": {"ok": True, "重拍": [], "注意": rep["畫面"]["注意"], "用": [f.name for f in got], "拿掉": []}}, ensure_ascii=False, indent=1), encoding="utf-8")
        return
    code = capture_check.main([str(a.src), "--out", str(w), "--want", str(a.want)])
    found = json.loads((w / "check.json").read_text(encoding="utf-8"))["畫面"]
    rep["畫面"] = {"留下": len(found["用"]), "重拍": found["重拍"], "注意": found["注意"]}
    if code and not a.force:
        raise Stop("拍攝檢查沒過，照上面說的重拍。要硬跑下去加 --force")


NO_LENS = ("PINHOLE", "SIMPLE_PINHOLE")           # 沒有鏡頭變形的相機型號


def _fresh_sparse(w: Path) -> Path:
    """train/sparse/0 重新從校正後的相機檔複製一份。錨點是加在這一份上的，所以重做時不會加兩次。模型檔（.ply）不複製。"""
    src, dst = C.find_sparse(w / "undistorted"), w / "train" / "sparse" / "0"
    shutil.rmtree(w / "train" / "sparse", ignore_errors=True)
    dst.mkdir(parents=True)
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() != ".ply":
            shutil.copyfile(f, dst / f.name)
    return dst


def _given_cameras(a, w: Path) -> None:
    """相機位置已經用別的工具算好：檢查能不能用，擺成跟 COLMAP 校正完一樣的樣子（undistorted/）。"""
    given = Path(a.sparse).resolve()
    src = given if (given / "images.bin").exists() or (given / "images.txt").exists() else C.find_sparse(given)
    if src is None:
        raise Stop("--sparse 指的資料夾裡找不到 images.bin 或 images.txt")
    cams, imgs = C.read_cameras(src), C.read_images(src)
    lens = sorted({cams[i["camera_id"]]["model"] for i in imgs} - set(NO_LENS))
    if lens:
        raise Stop(f"這份相機帶著鏡頭變形（{lens[0]}），不能直接用。不要給 --sparse，讓 COLMAP 自己算並校正")
    missing = [i["name"] for i in imgs if not (w / "frames" / i["name"]).is_file()]
    if missing or not imgs:
        raise Stop(f"相機檔裡的「{missing[0]}」不在畫面裡（共 {len(missing)} 張對不上）。畫面要是 PNG，檔名要跟相機檔裡寫的一樣" if missing else "相機檔裡一張畫面都沒有")
    und = w / "undistorted"
    shutil.rmtree(und, ignore_errors=True)
    (und / "images").mkdir(parents=True)
    (und / "sparse").mkdir()
    for i in imgs:
        shutil.copyfile(w / "frames" / i["name"], und / "images" / i["name"])
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() != ".ply":
            shutil.copyfile(f, und / "sparse" / f.name)


def cameras(a, w: Path, rep: dict) -> None:
    kinds = _given_cameras(a, w) if a.sparse else _colmap(a, w)
    _fresh_sparse(w)
    code = capture_check.main(["--angles", str(w)])
    rep["角度"] = {k: v for k, v in json.loads((w / "check.json").read_text(encoding="utf-8"))["角度"].items() if k != "ok"}
    if kinds and kinds > 1:
        rep["角度"]["鏡頭"] = kinds
    if code and not a.force:
        raise Stop("拍攝角度不夠，照上面說的補拍。要硬跑下去加 --force")
    got = even.even(w)
    (w / "undistorted" / "exposure.json").write_text(json.dumps(got["倍數"], ensure_ascii=False), encoding="utf-8")
    rep["曝光"] = {k: got[k] for k in ("做", "差最多_%", "說明")}
    print(got["說明"] + (f"（原本差最多 {got['差最多_%']}%）" if got["做"] else ""), flush=True)


def _by_lens(w: Path, dst: Path) -> int:
    """手機的 1 倍、2 倍是不同的鏡頭，直拍橫拍畫面大小不同，不能當成同一台相機。有兩種以上時，每一種放一個資料夾（dst/0、dst/1…）。回傳有幾種。"""
    rows, kinds = {r["file"]: r for r in json.loads((w / "check.json").read_text(encoding="utf-8")).get("量測", [])}, {}
    for f in sorted((w / "frames").glob("*.png")):
        r = rows.get(f.name, {})
        kinds.setdefault((str(r.get("size")), str(r.get("lens"))), []).append(f)
    if len(kinds) > 1:
        for k, files in enumerate(sorted(kinds.values(), key=len, reverse=True)):
            (dst / str(k)).mkdir(parents=True)
            for f in files:
                try:
                    os.link(f, dst / str(k) / f.name)                 # 同一個檔案，不佔空間
                except OSError:
                    shutil.copyfile(f, dst / str(k) / f.name)
    return len(kinds)


THREAD_GB, KEEP_GB = 0.55, 3     # COLMAP 抽特徵點時一條執行緒吃多少主記憶體（28 條量到 14.5 GB）；留多少給別的程式


def _threads() -> list[str]:
    """主記憶體不夠每一條執行緒都開時，少開幾條：慢一點，但是不會跟別的程式一起當掉。"""
    spare, cores = locate.spare_memory_gb(), os.cpu_count() or 1
    n = cores if spare is None else max(2, int((spare - KEEP_GB) / THREAD_GB))
    return ["--num_threads", str(n)] if n < cores else []


MIN_SEEN = 30               # 一張照片至少要跟別張共用這麼多個空間點，位置才算數。2026-12-25：擺錯 15 度的兩張只有 3、4 個，擺對的最少 164 個


def _colmap(a, w: Path) -> int:
    """算相機位置、校正鏡頭變形。回傳照片用了幾種鏡頭或拍法。"""
    ws, log, imgs = w / "colmap", w / "colmap.log", w / "frames"
    shutil.rmtree(ws, ignore_errors=True)                          # 上一次的特徵點和結果不能混進來
    ws.mkdir()
    kinds = 1 if a.many_cameras else _by_lens(w, ws / "images")
    if kinds > 1:
        imgs = ws / "images"
        print(f"照片有 {kinds} 種鏡頭或拍法（1 倍、2 倍、直拍、橫拍），分開校正", flush=True)
    call([a.colmap, "automatic_reconstructor", "--workspace_path", ws, "--image_path", imgs, "--data_type", "video" if a.src.is_file() else "individual",
          "--single_camera", "0" if a.many_cameras or kinds > 1 else "1", *(["--single_camera_per_folder", "1"] if kinds > 1 else []), "--quality", "high", "--dense", "0", "--use_gpu", "0", *_threads()], log)
    models = [d for d in sorted((ws / "sparse").glob("*")) if (d / "images.bin").exists() or (d / "images.txt").exists()] if (ws / "sparse").is_dir() else []
    if not models:
        raise Stop("算不出相機位置。通常是畫面糊、移動太快，或背景太單調（整面白牆）")
    best, kept = max(models, key=lambda d: len(C.read_images(d))), ws / "kept"        # 拆成好幾組時，用畫面最多的那一組
    kept.mkdir()
    call([a.colmap, "image_filterer", "--input_path", best, "--output_path", kept, "--min_num_observations", str(MIN_SEEN)], log)
    if kinds > 1:
        C.rename(kept, lambda n: re.split(r"[\\/]", n)[-1])         # 檔名前面的資料夾拿掉，跟 frames/ 一樣
    und = w / "undistorted"
    call([a.colmap, "image_undistorter", "--image_path", w / "frames", "--input_path", kept, "--output_path", und, "--output_type", "COLMAP"], log)
    if C.find_sparse(und) is None or not (und / "images").is_dir():
        raise Stop("校正鏡頭變形之後找不到結果（undistorted/），紀錄在 colmap.log")
    return kinds


def _see_through(f: Path) -> bool:
    """這張圖自己就有透明的地方。"""
    from PIL import Image
    with Image.open(f) as im:
        return im.mode == "RGBA" and im.getchannel("A").getextrema()[0] < 255


def cut_out(a, src: Path, dst: Path, side: int = 0, own: Path | None = None) -> str:
    """src 裡的畫面去背後放到 dst。做好了回空字串；這台做不了就回原因（dst 不會有東西）；做到一半失敗就停下來。side 是最長照多大細看，0 用預設。

    own：補角度的工具交出來的畫面（gen/images）。它自己帶著透明度的那幾張照原樣用：輪廓是從 3D 算的，比再猜一次準，而且只拍到腿的近照也不會認不出人。"""
    ready = [f for f in sorted(src.glob("*.png")) if own is not None and (own / f.name).is_file() and _see_through(f)]
    if ready:
        rest, names = dst.with_name(dst.name + "_rest"), {f.name for f in ready}
        shutil.rmtree(rest, ignore_errors=True)
        rest.mkdir(parents=True)
        for f in src.iterdir():
            if f.name not in names:
                shutil.copyfile(f, rest / f.name)
        try:
            why = cut_out(a, rest, dst, side) if any(rest.iterdir()) else ""
        finally:
            shutil.rmtree(rest, ignore_errors=True)
        if not why:
            dst.mkdir(parents=True, exist_ok=True)
            for f in ready:
                shutil.copyfile(f, dst / f.name)
            print(f"{len(ready)} 張補出來的畫面自己帶著輪廓，不用再去背", flush=True)
        return why
    if not a.matte:
        return "沒有去背模型"
    code = matte.main([str(src), str(dst), "--model", a.matte, "--wait", str(a.wait), *(["--side", str(side)] if side else [])] + _gate(a), lease_fn=a.lease_fn)
    if code == matte.NO_PYTHON:
        a.matte = None                                       # 後面的步驟不用再試一次
        return "這台沒有跑得動去背模型的 Python"
    if code:
        raise Stop("去背沒有跑完")
    return ""


def matting(a, w: Path, rep: dict) -> None:
    src, dst = w / "undistorted" / "images", w / "train" / "images"
    shutil.rmtree(dst, ignore_errors=True)
    why = cut_out(a, src, dst, own=w / "gen" / "images" if a.kind == "照片" else None)
    if why:
        shutil.copytree(src, dst)
        print(f"{why}，跳過去背。訓練出來會帶著房間，靠裁切拿掉")
    rep["去背"] = f"沒有做（{why}）" if why else "做了"


ANCHOR_MIN = 0.6            # 真照片縮小後跟它那一格至少要這麼像（0 到 1），不然就是給錯張或取景不一樣。還沒用真的生成畫面校過


def anchor_table(w: Path) -> dict[str, str | None]:
    """生成工具寫的對照表：照片 → 跟它同一個取景的那一格。寫明是空的，代表那張照片只當參考（姿勢不一樣之類），不要拿去對。"""
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError, AttributeError):
        return {str(r["photo"]): r.get("frame") for r in json.loads((w / "gen" / "anchors.json").read_text(encoding="utf-8"))}
    return {}


def anchor_list(a, w: Path) -> list[tuple[Path, str | None, bool]]:
    """哪些真照片要當錨點：（照片, 指定對哪一格, 一定要對上）。
    --anchor 給的一定要對上。照片路的照片照生成工具寫的對照表（gen/anchors.json）；表上沒有的自己找最像的那一格，找不到就不用它；表上寫明只當參考的不找。"""
    todo = [(Path(p), a.anchor_frame if i == 0 else None, True) for i, p in enumerate(a.anchor or [])]
    if a.kind == "照片":
        table = anchor_table(w)
        todo += [(f, table.get(f.name), False) for f in sorted((w / "photos").glob("*.png")) if table.get(f.name, "?")]
    return todo


def anchoring(a, w: Path, rep: dict) -> None:
    """真照片當成最清楚、份量最重的畫面放進訓練資料，生成的畫面只負責補沒拍到的地方。

    做法是把每張照片複製成好幾份，都掛在跟它同一個取景的那一格的相機位置上（相機的解析度照比例放大）。訓練工具每一步隨機抽一張來學，
    份數越多抽到的機會越大。訓練工具每 8 張會留 1 張不學、只拿來比分，所以預設放 8 份：7 份拿去學，1 份留下來量「跟真照片像不像」。
    第一張照片的複本叫 anchor_0.png 起，第二張叫 anchor1_0.png 起，以此類推。
    """
    from PIL import Image
    imgs = w / "train" / "images"
    for f in imgs.glob("anchor*.png"):
        if C.is_anchor(f.name):
            f.unlink()
    sp = _fresh_sparse(w)
    shutil.rmtree(w / "anchor", ignore_errors=True)
    rep.pop("錨點", None)
    todo = anchor_list(a, w)
    if not todo:
        print("沒有真照片要當錨點，跳過")
        return
    views, cams = C.read_images(sp), C.read_cameras(sp)
    (w / "anchor" / "src").mkdir(parents=True)
    placed, unused = [], sum(not f for f in anchor_table(w).values()) if a.kind == "照片" else 0
    for photo, frame, must in todo:
        if not photo.is_file():
            raise Stop(f"找不到真照片：{photo.name}")
        one = w / "anchor" / "src" / ("anchor.png" if not placed else f"anchor{len(placed)}.png")
        im, _ = capture_check.open_photo(photo)                           # 轉正、換成一般螢幕的顏色
        im.save(one)                                                      # 重存一次，不帶拍攝資訊
        size = im.size
        full = compare._rgb(one)

        def alike(v, full=full, size=size) -> float:
            """真照片縮到這一格的大小後有多像。長寬比不一樣、或那台相機帶著鏡頭變形就不算。"""
            c = cams[v["camera_id"]]
            if c["model"] not in NO_LENS or abs(size[0] / size[1] - c["w"] / c["h"]) > 0.02 * c["w"] / c["h"]:
                return -2.0
            return compare.alike(full.resize((c["w"], c["h"]), Image.LANCZOS), compare._rgb(w / "undistorted" / "images" / v["name"]))

        if frame:
            first = next((v for v in views if v["name"] == frame), None)
            if first is None:
                raise Stop(f"相機檔裡沒有「{frame}」這一格")
            same = alike(first)
        else:                                                             # 不指定就找最像的那一格
            same, first = max(((alike(v), v) for v in views), key=lambda r: r[0])
        cam, why = cams[first["camera_id"]], ""
        if same < -1:
            why = f"真照片是 {size[0]}×{size[1]}，畫面是 {cam['w']}×{cam['h']}，長寬比不一樣（或相機帶著鏡頭變形）。要給「餵給生成模型的那一張」的原圖，同樣的裁切"
        elif same < ANCHOR_MIN and not a.force:
            why = (f"真照片跟每一格都對不起來（最像的是「{first['name']}」，相似度只有 {same}，要 {ANCHOR_MIN} 以上）。"
                   "確認沒給錯張、裁切和背景都跟餵給生成模型的那張一樣。要硬跑下去加 --force")
        if why and must:
            raise Stop(why)
        if why:
            one.unlink()
            unused += 1
            print("有一張照片沒有用上：" + why, flush=True)
            continue
        placed.append((one, size, first, cam, same))
    if not placed:
        raise Stop("沒有任何一張照片對得上補出來的畫面。補角度的工具要在 anchors.json 寫清楚哪一格跟照片是同一個取景")
    ready = w / "anchor" / "src"
    if not cut_out(a, ready, w / "anchor" / "cut"):
        ready = clean_edges(w / "anchor" / "cut", w / "anchor" / "clean")
    rows = []
    for k, (one, size, first, cam, same) in enumerate(placed):
        names = [("anchor_" if k == 0 else f"anchor{k}_") + f"{i}.png" for i in range(max(0, a.anchor_weight) + 1)]
        for n in names:
            shutil.copyfile(ready / one.name, imgs / n)
        sx, sy = size[0] / cam["w"], size[1] / cam["h"]
        C.add_views(sp, {"w": size[0], "h": size[1], "fx": cam["fx"] * sx, "fy": cam["fy"] * sy, "cx": cam["cx"] * sx, "cy": cam["cy"] * sy},
                    [(n, first["q"], first["t"]) for n in names])
        rows.append({"真照片": list(size), "對上的畫面": first["name"], "跟那一格的相似度": same, "放了幾份": len(names)})
    rep["錨點"] = {**rows[0], "照片": len(rows), "沒用上": unused, "每張": rows}


def clean_edges(src: Path, dst: Path) -> Path:
    """去背後的真照片，邊緣那一圈還沾著背景的顏色（草地的綠、牆上的影子），份量又最重，模型的邊緣就會多一條黑邊。換成裡面一點的顏色，透明度不動。
    回傳要拿去訓練的資料夾。驗收還是跟沒改過的（src）比。"""
    import numpy as np
    from PIL import Image
    dst.mkdir(parents=True)
    for f in src.glob("*.png"):
        with Image.open(f) as im:
            a = np.asarray(im.convert("RGBA")).copy()
        rows, cols = (np.flatnonzero((a[..., 3] > 4).any(k)) for k in (1, 0))
        if len(rows) and im.mode == "RGBA":
            at = np.s_[max(0, rows[0] - 8):rows[-1] + 9, max(0, cols[0] - 8):cols[-1] + 9]
            part = a[at].astype(np.float32) / 255
            a[at][..., :3] = np.clip(few_geo.tidy(part[..., :3], part[..., 3]) * 255 + .5, 0, 255)
        Image.fromarray(a if im.mode == "RGBA" else a[..., :3]).save(dst / f.name, compress_level=1)
    return dst


LADDER = [(3840, 2_000_000), (2880, 2_000_000), (2160, 2_000_000), (1920, 2_000_000), (1440, 2_000_000), (1080, 1_000_000)]   # （訓練解析度, 點數上限）。再多的話，點多的那幾塊會算成全黑（2026-12-25 實測 400 萬）


def rungs(frames: Path, top: int = 0) -> list[tuple[int, int]]:
    """這批畫面可以試哪幾級，從最高排到最低。畫面本身多大，最高就到多大；top 是使用者指定的上限。"""
    from PIL import Image
    side = 0
    for f in frames.glob("*.png"):                 # 只讀檔頭，很快。看最大的那一張：真照片（錨點）通常比生成的畫面大很多
        with Image.open(f) as im:
            side = max(side, *im.size)
    side = side or 1920
    cap = min(side, top) if top else side
    fit = [(r, n) for r, n in LADDER if r <= cap]
    if cap not in [r for r, _ in fit] and cap > LADDER[-1][0]:          # 畫面大小不在表上：最高那一級就用畫面原本的大小
        fit.insert(0, (cap, next(n for r, n in LADDER if r <= cap)))
    return fit or [LADDER[-1]]


LOWER = {6: "顯存快滿了", 7: "跑到一半當掉", 8: "別的程式佔著顯存", 9: "點太多，有些畫面算成全黑"}          # 訓練外殼的這幾種結束碼（9 是 _black 看到的）：降一級再試


def _train_once(a, w: Path, res: int, splats: int, start: int, steps: int) -> tuple[int, float, int | None]:
    """用一組設定訓練到完，租約到了就接著跑。沒跑完也先從存到的地方接，沒有進展才算這一級跑不動：
    中途當掉多半是別的程式把記憶體用光；顯存快滿是點長太多，接著跑時不再長新的點。
    回傳（結束碼, 花了幾秒, 顯存最高）。"""
    seconds, peak = 0.0, None
    for _ in range(12):
        code = train.main([str(w), "--data", "tiles", "--brush", a.brush, "--steps", str(steps), "--start", str(start), "--max-resolution", str(res),
                           "--max-splats", str(splats), "--wait", str(a.wait), "--dense"] + _gate(a), lease_fn=a.lease_fn)
        if code in (2, 3, 4, 8) or not (w / "out" / "stats.json").exists():       # 還沒開始就被擋下來，沒有統計可以讀
            return code, seconds, peak
        s = json.loads((w / "out" / "stats.json").read_text(encoding="utf-8"))
        seconds += s["seconds"]
        if s["vram_peak_mib"] is not None:
            peak = max(peak or 0, s["vram_peak_mib"])
        if code in (6, 7) and s["last_export"] > start:
            print(f"{LOWER[code]}，從第 {s['last_export']} 步接著跑" + ("，不再長新的點" if code == 6 else ""), flush=True)
            splats = min(splats, crop.count(w / "out" / f"export_{s['last_export']}.ply")) if code == 6 else splats
        elif code != 5:
            return code, seconds, peak
        start = s["last_export"]
    return 5, seconds, peak


def _clear(out: Path) -> None:
    """清掉上一次的訓練成品，免得後面拿到舊的。"""
    for p in out.glob("export_*.ply"):
        p.unlink()
    for d in out.glob("eval_*"):
        shutil.rmtree(d, ignore_errors=True)
    (out / "stats.json").unlink(missing_ok=True)


FEWEST, EACH, MOST = 30_000, 45, 60_000          # 訓練幾步：最少、每一小塊平均幾步、最多。2026-12-25：223 塊練 10,000 步，沒看過的角度就有 37.6 dB；2026-12-26 負責人定品質優先，最少改成 30,000


def enough(pieces: int) -> int:
    """切成這麼多小塊時要練幾步。每一步只看一塊，所以照片多、畫面大（塊多）時步數要跟著多，每一塊才看得到差不多的次數。"""
    return min(MOST, max(FEWEST, math.ceil(EACH * pieces / 1000) * 1000))


def _black(w: Path) -> int:
    """訓練工具自己留的驗收圖裡，有幾塊算成全黑。它算不出來的時候不會說，照樣當成跑完了。"""
    evals = sorted((w / "out").glob("eval_*"), key=_step_of)
    return sum(compare.black(w / "tiles" / "images" / f.name, f) for f in evals[-1].glob("*.png")) if evals else 0


def _tidy(w: Path) -> None:
    """練完就用不到的大檔拿掉：中間的存檔和起點（只有接著跑才用得到，一份好幾百 MB）、拿去學的小塊。留下最後一份模型，和比分要用的那幾塊。"""
    for p in sorted((w / "out").glob("export_*.ply"), key=_step_of)[:-1]:
        p.unlink()
    (w / "tiles" / "init.ply").unlink(missing_ok=True)
    evals = sorted((w / "out").glob("eval_*"), key=_step_of)
    kept = {f.name for f in evals[-1].glob("*.png")} if evals else set()
    for f in (w / "tiles" / "images").glob("*.png"):
        if f.name not in kept:
            f.unlink()


def _train(a, w: Path, asked: int, least: int = 0) -> dict:
    """畫面切成小塊（tiles.py），從這批畫面能用的最高畫質開始訓練。顯存快滿、中途當掉、有畫面算成全黑、或別的程式佔著顯存借不到，
    就降一級從頭來，直到這台機器裝得下。asked 是使用者指定的步數，0 是照小塊的數量自己決定。least：點數上限至少給到多少（頭用）。回傳要記下來的數字。"""
    out = w / "out"
    out.mkdir(exist_ok=True)
    plan = [(r, max(n, least)) for r, n in rungs(w / "train" / "images", a.max_resolution)]
    if a.max_splats:
        plan = [(r, min(n, a.max_splats)) for r, n in plan]
    note = out / "rung.json"
    at, start, tried = 0, 0, []
    if note.exists() and (out / "stats.json").exists():       # 上次停在某一級的中間（租約到了）：同一級接著跑
        saved, s = json.loads(note.read_text(encoding="utf-8")), json.loads((out / "stats.json").read_text(encoding="utf-8"))
        if saved["rung"] in [list(p) for p in plan] and s.get("stopped") and s.get("stopped") != train.FULL and (out / f"export_{s.get('last_export')}.ply").exists():
            at, start, tried = [list(p) for p in plan].index(saved["rung"]), s["last_export"], saved.get("tried", [])
    while at < len(plan):
        res, splats = plan[at]
        if not start:
            _clear(out)
        cut = (tiles.read(w / "tiles") if start else {}) or tiles.write(w / "train", w / "tiles", res)
        if not cut:
            raise Stop("去背之後每一張畫面都是空的，沒有東西可以訓練。先看去背的結果對不對")
        steps = asked or enough(len(cut))
        note.write_text(json.dumps({"rung": [res, splats], "步數": steps, "tried": tried}, ensure_ascii=False), encoding="utf-8")
        print(f"訓練解析度 {res}、點數上限 {splats // 10000} 萬，畫面切成 {len(cut)} 塊，練 {steps:,} 步", flush=True)
        code, seconds, peak = _train_once(a, w, res, splats, start, steps)
        code = 9 if code == 0 and _black(w) else code
        if code == 0:
            _tidy(w)
            return {"步數": steps, "解析度": res, "點數上限": splats, "小塊": len(cut), "分鐘": round(seconds / 60, 1), "顯存最高_MiB": peak, "降級": tried}
        if code == 8 and (start or seconds):                  # 這一級已經練了一段：停下來等，不要把練好的丟掉
            raise Stop("訓練到一半，別的程式佔著顯存，接不下去。關掉它（例如開著的 Blender 視窗）再跑同一行，會從存到的地方接著練")
        if code in LOWER and at + 1 < len(plan):
            tried.append({"解析度": res, "點數上限": splats, "原因": LOWER[code], "顯存最高_MiB": peak})
            print("別的程式佔著顯存，先降一級。要最高畫質：關掉佔著顯存的程式（例如開著的 Blender 視窗），再用 --redo 訓練 重跑" if code == 8
                  else "這台裝不下這一級，降一級從頭跑", flush=True)
            at, start = at + 1, 0
            continue
        raise Stop({5: "接著跑了 12 次還沒訓練完，步數可能設太多", 6: "降到最低一級顯存還是不夠", 7: "降到最低一級還是當掉，紀錄在 out/train.log", 9: "降到最低一級，還是有畫面算成全黑",
                    8: "別的程式佔著顯存，連最低一級都借不到。關掉它（例如開著的 Blender 視窗）再跑同一行"}.get(code, "訓練沒有跑完" + ("" if code in (2, 3, 4) else "，紀錄在 out/train.log")))
    raise Stop("沒有可以試的訓練設定")


def training(a, w: Path, rep: dict) -> None:
    rep["訓練"] = _train(a, w, a.steps)


def cropping(a, w: Path, rep: dict) -> None:
    (w / "out" / "body.ply").unlink(missing_ok=True)               # 上次接頭之前的身體，換成這次新裁的
    info = crop.crop(w)
    rep["裁切"] = {"全部": info["全部"], "留下": info["留下"], "判斷依據": info.get("判斷依據")}


def _parts(w: Path) -> list[dict]:
    """做好的各段細節模型：代號、名稱、檔案、擺正後的大小。"""
    out = []
    for f in sorted((w / "out" / "parts").glob("p*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if f.with_suffix(".ply").is_file():
            out.append({"代號": f.stem, "名稱": d["名稱"], "ply": f.with_suffix(".ply"), "size": d["size"]})
    return out


def _fine_cut(a, pw: Path, side: int) -> None:
    """頭的那一塊照原本的解析度再去背一次。整張畫面去背時人被縮小過，髮絲只有大概；背景留在裡面，訓練工具會拿一大半的點去填背景。
    做不成就留著整張畫面去背的那一份。"""
    if not a.matte:
        return
    imgs, cut = pw / "train" / "images", pw / "cut"
    try:
        why = cut_out(a, imgs, cut, side, pw.parents[1] / "gen" / "images" if a.kind == "照片" else None)
    except Stop as e:
        why = str(e)
    if why:
        shutil.rmtree(cut, ignore_errors=True)
        print(f"{why}，頭先用整張畫面去背的結果", flush=True)
        return
    shutil.rmtree(imgs)
    os.replace(cut, imgs)


PART_STEPS = 30_000          # 指定了整個人練幾步時，頭和各段最多跟到這麼多步。沒指定就照各自的小塊數量（enough）
HEAD_SPLATS = 2_000_000      # 頭的模型至少可以長到這麼多點（2026-12-26 品質優先；原本照解析度只給 100 萬）


def heading(a, w: Path) -> dict:
    """臉要最細：頭另外訓練一個模型（每張畫面只裁頭那一塊，照原本的解析度），再接回身體，成品還是一個完整的人。

    做不成（沒拍到臉、畫面太少、訓練沒跑完）就照舊用整個人的那個模型，說明原因，不停下來。
    原本的身體留在 out/body.ply，重做時從它重新接。
    """
    out, pw = w / "out", w / "parts" / "head"
    subject, body = out / "subject.ply", out / "body.ply"
    if body.exists():
        shutil.copyfile(body, subject)
    row = {"近拍": 0, "做": False, "說明": ""}
    tall = json.loads((out / "subject.json").read_text(encoding="utf-8"))["size"][2]
    where = head.find(w, tall / a.height)
    if where is None:
        return {**row, "說明": "找不到臉"}
    steps, raw = a.part_steps or min(a.steps, PART_STEPS), head.originals(w, a.src)
    mark, note = {"頭": where, "步數": steps, "點長得快": True, "原檔": len(raw), "點數至少": HEAD_SPLATS}, pw / "done.json"
    if not (note.exists() and json.loads(note.read_text(encoding="utf-8")).get("設定") == mark):
        if not (pw / "out" / "rung.json").exists():               # 不是接著上次沒訓練完的，就重新準備資料
            shutil.rmtree(pw, ignore_errors=True)
            n = head.write(w / "train" / "sparse" / "0", w / "train" / "images", pw / "train", where, raw)
            if n < head.MIN_VIEWS:
                return {**row, "近拍": n, "說明": f"拍到整個頭的畫面只有 {n} 張，至少要 {head.MIN_VIEWS} 張"}
            _fine_cut(a, pw, head.TOP if raw else 0)
        row["近拍"] = len(list((pw / "train" / "images").glob("*.png")))
        print(f"分段：頭（{row['近拍']} 張畫面，只裁頭那一塊）", flush=True)
        try:
            got = _train(a, pw, steps, HEAD_SPLATS)
            crop.crop(pw, ball=(where["中心"], where["半徑"]))
        except (Stop, SystemExit) as e:
            return {**row, "說明": f"頭沒有訓練完，這次先用整個人的模型：{e}"}
        note.write_text(json.dumps({"設定": mark, "訓練": got}, ensure_ascii=False), encoding="utf-8")
    used, got = [f.name for f in (pw / "train" / "images").glob("*.png")], json.loads(note.read_text(encoding="utf-8"))["訓練"]
    row["近拍"], big = len(used), sum(n in raw for n in used)
    shutil.copyfile(subject, body)
    joined = head.join(body, pw / "out" / "subject.ply", where, subject)
    return {**row, "做": True, "說明": "另外訓練一個，接回身體" + (f"。照片比較大，{big} 張直接從原檔裁" if big else ""), "訓練": got, "接回去": joined}


def detailing(a, w: Path, rep: dict) -> None:
    """每一處都要細，一個模型裝不下：頭另外訓練再接回去（heading）；全身的其他段，有「靠近繞著那一段拍」的畫面時也各訓練一個細的。

    每一段用自己的近拍訓練、照「落在人身上」裁一次、再只留那一段高度裡的點。座標跟全身那個模型是同一套，擺正的方向也用同一個。
    照片路線只做頭：補出來的近照和整圈畫面是同一張皮算的，整個人的模型都學過了，再各練一段只是多花時間。
    """
    only_head = a.body != "全身" or a.kind == "照片"
    if only_head or a.no_parts:
        shutil.rmtree(w / "out" / "parts", ignore_errors=True)
        (w / "parts.json").unlink(missing_ok=True)
    if a.no_parts:
        if (w / "out" / "body.ply").exists():
            os.replace(w / "out" / "body.ply", w / "out" / "subject.ply")
        (w / "head.json").unlink(missing_ok=True)
        rep["分段"] = "沒有做（指定不做）"
        return
    top = heading(a, w)
    if only_head:
        rep["分段"] = {"頭": top}
        return
    import numpy as np
    plan = parts.plan(w)
    rep["分段"] = {n: {"近拍": s["張數"], "做": s["做"], "說明": s["原因"]} for n, s in plan["分段"].items()}
    if top["做"]:                                  # 頭已經接回去了，不用再另外交一個
        rep["分段"]["頭"] = top
    todo = [(i, n, lo, hi) for i, (n, lo, hi) in enumerate(parts.BANDS) if plan["分段"][n]["做"] and not (n == "頭" and top["做"])]
    dst = w / "out" / "parts"
    dst.mkdir(parents=True, exist_ok=True)
    for f in dst.iterdir():                        # 這次不做的段，上次留下的成品拿掉
        if f.stem not in {f"p{i}" for i, *_ in todo}:
            f.unlink()
    if not todo:
        print("每一段的近拍都不夠，只有全身那一個模型。要全身都細緻，每一段都要靠近繞一圈拍", flush=True)
        return
    whole = json.loads((w / "out" / "subject.json").read_text(encoding="utf-8"))
    R = np.array(whole["rotation"], np.float32)
    steps = a.part_steps or min(a.steps, PART_STEPS)
    for i, name, lo, hi in todo:
        pw, names = w / "parts" / f"p{i}", plan["分段"][name]["畫面"]
        mark = {"畫面": sorted(names), "步數": steps, "點長得快": True}
        if (pw / "done.json").exists() and json.loads((pw / "done.json").read_text(encoding="utf-8")).get("設定") == mark and (dst / f"p{i}.ply").exists():
            rep["分段"][name]["訓練"] = json.loads((pw / "done.json").read_text(encoding="utf-8"))["訓練"]
            print(f"✓ 分段：{name}（做過了）")
            continue
        print(f"分段：{name}（{len(names)} 張近拍）", flush=True)
        if not (pw / "out" / "rung.json").exists():           # 不是接著上次沒訓練完的，就重新準備資料
            shutil.rmtree(pw, ignore_errors=True)
            try:
                parts.write_part(w / "train" / "sparse" / "0", w / "train" / "images", pw / "train", names)
            except (ValueError, OSError) as e:
                raise Stop(f"「{name}」這一段的訓練資料準備不起來：{e}") from e
        got = _train(a, pw, steps)
        crop.crop(pw)
        lines, pts = crop.read_ply(pw / "out" / "subject.ply")
        xyz = np.stack([pts["x"], pts["y"], pts["z"]], 1).astype(np.float32)
        keep = parts.slab(xyz, plan["軸"], lo, hi)
        if keep.sum() < 10:
            raise Stop(f"「{name}」這一段裁完沒有東西留下。看 parts.json 的分段位置對不對")
        crop.write_ply(dst / f"p{i}.ply", lines, pts[keep])
        stood = xyz[keep] @ R.T
        size = np.percentile(stood, 99.5, axis=0) - np.percentile(stood, 0.5, axis=0)
        (dst / f"p{i}.json").write_text(json.dumps({"名稱": name, "rotation": whole["rotation"], "size": [round(float(v), 5) for v in size], "留下": int(keep.sum())},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
        (pw / "done.json").write_text(json.dumps({"設定": mark, "訓練": got}, ensure_ascii=False), encoding="utf-8")
        rep["分段"][name]["訓練"] = got


def comparing(a, w: Path, rep: dict) -> None:
    evals = sorted((w / "out").glob("eval_*"), key=_step_of)
    if not evals:
        rep["比分"] = None
        print("訓練工具沒有留下驗收用的畫面，跳過")
        return
    of = tiles.read(w / "tiles")                   # 每一塊是哪張照片的。以前沒有切小塊時做的，檔名就是照片
    r = compare.compare(w / ("tiles" if of else "train") / "images", evals[-1], w / "out" / "compare")
    rep["比分"] = {"張數": r["count"], "平均_dB": r["mean"], "最差_dB": r["worst"]["psnr"] if r["worst"] else None}
    photo = lambda name: of[name + ".png"]["畫面"] if of else name                     # noqa: E731
    front = [p for p in r["pairs"] if C.is_anchor(photo(p["name"]))]
    if front:                                      # 留下來沒拿去學的那一份真照片：模型從那個角度算出來，跟真照片有多像。好幾塊就報最差的
        rep["比分"]["真照片那一面_dB"] = min(p["psnr"] for p in front)
    if isinstance(rep.get("錨點"), dict):
        first = lambda name: name.startswith("anchor_")                                  # noqa: E731
        n, kept, pieces = rep["錨點"]["放了幾份"], sum(first(photo(p["name"])) for p in front), sum(first(t["畫面"]) for t in of.values())
        rep["錨點"]["拿去學的份數"] = n - (round(n * kept / pieces) if pieces else kept)


def _scale(a, w: Path) -> tuple[float, list[float]]:
    """重建的單位換成公尺：照填的身高（或拍到的範圍高度）。回傳（一個單位幾公尺, 人像的寬深高）。"""
    info = json.loads((w / "out" / "subject.json").read_text(encoding="utf-8"))
    k = a.height / info["size"][2]
    return k, [round(v * k, 4) for v in info["size"]]


FACE_FRAME, FACE_ASPECT, FACE_WIDTH, FACE_CLOSE = 2.0, 0.8, 1600, 2400          # 臉的取景：上下涵蓋臉方框的幾倍；畫面的寬除以高；轉盤每張至少這麼寬、特寫至少這麼寬（像素）


def face_view(w: Path) -> tuple | None:
    """臉的取景照頭真正在的地方算：（看向人像高度的幾成, 上下涵蓋幾成, 往右、往後偏多少），都用人像高度的幾成表示。沒有 head.json 就回 None。"""
    import numpy as np
    if not (w / "head.json").exists():
        return None
    where, info = json.loads((w / "head.json").read_text(encoding="utf-8")), json.loads((w / "out" / "subject.json").read_text(encoding="utf-8"))
    _, pts = crop.read_ply(w / "out" / "subject.ply")
    (lo, hi), c = crop.extent(np.stack([pts["x"], pts["y"], pts["z"]], 1), info["rotation"]), np.array(info["rotation"], float) @ np.array(where["中心"], float)
    tall = hi[2] - lo[2]
    return tuple(round(float(v), 4) for v in ((c[2] - lo[2]) / tall, FACE_FRAME * where["方框"] / tall, (c[0] - (lo[0] + hi[0]) / 2) / tall, (c[1] - (lo[1] + hi[1]) / 2) / tall))


LIVE = HERE / "live.py"


@contextmanager
def live_files(a, w: Path, rep: dict):
    """算圖的時候顯卡在忙、處理器閒著，同時把網頁即時看的小檔做好（只用處理器，約 40 秒）。做不成只記下原因，其他成果照樣算數。"""
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(LIVE), str(w), "--height", str(a.height)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    try:
        yield
        said = ([t for t in p.communicate(timeout=900)[0].splitlines() if t.strip()] or ["沒有說原因"])[-1]
    except subprocess.TimeoutExpired:
        said = "超過 15 分鐘"
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()
        p.stdout.close()
    rep["即時"] = json.loads(said) if p.returncode == 0 else f"沒有做成：{said.strip()}"
    if p.returncode:
        print(f"即時看的小檔沒有做成：{said.strip()}", flush=True)


def rendering(a, w: Path, rep: dict) -> None:
    with live_files(a, w, rep):
        pictures(a, w, rep)


def pictures(a, w: Path, rep: dict) -> None:
    if not a.blender:
        rep["算圖"] = "沒有做（沒有 Blender）"
        print("沒有 Blender，跳過")
        return
    k, size = _scale(a, w)
    subject, out = str(w / "out" / "subject.ply"), w / "out" / "render"
    kw, still = {"engine": ENGINES[a.engine], "samples": a.samples}, {"engine": ENGINES[a.engine], "samples": a.fine_samples}
    views, face = list((rep.get("網格") or {}).get("轉盤") or []) if isinstance(rep.get("網格"), dict) else [], face_view(w)
    with on_card(a, "3D 人像算圖：特寫", rep) as s:
        planner.build(planner.studio(size, "close", view=face or HERO[a.body]), out / "close", a.blender, subject=subject, render=True, width=max(a.width, FACE_CLOSE) if face else a.width,
                      aspect=FACE_ASPECT if face else ASPECT[a.body], session=s, **still)
    for name, folder, *view in SHOTS[a.body]:
        near = face if name == "臉" else None
        with on_card(a, f"3D 人像算圖：{name}", rep) as s:
            planner.build(planner.studio(size, "medium", view=near or view), out / folder, a.blender, subject=subject, turntable=a.turntable,
                          turn_width=max(a.turn_width, FACE_WIDTH) if near else a.turn_width, aspect=FACE_ASPECT if near else ASPECT[a.body], session=s, save_blend=False, **kw)     # 場景檔只在特寫那一次存一份
        small_frames(out / folder)
        views.append({"名稱": name, "資料夾": folder, "張數": a.turntable, "模型": "整個人"})
    for p in _parts(w):
        psize = [round(v * k, 4) for v in p["size"]]
        wide = math.hypot(psize[0], psize[1])                         # 轉一圈時最寬會到這麼寬
        aspect = min(1.78, max(0.75, wide / (PART_FRAME * psize[2])))
        frame = max(PART_FRAME, wide / (aspect * psize[2]))
        with on_card(a, f"3D 人像算圖：{p['名稱']}", rep) as s:
            planner.build(planner.studio(psize, "medium", view=(0.5, frame)), out / f"part_{p['代號']}", a.blender, subject=str(p["ply"]), turntable=a.turntable,
                          turn_width=a.turn_width, aspect=round(aspect, 3), session=s, save_blend=False, **kw)
        small_frames(out / f"part_{p['代號']}")
        views.append({"名稱": p["名稱"] + "（細節）", "資料夾": f"part_{p['代號']}", "張數": a.turntable, "模型": "這一段的細節模型"})
    out.mkdir(parents=True, exist_ok=True)
    (out / "views.json").write_text(json.dumps(views, ensure_ascii=False, indent=1), encoding="utf-8")
    rep["算圖"] = {"特寫": "out/render/close/render.png", "轉盤": [v["名稱"] for v in views], "每圈張數": a.turntable, "算法": a.engine}


def _spread(views: list[dict], n: int) -> list[str]:
    """繞一圈平均挑 n 張。"""
    if len(views) <= n or len(views) < 3:
        return [v["name"] for v in views[:n]]
    import numpy as np
    order = np.argsort(C.orbit(views)["az"])
    return [views[int(order[int(i)])]["name"] for i in np.linspace(0, len(order), n, endpoint=False)]


def reading(a, out: Path, to: Path, sets: list[str]) -> dict:
    """照片和算圖各看一次（read_net.py）：五官、耳朵、手指的點差幾公釐，臉、頭髮、手、衣服各自的顏色和細節差多少。回傳 {哪一組: 給 overlay.run() 的 extra}。
    沒裝這一包模型、或沒有看成，就用 MediaPipe 的；也沒裝就不量，流程照常。"""
    models, python = locate.tool("read", a.home), locate.torch_python()
    if models and python and sets:
        jobs = [{"圖": str(f), "存": str(to / sid / side / f"{f.stem}.npz"), "要": ["分區", "點"]} for sid in sets for side in ("photo", "render") for f in sorted((out / sid / side).glob("*.png"))]
        to.mkdir(parents=True)
        (to / "jobs.json").write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
        print(f"量五官、手指和分區（{len(jobs)} 張）", flush=True)
        try:
            with gpu(a, "3D 人像：量五官和分區", READ_MIB):
                call([python, "-X", "utf8", HERE / "read_net.py", to / "jobs.json", "--models", Path(models).parents[1]], to / "read.log")
            import read_net
            return {sid: read_net.overlay_extra(to / sid) for sid in sets}
        except Stop as e:
            print(f"五官和分區這次沒有量到：{e}", flush=True)
    try:
        import face_points
        return dict.fromkeys(sets, face_points.overlay_extra(a.home))
    except ImportError:
        return {}


def overlaying(a, w: Path, rep: dict) -> None:
    """疊圖驗收：從「拍照時的那幾台相機」把模型再算一次，跟原照片疊在一起量位移、外框、顏色、細節。"""
    out = w / "out" / "overlay"
    shutil.rmtree(out, ignore_errors=True)
    if not a.blender:
        rep["疊圖"] = "沒有做（沒有 Blender）"
        print("沒有 Blender，跳過")
        return
    sp = w / "train" / "sparse" / "0"
    every = C.read_images(sp)
    real = [v for v in every if not C.is_anchor(v["name"])]
    photos = sorted(v["name"] for v in every if C.is_anchor(v["name"]) and v["name"].endswith("_0.png"))      # 每張真照片拿一份
    if a.kind == "照片" and not photos:
        raise Stop("照片路沒有任何一張真照片當錨點，沒有東西可以拿來驗收")
    plan = json.loads((w / "parts.json").read_text(encoding="utf-8")) if (w / "parts.json").exists() else None
    if a.kind == "照片" and photos:                 # 照片路：只有真照片是真的，補出來的畫面不拿來當標準
        names = photos
    else:
        far = [v for v in real if plan and v["name"] in set(plan["全身"])] or real
        names = _spread(far, a.views) + photos
    sets = [("whole", "整個人", w / "out" / "subject.ply", names)]
    for p in _parts(w):
        close = set(plan["分段"][p["名稱"]]["畫面"]) if plan else set()
        sets.append((p["代號"], p["名稱"] + "（細節）", p["ply"], _spread([v for v in real if v["name"] in close], PART_VIEWS)))
    shutil.rmtree(w / "read", ignore_errors=True)
    rows, sets = [], [s for s in sets if s[3]]
    for sid, label, ply, picked in sets:
        d = out / sid
        (d / "photo").mkdir(parents=True)
        for n in picked:
            true = w / "anchor" / "cut" / n.replace("_0.png", ".png")                                # 真照片跟原本的比，不跟清過邊緣的那一份比
            shutil.copyfile(true if C.is_anchor(n) and true.is_file() else w / "train" / "images" / n, d / "photo" / Path(n).name)
        argv = ["--subject", ply, "--sparse", sp, "--names", ",".join(picked), "--out", d / "render", "--max-side", a.overlay_side,
                "--engine", ENGINES[a.engine], "--samples", a.fine_samples]
        with on_card(a, f"3D 人像疊圖：{label}", rep) as s:
            try:
                blender_live.run_script(a.blender, "blender_views", argv, session=s, log=d / "blender.log")
            except (blender_live.LiveError, OSError, subprocess.TimeoutExpired) as e:
                raise Stop(f"從照片的相機算圖沒有跑完：{e}") from e
    person = sorted((w / "out" / "person").glob("photo_*.png"))
    if person:                                                                                      # 網格人從同一台相機算的，「網格」那一步已經算好
        for side, files in (("photo", [w / "gen" / "mesh" / "photos" / f.name for f in person]), ("render", person)):
            (out / "mesh" / side).mkdir(parents=True)
            for f in files:
                shutil.copyfile(f, out / "mesh" / side / f.name)
        sets.append(("mesh", "網格", None, [f.name for f in person]))
    true = [sid for sid, *_ in sets if a.kind != "照片" or sid in ("whole", "mesh")]                # 照片路的細節段是跟補出來的畫面比，那不是真的，不用量五官
    extra = reading(a, out, w / "read", true)
    for sid, label, ply, picked in sets:
        d = out / sid
        r = overlay.run(d / "photo", d / "render", d, extra=extra.get(sid))
        rows.append({"代號": sid, "名稱": label, "張數": r["張數"], "過關": r["過關"], "總結": r["總結"], "最差": r["最差"]})
    if not rows or not rows[0]["張數"]:
        raise Stop("沒有任何一張照片可以拿來疊圖")
    (out / "index.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    total, passed = sum(r["張數"] for r in rows), sum(r["過關"] for r in rows)
    rep["疊圖"] = {"張數": total, "過關": passed, "總結": rows[0]["總結"], "門檻": overlay.GATES, "組": {r["名稱"]: {"張數": r["張數"], "過關": r["過關"], "最差": r["最差"]} for r in rows}}
    print(f"疊圖：{total} 張裡 {passed} 張過關" + ("" if passed == total else "。沒過的原因在成果頁和交接單"), flush=True)


def paging(a, w: Path, rep: dict) -> None:
    rep["成果頁"] = "out/" + report_page.build(w, rep, title=Path(a.label).stem).name


ENGINES = {"eevee": "BLENDER_EEVEE", "cycles": "CYCLES"}
STEPS = [("補角度", filling), ("網格", meshing), ("挑畫面", frames), ("相機位置", cameras), ("去背", matting), ("錨點", anchoring), ("訓練", training), ("裁切", cropping), ("分段", detailing),
         ("比分", comparing), ("算圖", rendering), ("疊圖", overlaying), ("成果頁", paging)]


def passed(rep: dict) -> bool | None:
    """疊圖全部過關了嗎。沒有疊圖（沒有 Blender）就回 None：沒有門檻可以判。"""
    lay = rep.get("疊圖")
    if not isinstance(lay, dict) or not lay.get("張數"):
        return None
    return lay["過關"] == lay["張數"]


def parser(names: list[str]) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="寫實人像：照片或影片進去，模型、疊圖驗收和 360 度轉盤圖出來")
    ap.add_argument("src", nargs="+", help="一張或幾張照片、放照片的資料夾、繞著人拍的照片，或一支影片")
    ap.add_argument("--input", choices=["自動", "照片", "繞拍"], default="自動",
                    help=f"來源怎麼用。自動：影片和 {MANY} 張以上的照片直接重建（繞拍），比這少的當成照片、先補角度。也可以自己指定")
    ap.add_argument("--generator", help="照片路補角度用的生成工具（.py 或執行檔）。不給就用裝好的那一個")
    ap.add_argument("--gen-views", type=int, default=GEN_VIEWS, help="補角度時要幾張環繞畫面")
    ap.add_argument("--gen-vram-mib", type=int, default=GEN_MIB[0], help="補角度要借多少顯存；0 是不借（生成工具不用顯卡時）")
    ap.add_argument("--gen-minutes", type=float, default=GEN_MINUTES, help="補角度借一次顯卡最多做幾分鐘")
    ap.add_argument("--out", required=True, help="工作資料夾")
    ap.add_argument("--home", help="工具裝在哪裡（host/install.py 裝的地方）。不給就用預設位置")
    ap.add_argument("--colmap", help="colmap 執行檔。不給就用裝好的那一個；有給 --sparse 就不用")
    ap.add_argument("--brush", help="brush_app 執行檔。不給就用裝好的那一個")
    ap.add_argument("--matte", help="去背模型的檔案。不給就用裝好的那一個；都沒有就不去背")
    ap.add_argument("--blender", help="blender 執行檔（5.3 以上）。不給就用裝好的那一個；都沒有就不算圖、不疊圖")
    ap.add_argument("--sparse", help="已經算好的相機位置（COLMAP 格式、沒有鏡頭變形）。給了就不跑 COLMAP，畫面全部照用")
    ap.add_argument("--anchor", action="append", help="真照片：跟其中一格同一個取景、解析度更高的那一張，會當成最重的一張拿去訓練。可以給好幾次")
    ap.add_argument("--anchor-weight", type=int, default=7, help="真照片拿去學幾份（另外多放 1 份留著比分）。預設 7")
    ap.add_argument("--anchor-frame", help="第一張真照片對的是哪一格（檔名）。不給就自己找最像的那一格")
    ap.add_argument("--body", choices=list(SHOTS), default="全身", help="拍的是全身還是半身（頭到肩膀）")
    ap.add_argument("--height-m", type=float, default=0.0, help="全身：真人的身高（公尺），要填才準。半身：拍到的範圍多高，不填用 0.6")
    ap.add_argument("--steps", type=int, default=0, help=f"整個人的模型訓練幾步；0 是自動：照片越多、越大就越多步，{FEWEST:,} 到 {MOST:,}")
    ap.add_argument("--max-resolution", type=int, default=0, help="訓練解析度上限；0 是畫面多大就用多大，裝不下會自己降")
    ap.add_argument("--max-splats", type=int, default=0, help="點數上限；0 是照解析度自動")
    ap.add_argument("--want", type=int, default=0, help="影片要挑幾張畫面；0 是自動（全身 240、半身 120）")
    ap.add_argument("--many-cameras", action="store_true", help="每張照片都當成不同的相機。平常會照拍攝資訊自己分開（1 倍、2 倍、直拍、橫拍），拍攝資訊不見的照片才要加")
    ap.add_argument("--no-parts", action="store_true", help="全身也只做一個模型，不另外訓練各段的細節模型")
    ap.add_argument("--part-steps", type=int, default=0, help="頭和各段的細節模型訓練幾步；0 是自動：照各自的畫面有多少")
    ap.add_argument("--blender-mode", choices=["live", "background"], default="live", help="live：開著視窗，看得到（預設）。background：不開視窗，給排程用")
    ap.add_argument("--keep-open", action="store_true", help="做完後模型留在 Blender 視窗裡給你轉著看。會一直佔著顯存，別人要用顯卡前要關掉")
    ap.add_argument("--engine", choices=list(ENGINES), default="cycles", help="Blender 用哪一種算法。cycles 比較準：耳朵、脖子、髮絲 eevee 是糊的（2026-12-26 比過）；eevee 快兩倍左右")
    ap.add_argument("--samples", type=int, default=128, help="轉盤每張圖取樣幾次。越多越乾淨、越慢；128 次跟 512 次的分數幾乎一樣")
    ap.add_argument("--fine-samples", type=int, default=1024, help="特寫和疊圖驗收的圖取樣幾次。取樣少，細紋理會被雜點蓋住：256 次時跟訓練工具算的只有 0.59 像，1024 次 0.80")
    ap.add_argument("--turntable", type=int, default=72, help="360 度轉盤每一圈算幾張")
    ap.add_argument("--turn-width", type=int, default=1200, help="轉盤圖的寬度（像素）")
    ap.add_argument("--width", type=int, default=1600, help="特寫的寬度（像素）")
    ap.add_argument("--views", type=int, default=8, help="拿幾張照片來疊圖驗收（繞一圈平均挑）")
    ap.add_argument("--overlay-side", type=int, default=1600, help="疊圖時算圖的長邊上限（像素）")
    ap.add_argument("--wait", type=float, default=900, help="顯卡被佔用時最多等幾秒")
    ap.add_argument("--no-gate", action="store_true", help="顯卡仲裁器沒開時不看舊規則直接跑（要自己確認沒有別人在用顯卡）")
    ap.add_argument("--force", action="store_true", help="拍攝檢查沒過也跑下去")
    ap.add_argument("--strict", action="store_true", help="疊圖沒有全部過關時，用結束碼 3 結束")
    ap.add_argument("--redo", choices=names, help="從這一步開始重做")
    ap.add_argument("--director", choices=["off", "local", "claude"], default=os.environ.get("OMNIS_M3D_DIRECTOR", "off"),
                    help="卡住或疊圖沒過時找誰：off 只寫交接單；local 地端模型從固定選單挑；claude 直接叫 Claude Code 改程式重跑")
    ap.add_argument("--director-sees", choices=list(director.SEES), default="需要的", help="交給 Claude Code 看什麼：數字（只有交接單）、需要的（多附沒過那幾張的差異圖）、全部（out/ 整個）")
    ap.add_argument("--director-model", default=os.environ.get("OMNIS_M3D_DIRECTOR_MODEL", ""), help="Claude Code 用哪個模型；不給就用它的預設")
    ap.add_argument("--director-minutes", type=float, default=60, help="Claude Code 最多做幾分鐘")
    ap.add_argument("--director-rounds", type=int, default=2, help="最多找幾次")
    return ap


def flow(a, w: Path, names: list[str]) -> tuple[int, str | None, str, dict]:
    """照順序做每一步。回傳（結束碼, 停在哪一步, 原因, 紀錄）。"""
    note = w / "run.json"
    state = json.loads(note.read_text(encoding="utf-8")) if note.exists() else {"來源": a.label, "done": [], "report": {}}
    if state["來源"] != a.label:
        print(f"這個工作資料夾是給「{state['來源']}」用的。換一個 --out，或加 --redo 補角度 從頭重做")
        if a.redo not in names[:2]:
            return 2, None, "", state
        state["來源"], a.redo = a.label, names[0]
    if a.redo:
        state["done"] = [n for n in state["done"] if names.index(n) < names.index(a.redo)]
        if names.index(a.redo) <= names.index("分段"):
            shutil.rmtree(w / "parts", ignore_errors=True)
    state["report"]["設定"] = {"來源": a.kind, "張數": a.count, "身體": a.body, "高度_公尺": a.height, "高度來源": "填的" if a.height_m else "沒有填，先用預設值", "步數": a.steps or "自動"}
    for name, fn in STEPS:
        if name in state["done"]:
            print(f"✓ {name}（做過了）")
            continue
        print(f"▶ {name}", flush=True)
        began = time.monotonic()
        try:
            fn(a, w, state["report"])
        except (Stop, SystemExit, RuntimeError, OSError) as e:
            note.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
            why = str(e) if isinstance(e, (Stop, SystemExit, RuntimeError)) else f"{type(e).__name__}: {e}"
            print(f"停在「{name}」：{why}")
            return 1, name, why, state
        state["done"].append(name)
        state["report"].setdefault("用時", {})[name] = round(time.monotonic() - began, 1)      # 秒，含等顯卡
        note.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    (w / "report.json").write_text(json.dumps(state["report"], ensure_ascii=False, indent=1), encoding="utf-8")
    return 0, None, "", state


def main(argv=None, lease_fn=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = [str(v) for v in (sys.argv[1:] if argv is None else argv)]
    names = [n for n, _ in STEPS]
    ap = parser(names)
    a = ap.parse_args(argv)
    a.home = locate.home(a.home)
    for tool in ("colmap", "brush", "matte", "blender"):
        if not getattr(a, tool):
            setattr(a, tool, locate.tool(tool, a.home))
    try:
        a.kind, files = sources(a.src, "繞拍" if a.sparse else a.input)
    except Stop as e:
        print(e)
        return 2
    if not a.brush:
        ap.error("找不到訓練工具。先跑 python host/install.py fetch，或用 --brush 指給我")
    if not a.colmap and not a.sparse and a.kind != "照片":
        ap.error("找不到 COLMAP。先跑 python host/install.py fetch、用 --colmap 指給我，或用 --sparse 給已經算好的相機位置")
    w = Path(a.out).resolve()
    w.mkdir(parents=True, exist_ok=True)
    a.label, a.count, a.lease_fn = Path(a.src[0]).resolve().name, len(files), lease_fn
    a.photos = files if a.kind == "照片" else []
    if a.kind == "照片":                             # 後面的步驟用的是補出來的那一圈畫面和它的相機
        a.src, a.sparse = w / "gen" / "images", str(w / "gen")
    elif a.kind == "影片" or (len(a.src) == 1 and Path(a.src[0]).is_dir()):
        a.src = Path(a.src[0]).resolve()
    else:
        a.src = gather(files, w / "input")
    a.height, a.want = a.height_m or DEFAULT_HEIGHT[a.body], a.want or WANT[a.body]

    try:
        code, stopped, why, state = flow(a, w, names)
    finally:
        close_window(a)
    if code == 2:
        return 2
    ok = passed(state["report"])
    if code == 0 and ok is not False:
        (w / "交接單.md").unlink(missing_ok=True)
        print("全部跑完。" + ("疊圖全部過關。" if ok else "") + f"數字在 report.json，成果頁在 {w / 'out' / '成果.html'}")
        return 0
    if code == 0:
        print(f"每一步都跑完了，但疊圖沒有全部過關。成果頁在 {w / 'out' / '成果.html'}")
    text, attach = director.note(w, argv, state, stopped, why, names, a.director_sees)
    print(f"交接單寫在 {w / '交接單.md'}")
    final = 1 if code else 3 if a.strict else 0
    if a.director == "off" or a.director_rounds <= 0 or os.environ.get(director.ENV_NESTED):
        return final
    if a.director == "claude":
        print("叫 Claude Code 照交接單處理（它會自己改程式、重跑流程）…", flush=True)
        try:
            r = director.repair(w, text, attach, sees=a.director_sees, model=a.director_model, minutes=a.director_minutes, rounds=a.director_rounds)
        except director.NoHelp as e:
            print(f"沒有找到人修：{e}")
            return final
        print("Claude Code 的回覆（也存在 交接單-回覆.md）：\n" + r["說了什麼"])
        if r["被拒絕的動作"]:
            print(f"（有 {r['被拒絕的動作']} 個動作因為沒有人可以按核准而沒做）")
        after = json.loads((w / "run.json").read_text(encoding="utf-8")) if (w / "run.json").exists() else state
        done = all(n in after.get("done", []) for n in names)
        return (3 if a.strict and passed(after.get("report", {})) is False else 0) if done else 1
    tried = state.setdefault("試過", [])
    choice = director.pick(text, planner.ask_model, tried)
    print(f"地端模型挑的動作：{choice['動作']}（{choice['原因']}）")
    again = director.apply(choice["動作"], argv, stopped, state["report"], a.steps)
    if again is None:
        return final
    tried.append(choice["動作"])
    (w / "run.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return main(director._set(again, "--director-rounds", str(a.director_rounds - 1)), lease_fn)


if __name__ == "__main__":
    raise SystemExit(main())
