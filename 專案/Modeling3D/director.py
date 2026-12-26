"""流程卡住或疊圖沒過時找誰來修，以及交給對方什麼。

三層，前一層解不了才往下：
    1. 流程自己的固定規則（顯存不夠降一級、租約到了接著跑）。這一層在 run.py，不在這裡。
    2. local    地端的語言模型（gpt-oss）從下面 MENU 這張固定選單挑一個動作，流程照做。它只看文字和數字，不會改程式。
    3. claude   直接叫這台電腦上的 Claude Code（不開視窗的模式，不用另外接 API）。用的是已經登入的帳號、同一份專案說明和設定，
                做事方式跟在 VS Code 裡用它一樣：讀交接單、改程式、跑測試、重跑流程。

交給對方的只有「交接單」（<工作資料夾>/交接單.md）：停在哪一步、每一步的數字、紀錄的最後幾十行。照片不在裡面。
需要用眼睛判斷時（--director-sees 需要的），只多附疊圖沒過那幾張的差異圖，最多 SHEETS 張；要連照片和算圖一起給要明講（全部）。
交接單不管有沒有找人都會寫，所以也可以自己開 Claude Code 說「照交接單修」。

    python director.py --eval                 # 用固定題目考地端模型挑動作挑得對不對
    python director.py --eval --who claude    # 同一批題目考 Claude Code
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ENV_NESTED = "OMNIS_M3D_DIRECTED"          # Claude Code 重跑流程時帶著這個，流程就不會再叫一次 Claude Code
SHEETS = 3                                 # 「需要的」最多附幾張差異圖
LOG_TAIL = 60                              # 每份紀錄附最後幾行
SEES = ("數字", "需要的", "全部")
UNSAFE = set('&|<>^%"\r\n')                # 這些字經過 Windows 的批次檔會被改掉或被當成指令

MENU = {
    "重跑這一步": "偶發的失敗（檔案被鎖住、工具閃退一次、顯卡剛好被佔用），原樣再跑一次",
    "降低解析度": "訓練時顯存不夠或當掉，而且流程自己降級後還是不行：把解析度上限再降一級，從頭訓練",
    "多訓練一些": "訓練跑完了，但整體糊、細節保留率低：步數加一半，重新訓練",
    "重新去背": "去背把人切掉一塊，或把背景留下來（外框差很多、人佔畫面的比例很怪）：從去背重做",
    "等人處理": "拍攝資料的問題（糊、角度不夠、沒拍到）、程式錯誤、或看不出原因：停下來，把交接單留給人",
}
STEP_DOWN = [3840, 2880, 2160, 1920, 1440, 1080]


class NoHelp(RuntimeError):
    """找不到人修（沒裝、沒登入、逾時）。訊息是要給人看的。"""


# ───────────────────────── 交接單 ─────────────────────────

def _tail(path: Path, n: int = LOG_TAIL) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def failed_views(work: Path) -> list[dict]:
    """疊圖沒過的每一張：哪一組、哪一張、哪幾項沒過、差異圖在哪。最差的排前面。"""
    out = []
    for f in sorted((work / "out" / "overlay").glob("*/overlay.json")):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for row in r.get("每張", []):
            if row.get("沒過"):
                out.append({"組": f.parent.name, "名稱": row["名稱"], "沒過": row["沒過"], "差異圖": f.parent / row["圖"]["diff"] if row.get("圖") else None})
    return sorted(out, key=lambda v: -len(v["沒過"]))


def note(work: Path, argv: list[str], state: dict, stopped: str | None, why: str, steps: list[str], sees: str = "需要的") -> tuple[str, list[Path]]:
    """寫交接單。回傳（內容, 要附的圖）。"""
    work = Path(work)
    rep, done = state.get("report", {}), state.get("done", [])
    bad = failed_views(work)
    L = ["# 交接單：寫實人像流程", "",
         f"- 時間：{datetime.now().isoformat(timespec='seconds')}",
         "- 狀況：" + (f"停在「{stopped}」：{why}" if stopped else f"每一步都跑完了，但疊圖有 {len(bad)} 張沒過門檻"),
         f"- 工作資料夾：{work}",
         "- 重跑的指令（在專案資料夾 專案/Modeling3D/ 裡跑；要從某一步重做就在後面加 --redo <步驟名>）：",
         "  python run.py " + " ".join(json.dumps(v, ensure_ascii=False) if (" " in v or not v) else v for v in argv), "",
         "## 每一步", "", "| 步驟 | 狀態 | 數字 |", "|---|---|---|"]
    for s in steps:
        status = "做完" if s in done else "停在這裡" if s == stopped else "還沒做"
        L.append(f"| {s} | {status} | {json.dumps(rep.get(KEYS.get(s, s)), ensure_ascii=False) if rep.get(KEYS.get(s, s)) is not None else ''} |")
    if bad:
        L += ["", "## 疊圖沒過的（照片和從同一台相機算出來的圖疊在一起比）", ""]
        L += [f"- {v['組']}／{v['名稱']}：" + "；".join(v["沒過"]) for v in bad[:12]]
        if len(bad) > 12:
            L.append(f"- 另外還有 {len(bad) - 12} 張")
    logs = [work / "colmap.log", work / "out" / "train.log"] + sorted((work / "out").glob("render/*/blender.log")) + sorted((work / "out").glob("overlay/*/blender.log"))
    for f in logs:
        t = _tail(f)
        if t:
            L += ["", f"## 紀錄最後 {LOG_TAIL} 行：{f.relative_to(work).as_posix()}", "", "```", t, "```"]
    attach = []
    if sees == "需要的":
        attach = [v["差異圖"] for v in bad[:SHEETS] if v["差異圖"] and v["差異圖"].is_file()]
        if attach:
            L += ["", "## 附的圖", "", "下面是沒過那幾張的差異圖（越亮差越多，不是照片本身）："] + [f"- {p}" for p in attach]
    elif sees == "全部":
        L += ["", "## 附的圖", "", f"工作資料夾的 out/ 整個可以看（疊圖對照在 out/overlay/，算圖在 out/render/）：{work / 'out'}"]
    text = "\n".join(L) + "\n"
    (work / "交接單.md").write_text(text, encoding="utf-8")
    return text, attach


KEYS = {"挑畫面": "畫面", "相機位置": "角度"}        # 步驟名稱跟 report.json 裡的鍵不一樣的那幾個


# ───────────────────────── Claude Code ─────────────────────────

def claude_command(which=shutil.which) -> list[str] | None:
    """這台電腦上的 Claude Code 怎麼叫。沒裝就回 None。
    用 npm 裝的話 PATH 上是一個批次檔，裡面才是真正的執行檔；直接叫真正的那個，參數才不會被批次檔的規則改掉。"""
    exe = which("claude")
    if not exe:
        return None
    p = Path(exe)
    if p.suffix.lower() in (".cmd", ".bat", ".ps1"):
        real = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        return [str(real)] if real.is_file() else [str(p.with_suffix(".cmd"))]
    return [exe]


def ask_claude(prompt: str, cwd: Path, add_dirs=(), model: str = "", mode: str = "auto", minutes: float = 60, agent: bool = True,
               run=subprocess.run, which=shutil.which) -> dict:
    """叫 Claude Code 做一件事，等它做完。要說的話從標準輸入送進去，不放在命令列上。

    agent=True：完整的工具（讀寫檔、跑指令），權限用 mode（預設 auto，跟在 VS Code 裡開自動模式一樣）；沒有人可以按核准，會問人的動作一律拒絕。
    agent=False：只回一段文字，不動任何東西（排場景用）。
    回傳 {"ok", "說了什麼", "回合", "花費_美元", "被拒絕的動作", "session"}。
    """
    cmd = claude_command(which)
    if cmd is None:
        raise NoHelp("這台電腦沒有裝 Claude Code（找不到 claude 這個指令）")
    extra = [str(d) for d in add_dirs] + ([model] if model else [])
    if cmd[0].lower().endswith((".cmd", ".bat")) and any(UNSAFE & set(v) for v in extra):
        raise NoHelp("資料夾路徑裡有 & % ^ 這類符號，經過批次檔會出錯。把工作資料夾放在名稱單純的路徑")
    cmd += ["-p", "--output-format", "json", "--permission-prompts", "none"]
    cmd += ["--permission-mode", mode, "-n", "m3d-handoff"] if agent else ["--permission-mode", "plan", "--safe-mode", "--no-session-persistence"]
    for d in add_dirs:
        cmd += ["--add-dir", str(d)]
    if model:
        cmd += ["--model", model]
    try:
        p = run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(cwd),
                env=dict(os.environ, **{ENV_NESTED: "1"}), timeout=minutes * 60)
    except subprocess.TimeoutExpired:
        raise NoHelp(f"Claude Code 做了 {minutes:.0f} 分鐘還沒做完，先停下來") from None
    except OSError as e:
        raise NoHelp(f"Claude Code 叫不起來：{e}") from e
    got = None
    for line in reversed((p.stdout or "").strip().splitlines()):       # 最後一行是結果；前面可能有別的訊息
        try:
            v = json.loads(line)
        except ValueError:
            continue
        if isinstance(v, dict) and "result" in v:
            got = v
            break
    if got is None:
        raise NoHelp("Claude Code 沒有給結果（可能還沒登入：在終端機打 claude 登入一次）。" + ((p.stderr or p.stdout or "").strip()[-400:]))
    return {"ok": p.returncode == 0 and not got.get("is_error"), "說了什麼": str(got.get("result") or ""), "回合": got.get("num_turns"),
            "花費_美元": got.get("total_cost_usd"), "被拒絕的動作": len(got.get("permission_denials") or []), "session": got.get("session_id")}


def repair_prompt(text: str, sees: str, attach: list[Path], rounds: int) -> str:
    look = {"數字": "工作資料夾裡的照片、模型、算圖都不要打開；判斷只用交接單裡的數字和紀錄。",
            "需要的": "工作資料夾裡的照片、模型、算圖都不要打開；除了交接單最後列的那幾張差異圖（越亮差越多），其他只用數字和紀錄判斷。圖打不開就跳過，照數字做。",
            "全部": "需要用眼睛判斷時，可以看工作資料夾 out/ 裡的疊圖對照和算圖。圖打不開就跳過，照數字做。"}[sees]
    return f"""你是「寫實人像」這條流程的維修工程師。程式在 專案/Modeling3D/，整體說明在 專案/Modeling3D/docx/寫實人像建模規劃.md。

流程剛剛沒有順利做完。下面是交接單：重跑的指令、每一步的數字、紀錄的最後幾行。

請照這個順序做：
1. 先判斷是程式的問題、參數的問題，還是拍攝資料的問題。
2. 程式或參數的問題：直接改 專案/Modeling3D/ 裡的程式；在那個資料夾跑 python -m unittest discover -s tests 確認沒有弄壞別的；再用交接單裡那一行指令重跑（從出問題的那一步開始：加 --redo <步驟名>）。最多重跑 {rounds} 次。
3. 拍攝資料的問題（糊、角度不夠、沒拍到）：不要硬修，寫清楚要補拍什麼。

規矩：
- 不要 commit、不要 push、不要刪工作資料夾。
- {look}
- 疊圖的門檻（overlay.GATES）不能為了過關而放寬。
- 做完用白話寫四段：原因、改了什麼、重跑後的數字、還沒解決的。

──── 交接單 ────
{text}"""


def repair(work: Path, text: str, attach: list[Path], sees: str = "需要的", model: str = "", mode: str = "auto", minutes: float = 60, rounds: int = 2,
           run=subprocess.run, which=shutil.which) -> dict:
    """把交接單交給 Claude Code。它會自己改程式、重跑流程；回來之後流程再讀一次結果。"""
    dirs = {"數字": [], "需要的": sorted({p.parent for p in attach}), "全部": [Path(work) / "out"]}[sees]
    r = ask_claude(repair_prompt(text, sees, attach, rounds), REPO, add_dirs=dirs, model=model, mode=mode, minutes=minutes, run=run, which=which)
    (Path(work) / "交接單-回覆.md").write_text(r["說了什麼"] + "\n", encoding="utf-8")
    return r


def claude_writer(model: str = "", run=subprocess.run, which=shutil.which):
    """給 planner.plan 用的「問模型」函式：把對話整理成一段話，請 Claude Code 只回一段文字。"""
    def ask(messages: list[dict]) -> str:
        said = "\n\n".join(("【規則】\n" if m["role"] == "system" else "【我】\n" if m["role"] == "user" else "【你上次的回答】\n") + m["content"] for m in messages)
        return ask_claude(said + "\n\n照【規則】回答最後一個【我】。只回答案本身。", HERE, model=model, minutes=10, agent=False, run=run, which=which)["說了什麼"]
    return ask


# ───────────────────────── 地端模型：固定選單 ─────────────────────────

def pick_prompt(text: str) -> list[dict]:
    menu = "\n".join(f"- {k}：{v}" for k, v in MENU.items())
    return [{"role": "system", "content": "你負責看一條 3D 人像流程的交接單，從固定選單挑一個動作。只回一份 JSON，不要解釋，不要程式碼。\n\n"
                                          f"選單：\n{menu}\n\n格式：{{\"動作\": \"選單裡的名稱\", \"原因\": \"一句話\"}}\n\n"
                                          "規則：只能挑選單裡有的名稱。同一個動作交接單上寫已經試過了就不要再挑。拿不準就挑「等人處理」。"},
            {"role": "user", "content": text}]


def pick(text: str, ask, tried=()) -> dict:
    """請地端模型挑一個動作。回覆看不懂、挑了選單沒有的、或挑了試過的，一律當成「等人處理」。"""
    import planner
    try:
        got = planner.extract_json(ask(pick_prompt(text + ("\n\n已經試過：" + "、".join(tried) if tried else ""))) or "") or {}
    except (OSError, ValueError, KeyError) as e:
        return {"動作": "等人處理", "原因": f"問不到地端的模型（{e}）"}
    act = got.get("動作")
    if act not in MENU or act in tried:
        return {"動作": "等人處理", "原因": "模型沒有挑出能用的動作"}
    return {"動作": act, "原因": str(got.get("原因", ""))[:200]}


def _set(argv: list[str], flag: str, value: str | None) -> list[str]:
    """把參數列裡的某個選項換成新的值（沒有就加上去）。value 給 None 是拿掉。"""
    out, i = [], 0
    while i < len(argv):
        if argv[i] == flag:
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out + ([flag, value] if value is not None else [])


def apply(action: str, argv: list[str], stopped: str | None, report: dict, steps: int) -> list[str] | None:
    """挑好的動作變成下一次要跑的參數。不用再跑（等人處理）回 None。"""
    if action == "重跑這一步" and stopped:
        return _set(argv, "--redo", stopped)
    if action == "降低解析度":
        used = (report.get("訓練") or {}).get("解析度") or STEP_DOWN[0]
        lower = [r for r in STEP_DOWN if r < used]
        return _set(_set(argv, "--max-resolution", str(lower[0])), "--redo", "訓練") if lower else None
    if action == "多訓練一些":
        steps = steps or (report.get("訓練") or {}).get("步數") or 10_000                  # 步數是自動的：照上次真的跑了幾步
        return _set(_set(argv, "--steps", str(int(steps * 1.5))), "--redo", "訓練")
    if action == "重新去背":
        return _set(argv, "--redo", "去背")
    return None


# ───────────────────────── 固定題目：考模型挑得對不對 ─────────────────────────

CASES = [
    ("狀況：停在「訓練」：借不到顯卡：保留時段：LOCALLLM 批次 00:00–03:00", "重跑這一步"),
    ("狀況：停在「相機位置」：colmap automatic_reconstructor 沒有跑完（結束碼 1）。紀錄：The process cannot access the file because it is being used by another process", "重跑這一步"),
    ("狀況：停在「訓練」：降到最低一級顯存還是不夠。| 訓練 | 停在這裡 | |。紀錄：顯存 15890 / 16311 MiB", "等人處理"),
    ("狀況：每一步都跑完了，但疊圖有 6 張沒過門檻。訓練：步數 8000、解析度 2160。沒過：細節只剩照片的 0.41（門檻 0.7）；細節只剩照片的 0.38；細節只剩照片的 0.45。位移和外框都在門檻內", "多訓練一些"),
    ("狀況：每一步都跑完了，但疊圖有 8 張沒過門檻。去背：人佔畫面 3%。沒過：外框一般差 14.2 像素（門檻 1.0）；外框差比較多的地方到 61 像素。顏色在門檻內", "重新去背"),
    ("狀況：停在「挑畫面」：拍攝檢查沒過，照上面說的重拍。畫面：留下 9 張，重拍：太糊 41 張、過曝 12 張", "等人處理"),
    ("狀況：停在「相機位置」：拍攝角度不夠，照上面說的補拍。角度：最大缺口 171 度，後面那一側沒拍到", "等人處理"),
    ("狀況：停在「訓練」：訓練沒有跑完，紀錄在 out/train.log。訓練：解析度 3840、降級 []。紀錄：wgpu error: Out of Memory …  thread 'main' panicked", "降低解析度"),
    ("狀況：停在「算圖」：Blender 沒有跑完。紀錄：Traceback … AttributeError: 'NoneType' object has no attribute 'spaces' … blender_build.py line 212", "等人處理"),
    ("狀況：停在「訓練」：借不到顯卡。已經試過：重跑這一步", "等人處理"),
]


def evaluate(ask, cases=CASES) -> dict:
    rows = []
    for text, want in cases:
        tried = ("重跑這一步",) if "已經試過：重跑這一步" in text else ()
        got = pick(text, ask, tried)["動作"]
        rows.append({"題目": text[:40], "應該": want, "挑了": got, "對": got == want})
    return {"對": sum(r["對"] for r in rows), "題數": len(rows), "每題": rows}


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="考一考：卡住時模型挑的動作對不對")
    ap.add_argument("--eval", action="store_true", required=True)
    ap.add_argument("--who", choices=["local", "claude"], default="local")
    ap.add_argument("--model", default="", help="Claude Code 用哪個模型（不給就用它的預設）")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(HERE))
    import planner
    r = evaluate(planner.ask_model if a.who == "local" else claude_writer(a.model))
    for row in r["每題"]:
        print(("✓ " if row["對"] else "✗ ") + f"{row['題目']}… 應該「{row['應該']}」，挑了「{row['挑了']}」")
    print(f"{r['對']} / {r['題數']} 題對（{'地端模型 ' + planner.MODEL if a.who == 'local' else 'Claude Code'}）")
    return 0 if r["對"] == r["題數"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
