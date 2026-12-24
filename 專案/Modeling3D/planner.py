"""一句話變成人像周圍的場景：請語言模型一次寫出整份規格，程式檢查、算位置；有問題把問題寫給它改，最多三輪。

模型只回一份 JSON，不操作 Blender、不執行任何程式。改了三輪還是卡住，程式自己挪開（scene_spec.auto_fix）。

    python planner.py "放在水泥展示台上，旁邊一張木桌，暖色光" --out 工作資料夾
    python planner.py "..." --out 工作資料夾 --blender <blender 執行檔> --render     接著在 Blender 擺出來、量位置、算圖

模型走 OpenAI 相容的 /v1（OMNIS_LLM_BASE_URL、OMNIS_LLM_API_KEY），跟 Agent 用同一個入口，所以會照顯卡仲裁器排隊。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

import blender_live
import scene_spec as S

HERE = Path(__file__).resolve().parent
MODEL = os.environ.get("OMNIS_SCENE_MODEL", "huihui_ai/gpt-oss-abliterated:20b")
ROUNDS = 3

SYSTEM = """你負責替一尊人像安排周圍的場景。只回一份 JSON，不要解釋，不要程式碼。

單位是公尺。X 向右，Y 向後，Z 向上。鏡頭在前面（-Y）往後看。
你不用算座標：每樣東西只要寫它放在誰上面（on）、往哪邊偏多少（at），或是在誰的旁邊（beside）。高度由程式算。

格式：
{
  "objects": [
    {"name": "名稱", "kind": "box|cylinder|table|plinth|panel", "size": [寬, 深, 高],
     "on": "floor 或另一個 name", "at": [x, y], "turn": 角度, "material": "%s",
     "beside": {"of": "另一個 name", "side": "left|right|front|back", "gap": 0.1}}
  ],
  "subject": {"on": "floor 或某個 name", "at": [0, 0], "turn": 0},
  "backdrop": {"kind": "none|wall|sweep", "color": "#rrggbb"},
  "camera": {"framing": "close|medium|full", "lens_mm": 85, "orbit_deg": 0, "tilt_deg": 0},
  "light": {"mood": "soft|warm|cool"}
}

規則：
- 人像叫 subject，大小是 %s 公尺（寬、深、高），你不能改它的大小，也不能把東西放在它上面。
- at 是相對於它底下那個東西中心的偏移。放在別的東西上面時，不能超出邊緣。
- 東西之間不能卡在一起。要並排就用 beside，不要自己猜 at。
- 鏡頭和人像之間不能有東西擋住。
- 用不到的欄位可以不寫。最多 24 樣東西。""" % ("|".join(S.MATERIALS), "%s")


def extract_json(text: str):
    """從模型的回覆裡找出第一個完整的 JSON 物件。模型常在前後多寫字或包在 ``` 裡。"""
    start = text.find("{")
    while start != -1:
        depth, quote, skip = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if skip:
                skip = False
            elif ch == "\\":
                skip = quote
            elif ch == '"':
                quote = not quote
            elif not quote and ch == "{":
                depth += 1
            elif not quote and ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        v = json.loads(text[start:i + 1])
                        if isinstance(v, dict):
                            return v
                    except ValueError:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


def ask_model(messages: list[dict]) -> str:
    base = os.environ.get("OMNIS_LLM_BASE_URL", "http://127.0.0.1:11436/v1").rstrip("/")
    body = {"model": MODEL, "messages": messages, "temperature": 0.2, "max_tokens": 2048, "reasoning_effort": "low", "stream": False}
    req = urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("OMNIS_LLM_API_KEY", "none")})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=600) as r:      # 不走代理伺服器
        return json.load(r)["choices"][0]["message"].get("content") or ""


def check(spec, subject_size):
    """回傳（乾淨的規格, 外框, 相機, 檢查結果, 要給模型看的問題）。"""
    clean, errs = S.validate(spec)
    boxes, errs2 = S.resolve(clean, subject_size)
    if errs2:
        return clean, boxes, None, None, errs + errs2
    cam = S.camera(boxes, clean["camera"])
    report = S.audit(boxes, cam)
    return clean, boxes, cam, report, errs + S.explain(report)


def _clear_view(clean, subject_size, notes):
    """鏡頭被擋住或在東西裡面時，左右各轉一點找看得到的角度。"""
    base = clean["camera"]["orbit_deg"]
    for d in (20, -20, 40, -40, 60, -60, 90, -90, 180):
        clean["camera"]["orbit_deg"] = ((base + d + 180) % 360) - 180
        out = check(clean, subject_size)
        if out[3] and not out[3]["camera"]:
            notes.append(f"鏡頭轉 {d} 度，避開擋住的東西")
            return out
    clean["camera"]["orbit_deg"] = base
    return check(clean, subject_size)


def plan(text: str, subject_size, ask=ask_model, rounds: int = ROUNDS) -> dict:
    messages = [{"role": "system", "content": SYSTEM % list(subject_size)}, {"role": "user", "content": text}]
    best, notes, used = None, [], 0
    for used in range(1, rounds + 1):
        reply = ask(messages)
        spec = extract_json(reply or "")
        if spec is None:
            problems = ["回覆裡找不到 JSON。只回一份 JSON 物件，前後不要加任何字"]
        else:
            clean, boxes, cam, report, problems = check(spec, subject_size)
            if report is not None:
                best = clean
            if not problems:
                return {"ok": True, "rounds": used, "notes": notes, "spec": clean, "boxes": boxes, "camera": cam, "report": report}
        messages += [{"role": "assistant", "content": reply or ""},
                     {"role": "user", "content": "有這些問題：\n- " + "\n- ".join(problems) + "\n請改好，回完整的新 JSON。"}]
    if best is None:
        notes.append("模型沒有給出能用的規格，改用預設場景：人像放在展示台上")
        best, _ = S.validate({"objects": [{"name": "展示台", "kind": "plinth", "size": [0.5, 0.5, 1.0], "material": "concrete"}], "subject": {"on": "展示台"}})
    fixed, did = S.auto_fix(best, subject_size)
    notes += did
    clean, boxes, cam, report, problems = check(fixed, subject_size)
    if report and report["camera"]:
        clean, boxes, cam, report, problems = _clear_view(clean, subject_size, notes)
    return {"ok": bool(report and report["ok"]), "rounds": used, "notes": notes, "spec": clean, "boxes": boxes, "camera": cam,
            "report": report, "problems": problems}


def studio(subject_size, framing: str = "close", view=None) -> dict:
    """不問模型的固定攝影棚：人像站在地上、無縫背景、柔光。驗收的特寫和 360 度轉盤用這個。
    view =（看向人像高度的幾成, 畫面上下涵蓋人像高度的幾成）：全身的人像要拍臉、拍上半身時給。"""
    clean, boxes, cam, report, problems = check({"camera": {"framing": framing}}, subject_size)
    if view is not None and cam is not None:
        cam = S.camera(boxes, clean["camera"], view)
        report = S.audit(boxes, cam)
        problems = S.explain(report)
    return {"ok": not problems, "rounds": 0, "notes": [], "spec": clean, "boxes": boxes, "camera": cam, "report": report, "problems": problems}


def layout(result: dict) -> dict:
    """給 Blender 端的檔案：只有外框、相機、背景、光，沒有模型寫的任何原文。"""
    s = result["spec"]
    return {"boxes": result["boxes"], "camera": result["camera"], "backdrop": s["backdrop"], "light": s["light"]}


def build(result: dict, out: Path, blender: str, subject: str | None = None, render: bool = False, engine: str = "BLENDER_EEVEE", turntable: int = 0, width: int = 960,
          turn_width: int = 640, aspect: float = 1.5, samples: int = 128, session=None, save_blend: bool = True) -> dict:
    """在 Blender 裡擺出來，量回真正的位置再檢查一次。session 是開著視窗的那個 Blender（blender_live.Session）；不給就不開視窗跑。"""
    out.mkdir(parents=True, exist_ok=True)
    (out / "layout.json").write_text(json.dumps(layout(result), ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "measured.json").unlink(missing_ok=True)                 # 免得這次沒跑完卻拿到上一次量的
    argv = ["--layout", str(out / "layout.json"), "--out", str(out), "--engine", engine, "--turntable", str(turntable), "--width", str(width),
            "--turn-width", str(turn_width), "--aspect", str(aspect), "--samples", str(samples)]
    argv += (["--subject", subject] if subject else []) + (["--render"] if render else []) + ([] if save_blend else ["--no-blend"])
    try:
        blender_live.run_script(blender, "blender_build", argv, session=session, log=out / "blender.log")
    except blender_live.LiveError as e:
        raise RuntimeError(str(e)) from e
    if not (out / "measured.json").exists():
        raise RuntimeError("Blender 跑完了，卻沒有量回位置（measured.json）。紀錄在 blender.log")
    measured = json.loads((out / "measured.json").read_text(encoding="utf-8"))
    return S.audit(measured, result["camera"])


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="一句話變成人像周圍的場景")
    ap.add_argument("text")
    ap.add_argument("--out", required=True)
    ap.add_argument("--subject-size", type=float, nargs=3, default=[0.45, 0.30, 0.60], metavar=("寬", "深", "高"))
    ap.add_argument("--blender")
    ap.add_argument("--subject", help="人像檔案（高斯潑濺 .ply 或 .glb）；不給就放一個替身")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--who", choices=["local", "claude"], default="local", help="誰來寫場景：local 是地端的語言模型，claude 是這台電腦上的 Claude Code")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ask = ask_model
    if a.who == "claude":
        import director
        ask = director.claude_writer()
    result = plan(a.text, a.subject_size, ask=ask)
    (out / "plan.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"模型改了 {result['rounds']} 輪，{'沒有問題' if result['ok'] else '還有問題'}")
    for n in result["notes"] + result.get("problems", []):
        print("  " + n)
    if a.blender:
        report = build(result, out, a.blender, a.subject, a.render)
        print("Blender 量回來：" + ("沒有問題" if report["ok"] else "；".join(S.explain(report))))
        return 0 if result["ok"] and report["ok"] else 1
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
