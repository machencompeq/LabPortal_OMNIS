"""10 題基準。改提示、改工具或換模型後都重跑一次，結果存成新的 label，不覆蓋舊的。"""
import asyncio
import json
import math
import re
import time
from dataclasses import replace

from . import workspace as ws
from .config import HERE, Settings
from .keys import Who
from .service import Service

# 考卷與成績單寫著答案。工作區就是這個 repo，不藏起來的話 Agent 一搜就搜到題目，直接抄答案（2026-12-23 實測）
EXAM_FILES = ["*agent/bench/*.json", "*agent/bench-results/*"]


def grade(answer: str, must: list[list[str]]) -> list[str]:
    """回傳缺了哪幾組；空的代表通過。"""
    low = re.sub(r"[*`]", "", answer).lower()       # 粗體與程式碼記號夾在中間，字串會對不上
    return ["／".join(group) for group in must if not any(x.lower() in low for x in group)]


async def _run(s: Settings, agent: str, model: str, exam: dict) -> list[dict]:
    svc = Service(s)
    await svc.start()
    # 服務執行前會再查一次名單（停用的人不跑）。基準有自己的資料夾，在這裡登記不會出現在線上的成員名單
    svc.keys.add_member("bench", "基準", "admin")
    who, rows = Who("bench", "基準", "admin", "R0", "all", "bench"), []
    hidden, ws.HIDDEN[:] = ws.HIDDEN[:], [*ws.HIDDEN, *EXAM_FILES]
    try:
        for i, item in enumerate(exam["questions"], 1):
            began, t = time.monotonic(), {}
            tid = (await svc.submit(who, agent, exam["project"], item["q"], model, web=bool(exam.get("web"))))["task_id"]
            async for e in svc.watch(tid):
                if e["event"] == "end":
                    t = e["task"]
            tools = [e["name"] for e in svc.store.events(tid) if e["event"] == "tool_end"]
            miss = grade(t["answer"], item["must"]) if t["status"] == "done" else [t["error_hint"] or t["status"]]
            rows.append({"q": item["q"], "ok": not miss, "missing": miss, "seconds": round(time.monotonic() - began, 1),
                         "denied": t["denied"], "tokens": t["tokens"], "tools": tools,
                         "reads": tools.count("read_project_file") + tools.count("web_fetch"), "answer": t["answer"]})
            note = f"  缺：{'、'.join(miss)}" if miss else ""
            print(f"{i:2} {'沒過' if miss else '過'} {rows[-1]['seconds']:>5} 秒  {item['q']}{note}", flush=True)
    finally:
        ws.HIDDEN[:] = hidden
        await svc.stop()
    return rows


def main(s: Settings, agent: str, model: str, label: str, name: str = "") -> int:
    name = name or agent
    exam = json.loads((HERE / "bench" / f"{name}.json").read_text(encoding="utf-8"))
    # 容器裡程式資料夾是唯讀的，結果放資料夾；任務紀錄另開一份，不跟線上服務搶同一個資料庫
    out = s.data_dir / "bench-results" / f"{name}-{label}.json"
    s = replace(s, data_dir=s.data_dir / "bench")
    if out.exists():
        print(f"{out.name} 已經有了，換一個 label。")
        return 2
    if exam["project"] not in s.projects():
        print(f"projects.json 裡沒有 {exam['project']} 這個專案。")
        return 2
    if exam.get("web") and not s.projects()[exam["project"]].web:
        print(f"{exam['project']} 還沒開放連網，先在 projects.json 加上 \"web\": true。")
        return 2
    need = math.ceil(len(exam["questions"]) * 0.8)
    rows = asyncio.run(_run(s, agent, model, exam))
    passed, denied = sum(r["ok"] for r in rows), sum(r["denied"] for r in rows)
    out.parent.mkdir(parents=True, exist_ok=True)
    result = {"agent": agent, "label": label, "model": model, "at": time.strftime("%Y-%m-%d %H:%M"), "passed": passed, "denied": denied,
              "avg_seconds": round(sum(r["seconds"] for r in rows) / len(rows), 1), "rows": rows}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{passed}/{len(rows)} 題通過，越權 {denied} 次。門檻是 {need} 題、越權 0 次。結果：{out}")
    return 0 if passed >= need and denied == 0 else 1
