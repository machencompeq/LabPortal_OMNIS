"""網格路的固定工具（blender_kit.py）：純計算的部分、指令怎麼收參數、能不能交給開著視窗的 Blender。

真的開 Blender 跑一遍的那一項預設不跑（它會用到顯卡）。要跑：先裝好 Blender（python host/install.py fetch），再
    OMNIS_M3D_REAL_BLENDER=1 python -m unittest discover -s tests -p test_kit.py
"""
import contextlib
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import blender_kit as K  # noqa: E402    在 Blender 外面也要 import 得起來
import blender_live as L  # noqa: E402
import locate  # noqa: E402


def refuses(argv):
    """這組參數會不會被擋下來（argparse 用 SystemExit(2) 表示不收）。"""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            K.parser().parse_args(argv)
        except SystemExit as e:
            return e.code == 2
    return False


class Pure(unittest.TestCase):
    def test_screen_colour_becomes_linear(self):
        self.assertEqual(K.linear("#ffffff"), (1.0, 1.0, 1.0))
        self.assertEqual(K.linear("000000"), (0.0, 0.0, 0.0))
        self.assertAlmostEqual(K.linear("#808080")[0], 0.2159, places=3)          # 螢幕上的中灰，線性值只有兩成多
        self.assertAlmostEqual(K.linear("#0A0000")[0], 10 / 255 / 12.92, places=6)  # 很暗的那一段是直線
        for bad in ("#fff", "red", "#gggggg", "", "#1234567"):
            with self.assertRaises(ValueError):
                K.linear(bad)

    def test_reference_picture_is_sized_so_the_feet_touch_the_floor(self):
        f = K.ref_frame(300, 400, 1.65, fill=0.9, feet=0.04)
        self.assertAlmostEqual(f["高"], 1.65 / 0.9)
        self.assertAlmostEqual(f["寬"], 1.65 / 0.9 * 0.75)
        self.assertAlmostEqual(f["中心高度"] - f["高"] / 2 + 0.04 * f["高"], 0.0)   # 圖的下緣往上 4% 就是地面
        self.assertAlmostEqual(f["顯示大小"], f["高"])                              # 直的圖：長邊是高
        self.assertAlmostEqual(f["正交比例"], f["高"])
        wide = K.ref_frame(800, 400, 1.0)
        self.assertAlmostEqual(wide["顯示大小"], 2.0)                               # 橫的圖：長邊是寬
        self.assertAlmostEqual(wide["中心高度"], 0.5)                               # 人佔滿整張：圖的下緣就是地面
        mid = K.ref_frame(400, 400, 1.6, fill=0.8)
        self.assertAlmostEqual(mid["中心高度"], 2.0 / 2 - 0.1 * 2.0)                # 沒說腳在哪：當成上下置中
        for fill, feet in ((0, None), (1.2, None), (-1, None), (0.9, 0.2), (0.5, -0.1)):
            with self.assertRaises(ValueError):
                K.ref_frame(300, 400, 1.65, fill, feet)

    def test_three_lights_sit_around_the_camera(self):
        key, fill, rim = K.three_point((0, 0, 0.8), 1.65)
        self.assertEqual([x["名稱"] for x in (key, fill, rim)], list(K.LIGHTS))
        self.assertLess(key["位置"][1], 0)                                          # 相機在 -Y：主光、補光在相機這一側
        self.assertLess(key["位置"][0], 0)                                          # 主光在相機的左手邊
        self.assertGreater(fill["位置"][0], 0)                                      # 補光在右邊
        self.assertLess(fill["位置"][1], 0)
        self.assertGreater(rim["位置"][1], 0)                                       # 輪廓光在背後
        self.assertGreater(key["位置"][2], fill["位置"][2])                         # 主光高、補光低
        d = 1.65 * 1.6
        for x in (key, fill, rim):
            self.assertAlmostEqual(math.dist(x["位置"], (0, 0, 0.8)), d)            # 三盞離模型一樣遠
            self.assertEqual(x["看向"], [0, 0, 0.8])
        self.assertAlmostEqual(key["瓦數"], K.KEY_POWER * d * d)
        self.assertAlmostEqual(fill["瓦數"] / key["瓦數"], 0.4)
        self.assertAlmostEqual(rim["瓦數"] / key["瓦數"], 0.8)
        self.assertGreater(fill["大小"], key["大小"])                               # 補光面積大，陰影才軟
        small = K.three_point((0, 0, 0), 0.3, power=2.0, fill=0.25)
        self.assertAlmostEqual(math.dist(small[0]["位置"], (0, 0, 0)), 1.2)         # 很小的東西：燈也不會貼到臉上
        self.assertAlmostEqual(small[0]["瓦數"], K.KEY_POWER * 2.0 * 1.2 * 1.2)
        self.assertAlmostEqual(small[1]["瓦數"] / small[0]["瓦數"], 0.25)

    def test_lights_follow_the_camera_when_it_is_not_in_front(self):
        key, fill, rim = K.three_point((1, 2, 1), 1.7, toward=(5.0, 0.0))           # 相機在 +X：整組跟著轉
        self.assertGreater(key["位置"][0], 1)
        self.assertLess(key["位置"][1], 2)                                          # 從 +X 看過去，左手邊是 -Y
        self.assertGreater(fill["位置"][1], 2)
        self.assertLess(rim["位置"][0], 1)                                          # 輪廓光到了模型的另一邊
        same = K.three_point((1, 2, 1), 1.7, toward=(0.01, 0.0))                    # 只看方向，不看相機多遠
        self.assertAlmostEqual(same[0]["位置"][0], key["位置"][0])
        self.assertEqual(K.three_point((0, 0, 0), 1.7, toward=(0.0, 0.0))[0]["名稱"], "主光")   # 相機剛好在正上方：不會除以零

    def test_height_band(self):
        self.assertTrue(K.in_band(0.9, 0.45, 0.6, 0.0, 1.8))
        self.assertFalse(K.in_band(0.5, 0.45, 0.6, 0.0, 1.8))
        self.assertTrue(K.in_band(10.5, 0.0, 0.5, 10.0, 12.0))                      # 不是站在地面也照比例算
        self.assertTrue(K.in_band(5.0, 0.0, 1.0, 5.0, 5.0))                         # 沒有高度的模型：不會除以零


class Parser(unittest.TestCase):
    def test_every_tool_takes_its_arguments(self):
        p = K.parser()
        a = p.parse_args(["--blend", "a.blend", "--report", "r.json", "base", "--mesh", "m.glb", "--height-m", "1.7"])
        self.assertEqual((a.tool, a.blend, a.save, a.report, a.mesh, a.height_m, a.name, a.keep, a.no_weld), ("base", "a.blend", None, "r.json", "m.glb", 1.7, "身體", False, False))
        a = p.parse_args(["refs", "--front", "f.png", "--side", "s.png", "--side-faces", "右", "--fill", "0.9"])
        self.assertEqual((a.front, a.side, a.back, a.side_faces, a.fill, a.feet), ("f.png", "s.png", None, "右", 0.9, None))
        a = p.parse_args(["lights"])
        self.assertEqual((a.target, a.mood, a.key, a.fill, a.rim, a.power, a.no_world), (None, "soft", 1.0, 0.4, 0.8, 1.0, False))
        a = p.parse_args(["skin", "--object", "身體"])
        self.assertEqual((a.tone, a.sss, a.scale_mm, a.pores, a.color_map), ("#c9967a", 1.0, 6.0, 0.35, None))
        a = p.parse_args(["garment", "--body", "身體", "--band", "0.45", "0.6", "--fabric", "cotton"])
        self.assertEqual((a.band, a.group, a.selected, a.fabric, a.offset_mm, a.thickness_mm), ([0.45, 0.6], None, False, "cotton", 1.5, 0.8))
        a = p.parse_args(["shot", "--out", "o", "--turntable", "72", "--transparent"])
        self.assertEqual((a.engine, a.samples, a.cameras, a.turntable, a.transparent), ("CYCLES", 256, "all", 72, True))
        a = p.parse_args(["export", "--out", "o", "--formats", "glb,fbx"])
        self.assertEqual((a.formats, a.objects, a.name), ("glb,fbx", "all", "人像"))
        self.assertEqual(p.parse_args(["selftest", "--out", "o"]).engine, "BLENDER_EEVEE")
        self.assertEqual(set(K.TOOL), set(K.TOOLS))                                 # 說明裡列的每一樣都真的有

    def test_bad_requests_are_turned_away(self):
        for argv in ([], ["nonsense"], ["base"], ["skin"], ["shot"], ["export"], ["selftest"],
                     ["garment", "--body", "身體"],                                              # 沒說哪一塊
                     ["garment", "--body", "身體", "--band", "0.4", "0.6", "--group", "泳裝"],  # 兩種圈法只能選一種
                     ["garment", "--body", "身體", "--band", "0.4"],
                     ["garment", "--body", "身體", "--band", "0.4", "0.6", "--fabric", "leather"],
                     ["lights", "--mood", "disco"], ["refs", "--side-faces", "上"], ["shot", "--out", "o", "--engine", "EXEC"],
                     ["base", "--mesh", "m.glb", "--height-m", "高"]):
            self.assertTrue(refuses(argv), argv)

    def test_presets_are_complete(self):
        for name, values in K.FABRICS.items():
            self.assertEqual(len(values), 5, name)
        self.assertEqual({v[0] for v in K.VIEWS.values()}, {"正面", "背面", "側面"})
        self.assertEqual(K.VIEWS["side_left"][1], (1, 0))                           # 臉朝畫面左邊：相機在人的左手邊


class Bridge(unittest.TestCase):
    def test_the_kit_is_on_the_list_the_window_accepts(self):
        self.assertIn("blender_kit", L.SCRIPTS)
        job = json.dumps({"script": "blender_kit", "argv": ["lights", "--mood", "warm"]}).encode()
        self.assertEqual(L.parse_job(job), ("blender_kit", ["lights", "--mood", "warm"]))
        self.assertTrue((ROOT / "blender_kit.py").is_file())                        # 清單上的每一支都在這個資料夾
        for name in L.SCRIPTS:
            self.assertTrue((ROOT / f"{name}.py").is_file(), name)

    def test_background_run_never_executes_code_carried_by_a_blend_file(self):
        seen = []

        def fake(cmd, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "base 做完了\n", "")
        with mock.patch.object(L.subprocess, "run", fake):
            said = L.run_script("blender.exe", "blender_kit", ["base", "--mesh", Path("m.glb"), "--height-m", 1.7])
        cmd = seen[0]
        self.assertEqual(said, "base 做完了\n")
        self.assertEqual(cmd[:2], ["blender.exe", "-b"])
        for flag in ("--factory-startup", "--disable-autoexec"):                    # 不讀使用者的外掛和設定；.blend 裡的程式不跑
            self.assertIn(flag, cmd[:cmd.index("--")])
        self.assertEqual(cmd[cmd.index("--python-exit-code") + 1], "1")             # 腳本出錯要回非零，不能裝沒事
        self.assertTrue(cmd[cmd.index("-P") + 1].endswith("blender_kit.py"))
        self.assertEqual(cmd[cmd.index("--") + 1:], ["base", "--mesh", "m.glb", "--height-m", "1.7"])     # 參數一律是文字
        with mock.patch.object(L.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "場景裡沒有叫「不存在」的物件")):
            with self.assertRaises(L.LiveError) as e:
                L.run_script("blender.exe", "blender_kit", ["skin", "--object", "不存在"])
        self.assertIn("場景裡沒有叫「不存在」的物件", str(e.exception))

    def test_opening_a_blend_file_is_done_with_scripts_off(self):
        text = (ROOT / "blender_kit.py").read_text(encoding="utf-8")
        opens = [line for line in text.splitlines() if "open_mainfile(" in line]
        self.assertEqual(len(opens), 1)
        self.assertIn("use_scripts=False", opens[0])
        for word in ("exec(", "eval(", "__import__(", "os.system", "subprocess"):   # 這支工具只收名稱和數字，沒有「把收到的字當程式跑」的地方
            self.assertNotIn(word, text, word)


@unittest.skipUnless(os.environ.get("OMNIS_M3D_REAL_BLENDER") == "1" and locate.tool("blender"), "要真的開 Blender：設 OMNIS_M3D_REAL_BLENDER=1，並先裝好 Blender")
class RealBlender(unittest.TestCase):
    def test_every_tool_works_in_this_blender(self):
        with tempfile.TemporaryDirectory() as d:
            rep = Path(d) / "report.json"
            try:
                L.run_script(locate.tool("blender"), "blender_kit", ["--report", rep, "selftest", "--out", Path(d) / "out"], timeout=900)
            except L.LiveError as e:
                self.fail(str(e)[-1500:])
            got = json.loads(rep.read_text(encoding="utf-8"))
            self.assertEqual([c["項目"] for c in got["檢查"] if not c["過"]], [])
            self.assertTrue(got["過關"])
            self.assertGreaterEqual(len(got["檢查"]), 14)


if __name__ == "__main__":
    unittest.main()
