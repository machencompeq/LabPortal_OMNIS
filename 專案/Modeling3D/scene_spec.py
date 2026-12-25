"""人像周圍的場景：規格怎麼寫、怎麼算出每樣東西的位置、怎麼檢查。只用標準函式庫，不需要 Blender。

語言模型只寫「什麼東西放在誰上面、往哪邊偏多少」，座標由這裡算。
所以東西不會浮在空中；會出錯的只剩互相卡住、放到邊緣外、擋到鏡頭，這三種由 audit() 抓出來。

單位公尺。X 向右、Y 向後、Z 向上。鏡頭預設在 -Y 那一側往 +Y 看。
規劃：專案/VoxLink/docx/學習資料庫規劃.md「寫實人像建模」步驟 5。
"""
from __future__ import annotations

import math

SUBJECT = "subject"                     # 人像固定叫這個名字，大小由前面的步驟量出來，模型不能改
FLOOR = "floor"
KINDS = ("box", "cylinder", "table", "plinth", "panel")
MATERIALS = ("wood", "dark_wood", "concrete", "plaster", "metal", "fabric", "black", "white")
BACKDROPS = ("none", "wall", "sweep")   # sweep：地面往上彎成背景的無縫背景紙
FRAMINGS = ("close", "medium", "full")
MOODS = ("soft", "warm", "cool")
SIDES = {"left": (-1, 0), "right": (1, 0), "front": (0, -1), "back": (0, 1)}
MAX_OBJECTS, MIN_SIZE, MAX_SIZE, MAX_OFFSET = 24, 0.01, 10.0, 20.0
TABLE_TOP = 0.04                        # 桌面厚度；桌子底下是空的，可以放東西
EPS = 0.002


def _num(v, lo, hi, what, errs, default=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        if default is None or v is not None:
            errs.append(f"{what} 要是數字")
        return default
    if not lo <= v <= hi:
        errs.append(f"{what} 要在 {lo} 到 {hi} 之間，現在是 {v}")
        return min(max(v, lo), hi)
    return float(v)


def _pair(v, what, errs):
    if v is None:
        return [0.0, 0.0]
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        errs.append(f"{what} 要寫成 [x, y]")
        return [0.0, 0.0]
    return [_num(v[0], -MAX_OFFSET, MAX_OFFSET, what, errs, 0.0), _num(v[1], -MAX_OFFSET, MAX_OFFSET, what, errs, 0.0)]


def _pick(v, allowed, what, errs, default):
    if v is None:
        return default
    if v not in allowed:
        errs.append(f"{what} 只能是 {'、'.join(allowed)}，現在是 {v!r}")
        return default
    return v


def _place(o, what, names, errs):
    """on / at / beside / turn 四個擺放欄位，人像和道具共用。"""
    out = {"on": o.get("on", FLOOR), "at": _pair(o.get("at"), f"{what} 的 at", errs),
           "turn": _num(o.get("turn", 0), -360, 360, f"{what} 的 turn", errs, 0.0)}
    if not isinstance(out["on"], str) or (out["on"] != FLOOR and out["on"] not in names):
        errs.append(f"{what} 的 on 是 {out['on']!r}，找不到這個東西；只能是 floor 或另一個 name")
        out["on"] = FLOOR
    b = o.get("beside")
    if b is not None:
        if not isinstance(b, dict) or b.get("of") not in names or b.get("side") not in SIDES:
            errs.append(f"{what} 的 beside 要寫成 {{\"of\": 另一個 name, \"side\": left/right/front/back, \"gap\": 公尺}}")
        else:
            out["beside"] = {"of": b["of"], "side": b["side"], "gap": _num(b.get("gap", 0.05), 0, 5, f"{what} 的 gap", errs, 0.05)}
    return out


def validate(spec) -> tuple[dict, list[str]]:
    """只留認得的欄位，回傳（乾淨的規格, 問題清單）。問題清單會原樣拿給模型看，所以寫成它看得懂的句子。
    規格裡多出來的欄位一律丟掉，不會被執行。"""
    errs: list[str] = []
    if not isinstance(spec, dict):
        return {}, ["整份規格要是一個 JSON 物件"]
    raw = spec.get("objects", [])
    if not isinstance(raw, list):
        errs.append("objects 要是陣列")
        raw = []
    if len(raw) > MAX_OBJECTS:
        errs.append(f"objects 最多 {MAX_OBJECTS} 個，現在有 {len(raw)} 個")
        raw = raw[:MAX_OBJECTS]
    names = {SUBJECT}
    for i, o in enumerate(raw):
        n = o.get("name") if isinstance(o, dict) else None
        if not isinstance(n, str) or not n.strip() or len(n) > 40 or n in (FLOOR, SUBJECT):
            errs.append(f"第 {i + 1} 個東西的 name 要是 1 到 40 個字，而且不能叫 floor 或 subject")
        elif n in names:
            errs.append(f"name 重複：{n}")
        else:
            names.add(n)
    objects, seen = [], set()
    for i, o in enumerate(raw):
        if not isinstance(o, dict) or o.get("name") not in names or o.get("name") in seen or o.get("name") == SUBJECT:
            continue
        n = o["name"]
        seen.add(n)
        size = o.get("size")
        if not isinstance(size, (list, tuple)) or len(size) != 3:
            errs.append(f"{n} 的 size 要寫成 [寬, 深, 高]，單位公尺")
            size = [0.3, 0.3, 0.3]
        size = [_num(s, MIN_SIZE, MAX_SIZE, f"{n} 的 size", errs, 0.3) for s in size]
        item = {"name": n, "kind": _pick(o.get("kind"), KINDS, f"{n} 的 kind", errs, "box"), "size": size,
                "material": _pick(o.get("material"), MATERIALS, f"{n} 的 material", errs, "plaster")}
        item.update(_place(o, n, names - {n}, errs))
        if item["on"] == SUBJECT:
            errs.append(f"{n} 不能放在人像上面")
            item["on"] = FLOOR
        objects.append(item)
    s = spec.get("subject") if isinstance(spec.get("subject"), dict) else {}
    subject = _place(s, "subject", names - {SUBJECT}, errs)
    b = spec.get("backdrop") if isinstance(spec.get("backdrop"), dict) else {}
    color = b.get("color", "#d9d5cd")
    if not (isinstance(color, str) and len(color) == 7 and color[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in color[1:])):
        errs.append("backdrop 的 color 要寫成 #rrggbb")
        color = "#d9d5cd"
    c = spec.get("camera") if isinstance(spec.get("camera"), dict) else {}
    l = spec.get("light") if isinstance(spec.get("light"), dict) else {}
    clean = {
        "objects": objects, "subject": subject,
        "backdrop": {"kind": _pick(b.get("kind"), BACKDROPS, "backdrop 的 kind", errs, "sweep"), "color": color.lower()},
        "camera": {"framing": _pick(c.get("framing"), FRAMINGS, "camera 的 framing", errs, "close"),
                   "lens_mm": _num(c.get("lens_mm", 85), 24, 200, "camera 的 lens_mm", errs, 85.0),
                   "orbit_deg": _num(c.get("orbit_deg", 0), -180, 180, "camera 的 orbit_deg", errs, 0.0),
                   "tilt_deg": _num(c.get("tilt_deg", 0), -30, 60, "camera 的 tilt_deg", errs, 0.0)},
        "light": {"mood": _pick(l.get("mood"), MOODS, "light 的 mood", errs, "soft")},
    }
    return clean, errs


def _half(size, turn):
    """轉了 turn 度之後，從上面看佔多大（軸向外框的一半）。"""
    c, s = abs(math.cos(math.radians(turn))), abs(math.sin(math.radians(turn)))
    return (size[0] * c + size[1] * s) / 2, (size[0] * s + size[1] * c) / 2


def _box(name, kind, size, turn, on, x, y, z0, material=None):
    hx, hy = _half(size, turn)
    return {"name": name, "kind": kind, "size": list(size), "turn": turn, "on": on, "material": material,
            "center": [x, y, z0 + size[2] / 2], "min": [x - hx, y - hy, z0], "max": [x + hx, y + hy, z0 + size[2]]}


def resolve(clean: dict, subject_size) -> tuple[list[dict], list[str]]:
    """把「放在誰上面、往哪偏」算成實際位置。回傳（每樣東西的外框, 問題清單）。"""
    items = {o["name"]: o for o in clean["objects"]}
    items[SUBJECT] = {"name": SUBJECT, "kind": SUBJECT, "size": list(subject_size), "material": None, **clean["subject"]}
    done: dict[str, dict] = {}
    errs: list[str] = []

    def place(name, trail=()):
        if name in done:
            return done[name]
        if name in trail:
            errs.append("擺放關係繞成一圈：" + " → ".join(trail + (name,)))
            return None
        o = items[name]
        x = y = z = 0.0
        if o["on"] != FLOOR:
            base = place(o["on"], trail + (name,))
            if base is None:
                return None
            x, y, z = base["center"][0], base["center"][1], base["max"][2]
        if "beside" in o:
            other = place(o["beside"]["of"], trail + (name,))
            if other is None:
                return None
            if items[o["beside"]["of"]]["on"] != o["on"]:
                errs.append(f"{name} 的 beside 指到 {o['beside']['of']}，但兩個不是放在同一個東西上面")
            dx, dy = SIDES[o["beside"]["side"]]
            hx, hy = _half(o["size"], o["turn"])
            ohx, ohy = (other["max"][0] - other["min"][0]) / 2, (other["max"][1] - other["min"][1]) / 2
            x = other["center"][0] + dx * (ohx + hx + o["beside"]["gap"])
            y = other["center"][1] + dy * (ohy + hy + o["beside"]["gap"])
        x, y = x + o["at"][0], y + o["at"][1]
        done[name] = _box(name, o["kind"], o["size"], o["turn"], o["on"], x, y, z, o.get("material"))
        return done[name]

    for name in list(items):
        place(name)
    order = [n for n in items if n in done]
    return [done[n] for n in order], errs


def _solid(b):
    """拿來算有沒有卡住的實心範圍。桌子只算桌面那一片，底下可以放東西。"""
    if b["kind"] == "table":
        return [b["min"][0], b["min"][1], b["max"][2] - TABLE_TOP], b["max"]
    return b["min"], b["max"]


def _hits(p, q, lo, hi):
    """線段 p→q 有沒有穿過外框（lo, hi）。"""
    t0, t1 = 0.0, 1.0
    for a in range(3):
        d = q[a] - p[a]
        if abs(d) < 1e-9:
            if p[a] < lo[a] or p[a] > hi[a]:
                return False
            continue
        u, v = (lo[a] - p[a]) / d, (hi[a] - p[a]) / d
        t0, t1 = max(t0, min(u, v)), min(t1, max(u, v))
        if t0 > t1:
            return False
    return True


def audit(boxes: list[dict], camera: dict | None = None) -> dict:
    """檢查外框。外框可以是 resolve() 算的，也可以是 Blender 量回來的，格式一樣。"""
    by = {b["name"]: b for b in boxes}
    out = {"collisions": [], "floating": [], "overhang": [], "camera": []}
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            (alo, ahi), (blo, bhi) = _solid(a), _solid(b)
            over = [min(ahi[k], bhi[k]) - max(alo[k], blo[k]) for k in range(3)]
            if min(over) > EPS:
                out["collisions"].append({"a": a["name"], "b": b["name"], "overlap_cm": [round(v * 100, 1) for v in over]})
    for b in boxes:
        top = 0.0 if b["on"] == FLOOR or b["on"] not in by else by[b["on"]]["max"][2]
        gap = b["min"][2] - top
        if abs(gap) > 0.01:
            out["floating"].append({"name": b["name"], "on": b["on"], "gap_cm": round(gap * 100, 1)})
        if b["on"] != FLOOR and b["on"] in by:
            s = by[b["on"]]
            over = max(s["min"][0] - b["min"][0], b["max"][0] - s["max"][0], s["min"][1] - b["min"][1], b["max"][1] - s["max"][1])
            inside = all(s["min"][k] <= b["center"][k] <= s["max"][k] for k in (0, 1))
            if not inside or over > 0.25 * min(b["max"][0] - b["min"][0], b["max"][1] - b["min"][1]):
                out["overhang"].append({"name": b["name"], "on": b["on"], "over_cm": round(over * 100, 1)})
    if camera:
        p, q = camera["location"], camera["look_at"]
        for b in boxes:
            lo, hi = _solid(b)
            if all(lo[k] <= p[k] <= hi[k] for k in range(3)):
                out["camera"].append({"name": b["name"], "problem": "inside"})
            elif b["name"] != SUBJECT and _hits(p, q, lo, hi):
                out["camera"].append({"name": b["name"], "problem": "blocks"})
        if p[2] < 0.05:
            out["camera"].append({"name": FLOOR, "problem": "inside"})
    out["ok"] = not any(out[k] for k in ("collisions", "floating", "overhang", "camera"))
    return out


def explain(report: dict) -> list[str]:
    """把檢查結果寫成句子，拿給模型改。"""
    lines = [f"{c['a']} 和 {c['b']} 卡在一起，重疊 {c['overlap_cm']} 公分（寬、深、高）。把其中一個的 at 挪開，或改用 beside"
             for c in report["collisions"]]
    lines += [f"{f['name']} 離 {f['on']} 的表面 {f['gap_cm']} 公分，沒有貼齊" for f in report["floating"]]
    lines += [f"{o['name']} 超出 {o['on']} 的邊緣 {o['over_cm']} 公分，會掉下去。把 at 改小，或把 {o['on']} 的 size 加大" for o in report["overhang"]]
    lines += [f"鏡頭在 {c['name']} 裡面。把 orbit_deg 或 tilt_deg 改掉，或把它挪開" if c["problem"] == "inside"
              else f"{c['name']} 擋在鏡頭和人像中間。把它挪到旁邊或後面" for c in report["camera"]]
    return lines


def camera(boxes: list[dict], cam: dict, view=None) -> dict:
    """算出相機位置。close 拍臉、medium 拍整個人像、full 把所有東西都拍進去。
    view =（看向人像高度的幾成, 畫面上下涵蓋人像高度的幾成）：給了就照它取景，不看 framing。全身的人像要拍臉、拍上半身時用。
    後面還可以再給（往右幾成, 往後幾成）：看的地方不在人像正中間時用（例如頭）。轉盤也改成繞著那個地方轉（pivot）。
    指定取景是給人檢查細節的，不開景深（fstop 0），整張都清楚。"""
    s = next(b for b in boxes if b["name"] == SUBJECT)
    h = s["size"][2]
    if view is not None:
        side, deep = view[2:4] if len(view) > 2 else (0.0, 0.0)
        look, frame = [s["center"][0] + side * h, s["center"][1] + deep * h, s["min"][2] + view[0] * h], view[1] * h
    elif cam["framing"] == "close":
        look, frame = [s["center"][0], s["center"][1], s["min"][2] + 0.68 * h], 0.55 * h
    elif cam["framing"] == "medium":
        look, frame = list(s["center"]), 1.25 * h
    else:
        lo = [min(b["min"][k] for b in boxes) for k in range(3)]
        hi = [max(b["max"][k] for b in boxes) for k in range(3)]
        look, frame = [(lo[k] + hi[k]) / 2 for k in range(3)], None
    if frame is None:       # 把所有東西包成一顆球，退到整顆球都在畫面裡；從哪個角度看都不會切到
        dist = 1.05 * math.dist(lo, hi) / 2 / math.sin(math.atan(12 / cam["lens_mm"]))
    else:
        dist = frame / (2 * math.tan(math.atan(12 / cam["lens_mm"])))    # 底片高 24mm
    o, t = math.radians(cam["orbit_deg"]), math.radians(cam["tilt_deg"])
    loc = [look[0] + dist * math.cos(t) * math.sin(o), look[1] - dist * math.cos(t) * math.cos(o), look[2] + dist * math.sin(t)]
    out = {"location": [round(v, 4) for v in loc], "look_at": [round(v, 4) for v in look], "lens_mm": cam["lens_mm"],
           "focus_m": round(dist, 4), "fstop": 0 if view is not None else 2.8 if cam["framing"] == "close" else 4.0}
    if view is not None and len(view) > 2:
        out["pivot"] = out["look_at"][:2]
    return out


def auto_fix(clean: dict, subject_size, tries: int = 40) -> tuple[dict, list[str]]:
    """模型改了幾輪還是卡住時的最後一招：程式自己把卡住的挪開、把超出邊緣的拉回來。回傳（新規格, 做了什麼）。"""
    import copy
    spec, notes = copy.deepcopy(clean), []
    items = {o["name"]: o for o in spec["objects"]}
    items[SUBJECT] = spec["subject"]
    for _ in range(tries):
        boxes, errs = resolve(spec, subject_size)
        if errs:
            break
        rep, by = audit(boxes), {b["name"]: b for b in boxes}
        if not rep["overhang"] and not rep["collisions"]:
            break
        for o in rep["overhang"]:
            b, s = by[o["name"]], by[o["on"]]
            for k in (0, 1):
                room = max(0.0, ((s["max"][k] - s["min"][k]) - (b["max"][k] - b["min"][k])) / 2)
                want = min(max(b["center"][k], s["center"][k] - room), s["center"][k] + room)
                items[o["name"]]["at"][k] += want - b["center"][k]
            notes.append(f"{o['name']} 拉回 {o['on']} 的範圍內")
        if rep["overhang"]:
            continue
        c = rep["collisions"][0]
        a, b = by[c["a"]], by[c["b"]]
        move = c["b"] if c["b"] != SUBJECT and b["on"] != c["a"] else c["a"]     # 人像盡量不動；被壓在下面的也不動
        if move == SUBJECT and (a if c["a"] != SUBJECT else b)["on"] == FLOOR:
            move = c["a"] if c["a"] != SUBJECT else c["b"]
        m, other = by[move], (a if move == c["b"] else b)
        k = 0 if c["overlap_cm"][0] <= c["overlap_cm"][1] else 1
        sign = 1 if m["center"][k] >= other["center"][k] else -1
        items[move]["at"][k] += sign * (c["overlap_cm"][k] / 100 + 0.02)
        notes.append(f"{move} 往旁邊挪 {c['overlap_cm'][k] + 2:.0f} 公分，避開 {other['name']}")
    return spec, list(dict.fromkeys(notes))
