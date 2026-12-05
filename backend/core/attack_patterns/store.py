"""攻略の型のライブラリ — カードの読み出し（SELECT のみ・§5.1 / Phase 1）。

設計: ``docs/features/attack_pattern_library_design.md`` §5.1（置き場）/ §15（Phase 1）。

- カードの置き場は共通ライブラリ（``library_entries``・``entry_type='strategy'``）。カードのキーは本文の
  ``body.attack_card.key``（``strategy:{slug}``）を正とし、無ければ ``candidate_key``（``ak|{slug}``）から作る
  （教員がライブラリの画面から足したカードは ``candidate_key`` を持たないことがある）。
- ``load_cards`` は ``status='active'`` の行を**候補を含めて**読む（教員向け。同梱カードは候補で入る）。
  見送り（``review_status='dismissed'``）は読まない。本文が検査を通らない行は読まずに飛ばす（fail-soft・AK11）。
- ``load_reverse_material`` は §6 の逆引きの材料（その教材の live の式の手順・型の読み取り・名前のある手法の結び付け）を
  手法のカードの読み口（``core.method_cards.readings`` / ``named_links``）から読む。
- セッションは呼び出し側が管理する。**DELETE / UPDATE / INSERT を書かない**（AK8）。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text as sa_text

from core.attack_patterns import schema, vocab

logger = logging.getLogger(__name__)

_CARD_SQL = """
    SELECT id::text AS id, name, summary, body, review_status, status,
           latest_version_no, candidate_key, updated_at
      FROM library_entries
     WHERE entry_type = :entry_type
       AND status = 'active'
       AND review_status <> 'dismissed'
"""


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def card_row(raw: Any) -> dict | None:
    """``library_entries`` の 1 行 → カードの行。キーが取れない・本文が検査を通らなければ ``None``。"""
    data = dict(raw)
    body = _as_dict(data.get("body"))
    attack_card = body.get("attack_card") if isinstance(body.get("attack_card"), dict) else None
    if attack_card is None:
        return None
    card_key = str(attack_card.get("key") or "").strip()
    if not vocab.is_strategy_key(card_key):
        card_key = vocab.card_key_for_seed_key(data.get("candidate_key"))
        if not card_key:
            return None
        attack_card = {**attack_card, "key": card_key}
    try:
        normalized = schema.validate_attack_card_body(attack_card)
    except ValueError:
        logger.warning("attack_patterns: card body failed validation: %s", card_key)
        return None
    return {
        "card_key": card_key,
        "entry_id": str(data.get("id") or ""),
        "name": str(data.get("name") or ""),
        "summary": str(data.get("summary") or ""),
        "review_status": str(data.get("review_status") or ""),
        "latest_version_no": int(data.get("latest_version_no") or 0),
        "attack_card": normalized,
    }


def load_cards(session: Any) -> dict[str, dict]:
    """``{card_key: row}``（active・候補を含む・見送りを除く）。"""
    rows = session.execute(sa_text(_CARD_SQL), {"entry_type": vocab.ENTRY_TYPE}).mappings().fetchall()
    cards: dict[str, dict] = {}
    for raw in rows:
        row = card_row(raw)
        if row is not None and row["card_key"] not in cards:
            cards[row["card_key"]] = row
    return cards


def load_reverse_material(session: Any, document_id: Any) -> dict:
    """§6 の逆引きの材料。``{steps: [...], readings: {ref: reading}, links: {ref: link}}``。

    手順は「入力と出力の式を両方持つ live の式の手順」（手法の型の読み取りと同じ母集合）。
    """
    from core.method_cards import named_links, readings

    steps = []
    for row in readings.load_live_steps(session, document_id):
        inputs = row.get("input_equation_ids")
        outputs = row.get("output_equation_ids")
        if isinstance(inputs, str):
            inputs = _as_list(inputs)
        if isinstance(outputs, str):
            outputs = _as_list(outputs)
        if not inputs or not outputs:
            continue
        steps.append({
            "agent_derivation_id": str(row.get("agent_derivation_id") or ""),
            "agent_step_id": str(row.get("agent_step_id") or ""),
            "operation": str(row.get("operation") or ""),
        })
    return {
        "steps": steps,
        "readings": readings.load_step_readings(session, document_id),
        "links": named_links.load_step_links(session, document_id),
    }


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


__all__ = ["card_row", "load_cards", "load_reverse_material"]
