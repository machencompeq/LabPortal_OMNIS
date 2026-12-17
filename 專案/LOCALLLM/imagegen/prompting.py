"""RealVisXL（SDXL）提示詞整理：中文翻成英文、壓到 CLIP 讀得完的長度、判斷是不是人像。

為什麼：SDXL 的文字編碼器是 CLIP，幾乎只懂英文，而且只讀前 77 個 token，後面直接截掉。
Z-Image 的編碼器是 Qwen3，看得懂中文，不經過這裡。

翻譯在「拿顯卡租約之前」呼叫地端 LLM（GPU 仲裁器 127.0.0.1:11436 → Ollama）：拿到租約後 LLM 會被卸載、排隊，
那時再叫 LLM 會卡死。LLM 不在或逾時就用原文，並在工作訊息註明。提示詞不寫進任何日誌。
"""
from __future__ import annotations

import json
import re
import urllib.request

GATE = "http://127.0.0.1:11436"
OLLAMA = "http://127.0.0.1:11434"          # 只用來讀 /api/ps（目前載入哪個模型），不經仲裁器也不佔顯卡
MODELS = ("gpt-oss:20b", "qwen3:14b")      # 已核准、翻譯品質夠的模型；優先用已經載入的，免得換模型
TIMEOUT_S = 120
MAX_CHARS = 400

CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯豈-﫿]")
PERSON = re.compile(r"\b(person|people|man|men|woman|women|girl|girls|boy|boys|child|children|kid|kids|baby|lady|"
                    r"gentleman|guy|portrait|face|faces|selfie|headshot|model|actor|actress|bride|groom|couple|"
                    r"family|student|students|teacher|doctor|nurse|worker|soldier|athlete|elderly|teen|teenager|"
                    r"fisherman|farmer|chef|dancer|singer)\b", re.I)

SYSTEM = (
    "Translate the user's image description into English for Stable Diffusion XL.\n"
    "Rules: translate faithfully; do NOT add any subject, detail, style, lighting, camera, quality or resolution "
    "words the user did not write; output ONLY the result on one line as short comma-separated phrases, main "
    "subject first; keep it under 40 words; no quotes, no explanations."
)


def has_cjk(text: str) -> bool:
    return bool(CJK.search(text))


def is_person(english: str) -> bool:
    return bool(PERSON.search(english))


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _pick_model() -> str:
    try:
        with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=3) as r:
            loaded = {m.get("name") for m in json.load(r).get("models", [])}
        for m in MODELS:
            if m in loaded:
                return m
    except (OSError, ValueError):
        pass
    return MODELS[0]


def clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = " ".join(text.split()).strip()
    text = re.sub(r"^(prompt|english prompt)\s*:\s*", "", text, flags=re.I)
    return text.strip("\"'「」“”")[:MAX_CHARS].strip()


def translate(prompt: str, post=_post, pick=_pick_model) -> tuple[str, str]:
    """回傳 (英文提示詞, 註記)。不需要翻譯就原樣回傳；失敗就回原文並說明。"""
    if not has_cjk(prompt):
        return prompt, ""
    model = pick()
    body = {"model": model, "stream": False, "think": "low" if model.startswith("gpt-oss") else False,
            "options": {"temperature": 0.2, "num_predict": 400},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    try:
        out = clean(((post(GATE + "/api/chat", body, TIMEOUT_S) or {}).get("message") or {}).get("content") or "")
    except (OSError, ValueError):
        return prompt, "翻譯服務沒有回應，用原文生圖（RealVisXL 看不太懂中文，結果可能不準）"
    if not out or has_cjk(out):
        return prompt, "翻譯失敗，用原文生圖（RealVisXL 看不太懂中文，結果可能不準）"
    return out, ""


TARGET_SYSTEM = (
    "Translate the user's phrase, which names a thing or region in a photo, into a short lowercase English noun phrase "
    "for an object detector. Output ONLY that phrase: 1 to 4 words, no punctuation, no quotes, no explanation. "
    "Examples: 牛仔褲 -> jeans; 背景 -> background; 桌上的杯子 -> cup on the table; 左邊的人 -> person on the left."
)


def translate_target(text: str, post=_post, pick=_pick_model, tries: int = 2) -> str:
    """局部重繪的「要改哪裡」→ 英文名詞片語（給 Grounding DINO）。翻不出英文回空字串，不拿中文去找。"""
    if not has_cjk(text):
        return text.strip()
    for _ in range(tries):
        model = pick()
        body = {"model": model, "stream": False, "think": "low" if model.startswith("gpt-oss") else False,
                "options": {"temperature": 0.1, "num_predict": 300},
                "messages": [{"role": "system", "content": TARGET_SYSTEM}, {"role": "user", "content": text}]}
        try:
            out = clean(((post(GATE + "/api/chat", body, TIMEOUT_S) or {}).get("message") or {}).get("content") or "")
        except (OSError, ValueError):
            continue
        out = re.sub(r"[^A-Za-z0-9 \-]", " ", out.split("->")[-1]).strip().lower()
        if out and not has_cjk(out) and len(out.split()) <= 6:
            return " ".join(out.split())
    return ""
