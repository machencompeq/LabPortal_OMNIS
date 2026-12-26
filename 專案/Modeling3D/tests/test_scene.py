"""場景規格、位置檢查、請模型寫規格的流程。全部用假模型，不連網、不碰顯卡。

有設 OMNIS_BLENDER（Blender 執行檔的位置）才會跑最後一組：真的在 Blender 裡擺出來再量回來。
"""
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import planner as P          # noqa: E402
import scene_spec as S       # noqa: E402

BUST = [0.45, 0.30, 0.60]
GOOD = {"objects": [{"name": "展示台", "kind": "plinth", "size": [0.5, 0.5, 1.0], "material": "concrete"},
                    {"name": "桌子", "kind": "table", "size": [1.2, 0.6, 0.75], "material": "wood",
                     "beside": {"of": "展示台", "side": "right", "gap": 0.2}},
                    {"name": "杯子", "kind": "cylinder", "size": [0.08, 0.08, 0.1], "on": "桌子", "at": [0.2, 0]}],
        "subject": {"on": "展示台"}, "camera": {"framing": "close"}, "light": {"mood": "warm"}}


def boxes(spec, size=BUST):
    clean, errs = S.validate(spec)
    out, errs2 = S.resolve(clean, size)
    return clean, {b["name"]: b for b in out}, out, errs + errs2


class Validate(unittest.TestCase):
    def test_good_spec_has_no_problems(self):
        _, _, _, errs = boxes(GOOD)
        self.assertEqual(errs, [])

    def test_unknown_fields_are_dropped(self):
        clean, _ = S.validate({**GOOD, "python": "import os", "objects": [{**GOOD["objects"][0], "code": "rm -rf", "script": "x"}]})
        self.assertEqual(set(clean), {"objects", "subject", "backdrop", "camera", "light"})
        self.assertNotIn("code", clean["objects"][0])
        self.assertNotIn("script", clean["objects"][0])

    def test_bad_values_are_reported_in_words(self):
        _, errs = S.validate({"objects": [{"name": "a", "kind": "sofa", "size": [1, 2], "on": "不存在", "material": "gold"},
                                          {"name": "a", "size": [1, 1, 1]}, {"name": "floor", "size": [1, 1, 1]}],
                              "backdrop": {"color": "red"}, "camera": {"lens_mm": 5000, "framing": "wide"}})
        text = "\n".join(errs)
        for word in ("kind", "size", "找不到", "material", "重複", "floor", "#rrggbb", "lens_mm", "framing"):
            self.assertIn(word, text)

    def test_numbers_must_be_real_numbers(self):
        _, errs = S.validate({"objects": [{"name": "a", "size": [float("nan"), "1", True]}]})
        self.assertEqual(sum("要是數字" in e for e in errs), 3)

    def test_nothing_sits_on_the_subject(self):
        clean, errs = S.validate({"objects": [{"name": "帽子", "size": [0.2, 0.2, 0.1], "on": "subject"}]})
        self.assertTrue(any("人像上面" in e for e in errs))
        self.assertEqual(clean["objects"][0]["on"], "floor")

    def test_too_many_objects(self):
        _, errs = S.validate({"objects": [{"name": f"o{i}", "size": [0.1, 0.1, 0.1]} for i in range(30)]})
        self.assertTrue(any("最多" in e for e in errs))

    def test_not_an_object(self):
        self.assertEqual(S.validate([1, 2])[1], ["整份規格要是一個 JSON 物件"])


class Resolve(unittest.TestCase):
    def test_stack_heights_are_computed(self):
        _, by, _, _ = boxes(GOOD)
        self.assertAlmostEqual(by["展示台"]["min"][2], 0)
        self.assertAlmostEqual(by["subject"]["min"][2], 1.0)
        self.assertAlmostEqual(by["subject"]["max"][2], 1.6)
        self.assertAlmostEqual(by["杯子"]["min"][2], 0.75)

    def test_beside_leaves_the_gap(self):
        _, by, _, _ = boxes(GOOD)
        self.assertAlmostEqual(by["桌子"]["min"][0] - by["展示台"]["max"][0], 0.2)

    def test_turned_box_takes_more_room(self):
        _, by, _, _ = boxes({"objects": [{"name": "板", "size": [1.0, 0.2, 0.5], "turn": 90}]})
        self.assertAlmostEqual(by["板"]["max"][0] - by["板"]["min"][0], 0.2)
        self.assertAlmostEqual(by["板"]["max"][1] - by["板"]["min"][1], 1.0)

    def test_loop_is_reported_not_hung(self):
        _, _, _, errs = boxes({"objects": [{"name": "a", "size": [1, 1, 1], "on": "b"}, {"name": "b", "size": [1, 1, 1], "on": "a"}]})
        self.assertTrue(any("繞成一圈" in e for e in errs))

    def test_beside_needs_same_support(self):
        _, _, _, errs = boxes({"objects": [{"name": "桌", "kind": "table", "size": [1, 1, 0.7]},
                                           {"name": "杯", "size": [0.1, 0.1, 0.1], "on": "桌"},
                                           {"name": "椅", "size": [0.4, 0.4, 0.4], "beside": {"of": "杯", "side": "left"}}]})
        self.assertTrue(any("不是放在同一個東西上面" in e for e in errs))


class Audit(unittest.TestCase):
    def test_good_scene_passes(self):
        clean, _, out, _ = boxes(GOOD)
        self.assertTrue(S.audit(out, S.camera(out, clean["camera"]))["ok"])

    def test_overlap_is_a_collision(self):
        _, _, out, _ = boxes({"objects": [{"name": "a", "size": [1, 1, 1]}, {"name": "b", "size": [1, 1, 1], "at": [0.6, 0]}],
                              "subject": {"at": [5, 0]}})
        rep = S.audit(out)
        self.assertEqual([(c["a"], c["b"]) for c in rep["collisions"]], [("a", "b")])
        self.assertEqual(rep["collisions"][0]["overlap_cm"][0], 40.0)

    def test_touching_is_not_a_collision(self):
        _, _, out, _ = boxes({"objects": [{"name": "a", "size": [1, 1, 1]}, {"name": "b", "size": [1, 1, 1], "beside": {"of": "a", "side": "left", "gap": 0}}],
                              "subject": {"at": [5, 0]}})
        self.assertEqual(S.audit(out)["collisions"], [])

    def test_things_fit_under_a_table(self):
        _, _, out, _ = boxes({"objects": [{"name": "桌", "kind": "table", "size": [1.2, 0.8, 0.75]}, {"name": "箱", "size": [0.4, 0.4, 0.5]}],
                              "subject": {"at": [3, 0]}})
        self.assertEqual(S.audit(out)["collisions"], [])
        _, _, out, _ = boxes({"objects": [{"name": "桌", "kind": "table", "size": [1.2, 0.8, 0.75]}, {"name": "箱", "size": [0.4, 0.4, 0.9]}],
                              "subject": {"at": [3, 0]}})
        self.assertEqual(len(S.audit(out)["collisions"]), 1)

    def test_hanging_off_the_edge(self):
        _, _, out, _ = boxes({"objects": [{"name": "台", "size": [0.5, 0.5, 1]}], "subject": {"on": "台", "at": [0.4, 0]}})
        rep = S.audit(out)
        self.assertEqual(rep["overhang"][0]["name"], "subject")
        self.assertIn("會掉下去", S.explain(rep)[0])

    def test_measured_boxes_that_float_are_caught(self):
        _, _, out, _ = boxes(GOOD)
        lifted = [dict(b, min=[b["min"][0], b["min"][1], b["min"][2] + 0.05]) if b["name"] == "杯子" else b for b in out]
        rep = S.audit(lifted)
        self.assertEqual(rep["floating"], [{"name": "杯子", "on": "桌子", "gap_cm": 5.0}])

    def test_something_in_front_blocks_the_camera(self):
        clean, _, out, _ = boxes({"objects": [{"name": "板", "kind": "panel", "size": [1, 0.05, 2], "at": [0, -0.6]}]})
        rep = S.audit(out, S.camera(out, clean["camera"]))
        self.assertEqual(rep["camera"], [{"name": "板", "problem": "blocks"}])
        self.assertIn("擋在鏡頭", S.explain(rep)[0])

    def test_camera_inside_something(self):
        clean, _, out, _ = boxes({"objects": [{"name": "牆", "size": [4, 0.5, 3], "at": [0, -2.6]}], "camera": {"framing": "medium"}})
        self.assertIn({"name": "牆", "problem": "inside"}, S.audit(out, S.camera(out, clean["camera"]))["camera"])


class Camera(unittest.TestCase):
    def test_close_up_frames_the_face(self):
        clean, by, out, _ = boxes(GOOD)
        cam = S.camera(out, clean["camera"])
        self.assertAlmostEqual(cam["look_at"][2], 1.0 + 0.68 * 0.6, places=3)
        self.assertAlmostEqual(cam["focus_m"], 0.55 * 0.6 / (2 * 12 / 85), places=3)      # 畫面高 = 距離 × 24 / 鏡頭
        self.assertLess(cam["location"][1], by["subject"]["min"][1])

    def test_longer_lens_stands_further_back(self):
        clean, _, out, _ = boxes(GOOD)
        near = S.camera(out, {**clean["camera"], "lens_mm": 50})["focus_m"]
        far = S.camera(out, {**clean["camera"], "lens_mm": 135})["focus_m"]
        self.assertAlmostEqual(far / near, 135 / 50, places=3)

    def test_a_given_view_looks_where_the_head_really_is(self):
        clean, by, out, _ = boxes(GOOD)
        who, h = by["subject"], by["subject"]["size"][2]
        cam = S.camera(out, clean["camera"], view=(0.8, 0.5, 0.05, -0.1))
        want = [who["center"][0] + 0.05 * h, who["center"][1] - 0.1 * h, who["min"][2] + 0.8 * h]
        for got, right in zip(cam["look_at"], want):
            self.assertAlmostEqual(got, right, places=3)
        self.assertEqual(cam["pivot"], cam["look_at"][:2])                                    # 轉盤繞著頭的中軸轉，不是繞著整個身體的中間
        self.assertEqual(cam["fstop"], 0)                                                     # 給人檢查細節的：不要景深，整張都要清楚
        plain = S.camera(out, clean["camera"], view=(0.8, 0.5))
        self.assertAlmostEqual(plain["look_at"][0], who["center"][0], places=3)
        self.assertNotIn("pivot", plain)
        self.assertGreater(S.camera(out, clean["camera"])["fstop"], 0)                        # 沒有指定取景的（場景照）照舊有景深

    def test_full_shows_everything(self):
        clean, _, out, _ = boxes(GOOD)
        self.assertGreater(S.camera(out, {**clean["camera"], "framing": "full"})["focus_m"], S.camera(out, {**clean["camera"], "framing": "medium"})["focus_m"])


class AutoFix(unittest.TestCase):
    def test_colliding_things_are_pushed_apart(self):
        clean, _ = S.validate({"objects": [{"name": "a", "size": [1, 1, 1], "at": [2, 0]}, {"name": "b", "size": [1, 1, 1], "at": [2.6, 0]}]})
        fixed, notes = S.auto_fix(clean, BUST)
        out, _ = S.resolve(fixed, BUST)
        self.assertTrue(S.audit(out)["ok"])
        self.assertTrue(notes)

    def test_overhang_is_pulled_back(self):
        clean, _ = S.validate({"objects": [{"name": "台", "size": [0.5, 0.5, 1]}], "subject": {"on": "台", "at": [0.4, 0.3]}})
        fixed, notes = S.auto_fix(clean, BUST)
        out, _ = S.resolve(fixed, BUST)
        self.assertTrue(S.audit(out)["ok"])
        self.assertIn("拉回", notes[0])

    def test_original_is_untouched(self):
        clean, _ = S.validate({"objects": [{"name": "a", "size": [1, 1, 1]}, {"name": "b", "size": [1, 1, 1], "at": [0.5, 0]}]})
        before = json.dumps(clean, sort_keys=True)
        S.auto_fix(clean, BUST)
        self.assertEqual(json.dumps(clean, sort_keys=True), before)


class Fake:
    """照順序回覆的假模型。記下每次收到的訊息。"""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, messages):
        self.seen.append([dict(m) for m in messages])
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class Plan(unittest.TestCase):
    def test_first_answer_is_good(self):
        fake = Fake(json.dumps(GOOD, ensure_ascii=False))
        r = P.plan("放在展示台上", BUST, ask=fake)
        self.assertTrue(r["ok"])
        self.assertEqual(r["rounds"], 1)
        self.assertEqual(len(fake.seen), 1)
        self.assertIn("0.45", fake.seen[0][0]["content"])

    def test_json_wrapped_in_chatter_is_found(self):
        text = "好的，以下是規格：\n```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```\n希望有幫助 {不是 json}"
        self.assertTrue(P.plan("x", BUST, ask=Fake(text))["ok"])
        self.assertEqual(P.extract_json('前面 {"a": "有 } 括號"} 後面'), {"a": "有 } 括號"})
        self.assertIsNone(P.extract_json("完全沒有"))
        self.assertIsNone(P.extract_json("{壞掉"))

    def test_problems_go_back_to_the_model(self):
        bad = {"objects": [{"name": "a", "size": [1, 1, 1]}, {"name": "b", "size": [1, 1, 1], "at": [0.5, 0]}], "subject": {"at": [3, 0]}}
        good = {"objects": [{"name": "a", "size": [1, 1, 1]}, {"name": "b", "size": [1, 1, 1], "beside": {"of": "a", "side": "right"}}], "subject": {"at": [3, 0]}}
        fake = Fake(json.dumps(bad), json.dumps(good))
        r = P.plan("兩個箱子", BUST, ask=fake)
        self.assertTrue(r["ok"])
        self.assertEqual(r["rounds"], 2)
        self.assertIn("卡在一起", fake.seen[1][-1]["content"])
        self.assertEqual(r["notes"], [])

    def test_no_json_then_json(self):
        fake = Fake("我不確定你要什麼", json.dumps(GOOD, ensure_ascii=False))
        r = P.plan("x", BUST, ask=fake)
        self.assertTrue(r["ok"])
        self.assertIn("找不到 JSON", fake.seen[1][-1]["content"])

    def test_stubborn_model_is_stopped_and_fixed_by_program(self):
        bad = {"objects": [{"name": "a", "size": [1, 1, 1]}, {"name": "b", "size": [1, 1, 1], "at": [0.5, 0]}], "subject": {"at": [3, 0]}}
        fake = Fake(json.dumps(bad))
        r = P.plan("x", BUST, ask=fake)
        self.assertEqual(len(fake.seen), 3)                    # 最多問三次，不會一直問下去
        self.assertTrue(r["ok"])
        self.assertTrue(any("挪" in n for n in r["notes"]))

    def test_model_that_never_gives_json_falls_back(self):
        r = P.plan("x", BUST, ask=Fake("抱歉我做不到"))
        self.assertTrue(r["ok"])
        self.assertIn("預設場景", r["notes"][0])
        self.assertEqual(r["spec"]["subject"]["on"], "展示台")

    def test_blocked_camera_is_turned_away(self):
        blocked = {"objects": [{"name": "板", "kind": "panel", "size": [1, 0.05, 2], "at": [0, -0.6]}]}
        r = P.plan("x", BUST, ask=Fake(json.dumps(blocked)))
        self.assertTrue(r["ok"])
        self.assertTrue(any("鏡頭轉" in n for n in r["notes"]))

    def test_layout_carries_no_model_text(self):
        evil = {**GOOD, "note": "__import__('os').system('x')", "objects": [{**GOOD["objects"][0], "cmd": "import os"}]}
        lay = P.layout(P.plan("x", BUST, ask=Fake(json.dumps(evil, ensure_ascii=False))))
        text = json.dumps(lay, ensure_ascii=False)
        self.assertNotIn("import", text)
        self.assertEqual(set(lay), {"boxes", "camera", "backdrop", "light"})

    def test_empty_reply(self):
        r = P.plan("x", BUST, ask=Fake(""))
        self.assertTrue(r["ok"])


@unittest.skipUnless(os.environ.get("OMNIS_BLENDER"), "沒有設 OMNIS_BLENDER，略過真的 Blender")
class InBlender(unittest.TestCase):
    def test_blender_puts_things_where_the_program_said(self):
        r = P.plan("x", BUST, ask=Fake(json.dumps(GOOD, ensure_ascii=False)))
        with tempfile.TemporaryDirectory() as d:
            report = P.build(r, Path(d), os.environ["OMNIS_BLENDER"])
            measured = {b["name"]: b for b in json.loads((Path(d) / "measured.json").read_text(encoding="utf-8"))}
            self.assertTrue((Path(d) / "scene.blend").exists())
        self.assertTrue(report["ok"], report)
        for b in r["boxes"]:
            for k in range(3):
                self.assertAlmostEqual(measured[b["name"]]["min"][k], b["min"][k], delta=0.02, msg=b["name"])
                self.assertAlmostEqual(measured[b["name"]]["max"][k], b["max"][k], delta=0.02, msg=b["name"])

    def test_the_mesh_person_seen_from_the_photo_camera_is_the_photo(self):
        """網格、貼圖、光、相機一路換算到 Blender，再從照片的相機算出來：站在同一個位置，照著照片修幾輪以後顏色也一樣。左右、上下、前後弄反一個都對不上。"""
        import numpy as np
        import blender_live as L
        import few_geo as G
        import hair
        import mesh as M
        import relight
        import tune
        from PIL import Image
        from test_few import view
        shots = [view(a) for a in (0, 90, 180, -90)]
        for v in shots[1:]:
            v.rank = .8
        tall = [v.cam.lift(v.depth)[..., 1] for v in shots]
        zones = {v.name: np.where(~v.ok, 255, np.where(y < -.62, 1, np.where(y < -.2, 0, 3))).astype(np.uint8) for v, y in zip(shots, tall)}      # 頭頂是頭髮，往下是臉，再往下是衣服
        lamp, solid = .1 + 1.2 * np.exp(-((relight.around(24) - (.5, -.6, -.62)) ** 2).sum(1) / .5), G.Skin(shots, .012)                              # 右上前方一大片光
        for v in shots:                                             # 有真的光影的照片：每一種東西本來的顏色 × 那一點照到多少光
            p, k = v.cam.lift(v.depth)[v.ok].astype(np.float32), zones[v.name][v.ok]
            own = np.array([(.5, .33, .25), (.08, .05, .04), (0, 0, 0), (.03, .05, .12)])[k] * (1 + .25 * np.sin(60 * p[:, 1:2]))
            v.image[v.ok] = tune.screen(own * (relight.sky(solid, p, v.normal[v.ok].astype(np.float32)) @ lamp / 3)[:, None])
        with tempfile.TemporaryDirectory() as d:
            d, cam = Path(d), shots[0].cam
            (d / "mesh").mkdir()
            M.write(G.Skin(shots, .012), shots, [[shots[0]], shots[1:]], [shots[0]], {}, zones, 512, d / "mesh", lambda t: None)
            hair.main(["--mesh", str(d / "mesh" / "person.npz"), "--out", str(d / "mesh" / "hair.npz"), "--many", "300"])
            M.negatives([(Image.fromarray((shots[0].image * 255 + .5).astype(np.uint8)), shots[0].alpha, cam)], d / "mesh" / "photos")
            L.run_script(os.environ["OMNIS_BLENDER"], "blender_person", ["--mesh", d / "mesh", "--out", d / "out", "--spin", "90", "--samples", 32, "--max-side", 360, "--rounds", 3])
            got, side = (np.asarray(Image.open(d / "out" / n).convert("RGBA"), float) / 255 for n in ("photo_00.png", "spin_+090.png"))
            rounds = json.loads((d / "out" / "person.json").read_text(encoding="utf-8"))["每一輪差幾階"]
            self.assertTrue((d / "out" / "person.blend").stat().st_size > 100_000)
        on, want = got[..., 3] > .5, shots[0].alpha > .5
        self.assertEqual(on.shape, want.shape)
        self.assertGreater((on & want).sum() / (on | want).sum(), .95)
        for wide, limit in ((np.abs(tall[0] + .4) < .15, .012), (tall[0] > -.1, .012), (tall[0] < -.66, .03)):       # 臉、衣服、頭髮
            self.assertLess(np.median(np.abs(got[..., :3] - shots[0].image).max(-1)[want & wide]), limit)
        self.assertEqual(len(rounds), 4)                            # 修之前，和三輪各量一次
        self.assertLess(rounds[-1]["臉"], rounds[0]["臉"] / 2)
        self.assertGreater((side[..., 3] > .5).sum(), 2000)

    def layers(self, path: Path) -> None:
        """兩團半透明的灰色，一前一後（前面深、後面淺）。疊起來該是多少可以用手算：(0.5×0.2 + 0.5×0.5×0.8) ÷ 0.75 = 0.4，不透明度 0.75。"""
        import numpy as np
        names = ["x", "y", "z"] + [f"f_dc_{i}" for i in range(3)] + [f"f_rest_{i}" for i in range(45)] + ["opacity"] + [f"scale_{i}" for i in range(3)] + [f"rot_{i}" for i in range(4)]
        a = np.zeros(2, dtype=[(n, "<f4") for n in names])
        a["y"], a["rot_0"] = (-0.2, 0.2), 1.0                       # 不透明度 0.5 存成 0（反 sigmoid）
        for i in range(3):
            a[f"f_dc_{i}"], a[f"scale_{i}"] = (np.array([0.2, 0.8]) - 0.5) / 0.28209479177387814, math.log(0.3)
        head = "ply\nformat binary_little_endian 1.0\nelement vertex 2\n" + "".join(f"property float {n}\n" for n in names) + "end_header\n"
        path.write_bytes(head.encode("ascii") + a.tobytes())

    def middle(self, path: Path, side: int = 5):
        import numpy as np
        from PIL import Image
        with Image.open(path) as im:
            a = np.asarray(im.convert("RGBA"), float) / 255
        y, x = a.shape[0] // 2, a.shape[1] // 2
        return a, a[y - side:y + side, x - side:x + side].mean((0, 1))

    def test_see_through_layers_add_up_like_the_trainer(self):
        """Blender 平常先換成線性光再疊，這裡會變成 0.51。"""
        import blender_live as L
        import toy
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.layers(d / "two.ply")
            q, t = toy.camera_at((0, -2, 0))
            toy.write_text(d / "sparse", [{"id": 1, "q": q, "t": t, "camera_id": 1, "name": "a.png"}])
            L.run_script(os.environ["OMNIS_BLENDER"], "blender_views", ["--subject", d / "two.ply", "--sparse", d / "sparse", "--names", "a.png", "--out", d / "out", "--samples", 1024])
            _, got = self.middle(d / "out" / "a.png")
        self.assertAlmostEqual(got[3], 0.75, delta=0.03)
        for v in got[:3]:
            self.assertAlmostEqual(v, 0.4, delta=0.02)

    def test_the_person_is_laid_on_the_backdrop_by_screen_values(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.layers(d / "two.ply")
            r = P.studio((0.5, 0.5, 0.5), "medium", view=(0.5, 3.0))
            P.build(r, d / "out", os.environ["OMNIS_BLENDER"], subject=str(d / "two.ply"), render=True, turntable=2, width=300, turn_width=300, aspect=1.0, samples=1024, save_blend=False)
            a, still = self.middle(d / "out" / "render.png", 3)
            _, turn = self.middle(d / "out" / "turn_000.jpg", 3)
            self.assertEqual(sorted(f.name for f in (d / "out").glob("*.png")), ["render.png"])         # 疊圖用的暫存檔不留下來
        back = a[130:170, 8:16, :3].mean((0, 1))                    # 旁邊沒有人的地方：背景本來的顏色
        for got in (still, turn):
            for k in range(3):
                self.assertAlmostEqual(got[k], 0.75 * 0.4 + 0.25 * back[k], delta=0.03)


    def test_a_crooked_person_stands_in_the_middle_at_full_height(self):
        """相機算出來的世界是歪的。人擺正以後要站在正中間、照填的高度，轉一圈也不會左右晃。直接量算出來的圖。"""
        import numpy as np
        from PIL import Image
        rng, Q = np.random.default_rng(0), np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])
        man = np.vstack([rng.uniform([-.2, -.1, 0], [.2, .1, 1.0], (30000, 3)), rng.uniform([-3, -3, -3], [3, 3, -2], (30, 3))]) @ Q.T + [3, -2, 5]
        names = ["x", "y", "z"] + [f"f_dc_{i}" for i in range(3)] + [f"f_rest_{i}" for i in range(45)] + ["opacity"] + [f"scale_{i}" for i in range(3)] + [f"rot_{i}" for i in range(4)]
        a = np.zeros(len(man), dtype=[(n, "<f4") for n in names])
        a["x"], a["y"], a["z"], a["rot_0"], a["opacity"] = *man.T, 1.0, 6.0
        for i in range(3):
            a[f"f_dc_{i}"], a[f"scale_{i}"] = -0.5 / 0.28209479177387814, math.log(0.006)
        head = f"ply\nformat binary_little_endian 1.0\nelement vertex {len(a)}\n" + "".join(f"property float {n}\n" for n in names) + "end_header\n"
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "man.ply").write_bytes(head.encode("ascii") + a.tobytes())
            (d / "man.json").write_text(json.dumps({"rotation": Q.T.tolist()}), encoding="utf-8")
            P.build(P.studio((.4, .2, 1.0), "medium", view=(0.5, 1.25)), d / "out", os.environ["OMNIS_BLENDER"], subject=str(d / "man.ply"), turntable=4, turn_width=300, aspect=1.0, samples=32, save_blend=False)
            for k, wide in ((0, .4), (1, .2), (2, .4), (3, .2)):
                with Image.open(d / "out" / f"turn_{k:03d}.jpg") as im:
                    dark = np.asarray(im.convert("L"), float) < 60
                xs, ys = np.nonzero(dark.sum(0) > 30)[0], np.nonzero(dark.sum(1) > 10)[0]
                self.assertAlmostEqual((xs[0] + xs[-1]) / 2, 149.5, delta=4, msg=k)                     # 站在正中間
                self.assertAlmostEqual(ys[-1] - ys[0], 300 / 1.25, delta=12, msg=k)                      # 照填的高度
                self.assertAlmostEqual(xs[-1] - xs[0], wide * 300 / 1.25, delta=12, msg=k)


if __name__ == "__main__":
    unittest.main()
