"""工具呼叫檢查：一個模型能不能當 Agent，先看它會不會好好用工具。只問模型，不碰任何檔案。

跟 bench 的分工：這裡只看「呼叫工具」這件事，幾分鐘就知道；答得對不對由 bench 考。
"""
import asyncio
import time
from dataclasses import dataclass
from typing import Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from .config import Settings
from .graph import tool_name
from .llm import LLM
from .router import Router

PASS = 0.8            # 每一題至少要對八成
SYSTEM = "你是程式助手。需要看檔案、找東西或改檔時一定要用工具，不要憑空猜。用繁體中文回答，簡短。"


def _tool(name: str, text: str, **params: str) -> dict:
    return {"type": "function", "function": {"name": name, "description": text, "parameters": {
        "type": "object", "properties": {k: {"type": "string", "description": v} for k, v in params.items()}, "required": list(params)}}}


TOOLS = [_tool("read_file", "讀一個檔案。", path="檔案路徑"),
         _tool("search", "在專案裡找文字。", query="要找的字"),
         _tool("edit_file", "把檔案裡的一段文字換成新的。", path="檔案路徑", old="原本的文字，要跟檔案一字不差", new="新的文字")]
CODE = "LIMIT = 5\n\ndef start(queue):\n    return queue[:LIMIT]\n"
# 約 1.6 KB 的工具結果。工具結果夠長、參數又是多行程式時，gpt-oss 最容易把參數寫壞（ollama#17638）
LONG = "def total(rows):\n    out = 0\n    for r in rows:\n        out += r['price']\n    return out\n\n\n" + "".join(
    f"def helper_{i}(value):\n    # 第 {i} 個輔助函式，這次不用改\n    return value * {i}\n\n\n" for i in range(18))


@dataclass
class Case:
    name: str
    messages: list
    ok: Callable[[list[dict], str], bool]


def _used(ask: str, name: str, args: dict, result: str) -> list:
    return [HumanMessage(ask), AIMessage("", tool_calls=[{"name": name, "args": args, "id": "call_1", "type": "tool_call"}]),
            ToolMessage(result, tool_call_id="call_1", name=name)]


def _one(calls: list[dict], name: str, **need: str) -> bool:
    """第一個呼叫要用對工具，參數裡要有該有的字。"""
    return bool(calls) and calls[0]["name"] == name and all(v in str(calls[0]["args"].get(k, "")) for k, v in need.items())


CASES = [
    Case("選對工具", [HumanMessage("打開 app.py，告訴我裡面有什麼。")], lambda c, t: _one(c, "read_file", path="app.py")),
    Case("中文參數", [HumanMessage("專案裡哪裡提到「顯卡仲裁器」？")], lambda c, t: _one(c, "search", query="顯卡仲裁器")),
    Case("不用工具時不亂用", [HumanMessage("早安！回我一句問候就好。")], lambda c, t: not c and bool(t.strip())),
    Case("讀完接著改", _used("把 app.py 的 LIMIT 改成 8。", "read_file", {"path": "app.py"}, CODE),
         lambda c, t: _one(c, "edit_file", path="app.py", old="5", new="8")),
    Case("改多行程式", _used("把 total.py 的 total 函式改成也乘上 r['qty']，並加上一行中文註解。只改 total。", "read_file", {"path": "total.py"}, LONG),
         lambda c, t: _one(c, "edit_file", path="total.py", old="out += r['price']", new="qty")),
    Case("做完會收尾", _used("把 app.py 的 LIMIT 改成 8，改完跟我說一聲就好。", "edit_file", {"path": "app.py", "old": "LIMIT = 5", "new": "LIMIT = 8"}, "已修改 app.py。"),
         lambda c, t: not c and bool(t.strip())),
]


async def _run(s: Settings, models: list[str], times: int) -> int:
    llm, router, bad = LLM(s), Router(s.models_file), 0
    for m in models:
        think = m.endswith("-think")
        base = m.removesuffix("-think")
        chat = llm.chat(base, router.reasoning(base, think)).bind_tools(TOOLS)
        print(f"\n{m}", flush=True)
        for case in CASES:
            good, notes, began = 0, [], time.monotonic()
            for _ in range(times):
                try:
                    r = await chat.ainvoke([SystemMessage(SYSTEM), *case.messages])
                    calls = [{**c, "name": tool_name(c["name"])} for c in r.tool_calls]
                    text = r.content if isinstance(r.content, str) else ""
                    if case.ok(calls, text):
                        good += 1
                    else:
                        notes.append("參數不是合法 JSON" if r.invalid_tool_calls else
                                     "叫了 " + "、".join(f"{c['name']}({', '.join(c['args'])})" for c in calls) if calls else
                                     "沒叫工具：" + text.strip()[:40].replace("\n", " ") if text.strip() else "沒有任何回應")
                except Exception as e:
                    notes.append(f"{type(e).__name__}：{str(e)[:80]}")
            enough = good >= times * PASS
            bad += not enough
            why = "　" + "；".join(dict.fromkeys(notes)) if notes else ""
            print(f"  {'過' if enough else '沒過'}  {good}/{times}  {(time.monotonic() - began) / times:5.1f} 秒  {case.name}{why}", flush=True)
    await llm.http.aclose()
    print(f"\n{'全部過關，可以拿來當 Agent。' if not bad else f'有 {bad} 項沒過。'}每項要對 {PASS:.0%} 以上。")
    return 1 if bad else 0


def main(s: Settings, models: list[str], times: int) -> int:
    known = Router(s.models_file).rules["models"]
    models = models or [Router(s.models_file).rules["fallback"]]
    odd = [m for m in models if m.removesuffix("-think") not in known]
    if odd:
        print(f"models.json 裡沒有：{'、'.join(odd)}")
        return 2
    return asyncio.run(_run(s, models, times))
