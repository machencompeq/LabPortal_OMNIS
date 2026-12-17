# -*- coding: utf-8 -*-
"""把 source/ 的原始碼組成單一設計檔 ../OMNIS介面前端設計.html。

改設計：改 system.css、system.js、portal.html 或 pages.json，再跑 python designs/omnis-ui/source/build.py。
不要直接改 ../OMNIS介面前端設計.html，會被蓋掉。
© 2026 Ming-An Chen. All rights reserved.
"""
import datetime
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
rd = lambda name: (HERE / name).read_text(encoding="utf-8")
js = lambda o: json.dumps(o, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")

pages = json.loads(rd("pages.json"))
keys = [p["key"] for _, ps in pages["groups"] for p in ps]
assert len(keys) == len(set(keys)), "頁面代號重複"

system = rd("system.html")
for tag, full in (('<link rel="stylesheet" href="system.css">', "<style>\n" + rd("system.css") + "</style>"),
                  ('<script src="system.js"></script>', "<script>\n" + rd("system.js") + "</script>")):
    assert system.count(tag) == 1, "system.html 少了 " + tag
    system = system.replace(tag, full)

docs = {"next": system, "portal": rd("portal.html"), "eeclass": rd("eeclass.html")}
out = rd("viewer.html").replace("__DATE__", datetime.date.today().isoformat()).replace(
    "/*__DATA__*/", "var GROUPS = %s;\n  var TO = %s;\n  var DOCS = %s;" % (js(pages["groups"]), js(pages["redirect"]), js(docs)))
(HERE.parent / "OMNIS介面前端設計.html").write_text(out, encoding="utf-8", newline="\n")
print("寫好了：%d 頁" % len(keys))
