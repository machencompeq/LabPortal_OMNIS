"""補角度：一到十九張照片 → 繞著人一圈的畫面和每一張的相機。run.py 照 host/toy_generator.py 寫的合約叫它。

    <有 PyTorch 的 Python> few.py --photos <照片資料夾> --out <輸出資料夾> --views 48 --body 全身|半身

怎麼做：
  1. 照片去背，量出每個像素在空間的哪裡（Sapiens2），照片那一面就有了
  2. 照著照片畫一張「四面圖」（正面、左側、背面、右側），把側面和背面立成粗的 3D，跟照片接起來
  3. 其他照片一張一張對到這個粗的 3D 上，找出是從哪裡拍的；對不上的不用
  4. 一輪一輪往後面繞：已經知道的部分加上粗的 3D，轉到新的角度，請繪圖模型修成一張乾淨的照片，量它的深度、接到已經知道的上面
  5. 頭靠近再畫一次：整個人的畫面裡臉只有一兩百個像素高，放大是糊的。照著那個糊的樣子請繪圖模型畫清楚，位置和形狀不變。也是一輪一輪接著畫。衣服可以用同一個辦法（DRESS），現在先不畫
  6. 全部接好以後，從一圈的角度畫出要拿去訓練的畫面（整個人一圈、頭的近照一圈），連同相機寫成 COLMAP 的格式
第 4 步是「修」不是「畫」：憑空畫的話，它會照抄四面圖的側臉，同一張畫面出現兩張臉（2026-12-25 試過）。
已經知道的地方從頭到尾是同一份，所以每個角度看到的是同一個人，不是每張各畫各的。
顯卡一次最多借一小時，畫不完就先還：每做完一步、每畫好一張都記在 <輸出資料夾>/kept/，回 75；run.py 再借一次、用同樣的參數再叫一次，從那裡接著做。
幾何在 few_geo.py（只用 numpy），模型在 few_net.py（要顯卡）。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import pickle
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

import few_geo as G

HERE = Path(__file__).resolve().parent
ROUNDS = (((45, 0), (-45, 0)), ((90, 0), (-90, 0)), ((135, 0), (-135, 0)), ((180, 0),))       # 一輪一輪往後繞，每一輪都接在上一輪後面：（往右幾度, 往上幾度）
SURE = 0.5            # 可信到幾成就算已經知道，畫的時候釘住不動
RANK = 0.8            # 補出來的畫面的份量（照片是 1）
ROUGH = 0.3           # 粗的 3D 的份量
ENDS = (.02, 99.98)   # 頭頂和腳底：由上往下數的第幾個百分位。取太裡面（.5），頭寬的側面和頭窄的正面會差 1.5 公分
HIDE = 0.06           # 粗的 3D 比已經知道的還要前面這麼多公尺，就當成擋住了：那裡看到的不是該看到的
LOOSE = 0.7           # 雜訊剩這麼多以後就不釘，讓繪圖模型把接縫和破邊修順（原版 40 步裡的後 21 步，Turbo 8 步裡的後 2 步）
TRIES = 3             # 一個角度最多畫幾次
FOLLOW = (0.75, 0.10) # 畫好的要跟底圖對得上：輪廓重疊至少幾成、頭部顏色最多差多少。2026-12-25 量的：畫對的是 0.81 以上（底圖有破洞，不會到 1）、0.05 以下；背後畫成正面的那一張是 0.81、0.20，所以主要看顏色
SIZES = ((768, 1536), (768, 1408), (832, 1376), (896, 1344), (896, 1280), (960, 1280), (1024, 1152), (1088, 1088), (1152, 1024), (1152, 896), (1280, 960), (1280, 896), (1344, 896))
# 補一張畫面多大（寬, 高），從窄到寬。大約 120 萬個像素，再多，解碼就要更多顯存。只列這幾種：縮小給繪圖模型看的那一份，長寬比要剛好一樣
CELL = 0.003          # 合成皮的時候一格幾公尺。頭的近照用一半，衣服的用三分之二
MOST = 8e7            # 一張皮最多幾格。手張很開的人一塊會很大，格子就放粗一點，不然顯存放不下
DOTS = 200_000        # 給訓練當起點的點數
HEAD = 0.40           # 頭的近照一格拍多高（公尺）：頭頂上面留一點，下面到肩膀
CLOTHES = {"上身": (.13, .60), "下身": (.56, 1.0)}       # 衣服的近照各拍身高的幾成到幾成（頭頂是 0、腳底是 1）：上身從下巴到手，下身是腿和鞋子，中間疊一點才接得起來
NEARER = ((("頭", 0, 0), ("頭", 180, 0)), (("頭", 90, 0), ("頭", -90, 0)), (("頭", 0, 50), ("頭", 0, -30)), (("頭", 180, 50), ("頭", 45, 0), ("頭", -45, 0), ("頭", 135, 0), ("頭", -135, 0)))
# 近照也是一輪接一輪：各畫各的，耳朵一張露出來、一張被頭髮蓋住。頭從上面看的那兩張是為了頭頂，從下面看的那張是為了下巴底下，平著看永遠看不準
DRESS = ((("上身", 0, 0), ("上身", 180, 0)), (("上身", 90, 0), ("上身", -90, 0), ("下身", 0, 0), ("下身", 180, 0)), (("下身", 90, 0), ("下身", -90, 0)))
# 衣服的近照，接在頭後面畫：go(nearer=NEARER + DRESS)。程式和測試都好了，還沒在顯卡上整輪看過，所以平常先不畫
CLOSE_BY = 25         # 照片拍的方向離某一張近照不到這麼多度，那一張就改成站在照片拍的地方
FINER = 0.5           # 真照片在頭上的像素，有近照的幾成密就算夠細：釘住照片的，不重畫
BELOW = [(-40, -30.0), (0, -30.0), (40, -30.0)]       # 頭的那一圈最後加這幾張從下面看的，下巴底下才有人教
AGAIN = 75            # 時間到了、還沒做完的結束碼。run.py 看到它就再借一次顯卡，用同樣的參數再叫一次
EACH = 6              # 交出去的畫面一張最多要幾秒

SHEET = ("Picture 1 is a real photograph of a person. Make one wide picture that shows exactly the same person four times next to each other at the same size, frozen in exactly the same pose, "
         "like a photographic turnaround sheet: first from the front as in picture 1, second from the person's left side in exact profile, third from behind, fourth from the person's right side in exact profile. "
         "All heads are at the same height and {feet}. Same face, hair, clothes, shoes and colours. Plain {paper} background. Sharp realistic photograph.")
PAPER = {"white": 1.0, "medium grey": 0.5}             # 背景用什麼顏色：挑跟人身上的顏色最不像的那一個
FEET = {"全身": "all feet stand on the same line", "半身": "all four are cut off at the lower edge of the picture at the same height as in picture 1"}


WAYS, TURNS = "ABCDEFGH", (0, 45, 90, 135, 180, -135, -90, -45)            # 人面向哪裡的八個選項，和它們代表從幾度拍的
WHICH = ("Look at which way the person's body and face are turned. Choose one: A towards the camera; B towards the camera and partly to the left edge of the picture; C to the left edge of the picture, in profile; "
         "D away from the camera and partly to the left edge; E directly away from the camera, seen from behind; F away from the camera and partly to the right edge; "
         "G to the right edge of the picture, in profile; H towards the camera and partly to the right edge. Answer with one letter.")
ALIKE = (0.75, 0.50, 0.10)                             # 其他照片要「輪廓重疊、表面貼合、顏色差」都過這條線才算同一個姿勢，才放進 3D；沒過的只當參考


def looks(az: float, el: float, head: bool = True) -> str:
    """這個角度看到什麼，用英文說給繪圖模型聽。head：畫面裡有沒有頭。"""
    side, a = "left" if az > 0 else "right", abs(az)                   # 看得到人的左側時，人的正面朝著畫面的左邊
    if a < 5:
        t = "from the front"
    elif a < 60:
        t = f"from the front and the person's {side} side at {a:.0f} degrees" + (f"; the face is turned towards the {side} edge of the picture" if head else "")
    elif a < 120:
        t = f"from the person's {side} side in profile; the " + ("face looks" if head else "front of the body points") + f" towards the {side} edge of the picture"
    elif a < 172:
        t = f"from behind and the person's {side} side at {a:.0f} degrees; mostly the back of the " + ("head and the back are visible" if head else "clothes is visible")
    else:
        t = "from directly behind; " + ("the back of the head and the back are visible, not the face" if head else "only the back of the clothes is visible")
    return t + (f", with the camera high up looking down at {el:.0f} degrees, so the top of the head is visible" if el > 20 else f", with the camera low down looking up at {-el:.0f} degrees, so the underside of the chin and jaw is visible" if el < -20 else "")


def ask(az: float, el: float, refs: list[str], paper: str = "white", part: str = "") -> str:
    """請繪圖模型把粗的那張修成乾淨的照片；part 有寫就是把那一段的近照畫清楚。refs：第 2 張起的參考照片各是從哪裡看的。"""
    more = " ".join(f"Picture {i} is a photograph of the same {'clothes' if part in CLOTHES else 'person'} {r}." for i, r in enumerate(refs, 2))
    if part == "頭":
        return (f"Picture 1 is a soft, low-resolution close-up photograph of one person's head and shoulders, seen {looks(az, el)}. {more} "
                "Turn picture 1 into a sharp, highly detailed, realistic close-up photograph: keep the camera angle, the framing, the size and the position of the head, the hairstyle and the expression exactly as in picture 1, remove torn edges, "
                "and show the natural fine detail of an unretouched photograph: skin pores, fine lines and small irregularities, eyebrows, eyelashes, ears and single strands of hair. "
                f"Exactly one person, the same person with the same face, hair and clothes in the same colours and light, on a plain {paper} background.")
    if part:
        what, edge = {"上身": ("upper body, from the chin down to the hands", "head"), "下身": ("legs and shoes", "upper body")}[part]
        return (f"Picture 1 is a soft, low-resolution photograph of one person's {what}, seen {looks(az, el, False)}. The {edge} is outside the picture. {more} "
                "Turn picture 1 into a sharp, highly detailed, realistic photograph: keep the camera angle, the framing, the pose, the size and the position of the body, and every fold, seam and edge of the clothes exactly as in picture 1, remove torn edges, "
                "and show the natural fine detail of an unretouched photograph: the knit or weave of the fabric, stitches, small creases, skin and fingernails. "
                f"The same person in the same clothes, with the same fabric, colours and light, on a plain {paper} background.")
    return (f"Picture 1 is a rough, unfinished photograph of one person, seen {looks(az, el)}. It has gaps, torn edges and doubled parts. {more} "
            "Repair picture 1 into a clean, sharp, realistic photograph: keep the camera angle, the pose, the size and the position of the person exactly as in picture 1, fill the gaps, and remove torn edges and doubled parts. "
            f"Exactly one person, the same person with the same face, hair, clothes and shoes in the same colours and light, on a plain {paper} background.")


def figures(sheet: np.ndarray, n: int = 4) -> list[Image.Image]:
    """四面圖切成一個人一張：在大約平均分的位置附近，找最空的那一直行下刀。穿白衣服也切得對，因為是比哪裡最空，不是比哪裡全空。"""
    h, w, _ = sheet.shape
    busy = np.abs(np.diff(sheet, axis=0)).mean((0, 2)) + np.abs(sheet - np.median(np.concatenate([sheet[:, :8].reshape(-1, 3), sheet[:, -8:].reshape(-1, 3)]), axis=0)).mean((0, 2))
    busy = G.blur(busy[None].astype(np.float32), w / n / 60)[0]
    cuts, reach = [0], w // (n * 4)
    for i in range(1, n):
        at = round(i * w / n)
        near = busy[at - reach:at + reach]
        low = np.flatnonzero(near <= near.min() + .02 * (busy.max() - busy.min()))
        cuts.append(at - reach + int(low[np.argmin(np.abs(low - reach))]))                                    # 一樣空的，挑最靠近中間的
    return [Image.fromarray((sheet[:, a:b] * 255 + .5).astype(np.uint8)) for a, b in zip(cuts, cuts[1:] + [w])]


def first(photo: Image.Image, alpha: np.ndarray, place: np.ndarray, box: tuple, body: str, focal: float | None = None) -> G.View:
    """照片那一面：每個像素的深度、相機、站直的方向。focal 是照片的焦距（像素），不知道就從 place 反推。"""
    h, w, _ = place.shape
    k = (box[2] - box[0]) / w                                          # place 的一格是照片的幾個像素
    m = _crop(alpha, box, w, h)
    f, cx, cy = G.focal(place, G.shrink(m > .95, 3))
    depth = place[..., 2].astype(np.float32)
    if focal:                                                         # 焦距比猜的長，人就站得比較遠；身體的厚薄不變
        near = float(np.median(depth[m > .9]))
        depth, f, cx, cy = depth + near * (focal / k / f - 1), focal / k, (photo.width / 2 - box[0]) / k, (photo.height / 2 - box[1]) / k
    inside = np.zeros((h, w), bool)
    x0, y0, x1, y1 = (max(0, math.ceil(-box[0] / k)), max(0, math.ceil(-box[1] / k)), min(w, math.floor((photo.width - box[0]) / k)), min(h, math.floor((photo.height - box[1]) / k)))
    inside[y0:y1, x0:x1] = True
    ok = (m > .5) & inside
    flat = G.Cam(np.eye(3), (0, 0, 0), f, w, h, cx, cy)
    down = G.tilt(flat.lift(depth), ok & G.shrink(m > .95, 3)) if body == "全身" else 0.0
    cam = G.Cam(G.level(down), (0, 0, 0), f, w, h, cx, cy)
    big = max(1, min(3, round(k)))                                     # 照片比量深度的格子細，顏色就留細一點的
    from few_net import look
    alpha = _crop(alpha, box, w * big, h * big)
    blind = np.zeros((h, w), bool)                                    # 人在照片的哪一邊被切掉，那一邊外面就是「沒拍到」，不是「沒有人」
    for hit, out in ((m[y0], np.s_[:y0]), (m[y1 - 1], np.s_[y1:]), (m[:, x0], np.s_[:, :x0]), (m[:, x1 - 1], np.s_[:, x1:])):
        blind[out] |= bool((hit > .5).any())
    v = G.View(cam, depth, ok, G.tidy(look(photo, box, w * big, h * big), alpha), alpha, "照片", 1.0, blind if blind.any() else None)
    v.down = down
    return v


def lens(v: G.View, photo: Image.Image, box: tuple) -> G.Cam:
    """拍這張照片的相機，單位換成原始照片的像素。"""
    k, c = (box[2] - box[0]) / v.cam.w, v.cam
    return G.Cam(c.R, c.eye, c.f * k, photo.width, photo.height, c.cx * k + box[0], c.cy * k + box[1])


def _crop(a: np.ndarray, box: tuple, w: int, h: int) -> np.ndarray:
    """透明度的一塊縮放成 w×h，超出照片的地方是 0。"""
    x0, y0, x1, y1 = box
    im = Image.fromarray(a.astype(np.float32), "F")
    return np.clip(np.asarray(im.transform((w, h), Image.AFFINE, ((x1 - x0) / w, 0, x0, 0, (y1 - y0) / h, y0), Image.BILINEAR, fillcolor=0)), 0, 1)


def _sides(front: G.View, shells: list[G.View]) -> dict[int, G.View]:
    """四面圖的左側、右側、背面各自量出來的殼，擺到正面那個人的身上：身高一樣，側面的前緣對正面量到的前面，外側對正面看到的左右邊緣。

    每一片自己的深度都有點歪（往前或往後倒幾度），別片看到的輪廓才準，所以最後照輪廓一段一段彎過去。
    """
    F = G.spots(front)
    y = tuple(np.percentile(F[:, 1], ENDS))
    out, P = {}, {}
    for i, az in ((1, 90), (3, -90), (2, 180)):
        Q, q = G.turn(az), G.spots(shells[i])
        a = np.percentile(q[:, 1], ENDS)
        s, t = float((y[1] - y[0]) / (a[1] - a[0])), np.zeros(3)
        p = s * q @ Q.T
        t[1] = (y[0] + y[1]) / 2 - np.percentile(p[:, 1], ENDS).mean()
        p = p + t
        if az != 180:
            t[2] += G.middle(G.edge(F, 2, y, False) - G.edge(p, 2, y, False))
            gap = G.edge(F, 0, y, az > 0) - G.edge(p, 0, y, az > 0)
            t[0] += G.middle(gap)
        else:
            t[0] += G.middle(G.edge(F, 0, y, True) + G.edge(F, 0, y, False) - G.edge(p, 0, y, True) - G.edge(p, 0, y, False)) / 2
            gap = (G.edge(P[90], 2, y, True) + G.edge(P[-90], 2, y, True)) / 2 - G.edge(p, 2, y, True)
            t[2] += G.middle(gap)
        v = G.moved(shells[i], Q, t, s, rank=ROUGH, name=f"粗{az}")
        ahead = float(v.cam.R[2] @ ((0, 0, 1) if az == 180 else (1, 0, 0)))                          # 往外挪是離這台相機近還是遠
        out[az] = G.bent(v, G.along((gap - G.middle(gap)) * ahead, y, .10))
        P[az] = G.spots(out[az])
    return out


def stand_up(front: G.View, shells: list[G.View], say=print) -> tuple[G.View, dict[int, G.View]]:
    """照片那一面加上四面圖的側面和背面，拼成粗的 3D。回傳（修過的照片那一面, {角度: 粗的那一面}）。

    只看照片，分不出「人往前傾」和「相機往下斜」，也常把頭量得太後面。側面圖的前緣就是正確答案：先照它把整個人扶正，剩下的一段一段彎過去。
    """
    down = getattr(front, "down", 0.0)
    for turn in range(3):
        rough, F = _sides(front, shells), G.spots(front)
        y = tuple(np.percentile(F[:, 1], (.5, 99.5)))
        gap = (G.edge(G.spots(rough[90]), 2, y, False) + G.edge(G.spots(rough[-90]), 2, y, False)) / 2 - G.edge(F, 2, y, False)
        if turn == 0:
            more = -math.degrees(math.atan(G.slope(gap, y)))
            down = float(np.clip(down + more, -G.MOST_TILT, G.MOST_TILT))
            c = front.cam
            front = G.View(G.Cam(G.level(down), c.eye, c.f, c.w, c.h, c.cx, c.cy), front.depth, front.ok, front.image, front.alpha, front.name, front.rank, front.blind)
            say(f"照著側面圖扶正 {more:+.1f} 度")
        else:
            say(f"側面圖跟照片的前緣差 {np.nanmedian(np.abs(gap)) * 100:.1f} 公分（最多 {np.nanmax(np.abs(gap)) * 100:.1f}）")
            front = G.bent(front, G.along(gap, y, .10))
    front.down = down
    return front, _sides(front, shells)


def _lay(model: list[G.View], v: G.View, az: float, cut: bool) -> tuple[np.ndarray, np.ndarray, float]:
    """照片先大概擺到 3D 旁邊：頭頂一樣高、左右邊緣對齊、前面對齊。回傳（轉, 移, 放大幾倍）。"""
    Q = G.turn(az)
    M, p = np.concatenate([G.spots(m) for m in model]) @ Q, G.spots(v)          # 都換成照片自己的方向來比
    a, b = np.percentile(M[:, 1], (.5, 99.5)), np.percentile(p[:, 1], (.5, 99.5))
    s = 1.0 if cut else float((a[1] - a[0]) / (b[1] - b[0]))
    p = p * s
    t = np.array([0.0, a[0] - s * b[0], 0.0])
    p = p + t
    y = (float(a[0]), float(min(a[1], a[0] + s * (b[1] - b[0]))))
    t[0] = G.middle(G.edge(M, 0, y, True) + G.edge(M, 0, y, False) - G.edge(p, 0, y, True) - G.edge(p, 0, y, False)) / 2
    t[2] = G.middle(G.edge(M, 2, y, False) - G.edge(p, 2, y, False))
    return Q, Q @ t, s


def join(draw, model: list[G.View], v: G.View, guesses, cut: bool) -> tuple[G.View, dict]:
    """把一張照片量出來的殼對到 3D 上，找出它是從哪裡拍的。guesses 是要試的方向；每個方向先貼幾步，最像的兩個再仔細貼，留下最像的。

    回傳（擺好的那一張, {"az": 從幾度拍的, "重疊": 輪廓重疊幾成, "貼合": 表面差不到 2 公分的有幾成, "顏色差": 0 到 1}）。
    """
    k = max(1, round(v.cam.h / 384))
    pick = lambda a: a[k // 2::k, k // 2::k]                              # noqa: E731
    z0, ok0, c0 = pick(v.depth), pick(v.ok), v.image[:: v.image.shape[0] // v.cam.h, :: v.image.shape[1] // v.cam.w]
    ok0, c0, on0 = ok0 & (pick(v.trust) > .1), pick(c0), G.enlarge(v.alpha, *z0.shape) > .5
    small = G.Cam(v.cam.R, v.cam.eye, v.cam.f / k, z0.shape[1], z0.shape[0], v.cam.cx / k, v.cam.cy / k)

    def sight(Q, t, s):
        cam = G.Cam(small.R @ Q.T, s * Q @ small.eye + t, small.f, small.w, small.h, small.cx, small.cy)
        c, z, _, has = draw(model, cam)
        return cam, c, z, has

    def judge(c, z, has, s):
        whole = G.shrink(G.pool(has, 4), 4)                               # 幾片殼中間的縫不算
        both, either = whole & on0, whole | on0
        if cut:                                                           # 照片下緣以外的身體不算
            low = np.flatnonzero(on0.any(1))
            either[low[-1] + 1:], both[low[-1] + 1:] = False, False
        same = has & ok0
        if same.sum() < 200:
            return {"重疊": 0.0, "貼合": 0.0, "顏色差": 1.0}
        d = c[same] - c0[same]
        return {"重疊": float(both.sum() / max(1, either.sum())), "貼合": float((np.abs(z[same] - s * z0[same]) < .02).mean()), "顏色差": float(np.abs(d - np.median(d, 0)).mean())}
    def closer(Q, t, s, steps, tip=0.0):
        """貼幾步，回傳（多像, 轉, 移, 放大幾倍, 各項數字）。前幾步只准繞著人轉和移動，後面才准改大小；tip 是相機的傾斜准動多少。"""
        for n in steps:
            cam, c, z, has = sight(Q, t, s)
            q = cam.lift(z)
            normal, _ = G.normals(q, cam.eye)
            far, near = np.where(has, z, -1e9), np.where(has, z, 1e9)
            calm = G.shrink(has, 1) & (G.pool(far, 1) - G.pool(near, 1, np.minimum) < .03)
            use = calm & ok0 & (np.abs(z - s * z0) < (.25 if n < 4 else .10 if n < 9 else .06))
            if use.sum() < 200:
                break
            p, q, m = cam.lift(s * z0)[use], q[use], normal[use]
            r, d = ((q - p) * m).sum(1), np.abs(c[use] - c0[use]).mean(1)
            w = 1 / (1 + (r / (.06 if n < 5 else .02)) ** 2) / (1 + (d / .15) ** 2)
            R, move, grow = G.nudge(p, q, m, w, (0, 1, 0, 1, 1, 1, 0) if n < 5 else (tip, 1, tip, 1, 1, 1, .4 if cut else .2))
            Q, t, s = R @ Q, grow * R @ t + move, grow * s
        cam, c, z, has = sight(Q, t, s)
        got = judge(c, z, has, s)
        return got["重疊"] + .5 * got["貼合"] - 2 * got["顏色差"], Q, t, s, got
    def snug(Q, t, s):
        """上面只貼表面，人在畫面上大個百分之五也看不出來：頭頂就高了三、四公分，衣服的下擺對不上。最後照輪廓和顏色在畫面上對一次，改相機的位置和人的大小。"""
        me, area = np.dstack([c0 * on0[..., None], on0]).astype(np.float32), np.ones(on0.shape, np.float32)
        ys, xs = np.nonzero(on0)
        if cut:
            area[ys.max() - 2:] = 0
        at = (float(xs.min() + xs.max()) / 2, float(ys.min() + ys.max()) / 2)
        for _ in range(3):
            cam, c, z, has = sight(Q, t, s)
            whole = G.shrink(G.pool(has, 4), 4)
            full = np.stack([G.spread(c[..., i], has, 20) for i in range(3)], -1)
            grow, x, y = G.overlay(np.dstack([full * whole[..., None], whole]).astype(np.float32), me, area, at)
            deep = float(np.median(z[has]))
            way = lambda a, b: np.array([(a + .5 - cam.cx) / cam.f, (b + .5 - cam.cy) / cam.f, 1.0])          # noqa: E731
            here = cam.eye + deep * way(*at) @ cam.R                                  # 畫面中間看到的那一點：換了位置以後要看到它在 (x, y) 那麼遠的地方，大小變成 grow 倍
            s = s / grow
            t = here - deep / grow * way(at[0] + x, at[1] + y) @ cam.R - s * Q @ small.eye
        _, c, z, has = sight(Q, t, s)
        same = has & ok0
        if same.sum() > 200:                                                          # 相機不動，只把照片量到的表面推到 3D 的表面上
            k = float(np.median(z[same] / z0[same]))
            t, s = t + (s - k) * Q @ small.eye, k
        got = judge(c, z, has, s)
        return got["重疊"] + .5 * got["貼合"] - 2 * got["顏色差"], Q, t, s, got
    tried = sorted((closer(*_lay(model, v, az, cut), range(5)) for az in guesses), key=lambda r: -r[0])
    best = sorted((closer(*r[1:4], range(5, 14), tip) for r in tried[:2] for tip in (0.0, .7)), key=lambda r: -r[0])      # 相機的傾斜照片自己量過一次，貼的時候改了沒有比較像就不改
    _, Q, t, s, got = max((k for r in best[:2] for k in (r, snug(*r[1:4]))), key=lambda r: r[0])
    v = G.moved(v, Q, t, s, name=v.name)
    ahead = v.cam.R[2]
    return v, {"az": math.degrees(math.atan2(-ahead[0], ahead[2])), **got}


class Stand:
    """相機站在哪裡繞：繞著誰、多遠、焦距、畫面多大。每個角度都看得到整個人；照片只拍到半身的（cut），畫面下緣都落在人身上。"""

    def __init__(self, views: list[G.View], eye, cut: bool = False):
        p = np.concatenate([G.spots(v) for v in views])
        p = p[np.linspace(0, len(p) - 1, min(len(p), 60_000)).astype(int)]
        lo, hi = np.percentile(p, .3, axis=0), np.percentile(p, 99.7, axis=0)
        self.size = hi - lo
        trunk = p[(p[:, 1] > lo[1] + .1 * self.size[1]) & (p[:, 1] < lo[1] + .6 * self.size[1])]
        x, _, z = np.percentile(trunk, (2, 98), axis=0).mean(0)
        out = np.hypot(p[:, 0] - x, p[:, 2] - z)                          # 離中心的軸多遠
        p, out = p[(p >= lo).all(1) & (p <= hi).all(1)], out[(p >= lo).all(1) & (p <= hi).all(1)]
        self.dist = float(np.clip(np.hypot(x - eye[0], z - eye[2]), 1.8 * self.size.max(), 4 * self.size.max()))
        away, best = self.dist - out, None
        for m in np.linspace(lo[1], hi[1], 101):                         # 相機要多高，焦距才能最長
            up, low = float(((m - p[:, 1]) / away).max()), float(((p[:, 1] - m) / away).max())
            if cut and .47 * (hi[1] - .02 - m) / (self.dist + out.max()) < .5 * up:
                continue                                                  # 這樣畫面下緣會露出被切掉的地方
            tan = up if cut else max(up, low)
            if best is None or (tan > best[0] if cut else tan < best[0]):
                best = (tan, m)
        tan, m = best
        side = 1.06 * float((out / np.sqrt(self.dist ** 2 - out ** 2)).max()) / tan * .47 * 2          # 畫面寬是高的幾倍才裝得下手
        self.w, self.h = next((s for s in SIZES if s[0] / s[1] >= side), SIZES[-1])
        self.f, self.middle = .47 * self.h / tan * min(1.0, self.w / self.h / side), np.array([x, m, z])

    def cam(self, az: float, el: float = 0.0, far: float = 0.0) -> G.Cam:
        """far：站多遠，不給就是平常的距離。站遠了焦距就長一點，人在畫面上一樣大。"""
        return G.orbit(self.middle, far or self.dist, az, el, self.f * (far or self.dist) / self.dist, self.w, self.h)

    def toward(self, eye) -> tuple[float, float, float]:
        """eye 在哪個方向、多遠。cam(*toward(eye)) 就站在 eye 那裡，對著這一段的中間。"""
        d = np.asarray(eye, float) - self.middle
        far = float(np.linalg.norm(d))
        return math.degrees(math.atan2(d[0], -d[2])), math.degrees(math.asin(-d[1] / far)), far

    def head(self, views: list[G.View]) -> "Stand":
        """換成只拍頭：對著頭的中間繞，離人一樣遠，焦距長一點。"""
        p = np.concatenate([G.spots(v) for v in views])
        p = p[np.hypot(p[:, 0] - self.middle[0], p[:, 2] - self.middle[2]) < .25]                       # 只看身體的軸附近，舉高的手不算
        top = float(np.percentile(p[:, 1], .3))
        x, _, z = np.percentile(p[p[:, 1] < top + .25], (3, 97), axis=0).mean(0)
        s = copy.copy(self)
        s.middle, (s.w, s.h), s.tall = np.array([x, top - .03 + HEAD / 2, z]), next(k for k in SIZES if k[0] == k[1]), HEAD
        s.f = s.h * s.dist / HEAD
        return s

    def band(self, views: list[G.View], lo: float, hi: float) -> "Stand":
        """換成只拍身高的 lo 到 hi（頭頂是 0、腳底是 1）那一段：繞著身體的中間，離人一樣遠，焦距長一點。"""
        p = np.concatenate([G.spots(v) for v in views])
        top, tall, s = float(np.percentile(p[:, 1], .3)) + lo * self.size[1] - .03, (hi - lo) * self.size[1] + .06, copy.copy(self)
        p = p[(p[:, 1] > top) & (p[:, 1] < top + tall)]
        side = 2.1 * float(np.percentile(np.hypot(p[:, 0] - self.middle[0], p[:, 2] - self.middle[2]), 99.7)) / tall          # 畫面寬是高的幾倍才裝得下手
        s.w, s.h = next((k for k in SIZES if k[0] / k[1] >= side), SIZES[-1])
        s.middle, s.f = np.array([self.middle[0], top + tall / 2, self.middle[2]]), s.h * s.dist / tall * min(1.0, s.w / s.h / side)
        s.tall = s.h * s.dist / s.f
        return s


def fine(v: G.View, stand: Stand) -> bool:
    """這張照片的像素夠不夠密：放到 stand 那麼近的畫面裡，還清不清楚。"""
    return v.image.shape[0] / v.cam.h * v.cam.f / float(np.median(v.depth[v.ok])) >= FINER * stand.f / stand.dist


def half_done(skin: G.Skin, views: list[G.View], layers: list[list[G.View]], cam: G.Cam, az: float, el: float, paper: float = 1.0, sharp: list[G.View] | None = None, part: str = "", real: list[G.View] = ()) -> dict:
    """目前的皮轉到新的角度：底圖、哪些像素要畫、皮的深度。views 看得清楚的地方算已經知道；底圖的顏色照 layers 的順序來，沒看過的地方用粗的 3D 墊著。

    sharp：畫 part 那一段的近照時，夠清楚的那幾張。形狀照看過的每一張，釘住不重畫的只有 sharp 看得清楚的地方。
    real：真照片。近照畫好以後要換回照片的樣子（honest），所以把照片從這裡看到什麼一起記下來。
    """
    _, depth, sure, has = skin.draw(views, cam)
    solid = depth > 0
    known = has & (sure > SURE)
    known = G.shrink(G.pool(known, 2), 2) & has                          # 零星的小洞補起來
    known = G.shrink(known, 3)                                           # 邊緣常常沾到背景的顏色，留給繪圖模型重畫
    here = G.View(cam, depth, solid, depth, solid).trust                  # 從這個角度看有多正。斜的那幾條（側臉的鼻樑、額頭）也留給它畫，不然側臉的線條會歪
    known &= here > .1
    pin = known
    if sharp is not None:
        _, _, sure, has = skin.draw(sharp, cam) if sharp else (0, 0, np.zeros_like(sure), np.zeros_like(has))
        pin = G.shrink(G.shrink(G.pool(has & (sure > SURE), 2), 2) & has, 3) & known
    true = None
    if part and real:
        look, _, clear, _ = skin.draw(real, cam)
        best = max(real, key=lambda v: float(skin.draw([v], cam)[2].sum())) if len(real) > 1 else real[0]
        p = cam.lift(np.where(solid, depth, 1)).reshape(-1, 3)            # 側臉的輪廓在照片裡拍得很清楚，貼到側面的位置卻是靠估出來的深度：嘴唇是平的。從照片自己那裡看才沒有這個問題
        true = look, clear * np.maximum(here, np.max([G.beside(v, cam, p) for v in real], 0).reshape(solid.shape)), grain(best, cam)
    return {"cam": cam, "az": az, "el": el, "part": part, "name": part + f"{az:+04.0f}_{el:+03.0f}", "base": G.photo(skin, layers, cam, paper), "free": ~pin, "known": known, "depth": depth, "solid": solid, "paper": paper, "true": true}


def grain(v: G.View, cam: G.Cam) -> float:
    """照片 v 的一個像素，在 cam 的畫面上是幾個像素。"""
    far = float(np.median(v.depth[v.ok]))
    return (cam.f / float(np.linalg.norm(cam.eye - G._middle(v)))) / (v.image.shape[0] / v.cam.h * v.cam.f / far)


MOVED = 0.006         # 公尺。繪圖模型把五官挪開，最多照這麼遠找回來


def honest(job: dict, image: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict | None]:
    """畫清楚的近照裡，照片本來就看得到的，全部換回照片的；繪圖模型只准補照片看不到的、更細的東西（毛孔、單根的頭髮）。

    繪圖模型會偷偷美化：皮膚亮一點、皺紋淺一點、眼睛大一點，輪廓疊起來看不出來。所以先把挪開的五官推回照片的位置，
    再把「比照片的一個像素粗」的那一層整個換成照片的。回傳（圖, 透明度, 原本改了多少）；照片沒拍到這一面就照原樣，最後一個是 None。
    """
    if job.get("true") is None:
        return image, alpha, None
    look, clear, dot = job["true"]
    real = np.clip((clear - .15) / .35, 0, 1).astype(np.float32)
    much = real * (alpha > .5)
    if (much > .5).sum() < .02 * (alpha > .5).sum():
        return image, alpha, None
    far, soft = job["cam"].f / float(np.median(job["depth"][job["solid"]])), max(.5, .5 * dot)          # far：一公尺是幾個像素
    own = (alpha > .5).astype(np.float32)
    mean = lambda a, s, own: G.blur(a * own[..., None], s) / np.maximum(G.blur(own, s), 1e-3)[..., None]          # noqa: E731    只跟人身上的平均：沾到背景的話，臉的邊緣會多一條黑線
    rough = mean(image, soft, own)
    flow = G.drawn_to(rough, look, much, MOVED * far)
    y, x = np.mgrid[:image.shape[0], :image.shape[1]].astype(np.float32)
    back, on = G.carried(np.dstack([image, alpha]), x + flow[..., 0], y + flow[..., 1]), much > .5
    back, alpha = back[..., :3], back[..., 3].clip(0, 1)                                                      # 人的輪廓跟著內容一起挪，不然邊緣會露出一條背景
    full = (alpha > .95).astype(np.float32)
    back = np.where(full[..., None] > 0, back, mean(back, 3, full))                                           # 沾到背景的邊緣，拿旁邊人身上的顏色補
    alpha = np.maximum(alpha, real)                                                                           # 照片看得清楚的地方一定是人，就算它畫窄了
    own = (alpha > .5).astype(np.float32)
    off, size = np.abs(rough - look)[on].mean(-1), np.linalg.norm(flow, axis=-1)[on] / far * 1000
    out = np.where(own[..., None] > 0, back + (look - mean(back, soft, own)) * mean(real[..., None], 3, own) * (clear > 0)[..., None], image)
    out = np.clip(out, 0, 1)
    k = 2
    less = lambda a: a[:a.shape[0] // k * k, :a.shape[1] // k * k].reshape(a.shape[0] // k, k, a.shape[1] // k, k, -1).mean((1, 3))          # noqa: E731
    gone = np.abs(rough - look).mean(-1, keepdims=True) * much[..., None] * 8                                # 差 32 階就是全紅
    heat = np.concatenate([np.ones_like(gone), 1 - gone, 1 - gone], -1).clip(0, 1)
    row = np.concatenate([less(v) for v in (look * much[..., None] + 1 - much[..., None], image, heat, out)], 1)
    return out, alpha, {"row": row, "挪_毫米": [round(float(np.percentile(size, k)), 2) for k in (50, 95)], "顏色_階": [round(float(np.percentile(off, k)) * 255, 1) for k in (50, 95)], "照片一個像素": round(dot, 2)}


def stack(*groups: list[G.View]) -> list[list[G.View]]:
    """顏色照什麼順序來：每一群裡，真照片自己一疊，放在補出來的前面。混在一起的話，補出來的眼睛差幾毫米，照片的臉頰上就多一抹灰。"""
    out = [[v for v in g if (v.rank >= 1) == real] for g in groups for real in (True, False)]
    return [k for k in out if k]


def paper_for(image: np.ndarray, alpha: np.ndarray, bands: int = 12) -> str:
    """背景用什麼顏色。從頭到腳一段一段看，跟背景像的那一段會被去背一起去掉：整個人只有鞋子是白的，配白背景鞋子還是會不見。"""
    y0, y1 = bounds(alpha)[1::2]
    worst = dict.fromkeys(PAPER, 0.0)
    for a, b in zip(np.linspace(y0, y1, bands + 1).astype(int), np.linspace(y0, y1, bands + 1).astype(int)[1:]):
        worn = image[a:b][alpha[a:b] > .9]
        for k in PAPER:
            if len(worn):
                worst[k] = max(worst[k], float((np.abs(worn - PAPER[k]).max(-1) < .2).mean()))
    return min(PAPER, key=worst.get)


def bounds(alpha: np.ndarray) -> tuple[int, int, int, int]:
    y, x = np.nonzero(alpha > .5)
    return int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1


def follows(job: dict, image: np.ndarray, alpha: np.ndarray) -> tuple[float, float]:
    """畫好的一張有沒有照著底圖畫：（輪廓重疊幾成, 頭部顏色差多少；衣服的近照看整張）。背後畫成正面、姿勢跑掉，從這兩個數字就看得出來。"""
    h = 384
    w = round(h * image.shape[1] / image.shape[0])
    tiny = lambda x: G.enlarge(G.blur(x.astype(np.float32), x.shape[0] / h / 2), h, w)                  # noqa: E731
    on, new = tiny(job["solid"]) > .5, tiny(alpha) > .5
    both, rows = on & new, np.flatnonzero(on.any(1))
    if not both.any():
        return 0.0, 1.0
    much = np.maximum(G.blur(both.astype(np.float32), 4), 1e-3)[..., None]
    off, head = np.abs(G.blur((tiny(job["base"]) - tiny(image)) * both[..., None], 4) / much).mean(-1), both.copy()
    if job.get("part") not in CLOTHES:
        head[rows[0] + max(1, (rows[-1] - rows[0]) // 7):] = False
    return float(both.sum() / (on | new).sum()), float(off[head if head.any() else both].mean())


def seat(job: dict, image: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """畫好的一張，整個人常常比底圖大一點或小一點、偏幾個像素。照底圖搬回去再用，不然一輪接一輪，差的會越積越多。回傳（圖, 透明度, 搬了最多幾個像素）。"""
    (h, w), on = alpha.shape, job["solid"] | (alpha > .5)
    rows, cols = np.flatnonzero(on.any(1)), np.flatnonzero(on.any(0))
    at = float(cols[0] + cols[-1]) / 2, float(rows[0] + rows[-1]) / 2
    g, dx, dy = G.overlay(image, job["base"], G.pool(on, 6).astype(np.float32), at)
    far = max(abs(g - 1) * (rows[-1] - rows[0]) / 2 + abs(dy), abs(g - 1) * (cols[-1] - cols[0]) / 2 + abs(dx))
    if far < .5 or abs(g - 1) > .08 or max(abs(dx), abs(dy)) > .04 * h:                             # 差太多就不是「偏一點」，是畫成別的樣子，留給 follows() 去擋
        return image, alpha, 0.0
    return G.shifted(image, g, dx, dy, at, job["paper"]), np.clip(G.shifted(alpha, g, dx, dy, at, 0.0), 0, 1), far


def settle(job: dict, image: np.ndarray, alpha: np.ndarray, place: np.ndarray, box: tuple, dist: float) -> tuple[G.View, float]:
    """補好的一張變成有深度的圖：量到的深度先換成我們相機的比例，再接到已經知道的深度上。"""
    cam, (h, w, _) = job["cam"], place.shape
    k, m = (box[2] - box[0]) / w, _crop(alpha, box, w, h)
    f, _, _ = G.focal(place, G.shrink(m > .95, 3))
    near = float(np.median(place[..., 2][m > .9]))
    scale = (dist / cam.f) / (near / (f * k))                          # 量的人以為一個像素有多大，換成我們的相機一個像素真正多大
    z = _stretch((dist + scale * (place[..., 2] - near)).astype(np.float32), box, cam.w, cam.h)
    on = alpha > .5
    both = job["known"] & G.shrink(on, 3)
    z, off = G.fit(z, job["depth"], both, on)
    image = image + tint(job["base"] - image, both, on)                   # 每一張畫出來的明暗差一點，照已經知道的地方調，不然接起來一塊一塊的
    keep = G.blur(G.shrink(both & ~job["free"], 4).astype(np.float32), 3)[..., None]                 # 釘住的地方換回原本的顏色，從頭到尾只有一份
    return G.View(cam, z, on, job["base"] * keep + image * (1 - keep), alpha, job["name"], RANK), off


def tint(off: np.ndarray, both: np.ndarray, area: np.ndarray, most: float = 0.15) -> np.ndarray:
    """兩張圖在共同的地方（both）差多少顏色，順順地分到 area 的其他地方。只看大片的明暗，不看細節，所以在小圖上算。"""
    h, w = both.shape
    small = lambda a: G.enlarge(G.blur(a.astype(np.float32), 3), h // 6, w // 6)                       # noqa: E731
    k = small(both)
    solid = k > .5
    if solid.sum() < 50:
        return np.zeros_like(off)
    d = np.clip(small(off * both[..., None]) / np.maximum(k, 1e-3)[..., None], -most, most)
    d = np.stack([G.blur(G.spread(d[..., i], solid, 30), 2) for i in range(3)], -1)
    return G.enlarge(d, h, w) * area[..., None]


def _stretch(a: np.ndarray, box: tuple, w: int, h: int) -> np.ndarray:
    """方框裡量到的那一塊放回 w×h 的畫面，方框外面用邊緣的值。"""
    x0, y0, x1, y1 = box
    ny, nx = a.shape
    x, y = np.clip((np.arange(w) + .5 - x0) * nx / (x1 - x0) - .5, 0, nx - 1), np.clip((np.arange(h) + .5 - y0) * ny / (y1 - y0) - .5, 0, ny - 1)
    i, j = np.minimum(y.astype(int), ny - 2), np.minimum(x.astype(int), nx - 2)
    s, t = (y - i)[:, None].astype(np.float32), (x - j)[None].astype(np.float32)
    top = a[i][:, j] * (1 - t) + a[i][:, j + 1] * t
    return top * (1 - s) + (a[i + 1][:, j] * (1 - t) + a[i + 1][:, j + 1] * t) * s


def face(az: float) -> bool:
    """這個角度看不看得到臉。"""
    return abs(_turn(az)) < 110


def _turn(az: float) -> float:
    """角度換到 -180 到 180 之間。"""
    return (az + 180) % 360 - 180


def where(az: float, part: str = "", el: float = 0) -> str:
    """這個角度用中文怎麼說。左右是被拍的人自己的左右。part：哪一段的近照。el 是從上面往下看幾度。"""
    a = _turn(az)
    t = "正面" if abs(a) < 10 else "背面" if abs(a) > 170 else ("左" if a > 0 else "右") + ("前方" if abs(a) < 75 else "後方" if abs(a) > 105 else "側") + f" {abs(a):.0f} 度"
    return f"頭頂，從{t}上面看" if el > 20 else f"下巴，從{t}下面看" if el < -20 else (part + "，" if part else "") + t


def beside(shot: dict, sheet: np.ndarray) -> np.ndarray:
    """左起：照片、去背以後剩下的、四面圖，一樣高。去背拿掉了什麼、模型照著畫的時候改掉了什麼，一眼就看得到。"""
    h, im = sheet.shape[0], shot["near"]
    w = max(1, round(im.width * h / im.height))
    photo = np.asarray(im.resize((w, h), Image.LANCZOS), np.float32) / 255
    left = np.asarray(Image.fromarray(shot["alpha"].astype(np.float32), "F").crop(shot["at"]).resize((w, h), Image.BILINEAR)).clip(0, 1)[..., None]
    line = np.ones((h, h // 32, 3), np.float32)
    return np.concatenate([photo, line, photo * left + .5 * (1 - left), line, sheet.astype(np.float32)], 1)


class Around:
    """從一到十九張照片繞著人補一圈。做完以後：views（每個角度有深度的圖）、near（每一段的近照，也有深度）、rough（粗的 3D）、stand 和 close（相機怎麼繞整個人、怎麼繞每一段）、used（放進 3D 的照片：檔名, 圖, 相機）、unused（只當參考的：檔名, 原因）、missed（沒畫成的角度和原因）、sheet（照片、去背以後、四面圖並排）。

    座標照人來定：0 度是人的正面，不管第一張照片是從哪裡拍的。
    """

    def __init__(self, photos: list[tuple[str, Image.Image]], nets, keep: Path | None = None, seed: int = 1, say=print, kept: Path | None = None):
        self.photos, self.nets, self.keep, self.seed, self.say, self.began, self.kept = photos, nets, keep, seed, say, time.monotonic(), kept
        self.done = 0                                                      # 做到第幾步
        self.views, self.near, self.rough, self.stand, self.close, self.used, self.unused, self.missed, self.sheet, self.paper = [], {}, [], None, {}, [], [], [], None, "white"
        self.floor = None                                                  # 腳踩在哪裡：（地面多高, 左右兩張側面圖）。半身照沒有
        self.beauty = []                                                   # 繪圖模型在照片拍得到的地方偷偷改了多少（honest 換回來之前量的）

    def note(self, t: str) -> None:
        self.say(f"[{time.monotonic() - self.began:4.0f} 秒] {t}")

    def save(self, name: str, a: np.ndarray) -> None:
        if self.keep is not None:
            from few_net import _image
            _image(a).save(self.keep / f"{name}.jpg", quality=92)

    def remember(self) -> None:
        """做完一步就把知道的全部記下來，下一次從這裡接著做。"""
        if self.kept is not None:
            with open(self.kept / "state.new", "wb") as f:
                pickle.dump({k: v for k, v in vars(self).items() if k not in ("photos", "nets", "keep", "say", "began", "kept")}, f, 5)
            os.replace(self.kept / "state.new", self.kept / "state.pkl")

    def recall(self) -> None:
        """上一次做到一半：拿回來接著做。"""
        if self.kept is not None and (self.kept / "state.pkl").exists():
            with open(self.kept / "state.pkl", "rb") as f:
                vars(self).update(pickle.load(f))
            self.say(f"接著上次的第 {self.done} 步往下做")

    def slot(self, name: str, seed: int) -> Path | None:
        """畫好的一張記在哪裡。"""
        return None if self.kept is None else self.kept / f"{name}_{seed}.npy"

    def _measure(self, ims, alphas) -> list[tuple[tuple, np.ndarray]]:
        """每一張圖裡的人：（方框, 每一格的位置）。背景先換成灰色，不讓它影響深度。"""
        from few_net import _image, frame
        boxes = [frame(bounds(m)) for m in alphas]
        clean = [_image(np.asarray(im, np.float32) / 255 * m[..., None] + .5 * (1 - m[..., None])) for im, m in zip(ims, alphas)]
        return list(zip(boxes, self.nets.place(list(zip(clean, boxes)))))

    def look(self) -> None:
        """每張照片：去背、量位置、看人面向哪裡，挑一張當主要的（越正面、拍到越完整、人越大越好）。"""
        from few_net import frame
        shots = []
        for (name, im), m in zip(self.photos, self.nets.cut([im for _, im in self.photos])):
            if m is None or (m > .5).mean() < .002:
                self.unused.append((name, "照片裡找不到人"))
                continue
            x0, y0, x1, y1 = (int(v) for v in frame(bounds(m)))
            at = max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)
            shots.append({"name": name, "im": im, "alpha": m, "box": frame(bounds(m)), "at": at, "near": im.crop(at), "cut": bool((m[-2:] > .5).mean() > .02)})
        if not shots:
            raise SystemExit("照片裡找不到人")
        for s, p, odds in zip(shots, self.nets.place([(s["im"], s["box"]) for s in shots]), self.nets.tell([(WHICH, s["near"]) for s in shots], WAYS)):
            s["az"] = float(TURNS[int(np.argmax(odds))])
            s["view"] = first(s["im"], s["alpha"], p, s["box"], "半身" if s["cut"] else "全身")
            s["view"].name = s["name"]
        self.shots = sorted(shots, key=lambda s: abs(s["az"]) / 45 + 1.5 * s["cut"] - min(1.0, (bounds(s["alpha"])[3] - bounds(s["alpha"])[1]) / 1500))
        self.note("；".join(f"{s['name']} 從 {s['az']:+.0f} 度左右拍的{'（沒拍到腳）' if s['cut'] else ''}" for s in self.shots))

    def start(self) -> None:
        """四面圖 → 粗的 3D → 照片擺上去。"""
        nets, main = self.nets, self.shots[0]
        body = "半身" if main["cut"] else "全身"
        more = [s for s in self.shots[1:] if abs(_turn(s["az"] - main["az"])) > 60][:2]              # 有側面、背面的照片就一起給，那幾面不用猜
        self.paper = paper_for(np.asarray(main["im"], np.float32) / 255, main["alpha"])
        text = SHEET.format(feet=FEET[body], paper=self.paper) + "".join(f" Picture {i} is a photograph of the same person {looks(s['az'], 0)}." for i, s in enumerate(more, 2))
        sheet = {"text": (text, [s["near"] for s in (main, *more)], 1024 if not more else 768), "name": "四面圖", "w": 2048, "h": 1024}
        sheet = self.paint([sheet], self.seed)[0]
        self.save("四面圖", sheet)
        self.sheet = beside(main, sheet)
        people = figures(sheet)
        alphas = nets.cut(people)
        if any(m is None for m in alphas):
            raise SystemExit("四面圖裡認不出四個人")
        shells = [first(im, m, p, b, body) for im, m, (b, p) in zip(people, alphas, self._measure(people, alphas))]
        for v in (main["view"], *shells):                                  # 主要那一張拍到哪裡，成品就做到哪裡：切口外面當成沒有人，下緣才會是整齊的
            v.blind = None
        self.people = [{"az": float(az), "near": im} for az, im in zip((0, 90, 180, -90), people)]
        front, sides = stand_up(shells[0], shells, self.note)
        if not main["cut"]:
            pair = [sides[90], sides[-90]]
            self.floor = float(np.median([np.percentile(G.spots(v)[:, 1], ENDS[1]) for v in pair])), pair
        self.rough = [self.grounded(G.moved(front, np.eye(3), np.zeros(3), rank=ROUGH, name="粗0")), *sides.values()]
        for s in self.shots:
            v, got = join(nets.draw, self.rough + self.views, s["view"], [s["az"] + d for d in (-45, -22, 0, 22, 45)], s["cut"])
            fits = got["重疊"] >= ALIKE[0] and got["貼合"] >= ALIKE[1] and got["顏色差"] <= ALIKE[2]
            self.note(f"{s['name']} 對到 {got['az']:+.0f} 度：輪廓重疊 {got['重疊']:.0%}、表面貼合 {got['貼合']:.0%}、顏色差 {got['顏色差']:.3f}")
            if s is not main and not fits:
                self.unused.append((s["name"], "姿勢或衣服跟主要那張不一樣，只拿來當參考"))
                continue
            s["az"] = got["az"]
            self.views.append(self.grounded(settled(nets.draw, self.rough, v) if s is main else v))
            self.used.append((s["name"], s["im"], lens(self.views[-1], s["im"], s["box"])))
        G.carve(self.rough, self.views)
        self.stand = Stand(self.rough + self.views, self.views[0].cam.eye, main["cut"])
        k = self.stand
        self.note(f"粗的 3D 好了：高 {k.size[1]:.2f}、寬 {k.size[0]:.2f}、厚 {k.size[2]:.2f} 公尺；相機離 {k.dist:.2f} 公尺，畫面 {k.w}×{k.h}")

    def grounded(self, v: G.View) -> G.View:
        """這張圖的腳踩到地面上。"""
        return G.plant(v, *self.floor) if self.floor else v

    def real(self) -> list[G.View]:
        """放進 3D 的真照片。"""
        return self.views[:len(self.used)]

    def closeups(self) -> list[G.View]:
        return [v for k in self.near.values() for v in k]

    def layers(self) -> list[list[G.View]]:
        """顏色照什麼順序來：近照先看，沒拍到的才看整個人的那幾張，最後是粗的。照片在哪一段夠清楚，就排在那一段的近照前面。"""
        return stack(*([v for v in self.real() if fine(v, self.close[k])] + near for k, near in self.near.items()), self.views, self.rough)

    def paint(self, jobs: list[dict], seed: int) -> list[np.ndarray]:
        """讀提示詞、畫。上次已經畫好的不用再讀、再畫。"""
        for j in jobs:
            j["kept"] = self.slot(j["name"], seed)
        new = [j for j in jobs if "read" not in j and not (j["kept"] and j["kept"].exists())]
        for j, r in zip(new, self.nets.read([j["text"] for j in new]) if new else ()):
            j["read"] = r
        return self.nets.paint([{**{k: j[k] for k in ("read", "base", "free", "kept") if k in j}, "w": j["w"], "h": j["h"], "seed": seed, "loose": LOOSE} for j in jobs])

    def turn(self, todo) -> None:
        """補一輪：todo 是（哪一段, 角度, 從多上面看），一起做，都接在已經知道的後面。哪一段是空的就是整個人；有寫就是那一段的近照：整個人那幾張放大是糊的，照著它畫清楚。"""
        from few_net import _image
        nets, paper, jobs = self.nets, PAPER[self.paper], []
        placed, away = list(zip([s for s in self.shots if s["name"] in [u[0] for u in self.used]], self.views)), lambda s, j: abs(_turn(s["az"] - j["az"]))
        for part in dict.fromkeys(k[0] for k in todo):
            stand, skin = self.close[part] if part else self.stand, self.skin(part)
            sharp = [v for v in self.real() if fine(v, stand)] + self.closeups() if part else None
            for j in [{**half_done(skin, self.views + self.closeups(), self.layers(), stand.cam(az, el, *far), az, el, paper, sharp, part, self.real()), "far": far[0] if far else stand.dist} for k, az, el, *far in todo if k == part]:
                if part and (~j["free"]).sum() >= .8 * j["solid"].sum():
                    continue                                                                              # 照片自己就夠細的那一面不用畫
                self.save(f"底_{j['name']}", j["base"])
                if part:                                                                                  # 參考圖是照片那一面，一樣的取景。看不到臉的角度，不能給它看得到臉的：它會照抄，背後就長出一張臉
                    s, v = min(placed, key=lambda k: away(k[0], j))
                    j["refs"] = [(s["az"], _image(G.photo(skin, [[v]], stand.cam(s["az"], 0), paper)))] if part in CLOTHES or face(j["az"]) else []
                else:                                                                                     # 有從這附近拍的照片就看照片，沒有就看四面圖裡最近的那一面
                    seen = [s for s in self.shots if away(s, j) < 60 and face(s["az"]) <= face(j["az"])]
                    s = min(seen or [p for p in self.people if face(p["az"]) <= face(j["az"])], key=lambda k: away(k, j))
                    j["refs"] = [(s["az"], s["near"])]
                jobs.append(j)
            del skin                                                                                      # 顯存讓給繪圖模型
        if not jobs:
            return
        for j in jobs:
            j["text"] = ask(j["az"], j["el"], [looks(az, 0, j["part"] not in CLOTHES) for az, _ in j["refs"]], self.paper, j["part"]), [_image(j["base"]), *(im for _, im in j["refs"])], 800
            j["w"], j["h"] = j["cam"].w, j["cam"].h
        todo = jobs
        for n in range(TRIES):
            made = self.paint(todo, self.seed + n)
            for j, a, m in zip(todo, made, nets.cut([_image(a) for a in made], [bounds(j["solid"]) for j in todo])):
                if m is not None:
                    a, m, j["moved"] = seat(j, a, m)
                lap, off = (0.0, 1.0) if m is None else follows(j, a, m)
                if lap >= FOLLOW[0] and off <= FOLLOW[1]:
                    self.save(f"畫_{j['name']}", a)
                    a, m, j["beauty"] = honest(j, a, m)
                    j["made"] = a, m
                else:
                    j["why"] = "畫出來的圖裡找不到人" if m is None else f"人的輪廓只重疊 {lap:.0%}，要 {FOLLOW[0]:.0%} 以上" if lap < FOLLOW[0] else f"{j['part'] or '頭'}的顏色差 {off:.2f}，最多 {FOLLOW[1]:.2f}"
                    self.save(f"錯_{j['name']}_{n}", a)
                    self.note(f"{where(j['az'], j['part'], j['el'])}第 {n + 1} 次沒有照著底圖畫：{j['why']}。" + ("換一個再畫" if n + 1 < TRIES else "這個角度不用"))
            todo = [j for j in todo if "made" not in j]
            if not todo:
                break
        self.missed += [{"where": where(j["az"], j["part"], j["el"]), "why": f"畫了 {TRIES} 次都沒有照著底圖畫。最後一次：{j['why']}"} for j in todo]
        jobs, new = [j for j in jobs if "made" in j], []
        for j, (b, p) in zip(jobs, self._measure([_image(j["made"][0]) for j in jobs], [j["made"][1] for j in jobs])):
            (a, m) = j["made"]
            v, off = settle(j, a, m, p, b, j["far"])
            v = self.grounded(v)
            if j["part"]:
                G.fade(v, .05)
            new.append(v)
            self.save(f"補_{j['name']}", a)
            if j["beauty"]:
                self.beauty.append({"where": where(j["az"], j["part"], j["el"]), "name": j["name"], **j["beauty"]})
                self.note(f"{where(j['az'], j['part'], j['el'])}原本被改掉：五官挪了 {j['beauty']['挪_毫米'][0]}（最多 {j['beauty']['挪_毫米'][1]}）毫米、顏色差 {j['beauty']['顏色_階'][0]} 階，已經換回照片的")
            self.note(f"{where(j['az'], j['part'], j['el'])}補好了：原本知道 {(j['known'] & (m > .5)).sum() / max(1, (m > .5).sum()):.0%}，" + (f"接上去之前差 {off * 1000:.0f} 毫米" if math.isfinite(off) else "沒有已經知道的地方可以對")
                      + (f"，整個人搬了 {j['moved']:.0f} 個像素" if j["moved"] >= .5 else ""))
        G.carve(new, self.real(), .015)                                                                   # 真照片說那裡沒有東西，補出來的就不能有
        for j, v in zip(jobs, new):
            (self.near.setdefault(j["part"], []) if j["part"] else self.views).append(v)

    def skin(self, part: str = "") -> G.Skin:
        """目前知道的全部合成一張皮。part：只合那一段，格子細一點（頭細一半，衣服三分之二）。"""
        every = self.views + self.closeups() + self.rough
        if not part:
            return self.nets.skin(every, CELL)
        m, tall, side = self.close[part].middle, self.close[part].tall, .5 * max(self.stand.size[0], self.stand.size[2]) + .05
        lo, hi = np.array([m[0] - side, m[1] - tall / 2 - .05, m[2] - side]), np.array([m[0] + side, m[1] + tall / 2 + .13, m[2] + side])
        return self.nets.skin(every, max(CELL / 2 if part == "頭" else CELL / 1.5, float((np.prod(hi - lo) / MOST) ** (1 / 3))), (lo, hi))

    def mine(self, spots: list[tuple]) -> dict:
        """近照裡哪幾張改成站在照片原本拍的地方：{（哪一段, 角度, 往上幾度）: （哪一段, 角度, 往上幾度, 多遠）}。每張照片換掉離它最近的那一個，差太遠就不換。

        站在原本的地方，近照就等於照片放大：沒有視差，五官、髮際、下巴的邊緣直接是照片的。只差十幾度，邊緣就會沾到後面的頭髮和背景。"""
        way, out = lambda az, el, *_: G.orbit((0, 0, 0), 1, az, el, 1, 1, 1).eye, {}                          # noqa: E731
        for v in self.real():
            for part, stand in self.close.items():
                at = stand.toward(v.cam.eye)
                near = {k: float(way(*at) @ way(*k[1:])) for k in spots if k[0] == part and k not in out}
                best = max(near, key=near.get, default=None)
                if best and near[best] > math.cos(math.radians(CLOSE_BY)):
                    out[best] = (part, *at)
        return out

    def go(self, rounds=ROUNDS, nearer=NEARER) -> "Around":
        def step(i, what, do, *k):
            if i > self.done:
                self.say(f"進度 {i}/{len(rounds) + len(nearer) + 3} {what}")                             # 網頁靠這一行知道做到哪裡
                do(*k)
                self.done = i
                self.remember()
        self.recall()
        step(1, "看照片", self.look)
        first, parts = self.shots[0]["az"], ("頭",) if self.shots[0]["cut"] else ("頭", *CLOTHES)          # 半身照本來就近，衣服不用再靠近一次
        nearer = [r for r in ([k for k in r if k[0] in parts] for r in nearer) if r]
        step(2, "畫四面圖，立成粗的 3D", self.start)
        for i, r in enumerate(rounds, 3):
            step(i, "補 " + "、".join(f"{az:+.0f}" for az, _ in r) + " 度", self.turn, [("", _turn(first + az), el) for az, el in r])
        every = self.rough + self.views
        self.close = self.close or {k: self.stand.head(every) if k == "頭" else self.stand.band(every, *CLOTHES[k]) for k in parts}
        nearer = [[(k, _turn(first + az), el) for k, az, el in r] for r in nearer]
        mine = self.mine([k for r in nearer for k in r])
        for i, r in enumerate(nearer, len(rounds) + 3):
            step(i, "靠近再畫：" + "；".join(where(az, k, el) for k, az, el in r), self.turn, [mine.get(k, k) for k in r])
        self.say(f"進度 {len(rounds) + len(nearer) + 3}/{len(rounds) + len(nearer) + 3} 交出環繞畫面")
        return self

    def rings(self, n: int):
        """要交出去的畫面，一張一張給：（檔名, 相機, 每一疊看到的，給 G.blend 接起來）。整個人 n 張；有近照的那幾段各再繞一圈。最後一次給的是起始點：（None, 位置, 顏色）。"""
        layers, points = self.layers(), None
        for part, name, angles in (("", "f", ring(n)), ("頭", "h", ring(n * 3 // 4 - len(BELOW), above=n // 6) + BELOW), ("上身", "u", ring(n // 2)), ("下身", "l", ring(n // 2))):
            if part and not self.near.get(part):
                continue
            skin, stand = self.skin(part), self.close[part] if part else self.stand
            for i, at in enumerate(angles):
                cam = stand.cam(*at)
                yield f"{name}{i:03d}.png", cam, G.seen(skin, layers, cam)
            points = points or dots([skin.wear(v) for v in self.views + self.closeups()])
            del skin
        yield None, *points


def settled(draw, model: list[G.View], v: G.View) -> G.View:
    """照片那一面的深度照粗的 3D 一段一段順過去：只看一張照片，量不準頭和腳誰在前面。"""
    _, z, _, has = draw(model, v.cam)
    same, y = has & v.ok, v.cam.lift(v.depth)[..., 1]
    lo, hi = np.percentile(y[v.ok], (.5, 99.5))
    band, gap = np.floor((y - lo) / (hi - lo) * G.BANDS), np.full(G.BANDS, np.nan)
    for b in range(G.BANDS):
        d = (z - v.depth)[same & (band == b)]
        if len(d) > 50:
            gap[b] = np.clip(np.median(d), -G.BEND, G.BEND)
    return G.bent(v, G.along(gap, (float(lo), float(hi)), .10))


def ring(n: int, above: int = 0) -> list[tuple[float, float]]:
    """拿去訓練的 n 張各從哪裡看：三分之二平視繞一圈，剩下的一半從上面一點、一半從下面一點。above：其中幾張改成從很上面看，頭頂才看得到。"""
    n -= above
    flat = n - n // 3
    high = n // 6
    low = n - flat - high
    return [(i * 360 / flat, 0.0) for i in range(flat)] + [((i + .5) * 360 / k, el) for k, el in ((high, 15.0), (low, -10.0), (above, 45.0)) for i in range(k)]


def dots(views: list[G.View], n: int = DOTS) -> tuple[np.ndarray, np.ndarray]:
    """給訓練當起點的點：（位置, 顏色 0 到 255）。每張圖照它能信的像素數分。"""
    got = [v.dots(1) for v in views]
    p, c, t = (np.concatenate(k) for k in zip(*got))
    pick = np.flatnonzero(t > .25)
    pick = pick[np.random.default_rng(1).permutation(len(pick))[:n]]
    return p[pick], (np.clip(c[pick], 0, 1) * 255 + .5).astype(np.uint8)


def hand_in(out: Path, a: Around, n: int) -> None:
    """寫出一圈畫面、每張的相機、起始點、照片對到哪一格（只當參考的照片寫明原因，不對到任何一格）。"""
    import colmap_io as C
    from few_net import _image
    shutil.rmtree(out / "images", ignore_errors=True)                    # 上次交到一半的
    (out / "images").mkdir(parents=True)
    cams, images, table, stand = {}, [], [{"photo": name, "frame": None, "why": why} for name, why in a.unused], a.stand

    def add(name, cam):
        i = len(images) + 1
        cams[i] = cam.pinhole()
        images.append({"id": i, "camera_id": i, "name": name, **cam.pose()})
    def write(name, cam, got):
        """人的輪廓是算出來的，直接存成透明度：不用再去背，邊緣也不會沾到背景的顏色。"""
        color, alpha = G.blend(got, cam)
        _image(np.dstack([color, alpha])).save(out / "images" / name, compress_level=1)
    with ThreadPoolExecutor(3) as pool:                                  # 看過去要用顯卡，一次一張；接起來和存檔用處理器，好幾張一起
        busy = []
        for name, *rest in a.rings(n):
            if name is None:
                points = rest
                break
            busy.append(pool.submit(write, name, *rest))
            add(name, rest[0])
            if len(busy) > 4:
                busy.pop(0).result()
        for b in busy:
            b.result()
    for i, (name, im, cam) in enumerate(a.used):                         # 真照片自己也是一格：同一個取景，連背景一起，run.py 才認得出來
        k = min(1.0, max(stand.w, stand.h) / max(im.size))
        w, h = round(im.width * k), round(im.height * k)
        im.resize((w, h), Image.LANCZOS).save(out / "images" / f"photo_{i:02d}.png", compress_level=1)
        add(f"photo_{i:02d}.png", G.Cam(cam.R, cam.eye, cam.f * k, w, h, cam.cx * w / im.width, cam.cy * h / im.height))
        table.append({"photo": name, "frame": f"photo_{i:02d}.png"})
    C.write_text(out / "sparse" / "0", cams, images, *points)
    (out / "anchors.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    (out / "missed.json").write_text(json.dumps(a.missed, ensure_ascii=False), encoding="utf-8")
    (out / "beauty.json").write_text(json.dumps([{k: v for k, v in b.items() if k != "row"} for b in a.beauty], ensure_ascii=False), encoding="utf-8")
    if a.beauty:                                                         # 一列一個角度：照片、它畫的、差在哪（越紅差越多）、換回照片以後
        _image(np.concatenate([b["row"] for b in a.beauty])).save(out / "beauty.jpg", quality=90)
    if a.sheet is not None:
        _image(a.sheet).save(out / "sheet.jpg", quality=90)


def shelf(out: Path, photos: list[Path], *more) -> Path:
    """做到一半的東西放哪裡。照片、設定、程式有一樣跟上次不同，上次的就不能接，清掉重來。"""
    h = hashlib.sha256(repr(more).encode())
    for f in (*photos, *(HERE / n for n in ("few.py", "few_geo.py", "few_net.py", "matte_net.py"))):
        h.update(f.read_bytes())
    kept, key = out / "kept", out / "kept" / "key.txt"
    if not key.exists() or key.read_text(encoding="utf-8") != h.hexdigest():
        shutil.rmtree(kept, ignore_errors=True)
        kept.mkdir(parents=True)
        key.write_text(h.hexdigest(), encoding="utf-8")
    return kept


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="補角度：一到十九張照片變成一圈畫面")
    ap.add_argument("--photos", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--views", type=int, default=48)
    ap.add_argument("--body", default="全身", choices=("全身", "半身"))
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    import locate
    from transformers.utils import logging
    from few_net import Later, Nets
    logging.disable_progress_bar()
    logging.set_verbosity_error()
    out = Path(a.out)
    (out / "work").mkdir(parents=True, exist_ok=True)
    files = sorted(Path(a.photos).glob("*.png"))
    photos = [(f.name, Image.open(f).convert("RGB")) for f in files]
    if not photos:
        raise SystemExit("照片資料夾裡沒有照片")
    say, models = lambda t: print(t, flush=True), Path(locate.tool("few")).parents[1]          # noqa: E731
    until = time.monotonic() + 60 * float(os.environ.get("OMNIS_M3D_MINUTES") or "inf")
    try:
        done = Around(photos, Nets(Path(locate.tool("matte")).parents[1], models / "pointmap", models / "painter", say, until), out / "work", a.seed, say, shelf(out, files, a.seed, a.body, str(models))).go()
        if time.monotonic() + 1.75 * EACH * a.views > until:           # 整個人一圈，頭再四分之三圈
            raise Later
    except Later:
        say("這次借的時間不夠做完，先把顯卡還回去。做好的都記下來了")
        return AGAIN
    hand_in(out, done, max(8, a.views))
    os.replace(done.kept / "state.pkl", out / "model.pkl")             # 每張圖的相機、深度、顏色：mesh.py 做網格要用
    done.note(f"交出 {a.views} 張環繞畫面，{len(done.used)} 張照片放進 3D，{len(done.unused)} 張只當參考")
    return 0


if __name__ == "__main__":
    import few                                                          # 記下來的東西要寫明是 few 的，下一次才認得；直接跑的話這裡叫 __main__
    raise SystemExit(few.main())
