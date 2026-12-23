# -*- coding: utf-8 -*-
"""產生 docs/專案總覽.html：一個檔看完應用進度、待辦、要決定的事、所有文件。

用法：python 工具/專案總覽.py        （需要 pip install markdown）
      python 工具/專案總覽.py --check 只檢查，不寫檔

資料來源：portal/apps.js（應用）、工具/專案總覽.json（進度、待辦、決定、開發紀錄）、各 .md（文件內容）。
有 docx/ 或 docs/ 的文件沒登記、登記了卻不存在，都會停下來說是哪一個。
© 2026 Ming-An Chen. All rights reserved.
"""
import hashlib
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
LOG_KINDS = ("做了", "驗證", "還沒做", "決定", "環境")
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
    days = [d["日"] for d in data.get("紀錄", [])]
    bad += ["紀錄要新的在上、一天一筆：" + "、".join(days) for _ in [0] if days != sorted(set(days), reverse=True)]
    bad += ["紀錄的分類只能是%s：%s" % ("、".join(LOG_KINDS), k) for d in data.get("紀錄", []) for k in d if k != "日" and k not in LOG_KINDS]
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


# ── 系統架構流向圖：資料在 專案總覽.json 的「架構」，這裡只排版 ──────────────
NODE_W, NODE_H, PITCH, LANE_W, ARCH_TOP, ARCH_BOTTOM = 226, 74, 94, 262, 64, 54
ARCH_TONE = {"上線": "ok", "進行中": "go", "未開始": "no", "外部": "ext"}
APP_TONE = {"運作中": "上線", "開發中": "進行中", "規劃中": "未開始"}
SHADES = {   # 亮面高光、亮面、正面、正面暗部
    "ok": ("#9FDDE1", "#3FA7AE", "#13858F", "#075760"), "go": ("#C7DAF3", "#7FA6DF", "#3566A6", "#1F4475"),
    "no": ("#E6EAEE", "#C1C8CF", "#A3ACB5", "#737D88"), "ext": ("#EFE4D1", "#CDB893", "#B0956B", "#7F6846"),
}
ICONS = {
    # 56×56 的立體小圖，顏色吃 .node 的 CSS 變數：--a 亮面、--b 正面、--c 暗面、--d 細節
    "server": '<path d="M10 20 18 12h30v28l-8 8H10z" style="fill:var(--c)"/><rect x="10" y="20" width="30" height="28" rx="3" style="fill:var(--b)"/>'
              '<path d="M10 20 18 12h30l-8 8z" style="fill:var(--a)"/><path d="M40 20l8-8v28l-8 8z" style="fill:var(--c)"/>'
              '<rect x="14" y="25" width="22" height="5" rx="1.5" style="fill:var(--d)"/><rect x="14" y="33" width="22" height="5" rx="1.5" style="fill:var(--d)"/>'
              '<rect x="14" y="41" width="22" height="4" rx="1.5" style="fill:var(--d)"/><circle cx="33" cy="27.5" r="1.3" fill="#9BE7B0"/><circle cx="33" cy="35.5" r="1.3" fill="#9BE7B0"/>',
    "db": '<path d="M8 20v18c0 4.4 9 8 20 8s20-3.6 20-8V20z" style="fill:var(--b)"/><path d="M8 20v18c0 4.4 9 8 20 8V28c-11 0-20-3.6-20-8z" style="fill:var(--c)" opacity=".55"/>'
          '<ellipse cx="28" cy="20" rx="20" ry="8" style="fill:var(--a)"/><ellipse cx="28" cy="20" rx="14" ry="4.6" style="fill:var(--d)" opacity=".5"/>'
          '<path d="M8 29c0 4.4 9 8 20 8s20-3.6 20-8" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.5"/>',
    "router": '<ellipse cx="28" cy="36" rx="22" ry="9" style="fill:var(--c)"/><path d="M6 26v10c0 5 9.8 9 22 9s22-4 22-9V26z" style="fill:var(--b)"/>'
              '<ellipse cx="28" cy="26" rx="22" ry="9" style="fill:var(--a)"/>'
              '<path d="M17 26h22m-5-3.5 5 3.5-5 3.5M22 22.5 17 26l5 3.5" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
    "gpu": '<path d="M8 18 14 12h34v26l-6 6H8z" style="fill:var(--c)"/><rect x="8" y="18" width="34" height="26" rx="2" style="fill:var(--b)"/><path d="M8 18l6-6h34l-6 6z" style="fill:var(--a)"/>'
           '<path d="M42 18l6-6v26l-6 6z" style="fill:var(--c)"/><circle cx="21" cy="31" r="8" style="fill:var(--d)"/><circle cx="21" cy="31" r="5" style="fill:var(--b)"/>'
           '<path d="M21 26v10M16 31h10" stroke="#fff" stroke-opacity=".7" stroke-width="1.6"/><rect x="32" y="24" width="7" height="14" rx="1" style="fill:var(--d)"/>'
           '<rect x="10" y="46" width="22" height="3" rx="1" style="fill:var(--c)"/>',
    "cloud": '<path d="M17 42a9 9 0 0 1-1.5-17.9A12 12 0 0 1 38 20a9 9 0 0 1 3 17.5c-1.5.5-2.5.5-4 .5z" style="fill:var(--b)"/>'
             '<path d="M17 42a9 9 0 0 1-1.5-17.9A12 12 0 0 1 38 20c-10 0-15 6-19 14-1 3-2 6-2 8z" style="fill:var(--a)" opacity=".9"/>'
             '<path d="M20 30c5-2 11-2 16 0M20 35c5 2 11 2 16 0" fill="none" stroke="#fff" stroke-opacity=".6" stroke-width="1.5" stroke-linecap="round"/>',
    "phone": '<rect x="17" y="6" width="24" height="44" rx="5" style="fill:var(--b)"/><rect x="19.5" y="9" width="19" height="38" rx="3" fill="#10161C"/>'
             '<circle cx="29" cy="40" r="3.2" fill="#E5484D"/><path d="M23 26v4m3-7v10m3-13v16m3-12v8m3-6v4" stroke="#8FE3EC" stroke-width="1.6" stroke-linecap="round"/>',
    "people": '<circle cx="20" cy="18" r="7" style="fill:var(--a)"/><path d="M6 44c0-9 6-14 14-14s14 5 14 14z" style="fill:var(--b)"/>'
              '<circle cx="38" cy="20" r="6" style="fill:var(--c)"/><path d="M30 44c1-7 4-11 8-12 7 0 12 5 12 12z" style="fill:var(--c)"/>',
    "person": '<circle cx="28" cy="17" r="8" style="fill:var(--a)"/><path d="M12 46c0-10 7-16 16-16s16 6 16 16z" style="fill:var(--b)"/>'
              '<path d="M28 30c-4 0-7 1-10 3l10 13 10-13c-3-2-6-3-10-3z" style="fill:var(--d)"/>',
}


def render_arch(arch, apps):
    status = {a["id"]: a["status"] for a in apps}
    nodes = {n["代號"]: dict(n) for n in arch["節點"]}
    lanes = {}
    for n in nodes.values():
        n["狀態"] = n.get("狀態") or APP_TONE[status[n["應用"]]]
        lanes.setdefault(n["欄"], []).append(n)
    shot = scene_shot(scene_spec(arch, nodes))
    if shot:
        return render_scene(arch, nodes, shot)
    deep = max(len(v) for v in lanes.values())
    height = ARCH_TOP + deep * PITCH + ARCH_BOTTOM
    for lane, items in lanes.items():
        y0 = ARCH_TOP + (deep - len(items)) * PITCH / 2 + (PITCH - NODE_H) / 2
        for k, n in enumerate(items):
            n["x"], n["y"] = 24 + lane * LANE_W, y0 + k * PITCH
    width = 24 + len(arch["欄"]) * LANE_W - (LANE_W - NODE_W) + 24

    def blocked(a, b, sx, sy, tx, ty):
        """直線畫過去會不會壓到中間那幾欄的方塊。"""
        lo, hi = sorted((a["欄"], b["欄"]))
        for lane in range(lo + 1, hi):
            cx = 24 + lane * LANE_W + NODE_W / 2
            yl = sy + (ty - sy) * (cx - sx) / (tx - sx)
            if any(n["y"] - 10 <= yl <= n["y"] + NODE_H + 10 for n in lanes.get(lane, [])):
                return True
        return False

    def bez(a, b):
        sy, ty = a["y"] + NODE_H / 2, b["y"] + NODE_H / 2
        if a["欄"] == b["欄"]:   # 同一欄：從右側畫一道弧，距離越遠弧越大，幾條才不會疊在一起
            sx = tx = a["x"] + NODE_W
            bulge = sx + 22 + abs(ty - sy) / 7
            return 'M%.0f %.0f C%.0f %.0f %.0f %.0f %.0f %.0f' % (sx, sy, bulge, sy, bulge, ty, tx, ty), (bulge - 10, (sy + ty) / 2)
        forward = b["欄"] > a["欄"]
        sx = a["x"] + NODE_W if forward else a["x"]
        tx = b["x"] if forward else b["x"] + NODE_W
        pull = abs(tx - sx) * 0.48
        c1, c2 = (sx + pull if forward else sx - pull), (tx - pull if forward else tx + pull)
        cy1, cy2 = sy, ty
        if blocked(a, b, sx, sy, tx, ty):   # 會壓到方塊：從上面或下面（看哪邊近）繞過去
            top, bottom = ARCH_TOP + 6, height - ARCH_BOTTOM - 14
            cy1 = cy2 = top if (sy + ty) / 2 < (top + bottom) / 2 else bottom
        mid = ((sx + 3 * c1 + 3 * c2 + tx) / 8, (sy + 3 * cy1 + 3 * cy2 + ty) / 8)
        return 'M%.0f %.0f C%.0f %.0f %.0f %.0f %.0f %.0f' % (sx, sy, c1, cy1, c2, cy2, tx, ty), mid

    def icon(n, tone):
        """有 Blender 算好的 PNG 就用（工具/架構圖示.py），沒有就退回 SVG 小圖。"""
        png = "圖/架構/%s-%s.png" % (n["圖"], tone)
        if (OUT.parent / png).is_file():
            return '<image class="pic" href="%s" x="%d" y="%d" width="80" height="80"/>' % (urllib.parse.quote(png), n["x"] + 1, n["y"] - 4)
        return '<svg x="%d" y="%d" width="60" height="60" viewBox="0 0 56 56" class="ico">%s</svg>' % (n["x"] + 11, n["y"] + 7, ICONS[n["圖"]])

    def mark(n, tone):
        """右上角的狀態記號：形狀也不同，不只靠顏色分。"""
        x, y = n["x"] + NODE_W - 15, n["y"] + 15
        if tone == "ext":
            return '<rect class="mk" x="%d" y="%d" width="9" height="9" rx="1.5"/>' % (x - 4.5, y - 4.5)
        return '<circle class="mk" cx="%d" cy="%d" r="4.5"/>' % (x, y)

    out = []
    for box in arch["框"]:
        first, last = min(box["欄"]), max(box["欄"])
        x = 24 + first * LANE_W - 18
        w = (last - first) * LANE_W + NODE_W + 36
        out.append('<rect class="box" x="%d" y="%d" width="%d" height="%d" rx="18"/><text class="boxname" x="%d" y="%d">%s</text>' % (
            x, 20, w, height - ARCH_BOTTOM - 8, x + 18, 46, esc(box["名"])))
    for i, name in enumerate(arch["欄"]):
        out.append('<text class="lane" x="%d" y="%d">%s</text>' % (24 + i * LANE_W + NODE_W / 2, height - 16, esc(name)))
    for src, dst, label in arch["線"]:
        a, b = nodes[src], nodes[dst]
        dashed = "未開始" in (a["狀態"], b["狀態"])
        d, (mx, my) = bez(a, b)
        out.append('<g class="edge%s" data-from="%s" data-to="%s"><path d="%s"/><text x="%.0f" y="%.0f">%s</text></g>' % (
            " planned" if dashed else "", src, dst, d, mx, my - 5, esc(label)))
    for n in nodes.values():
        tone = ARCH_TONE[n["狀態"]]
        link = ('href="#apps" data-at="app-%s"' % n["應用"]) if n.get("應用") else 'href="#apps"'
        out.append(
            '<a class="node %s" data-id="%s" %s><title>%s：%s。%s</title>'
            '<rect class="card" x="%d" y="%d" width="%d" height="%d" rx="12"/>'
            '%s'
            '<text class="nm" x="%d" y="%d">%s</text><text class="sub" x="%d" y="%d">%s</text>'
            '%s</a>' % (
                tone, n["代號"], link, esc(n["名"]), esc(n["狀態"]), esc(n.get("說明", "")),
                n["x"], n["y"], NODE_W, NODE_H,
                icon(n, tone),
                n["x"] + 84, n["y"] + 33, esc(n["名"]), n["x"] + 84, n["y"] + 53, esc(n.get("說明", "")),
                mark(n, tone)))
    grads = "".join(
        '<linearGradient id="gA-%s" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></linearGradient>'
        '<linearGradient id="gB-%s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></linearGradient>' % (
            k, hi, a, k, b, c) for k, (hi, a, b, c) in SHADES.items())
    defs = ('<defs>' + grads + '<linearGradient id="gCard" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#F4F6F8"/></linearGradient>'
            '<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0 0 10 5 0 10z"/></marker>'
            '<filter id="sh" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="2.5" stdDeviation="2.2" flood-color="#1A222C" flood-opacity=".28"/></filter>'
            '<filter id="card" x="-5%" y="-10%" width="110%" height="130%"><feDropShadow dx="0" dy="1.5" stdDeviation="1.6" flood-color="#1A222C" flood-opacity=".10"/></filter></defs>')
    return '<svg class="arch" viewBox="0 0 %d %d" role="img" aria-label="系統架構流向圖" style="min-width:%dpx">%s%s</svg>' % (
        width, height, int(width * 0.68), defs, "".join(out))

# ── 3D 場景圖：Blender 算一張大圖，名稱、狀態、連結疊在上面（文字才清楚、點得到）────────
SCENE_DIR = "圖/架構"


def scene_spec(arch, nodes):
    """交給 Blender 的資料。只放會影響畫面的東西；改名稱或說明不用重算圖。"""
    spec = {"欄": arch["欄"], "框": arch["框"],
            "節點": [{"代號": n["代號"], "欄": n["欄"], "圖": n["圖"], "tone": ARCH_TONE[n["狀態"]]} for n in nodes.values()],
            "線": [[a, b, label, "未開始" in (nodes[a]["狀態"], nodes[b]["狀態"])] for a, b, label in arch["線"]]}
    look = json.dumps([[len(spec["欄"])], [b["欄"] for b in spec["框"]], spec["節點"], [e[:2] + e[3:] for e in spec["線"]]], ensure_ascii=False, sort_keys=True)
    spec["hash"] = hashlib.sha1(look.encode("utf-8")).hexdigest()[:12]
    return spec


def scene_shot(spec):
    """場景圖還在而且跟現在的架構資料對得上，才用它；不然退回平面圖。"""
    info, pic = OUT.parent / SCENE_DIR / "場景.json", OUT.parent / SCENE_DIR / "場景.jpg"
    if not (info.is_file() and pic.is_file()):
        return None
    shot = json.loads(info.read_text(encoding="utf-8"))
    if shot.get("hash") != spec["hash"]:
        print("提醒：架構資料改過，3D 場景圖是舊的，這次先用平面圖。重算：python 工具/專案總覽.py --scene <blender 執行檔>")
        return None
    return shot


def text_w(s, size):
    return sum(size if ord(c) > 0x2E7F else size * 0.56 for c in s)


def render_scene(arch, nodes, shot):
    W, Hh, k = shot["width"], shot["height"], shot["width"] / 1000   # k：圖上幾個單位等於畫面 1px（寬 1000 時）
    out = ['<image href="%s" width="%d" height="%d"/>' % (urllib.parse.quote(SCENE_DIR + "/場景.jpg"), W, Hh)]
    for lane in shot["lanes"]:
        out.append('<text class="lane" x="%.0f" y="%.0f" style="font-size:%.0fpx">%s</text>' % (lane["x"], 24 * k, 14 * k, esc(lane["名"])))
    for f in shot["frames"]:   # 框的名稱寫在底板後緣；太長就在冒號後面換行
        size, name = 12.5 * k, f["名"]
        lines = [name] if text_w(name, size) <= f["w"] or "：" not in name else [name.split("：", 1)[0], name.split("：", 1)[1]]
        out.append('<text class="boxname" x="%.0f" y="%.0f" style="font-size:%.0fpx;stroke-width:%.0fpx">%s</text>' % (
            f["at"][0], f["at"][1] - (len(lines) - 1) * size * 1.35, size, 5 * k,
            "".join('<tspan x="%.0f" dy="%.1f">%s</tspan>' % (f["at"][0], size * 1.35 if i else 0, esc(s_)) for i, s_ in enumerate(lines))))
    for e in shot["edges"]:
        d = "M" + " L".join("%.0f %.0f" % (x, y) for x, y in e["pts"])
        out.append('<g class="edge s" data-from="%s" data-to="%s"><path d="%s" style="stroke-width:%.0fpx"/><text x="%.0f" y="%.0f" style="font-size:%.0fpx;stroke-width:%.0fpx">%s</text></g>' % (
            e["from"], e["to"], d, 4.5 * k, e["mid"][0], e["mid"][1] - 8 * k, 12.5 * k, 5 * k, esc(e["label"])))
    for n in nodes.values():
        pos, tone = shot["nodes"][n["代號"]], ARCH_TONE[n["狀態"]]
        fx, fy = pos["foot"]
        name, note = n["名"], n.get("說明", "")
        wide = max(text_w(name, 15 * k) + 20 * k, text_w(note, 11.5 * k)) + 22 * k
        top, tall = fy + 6 * k, (46 if note else 28) * k
        x0, y0, x1, y1 = pos["box"]
        link = ('href="#apps" data-at="app-%s"' % n["應用"]) if n.get("應用") else 'href="#apps"'
        mx, my = fx - text_w(name, 15 * k) / 2 - 4 * k, top + 14 * k
        mark = ('<rect class="mk" x="%.0f" y="%.0f" width="%.0f" height="%.0f" rx="%.0f"/>' % (mx - 4.5 * k, my - 4.5 * k, 9 * k, 9 * k, 1.5 * k) if tone == "ext"
                else '<circle class="mk" cx="%.0f" cy="%.0f" r="%.1f" style="stroke-width:%.1fpx"/>' % (mx, my, 4.5 * k, (2.5 if tone == "go" else 1.6) * k))
        out.append(
            '<a class="node s %s" data-id="%s" %s><title>%s：%s。%s</title>'
            '<rect class="hit" x="%.0f" y="%.0f" width="%.0f" height="%.0f" rx="%.0f"/>'
            '<rect class="chip3" x="%.0f" y="%.0f" width="%.0f" height="%.0f" rx="%.0f" style="stroke-width:%.1fpx"/>%s'
            '<text class="nm" x="%.0f" y="%.0f" style="font-size:%.0fpx">%s</text>'
            '<text class="sub" x="%.0f" y="%.0f" style="font-size:%.1fpx">%s</text></a>' % (
                tone, n["代號"], link, esc(name), esc(n["狀態"]), esc(note),
                min(x0, fx - wide / 2), y0, max(x1, fx + wide / 2) - min(x0, fx - wide / 2), top + tall - y0, 10 * k,
                fx - wide / 2, top, wide, tall, 9 * k, 1.2 * k, mark,
                fx + 7 * k, top + 19.5 * k, 15 * k, esc(name), fx, top + 37 * k, 11.5 * k, esc(note)))
    return '<svg class="arch scene" viewBox="0 0 %d %d" role="img" aria-label="系統架構 3D 場景圖" style="min-width:920px">%s</svg>' % (W, Hh, "".join(out))


def run_scene(blender, arch, apps):
    """python 工具/專案總覽.py --scene <blender>：整理資料、叫 Blender 算圖、轉成白底 JPG。"""
    from PIL import Image   # 只有算圖這一步要用
    status = {a["id"]: a["status"] for a in apps}
    nodes = {n["代號"]: dict(n) for n in arch["節點"]}
    for n in nodes.values():
        n["狀態"] = n.get("狀態") or APP_TONE[status[n["應用"]]]
    folder = OUT.parent / SCENE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    spec_file = folder / "場景資料.tmp.json"
    spec_file.write_text(json.dumps(scene_spec(arch, nodes), ensure_ascii=False), encoding="utf-8")
    try:
        extra = [x for x in sys.argv if x.startswith("--samples=") or x.startswith("--width=")]
        cmd = [blender, "-b", "--python", str(ROOT / "工具" / "架構圖示.py"), "--", "--out", str(folder), "--scene", str(spec_file)]
        for x in extra:
            cmd += x.split("=", 1)
        done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if done.returncode or not (folder / "場景.png").is_file():
            print(done.stdout.decode("utf-8", "replace")[-1500:])
            raise SystemExit("Blender 沒有算出圖，上面是它最後說的話")
    finally:
        spec_file.unlink(missing_ok=True)
    png = folder / "場景.png"
    shot = Image.open(png).convert("RGBA")
    page = Image.new("RGB", shot.size, "#FFFFFF")   # 貼到白底：跟頁面的白色面板接得起來，也順便丟掉算圖時間等中繼資料
    page.paste(shot, mask=shot.getchannel("A"))
    page.save(folder / "場景.jpg", quality=88, optimize=True, progressive=True)
    png.unlink()
    print("場景圖算好了：docs/%s/場景.jpg %d×%d" % (SCENE_DIR, *shot.size))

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
            rows.append('<div class="app" id="app-%s" data-s="%s"><span class="nm"><b>%s</b><small>%s</small></span>%s<span class="now">%s</span>%s</div>' % (
                a["id"], esc(a["status"]), esc(a["name"]), a["id"],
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
    # 開發紀錄：新的在上；每天分做了、驗證、還沒做、決定、環境，沒有就不寫
    log = "".join('<h3>%s</h3><ul class="log">%s</ul>' % (esc(day["日"]), "".join(
        '<li><b>%s</b>%s</li>' % (esc(kind), esc(item)) for kind in LOG_KINDS for item in day.get(kind, [])))
        for day in data.get("紀錄", []))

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
        "@@架構@@": render_arch(data["架構"], apps), "@@篩選@@": filt, "@@待辦@@": todo, "@@決定@@": decide, "@@紀錄@@": log, "@@文件表@@": "".join(table), "@@全文@@": arts,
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
.apps, .tw, .decide, .log { background:var(--panel); border:1px solid var(--rule); border-radius:12px; }
.log { margin:0; padding:0; list-style:none; } .log li { display:grid; grid-template-columns:4.5em 1fr; gap:10px; padding:9px 18px; } .log li + li { border-top:1px solid var(--rule); } .log b { color:var(--soft); font-weight:600; }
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
.archw { background:var(--panel); border:1px solid var(--rule); border-radius:12px; padding:10px 12px; overflow-x:auto; }
.arch { display:block; width:100%; height:auto; font-family:inherit; }
.arch .box { fill:#F3F0EA; stroke:#B8AFA3; stroke-width:1.4; stroke-dasharray:7 5; }
.arch .boxname { font-size:13px; font-weight:600; fill:#6B6158; }
.arch .lane { font-size:15px; font-weight:600; fill:var(--ink); text-anchor:middle; }
.arch .edge path { fill:none; stroke:#3C4650; stroke-width:1.6; marker-end:url(#arr); transition:stroke-width .15s, stroke .15s; }
.arch .edge text { opacity:0; transition:opacity .15s; font-size:11.5px; fill:var(--soft); text-anchor:middle; paint-order:stroke; stroke:#fff; stroke-width:4px; stroke-linejoin:round; }
.arch .edge.planned path { stroke-dasharray:5 4; stroke:#8A95A1; }
.arch marker path { fill:#3C4650; }
.arch .edge.lit path { stroke:var(--accent); stroke-width:3; } .arch .edge.lit text { opacity:1; fill:var(--accent); font-weight:600; }
.arch .edge.dim { opacity:.18; }
.arch .node { cursor:pointer; text-decoration:none; }
.arch .card { fill:url(#gCard); stroke:var(--rule); stroke-width:1.2; filter:url(#card); transition:stroke .15s; }
.arch .node:hover .card, .arch .node:focus-visible .card { stroke:var(--accent); stroke-width:2; }
.arch .ico { filter:url(#sh); overflow:visible; } .arch .pic { pointer-events:none; }
.arch .nm { font-size:15px; font-weight:650; fill:var(--ink); } .arch .sub { font-size:11.5px; fill:var(--soft); } .arch .mk { fill:var(--ok); }
.arch .node.ok { --a:url(#gA-ok); --b:url(#gB-ok); --c:#085A62; --d:#0B6C75; } 
.arch .node.go { --a:url(#gA-go); --b:url(#gB-go); --c:#1F4475; --d:#4A79B8; } .arch .node.go .mk { fill:#fff; stroke:var(--go); stroke-width:2.5; } .arch .node.go .card { stroke:#B9CDEA; }
.arch .node.no { --a:url(#gA-no); --b:url(#gB-no); --c:#6F7883; --d:#B3BAC2; } .arch .node.no .card { stroke-dasharray:4 3; } .arch .node.no .nm { fill:var(--soft); } .arch .node.no .mk { fill:#fff; stroke:#8A95A1; stroke-width:1.6; stroke-dasharray:2 2; }
.arch .node.ext { --a:url(#gA-ext); --b:url(#gB-ext); --c:#7F6846; --d:#C4AE8A; } .arch .node.ext .mk { fill:#A98E66; }
.key.dots i { width:11px; height:11px; border-radius:50%; vertical-align:-1px; } .key.dots .ok { background:var(--ok); }
.key.dots .go { background:#fff; border:2.5px solid var(--go); } .key.dots .no { background:#fff; border:1.6px dashed #8A95A1; } .key.dots .ext { background:#A98E66; border-radius:2px; }
.arch.scene .lane { font-weight:600; fill:var(--soft); text-anchor:middle; }
.arch.scene .boxname { font-weight:600; fill:#5E5448; paint-order:stroke; stroke:#EDE7DC; stroke-linejoin:round; }
.arch .edge.s path { stroke:transparent; marker-end:none; stroke-linecap:round; stroke-linejoin:round; }
.arch .edge.s.lit path { stroke:#19B6C4; opacity:.9; } .arch .edge.s.dim { opacity:1; }
.arch .edge.s text { stroke:#fff; }
.arch .node.s .hit { fill:transparent; }
.arch .chip3 { fill:rgba(255,255,255,.93); stroke:rgba(26,34,44,.14); transition:stroke .15s; }
.arch .node.s:hover .chip3, .arch .node.s:focus-visible .chip3 { stroke:var(--accent); }
.arch .node.s .nm, .arch .node.s .sub { text-anchor:middle; } .arch .node.s.no .chip3 { stroke-dasharray:8 6; }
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
    <li><a href="#home">專案現況</a></li><li><a href="#arch">系統架構</a></li><li><a href="#left">還沒做的系統</a></li><li><a href="#apps">應用進度</a></li><li><a href="#todo">待辦</a></li><li><a href="#decide">要你決定</a></li><li><a href="#log">開發紀錄</a></li><li><a href="#docs">文件進度</a></li>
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
  <section id="arch"><h2>系統架構</h2><p class="hint">左邊是誰在用，往右是資料怎麼流：入口、服務、顯卡主機、學校與網路。物件的顏色是狀態；滑到物件會亮出它的連線和資料名稱，點下去跳到那個應用的進度。</p>
    <div class="archw">@@架構@@</div>
    <p class="key dots"><span><i class="ok"></i>上線（實心圓）</span><span><i class="go"></i>進行中（空心圓）</span><span><i class="no"></i>未開始（虛線）</span><span><i class="ext"></i>學校與網路（方塊）</span></p>
  </section>
  <section id="left"><h2>還沒做的系統</h2><p class="hint">共 @@還沒做數@@ 個，依進度分三堆，從應用進度自動算出來。</p>
    <div class="piles">@@還沒做@@</div><p class="hint" style="margin-top:10px">@@還沒做說明@@</p>
  </section>
  <section id="todo"><h2>待辦</h2><p class="hint">從上往下做。</p>
    <div class="filter" role="group" aria-label="誰要做">@@篩選@@</div>
    <div class="tw"><table class="flat"><thead><tr><th>誰</th><th>做什麼</th><th>應用</th><th>怎樣算完成</th></tr></thead><tbody id="rows">@@待辦@@</tbody></table></div>
  </section>
  <section id="decide"><h2>要你決定</h2><p class="hint">沒有特別意見就照建議做。</p><ul class="decide">@@決定@@</ul></section>
  <section id="log"><h2>開發紀錄</h2><p class="hint">新的在上。每次 commit 前，在 工具/專案總覽.json 的「紀錄」最上面那一天加一行。</p>@@紀錄@@</section>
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
  all('.arch .node').forEach(function (n) {
    function lit(on) { var id = n.dataset.id; all('.arch .edge').forEach(function (e) { var hit = e.dataset.from === id || e.dataset.to === id; e.classList.toggle('lit', on && hit); e.classList.toggle('dim', on && !hit); }); }
    n.addEventListener('mouseenter', function () { lit(true); }); n.addEventListener('mouseleave', function () { lit(false); });
    n.addEventListener('focus', function () { lit(true); }); n.addEventListener('blur', function () { lit(false); });
  });
  go();
})();
</script>
</body>
</html>
"""


def main():
    data = json.loads(read("工具/專案總覽.json"))
    cats, apps = load_apps()
    if "--scene" in sys.argv:
        run_scene(sys.argv[sys.argv.index("--scene") + 1], data["架構"], apps)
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
