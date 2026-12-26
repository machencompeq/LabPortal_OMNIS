"""把一次流程的結果做成一頁用瀏覽器直接打開的網頁：<工作資料夾>/out/成果.html。

    python report_page.py <工作資料夾>      # 照 report.json（沒有就用 run.json）重做一次這一頁

頁面上有：可以拖著轉的 360 度檢視（全身、上半身、臉、各段細節）、特寫、跟真照片的疊圖驗收（滑桿、疊在一起、差異三種看法）、每一步的數字。
它只讀同一個資料夾裡的圖，不連網路、不用任何外部套件，所以整個 out/ 搬到哪裡都能看。顏色和元件照 designs/omnis-ui 的設計。
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import date
from pathlib import Path

NAME = "成果.html"
# （report 裡「疊圖.總結」的鍵, 門檻的鍵, 給人看的名稱, 單位, 越小越好）
ANCHOR = re.compile(r"^anchor(\d*)_\d+$")          # 真照片的那幾份（run.py 的錨點）：anchor_0、anchor1_0…
MEASURES = [("位移_px", "位移_px", "位置差", "像素", True), ("輪廓中位數_px", "輪廓中位數_px", "外框差", "像素", True),
            ("顏色中位數_階", "顏色中位數_階", "顏色差", "階", True), ("特徵點中位數_公釐", "特徵點中位數_公釐", "臉上的點", "公釐", True),
            ("細節保留率", "細節保留率_最低", "細節保留", "%", False)]

CSS = """
:root{--bg:#F7F8FA;--surface:#FFF;--surface-2:#F1F3F6;--ink:#1A222C;--ink-2:#4A5563;--ink-3:#7A8594;--line:#E3E7ED;--accent:#0E7C86;--accent-soft:#E3F2F3;
--warn:#B4600F;--warn-soft:#FBF0E2;--ok:#1F7A3D;--ok-soft:#E5F3EA;--r:12px;--r-s:8px;font-family:"Noto Sans TC","PingFang TC","Microsoft JhengHei",system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-size:15px;line-height:1.6}
button,input{font:inherit}button{cursor:pointer}:focus-visible{outline:3px solid #5FC2CC;outline-offset:2px}
header{height:52px;background:var(--surface);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:14px;padding:0 20px}
header b{letter-spacing:.22em;font-size:17px}header span{color:var(--ink-3);font-size:13px}
main{max-width:1380px;margin:0 auto;padding:22px 28px 64px}
h1{font-size:22px;margin:0;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}h2{font-size:16px;margin:0 0 12px}
.sub{color:var(--ink-3);font-size:13px;margin:4px 0 0}
.chip{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:500;padding:2px 10px;border-radius:999px;background:var(--surface-2);color:var(--ink-2)}
.chip::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}.chip.ok{background:var(--ok-soft);color:var(--ok)}.chip.warn{background:var(--warn-soft);color:var(--warn)}
.two{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:14px;align-items:start;margin-top:16px}.col{display:grid;gap:14px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:18px 20px;min-width:0}section.card{margin-top:14px}
.stage{position:relative;border-radius:var(--r);overflow:hidden;background:#DAD8D3;border:1px solid var(--line);cursor:grab;touch-action:pan-y;user-select:none}
.stage.drag{cursor:grabbing}.stage img{display:block;width:100%;max-height:78vh;object-fit:contain;pointer-events:none}
.hint{position:absolute;left:12px;bottom:12px;background:rgba(26,34,44,.62);color:#fff;font-size:12px;padding:3px 10px;border-radius:999px}
.turn{display:flex;align-items:center;gap:12px;margin:12px 0;font-size:13px;color:var(--ink-2)}.turn input{flex:1;accent-color:var(--accent)}.turn output{min-width:3.2em;text-align:right;font-variant-numeric:tabular-nums}
.seg{display:inline-flex;flex-wrap:wrap;border:1px solid var(--line);border-radius:var(--r-s);overflow:hidden}
.seg button{border:0;background:var(--surface);padding:6px 13px;font-size:13px;color:var(--ink-2);min-height:32px}.seg button[aria-pressed=true]{background:var(--accent);color:#fff}
dl{display:grid;grid-template-columns:8.5em minmax(0,1fr);gap:7px 12px;margin:0;font-size:14px}dt{color:var(--ink-3)}dd{margin:0;overflow-wrap:anywhere}
.hero img{display:block;width:100%;border-radius:var(--r-s);background:#DAD8D3}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:14px}
.stat{border:1px solid var(--line);border-radius:var(--r);padding:12px 16px}.stat .k{font-size:13px;color:var(--ink-3)}
.stat .v{font-size:26px;font-weight:600;line-height:1.25;font-variant-numeric:tabular-nums}.stat .v small{font-size:14px;color:var(--ink-3);font-weight:400}
.stat .v.bad{color:var(--warn)}.stat .d{font-size:12px;color:var(--ink-3)}
.cmps{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,420px),1fr));gap:14px}
figure{margin:0;border:1px solid var(--line);border-radius:var(--r);overflow:hidden;background:var(--surface)}
.box{position:relative;background:#DAD8D3;line-height:0}.box img{display:block;width:100%}.box .b{position:absolute;inset:0;height:100%;object-fit:fill}
.box{touch-action:pan-y;cursor:ew-resize;user-select:none}.box:focus-within{outline:3px solid #5FC2CC;outline-offset:2px}
.box .bar{position:absolute;top:0;bottom:0;width:2px;margin-left:-1px;background:#fff;box-shadow:0 0 0 1px rgba(26,34,44,.35);pointer-events:none}
.grip{position:absolute;top:50%;left:50%;width:36px;height:36px;margin:-18px 0 0 -18px;border-radius:50%;background:#fff;box-shadow:0 1px 5px rgba(26,34,44,.4)}
.grip::before,.grip::after{content:"";position:absolute;top:50%;width:7px;height:7px;margin-top:-4.5px;border:solid var(--ink-2);border-width:0 0 2px 2px}
.grip::before{left:10px;transform:rotate(45deg)}.grip::after{right:10px;transform:rotate(-135deg)}
.box .tag{position:absolute;top:8px;font-size:12px;line-height:1.5;background:rgba(26,34,44,.62);color:#fff;padding:1px 8px;border-radius:999px}.box .tag.l{left:8px}.box .tag.r{right:8px}
.box input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;pointer-events:none}
figcaption{padding:10px 14px 12px;display:grid;gap:8px;font-size:13px}.cap{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}.cap b{font-size:14px}.cap .sp{flex:1}
.nums{color:var(--ink-2);font-variant-numeric:tabular-nums}.fails{margin:0;padding-left:1.2em;color:var(--warn)}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12.5px;color:var(--ink-3);font-weight:500}td.n{font-variant-numeric:tabular-nums;white-space:nowrap}tr:last-child td{border-bottom:0}
.mono{font-family:Consolas,"Cascadia Mono",monospace;font-size:12.5px;color:var(--ink-2);overflow-wrap:anywhere}
.empty{color:var(--ink-3);font-size:14px;margin:0}
details.card{margin-top:14px}details.card summary{cursor:pointer;font-size:16px;font-weight:600;min-height:28px}details.card summary small{font-size:13px;font-weight:400;color:var(--ink-3);margin-left:8px}
details.card[open] summary{margin-bottom:10px}.scroll{overflow-x:auto}
@media (max-width:980px){.two{grid-template-columns:minmax(0,1fr)}main{padding:16px 14px 48px}}
"""

JS = """
const D = JSON.parse(document.getElementById('data').textContent);
const $ = (s, r) => (r || document).querySelector(s);
const stage = $('#stage'), img = $('#turn'), deg = $('#deg'), out = $('#degv');
let cur = 0, idx = 0, rest = 0;
const url = (v, i) => v.dir + (v.small ? '/s/' : '/') + v.files[i];                    // 轉的時候用小張
function show(i) {
  const v = D.views[cur];
  idx = ((i % v.files.length) + v.files.length) % v.files.length;
  img.src = url(v, idx);
  clearTimeout(rest);
  if (v.small) rest = setTimeout(() => {                                                // 停下來才換成原本那一張
    const full = new Image(), at = [cur, idx].join();
    full.onload = () => { if (at === [cur, idx].join()) img.src = full.src; };
    full.src = v.dir + '/' + v.files[idx];
  }, 180);
  deg.value = idx;
  out.textContent = Math.round(idx * 360 / v.files.length) + '°';
}
function pick(k) {
  cur = k;
  deg.max = D.views[k].files.length - 1;
  document.querySelectorAll('#views button').forEach((b, i) => b.setAttribute('aria-pressed', i === k));
  $('#what').textContent = D.views[k].note;
  show(0);
  D.views[k].files.forEach((f, i) => { new Image().src = url(D.views[k], i); });      // 先把這一圈載進來，拖的時候才不會閃
}
if (stage) {
  let from = null;
  stage.addEventListener('pointerdown', e => { from = [e.clientX, idx]; stage.setPointerCapture(e.pointerId); stage.classList.add('drag'); });
  stage.addEventListener('pointermove', e => {
    if (!from) return;
    const step = stage.clientWidth / D.views[cur].files.length * 1.5;
    show(from[1] + Math.round((e.clientX - from[0]) / step));
  });
  const stop = () => { from = null; stage.classList.remove('drag'); };
  stage.addEventListener('pointerup', stop);
  stage.addEventListener('pointercancel', stop);
  stage.addEventListener('keydown', e => {
    if (e.key === 'ArrowLeft') { show(idx - 1); e.preventDefault(); }
    if (e.key === 'ArrowRight') { show(idx + 1); e.preventDefault(); }
  });
  deg.addEventListener('input', () => show(+deg.value));
  document.querySelectorAll('#views button').forEach((b, i) => b.addEventListener('click', () => pick(i)));
  pick(0);
}
document.querySelectorAll('figure[data-set]').forEach(f => {
  const box = $('.box', f), a = $('.a', f), b = $('.b', f), bar = $('.bar', f), rng = $('input', f), tags = f.querySelectorAll('.tag');
  const base = f.dataset.dir + '/', stem = f.dataset.stem;
  function cut() { b.style.clipPath = 'inset(0 0 0 ' + rng.value + '%)'; bar.style.left = rng.value + '%'; }
  function mode(m) {
    f.querySelectorAll('.seg button').forEach(x => x.setAttribute('aria-pressed', x.dataset.m === m));
    const split = m === 'split';
    a.src = base + stem + (split ? '_photo.jpg' : m === 'blend' ? '_blend.jpg' : '_diff.jpg');
    [b, bar, rng].forEach(x => { x.hidden = !split; });
    tags.forEach(x => { x.hidden = !split; });
  }
  rng.addEventListener('input', cut);
  let held = false;
  const at = e => { const r = box.getBoundingClientRect(); rng.value = Math.max(0, Math.min(100, (e.clientX - r.left) / r.width * 100)); cut(); };
  box.addEventListener('pointerdown', e => { if (rng.hidden) return; held = true; box.setPointerCapture(e.pointerId); at(e); });
  box.addEventListener('pointermove', e => { if (held) at(e); });
  ['pointerup', 'pointercancel'].forEach(n => box.addEventListener(n, () => { held = false; }));
  f.querySelectorAll('.seg button').forEach(x => x.addEventListener('click', () => mode(x.dataset.m)));
  cut();
});
"""


def _e(v) -> str:
    return html.escape(str(v), quote=True)


def _num(v, digits: int = 2) -> str:
    if v is None:
        return "沒有量到"
    return f"{v:.{digits}f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def turn_views(out: Path) -> list[dict]:
    """有哪幾圈轉盤圖可以看：名稱、資料夾、每一張的檔名。"""
    views = []
    for v in _load(out / "render" / "views.json", []):
        ring = out / "render" / v["資料夾"]
        files = sorted(f.name for f in ring.glob("turn_*.jpg"))
        if files:
            views.append({"name": v["名稱"], "dir": "render/" + v["資料夾"], "files": files, "small": all((ring / "s" / n).is_file() for n in files),
                          "note": f"{len(files)} 張，用的是{v.get('模型', '整個人')}的模型"})
    return views


def overlay_sets(out: Path) -> list[dict]:
    """疊圖驗收每一組、每一張的數字和圖。"""
    sets = []
    for row in _load(out / "overlay" / "index.json", []):
        d = _load(out / "overlay" / row["代號"] / "overlay.json", {})
        if d.get("每張"):
            sets.append({"sid": row["代號"], "name": row["名稱"], "count": d["張數"], "passed": d["過關"], "rows": d["每張"]})
    return sets


def _facts(rep: dict) -> list[tuple[str, str]]:
    """右邊「這一次」那張卡要列的幾行。沒有的就不列。"""
    cfg, tr, cut, anchor = rep.get("設定") or {}, rep.get("訓練"), rep.get("裁切"), rep.get("錨點")
    rows = []
    if cfg:
        rows.append(("來源", f"{cfg.get('來源', '')}，{cfg.get('張數', '')} 個檔案".strip("，")))
        rows.append(("範圍", f"{cfg.get('身體', '')}，高 {_num(cfg.get('高度_公尺'))} 公尺（{cfg.get('高度來源', '')}）"))
    if isinstance(rep.get("補角度"), dict):
        rows.append(("補角度", f"從 {rep['補角度']['照片']} 張照片補出 {rep['補角度']['補了幾張']} 張環繞畫面"))
    if isinstance(anchor, dict):
        rows.append(("真照片", f"{anchor.get('照片', 1)} 張當錨點，每張放 {anchor['放了幾份']} 份"))
    if isinstance(tr, dict):
        rows.append(("訓練", f"{tr['步數']} 步，解析度 {tr['解析度']}，點數上限 {tr['點數上限'] // 10000} 萬"))
        rows.append(("訓練時間", f"{_num(tr['分鐘'], 1)} 分鐘" + (f"，顯存最高 {tr['顯存最高_MiB']} MiB" if tr.get("顯存最高_MiB") else "")))
        if tr.get("降級"):
            why = "、".join(dict.fromkeys(x["原因"] for x in tr["降級"] if x.get("原因")))
            rows.append(("降級", f"降了 {len(tr['降級'])} 次才裝得下" + (f"（{why}）" if why else "")))
    if isinstance(cut, dict):
        rows.append(("模型大小", f"留下 {cut['留下'] / 10000:.1f} 萬個點（原本 {cut['全部'] / 10000:.1f} 萬）"))
    if isinstance(rep.get("分段"), dict):
        made = [n for n, s in rep["分段"].items() if s.get("做")]
        rows.append(("各段細節", "、".join(made) if made else "沒有（每一段都沒有足夠的近拍）"))
    if isinstance(rep.get("比分"), dict):
        b = rep["比分"]
        rows.append(("沒學過的畫面", f"{b['張數']} 張，平均 {_num(b['平均_dB'], 1)} dB" + (f"；真照片那一面 {_num(b['真照片那一面_dB'], 1)} dB" if b.get("真照片那一面_dB") is not None else "")))
    if rep.get("算圖模式"):
        rows.append(("算圖", f"Blender {rep['算圖模式']}"))
    return rows


def _tiles(lay: dict) -> str:
    total, gates = lay.get("總結") or {}, lay.get("門檻") or {}
    ok = lay["過關"] == lay["張數"]
    tiles = [f'<div class="stat"><div class="k">疊圖過關</div><div class="v{"" if ok else " bad"}">{lay["過關"]} <small>／ {lay["張數"]} 張</small></div>'
             f'<div class="d">每一張都要過才算</div></div>']
    for key, gate, label, unit, low in MEASURES:
        v, g = total.get(key), gates.get(gate)
        if unit == "%":
            v, g = (None if v is None else round(v * 100)), (None if g is None else round(g * 100))
        bad = v is not None and g is not None and (v > g if low else v < g)
        tiles.append(f'<div class="stat"><div class="k">{label}</div><div class="v{" bad" if bad else ""}">{_num(v)} <small>{unit if v is not None else ""}</small></div>'
                     f'<div class="d">門檻：{_num(g)} {unit}{"以內" if low else "以上"}</div></div>')
    return '<div class="tiles">' + "".join(tiles) + "</div>"


def shot_name(stem: str) -> str:
    """疊圖每一張給人看的名稱：真照片寫「第幾張照片」，其他寫它是哪個畫面。"""
    m = ANCHOR.match(stem)
    return f"第 {int(m.group(1) or 0) + 1} 張照片" if m else f"畫面 {stem}"


def _figure(s: dict, r: dict) -> str:
    pic = r.get("圖") or {}
    if not pic.get("photo"):
        return ""
    stem, base = pic["photo"][:-len("_photo.jpg")], f"overlay/{s['sid']}"
    edge, tone, fine, marks = r.get("輪廓") or {}, r.get("顏色") or {}, r.get("細節") or {}, r.get("特徵點") or {}
    nums = [f"位置差 {_num(r.get('位移量_px'))} 像素"]
    if marks:
        nums.append(f"臉上的點差 {_num(marks['中位數_公釐'])} 公釐" if "中位數_公釐" in marks else f"特徵點差 {_num(marks.get('中位數_px'))} 像素")
    if edge:
        nums.append(f"外框差 {_num(edge.get('中位數_px'))} 像素")
    if tone:
        nums.append(f"顏色差 {_num(tone.get('中位數_階'))} 階")
    if fine:
        nums.append(f"細節保留 {round(fine['細節保留率'] * 100)}%")
    fails = "".join(f"<li>{_e(x)}</li>" for x in r.get("沒過") or [])
    return (f'<figure data-set="{_e(s["sid"])}" data-dir="{_e(base)}" data-stem="{_e(stem)}"><div class="box">'
            f'<img class="a" src="{_e(base)}/{_e(pic["photo"])}" alt="照片：{_e(shot_name(r["名稱"]))}" loading="lazy">'
            f'<img class="b" src="{_e(base)}/{_e(pic["render"])}" alt="模型從同一台相機算出來的圖" loading="lazy"><div class="bar"><span class="grip"></span></div>'
            '<span class="tag l">照片</span><span class="tag r">模型</span>'
            '<input type="range" min="0" max="100" step="any" value="50" aria-label="拖動分界：左邊是照片，右邊是模型"></div>'
            f'<figcaption><div class="cap"><b>{_e(s["name"])}　{_e(shot_name(r["名稱"]))}</b><span class="chip {"warn" if fails else "ok"}">{"沒過" if fails else "過關"}</span><span class="sp"></span>'
            '<span class="seg"><button type="button" data-m="split" aria-pressed="true">滑桿</button><button type="button" data-m="blend" aria-pressed="false">疊在一起</button>'
            '<button type="button" data-m="diff" aria-pressed="false">差異</button></span></div>'
            f'<div class="nums">{"　".join(nums)}</div>' + (f'<ul class="fails">{fails}</ul>' if fails else "") + "</figcaption></figure>")


def _steps(rep: dict) -> str:
    names = ["補角度", "網格", "畫面", "角度", "曝光", "去背", "錨點", "訓練", "裁切", "分段", "比分", "算圖", "疊圖"]
    rows = "".join(f'<tr><td class="n">{_e(n)}</td><td class="mono">{_e(json.dumps(rep[n], ensure_ascii=False))}</td></tr>' for n in names if rep.get(n) is not None)
    return (f'<details class="card"><summary>每一步的數字<small>查問題的時候再打開</small></summary>'
            f'<div class="scroll"><table><tr><th>步驟</th><th>記下來的</th></tr>{rows}</table></div></details>') if rows else ""


def build(work: Path, rep: dict, title: str = "人像") -> Path:
    """寫出 <work>/out/成果.html，回傳它的路徑。"""
    out = Path(work) / "out"
    out.mkdir(parents=True, exist_ok=True)
    views, sets, lay = turn_views(out), overlay_sets(out), rep.get("疊圖")
    hero = "render/close/render.png" if (out / "render" / "close" / "render.png").is_file() else ""
    if isinstance(lay, dict) and lay.get("張數"):
        state = ('<span class="chip ok">疊圖全部過關</span>' if lay["過關"] == lay["張數"] else f'<span class="chip warn">疊圖有 {lay["張數"] - lay["過關"]} 張沒過</span>')
    else:
        state = '<span class="chip">還沒有疊圖驗收</span>'
    if views:
        tabs = "".join(f'<button type="button" aria-pressed="false">{_e(v["name"])}</button>' for v in views)
        viewer = (f'<div class="stage" id="stage" tabindex="0" role="img" aria-label="360 度檢視，左右拖曳或按方向鍵可以轉"><img id="turn" alt="" src="{_e(views[0]["dir"])}/{_e(views[0]["files"][0])}">'
                  '<span class="hint">左右拖曳可以轉一圈</span></div>'
                  '<div class="turn"><label for="deg">轉到</label><input id="deg" type="range" min="0" max="1" value="0"><output id="degv" for="deg">0°</output></div>'
                  f'<div class="cap"><span class="seg" id="views">{tabs}</span><span class="sub" id="what"></span></div>')
    else:
        viewer = '<p class="empty">還沒有轉盤圖。流程要跑到「算圖」這一步（需要 Blender）才會有。</p>'
    facts = "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in _facts(rep))
    side = f'<div class="card"><h2>這一次</h2><dl>{facts}</dl></div>' if facts else ""
    if hero:
        side += f'<div class="card hero"><h2>特寫</h2><img src="{hero}" alt="臉部特寫的算圖" loading="lazy"></div>'
    if sets:
        figures = "".join(_figure(s, r) for s in sets for r in s["rows"])
        check = ('<section class="card"><h2>跟照片疊圖驗收</h2><p class="sub" style="margin:-6px 0 14px">模型從拍照時的那台相機再算一次，跟照片疊在一起量。拖動每張圖上的分界線，左邊是照片、右邊是模型。</p>'
                 + (_tiles(lay) if isinstance(lay, dict) and lay.get("張數") else "") + f'<div class="cmps">{figures}</div></section>')
    else:
        check = '<section class="card"><h2>跟照片疊圖驗收</h2><p class="empty">還沒有疊圖。流程要跑到「疊圖」這一步（需要 Blender）才會有。</p></section>'
    data = json.dumps({"views": views}, ensure_ascii=False).replace("</", "<\\/")
    page = (f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>人像：{_e(title)}｜成果</title><style>{CSS}</style></head><body>'
            '<header><b>OMNIS</b><span>3D 建模 › 成果</span></header><main>'
            f'<h1>人像：{_e(title)} {state}</h1><p class="sub">{date.today().isoformat()} 產生。這一頁只讀旁邊資料夾裡的圖，不會連到網路。</p>'
            f'<div class="two"><div class="card">{viewer}</div><div class="col">{side}</div></div>{check}{_steps(rep)}</main>'
            f'<script type="application/json" id="data">{data}</script><script>{JS}</script></body></html>')
    (out / NAME).write_text(page, encoding="utf-8")
    return out / NAME


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    work = Path(argv[0])
    rep = _load(work / "report.json", None) or _load(work / "run.json", {}).get("report", {})
    print(build(work, rep, title=_load(work / "run.json", {}).get("來源", "人像").rsplit(".", 1)[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
