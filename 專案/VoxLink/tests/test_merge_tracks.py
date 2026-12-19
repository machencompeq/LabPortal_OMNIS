"""雙裝置錄音合併：用合成的「說話」（隨機起伏的噪音）驗證對齊、時鐘漂移、挑軌。"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import merge_tracks as mt  # noqa: E402

R = mt.RATE


def speech(seconds: int, seed: int = 0) -> np.ndarray:
    """像說話的訊號：0.1～0.6 秒的聲音和停頓交錯，音量隨機。"""
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(seconds * R).astype(np.float32)
    env, pos = np.zeros(len(x), np.float32), 0
    while pos < len(x):
        on, off = (rng.uniform(0.1, 0.6, 2) * R).astype(int)
        env[pos:pos + on] = rng.uniform(0.3, 1.0)
        pos += on + off
    return x * env * 0.1


def device(src: np.ndarray, start_s: float, ppm: float, noise: float, gain=1.0, seed: int = 1) -> np.ndarray:
    """另一台裝置錄到的同一段聲音：晚 start_s 秒開始錄、時鐘快慢 ppm、底噪 noise、音量 gain（可隨時間變）。"""
    t = start_s * R + np.arange(int(len(src) - start_s * R)) * (1 + ppm * 1e-6)
    t = t[t < len(src) - 1]
    y = np.interp(t, np.arange(len(src)), src * gain).astype(np.float32)
    return y + noise * np.random.default_rng(seed).standard_normal(len(y)).astype(np.float32)


@pytest.mark.parametrize("start_s,ppm", [(0.0, 0.0), (7.3, 80.0), (41.0, -80.0)])
def test_align_finds_offset_and_drift(start_s, ppm):
    src = speech(240)
    al = mt.align(device(src, 0, 0, 0.003), device(src, start_s, ppm, 0.003, seed=2))
    for t in (60, 120, 200):                       # 第 t 秒在 B 的位置，誤差 5 ms 以內
        want = (t - start_s) / (1 + ppm * 1e-6)
        assert abs(al.b_time(t) - want) < 0.005


def test_align_when_a_started_later():
    src = speech(180)
    al = mt.align(device(src, 12.5, 0, 0.003), device(src, 0, 0, 0.003, seed=2))
    assert abs(al.b_time(30) - 42.5) < 0.005


def test_align_rejects_unrelated_recordings():
    with pytest.raises(mt.AlignError):
        mt.align(speech(120, seed=1), speech(120, seed=99))


def test_picks_clearer_track_per_segment():
    src = speech(240)
    near_a = np.where(np.arange(len(src)) < 120 * R, 1.0, 0.05).astype(np.float32)   # 前半靠近 A，後半靠近 B
    a = device(src, 0, 0, 0.004, gain=near_a)
    b = device(src, 5, 40, 0.004, gain=1.05 - near_a, seed=2)
    out, report = mt.merge(a, b)
    used = lambda t: next(s["track"] for s in report["segments"] if s["start"] <= t < s["end"])  # noqa: E731
    assert [used(t) for t in (30, 60, 100, 140, 180, 220)] == ["A", "A", "A", "B", "B", "B"]
    assert abs(len(out) - len(a)) < R
    # 合併後和原聲對得上：同一時間點的相關係數高，表示沒有錯位也沒有疊加梳狀濾波
    # （先濾掉 4 kHz 以上：白噪音的高頻遇到不到一個取樣點的位移就會失去相關，說話的能量不在那裡）
    low = lambda x: np.convolve(x, np.ones(4) / 4, mode="same")  # noqa: E731
    fo, fs = low(out), low(src)
    for t in (60, 180):
        s = slice(t * R, (t + 5) * R)
        lag = [np.corrcoef(fo[s], fs[s.start + d:s.stop + d])[0, 1] for d in range(-80, 81)]
        assert max(lag) > 0.9


def test_never_flips_between_equal_tracks():
    src = speech(120)
    _, report = mt.merge(device(src, 0, 0, 0.004), device(src, 0, 0, 0.004, seed=2))
    assert len(report["segments"]) == 1


def test_uses_other_track_where_one_is_missing():
    src = speech(200)
    a = device(src, 0, 0, 0.004)[:100 * R]          # A 在 100 秒就停了（沒電）
    b = device(src, 20, 0, 0.02, seed=2)            # B 晚開始、比較吵
    out, report = mt.merge(a, b)
    assert abs(len(out) / R - 200) < 1
    assert report["segments"][0]["track"] == "A" and report["segments"][-1]["track"] == "B"
    assert np.abs(out).max() <= 1.0
