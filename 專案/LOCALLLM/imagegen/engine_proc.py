"""每一批生圖工作開一個子程序跑引擎，做完就結束，把主機記憶體整個還給 Windows。

為什麼：引擎做完工作後雖然 del pipe、empty_cache，但只有顯存還回去；載權重用過的主機記憶體留在程序裡
（2026-12-18 量到 server.py 私有記憶體 11.4 GB，幾乎全在分頁檔）。這會吃掉 Windows 的承諾額度，
害 Ollama 載 gpt-oss 時配不到 1.1 GB 鎖定記憶體、CUDA 模組延遲載入失敗而崩潰（CUDA 302）。
程序結束是唯一保證全部歸還的方法；tryon 的 _seg/_dino/_sam 全域快取也一起清掉。

用法：with session(engine_module) as eng: 之後 eng 的用法和引擎模組一樣
（prepare、make_mask、make_mask_text、encode、encode_plain、Renderer() 與大寫常數）。
- 常數直接讀前端已 import 的模組（引擎模組頂層只 import 標準函式庫，不會載 torch）。
- 第一次呼叫函式才開子程序；只讀常數的話不開。
- encode 的結果（可能是 CUDA tensor）留在子程序，前端只拿到編號，render 時傳編號回去。
- 子程序裡的例外變成 EngineError；子程序死掉也是 EngineError，不會卡住。
"""
from __future__ import annotations

import contextlib
import importlib
import multiprocessing as mp

CALLS = ("prepare", "make_mask", "make_mask_text", "encode", "encode_plain")
CLOSE_WAIT_S = 30


class EngineError(RuntimeError):
    """子程序裡的引擎出錯，或子程序意外結束。"""


def _child(conn, module_name: str) -> None:
    mod = importlib.import_module(module_name)
    embeds: dict[int, object] = {}
    renderer = None
    while True:
        try:
            op, args, kw = conn.recv()
        except (EOFError, OSError):
            break
        if op == "close":
            break
        try:
            if op in ("encode", "encode_plain"):
                ids = []
                for e in getattr(mod, op)(*args, **kw):
                    ids.append(len(embeds))
                    embeds[ids[-1]] = e
                result = ids
            elif op == "enter":
                renderer = mod.Renderer()
                renderer.__enter__()
                result = None
            elif op == "render":
                result = renderer.render(embeds[args[0]], *args[1:], **kw)
            elif op == "exit":
                r, renderer = renderer, None
                if r is not None:
                    r.__exit__(None, None, None)
                result = None
            elif op in CALLS:
                result = getattr(mod, op)(*args, **kw)
            else:
                raise ValueError(f"不認得的操作 {op!r}")
            conn.send(("ok", result))
        except BaseException as exc:      # 例外物件不一定能 pickle：只傳文字
            conn.send(("err", f"{type(exc).__name__}: {exc}"))
    conn.close()


class _RendererProxy:
    def __init__(self, eng: "EngineProxy"):
        self._eng = eng

    def __enter__(self):
        self._eng._call("enter")
        return self

    def render(self, embed_id: int, *args, **kw):
        return self._eng._call("render", embed_id, *args, **kw)

    def __exit__(self, *exc):
        self._eng._call("exit")
        return False


class EngineProxy:
    def __init__(self, module):
        self._module = module
        self._proc = None
        self._conn = None

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in CALLS:
            if not hasattr(self._module, name):
                raise AttributeError(name)          # 讓 getattr(eng, "prepare", None) 照舊判斷
            return lambda *a, **kw: self._call(name, *a, **kw)
        if name == "Renderer":
            return lambda: _RendererProxy(self)
        if name.isupper():
            return getattr(self._module, name)
        raise AttributeError(name)

    def _start(self) -> None:
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        self._proc = ctx.Process(target=_child, args=(child, self._module.__name__), daemon=True)
        self._proc.start()
        child.close()
        self._conn = parent

    def _call(self, op: str, *args, **kw):
        if self._proc is None:
            self._start()
        try:
            self._conn.send((op, args, kw))
            status, result = self._conn.recv()
        except (EOFError, OSError, BrokenPipeError) as exc:
            code = self._proc.exitcode if self._proc else None
            raise EngineError(f"生圖子程序意外結束（exit {code}）") from exc
        if status == "err":
            raise EngineError(result)
        return result

    def _close(self) -> None:
        if self._proc is None:
            return
        try:
            self._conn.send(("close", (), {}))
        except (OSError, BrokenPipeError):
            pass
        self._proc.join(CLOSE_WAIT_S)
        if self._proc.is_alive():
            self._proc.kill()
            self._proc.join(5)
        self._conn.close()


@contextlib.contextmanager
def session(module):
    eng = EngineProxy(module)
    try:
        yield eng
    finally:
        eng._close()
