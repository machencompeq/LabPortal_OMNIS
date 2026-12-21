# -*- coding: utf-8 -*-
"""產生 docs/專案總覽.html：一個檔看完應用進度、待辦、要決定的事、所有文件。

用法：python 工具/專案總覽.py        （需要 pip install markdown）
      python 工具/專案總覽.py --check 只檢查，不寫檔

資料來源：portal/apps.js（應用）、工具/專案總覽.json（進度、待辦、決定）、各 .md（文件內容）。
有 docx/ 或 docs/ 的文件沒登記、登記了卻不存在，都會停下來說是哪一個。
© 2026 Ming-An Chen. All rights reserved.
"""
import html as H
import json
import posixpath
import re
import subprocess
import sys
import urllib.parse
from importlib import import_module
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "專案總覽.html"
DESIGN = "../designs/omnis-ui/OMNIS介面前端設計.html"
STEPS = ["規劃", "介面", "實作", "測試", "上線"]
TONE = {"完成": "ok", "等你看": "wait", "進行中": "go", "未開始": "no", "現行": "ok", "說明": "ref"}
esc = H.escape


def read(path):
    return (ROOT / path).read_text(encoding="utf-8-sig")


def load_apps():
    """apps.js 是 JS 不是 JSON，只取需要的欄位。"""
    js = read("portal/apps.js")
    cats = dict(re.findall(r'^\s{2}([A-Z]+):\s*\{ label: "([^"]*)"', js, re.M))
    # 專案/README.md 的對照表：類型是「捷徑」的，程式在別的專案資料夾
    outside = {m[0]: m[1].startswith("捷徑") for m in re.findall(r"^\| ([A-Z]+-\d+) \|.*\| ([^|]+) \|$", read("專案/README.md"), re.M)}
    apps = []
    for block in re.split(r"\n\s*\{ id: ", js)[1:]:
        get = lambda k: (re.search(r'\b%s: "([^"]*)"' % k, block) or [None, ""])[1]
        apps.append({"id": re.match(r'"([^"]+)"', block)[1], "cat": get("cat"), "name": get("name"),
                     "status": get("status") or "規劃中",
                     "secret": "confidential: true" in block, "outside": outside.get(re.match(r'"([^"]+)"', block)[1], False)})
    return cats, apps


def check(data, apps):
    ids = {a["id"] for a in apps}
    listed = [d["檔"] for d in data["文件"]]
    tracked = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-co", "--exclude-standard", "*.md"],
                             cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").splitlines()
    need = [p for p in tracked if (ROOT / p).exists() and ("/docx/" in p or p.startswith("docs/"))]
    bad = ["沒登記的文件：" + p for p in need if p not in listed]
    bad += ["登記了但不存在：" + p for p in listed if not (ROOT / p).exists()]
    bad += ["登記兩次：" + p for p in set(listed) if listed.count(p) > 1]
    bad += ["待辦的應用不存在：" + t["應用"] for t in data["待辦"] if t["應用"] not in ids]
    bad += ["決定指到沒登記的文件：" + t["檔"] for t in data["決定"] if t["檔"] not in listed]
    bad += ["應用階段不存在：" + k for k in data["應用階段"] if k != "說明" and k not in ids]
    return bad


def render_doc(i, doc, index):
    """把一份 .md 轉成 HTML；連到其他登記文件的連結改成頁內跳轉。"""
    slug = lambda v, sep: "d%d-%s" % (i, re.sub(r"[^\w.-]+", "-", v).strip("-").lower())
    text = re.sub(r"(?:(?:GPU |Windows )?主機 )?`?DESKTOP-[A-Z0-9]+`?", "顯卡主機", read(doc["檔"]))  # 總覽不列電腦名稱
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "toc", "sane_lists"],
                             extension_configs={"toc": {"slugify": slug}})
    base = posixpath.dirname(doc["檔"])

    def link(m):
        href = H.unescape(m[1])
        if re.match(r"[a-z]+:", href):
            return 'href="%s" target="_blank" rel="noopener"' % esc(href)
        path, _, frag = urllib.parse.unquote(href).partition("#")
        if not path:
            return 'href="#doc-%d" data-at="%s"' % (i, esc(slug(frag, "-")))
        full = posixpath.normpath(posixpath.join(base, path))
        if full in index:
            return 'href="#doc-%d"' % index[full]
        return 'href="%s"' % esc(urllib.parse.quote(posixpath.relpath(full, "docs")))

    body = re.sub(r'href="([^"]*)"', link, body)
    body = body.replace("<table>", '<div class="tw"><table>').replace("</table>", "</table></div>")
    title = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
    return body, re.sub(r"<.*?>", "", title[1]) if title else Path(doc["檔"]).stem


def chip(text):
    return '<span class="chip %s">%s</span>' % (TONE.get(text, "no"), esc(text))


def build(data, cats, apps):
    docs = data["文件"]
    for d in docs:
        if d.get("自動"):   # 施工單的進度直接問檢查工具，不靠人改數字
            d["完成"], d["共"] = import_module("照圖檢查").progress()
    index = {d["檔"]: i for i, d in enumerate(docs)}
    names = {a["id"]: a["name"] for a in apps}
    for i, d in enumerate(docs):
        d["html"], title = render_doc(i, d, index)
        d["title"] = d.get("名") or title

    # 應用進度
    rows = []
    for cat, label in cats.items():
        rows.append('<h3>%s</h3><div class="apps">' % esc(label))
        for a in (x for x in apps if x["cat"] == cat):
            st = data["應用階段"].get(a["id"])
            steps = st["步驟"] if st else None
            now = st["現在"] if st else "機密，進度不列在這裡" if a["secret"] else (
                {"運作中": "已上線", "開發中": "開發中"}.get(a["status"], "" if a["outside"] else "還沒寫規劃")
                + ("，在自己的專案資料夾" if a["outside"] else "")).lstrip("，")
            bar = "".join('<li class="%s"><span class="sr">%s：%s</span></li>' % (TONE[s], STEPS[k], s)
                          for k, s in enumerate(steps)) if steps else ""
            rows.append('<div class="app" data-s="%s"><span class="nm"><b>%s</b><small>%s</small></span>%s<span class="now">%s</span>%s</div>' % (
                esc(a["status"]), esc(a["name"]), a["id"],
                '<ol class="steps">%s</ol>' % bar if steps else '<span class="steps none"></span>',
                esc(now), '<span class="chip %s">%s</span>' % ({"運作中": "ok", "開發中": "go"}.get(a["status"], "no"), esc(a["status"]))))
        rows.append("</div>")

    # 還沒做的系統：依五步的進度自動分堆，不另外手寫清單
    piles = {"還沒開始": ("no", []), "規劃好，等你看設計": ("wait", []), "做了一部分": ("go", [])}
    elsewhere, secret = [], 0
    for a in apps:
        st = data["應用階段"].get(a["id"])
        if a["secret"]:
            secret += 1
        elif st:
            s = st["步驟"]
            if s.count("完成") < len(s):
                key = "做了一部分" if s[2] != "未開始" else "規劃好，等你看設計" if s[0] == "完成" else "還沒開始"
                piles[key][1].append((a, st["現在"]))
        elif a["outside"]:
            elsewhere.append(a["name"])
        elif a["status"] != "運作中":
            piles["還沒開始"][1].append((a, "只有資料夾，還沒寫規劃"))
    left = "".join('<div class="pile %s"><h3>%s<span>%d</span></h3><ul>%s</ul></div>' % (
        tone, esc(k), len(v), "".join('<li><b>%s <small>%s</small></b><span>%s</span></li>' % (
            esc(a["name"]), a["id"], esc(now)) for a, now in v)) for k, (tone, v) in piles.items())
    left_note = "另有 %d 個在自己的專案資料夾（%s），不在這裡追；%d 個機密應用不列。" % (
        len(elsewhere), "、".join(elsewhere), secret)
    left_n = sum(len(v) for _, v in piles.values())

    todo = "".join('<tr data-w="%s"><td><b>%s</b></td><td>%s%s</td><td>%s</td><td>%s</td></tr>' % (
        esc(t["誰"]), esc(t["誰"]), esc(t["做"]),
        '<small class="hold">要等：%s</small>' % esc(t["等"]) if t.get("等") else "",
        esc(names[t["應用"]]), esc(t["完成"])) for t in data["待辦"])
    who = list(dict.fromkeys(t["誰"] for t in data["待辦"]))
    filt = '<button type="button" aria-pressed="true" data-w="">全部 %d</button>' % len(data["待辦"]) + "".join(
        '<button type="button" aria-pressed="false" data-w="%s">%s %d</button>' % (esc(w), esc(w), sum(t["誰"] == w for t in data["待辦"])) for w in who)
    decide = "".join('<li><b>%s</b><span>建議：%s</span><a href="#doc-%d">%s</a></li>' % (
        esc(t["題"]), esc(t["建議"]), index[t["檔"]], esc(docs[index[t["檔"]]]["title"])) for t in data["決定"])

    # 文件進度表與左側目錄
    groups = list(dict.fromkeys(d["組"] for d in docs))
    table, nav = [], []
    for g in groups:
        table.append('<tr class="g"><th colspan="4" scope="colgroup">%s</th></tr>' % esc(g))
        nav.append('<h2>%s</h2><ul>' % esc(g))
        for i, d in enumerate(docs):
            if d["組"] != g:
                continue
            meter = ('<span class="meter"><i style="width:%d%%"></i></span><small>%d／%d %s</small>' % (
                round(100 * d["完成"] / d["共"]), d["完成"], d["共"], esc(d["單位"]))) if "共" in d else ""
            table.append('<tr><td><a href="#doc-%d">%s</a></td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                i, esc(d["title"]), chip(d["狀態"]), meter, esc(d.get("下一步", ""))))
            nav.append('<li><a href="#doc-%d"><i class="dot %s"></i>%s</a></li>' % (i, TONE[d["狀態"]], esc(d["title"])))
        nav.append("</ul>")
    arts = "".join('<article class="view doc" id="doc-%d" hidden><p class="src">%s　%s</p>%s</article>' % (
        i, chip(d["狀態"]), esc(d["檔"]), d["html"]) for i, d in enumerate(docs))

    live = sum(a["status"] == "運作中" for a in apps)
    wait = sum(d["狀態"] == "等你看" for d in docs)
    mine = sum(t["誰"] == "你" for t in data["待辦"])
    page = TEMPLATE
    for key, val in {
        "@@更新@@": esc(data["更新"]), "@@設計@@": urllib.parse.quote(DESIGN), "@@目錄@@": "".join(nav),
        "@@上線@@": str(live), "@@應用數@@": str(len(apps)), "@@等看@@": str(wait), "@@你的@@": str(mine),
        "@@決定數@@": str(len(data["決定"])), "@@文件數@@": str(len(docs)), "@@應用@@": "".join(rows),
        "@@還沒做@@": left, "@@還沒做說明@@": esc(left_note), "@@還沒做數@@": str(left_n),
        "@@篩選@@": filt, "@@待辦@@": todo, "@@決定@@": decide, "@@文件表@@": "".join(table), "@@全文@@": arts,
    }.items():
        page = page.replace(key, val)
    return page


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OMNIS 專案總覽</title>
<!-- © 2026 Ming-An Chen. All rights reserved. 由 工具/專案總覽.py 產生，不要直接改這個檔 -->
<style>
:root { --bg:#F7F8FA; --panel:#FFF; --ink:#1A222C; --soft:#55606C; --rule:#E1E5EA; --accent:#0E7C86; --tint:#E3F2F3;
  --ok:#1F7A5C; --okbg:#E2F2EB; --wait:#9A4F08; --waitbg:#FCEEDC; --go:#2F5F9E; --gobg:#E5EDF8; --no:#55606C; --nobg:#ECEFF2; }
* { box-sizing:border-box; }
[hidden] { display:none !important; }
html { scroll-padding-top:20px; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.7 "IBM Plex Sans","Noto Sans TC","Microsoft JhengHei",system-ui,sans-serif; font-variant-numeric:tabular-nums; }
a { color:var(--accent); }
:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
.sr { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }
.shell { display:grid; grid-template-columns:288px minmax(0,1fr); }
nav { position:sticky; top:0; height:100vh; overflow:auto; background:var(--panel); border-right:1px solid var(--rule); padding:22px 14px 40px; }
nav .brand { font-size:19px; font-weight:700; padding:0 10px; }
nav .upd { font-size:13px; color:var(--soft); padding:0 10px 14px; }
nav input { width:100%; min-height:44px; border:1px solid #8A95A1; border-radius:8px; padding:8px 12px; font:inherit; background:var(--panel); color:inherit; }
nav h2 { font-size:13px; font-weight:600; color:var(--soft); margin:18px 10px 4px; }
nav ul { list-style:none; margin:0; padding:0; }
nav li a { display:flex; align-items:center; gap:9px; padding:7px 10px; border-radius:8px; color:var(--ink); text-decoration:none; font-size:15px; line-height:1.45; }
nav li a:hover { background:var(--tint); }
nav li a[aria-current] { background:var(--accent); color:#fff; }
.dot { flex:none; width:9px; height:9px; border-radius:50%; background:var(--no); }
.dot.ok { background:var(--ok); } .dot.wait { background:#E08A1E; } .dot.go { background:var(--go); } .dot.ref { background:none; border:1.5px solid #8A95A1; }
nav a[aria-current] .dot { box-shadow:0 0 0 2px #fff; }
main { min-width:0; padding:34px clamp(16px,4vw,60px) 90px; }
.view { max-width:1080px; margin:0 auto; }
h1 { font-size:30px; line-height:1.3; margin:0 0 6px; }
.lead { color:var(--soft); margin:0 0 22px; }
section { margin-top:44px; }
section > h2 { font-size:22px; margin:0 0 4px; }
section > h3 { font-size:15px; color:var(--soft); font-weight:600; margin:20px 0 6px; }
.hint { color:var(--soft); font-size:15px; margin:0 0 12px; }
.top { display:grid; grid-template-columns:1.5fr 1fr 1fr 1fr; gap:14px; }
.top a { display:flex; flex-direction:column; justify-content:space-between; gap:6px; text-decoration:none; color:var(--ink); background:var(--panel); border:1px solid var(--rule); border-radius:12px; padding:16px 18px; transition:border-color .18s; }
.top a:hover { border-color:var(--accent); }
.top b { font-size:34px; line-height:1.1; font-weight:600; } .top b small { font-size:17px; color:var(--soft); font-weight:400; }
.top .design { background:#123B40; color:#fff; border-color:#123B40; } .top .design b { font-size:21px; line-height:1.35; } .top .design span { color:#CDE5E7; }
.apps, .tw, .decide { background:var(--panel); border:1px solid var(--rule); border-radius:12px; }
.app { display:grid; grid-template-columns:minmax(0,1.15fr) 190px minmax(0,1.5fr) 76px; gap:18px; align-items:center; padding:11px 18px; }
.app + .app { border-top:1px solid var(--rule); }
.nm b { display:block; font-weight:600; line-height:1.4; } .nm small { color:var(--soft); font-size:13px; }
.now { font-size:15px; color:var(--soft); line-height:1.5; }
.steps { display:grid; grid-template-columns:repeat(5,1fr); gap:4px; list-style:none; margin:0; padding:0; }
.steps li { height:12px; border-radius:3px; background:#DDE2E7; position:relative; }
.steps li.ok { background:var(--ok); } .steps li.go { background:repeating-linear-gradient(135deg,#7FA3D4 0 4px,#C5D6EC 4px 8px); } .steps li.wait { background:#E08A1E; }
.key { display:flex; flex-wrap:wrap; gap:6px 20px; font-size:14px; color:var(--soft); margin:0 0 4px; }
.key i { display:inline-block; width:22px; height:11px; border-radius:3px; margin-right:7px; background:#DDE2E7; }
.key .ok { background:var(--ok); } .key .wait { background:#E08A1E; } .key .go { background:repeating-linear-gradient(135deg,#7FA3D4 0 4px,#C5D6EC 4px 8px); }
.chip { display:inline-block; white-space:nowrap; font-size:13px; line-height:1.5; padding:2px 10px; border-radius:99px; background:var(--nobg); color:var(--no); justify-self:start; }
.chip.ok { background:var(--okbg); color:var(--ok); } .chip.wait { background:var(--waitbg); color:var(--wait); } .chip.go { background:var(--gobg); color:var(--go); }
.filter { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 12px; }
.filter button { min-height:44px; font:inherit; font-size:15px; padding:6px 16px; border-radius:99px; border:1px solid #8A95A1; background:var(--panel); color:var(--ink); cursor:pointer; }
.filter button[aria-pressed=true] { background:var(--ink); color:#fff; border-color:var(--ink); }
.tw { overflow-x:auto; }
table { border-collapse:collapse; width:100%; font-size:15px; line-height:1.6; }
th, td { text-align:left; vertical-align:top; padding:10px 18px; border-top:1px solid var(--rule); }
thead th, table tr:first-child > th { border-top:0; font-size:14px; color:var(--soft); font-weight:600; white-space:nowrap; }
tr.g th { background:var(--bg); font-size:14px; color:var(--soft); }
.hold { display:block; color:var(--wait); font-size:14px; }
.meter { display:block; width:130px; height:8px; border-radius:4px; background:#DDE2E7; overflow:hidden; margin:8px 0 3px; } .meter i { display:block; height:100%; background:var(--ok); }
td small { color:var(--soft); font-size:13px; }
.decide { margin:0; padding:0; list-style:none; } .decide li { display:grid; gap:2px; padding:13px 18px; } .decide li + li { border-top:1px solid var(--rule); } .decide span { color:var(--soft); } .decide a { font-size:14px; justify-self:start; }
.doc { background:var(--panel); border:1px solid var(--rule); border-radius:12px; padding:26px clamp(18px,4vw,48px) 44px; max-width:960px; overflow-wrap:anywhere; }
.doc .src { font-size:14px; color:var(--soft); margin:0 0 14px; }
.doc h1 { font-size:27px; } .doc h2 { font-size:21px; margin:38px 0 10px; padding-top:20px; border-top:1px solid var(--rule); } .doc h3 { font-size:17px; margin:26px 0 8px; }
.doc p, .doc li { max-width:74ch; }
.doc .tw { margin:12px 0 18px; border-radius:8px; } .doc th, .doc td { padding:8px 14px; min-width:84px; }
.doc blockquote { margin:12px 0; padding:8px 16px; background:var(--tint); border-radius:8px; } .doc blockquote p { margin:4px 0; }
.doc code { font-family:Consolas,ui-monospace,monospace; font-size:.9em; background:#EFF2F5; padding:1px 5px; border-radius:4px; }
.doc pre { background:#EFF2F5; padding:14px 16px; border-radius:8px; overflow-x:auto; line-height:1.5; } .doc pre code { background:none; padding:0; overflow-wrap:normal; }
.doc hr { display:none; } .doc img { max-width:100%; }
.piles { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; align-items:start; }
.pile { background:var(--panel); border:1px solid var(--rule); border-top:4px solid var(--no); border-radius:12px; }
.pile.wait { border-top-color:#E08A1E; } .pile.go { border-top-color:var(--go); }
.pile h3 { display:flex; justify-content:space-between; align-items:baseline; font-size:16px; margin:0; padding:12px 18px 8px; }
.pile h3 span { font-size:24px; font-weight:600; color:var(--soft); }
.pile ul { list-style:none; margin:0; padding:0; }
.pile li { padding:9px 18px; border-top:1px solid var(--rule); }
.pile li b { display:block; font-weight:600; line-height:1.4; } .pile li b small { color:var(--soft); font-size:13px; font-weight:400; white-space:nowrap; }
.pile li span { display:block; color:var(--soft); font-size:14px; line-height:1.5; }
.bar { display:none; } .foot { max-width:1080px; margin:36px auto 0; color:var(--soft); font-size:13px; }
@media (max-width:980px) {
  .shell { display:block; }
  .bar { display:flex; align-items:center; gap:12px; position:sticky; top:0; z-index:5; background:var(--panel); border-bottom:1px solid var(--rule); padding:6px 14px; font-weight:600; }
  .bar button { min-height:44px; font:inherit; padding:6px 16px; border:1px solid #8A95A1; border-radius:8px; background:var(--panel); color:var(--ink); }
  nav { display:none; position:fixed; inset:57px 0 0 0; height:auto; z-index:6; border:0; } nav.open { display:block; }
  nav li a { min-height:44px; } html { scroll-padding-top:70px; }
  .top { grid-template-columns:1fr 1fr 1fr; } .top .design { grid-column:1/-1; } .piles { grid-template-columns:1fr; }
  .app { grid-template-columns:minmax(0,1fr) auto; gap:6px 12px; } .app .nm { order:1; } .app .chip { order:2; } .app .steps { order:3; grid-column:1/-1; } .app .now { order:4; grid-column:1/-1; } .steps.none { display:none; }
}
@media (max-width:640px) {
  main { padding-top:22px; } h1 { font-size:25px; } .top { gap:10px; } .top a { padding:12px; } .top b { font-size:27px; } .top span { font-size:14px; line-height:1.4; }
  .flat thead { display:none; } .flat, .flat tbody, .flat tr, .flat td { display:block; } .flat td { border:0; padding:2px 16px; } .flat tr { border-top:1px solid var(--rule); padding:11px 0; } .flat tr:first-child, .flat tr.g { border-top:0; } .flat tr.g { padding:0; } .flat tr.g th { display:block; padding:8px 16px; } .flat td:empty { display:none; } .flat td[data-l]::before { content:attr(data-l); color:var(--soft); font-size:13px; }
}
@media (prefers-reduced-motion:reduce) { * { transition:none !important; } }
@media print { nav, .bar, .filter { display:none !important; } .shell { display:block; } }
</style>
</head>
<body>
<div class="bar"><button type="button" id="menu" aria-expanded="false" aria-controls="nav">目錄</button>OMNIS 專案總覽</div>
<div class="shell">
<nav id="nav" aria-label="目錄">
  <div class="brand">OMNIS 專案總覽</div>
  <div class="upd">更新：@@更新@@</div>
  <input id="q" type="search" placeholder="搜尋文件內容" aria-label="搜尋文件內容">
  <p id="none" class="upd" hidden style="padding-top:12px">找不到，換個詞試試。</p>
  <div data-home><h2>總覽</h2><ul>
    <li><a href="#home">專案現況</a></li><li><a href="#left">還沒做的系統</a></li><li><a href="#apps">應用進度</a></li><li><a href="#todo">待辦</a></li><li><a href="#decide">要你決定</a></li><li><a href="#docs">文件進度</a></li>
    <li><a href="@@設計@@" target="_blank">介面設計（另開）</a></li>
  </ul></div>
  <div id="list">@@目錄@@</div>
</nav>
<main id="main">
<div class="view" id="home">
  <h1>專案現況</h1>
  <p class="lead">應用、待辦、文件都在這一頁。介面設計在另一個檔案。</p>
  <div class="top">
    <a class="design" href="@@設計@@" target="_blank"><b>打開介面設計</b><span>@@等看@@ 份規劃等你看完設計才會開始寫</span></a>
    <a href="#todo"><b>@@你的@@</b><span>件事要你做</span></a>
    <a href="#decide"><b>@@決定數@@</b><span>題要你決定</span></a>
    <a href="#apps"><b>@@上線@@<small>／@@應用數@@</small></b><span>個應用已上線</span></a>
  </div>
  <section id="left"><h2>還沒做的系統</h2><p class="hint">共 @@還沒做數@@ 個，依進度分三堆，從應用進度自動算出來。</p>
    <div class="piles">@@還沒做@@</div><p class="hint" style="margin-top:10px">@@還沒做說明@@</p>
  </section>
  <section id="todo"><h2>待辦</h2><p class="hint">從上往下做。</p>
    <div class="filter" role="group" aria-label="誰要做">@@篩選@@</div>
    <div class="tw"><table class="flat"><thead><tr><th>誰</th><th>做什麼</th><th>應用</th><th>怎樣算完成</th></tr></thead><tbody id="rows">@@待辦@@</tbody></table></div>
  </section>
  <section id="decide"><h2>要你決定</h2><p class="hint">沒有特別意見就照建議做。</p><ul class="decide">@@決定@@</ul></section>
  <section id="apps"><h2>應用進度</h2><p class="hint">五格依序是規劃、介面、實作、測試、上線。沒有五格的應用，右邊有寫原因。</p>
    <p class="key"><span><i class="ok"></i>完成</span><span><i class="wait"></i>等你看</span><span><i class="go"></i>進行中</span><span><i></i>未開始</span></p>
    @@應用@@
  </section>
  <section id="docs"><h2>文件進度</h2><p class="hint">共 @@文件數@@ 份，點名稱直接看全文。</p>
    <div class="tw"><table class="flat"><thead><tr><th>文件</th><th>狀態</th><th>進度</th><th>下一步</th></tr></thead><tbody>@@文件表@@</tbody></table></div>
  </section>
</div>
@@全文@@
<p class="foot">© 2026 Ming-An Chen. All rights reserved.　改內容請改原本的 .md 或 工具/專案總覽.json，再跑 python 工具/專案總覽.py。</p>
</main>
</div>
<script>
(function () {
  var $ = function (s) { return document.querySelector(s); }, all = function (s) { return [].slice.call(document.querySelectorAll(s)); };
  var nav = $('#nav'), menu = $('#menu'), views = all('.view'), links = all('#nav li a[href^="#"]'), at = null;
  function close() { nav.classList.remove('open'); menu.setAttribute('aria-expanded', 'false'); }
  function go() {
    var id = decodeURIComponent(location.hash.slice(1)) || 'home', el = document.getElementById(id) || $('#home');
    var view = el.closest('.view') || $('#home');
    views.forEach(function (v) { v.hidden = v !== view; });
    links.forEach(function (a) { if (a.getAttribute('href') === '#' + el.id) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    var target = at && document.getElementById(at); at = null;
    if (target) target.scrollIntoView(); else if (el === view) scrollTo(0, 0); else el.scrollIntoView();
    var h = view.querySelector('h1'); document.title = (view.id === 'home' ? '' : (h ? h.textContent : '') + '｜') + 'OMNIS 專案總覽';
    close();
  }
  addEventListener('hashchange', go);
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]'); if (!a) return;
    at = a.dataset.at || null;
    if (a.getAttribute('href') === location.hash) { e.preventDefault(); go(); }
  });
  menu.addEventListener('click', function () { menu.setAttribute('aria-expanded', String(nav.classList.toggle('open'))); });
  addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
  var text = {}; views.forEach(function (v) { text['#' + v.id] = v.textContent.toLowerCase(); });
  $('#q').addEventListener('input', function () {
    var t = this.value.trim().toLowerCase(), hit = 0; $('[data-home]').hidden = !!t;
    all('#list ul').forEach(function (ul) {
      var n = 0; [].forEach.call(ul.children, function (li) { var a = li.firstElementChild, ok = !t || (a.textContent.toLowerCase() + text[a.getAttribute('href')]).indexOf(t) >= 0; li.hidden = !ok; n += ok; });
      ul.hidden = ul.previousElementSibling.hidden = !n; hit += n;
    });
    $('#none').hidden = !!hit;
  });
  all('.filter button').forEach(function (b) { b.addEventListener('click', function () {
    all('.filter button').forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); });
    all('#rows tr').forEach(function (r) { r.hidden = !!b.dataset.w && r.dataset.w !== b.dataset.w; });
  }); });
  all('#rows tr').forEach(function (r) { r.lastElementChild.dataset.l = '完成標準：'; });
  go();
})();
</script>
</body>
</html>
"""


def main():
    data = json.loads(read("工具/專案總覽.json"))
    cats, apps = load_apps()
    bad = check(data, apps)
    if bad:
        print("\n".join(bad))
        return 1
    page = build(data, cats, apps)
    if "--check" not in sys.argv:
        OUT.write_text(page, encoding="utf-8", newline="\n")
        print("寫好了：docs/專案總覽.html，%d 個應用、%d 份文件、%d 件待辦" % (len(apps), len(data["文件"]), len(data["待辦"])))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
