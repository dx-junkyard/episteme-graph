"""手法のカード — 名前のある手法の原案のプロンプトと構造化出力の形（§22.4）。

設計: ``docs/features/method_cards_design.md`` §22.4。

- 材料（論文由来 = untrusted）は ``json.dumps`` の区画に隔離し、``UNTRUSTED_SOURCE_NOTICE`` を添える（TB2）。
- その族の名前のある手法の一覧（キー・名前・別名）を渡し、既存を選べる形にする（重複カードを作らない）。
- 型の一覧は ``vocab`` から組む（**分野の語を規則に書かない** = MC1。名前のある手法の名前そのものは分野の語でよい）。
- 出力は ``decision`` = ``existing`` / ``new`` / ``none`` と逐語の根拠。``new`` はカードの欄（§6.1）・用語・前提。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, Field

from core.method_cards import schema, vocab
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE

DECISION_EXISTING = "existing"
DECISION_NEW = "new"
DECISION_NONE = "none"
DECISIONS: tuple[str, ...] = (DECISION_EXISTING, DECISION_NEW, DECISION_NONE)


class GlossaryWire(BaseModel):
    term: str = ""
    gloss: str = ""


class NewNamedCardWire(BaseModel):
    name: str = Field(default="", description="手法の名前（日本語で 30 字以内）")
    aliases: list[str] = Field(default_factory=list, description="別名（英語名など・5 つまで）")
    kind: str = Field(default="", description="親の型のキー。その族の型に当たらなければ空")
    one_line: str = ""
    contrast_line: str = ""
    keeps: str = ""
    loses: str = ""
    use_when: str = ""
    breaks_when: str = ""
    glossary: list[GlossaryWire] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)


class NameDraftWire(BaseModel):
    decision: str = Field(default="", description="existing / new / none")
    existing_key: str = Field(default="", description="decision=existing のとき、一覧のキーをそのまま")
    evidence_quote: str = Field(default="", description="判断の根拠にした材料の文の逐語の抜き出し")
    new: NewNamedCardWire | None = None


DRAFT_RULES: tuple[str, ...] = (
    "材料の手順が、名前の付いた既知の手法（教科書や論文で名前で呼ばれる手法）にあたるかを判断してください。",
    "一覧（named_methods）に当たる手法があれば decision に existing と書き、existing_key に一覧のキーをそのまま書いてください。"
    "名前や別名が違う言い方でも、同じ手法なら一覧のものを選んでください。新しく作らないでください。",
    "一覧に無い名前の付いた手法にあたるときだけ decision に new と書き、new にカードの原案を書いてください。",
    "名前の付いた手法にあたらない、または材料から決められないときは decision に none と書いてください。無理に当てはめないでください。",
    "new の kind には、親になる型のキーを型の一覧（kinds）から 1 つ選んでください。当たる型が無ければ空にしてください。"
    "別の族の型を選ばないでください。",
    "new のカードの欄は日本語で、one_line・contrast_line・keeps・loses は 70 字以内、use_when・breaks_when は 110 字以内に"
    "してください。数式は $…$ で囲んでください。材料の論文に固有の数値や記号の名前を一般の説明に書かないでください。",
    "evidence_quote には、判断の根拠にした材料の文を、材料から一字一句そのまま抜き出してください。言い換え・要約・翻訳を"
    "しないでください。",
    "材料に無い事実を足さないでください。",
)


def build_draft_prompt(item: Mapping[str, Any], catalog: Sequence[Mapping[str, Any]]) -> str:
    """手順 1 つの原案のプロンプト。"""
    family = str(item.get("family") or "")
    kinds = [{"kind": row[0], "label": row[2]} for row in vocab.kinds_of_family(family)]
    vocabulary = {
        "family": family,
        "family_label": str(item.get("family_label") or ""),
        "kinds": kinds,
        "named_methods": list(catalog),
        "decisions": list(DECISIONS),
    }
    return (
        "あなたは、論文の式の導出の手順が、名前の付いたどの手法にあたるかを読み取り、必要ならその手法の説明カードの"
        "原案を書く補助です。\n"
        "規則:\n" + "\n".join(f"- {r}" for r in DRAFT_RULES) + "\n\n"
        "# 型と名前のある手法の一覧（この手順の族のもの）\n```json\n"
        + json.dumps(vocabulary, ensure_ascii=False, indent=1)
        + "\n```\n\n"
        "# 材料（論文の解析結果。summary_by_analysis は解析による要約で、原文ではありません）\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n```json\n"
        + json.dumps({"step": dict(item)}, ensure_ascii=False, indent=1)
        + "\n```\n\n"
        "出力は {\"decision\": \"…\", \"existing_key\": \"…\", \"evidence_quote\": \"…\", \"new\": {…} または null} の形にしてください。"
        f"名前は {schema.NAME_MAX[vocab.LEVEL_NAMED]} 字以内です。"
    )


__all__ = [
    "DECISIONS",
    "DECISION_EXISTING",
    "DECISION_NEW",
    "DECISION_NONE",
    "DRAFT_RULES",
    "NameDraftWire",
    "NewNamedCardWire",
    "build_draft_prompt",
]
