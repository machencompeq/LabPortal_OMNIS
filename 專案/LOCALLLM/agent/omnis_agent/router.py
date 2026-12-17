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


class Router:
    def __init__(self, file: Path):
        self.rules = json.loads(file.read_text(encoding="utf-8"))

    def models(self) -> list[dict]:
        return [{"id": k, **v} for k, v in self.rules["models"].items()]

    def vision(self, model: str) -> bool:
        return bool(self.rules["models"].get(model, {}).get("vision"))

    def thinks(self, model: str) -> bool:
        return bool(self.rules["models"].get(model, {}).get("think"))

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
