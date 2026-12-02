"""攻略の型のライブラリ — 攻略の読み取りのプロンプトと構造化出力の形（§7.4）。

設計: ``docs/features/attack_pattern_library_design.md`` §7.3 / §7.4。

- 材料（論文由来 = untrusted）は ``json.dumps`` の区画に隔離し、``UNTRUSTED_SOURCE_NOTICE`` を添える（TB2）。
- 妨げの型・手放すものの型の一覧は ``vocab`` から組む（**分野の語を書かない** = AK1）。
- **AI は文を書かない**（AK2）。出力は持ち手（``P…`` / ``L…`` / ``S…`` / ``K…``）と語彙のキーだけ。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from pydantic import BaseModel, Field

from core.attack_patterns import vocab
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE


class AttackReadingWire(BaseModel):
    obstacle_kind: str = Field(default="", description="妨げの型のキー（一覧のキーをそのまま）")
    obstacle: list[str] = Field(default_factory=list, description="妨げを述べた主張の持ち手（P…・0〜2 個）")
    strategy: str = Field(default="", description="攻略の型の持ち手（K…）。当たるものが無ければ空")
    steps: list[str] = Field(default_factory=list, description="使った式の手順の持ち手（S…）")
    concessions: list[str] = Field(default_factory=list, description="手放したものを述べた主張の持ち手（L…・0〜3 個）")
    concession_kind: str = Field(default="", description="手放すものの型のキー。攻略の型のカードと同じなら空でよい")


class AttackReadingsWire(BaseModel):
    readings: list[AttackReadingWire] = Field(default_factory=list)


def vocabulary() -> dict:
    """閉じた語彙（プロンプトに載せる）。"""
    return {
        "obstacle_kinds": [{"key": k, "name": n, "tell": t} for k, n, t in vocab.OBSTACLE_KINDS],
        "concession_kinds": [{"key": k, "name": n, "meaning": m} for k, n, m in vocab.CONCESSION_KINDS],
    }


READING_RULES: tuple[str, ...] = (
    "この論文が、何に阻まれて、どの攻め方で先へ進み、何を手放したかを、材料の中から選んで組にしてください。"
    "1 つの組が 1 件の読み取りです。論文の主な攻め方を数件（多くても 8 件）挙げてください。",
    "obstacle_kind は妨げの型の一覧から 1 つ選んでください。どれにも当たらないときは other にしてください。"
    "無理に当てはめないでください。",
    "obstacle には、その妨げを述べた主張の持ち手（P で始まるもの）を 0〜2 個選んでください。"
    "論文が妨げを文で述べていないときは空にしてください。",
    "strategy には、攻略の型の一覧の持ち手（K で始まるもの）を 1 つ選んでください。当たるものが無ければ空にしてください。"
    "攻略の型の「主に効く妨げ」と obstacle_kind が食い違っていてもかまいません。",
    "steps には、その攻め方で使った式の手順の持ち手（S で始まるもの）を選んでください。無ければ空にしてください。",
    "concessions には、その攻め方で手放したものを述べた主張の持ち手（L で始まるもの）を 0〜3 個選んでください。",
    "concession_kind は、この論文で手放したものの型を一覧から選んでください。攻略の型のカードと同じなら空でかまいません。",
    "obstacle・steps・concessions のどれにも持ち手が無い組は出さないでください（根拠の無い読み取りになります）。",
    "持ち手は材料にあるものだけを使ってください。文を書かない・言い換えない・要約しないでください。",
    "攻め方に良し悪しを付けないでください。",
    "出力は {\"readings\": [{\"obstacle_kind\": \"…\", \"obstacle\": [\"P1\"], \"strategy\": \"K1\", "
    "\"steps\": [\"S1\"], \"concessions\": [\"L1\"], \"concession_kind\": \"\"}]} の形にしてください。",
)


def build_reading_prompt(items: Mapping[str, Any]) -> str:
    """1 操作分のプロンプト（材料表全体）。"""
    return (
        "あなたは、論文が何に阻まれ、どの攻め方で進み、何を手放したかを、材料の中から選んで組にする補助です。\n"
        "規則:\n" + "\n".join(f"- {r}" for r in READING_RULES) + "\n\n"
        "# 妨げの型と手放すものの型の一覧（閉じた語彙）\n```json\n"
        + json.dumps(vocabulary(), ensure_ascii=False, indent=1)
        + "\n```\n\n"
        "# 攻略の型の一覧（持ち手 K…）\n```json\n"
        + json.dumps({"strategies": list(items.get("strategies") or [])}, ensure_ascii=False, indent=1)
        + "\n```\n\n"
        "# 材料（論文の解析結果。summary_by_analysis は解析による要約で、原文ではありません）\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n```json\n"
        + json.dumps(
            {
                "obstacle_claims": list(items.get("obstacle_claims") or []),
                "concession_claims": list(items.get("concession_claims") or []),
                "steps": list(items.get("steps") or []),
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n```"
    )


REPAIR_NOTE = (
    "前回の出力は形が違うか、どの組も材料の持ち手で根拠を示せていませんでした。規則と出力の形に従って、"
    "もう一度だけ出力してください。"
)


def build_repair_prompt(items: Mapping[str, Any], reasons: list[str]) -> str:
    detail = "\n".join(f"- {r}" for r in reasons[:10] if r)
    return build_reading_prompt(items) + "\n\n# 修正の指示\n" + REPAIR_NOTE + ("\n" + detail if detail else "")


__all__ = [
    "AttackReadingWire",
    "AttackReadingsWire",
    "READING_RULES",
    "REPAIR_NOTE",
    "build_reading_prompt",
    "build_repair_prompt",
    "vocabulary",
]
