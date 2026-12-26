"""讓流程把工作交給「開著視窗的 Blender」做，邊做邊看得到；也收著兩種模式共用的算圖設定。

兩種模式：
    live        預設。開一個看得到的 Blender 視窗，流程把固定的幾支腳本交給它跑，3D 視窗切到算圖檢視，人可以自己轉著看。
    background  不開視窗（blender -b），給沒人坐在前面的排程用。
兩種模式跑的是同一支腳本、同一份設定（look()），最後存檔的圖都是走正式算圖，所以算出來的圖一樣。

用資料夾傳工作，不開連接埠、不開執行緒（Blender 官方不支援在裡面開 Python 執行緒）：
    <工具資料夾>/live/heartbeat.json    Blender 每秒更新：還活著、正在做哪一支、做到哪
    <工具資料夾>/live/jobs/<編號>.json  流程丟進來的工作：{"script": 固定清單裡的名稱, "argv": [文字參數]}
    <工具資料夾>/live/done/<編號>.json  Blender 做完寫回來：{"ok": 真假, "error": 原因, "output": 腳本印的字}
Blender 裡只有一個掛在主執行緒的計時器，每 0.25 秒看一次有沒有工作。腳本的 main() 寫成「做一小段就交回一次」，畫面才來得及更新。

這個檔有三種用法：
  1. 在外面（流程這一側）：
         s = Session.open(blender_exe, home)          # 連上開著的那一個；沒有就開一個新視窗
         run_script(blender_exe, "blender_views", [...], session=s)      # session 給 None 就是背景模式
  2. 在 Blender 裡當服務：blender --python blender_live.py -- --serve --root <資料夾>
  3. 在 Blender 裡被別的腳本 import：fresh_scene()、look()、show()、finish()

安全上的設計：
  - 沒有任何網路入口。工作檔放在使用者自己的資料夾裡。
  - 只收「腳本名稱 + 文字參數」，名稱必須在下面 SCRIPTS 這張固定清單裡。沒有「執行任意程式」這個入口，收到的文字不會被當成程式跑。
  - Blender 一律用 --disable-autoexec 開，.blend 檔裡夾帶的程式不會被執行。
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

try:
    import bpy
except ImportError:                                  # 在外面（流程這一側）用的時候沒有 bpy
    bpy = None

HERE = Path(__file__).resolve().parent
SCRIPTS = ("blender_build", "blender_views", "blender_person", "blender_kit")     # 開著的 Blender 只肯跑這幾支，都在這個資料夾裡
CLEAR = "clear"                                      # 內建的工作：把場景清空、把顯存還回去
QUIT = "quit"                                        # 內建的工作：把這個 Blender 關掉（它佔的顯存全部還回去）
BUILTIN = (CLEAR, QUIT)
HEART = "heartbeat.json"
IDLE_S = 0.25                                        # 沒工作時多久看一次
FRESH_S = 15.0                                       # 心跳在這麼多秒內更新過，就當它還活著
START_WAIT_S = 120                                   # 開視窗、等它準備好最多等這麼久
JOB_BYTES = 1 << 20                                  # 工作檔最大這麼大
VIEW_SAMPLES = 64                                    # 視窗裡累積到這麼多次取樣就停，不要一直佔著顯卡


# ───────────────────────── 在 Blender 裡：兩種模式共用 ─────────────────────────

def is_live() -> bool:
    return bpy is not None and not bpy.app.background


def fresh_scene():
    """清出一個空場景。背景模式整個回到出廠狀態；開著視窗時只換一個新場景，視窗留著。"""
    if not is_live():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        return bpy.context.scene
    old = list(bpy.data.scenes)
    sc = bpy.data.scenes.new("人像")
    for w in bpy.context.window_manager.windows:
        w.scene = sc
    for s in old:
        bpy.data.scenes.remove(s)
    for _ in range(3):                               # 沒人用的模型、材質、圖片一起清掉，記憶體和顯存才會還回去
        if not bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True):
            break
    return sc


def look(sc, engine: str, samples: int) -> str:
    """算圖設定只寫在這裡，開視窗和背景兩種模式才會算出一樣的圖。回傳一句要印出來的話（沒有就是空字串）。

    高斯潑濺在 EEVEE 是「每次取樣隨機決定哪些點擋住後面」，靠很多次取樣平均出來；取樣太少，頭髮邊緣會有雜點。
    顏色用 Standard：AgX 會把膚色和亮部壓暗。
    """
    said = ""
    sc.render.engine = engine
    if engine == "CYCLES":
        sc.cycles.samples, sc.cycles.use_denoising = samples, True          # 有燈光的場景要去雜訊；只算高斯點的那幾處自己關掉
        said = "Cycles 算圖用：" + cycles_on_gpu(sc)
    else:
        sc.eevee.taa_render_samples = samples
        sc.eevee.taa_samples = VIEW_SAMPLES
    sc.view_settings.view_transform = "Standard"
    sc.render.resolution_percentage = 100
    return said


def show(sc, overlays: bool = False) -> None:
    """開著視窗時：3D 視窗切到算圖檢視、從場景的相機看出去。背景模式什麼都不做。"""
    if not is_live():
        return
    for w in bpy.context.window_manager.windows:
        for area in w.screen.areas:
            if area.type != "VIEW_3D":
                continue
            for space in area.spaces:
                if space.type == "VIEW_3D":
                    space.shading.type = "RENDERED"
                    space.overlay.show_overlays = overlays
                    if sc.camera is not None:
                        space.region_3d.view_perspective = "CAMERA"
            area.tag_redraw()


def clear() -> None:
    """場景清空、3D 視窗切回不用算的檢視。流程做完叫這個，顯卡才會還給別人。"""
    fresh_scene()
    if not is_live():
        return
    for w in bpy.context.window_manager.windows:
        for area in w.screen.areas:
            if area.type == "VIEW_3D":
                for space in area.spaces:
                    if space.type == "VIEW_3D":
                        space.shading.type = "SOLID"
                area.tag_redraw()


def cycles_on_gpu(sc) -> str:
    """Cycles 預設用處理器算，很慢。有能用的顯卡就改用顯卡；沒有就維持處理器。回傳用了什麼。
    EEVEE 本來就用顯卡，不需要這一段。（2026-12-24：只在沒有獨立顯卡的電腦上驗過「找不到就用處理器」這一半。）"""
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return "處理器（這份 Blender 沒有開 Cycles 的設定）"
    for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = kind
        except TypeError:                                   # 這份 Blender 不支援這一種
            continue
        (getattr(prefs, "refresh_devices", None) or prefs.get_devices)()
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            sc.cycles.device = "GPU"
            return f"顯卡（{kind}）"
    try:
        prefs.compute_device_type = "NONE"
    except TypeError:
        pass
    return "處理器（找不到能用的顯卡）"


def finish(job) -> None:
    """腳本的 main() 是「做一小段就交回一次」（generator）。背景模式用這個一口氣跑完。"""
    if hasattr(job, "__next__"):
        for step in job:
            if step:
                print(step, flush=True)


# ───────────────────────── 在 Blender 裡：服務 ─────────────────────────

def _write(path: Path, data: dict) -> None:
    """先寫到旁邊再改名，對方不會讀到寫一半的檔。"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def parse_job(raw: bytes):
    """檢查一份工作檔。回傳（腳本名稱, 參數）；不合規定就丟 ValueError，訊息是要給人看的。"""
    if len(raw) > JOB_BYTES:
        raise ValueError("工作檔太大")
    try:
        req = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("工作檔不是 JSON") from None
    name, argv = (req.get("script"), req.get("argv", [])) if isinstance(req, dict) else (None, None)
    if name not in SCRIPTS + BUILTIN or not isinstance(argv, list) or not all(isinstance(v, str) for v in argv):
        raise ValueError("只收固定清單裡的腳本名稱和文字參數")
    return name, argv


class _Server:
    def __init__(self, root: Path):
        self.root, self.jobs, self.done = root, root / "jobs", root / "done"
        for d in (self.jobs, self.done):
            d.mkdir(parents=True, exist_ok=True)
            for f in d.iterdir():                    # 上一次留下來的：交工作的那一方早就不在了
                f.unlink(missing_ok=True)
        self.running = None                          # [編號, generator 或 None, 印出來的字, 腳本名稱, 參數]
        self.beat_at, self.step = 0.0, ""
        self._beat(None)
        bpy.app.timers.register(self._pump, first_interval=IDLE_S, persistent=True)

    def _beat(self, busy: str | None, force: bool = True) -> None:
        now = time.time()
        if not force and now - self.beat_at < 1.0:
            return
        self.beat_at = now
        with contextlib.suppress(OSError):           # 寫不進去（磁碟滿、被別的程式鎖住）不能讓計時器停掉
            _write(self.root / HEART, {"pid": os.getpid(), "time": now, "busy": busy, "step": self.step if busy else ""})

    def _pump(self) -> float:
        try:
            return self._tick()
        except Exception:                            # 計時器裡的例外沒接住，它就不會再被叫到，整個服務等於停了
            traceback.print_exc()
            self.running = None
            return IDLE_S

    def _next(self):
        for f in sorted(self.jobs.glob("*.json")):
            jid = f.stem
            try:
                name, argv = parse_job(f.read_bytes())
            except (OSError, ValueError) as e:
                f.unlink(missing_ok=True)
                _write(self.done / f"{jid}.json", {"ok": False, "error": str(e), "output": ""})
                continue
            f.unlink(missing_ok=True)
            return [jid, None, io.StringIO(), name, argv]
        return None

    def _tick(self) -> float:
        if self.running is None:
            self.running = self._next()
            if self.running is None:
                self._beat(None, force=False)
                return IDLE_S
            self.step = ""
            self._beat(self.running[3])              # 先寫「正在忙」：接下來那一段可能要算很久，來不及更新心跳
            return 0.01
        jid, gen, text, name, argv = self.running
        try:
            with contextlib.redirect_stdout(text), _view_context():
                if name == QUIT:
                    clear()                              # 先清空：Blender 關掉時會在暫存區留一份現場，裡面不該有人像
                    self._reply(jid, {"ok": True, "output": ""})
                    (self.root / HEART).unlink(missing_ok=True)
                    bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender() and None, first_interval=0.2)
                    return 3600.0
                if name == CLEAR:
                    clear()
                elif gen is None:
                    got = importlib.reload(importlib.import_module(name)).main(argv)
                    if hasattr(got, "__next__"):
                        self.running[1] = got
                        return 0.01
                else:
                    step = next(gen)                 # 做一小段。做完交回來，畫面更新一次，下一輪再做下一段
                    if step:
                        print(step)
                        self.step = str(step)
                    self._beat(name)
                    return 0.01
        except StopIteration:
            pass
        except (Exception, SystemExit) as e:           # 腳本用 SystemExit 帶白話訊息表示「這一步沒過」
            return self._reply(jid, {"ok": False, "error": str(e) or type(e).__name__, "output": text.getvalue()})
        return self._reply(jid, {"ok": True, "output": text.getvalue()})

    def _reply(self, jid: str, result: dict) -> float:
        self.running = None
        _write(self.done / f"{jid}.json", result)
        self._beat(None)
        return IDLE_S


@contextlib.contextmanager
def _view_context():
    """計時器叫進來時沒有「現在是哪個視窗」的資訊，有些操作會因此拒絕執行，這裡補上。"""
    win = next(iter(bpy.context.window_manager.windows), None)
    area = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None) if win else None
    if win is None or area is None:
        yield
        return
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
        yield


def serve(root: Path) -> None:
    sys.path.insert(0, str(HERE))
    bpy.context.preferences.view.show_splash = False
    bpy.types.WindowManager.omnis_live = _Server(root)         # 掛在一個不會被回收的地方
    print("OMNIS：Blender 已經在等流程交工作過來", flush=True)


# ───────────────────────── 在外面：流程這一側 ─────────────────────────

class LiveError(RuntimeError):
    pass


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x1000, False, pid)                  # 只要求「查詢」這一項權限
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259                  # 259 = 還在跑
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Session:
    """開著的那個 Blender。"""

    def __init__(self, root: Path):
        self.root = Path(root)

    def beat(self) -> dict | None:
        try:
            return json.loads((self.root / HEART).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def alive(self, now=time.time) -> bool:
        """心跳是新的就是活著。正在算一張很久的圖時心跳來不及更新，那時改看那個程式還在不在。"""
        b = self.beat()
        if not b:
            return False
        try:
            if now() - float(b.get("time", 0)) < FRESH_S:
                return True
            return bool(b.get("busy")) and pid_alive(int(b.get("pid", 0)))
        except (TypeError, ValueError):
            return False

    def run(self, script: str, argv: list, timeout: float = 3600, poll: float = 0.2) -> str:
        """請開著的 Blender 跑一支固定腳本，等它做完。回傳腳本印出來的字；沒過就丟 LiveError。"""
        if script not in SCRIPTS + BUILTIN:
            raise LiveError(f"「{script}」不在可以交給 Blender 的清單裡")
        jid = f"{time.time_ns():020d}-{os.urandom(4).hex()}"          # Blender 自帶的 Python 沒有 secrets 這個模組，所以不用它
        job, done = self.root / "jobs" / f"{jid}.json", self.root / "done" / f"{jid}.json"
        job.parent.mkdir(parents=True, exist_ok=True)
        _write(job, {"script": script, "argv": [str(v) for v in argv]})
        end, checked = time.monotonic() + timeout, time.monotonic()
        while True:
            if done.exists():
                r = json.loads(done.read_text(encoding="utf-8"))
                done.unlink(missing_ok=True)
                if not r.get("ok"):
                    raise LiveError(str(r.get("error", "Blender 那邊沒有跑完")) + ("\n" + r["output"][-1500:] if r.get("output") else ""))
                return r.get("output", "")
            now = time.monotonic()
            if now > end:
                job.unlink(missing_ok=True)
                raise LiveError(f"等了 {timeout:.0f} 秒，Blender 還沒做完")
            if now - checked > 3:
                checked = now
                if not self.alive():
                    job.unlink(missing_ok=True)
                    raise LiveError("Blender 的視窗被關掉了，或是卡住沒有回應")
            time.sleep(poll)

    @classmethod
    def open(cls, blender: str, home: Path, wait_s: float = START_WAIT_S, popen=subprocess.Popen) -> "Session":
        """連上已經開著的那一個；沒有就開一個新視窗。視窗要在有人登入的桌面才開得起來。"""
        root = Path(home) / "live"
        s = cls(root)
        if s.alive():
            return s
        root.mkdir(parents=True, exist_ok=True)
        (root / HEART).unlink(missing_ok=True)
        with open(root / "blender.log", "ab") as log:
            popen([str(blender), "--factory-startup", "--disable-autoexec", "--no-window-focus", "--offline-mode", "--python", str(HERE / "blender_live.py"),
                   "--", "--serve", "--root", str(root)], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if s.alive():
                return s
            time.sleep(0.5)
        raise LiveError(f"等了 {wait_s:.0f} 秒，Blender 的視窗還是沒有準備好。這台電腦可能沒有登入的桌面")


def run_script(blender: str, script: str, argv: list, session: Session | None = None, log: Path | None = None, timeout: float = 3600) -> str:
    """跑一支固定腳本：有開著的視窗就交給它，沒有就用背景模式跑。回傳腳本印出來的字；沒跑完丟 LiveError。"""
    argv = [str(v) for v in argv]
    if session is not None:
        try:
            text = session.run(script, argv, timeout)
        except LiveError as e:
            if log is not None:
                log.write_text(str(e), encoding="utf-8", errors="replace")
            raise
    else:
        if script not in SCRIPTS:
            raise LiveError(f"「{script}」不在可以交給 Blender 的清單裡")
        p = subprocess.run([str(blender), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "-P", str(HERE / f"{script}.py"), "--", *argv],    # 腳本出錯時 Blender 預設還是回 0，要明講；.blend 裡夾帶的程式一律不跑
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        text = (p.stdout or "") + (p.stderr or "")
        if p.returncode:
            if log is not None:
                log.write_text(text, encoding="utf-8", errors="replace")
            raise LiveError("Blender 沒有跑完：\n" + text[-1500:])
    if log is not None:
        log.write_text(text, encoding="utf-8", errors="replace")      # 出問題時看這裡；Cycles 用顯卡還是處理器也寫在裡面
    return text


def main(argv=None) -> int:
    """給人或 Claude Code 從命令列用（在 Blender 外面）：
        python blender_live.py open                     打開一個在等工作的 Blender 視窗（已經開著就沿用）
        python blender_live.py status                   有沒有開著、正在做什麼
        python blender_live.py run <腳本> -- <參數…>     交一支固定腳本給它跑，印出腳本說的話
        python blender_live.py clear                    把場景清空（顯存還回去，視窗留著）
        python blender_live.py quit                     把它關掉
    """
    import argparse
    import locate
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv, rest = list(sys.argv[1:] if argv is None else argv), []
    if "--" in argv:
        argv, rest = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    ap = argparse.ArgumentParser(description="開著視窗的 Blender：打開、看狀態、交固定腳本給它跑、清空、關掉")
    ap.add_argument("what", choices=["open", "status", "run", "clear", "quit"])
    ap.add_argument("script", nargs="?", choices=SCRIPTS, help="run 的時候要跑哪一支")
    ap.add_argument("--home", help="工具資料夾（跟 run.py 的 --home 一樣）")
    ap.add_argument("--blender", help="blender 執行檔；不給就用裝好的那一個")
    a = ap.parse_args(argv)
    home = locate.home(a.home)
    s = Session(home / "live")
    if a.what == "status":
        b = s.beat() if s.alive() else None
        print("沒有開著的 Blender" if not b else "Blender 開著，" + (f"正在跑 {b['busy']}：{b.get('step', '')}" if b.get("busy") else "閒著"))
        return 0 if b else 1
    try:
        if a.what == "open" or (a.what == "run" and not s.alive()):
            blender = a.blender or locate.tool("blender", home)
            if not blender:
                print("找不到 Blender：先跑 python host/install.py fetch，或用 --blender 指給我")
                return 2
            s = Session.open(blender, home)
        if a.what == "open":
            print("Blender 開好了，在等工作")
            return 0
        if not s.alive():
            print("沒有開著的 Blender")
            return 1
        if a.what == "run":
            if not a.script:
                print("要說跑哪一支：" + "、".join(SCRIPTS))
                return 2
            print(s.run(a.script, rest))
            return 0
        s.run(CLEAR if a.what == "clear" else QUIT, [], timeout=120)
        print("場景清空了" if a.what == "clear" else "關掉了")
        return 0
    except LiveError as e:
        print(e)
        return 1


if __name__ == "__main__":
    if bpy is not None and "--serve" in sys.argv:
        serve(Path(sys.argv[sys.argv.index("--root") + 1]))
    elif bpy is None:
        raise SystemExit(main())
