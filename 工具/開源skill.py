# -*- coding: utf-8 -*-
"""別人寫的 Skill 從這裡進來：固定版本、分風險等級、有人看過才採用。

python 工具/開源skill.py 檢查          下載清單上的每一個，重新分級，更新清單與網頁
python 工具/開源skill.py 看 <代號>      印出 SKILL.md 全文，給人讀
python 工具/開源skill.py 採用 <代號>    負責人看過同意後才跑；複製進 skills-open/，Agent 重啟後就看得到
python 工具/開源skill.py 退回 <代號>    拿掉，變回候選
python 工具/開源skill.py 頁面          只重做網頁（自己寫的 Skill 有增減時跑）

清單在 專案/LOCALLLM/skills-open/清單.json。要加新的：手動加一筆（repo、path、commit），再跑「檢查」。
風險等級怎麼分見 專案/LOCALLLM/agent/omnis_agent/skill_risk.py。
© 2026 Ming-An Chen. All rights reserved.
"""
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LLM = ROOT / "專案" / "LOCALLLM"
OPEN, MINE = LLM / "skills-open", LLM / "skills"
LIST, PAGE = OPEN / "清單.json", ROOT / "portal" / "content" / "LEARNING-02.js"
CACHE = Path(tempfile.gettempdir()) / "omnis-open-skills"
FREE = {"MIT", "Apache-2.0"}      # 可以複製進公開 repo 的授權，沒寫授權的不行
MAX = 200 * 1024 * 1024          # 一個 repo 壓縮檔的上限
sys.path.insert(0, str(LLM / "agent" / "omnis_agent"))
from skill_risk import LEVELS, assess  # noqa: E402


def repo_zip(repo: str, commit: str) -> zipfile.ZipFile:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit(f"{repo} 要寫成「作者/名稱」，commit 要寫完整 40 個字")
    f = CACHE / f"{repo.replace('/', '-')}-{commit}.zip"
    if not f.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"下載 {repo}@{commit[:7]}", flush=True)
        req = urllib.request.Request(f"https://codeload.github.com/{repo}/zip/{commit}", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read(MAX + 1)
        if len(data) > MAX:
            raise SystemExit(f"{repo} 太大，不下載")
        f.write_bytes(data)
    return zipfile.ZipFile(io.BytesIO(f.read_bytes()))


def unpack(item: dict, to: Path) -> Path:
    """只解出這個 skill 的資料夾。檔名自己組，不照壓縮檔裡的路徑寫，避免寫到外面去。"""
    z, out = repo_zip(item["repo"], item["commit"]), to / item["id"]
    head = f"{z.namelist()[0].split('/')[0]}/{item['path'].strip('/')}/"
    for n in z.namelist():
        rel = n[len(head):]
        if not n.startswith(head) or not rel or n.endswith("/"):
            continue
        parts = rel.split("/")
        if any(p in ("", ".", "..") or re.search(r'[\\:*?"<>|]', p) for p in parts):
            raise SystemExit(f"{item['id']} 裡有奇怪的檔名：{rel}")
        f = out.joinpath(*parts)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(z.read(n))
    if not (out / "SKILL.md").exists():
        raise SystemExit(f"{item['repo']} 的 {item['path']} 沒有 SKILL.md")
    return out


def stamp(folder: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(f.relative_to(folder).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def head_of(folder: Path) -> dict:
    """只要 name 與 description 兩欄，不為了這個裝 YAML 套件。"""
    m = re.match(r"^﻿?---\r?\n(.*?)\r?\n---", (folder / "SKILL.md").read_text(encoding="utf-8"), re.S)
    block = m[1] if m else ""
    d = re.search(r"^description:\s*(?:[>|][-+]?\s*\n)?(.*?)(?=^\w[\w-]*:|\Z)", block, re.S | re.M)
    return {"description": re.sub(r"\s+", " ", d[1]).strip().strip("\"'") if d else ""}


def license_name(repo: str) -> str:
    return f"LICENSE-{repo.replace('/', '-')}.txt"


def keep_license(item: dict, folder: Path) -> None:
    """MIT 與 Apache 都要求複製時附上授權全文。skill 自己沒附，就把那個 repo 的放在旁邊。"""
    if any(folder.glob("LICENSE*")):
        return
    z = repo_zip(item["repo"], item["commit"])
    top = z.namelist()[0].split("/")[0]
    name = next((n for n in z.namelist() if re.fullmatch(re.escape(top) + r"/LICENSE(\.\w+)?", n)), None)
    if not name:
        raise SystemExit(f"{item['repo']} 沒有附授權全文，不能複製進公開的 repo。")
    (OPEN / license_name(item["repo"])).write_bytes(z.read(name))


def tokens(folder: Path) -> str:
    """載入後大約吃掉多少上下文。地端模型只有 16K，太大的 skill 一載入就沒空間做事。"""
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    wide = sum(ord(c) > 0x2E80 for c in text)
    return f"約 {(wide + (len(text) - wide) / 3.5) / 1000:.1f}K token"


def load() -> dict:
    return json.loads(LIST.read_text(encoding="utf-8"))


def save(data: dict) -> None:
    rows = ",\n".join("    " + json.dumps(i, ensure_ascii=False) for i in data["清單"])
    LIST.write_text('{\n  "說明": %s,\n  "清單": [\n%s\n  ]\n}\n' % (json.dumps(data["說明"], ensure_ascii=False), rows), encoding="utf-8", newline="\n")


def check(data: dict) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for i in data["清單"]:
            folder = unpack(i, Path(tmp))
            i["風險"], i["原因"] = assess(folder)
            now, i["大小"] = stamp(folder), tokens(folder)
            if i["狀態"] == "已採用" and stamp(OPEN / i["id"]) != now:
                raise SystemExit(f"{i['id']} 採用後被改過，跟原作者的內容不一樣。先弄清楚是誰改的。")
            i["指紋"] = now
            print(f"  {i['風險']}  {i['狀態']}  {i['id']}（{i['大小']}，{i['授權']}）：{'、'.join(i['原因'])}")
    data["清單"].sort(key=lambda i: (LEVELS.index(i["風險"]), i["id"]))
    save(data)


def adopt(data: dict, item: dict) -> None:
    if item["授權"] not in FREE:
        raise SystemExit(f"{item['id']} 的授權是「{item['授權']}」，不能複製進公開的 repo。")
    with tempfile.TemporaryDirectory() as tmp:
        folder = unpack(item, Path(tmp))
        level, _ = assess(folder)
        if stamp(folder) != item.get("指紋") or level != item.get("風險"):
            raise SystemExit("內容或等級跟清單記的不一樣，先跑「檢查」再看一次。")
        keep_license(item, folder)
        shutil.rmtree(OPEN / item["id"], ignore_errors=True)
        shutil.copytree(folder, OPEN / item["id"])
    item["狀態"], item["採用"] = "已採用", dt.date.today().isoformat()
    save(data)
    print(f"已採用 {item['id']}（{item['風險']}風險）。" + ("" if item["風險"] == "低" else "預設是關的，管理者在 Agent 的工具箱打開。"))


def page(data: dict) -> None:
    mine = [(f.parent.name, head_of(f.parent), assess(f.parent)) for f in sorted(MINE.glob("*/SKILL.md"))]
    base = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/LOCALLLM/"
    own = [{"title": n, "path": ["實驗室自己寫的"], "status": "使用中", "risk": level, "size": tokens(MINE / n), "tags": why, "summary": h["description"], "url": f"{base}skills/{n}/SKILL.md"}
           for n, h, (level, why) in mine]
    names = {"低": "低風險：只有文字說明", "中": "中風險：會跑指令或附程式", "高": "高風險：會連外、裝套件或用到金鑰"}
    open_ = [{"title": i["id"], "path": [names[i["風險"]]], "status": i["狀態"], "source": i["repo"], "license": i["授權"], "size": i["大小"], "tags": i["原因"], "summary": i["用途"],
              "url": f"https://github.com/{i['repo']}/blob/{i['commit']}/{i['path']}/SKILL.md"} for i in data["清單"]]
    links = [{"label": "怎麼寫自己的 Skill", "url": base + "skills/omnis-new-tool/SKILL.md", "note": "一個資料夾加一份 SKILL.md，不用寫程式"},
             {"label": "怎麼採用別人的 Skill", "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/SkillsPlugin/README.md", "note": "固定版本、分級、負責人看過才進來"}]
    out = {"sections": [
        {"kind": "records", "label": "自己寫的", "hint": "放在 專案/LOCALLLM/skills，Agent 與 OpenCode 都用得到", "items": own},
        {"kind": "records", "label": "開源的", "hint": "候選代表還沒有人看過同意，現在用不到。點名稱看原文", "items": open_},
        {"kind": "links", "label": "說明", "items": links}]}
    PAGE.write_text("/* SKILLS / PLUGIN 包（LEARNING-02）。由 工具/開源skill.py 產生，不要直接改 */\n"
                    "window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};\n"
                    f'window.OMNIS_CONTENT["LEARNING-02"] = {json.dumps(out, ensure_ascii=False, indent=1)};\n', encoding="utf-8", newline="\n")
    print(f"網頁：自己寫的 {len(own)} 個、開源的 {len(open_)} 個")


def main(argv: list[str]) -> int:
    act, data = argv[0] if argv else "", load()
    item = next((i for i in data["清單"] if len(argv) > 1 and i["id"] == argv[1]), None)
    if act in ("看", "採用", "退回") and not item:
        print("清單上沒有這個代號。有的是：" + "、".join(i["id"] for i in data["清單"]))
        return 2
    if act == "檢查":
        check(data)
    elif act == "看":
        with tempfile.TemporaryDirectory() as tmp:
            folder = unpack(item, Path(tmp))
            level, why = assess(folder)
            print(f"{item['id']}　{level}風險（{'、'.join(why)}）　{item['repo']}　授權：{item['授權']}\n檔案：" +
                  "、".join(p.relative_to(folder).as_posix() for p in sorted(folder.rglob("*")) if p.is_file()) + "\n" + "─" * 40)
            print((folder / "SKILL.md").read_text(encoding="utf-8"))
        return 0
    elif act == "採用":
        adopt(data, item)
    elif act == "退回":
        shutil.rmtree(OPEN / item["id"], ignore_errors=True)
        item["狀態"] = "候選"
        item.pop("採用", None)
        save(data)
    elif act != "頁面":
        print(__doc__)
        return 2
    page(data)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
