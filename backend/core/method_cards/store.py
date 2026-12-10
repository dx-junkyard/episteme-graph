"""手法のカード — 読み出し（SELECT のみ・§20.2）。

設計: ``docs/features/method_cards_design.md`` §10（保存）/ §20.2。

- カードの置き場は共通ライブラリ（``library_entries``・``entry_type='method'``・``domain_key='unassigned'``）。
  同梱カードは ``candidate_key`` = ``seed_key``（``mc|family|…`` / ``mc|kind|…``）で引く。
- ``load_cards`` は ``status='active'`` の行を**候補を含めて**読む（教員向け。同梱カードは候補で入る — §20.1）。
  見送られた行（``review_status='dismissed'``）は読まない。名前のある手法（``mc|named|…`` — §22.1）も同じ口で返す。
  学習者向けの読み口（凍結版だけ）は ``load_frozen_cards``（Phase 4 — MC-O1: 学習者に届くのは凍結版の content だけ）。
- ``load_requires`` は「先に知っておくこと」（関係の語 ``requires``・確定済みの 1 段だけ — §9.2）。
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

from core.method_cards.bundled_defaults import with_bundled_defaults

logger = logging.getLogger(__name__)

_CARD_SQL = """
    SELECT id::text AS id, name, aliases, summary, body, review_status, status,
           latest_version_no, candidate_key, updated_at, revision, created_by, updated_by
      FROM library_entries
     WHERE candidate_key LIKE :prefix
       AND status = 'active'
       AND review_status <> 'dismissed'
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
    # Phase 1 より前に取り込まれた同梱カードは concession / serves の欄を持たない（読み時に同梱から補う）。
    # 人が編集していない・凍結版の無い同梱の候補は、絵（下絵・絵の部品）も同梱にそろえる（§24 SK6）。
    method_card = with_bundled_defaults(data.get("candidate_key"), method_card, entry=data)
    return {
        "card_key": card_key,
        "entry_id": str(data.get("id") or ""),
        "name": str(data.get("name") or ""),
        "aliases": [str(a) for a in _as_list(data.get("aliases")) if str(a or "").strip()],
        "summary": str(data.get("summary") or ""),
        "review_status": str(data.get("review_status") or ""),
        "latest_version_no": int(data.get("latest_version_no") or 0),
        "method_card": method_card,
    }


def load_cards(session: Any) -> dict[str, dict]:
    """``{card_key: row}``（active の行・候補を含む・見送りを除く。族・型・名前のある手法）。"""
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


# ---------------------------------------------------------------------------
# Phase 4（学習者側）— 凍結版のカードと前提（SELECT のみ）
# ---------------------------------------------------------------------------

#: 学習者向け: 最新の**凍結版**の content（MC-O1 / KR2）。下書きの行は読まない。
#: ``status='active'``・凍結版がある・見送りでない行だけ。名前・欄はすべて凍結時点の content から取る。
_FROZEN_CARD_SQL = """
    SELECT e.id::text AS id, e.candidate_key, e.latest_version_no, v.content
      FROM library_entries e
      JOIN library_entry_versions v
        ON v.entry_id = e.id AND v.version_no = e.latest_version_no
     WHERE e.candidate_key LIKE :prefix
       AND e.status = 'active'
       AND e.review_status <> 'dismissed'
       AND e.latest_version_no > 0
"""

#: 前提（``requires``・確定済み・1 段だけ）。先のエントリは active・確定済みに限る。
#: ``frozen_name`` は先のエントリの最新凍結版の名前（無ければ NULL — 学習者には凍結版の名前しか出さない）。
_REQUIRES_SQL = """
    SELECT o.id::text AS object_id, o.name AS draft_name, o.candidate_key,
           o.latest_version_no, v.content->>'name' AS frozen_name
      FROM library_entry_relations r
      JOIN library_entries o ON o.id = r.object_entry_id
      LEFT JOIN library_entry_versions v
        ON v.entry_id = o.id AND v.version_no = o.latest_version_no
     WHERE r.subject_entry_id = CAST(:entry_id AS uuid)
       AND r.kind = 'requires'
       AND r.status = 'confirmed'
       AND o.status = 'active'
       AND o.review_status = 'confirmed'
     ORDER BY r.created_at, r.id
"""


def frozen_card_row(raw: Any) -> dict | None:
    """凍結版の 1 行 → カードの行（``card_row`` と同じ形 + ``version_no``）。形が違えば ``None``。

    名前・別名・本文はすべて凍結版の content から取る（下書きを学習者に出さない = MC-O1）。
    ``review_status`` は凍結版の content の値（凍結は確定済みの行だけに許される — KR2）。
    """
    data = dict(raw)
    card_key = vocab.card_key_for_seed_key(data.get("candidate_key"))
    if not card_key:
        return None
    content = _as_dict(data.get("content"))
    body = _as_dict(content.get("body"))
    method_card = body.get("method_card") if isinstance(body.get("method_card"), dict) else {}
    if not method_card:
        return None
    method_card = with_bundled_defaults(data.get("candidate_key"), method_card)
    version_no = int(data.get("latest_version_no") or 0)
    return {
        "card_key": card_key,
        "entry_id": str(data.get("id") or ""),
        "name": str(content.get("name") or ""),
        "aliases": [str(a) for a in _as_list(content.get("aliases")) if str(a or "").strip()],
        "summary": str(content.get("summary") or ""),
        "review_status": str(content.get("review_status") or "confirmed"),
        "latest_version_no": version_no,
        "version_no": version_no,
        "method_card": method_card,
    }


def load_frozen_cards(session: Any) -> dict[str, dict]:
    """``{card_key: row}``（凍結版を持つカードだけ・学習者向け）。凍結版の無いカードは入らない。"""
    rows = session.execute(
        sa_text(_FROZEN_CARD_SQL), {"prefix": vocab.SEED_KEY_PREFIX + "%"}
    ).mappings().fetchall()
    cards: dict[str, dict] = {}
    for raw in rows:
        row = frozen_card_row(raw)
        if row is not None:
            cards[row["card_key"]] = row
    return cards


def load_requires(session: Any, entry_id: Any) -> list[dict]:
    """カードのエントリの「先に知っておくこと」（確定済みの ``requires`` の 1 段だけ・作成順）。

    戻り値: ``[{object_entry_id, card_key, draft_name, frozen_name}]``（``card_key`` は先がカードのときだけ）。
    連鎖を自動でたどらない（§9.2）。``entry_id`` が UUID でなければ SQL を出さない。
    """
    import uuid as _uuid

    try:
        eid = str(_uuid.UUID(str(entry_id or "").strip()))
    except (ValueError, AttributeError, TypeError):
        return []
    rows = session.execute(sa_text(_REQUIRES_SQL), {"entry_id": eid}).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        out.append({
            "object_entry_id": str(raw.get("object_id") or ""),
            "card_key": vocab.card_key_for_seed_key(raw.get("candidate_key")) or "",
            "draft_name": str(raw.get("draft_name") or ""),
            "frozen_name": str(raw.get("frozen_name") or "") if int(raw.get("latest_version_no") or 0) > 0 else "",
        })
    return out


__all__ = [
    "card_row",
    "frozen_card_row",
    "load_cards",
    "load_frozen_cards",
    "load_requires",
    "load_step_material",
    "parse_step_ref",
]
