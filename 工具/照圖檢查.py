# -*- coding: utf-8 -*-
"""檢查介面有沒有照設計稿做，並產生左右並排的比對頁。

python 工具/照圖檢查.py        全部
python 工具/照圖檢查.py 2      只看第 2 張

能自動查的：omnis.css 是不是原封不動、頁面有沒有引用、每頁有沒有標代號、舊外框拿掉沒、成品截圖有沒有拍。
查不出來的：版面像不像。那個要自己打開 designs/omnis-ui/並排比對.html 看。
© 2026 Ming-An Chen. All rights reserved.
"""
import html
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "designs" / "omnis-ui"
VOX, ADMIN, PORTAL, M3D = "專案/VoxLink/", "專案/OmnisAdmin/omnis_admin/static/", "portal/", "專案/Modeling3D/"

# 張號: (名稱, 放代號的檔案, 要引用 omnis.css 的頁面, 代號, 不該再出現的舊外框)
WORK = {
    1: ("共用外框", [], [], [], []),
    2: ("歷年課程", [VOX + "library.html"], [VOX + "library.html"],
        ["course", "course-week", "course-upload", "course-search"], ["LEARNING LIBRARY", "--teal:"]),
    3: ("VoxLink", [VOX + "index.html"], [VOX + "index.html"],
        ["vox", "vox-records", "vox-schedule", "vox-settings"], ["--teal:"]),
    4: ("管理後台", [ADMIN + "index.html", ADMIN + "app.js"], [ADMIN + "index.html", ADMIN + "login.html"],
        ["admin", "admin-res", "admin-queue", "admin-hosts", "admin-tools", "admin-access"], ["--nav:", "COMPUTE & QUEUES"]),
    5: ("應用介紹頁", [PORTAL + "llm/index.html", PORTAL + "vox/index.html"], [PORTAL + "llm/index.html", PORTAL + "vox/index.html"],
        ["llm", "llm-status", "llm-download", "llm-help", "vox-status", "vox-help"], []),
    6: ("對話", [PORTAL + "chat.js"], [], ["chat"], []),
    7: ("3D 建模", [M3D + "web.html", M3D + "web.js"], [M3D + "web.html"], ["m3d", "m3d-new", "m3d-job", "m3d-one", "m3d-check"], []),
}
COPIES = [VOX + "omnis.css", ADMIN + "omnis.css", PORTAL + "omnis.css"]


def text(path):
    """讀文字；檔案不存在回空字串。換行統一，Windows 和 Linux 才比得起來。"""
    p = ROOT / path
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n") if p.is_file() else ""


def jpg_width(path):
    """讀 JPEG 的寬度。不是 JPEG 就回 0。"""
    data = path.read_bytes()
    i = 2
    if data[:2] != b"\xff\xd8":
        return 0
    while i + 9 < len(data) and data[i] == 0xFF:
        if 0xC0 <= data[i + 1] <= 0xCF and data[i + 1] not in (0xC4, 0xC8, 0xCC):
            return struct.unpack(">H", data[i + 7:i + 9])[0]
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return 0


def shot_problem(key):
    for name, low, high in ((key + ".jpg", 1380, 1440), (key + ".m.jpg", 370, 390)):
        p = UI / "live" / name
        if not p.is_file():
            return "還沒拍成品 live/" + name
        if not low <= jpg_width(p) <= high:
            return "live/%s 寬度不對，要 %d 的 JPEG" % (name, high)
        if p.read_bytes() == (UI / "screens" / name).read_bytes():
            return "live/%s 是設計圖，要拍真的網頁" % name
    return ""


def check():
    """回傳 {張號: {"頁": {代號: [缺什麼]}, "其他": [缺什麼]}}。"""
    css, out = text("designs/omnis-ui/source/system.css"), {}
    for no, (_, sources, pages, keys, old) in WORK.items():
        body = {p: text(p) for p in {*sources, *pages}}
        joined, other = "".join(body[p] for p in sources), []
        if no == 1:
            other += ["%s %s" % (p, "跟設計稿的 system.css 不一樣" if text(p) else "還沒有") for p in COPIES if text(p) != css]
        other += ["%s 還沒有" % p if not body[p] else "%s 沒有引用 omnis.css" % p for p in pages if "omnis.css" not in body[p]]
        # 外框樣式可能搬到別的檔，同資料夾的 css 一起找
        near = joined + "".join(text(str(f.relative_to(ROOT))) for d in {(ROOT / p).parent for p in sources if body[p]}
                                for f in d.glob("*.css") if f.name != "omnis.css")
        other += ["舊外框還在：" + w for w in old if w in near]
        todo = {}
        for k in keys:
            miss = [] if 'data-design="%s"' % k in joined else ['沒有 data-design="%s"' % k]
            todo[k] = miss + [m for m in [shot_problem(k)] if m]
        out[no] = {"頁": todo, "其他": other}
    return out


def progress():
    """給專案總覽用：(做完幾張, 共幾張)。"""
    done = sum(not r["其他"] and not any(r["頁"].values()) for r in check().values())
    return done, len(WORK)


def compare_page(result):
    rows = []
    for no, (name, _, _, keys, _) in WORK.items():
        for k in keys:
            miss = result[no]["頁"][k] + result[no]["其他"]
            cells = "".join(
                '<figure><figcaption>%s</figcaption>%s</figure>' % (
                    label, '<img loading="lazy" src="%s/%s.jpg" alt="%s %s">' % (d, k, k, label)
                    if (UI / d / (k + ".jpg")).is_file() else '<p class="none">還沒做</p>')
                for d, label in (("screens", "設計"), ("live", "成品")))
            rows.append('<section><h2>第 %d 張 %s：%s</h2><p class="%s">%s</p><div class="pair">%s</div></section>' % (
                no, html.escape(name), k, "bad" if miss else "ok", html.escape("、".join(miss)) if miss else "自動檢查通過，請用眼睛確認版面一樣", cells))
    (UI / "並排比對.html").write_text("""<!DOCTYPE html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>設計與成品並排比對</title>
<style>body{margin:0;padding:24px;background:#F7F8FA;color:#1A222C;font:16px/1.6 "Noto Sans TC","Microsoft JhengHei",sans-serif}h1{margin:0 0 4px}section{margin-top:36px}h2{margin:0;font-size:20px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}figure{margin:0}figcaption{font-weight:600;margin-bottom:6px}img{width:100%;border:1px solid #C9D0D8;display:block}.none{margin:0;padding:60px;text-align:center;border:2px dashed #C9D0D8;color:#55606C}
.ok{color:#1F7A5C}.bad{color:#9A4F08}p{margin:2px 0 10px}@media(max-width:760px){.pair{grid-template-columns:1fr}}</style>
<h1>設計與成品並排比對</h1><p>左邊是設計稿，右邊是實際網頁。由 工具/照圖檢查.py 產生。</p>""" + "".join(rows) + "</html>\n", encoding="utf-8", newline="\n")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    result = check()
    compare_page(result)
    picked = [int(a) for a in sys.argv[1:] if a.isdigit() and int(a) in WORK] or list(WORK)
    bad = 0
    for no in picked:
        r = result[no]
        lines = r["其他"] + ["%s：%s" % (k, "、".join(v)) for k, v in r["頁"].items() if v]
        bad += bool(lines)
        print("%s 第 %d 張 %s" % ("還沒過" if lines else "通過　", no, WORK[no][0]))
        for line in lines:
            print("    " + line)
    print("\n%d／%d 張通過。並排比對：designs/omnis-ui/並排比對.html" % (len(picked) - bad, len(picked)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
