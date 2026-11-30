"""手法のカード — 型の読み取りのプロンプトと構造化出力の形（§4.3 / §21.3）。

設計: ``docs/features/method_cards_design.md`` §21.3。

- 材料（論文由来 = untrusted）は ``json.dumps`` の区画に隔離し、``UNTRUSTED_SOURCE_NOTICE`` を添える（TB2）。
- 族と型の一覧は ``vocab`` と ``core.theory_modules.schema`` から組む（**分野の語を書かない** = MC1）。
- 出力は持ち手（``S1`` …）ごとに「族のキー」「その族の型のキー 1 つ、または ``unspecified``」と逐語の根拠。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, Field

from core.method_cards import schema, vocab
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE


class KindReadingWire(BaseModel):
    handle: str = Field(default="", description="材料表の持ち手（S1 など）")
    family: str = Field(default="", description="族のキー（一覧のキーをそのまま）")
    kind: str = Field(default="", description="その族の型のキー、または unspecified")
    evidence_quote: str = Field(default="", description="判断の根拠にした材料の文の逐語の抜き出し")


class KindReadingsWire(BaseModel):
    readings: list[KindReadingWire] = Field(default_factory=list)


def family_catalog() -> list[dict]:
    """族と型の一覧（プロンプトに載せる閉じた語彙。``other`` は載せない）。"""
    from core.theory_modules.schema import ICON_FAMILIES, icon_family_label

    out: list[dict] = []
    for family, _verb in ICON_FAMILIES:
        out.append({
            "family": family,
            "label": icon_family_label(family),
            "kinds": [{"kind": row[0], "label": row[2]} for row in vocab.kinds_of_family(family)],
        })
    return out


READING_RULES: tuple[str, ...] = (
    "材料表の各手順について、その手順が実際に行っている操作の「族」を一覧から 1 つ選んでください。",
    "解析が付けた族（analysis_family）は機械的に付けたもので、中身と合っていないことがあります。"
    "材料（解析による要約・前提の文・式・原文の根拠）を読んで、中身に合う族を選んでください。",
    "選んだ族に型の一覧があるときは、その族の型を 1 つ選んでください。どの型にも当たらないとき、"
    "または材料から決められないときは kind に unspecified と書いてください。無理に当てはめないでください。",
    "型は選んだ族の一覧の中からだけ選んでください。別の族の型を選ばないでください。",
    "evidence_quote には、判断の根拠にした材料の文を、その手順の材料から一字一句そのまま抜き出してください。"
    "言い換え・要約・翻訳をしないでください。",
    "材料に無い事実を足さないでください。判断できない手順は出力から省いてください。",
    "出力は {\"readings\": [{\"handle\": \"S1\", \"family\": \"…\", \"kind\": \"…\", \"evidence_quote\": \"…\"}]} の形に"
    "してください。handle は材料表の持ち手、family と kind は一覧のキーをそのまま使ってください。",
)


def build_reading_prompt(items: Sequence[Mapping[str, Any]]) -> str:
    """1 束（最大 ``KIND_BUNDLE_SIZE`` 手順）の読み取りのプロンプト。"""
    vocabulary = {"families": family_catalog(), "unspecified": schema.KIND_UNSPECIFIED}
    return (
        "あなたは、論文の式の導出の手順が、どの種類の手法にあたるかを読み取る補助です。\n"
        "規則:\n" + "\n".join(f"- {r}" for r in READING_RULES) + "\n\n"
        "# 族と型の一覧（閉じた語彙）\n```json\n"
        + json.dumps(vocabulary, ensure_ascii=False, indent=1)
        + "\n```\n\n"
        "# 材料（論文の解析結果。summary_by_analysis は解析による要約で、原文ではありません）\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n```json\n"
        + json.dumps({"steps": list(items)}, ensure_ascii=False, indent=1)
        + "\n```"
    )


__all__ = ["KindReadingWire", "KindReadingsWire", "READING_RULES", "build_reading_prompt", "family_catalog"]
