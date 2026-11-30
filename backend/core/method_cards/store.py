"""手法のカード — 読み出し（SELECT のみ・§20.2）。

設計: ``docs/features/method_cards_design.md`` §10（保存）/ §20.2。

- カードの置き場は共通ライブラリ（``library_entries``・``entry_type='method'``・``domain_key='unassigned'``）。
  同梱カードは ``candidate_key`` = ``seed_key``（``mc|family|…`` / ``mc|kind|…``）で引く。
- ``load_cards`` は ``status='active'`` の行を**候補を含めて**読む（教員向け。同梱カードは候補で入る — §20.1）。
  学習者向けの読み口（凍結版だけ）は Phase 4。
- ``load_step_material`` は §6.4（この論文での使われ方）の材料を live 行から読む
  （``knowledge_derivation_steps`` / ``knowledge_evidence`` に live ビューは無いので ``superseded_at IS NULL``
  を問い合わせに書く。式は ``knowledge_equations_live``）。
- セッションは呼び出し側が管理する。**DELETE / UPDATE / INSERT を書かない**（MC9）。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text as sa_text

from core.method_cards import vocab

logger = logging.getLogger(__name__)

_CARD_SQL = """
    SELECT id::text AS id, name, summary, body, review_status, status,
           latest_version_no, candidate_key, updated_at
      FROM library_entries
     WHERE candidate_key LIKE :prefix
       AND status = 'active'
"""

_STEP_SQL = """
    SELECT id::text AS id, agent_derivation_id, agent_step_id, operation,
           input_equation_ids, output_equation_ids, source_evidence_ids
      FROM knowledge_derivation_steps
     WHERE document_id = CAST(:document_id AS uuid)
       AND agent_derivation_id = :derivation_id
       AND agent_step_id IN (:agent_step_id, :step_id)
       AND superseded_at IS NULL
     ORDER BY (agent_step_id = :agent_step_id) DESC
     LIMIT 1
"""

_EQUATIONS_SQL = """
    SELECT agent_equation_id, label, latex, plain_text, defined_symbols, agent_payload
      FROM knowledge_equations_live
     WHERE document_id = CAST(:document_id AS uuid)
       AND agent_equation_id = ANY(:ids)
"""

_EVIDENCE_SQL = """
    SELECT agent_evidence_id, evidence_text
      FROM knowledge_evidence
     WHERE document_id = CAST(:document_id AS uuid)
       AND agent_evidence_id = ANY(:ids)
       AND superseded_at IS NULL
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


def card_row(raw: Any) -> dict | None:
    """``library_entries`` の 1 行 → カードの行（``card_key`` は ``candidate_key`` から）。形が違えば ``None``。"""
    data = dict(raw)
    card_key = vocab.card_key_for_seed_key(data.get("candidate_key"))
    if not card_key:
        return None
    body = _as_dict(data.get("body"))
    method_card = body.get("method_card") if isinstance(body.get("method_card"), dict) else {}
    return {
        "card_key": card_key,
        "entry_id": str(data.get("id") or ""),
        "name": str(data.get("name") or ""),
        "summary": str(data.get("summary") or ""),
        "review_status": str(data.get("review_status") or ""),
        "latest_version_no": int(data.get("latest_version_no") or 0),
        "method_card": method_card,
    }


def load_cards(session: Any) -> dict[str, dict]:
    """``{card_key: row}``（active の行・候補を含む）。"""
    rows = session.execute(
        sa_text(_CARD_SQL), {"prefix": vocab.SEED_KEY_PREFIX + "%"}
    ).mappings().fetchall()
    cards: dict[str, dict] = {}
    for raw in rows:
        row = card_row(raw)
        if row is not None:
            cards[row["card_key"]] = row
    return cards


def parse_step_ref(step: Any) -> tuple[str, str] | None:
    """``{derivation_id}:{step_id}`` → ``(derivation_id, step_id)``。step_id 側にコロンは入らない前提で右から割る。"""
    text = str(step or "").strip()
    derivation_id, sep, step_id = text.rpartition(":")
    if not sep or not derivation_id or not step_id:
        return None
    return derivation_id, step_id


def load_step_material(session: Any, document_id: str, derivation_id: str, step_id: str) -> dict | None:
    """§6.4 の材料。手順が無ければ ``None``。

    戻り値: ``{step: {operation, input_equation_ids, output_equation_ids, source_evidence_ids},
    equations: {agent_id: record}, evidence: {agent_id: text}}``。
    """
    # ``agent_step_id`` は文書内一意な合成 ID（``{derivation_id}:{step_id}``・正本は
    # ``knowledge_objects.stable_key.derivation_step_agent_id``）。合成前の裸の step_id の行（旧 run）も引けるようにする。
    from core.knowledge_objects.stable_key import derivation_step_agent_id

    raw = session.execute(
        sa_text(_STEP_SQL),
        {
            "document_id": document_id,
            "derivation_id": derivation_id,
            "agent_step_id": derivation_step_agent_id(derivation_id, step_id),
            "step_id": step_id,
        },
    ).mappings().fetchone()
    if raw is None:
        return None
    step = {
        "operation": str(raw.get("operation") or ""),
        "input_equation_ids": [str(x) for x in _as_list(raw.get("input_equation_ids")) if x],
        "output_equation_ids": [str(x) for x in _as_list(raw.get("output_equation_ids")) if x],
        "source_evidence_ids": [str(x) for x in _as_list(raw.get("source_evidence_ids")) if x],
    }
    equation_ids = sorted(set(step["input_equation_ids"]) | set(step["output_equation_ids"]))
    equations: dict[str, dict] = {}
    if equation_ids:
        for row in session.execute(
            sa_text(_EQUATIONS_SQL), {"document_id": document_id, "ids": equation_ids}
        ).mappings().fetchall():
            record = _as_dict(row.get("agent_payload"))
            if not record:
                record = {
                    "label": row.get("label") or "",
                    "source_extraction": {"latex": row.get("latex") or "", "plain_text": row.get("plain_text") or ""},
                    "defined_symbols": _as_list(row.get("defined_symbols")),
                }
            record.setdefault("label", row.get("label") or "")
            record["_latex"] = str(row.get("latex") or "")
            equations[str(row.get("agent_equation_id") or "")] = record
    evidence: dict[str, str] = {}
    evidence_ids = step["source_evidence_ids"]
    if evidence_ids:
        for row in session.execute(
            sa_text(_EVIDENCE_SQL), {"document_id": document_id, "ids": evidence_ids}
        ).mappings().fetchall():
            evidence[str(row.get("agent_evidence_id") or "")] = str(row.get("evidence_text") or "")
    return {"step": step, "equations": equations, "evidence": evidence}


__all__ = ["card_row", "load_cards", "load_step_material", "parse_step_ref"]
