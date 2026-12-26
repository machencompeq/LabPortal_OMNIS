"""安裝腳本（host/install.py）：只從官方來源下載、大小和檢查碼對不上就刪、壓縮檔裡往外跑的路徑不收、固定工具的自我檢查怎麼算過關。
不連網路（下載換成假的）、不開 Blender。"""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "host"))

import blender_live as L  # noqa: E402
import gpu_guard as G  # noqa: E402
import install as I  # noqa: E402
import locate  # noqa: E402

URL = "https://github.com/someone/tool/releases/download/v1/tool.bin"


class Reply:
    """假的下載回應。"""

    def __init__(self, data: bytes, status: int = 200):
        self.buf, self.status, self.headers = io.BytesIO(data), status, {"Content-Length": str(len(data))}

    def read(self, n=-1):
        return self.buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def serving(data: bytes, seen: list, ranges: bool = True):
    """假的網站：記下每一次請求；ranges=False 時假裝不支援「接著抓」。"""
    def opener(req, timeout=0):
        seen.append((req.full_url, dict(req.headers)))
        start = int(req.headers["Range"].split("=")[1].rstrip("-")) if "Range" in req.headers else 0
        if start and ranges:
            return Reply(data[start:], 206)
        return Reply(data, 200)
    return opener


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return fn(*args, **kw), out.getvalue()


def item(data: bytes, **more) -> dict:
    base = {"名稱": "tool", "顯示": "測試工具", "版本": "1.0", "預設": True, "網址": URL, "大小": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "解壓縮": False, "執行檔": "tool.bin"}
    return {**base, **more}


class Download(unittest.TestCase):
    def test_only_https_from_the_listed_official_hosts(self):
        with tempfile.TemporaryDirectory() as d:
            seen = []
            for url in ("http://github.com/x/y.zip", "https://evil.example.com/blender.zip", "https://github.com.evil.example/x.zip",
                        "ftp://download.blender.org/x.zip", "file:///C:/x.zip", "https://127.0.0.1/x.zip"):
                with self.assertRaises(I.Fail, msg=url):
                    I.download(url, Path(d) / "x", None, serving(b"x", seen))
            self.assertEqual(seen, [])                                              # 被擋下來的連一次請求都沒送出去
            self.assertEqual(list(Path(d).iterdir()), [])
            self.assertEqual(I.HOSTS, {"download.blender.org", "github.com", "huggingface.co", "storage.googleapis.com"})

    def test_downloads_and_picks_up_where_it_stopped(self):
        data = bytes(range(256)) * 40
        with tempfile.TemporaryDirectory() as d:
            dst, seen = Path(d) / "tool.bin", []
            I.download(URL, dst, len(data), serving(data, seen))
            self.assertEqual(dst.read_bytes(), data)
            self.assertNotIn("Range", seen[0][1])
            self.assertFalse((Path(d) / "tool.bin.part").exists())
            dst.unlink()
            (Path(d) / "tool.bin.part").write_bytes(data[:1000])                    # 上次抓到一半
            I.download(URL, dst, len(data), serving(data, seen))
            self.assertEqual(seen[-1][1]["Range"], "bytes=1000-")
            self.assertEqual(dst.read_bytes(), data)
            dst.unlink()
            (Path(d) / "tool.bin.part").write_bytes(b"\0" * 1000)                   # 對方不支援接著抓：整個重來，不會把舊的半截接在前面
            I.download(URL, dst, len(data), serving(data, seen, ranges=False))
            self.assertEqual(dst.read_bytes(), data)
            dst.unlink()
            (Path(d) / "tool.bin.part").write_bytes(b"\0" * (len(data) + 5))        # 半截比整個檔還大：丟掉重抓
            I.download(URL, dst, len(data), serving(data, seen))
            self.assertEqual(dst.read_bytes(), data)

    def test_a_broken_connection_is_reported_plainly(self):
        def opener(req, timeout=0):
            raise OSError("連線被重設")
        with tempfile.TemporaryDirectory() as d, self.assertRaises(I.Fail) as e:
            I.download(URL, Path(d) / "x", 10, opener)
        self.assertIn("再跑一次會從中斷的地方接著抓", str(e.exception))


class Unpack(unittest.TestCase):
    def pack(self, path: Path, names: dict) -> Path:
        with zipfile.ZipFile(path, "w") as z:
            for n, body in names.items():
                z.writestr(n, body)
        return path

    def test_paths_that_climb_out_are_refused_whole(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for bad in ("../evil.txt", "a/../../evil.txt", "/abs/evil.txt", "C:/Windows/evil.txt"):
                z = self.pack(d / "bad.zip", {"ok.txt": "好", bad: "壞"})
                try:
                    I.unpack(z, d / "out")
                except I.Fail as e:
                    self.assertIn("往外跑的路徑", str(e))
                else:                                                               # 這個系統把它當成資料夾裡面的路徑：那就一定要落在裡面
                    self.assertTrue(all((d / "out").resolve() in f.resolve().parents for f in (d / "out").rglob("*") if f.is_file()), bad)
                    import shutil
                    shutil.rmtree(d / "out")
                self.assertFalse((d / "evil.txt").exists(), bad)
                self.assertFalse((d / "out.tmp").exists(), bad)                     # 被擋下來時，解到一半的東西不留
            self.assertFalse((d.parent / "evil.txt").exists())

    def test_a_normal_archive_replaces_the_old_folder(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "out").mkdir()
            (d / "out" / "舊的.txt").write_text("x", encoding="utf-8")
            I.unpack(self.pack(d / "ok.zip", {"bin/tool.exe": "新的", "說明.txt": "y"}), d / "out")
            self.assertEqual(sorted(f.relative_to(d / "out").as_posix() for f in (d / "out").rglob("*") if f.is_file()), ["bin/tool.exe", "說明.txt"])


class Fetch(unittest.TestCase):
    def go(self, home: Path, items: list, data: bytes, extra=(), seen=None):
        with mock.patch.object(I, "manifest", lambda: items):
            return quiet(I.main, ["fetch", "--home", str(home), "--any-system", *extra], opener=serving(data, [] if seen is None else seen))

    def test_installs_records_and_does_not_fetch_twice(self):
        data = b"tool" * 500
        with tempfile.TemporaryDirectory() as d:
            home, seen = Path(d), []
            code, said = self.go(home, [item(data)], data, seen=seen)
            self.assertEqual(code, 0, said)
            rec = locate.installed(home)["tool"]
            self.assertEqual((rec["版本"], rec["sha256"]), ("1.0", hashlib.sha256(data).hexdigest()))
            self.assertEqual(Path(rec["路徑"]).read_bytes(), data)
            self.assertEqual(locate.tool("tool", home), rec["路徑"])
            code, said = self.go(home, [item(data)], data, seen=seen)
            self.assertIn("裝過了", said)
            self.assertEqual(len(seen), 1)                                          # 第二次沒有再下載

    def test_wrong_size_or_wrong_checksum_is_deleted_and_not_installed(self):
        data = b"tool" * 500
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            code, said = self.go(home, [item(data, sha256="0" * 64)], data)          # 內容被換過：檢查碼對不上
            self.assertEqual(code, 1)
            self.assertIn("sha256 對不上", said)
            self.assertEqual(locate.installed(home), {})
            self.assertEqual([f.name for f in (home / "dl").iterdir()], [])          # 壞的檔案不留
            code, said = self.go(home, [item(data, 大小=len(data) + 7)], data)       # 大小跟清單不一樣
            self.assertEqual(code, 1)
            self.assertIn("大小跟清單不一樣", said)
            self.assertEqual([f.name for f in (home / "dl").iterdir() if not f.name.endswith(".part")], [])
            self.assertEqual(locate.installed(home), {})
            self.assertFalse((home / "tools").exists())

    def test_a_file_without_an_official_checksum_is_pinned_the_first_time(self):
        first, other = b"A" * 2000, b"B" * 2000
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            code, said = self.go(home, [item(first, sha256=None)], first)
            self.assertEqual(code, 0, said)
            self.assertIn("已經記下來", said)
            self.assertEqual(locate.installed(home)["tool"]["sha256"], hashlib.sha256(first).hexdigest())
            (home / "dl" / "tool.bin").unlink()
            code, said = self.go(home, [item(other, sha256=None)], other, extra=["--again"])     # 之後同一個網址換了內容：不收
            self.assertEqual(code, 1)
            self.assertIn("sha256 對不上", said)

    def test_a_new_version_of_the_same_size_replaces_the_download_and_leaves_the_old_install_alone(self):
        """原版和快速版的繪圖模型，檔名和大小一模一樣，內容不同：要重抓，不能拿上一版的來用，也不能說官方的檔案壞了。"""
        old, new = b"A" * 2000, b"B" * 2000
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            self.go(home, [item(old)], old)
            before = Path(locate.tool("tool", home))
            code, said = self.go(home, [item(new, 版本="2.0")], new)
            self.assertEqual(code, 0, said)
            self.assertEqual((before.read_bytes(), Path(locate.tool("tool", home)).read_bytes()), (old, new))

    def test_optional_items_need_their_flag_and_unknown_names_are_refused(self):
        data = b"x" * 100
        items = [item(data), item(data, 名稱="mp-face", 預設=False, 旗標="--with-points", 執行檔="f.task"),
                 item(data, 名稱="big", 預設=False, 旗標="--with-models", 執行檔="b.safetensors")]
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            self.assertEqual(self.go(home, items, data)[0], 0)
            self.assertEqual(set(locate.installed(home)), {"tool"})                 # 預設只裝一定要有的
            self.assertEqual(self.go(home, items, data, extra=["--with-points"])[0], 0)
            self.assertEqual(set(locate.installed(home)), {"tool", "mp-face"})
            self.assertEqual(self.go(home, items, data, extra=["--only", "big"])[0], 0)
            self.assertEqual(set(locate.installed(home)), {"tool", "mp-face", "big"})
            code, said = self.go(home, items, data, extra=["--only", "nope"])
            self.assertEqual(code, 1)
            self.assertIn("清單裡沒有「nope」", said)

    def several(self) -> tuple[dict, dict]:
        """一項裡有好幾個模型：檔名會一樣，各放各的資料夾。"""
        body = {"box/model.safetensors": b"box" * 300, "box/config.json": b"{1}", "cut/model.safetensors": b"cut" * 400, "cut/config.json": b"{22}"}
        files = [{"網址": f"https://huggingface.co/someone/{p.split('/')[0]}/resolve/{'a' * 40}/{p.split('/')[1]}", "大小": len(b), "sha256": hashlib.sha256(b).hexdigest(), "放在": p}
                 for p, b in body.items()]
        t = {"名稱": "matte", "顯示": "去背模型", "版本": "2026-12-25", "預設": True, "大小": sum(map(len, body.values())), "解壓縮": False, "執行檔": "cut/model.safetensors", "檔案": files}
        return t, {f["網址"]: body[f["放在"]] for f in files}

    def go_several(self, home: Path, t: dict, web: dict, seen: list, extra=()):
        def opener(req, timeout=0):
            seen.append(req.full_url)
            return Reply(web[req.full_url])
        with mock.patch.object(I, "manifest", lambda: [t]):
            return quiet(I.main, ["fetch", "--home", str(home), "--any-system", *extra], opener=opener)

    def test_one_item_can_be_several_files_in_their_own_folders(self):
        t, web = self.several()
        with tempfile.TemporaryDirectory() as d:
            home, seen = Path(d), []
            code, said = self.go_several(home, t, web, seen)
            self.assertEqual(code, 0, said)
            main = Path(locate.tool("matte", home))
            self.assertEqual(main.parts[-2:], ("cut", "model.safetensors"))
            for f in t["檔案"]:
                self.assertEqual((main.parent.parent / f["放在"]).read_bytes(), web[f["網址"]], f["放在"])
            self.assertEqual(locate.installed(home)["matte"]["sha256"], hashlib.sha256(web[t["檔案"][2]["網址"]]).hexdigest())
            self.assertEqual(len(seen), 4)
            self.go_several(home, t, web, seen)
            self.assertEqual(len(seen), 4)                                          # 裝過了：不再下載

    def test_a_model_this_computer_already_has_is_not_downloaded_again(self):
        """用 Hugging Face 的工具抓過同一個版本就直接拿來用，照樣核對；內容不對就不收，也不能動到原本那一份。"""
        t, web = self.several()
        f = t["檔案"][0]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(Path(d) / "hub")}):
            have, seen = Path(d) / "hub" / "models--someone--box" / "snapshots" / ("a" * 40) / "model.safetensors", []
            have.parent.mkdir(parents=True)
            have.write_bytes(web[f["網址"]])
            code, said = self.go_several(Path(d) / "a", t, web, seen)
            self.assertEqual(code, 0, said)
            self.assertNotIn(f["網址"], seen)
            self.assertEqual(len(seen), 3)
            have.write_bytes(b"?" * f["大小"])
            code, said = self.go_several(Path(d) / "b", t, web, [])
            self.assertEqual(code, 1)
            self.assertIn("sha256 對不上", said)
            self.assertTrue(have.is_file())

    def test_the_models_for_few_photos_are_the_ones_the_program_loads(self):
        """few.py 從「執行檔」往上兩層找 pointmap 和 painter 兩個資料夾。"""
        t = {t["名稱"]: t for t in I.manifest()}["few"]
        have = {f["放在"] for f in I.files(t)}
        self.assertEqual(t["執行檔"], "pointmap/model.safetensors")
        self.assertTrue({"pointmap/config.json", "painter/model_index.json", "painter/text_encoder/config.json", "painter/transformer/config.json", "painter/vae/diffusion_pytorch_model.safetensors",
                         "painter/processor/tokenizer.json", "painter/LICENSE"} <= have)
        texts = [f for f in I.files(t) if f["放在"].startswith("painter/text_encoder/") and f["放在"].endswith(".safetensors")]         # few_net.py 讀這個資料夾裡全部的 safetensors：只能有一套，不能新舊混在一起
        self.assertEqual(len({f["網址"].split("/resolve/")[0] for f in texts}), 1)
        self.assertTrue(16e9 < sum(f["大小"] for f in texts) < 19e9)

    def test_one_bad_file_stops_the_whole_item_but_the_good_ones_are_kept_for_next_time(self):
        t, web = self.several()
        with tempfile.TemporaryDirectory() as d:
            home, seen = Path(d), []
            broken = {**web, t["檔案"][2]["網址"]: b"XXX" * 400}
            code, said = self.go_several(home, t, broken, seen)
            self.assertEqual(code, 1)
            self.assertIn("sha256 對不上", said)
            self.assertEqual(locate.installed(home), {})
            self.assertFalse((home / "tools").exists())                             # 沒有全部核對過，一個檔都不裝
            seen.clear()
            code, said = self.go_several(home, t, web, seen)
            self.assertEqual(code, 0, said)
            self.assertEqual(seen, [f["網址"] for f in t["檔案"][2:]])               # 前兩個好的留著，只補後面兩個

    def old_format(self, body: bytes, clean: bytes, **more) -> tuple[dict, str]:
        """官方只有 .bin 的一項：下載原檔、洗好才裝。"""
        url = f"https://huggingface.co/someone/cut/resolve/{'b' * 40}/pytorch_model.bin"
        f = {"放在": "cut/model.safetensors", "大小": len(clean), "sha256": hashlib.sha256(clean).hexdigest(), "轉檔": {"網址": url, "大小": len(body), "sha256": hashlib.sha256(body).hexdigest(), **more}}
        return {"名稱": "matte", "顯示": "去背模型", "版本": "2026-12-26", "預設": True, "大小": len(clean), "解壓縮": False, "執行檔": f["放在"], "檔案": [f]}, url

    def test_an_old_format_model_is_washed_first_and_the_original_is_not_kept(self):
        raw, clean = b"OLD!" * 300, b"new!" * 200
        with tempfile.TemporaryDirectory() as d:
            home, script = Path(d) / "h", Path(d) / "wash.py"
            script.write_text("import sys\nd = open(sys.argv[1], 'rb').read()\nassert d == b'OLD!' * 300\nopen(sys.argv[2], 'wb').write(b'new!' * 200)\n", encoding="utf-8")
            with mock.patch.object(I, "WASH", script), mock.patch.object(locate, "torch_python", lambda: sys.executable):
                t, url = self.old_format(raw, clean)
                code, said = self.go_several(home, t, {url: raw}, [])
                self.assertEqual(code, 0, said)
                self.assertEqual(Path(locate.tool("matte", home)).read_bytes(), clean)
                self.assertEqual(sorted(p.name for p in home.rglob("*") if p.is_file()), ["installed.json", "model.safetensors", "model.safetensors"])       # 原檔沒有留在任何地方
                t, url = self.old_format(raw, clean, sha256="0" * 64)                 # 原檔被換過：不會拿去讀
                code, said = self.go_several(Path(d) / "h2", t, {url: raw}, [])
                self.assertEqual(code, 1)
                self.assertIn("sha256 對不上", said)
                t, url = self.old_format(raw, b"else" * 200)                          # 洗出來的跟清單記的不一樣：不收
                code, said = self.go_several(Path(d) / "h3", t, {url: raw}, [])
                self.assertEqual(code, 1)
                self.assertIn("sha256 對不上", said)
                self.assertFalse((Path(d) / "h3" / "tools").exists())
                script.write_text("raise SystemExit('檔案裡有不是數字的東西，不轉')", encoding="utf-8")
                t, url = self.old_format(raw, clean)
                code, said = self.go_several(Path(d) / "h4", t, {url: raw}, [])
                self.assertEqual(code, 1)
                self.assertIn("轉格式沒有成功：檔案裡有不是數字的東西，不轉", said)
            with mock.patch.object(locate, "torch_python", lambda: None):
                code, said = self.go_several(Path(d) / "h5", t, {url: raw}, [])
                self.assertEqual(code, 1)
                self.assertIn("要有 PyTorch", said)

    @unittest.skipUnless(locate.torch_python(), "這台沒有 PyTorch")
    def test_washing_reads_numbers_only_and_never_runs_what_is_inside(self):
        """真的 PyTorch：普通的權重轉出來一模一樣；夾帶程式的檔案不會被執行，也轉不出東西。"""
        make = """
import os, sys, torch
class Bad:
    def __reduce__(self): return os.mkdir, (sys.argv[3],)
torch.save({"a.weight": torch.arange(6.).reshape(2, 3).T, "b": torch.ones(4, dtype=torch.int64)}, sys.argv[1])
torch.save({"a.weight": torch.ones(2), "x": Bad()}, sys.argv[2])
"""
        read = "import sys, torch; from safetensors.torch import load_file; r = load_file(sys.argv[1]); assert torch.equal(r['a.weight'], torch.arange(6.).reshape(2, 3).T) and r['b'].tolist() == [1] * 4"
        with tempfile.TemporaryDirectory() as d:
            good, bad, ran, out = (str(Path(d) / n) for n in ("good.bin", "bad.bin", "ran", "out.safetensors"))
            py = [locate.torch_python(), "-I", "-X", "utf8"]
            subprocess.run([*py, "-c", make, good, bad, ran], check=True, capture_output=True)
            done = subprocess.run([*py, str(I.WASH), good, out], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stderr)
            subprocess.run([*py, "-c", read, out], check=True, capture_output=True)
            done = subprocess.run([*py, str(I.WASH), bad, out + "2"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(done.returncode, 0)
            self.assertFalse(Path(ran).exists())
            self.assertFalse(Path(out + "2").exists())

    def test_the_real_list_is_well_formed(self):
        names = set()
        for t in I.manifest():
            self.assertNotIn(t["名稱"], names)
            names.add(t["名稱"])
            self.assertTrue(t["預設"] or t.get("旗標") in ("--with-points", "--with-models", "--with-few"), t["名稱"])
            files = I.files(t)
            self.assertEqual(t["大小"], sum(f["大小"] for f in files), t["名稱"])
            self.assertIn(t["執行檔"], [f["放在"] for f in files], t["名稱"])
            self.assertEqual(len({f["放在"] for f in files}), len(files), t["名稱"])
            for f in files:
                raw = f.get("轉檔")
                if raw:                                                               # 官方只有舊格式：原檔和洗好的都要有固定的檢查碼
                    self.assertTrue(raw["sha256"] and f["sha256"] and raw["大小"] > 0, t["名稱"])
                    self.assertTrue(f["放在"].endswith(".safetensors"), t["名稱"])
                else:
                    self.assertFalse(I.urlparse(f["網址"]).path.lower().endswith((".pt", ".pth", ".ckpt", ".pkl", ".bin", ".py")), t["名稱"])
                host = I.urlparse((raw or f)["網址"])
                self.assertEqual(host.scheme, "https", t["名稱"])
                self.assertIn(host.hostname, I.HOSTS, t["名稱"])
                self.assertGreater(f["大小"], 0)
                self.assertTrue(f["sha256"] is None or len(f["sha256"]) == 64, t["名稱"])
                self.assertFalse(f["放在"].lower().endswith((".pt", ".pth", ".ckpt", ".pkl", ".bin", ".py")), t["名稱"])    # 會夾帶程式的格式不收
                self.assertNotIn("..", f["放在"])
                if host.hostname == "huggingface.co":
                    self.assertRegex(host.path, r"/resolve/[0-9a-f]{40}/", t["名稱"])                 # 固定版本
        self.assertTrue({"blender", "brush", "colmap", "matte"} <= {t["名稱"] for t in I.manifest() if t["預設"]})

    def test_the_matting_models_are_the_ones_the_program_loads(self):
        """matte_net.py 從「執行檔」往上兩層找三個資料夾。"""
        import matte_net
        t = {t["名稱"]: t for t in I.manifest()}["matte"]
        have = {f["放在"] for f in I.files(t)}
        for folder in matte_net.FOLDERS:
            self.assertIn(f"{folder}/model.safetensors", have)
            self.assertIn(f"{folder}/config.json", have)
        self.assertEqual(t["執行檔"], "vitmatte/model.safetensors")


class Packages(unittest.TestCase):
    """裝 Python 套件：已經裝著的東西不去動，會互相蓋掉的不硬裝。"""

    LINES = (ROOT / "host" / "requirements.txt").read_text(encoding="utf-8").splitlines()

    def names(self, have):
        keep, why = I.plan_deps(self.LINES, set(have))
        return [ln.split(">")[0].split(";")[0].strip() for ln in keep], why

    def test_a_clean_python_gets_everything(self):
        got, why = self.names([])
        self.assertEqual(got, ["numpy", "pillow", "scipy", "pi-heif", "opencv-contrib-python", "mediapipe"])
        self.assertEqual(why, [])
        keep, _ = I.plan_deps(self.LINES, set())
        self.assertFalse([ln for ln in keep if ln.lstrip().startswith("#") or not ln.strip()])      # 註解和空行不交給 pip

    def test_another_opencv_means_no_mediapipe_this_time(self):
        got, why = self.names(["opencv-python-headless", "numpy"])
        self.assertEqual(got, ["numpy", "pillow", "scipy", "pi-heif"])
        self.assertEqual(len(why), 1)
        self.assertIn("opencv-python-headless", why[0])
        self.assertIn("pip uninstall -y opencv-python-headless", why[0])
        self.assertIn("虛擬環境", why[0])
        got, why = self.names(["opencv-python", "opencv-python-headless"])
        self.assertIn("pip uninstall -y opencv-python opencv-python-headless", why[0])
        got, why = self.names(["opencv-python", "opencv-contrib-python"])                           # 已經有 contrib 版：照裝
        self.assertIn("mediapipe", got)
        self.assertEqual(why, [])

    def test_deps_hands_pip_a_file_and_says_why_things_were_skipped(self):
        seen = {}

        def fake_run(cmd, **k):
            seen["cmd"] = cmd
            seen["text"] = Path(cmd[-1]).read_text(encoding="utf-8")
            return mock.Mock(returncode=0)
        out = io.StringIO()
        with mock.patch.object(I, "distributions", return_value={"opencv-python-headless"}), mock.patch.object(I.subprocess, "run", fake_run), \
                contextlib.redirect_stdout(out):
            code = I.deps(None)
        self.assertEqual(code, 0)
        self.assertEqual(seen["cmd"][:5], [sys.executable, "-m", "pip", "install", "-r"])
        self.assertNotIn("mediapipe", seen["text"])
        self.assertNotIn("opencv", seen["text"])
        self.assertIn("numpy", seen["text"])
        self.assertIn("△ 這個 Python 已經裝了 opencv-python-headless", out.getvalue())
        self.assertIn("套件裝好了", out.getvalue())
        self.assertFalse(Path(seen["cmd"][-1]).exists())                                            # 暫時的檔案用完就刪
        with mock.patch.object(I, "distributions", return_value=set()), mock.patch.object(I.subprocess, "run", return_value=mock.Mock(returncode=1)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(I.deps(None), 1)
        self.assertIn("套件沒有裝完", out.getvalue())

    def test_distributions_reads_this_python(self):
        with tempfile.TemporaryDirectory() as d:                    # 不假設環境裡有 pip：放一個假的套件進去看
            info = Path(d) / "Some_Tool-1.0.dist-info"
            info.mkdir()
            (info / "METADATA").write_text("Metadata-Version: 2.1\nName: Some_Tool\nVersion: 1.0\n", encoding="utf-8")
            with mock.patch.object(sys, "path", [d, *sys.path]):
                have = I.distributions()
        self.assertIn("some-tool", have)
        self.assertTrue(all(n == n.lower() and "_" not in n for n in have))


class Check(unittest.TestCase):
    """這台機器夠不夠。"""
    heif = "1.4"

    def go(self, home: Path, tools: dict, python):
        with mock.patch.object(locate, "torch_python", lambda: python), mock.patch.object(I, "gate_open", return_value=True), mock.patch.object(I, "ollama_loaded", return_value=[]), \
                mock.patch.object(locate, "installed", lambda h: tools), mock.patch.object(I, "packages", return_value={"numpy": "2", "pillow": "12", "scipy": "1", "opencv": "4", "mediapipe": None, "pi-heif": self.heif}), \
                mock.patch.object(I.shutil, "disk_usage", return_value=mock.Mock(free=100e9)), mock.patch.object(I, "gpu", return_value=None):
            return quiet(I.main, ["check", "--home", str(home), "--json"])

    def test_matting_needs_its_models_and_a_python_with_torch(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "x"
            exe.write_text("", encoding="utf-8")
            all_ = {t["名稱"]: {"版本": t["版本"], "路徑": str(exe)} for t in I.manifest() if t["預設"]}
            code, said = self.go(Path(d), all_, "py")
            self.assertEqual(code, 0, said)
            self.assertIn("✓ 去背", said)
            code, said = self.go(Path(d), all_, None)                               # 沒有它也能跑，只是背景要靠裁切拿掉：提醒，不擋
            self.assertEqual(code, 0, said)
            self.assertIn("△ 去背", said)
            self.assertIn("生圖", said)
            code, said = self.go(Path(d), {k: v for k, v in all_.items() if k != "matte"}, "py")
            self.assertEqual(code, 1)
            self.assertIn("去背模型", said)
            self.assertNotIn(str(Path(d)), said)                                    # 這份會貼到 issue：不能有路徑

    def test_says_when_iphone_photos_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "x"
            exe.write_text("", encoding="utf-8")
            all_ = {t["名稱"]: {"版本": t["版本"], "路徑": str(exe)} for t in I.manifest() if t["預設"]}
            self.assertIn("✓ HEIC", self.go(Path(d), all_, "py")[1])
            self.heif = None
            code, said = self.go(Path(d), all_, "py")
            self.assertEqual(code, 0, said)                                         # JPEG 照樣能跑：提醒，不擋
            self.assertIn("△ HEIC", said)


class KitCheck(unittest.TestCase):
    def reports(self, verdicts: dict, said: str = "Cycles 算圖用：顯卡（OPTIX）"):
        """假的 Blender：照 verdicts 寫出每個引擎的自我檢查結果；值是 None 就當它當掉了。"""
        ran = []

        def run_script(blender, script, argv, session=None, log=None, timeout=0):
            argv = [str(v) for v in argv]
            engine = argv[argv.index("--engine") + 1]
            ran.append((script, engine, session))
            ok = verdicts[engine]
            if ok is None:
                raise L.LiveError("Blender 沒有跑完：\n記憶體不夠")
            rep = Path(argv[argv.index("--report") + 1])
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(json.dumps({"過關": ok, "檢查": [{"項目": "衣服沒有穿進身體", "過": ok, "量到": ""}, {"項目": "六種格式都匯出了", "過": True, "量到": ""}],
                                       "各工具": {"shot": {"說明": said if engine == "CYCLES" else ""}}}, ensure_ascii=False), encoding="utf-8")
            if not ok:
                raise L.LiveError("自我檢查沒有全過")
            return ""
        return ran, run_script

    @contextlib.contextmanager
    def lease(self, job, need, wait, **kw):
        yield None

    def check(self, home: Path, verdicts: dict, mode: str = "background", **patches):
        ran, run_script = self.reports(verdicts)
        with mock.patch.object(L, "run_script", run_script), mock.patch.object(G, "borrow", patches.get("borrow", self.lease)):
            return I.kit_check("blender.exe", home, mode), ran

    def test_both_engines_must_pass(self):
        with tempfile.TemporaryDirectory() as d:
            got, ran = self.check(Path(d), {"BLENDER_EEVEE": True, "CYCLES": True})
            self.assertTrue(got["過關"])
            self.assertEqual([(s, e) for s, e, _ in ran], [("blender_kit", "BLENDER_EEVEE"), ("blender_kit", "CYCLES")])
            self.assertEqual(got["Cycles"]["算圖用"], "Cycles 算圖用：顯卡（OPTIX）")   # 實驗室要看的：Cycles 有沒有用到顯卡
            got, _ = self.check(Path(d), {"BLENDER_EEVEE": True, "CYCLES": False})
            self.assertFalse(got["過關"])
            self.assertEqual(got["Cycles"]["沒過的項目"], ["衣服沒有穿進身體"])
            self.assertTrue(got["EEVEE"]["過關"])
            got, _ = self.check(Path(d), {"BLENDER_EEVEE": None, "CYCLES": True})       # 一個當掉：另一個照樣做完，整體不算過
            self.assertFalse(got["過關"])
            self.assertIn("Blender 沒有跑完", got["EEVEE"]["原因"])
            self.assertTrue(got["Cycles"]["過關"])

    def test_it_waits_for_the_card_like_everything_else(self):
        asked = []

        @contextlib.contextmanager
        def busy(job, need, wait, **kw):
            asked.append((job, need, wait))
            raise G.Busy("等了 600 秒顯卡還是沒空")
            yield
        with tempfile.TemporaryDirectory() as d:
            got, ran = self.check(Path(d), {"BLENDER_EEVEE": True, "CYCLES": True}, borrow=busy)
            self.assertEqual(got, {"過關": False, "原因": "等了 600 秒顯卡還是沒空"})
            self.assertEqual(ran, [])                                               # 沒借到就不開 Blender
            self.assertEqual(asked, [("3D 人像：固定工具自我檢查", I.KIT_MIB, I.KIT_WAIT_S)])

    def test_a_slow_answer_still_counts_as_open(self):
        """仲裁器回答前要先問 nvidia-smi 和 Ollama，處理器滿載時要好幾秒。2026-12-25 在顯卡主機上只等 2 秒，開著的仲裁器被寫成「沒開」。"""
        import gpu_lease

        class Slow(BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(2.3)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"lease": null}')

            def log_message(self, *a):
                pass
        with ThreadingHTTPServer(("127.0.0.1", 0), Slow) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            with mock.patch.object(gpu_lease, "CONTROL", f"http://127.0.0.1:{srv.server_address[1]}"):
                self.assertTrue(I.gate_open())
            srv.shutdown()

    def test_live_mode_closes_only_the_window_it_opened(self):
        class Fake:
            was_open, jobs = False, []

            def __init__(self, root):
                pass

            def alive(self):
                return Fake.was_open

            @classmethod
            def open(cls, blender, home):
                return cls(home)

            def run(self, script, argv, timeout=0):
                Fake.jobs.append(script)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(L, "Session", Fake):
            got, ran = self.check(Path(d), {"BLENDER_EEVEE": True, "CYCLES": True}, mode="live")
            self.assertTrue(got["過關"])
            self.assertTrue(all(isinstance(s, Fake) for _, _, s in ran))            # 兩次都交給開著的視窗
            self.assertEqual(Fake.jobs, [L.QUIT])                                   # 自己開的：做完關掉
            Fake.was_open, Fake.jobs = True, []
            self.check(Path(d), {"BLENDER_EEVEE": True, "CYCLES": True}, mode="live")
            self.assertEqual(Fake.jobs, [])                                         # 本來就開著的：不動它


if __name__ == "__main__":
    unittest.main()
