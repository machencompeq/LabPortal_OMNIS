"""照著真照片修顏色：從拍照的那台相機算一張，跟照片比，哪裡差多少就在貼圖和髮絲上補多少，再算一張，直到一樣。

只改顏色，不改形狀。先補大片的（光估錯一點、材質吃光多一點），再補小片的（鼻翼旁邊的陰影）。
皮膚、頭髮、衣服分開算，交界才不會互相沾到。照片看不到的地方跟著同一種東西的平均改，照片拍到的和沒拍到的才接得起來。
只用 numpy，在 Blender 裡面跑（blender_person.py），場景不用重開。
"""
import numpy as np

from few_geo import Cam, blur, enlarge, shrink
from mesh import KINDS, bake

WIDE = 0.05, 0.02, 0.008, 0.008      # 公尺。每一輪一次補多大片的差別
FINEST = 2.5                         # 像素。再小就會把沒對準的五官描兩次
ONCE, WHOLE = (.70, 1.45), (.35, 2.2)                  # 一輪最多改幾倍；全部加起來最多改幾倍
POWER = .95
FADE = .3                            # 照片看得到幾成以上才完全聽它的（mesh.py 的 seen）
DARK = .002                          # 很暗的地方，兩個都加一點再比，才不會被雜訊帶著跑


def linear(c):
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def screen(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)


def zones(cam: Cam, v: np.ndarray, kind: np.ndarray, seen: np.ndarray) -> np.ndarray:
    """照片上的每個像素是哪一種東西（KINDS 的第幾種）：看得到的頂點投到照片上，旁邊最多的那一種算數。沒有的是 255。"""
    on = np.flatnonzero(seen > .02)
    x, y, _ = cam.see(v[on])
    i, j = np.floor(y).astype(int), np.floor(x).astype(int)
    ok = (i >= 0) & (i < cam.h) & (j >= 0) & (j < cam.w)
    votes = [blur(np.bincount((i * cam.w + j)[ok & (kind[on] == k)], minlength=cam.h * cam.w).reshape(cam.h, cam.w), 1.5) for k in range(len(KINDS))]
    return np.where(np.max(votes, 0) > 1e-3, np.argmax(votes, 0), 255).astype(np.uint8)


def shrunk(a: np.ndarray, k: int) -> np.ndarray:
    """每 k×k 格取平均，邊緣不滿的補 0。"""
    h, w = a.shape[:2]
    a = np.pad(a, [(0, -h % k), (0, -w % k)] + [(0, 0)] * (a.ndim - 2))
    return a.reshape(a.shape[0] // k, k, a.shape[1] // k, k, *a.shape[2:]).mean((1, 3))


def gap(want: np.ndarray, got: np.ndarray, on: np.ndarray, wide: float) -> tuple[np.ndarray, np.ndarray, int]:
    """（照片是算圖的幾倍取對數, 說得準的地方, 縮小了幾倍）。都是線性光；on 是要比的像素，wide 是附近多大一片一起看（像素）。"""
    k = max(1, int(wide // 3))
    a, b, m = (blur(shrunk(x * on[..., None], k), wide / k) for x in (want, got, np.ones((*on.shape, 1), np.float32)))
    return np.log((a + DARK * m + 1e-9) / (b + DARK * m + 1e-9)) * (m > .02), m[..., 0] > .02, k


def at(a: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """圖上（橫、直）的值，旁邊四格照距離平均；圖外面的拿最邊邊的。"""
    x, y = np.clip(x - .5, 0, a.shape[1] - 1.001), np.clip(y - .5, 0, a.shape[0] - 1.001)
    i, j = y.astype(int), x.astype(int)
    s, t = (y - i)[:, None], (x - j)[:, None]
    return (a[i, j] * (1 - t) + a[i, np.minimum(j + 1, a.shape[1] - 1)] * t) * (1 - s) + (a[np.minimum(i + 1, a.shape[0] - 1), j] * (1 - t) + a[np.minimum(i + 1, a.shape[0] - 1), np.minimum(j + 1, a.shape[1] - 1)] * t) * s


class Tuner:
    """一個人的顏色要改幾倍。shots 是每張照片：(相機, 照片 H×W×4，0 到 1)，跟算圖一樣大；seen 是 頂點×照片，每張照片看得到幾成。"""

    def __init__(self, g: dict, shots: list, strands: dict | None = None):
        self.g, self.shots, self.strands = g, [(cam, linear(a[..., :3]).astype(np.float32), a[..., 3]) for cam, a in shots], strands
        self.where = [zones(cam, g["v"], g["kind"], g["seen"][:, i]) for i, (cam, _) in enumerate(shots)]
        self.total = [np.zeros((self.half(s), self.half(s), 3), np.float32) if (g["sheet"] == s).any() else None for s in range(2)]            # 到目前為止改了幾倍（對數）
        self.lock = None if strands is None else np.zeros((len(strands["points"]), 3), np.float32)

    def half(self, sheet: int) -> int:
        """改幾倍的那張圖用貼圖的一半大就夠：差別都是一片一片的。"""
        return self.g["size"][sheet] // 2

    def off(self, renders: list[np.ndarray]) -> dict:
        """每一種東西跟照片差幾階（0 到 255，三個顏色裡差最多的那個，取中位數）。"""
        out = {}
        for (_, want, alpha), a, where in zip(self.shots, renders, self.where):
            solid = shrink((alpha > .98) & (a[..., 3] > .98), 1)
            for k in np.unique(where[where < 255]):
                on = solid & (where == k)
                if on.sum() >= 50:
                    out.setdefault(KINDS[k], []).append((float(np.median(np.abs(screen(want[on]) - a[..., :3][on]).max(-1)) * 255), int(on.sum())))
        return {k: round(sum(a * n for a, n in v) / sum(n for _, n in v), 1) for k, v in out.items()}

    def step(self, renders: list[np.ndarray], wide: float) -> None:
        """看一輪算圖（H×W×4，0 到 1），把還差的補進 total。"""
        g, maps, mean, many = self.g, [], np.zeros((len(KINDS), 3)), np.zeros(len(KINDS))
        for i, ((cam, want, alpha), a, where) in enumerate(zip(self.shots, renders, self.where)):
            got, solid = linear(a[..., :3]).astype(np.float32), shrink((alpha > .98) & (a[..., 3] > .98), 1)
            near = max(FINEST, wide * cam.f / float(np.median(cam.see(g["v"][g["seen"][:, i] > .3])[2]))) if (g["seen"][:, i] > .3).any() else FINEST
            rows = {}
            for k in np.unique(where[where < 255]):
                on = solid & (where == k)
                if on.sum() < 50:
                    continue
                d, sure, _ = rows[k] = gap(want, got, on, near)
                mean[k] += d[sure].mean(0) * on.sum()
                many[k] += on.sum()
            maps.append(rows)
        mean = mean / np.maximum(many, 1)[:, None]
        mean[many == 0] = 0

        def color(p, corner, w):
            return self._much(maps, mean, p, g["kind"][corner[np.arange(len(w)), w.argmax(1)]], (g["seen"][corner] * w[..., None]).sum(1))
        for s, total in enumerate(self.total):
            if total is not None:
                on, n = g["sheet"] == s, len(total)
                self.total[s] = self._add(total, bake(g["v"], g["q"][on], g["uv"][on] * n, n, color)[0])
        if self.lock is not None:
            near = self.strands["at"]
            self.lock = self._add(self.lock, self._much(maps, mean, self.strands["points"], g["kind"][near], g["seen"][near]))

    def _much(self, maps: list, mean: np.ndarray, p: np.ndarray, kind: np.ndarray, seen: np.ndarray) -> np.ndarray:
        """這幾個點要改幾倍（對數）。前面的照片先說；都看不到的跟著同一種東西的平均。"""
        out, left = np.zeros((len(p), 3), np.float32), np.ones(len(p), np.float32)
        for i, rows in enumerate(maps):
            cam = self.shots[i][0]
            x, y, _ = cam.see(p)
            sure = np.clip(seen[:, i] / FADE, 0, 1)
            for k, (d, known, small) in rows.items():
                t = np.flatnonzero((kind == k) & (sure > 0))
                much = left[t] * sure[t] * at(known[..., None].astype(np.float32), x[t] / small, y[t] / small)[:, 0]
                out[t] += at(d, x[t] / small, y[t] / small) * much[:, None]
                left[t] -= much
        return np.clip(out + left[:, None] * mean[np.minimum(kind, len(mean) - 1)], np.log(ONCE[0]), np.log(ONCE[1])) * POWER

    @staticmethod
    def _add(total, more):
        return np.clip(total + more, np.log(WHOLE[0]), np.log(WHOLE[1])).astype(np.float32)

    def texture(self, sheet: int, first: np.ndarray) -> np.ndarray:
        """改好的貼圖（0 到 1）。first 是還沒改過的那一張。"""
        return screen(linear(first) * np.exp(enlarge(self.total[sheet], *first.shape[:2]))).astype(np.float32)
