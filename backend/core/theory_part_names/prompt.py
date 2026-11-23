"""部品の短い名前 — 生成プロンプトと構造化出力の形。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12.4。
素材（論文由来 = untrusted）は ``json.dumps`` の区画に隔離し、``UNTRUSTED_SOURCE_NOTICE`` を添える（PN7）。
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

from pydantic import BaseModel, Field

from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE
from core.theory_part_names import schema


class PartNameWire(BaseModel):
    handle: str = Field(default="", description="素材表の持ち手（P1 など）")
    name: str = Field(default="", description="部品の短い名前（日本語の名詞句）")


class PartNamesWire(BaseModel):
    names: list[PartNameWire] = Field(default_factory=list)


GENERATION_RULES: tuple[str, ...] = (
    "素材表の各部品に、短い名前を 1 つずつ付けてください。",
    f"名前は日本語の名詞句で、{schema.NAME_MAX_CHARS} 字以内にしてください。",
    "その部品が何を定める・作る・まとめるかを言ってください。",
    "記号だけの名前にしないでください。数字を入れるときは素材にある数字だけにしてください。",
    "同じ名前を 2 つの部品に付けないでください。",
    "素材に無い量・主張・結論を足さないでください。素材の言い換えだけにしてください。",
    "名前を付けられない部品は出力から省いてください。",
    "出力は {\"names\": [{\"handle\": \"P1\", \"name\": \"…\"}]} の形にしてください。handle は素材表の持ち手をそのまま使ってください。",
)

_LANGUAGE_NAMES = (("ja", "日本語"), ("en", "English"))


def build_generation_prompt(material: Mapping[str, Any]) -> str:
    language = str(material.get("language") or "ja")
    rules = list(GENERATION_RULES)
    if language == "en":
        rules[1] = f"The name is a short noun phrase of at most {schema.NAME_MAX_CHARS} characters."
    payload = {"context": material.get("context") or {}, "parts": material.get("table") or []}
    return (
        "あなたは、論文の理論の構成図に載せる部品の短い名前を考える補助です。\n"
        "規則:\n" + "\n".join(f"- {r}" for r in rules) + "\n\n"
        "# 素材（論文の解析結果）\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n```json\n"
        + json.dumps(payload, ensure_ascii=False, indent=1)
        + "\n```"
    )


def build_repair_prompt(dropped: Iterable[Mapping[str, Any]]) -> str:
    lines = [
        f"- {d.get('handle') or '（持ち手なし）'}「{d.get('name') or ''}」: {d.get('reason') or ''}"
        for d in dropped
    ]
    body = "\n".join(lines) or "- （理由は記録されていません）"
    return (
        "前回の名前は、すべて機械検査で落ちました。落ちた理由:\n" + body + "\n\n"
        "規則を守って、同じ JSON の形で名前を付け直してください。"
    )
