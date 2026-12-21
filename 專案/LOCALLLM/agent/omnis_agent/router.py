"""自動選模型。規則在 models.json，跟 OpenCode 外掛共用同一份。"""
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Choice:
    model: str
    think: bool
    why: str
    auto: bool
    reasoning: str = "none"      # 送給 /v1 的 reasoning_effort；空字串代表不送，用模型自己的預設
    context: int = 0             # 這個模型的上下文上限；0 代表用整台共用的設定


class Router:
    def __init__(self, file: Path):
        self.rules = json.loads(file.read_text(encoding="utf-8"))

    def models(self) -> list[dict]:
        return [{"id": k, **v} for k, v in self.rules["models"].items()]

    def vision(self, model: str) -> bool:
        return bool(self.rules["models"].get(model, {}).get("vision"))

    def thinks(self, model: str) -> bool:
        return bool(self.rules["models"].get(model, {}).get("think"))

    def context(self, model: str) -> int:
        return int(self.rules["models"].get(model, {}).get("context", 0))

    def reasoning(self, model: str, think: bool, effort: int = -1) -> str:
        """gpt-oss 關不掉思考，只有 low／medium／high；其他模型用 none 關掉，不送就是打開。"""
        levels = self.rules["models"].get(model, {}).get("levels")
        if not levels:
            return "" if think else "none"
        return levels[0] if not think else levels[-1] if effort >= 3 else levels[len(levels) // 2]

    def pick(self, wanted: str, text: str, image: bool) -> Choice:
        if wanted and wanted != "auto":
            base = wanted.removesuffix("-think")
            if base not in self.rules["models"]:
                raise ValueError(f"沒有這個模型：{wanted}")
            return Choice(base, wanted.endswith("-think"), "你指定的模型", False)
        low = text.lower()
        for r in self.rules["routes"]:
            when = r["when"]
            if when.get("image") and not image:
                continue
            if when.get("keywords") and not any(k.lower() in low for k in when["keywords"]):
                continue
            return Choice(r["model"], bool(r.get("think")), r["why"], True)
        return Choice(self.rules["fallback"], False, "沒有符合的規則，用預設模型", True)
