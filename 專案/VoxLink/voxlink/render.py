"""逐字稿輸出：Markdown、TXT、SRT、VTT。segments = [{start, end, text}]，秒為單位。"""
from __future__ import annotations


def _clock(seconds: float, sep: str = ",") -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _short(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def to_txt(segments: list[dict]) -> str:
    return "\n".join(s["text"].strip() for s in segments if s["text"].strip()) + "\n"


def to_srt(segments: list[dict]) -> str:
    out = []
    for i, s in enumerate((s for s in segments if s["text"].strip()), 1):
        out.append(f"{i}\n{_clock(s['start'])} --> {_clock(s['end'])}\n{s['text'].strip()}\n")
    return "\n".join(out)


def to_vtt(segments: list[dict]) -> str:
    body = [f"{_clock(s['start'], '.')} --> {_clock(s['end'], '.')}\n{s['text'].strip()}\n"
            for s in segments if s["text"].strip()]
    return "WEBVTT\n\n" + "\n".join(body)


def paragraphs(segments: list[dict], span: float = 60.0) -> list[dict]:
    """把短句併成約一分鐘一段，段首帶時間，蒸餾筆記可以回指到這個時間。"""
    paras: list[dict] = []
    for s in segments:
        text = s["text"].strip()
        if not text:
            continue
        if paras and s["start"] - paras[-1]["start"] < span:
            paras[-1]["text"] += text if _cjk_join(paras[-1]["text"], text) else " " + text
            paras[-1]["end"] = s["end"]
        else:
            paras.append({"start": s["start"], "end": s["end"], "text": text})
    return paras


def _cjk_join(left: str, right: str) -> bool:
    return bool(left) and (ord(left[-1]) > 0x2E80 or ord(right[0]) > 0x2E80)


def to_markdown(segments: list[dict], meta: dict) -> str:
    title = meta.get("title") or "逐字稿"
    lines = [f"# {title}", ""]
    for label, key in (("日期", "date"), ("學期", "term"), ("課程", "course_name"), ("週次", "week"),
                       ("主題", "topic"), ("模型", "asr_model"), ("版本", "version")):
        value = meta.get(key)
        if value not in (None, ""):
            lines.append(f"- {label}：{value}")
    lines.append("")
    for p in paragraphs(segments):
        lines += [f"**[{_short(p['start'])}]** {p['text']}", ""]
    return "\n".join(lines).rstrip() + "\n"
