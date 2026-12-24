"""照片上的特徵點和分區（MediaPipe，只用處理器，不佔顯卡）。

    python face_points.py <照片或資料夾…> --out <資料夾> [--base] [--home 工具資料夾]

每張照片在 <資料夾>/points/ 寫一個 <檔名>.json，camera_fit.py --points 直接吃：
    {"photo", "width", "height", "face": [[x, y, z], …478 個], "blink": 眨眼程度 0 到 1, "turn_deg": 臉往左右轉幾度, "nod_deg": 抬頭低頭幾度,
     "iris_px": 虹膜直徑幾個像素, "hands": [{"side": 左或右, "points": [[x, y], …21 個]}]}
    x、y 是像素（左上角是 0,0）；z 是相對深度，單位跟 x 一樣，越小越靠近鏡頭。
--base：另外從最正面的那一張寫出 <資料夾>/base_marks.json（camera_fit.py --base 要的那批點：公尺、Z 朝上、人面向 -Y）。
        大小用虹膜的直徑換算：人的虹膜直徑幾乎都是 11.7 公釐，所以不用知道相機和距離也能知道臉多大。
接著：python camera_fit.py --base <資料夾>/base_marks.json --points <資料夾>/points --out <資料夾>/fit

流程裡的用途（run.py 會自己叫，不用手動）：
    疊圖驗收時，照片和算圖各抓一次特徵點，量每一點差幾個像素；並把照片分成臉、頭髮、身體皮膚、衣服，各區各算一次顏色和細節。

要先裝：模型 python host/install.py fetch --with-points；函式庫 pip install mediapipe。
沒裝的話 overlay_extra() 回 None，流程照常跑，只是少了特徵點和分區的數字。
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

import locate

IRIS_MM = 11.7                                       # 人的虹膜直徑（公釐）。每個人差不到半公釐，拿來當尺
IRIS = ((469, 471), (474, 476))                      # 兩眼虹膜左右兩端的點
FACE_POINTS = 478
PARTS = {"頭髮": 1, "身體皮膚": 2, "臉": 3, "衣服": 4}  # 分區模型的類別編號（0 是背景、5 是配件）
MODELS = {"face": "mp-face", "hand": "mp-hand", "pose": "mp-pose", "parts": "mp-parts"}
EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")
BLINK_MAX = 0.5                                      # 眨眼程度超過這個，這一張的眼睛就不能當依據


def models(home=None) -> dict:
    """裝了哪幾個模型：{"face": 路徑, …}，沒裝的不在裡面。"""
    h = locate.home(str(home) if home else None)
    return {k: p for k, name in MODELS.items() if (p := locate.tool(name, h))}


@contextlib.contextmanager
def _hush():
    """MediaPipe 每開一個模型會往錯誤輸出印幾十行跟使用者無關的訊息，這段時間先導到別處。"""
    try:
        fd = sys.__stderr__.fileno()
        keep = os.dup(fd)
    except (AttributeError, OSError, ValueError):
        yield
        return
    with open(os.devnull, "wb") as null:
        os.dup2(null.fileno(), fd)
        try:
            yield
        finally:
            os.dup2(keep, fd)
            os.close(keep)


def _pixels(image) -> np.ndarray:
    """各種來源的圖變成（高, 寬, 3）的 0 到 255 整數。有透明度的先墊在中灰上：算圖的背景是透明的，墊黑的臉會找不到。"""
    if isinstance(image, (str, Path)):
        from PIL import Image, ImageOps
        with Image.open(image) as im:
            image = np.asarray(ImageOps.exif_transpose(im).convert("RGBA"))
    x = np.asarray(image)
    if x.dtype != np.uint8:
        x = np.clip(np.rint(x.astype(np.float32) * 255.0), 0, 255).astype(np.uint8)
    if x.ndim == 2:
        x = np.repeat(x[..., None], 3, axis=2)
    if x.shape[2] == 4:
        a = x[..., 3:4].astype(np.float32) / 255.0
        x = np.rint(x[..., :3] * a + 128.0 * (1.0 - a)).astype(np.uint8)
    return np.ascontiguousarray(x[..., :3])


def turn_of(matrix) -> tuple[float, float]:
    """從 MediaPipe 給的臉部姿勢矩陣算出：臉往左右轉幾度、抬頭低頭幾度。正面是 (0, 0)。"""
    r = np.asarray(matrix, dtype=np.float64)[:3, :3]
    return math.degrees(math.atan2(r[0, 2], r[2, 2])), math.degrees(math.asin(max(-1.0, min(1.0, -r[1, 2]))))


def iris_px(xy: np.ndarray) -> float:
    """虹膜直徑幾個像素（兩眼平均）。"""
    return float(np.mean([np.linalg.norm(xy[a] - xy[b]) for a, b in IRIS]))


def base_marks(face: dict) -> np.ndarray:
    """一張正面照的特徵點 → 那批點在空間裡的位置 (478, 3)：公尺、Z 朝上、人面向 -Y（相機在 -Y），原點在這批點的中心。
    大小用虹膜直徑換算，所以眼睛那個深度的大小是準的；比眼睛遠的部位在照片上比較小，整張臉會被算小一點
    （70 公分拍大約小 7%，1.5 公尺 3%，3 公尺不到 2%）。深度是模型估的（不是量的）。這兩樣之後都由 camera_fit 用其他角度的照片修正。"""
    xy, z = np.asarray(face["xy"], dtype=np.float64), np.asarray(face["z"], dtype=np.float64)
    wide = iris_px(xy)
    if wide < 1e-6:
        raise ValueError("虹膜太小，量不出大小。照片裡的臉要大一點")
    m = IRIS_MM / 1000.0 / wide                       # 一個像素是幾公尺
    pts = np.column_stack([xy[:, 0] * m, z * m, -xy[:, 1] * m])       # 畫面往右是 +X、越遠是 +Y、畫面往上是 +Z
    return pts - pts.mean(axis=0)


class Detector:
    """特徵點和分區。模型用到才載，載一次重複用。"""

    def __init__(self, home=None):
        self.paths = models(home)
        self._made = {}

    def _task(self, kind: str):
        if kind not in self.paths:
            return None
        if kind not in self._made:
            from mediapipe.tasks.python import BaseOptions, vision
            base = BaseOptions(model_asset_path=self.paths[kind])
            with _hush():
                if kind == "face":
                    made = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                        base_options=base, num_faces=1, output_face_blendshapes=True, output_facial_transformation_matrixes=True))
                elif kind == "hand":
                    made = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(base_options=base, num_hands=2))
                elif kind == "pose":
                    made = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(base_options=base))
                else:
                    made = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
                        base_options=base, output_category_mask=True, output_confidence_masks=False))
            self._made[kind] = made
        return self._made[kind]

    @staticmethod
    def _image(px: np.ndarray):
        import mediapipe as mp
        return mp.Image(image_format=mp.ImageFormat.SRGB, data=px)

    def face(self, image) -> dict | None:
        """臉上的 478 個點。找不到臉回 None。xy 是像素，z 的單位跟 x 一樣。"""
        task = self._task("face")
        if task is None:
            return None
        px = _pixels(image)
        h, w = px.shape[:2]
        with _hush():
            r = task.detect(self._image(px))
        if not r.face_landmarks:
            return None
        lm = r.face_landmarks[0]
        xy = np.array([[p.x * w, p.y * h] for p in lm], dtype=np.float64)
        shapes = {c.category_name: float(c.score) for c in r.face_blendshapes[0]} if r.face_blendshapes else {}
        turn, nod = turn_of(r.facial_transformation_matrixes[0]) if r.facial_transformation_matrixes else (0.0, 0.0)
        return {"xy": xy, "z": np.array([p.z * w for p in lm], dtype=np.float64), "width": w, "height": h,
                "blink": max(shapes.get("eyeBlinkLeft", 0.0), shapes.get("eyeBlinkRight", 0.0)), "turn_deg": turn, "nod_deg": nod}

    def hands(self, image) -> list:
        """每隻手 21 個點（像素）和它是左手還是右手。"""
        task = self._task("hand")
        if task is None:
            return []
        px = _pixels(image)
        h, w = px.shape[:2]
        with _hush():
            r = task.detect(self._image(px))
        return [{"side": "左" if side[0].category_name == "Left" else "右", "points": np.array([[p.x * w, p.y * h] for p in lm], dtype=np.float64)}
                for lm, side in zip(r.hand_landmarks, r.handedness)]

    def body(self, image):
        """身體 33 個點（像素）和每一點看不看得到（0 到 1）。找不到人回 None。"""
        task = self._task("pose")
        if task is None:
            return None
        px = _pixels(image)
        h, w = px.shape[:2]
        with _hush():
            r = task.detect(self._image(px))
        if not r.pose_landmarks:
            return None
        lm = r.pose_landmarks[0]
        return {"xy": np.array([[p.x * w, p.y * h] for p in lm], dtype=np.float64), "seen": np.array([float(p.visibility or 0.0) for p in lm])}

    def regions(self, image) -> dict:
        """照片分成幾區：名稱 → 跟照片一樣大的遮罩（True 是屬於這一區）。沒裝分區模型就是空的。"""
        task = self._task("parts")
        if task is None:
            return {}
        with _hush():
            r = task.segment(self._image(_pixels(image)))
        kind = np.asarray(r.category_mask.numpy_view())
        kind = kind[..., 0] if kind.ndim == 3 else kind
        return {name: kind == k for name, k in PARTS.items()}

    def close(self) -> None:
        for task in self._made.values():
            with contextlib.suppress(Exception), _hush():
                task.close()
        self._made = {}


def overlay_extra(home=None, detector=None):
    """給 overlay.run() 的 extra：每一對（照片、算圖）多量特徵點誤差，並把照片分區。
    沒裝 MediaPipe 或沒裝臉部模型時回 None（流程照常，只是沒有這兩樣數字）。"""
    det = detector
    if det is None:
        try:
            import mediapipe  # noqa: F401
        except ImportError:
            return None
        det = Detector(home)
        if "face" not in det.paths:
            return None

    def extra(stem: str, photo, render):
        more = {}
        a, b = det.face(photo), det.face(render)
        if a is not None and b is not None:
            more["pa"], more["pb"], more["unit_px"] = a["xy"], b["xy"], iris_px(a["xy"])     # 虹膜當尺：誤差可以換成公釐
        else:
            print(f"「{stem}」的{'照片' if a is None else '算圖'}上找不到臉，這一張不量特徵點", flush=True)
        parts = det.regions(photo)
        if parts:
            more["regions"] = parts
        return more or None
    return extra


def record(det: Detector, path: Path) -> dict | None:
    """一張照片的紀錄（camera_fit 要的格式）。找不到臉回 None。"""
    px = _pixels(path)
    f = det.face(px)
    if f is None:
        return None
    return {"photo": path.name, "width": f["width"], "height": f["height"],
            "face": [[round(float(x), 3), round(float(y), 3), round(float(z), 3)] for (x, y), z in zip(f["xy"], f["z"])],
            "blink": round(f["blink"], 3), "turn_deg": round(f["turn_deg"], 1), "nod_deg": round(f["nod_deg"], 1), "iris_px": round(iris_px(f["xy"]), 2),
            "hands": [{"side": hand["side"], "points": np.round(hand["points"], 2).tolist()} for hand in det.hands(px)]}


def most_frontal(rows: list[dict]) -> dict | None:
    """最正面、眼睛又是睜開的那一張（拿來當底模特徵點的來源）。"""
    open_eyes = [r for r in rows if r["blink"] <= BLINK_MAX] or rows
    return min(open_eyes, key=lambda r: abs(r["turn_deg"]) + abs(r["nod_deg"]) * 0.5) if open_eyes else None


def gather(sources: list) -> list[Path]:
    files = []
    for s in sources:
        p = Path(s)
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.suffix.lower() in EXT)
        elif p.is_file() and p.suffix.lower() in EXT:
            files.append(p)
    return files


def main(argv=None, detector=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="抓照片上的臉部特徵點（478 點）和手的點，寫成 camera_fit.py 吃的格式")
    ap.add_argument("src", nargs="+", help="照片，或放照片的資料夾，可以給好幾個")
    ap.add_argument("--out", required=True, help="輸出資料夾：裡面的 points/ 每張照片一個 json")
    ap.add_argument("--base", action="store_true", help="另外從最正面的那一張寫出 base_marks.json")
    ap.add_argument("--home", help="工具資料夾（模型裝在這裡）")
    a = ap.parse_args(argv)
    files = gather(a.src)
    if not files:
        print("來源裡沒有圖片")
        return 2
    det = detector
    if det is None:
        try:
            import mediapipe  # noqa: F401
        except ImportError:
            print("這個 Python 沒有裝 mediapipe：pip install mediapipe")
            return 2
        det = Detector(a.home)
        if "face" not in det.paths:
            print("臉部特徵點的模型還沒裝：python host/install.py fetch --with-points")
            return 2
    out = Path(a.out)
    (out / "points").mkdir(parents=True, exist_ok=True)
    rows, lost = [], []
    for f in files:
        r = record(det, f)
        if r is None:
            lost.append(f.name)
            print(f"✗ {f.name}：找不到臉")
            continue
        (out / "points" / (f.stem + ".json")).write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        rows.append(r)
        eyes = "，眼睛是閉的（這一張的眼睛不能當依據）" if r["blink"] > BLINK_MAX else ""
        print(f"✓ {f.name}：臉往{'右' if r['turn_deg'] > 0 else '左'}轉 {abs(r['turn_deg']):.0f} 度，虹膜 {r['iris_px']:.1f} 個像素，手 {len(r['hands'])} 隻{eyes}")
    if a.base and rows:
        best = most_frontal(rows)
        face = {"xy": np.array(best["face"])[:, :2], "z": np.array(best["face"])[:, 2]}
        try:
            marks = base_marks(face)
        except ValueError as e:
            print(f"底模特徵點沒有寫出來：{e}")
            return 1
        (out / "base_marks.json").write_text(json.dumps({"來源": best["photo"], "marks": np.round(marks, 6).tolist()}, ensure_ascii=False), encoding="utf-8")
        width = float(np.ptp(marks[:, 0])) * 1000
        print(f"底模特徵點取自最正面的 {best['photo']}（轉 {abs(best['turn_deg']):.0f} 度）：臉寬 {width:.0f} 公釐。深度是估的，要靠其他角度的照片修正")
    if detector is None:
        det.close()
    print(f"{len(rows)} 張有抓到臉" + (f"，{len(lost)} 張沒有" if lost else ""))
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
