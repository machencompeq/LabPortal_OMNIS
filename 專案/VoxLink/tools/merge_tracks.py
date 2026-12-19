"""把同一堂課的兩份錄音（例如手機放講桌附近、筆電在座位）合成一份，給 VoxLink 定稿轉錄。

    python tools/merge_tracks.py 筆電.m4a 手機.m4a -o 合併.wav

做法：
1. 用音量起伏找出兩份錄音差幾秒，再每 20 秒用波形（GCC-PHAT）細對一次，順便量出兩台時鐘的快慢。
2. 每 5 秒估一次兩軌的訊噪比，挑比較清楚的那一軌；差不到 3 dB 就不換，換的時候在安靜處接。
3. 只挑軌、不相加：兩支麥克風到說話者的距離不同，相加會互相抵消（梳狀濾波），反而更難辨識。

時間軸涵蓋兩份錄音的聯集；其中一台晚開或早停的部分，直接用另一台。
不用拍手也能對齊；開錄後拍一下手，方便自己確認。
"""
from __future__ import annotations

import argparse
import json
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

RATE = 16000
HOP = RATE // 50            # 音量曲線每 20 ms 一格
ANCHOR_S, WIN_S = 20, 8     # 每 20 秒取 8 秒細對
BLOCK_S = 5                 # 每 5 秒挑一次軌
SWITCH_DB = 3.0             # 另一軌要好這麼多才換
TARGET_RMS = 0.07           # 約 -23 dBFS
MAX_GAIN = 10.0


class AlignError(RuntimeError):
    """兩份錄音對不起來，多半不是同一堂課。"""


@dataclass
class Alignment:
    """A 的第 t 秒 = B 的第 slope * t + shift 秒。"""
    slope: float
    shift: float
    anchors: int

    def b_time(self, t):
        return self.slope * t + self.shift


def _envelope(x: np.ndarray) -> np.ndarray:
    n = len(x) // HOP
    e = np.log(np.sqrt(np.mean(x[:n * HOP].reshape(n, HOP) ** 2, axis=1)) + 1e-5)
    k = 50                  # 減掉 1 秒平均：只留說話的起伏，不受音量與底噪影響
    e = e - np.convolve(np.pad(e, (k // 2, k - 1 - k // 2), mode="edge"), np.ones(k) / k, mode="valid")
    return e / (e.std() + 1e-9)


def _coarse(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """回傳（B 的時間 - A 的時間（秒），準到約 20 ms；相關分數）。"""
    ea, eb = _envelope(a), _envelope(b)
    if min(len(ea), len(eb)) < 10 * RATE // HOP:
        raise AlignError("錄音太短，至少要 10 秒")
    n = 1 << int(np.ceil(np.log2(len(ea) + len(eb))))
    c = np.fft.irfft(np.conj(np.fft.rfft(ea, n)) * np.fft.rfft(eb, n), n)
    i = int(np.argmax(c))
    return (i if i < n // 2 else i - n) * HOP / RATE, float((c[i] - c.mean()) / c.std())


def _fine(wa: np.ndarray, wb: np.ndarray) -> tuple[int, float]:
    """GCC-PHAT：wb 比 wa 長，回傳 wa 在 wb 裡的起點與尖峰突出程度。"""
    n = 1 << int(np.ceil(np.log2(len(wa) + len(wb))))
    x = np.conj(np.fft.rfft(wa, n)) * np.fft.rfft(wb, n)
    c = np.abs(np.fft.irfft(x / (np.abs(x) + 1e-9), n)[:len(wb) - len(wa) + 1])
    i = int(np.argmax(c))
    return i, float(c[i] / (c.std() + 1e-12))


def align(a: np.ndarray, b: np.ndarray) -> Alignment:
    shift, score = _coarse(a, b)
    win, pts = WIN_S * RATE, []
    # 時鐘誤差一小時可差 0.4 秒：搜尋範圍跟著離粗對齊點的距離放寬
    margin = int((0.15 + 2e-4 * max(len(a), len(b)) / RATE) * RATE)
    for s in range(0, len(a) - win, ANCHOR_S * RATE):
        lo = s + int(shift * RATE) - margin
        if lo < 0 or lo + win + 2 * margin > len(b):
            continue
        i, peak = _fine(a[s:s + win], b[lo:lo + win + 2 * margin])
        if peak > 8:
            pts.append((s / RATE, (lo + i) / RATE))
    if len(pts) < 3:
        return _coarse_only(shift, score, len(pts))
    t, d = np.array(pts).T
    d = d - t
    # Theil–Sen：少數錨點對錯也不受影響
    i, j = np.triu_indices(len(t), 1)
    k = float(np.median((d[j] - d[i]) / (t[j] - t[i])))
    k = k if abs(k) < 5e-4 else 0.0
    c = float(np.median(d - k * t))
    good = np.abs(d - k * t - c) < 0.02
    if good.sum() < 3:
        return _coarse_only(shift, score, int(good.sum()))
    k, c = map(float, np.polyfit(t[good], d[good], 1))
    return Alignment(1 + k, c, int(good.sum()))


def _coarse_only(shift: float, score: float, anchors: int) -> Alignment:
    """細對不出來（太短或太吵）：粗對齊的尖峰夠突出才採用。不相關的錄音分數大約 4～5。"""
    if score < 8:
        raise AlignError(f"兩份錄音對不起來（相關分數 {score:.1f}，波形錨點 {anchors} 個）。確認是同一堂課")
    return Alignment(1.0, shift, anchors)


def _snr_db(x: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """每個 5 秒區塊的訊噪比；沒錄到的區塊是 -inf。底噪取前後各 30 秒最安靜的 10%。"""
    f = HOP
    n = len(x) // f
    p = np.mean(x[:n * f].reshape(n, f) ** 2, axis=1) + 1e-12
    valid = ok[:n * f:f]
    per, out = BLOCK_S * RATE // f, []
    for s in range(0, n, per):
        v = valid[s:s + per]
        if v.mean() < 0.9:
            out.append(-np.inf)
            continue
        lo, hi = max(0, s - 30 * RATE // f), s + per + 30 * RATE // f
        floor = np.percentile(p[lo:hi][valid[lo:hi]], 10)
        out.append(10 * np.log10(np.percentile(p[s:s + per][v], 90) / floor))
    return np.array(out)


def _choose(sa: np.ndarray, sb: np.ndarray) -> list[int]:
    """每區塊用哪軌（0=A、1=B）。用前後三塊的平均比，差距夠大才換。"""
    with np.errstate(invalid="ignore"):
        d = np.where(np.isneginf(sa) & np.isneginf(sb), 0.0, sb - sa)
    fin = np.clip(d, -60, 60)
    sm = np.convolve(np.pad(fin, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    cur, out = int(np.median(fin) > 0), []
    for i in range(len(d)):
        if np.isinf(d[i]):
            cur = int(d[i] > 0)                    # 只有一軌有聲音
        elif (sm[i] > SWITCH_DB) if cur == 0 else (sm[i] < -SWITCH_DB):
            cur = 1 - cur
        out.append(cur)
    return out


def _quiet_point(x: np.ndarray, at: int, reach: int = RATE) -> int:
    lo, hi, w = max(0, at - reach), min(len(x), at + reach), RATE // 5
    if hi - lo < 2 * w:
        return at
    return lo + int(np.argmin(np.convolve(x[lo:hi] ** 2, np.ones(w), mode="valid"))) + w // 2


def _level(x: np.ndarray) -> np.ndarray:
    """音量調到一致。"""
    if not len(x):
        return x
    n = len(x) // HOP
    p = np.mean(x[:n * HOP].reshape(n, HOP) ** 2, axis=1) if n else np.array([np.mean(x ** 2)])
    loud = np.sqrt(np.percentile(p, 80)) + 1e-9
    return x * min(TARGET_RMS / loud, MAX_GAIN)


def merge(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, dict]:
    al = align(a, b)
    start = min(0.0, -al.shift / al.slope)                       # 聯集的起訖（A 的時間）
    end = max(len(a) / RATE, (len(b) / RATE - al.shift) / al.slope)
    t = np.arange(int((end - start) * RATE), dtype=np.float64) / RATE + start
    tracks, oks = [], []
    for x, idx in ((a, t * RATE), (b, al.b_time(t) * RATE)):
        idx = np.rint(idx).astype(np.int64)
        ok = (idx >= 0) & (idx < len(x))
        tracks.append(np.where(ok, x[np.clip(idx, 0, len(x) - 1)], 0).astype(np.float32))
        oks.append(ok)
    sa, sb = (_snr_db(x, ok) for x, ok in zip(tracks, oks))
    pick = _choose(sa, sb)

    cuts = [(0, pick[0])] if pick else [(0, 0)]
    for i in range(1, len(pick)):
        if pick[i] != pick[i - 1]:
            at = i * BLOCK_S * RATE
            near = oks[0][max(0, at - RATE):at + RATE].all() and oks[1][max(0, at - RATE):at + RATE].all()
            cuts.append((_quiet_point(tracks[pick[i - 1]], at) if near else at, pick[i]))
    ends = [c[0] for c in cuts[1:]] + [len(t)]
    out, fade = np.zeros(len(t), np.float32), RATE // 100
    for (s, k), e in zip(cuts, ends):
        seg = _level(tracks[k][s:e]).copy()
        m = min(fade, len(seg) // 2)
        if m:                                                    # 接點 10 ms 淡入淡出，避免喀聲
            ramp = np.linspace(0, 1, m, dtype=np.float32)
            seg[:m] *= ramp
            seg[-m:] *= ramp[::-1]
        out[s:e] = seg
    peak = np.abs(out).max(initial=0)
    if peak > 1:
        out = np.clip(out, -1, 1)
    segs = [{"start": round(s / RATE, 2), "end": round(e / RATE, 2), "track": "AB"[k]} for (s, k), e in zip(cuts, ends)]
    share = sum(x["end"] - x["start"] for x in segs if x["track"] == "B") / max(len(t) / RATE, 1e-9)
    return out, {"b_minus_a_s": round(al.shift, 3), "drift_ppm": round((al.slope - 1) * 1e6, 1), "anchors": al.anchors,
                 "duration_s": round(len(t) / RATE, 1), "b_share": round(share, 3), "segments": segs}


def main() -> int:
    p = argparse.ArgumentParser(description="合併同一堂課的兩份錄音，每段挑比較清楚的那一軌")
    p.add_argument("a", help="第一份錄音（輸出時間軸以它為準）")
    p.add_argument("b", help="第二份錄音")
    p.add_argument("-o", "--out", required=True, help="輸出 wav（16 kHz 單聲道），再上傳到 VoxLink")
    args = p.parse_args()
    if Path(args.out).exists():
        p.error(f"{args.out} 已存在，不覆蓋")
    from faster_whisper.audio import decode_audio
    try:
        out, report = merge(*(decode_audio(x, sampling_rate=RATE) for x in (args.a, args.b)))
    except AlignError as exc:
        print(exc, file=sys.stderr)
        return 1
    with wave.open(args.out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((out * 32767).astype("<i2").tobytes())
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
