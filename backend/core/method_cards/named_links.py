"""手法のカード — 式の手順と「名前のある手法」の結び付けの読み出し（SELECT のみ・§22.2 / §22.3）。

設計: ``docs/features/method_cards_design.md`` §22。結び付けの置き場は既存の同一性リンク
（``element_identity_links``・``instance_element_type='derivation_step'``・migration 106）。

- 読むのは **live の手順に結べる行だけ**（``knowledge_derivation_steps.superseded_at IS NULL``）。結べない行は
  表示にも判断にも出さない（消さない・付け替えない = MC9 / KO3）。
- 先のエントリは ``status='active'`` かつ見送られていない（``review_status <> 'dismissed'``）名前のある手法
  （``candidate_key LIKE 'mc|named|%'``）だけ。
- リンクの状態は ``candidate`` / ``confirmed`` だけを「生きている」とする（却下・取り消しは読まない）。
- 書き込みは既存の ``core.deliberation.identity_links``（``create_candidate`` / ``decide``）が持つ。ここには
  書き込みの SQL を書かない（MC9）。

セッションは呼び出し側が管理する。FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.method_cards import vocab

logger = logging.getLogger(__name__)

#: 生きている結び付けの状態（判断の前後）。
LIVE_LINK_STATUSES: tuple[str, ...] = ("candidate", "confirmed")

_NAMED_PREFIX = vocab.SEED_KEY_PREFIX + vocab.LEVEL_NAMED + "|"

_LINK_COLUMNS = (
    "l.id::text AS link_id, l.status AS link_status, l.mapping_justification, l.evidence, "
    "l.instance_element_id AS step_id, l.created_at AS link_created_at, "
    "s.agent_derivation_id, s.agent_step_id, "
    "e.id::text AS entry_id, e.candidate_key, e.name, e.body, e.review_status AS entry_review_status"
)

_LINK_FROM = (
    "FROM element_identity_links l "
    "JOIN knowledge_derivation_steps s ON s.id::text = l.instance_element_id "
    "JOIN library_entries e ON e.id = l.shared_part_id "
    "WHERE l.instance_element_type = 'derivation_step' "
    "AND l.status IN ('candidate', 'confirmed') "
    "AND s.superseded_at IS NULL "
    "AND e.status = 'active' AND e.review_status <> 'dismissed' "
    "AND e.candidate_key LIKE :named_prefix "
)


def _uuid(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return str(uuid.UUID(text))
    except (ValueError, AttributeError, TypeError):
        return None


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


def link_row(raw: Mapping[str, Any]) -> dict | None:
    """問い合わせの 1 行 → 結び付けの dict（カードのキーが取れなければ ``None``）。

    ``{id, status, mapping_justification, quote, step_id, entry_id, card_key, name, family, parent,
    origin, entry_review_status}``。確信度は載せない（MC7）。
    """
    card_key = vocab.card_key_for_seed_key(raw.get("candidate_key"))
    if not card_key or not card_key.startswith(vocab.CARD_KEY_NAMED_PREFIX):
        return None
    method_card = _as_dict(_as_dict(raw.get("body")).get("method_card"))
    quote = ""
    for item in _as_list(raw.get("evidence")):
        if isinstance(item, dict) and str(item.get("quote") or "").strip():
            quote = str(item.get("quote") or "").strip()
            break
    return {
        "id": str(raw.get("link_id") or ""),
        "status": str(raw.get("link_status") or ""),
        "mapping_justification": str(raw.get("mapping_justification") or ""),
        "quote": quote,
        "step_id": str(raw.get("step_id") or ""),
        "entry_id": str(raw.get("entry_id") or ""),
        "card_key": card_key,
        "name": str(raw.get("name") or ""),
        "family": str(method_card.get("family") or ""),
        "parent": str(method_card.get("parent") or ""),
        "origin": str(method_card.get("origin") or ""),
        "entry_review_status": str(raw.get("entry_review_status") or ""),
    }


def collect_step_links(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict]:
    """問い合わせの行の列 → ``{手順の参照キー: 結び付け}``（純関数）。確定を優先し、同じ状態なら先の行。"""
    from core.method_cards.readings import step_ref_keys

    out: dict[str, dict] = {}
    for raw in rows or []:
        link = link_row(raw)
        if link is None:
            continue
        for key in step_ref_keys(raw.get("agent_derivation_id"), raw.get("agent_step_id")):
            current = out.get(key)
            if current is None or (current["status"] != "confirmed" and link["status"] == "confirmed"):
                out[key] = link
    return out


def load_step_links(session: Any, document_id: Any) -> dict[str, dict]:
    """``{手順の参照キー: 結び付け}``（live の手順 × 候補か確定のリンク × 名前のある手法）。"""
    did = _uuid(document_id)
    if did is None:
        return {}
    rows = session.execute(
        sa_text(
            f"SELECT {_LINK_COLUMNS} {_LINK_FROM}"
            "AND l.instance_document_id = CAST(:d AS uuid) "
            "ORDER BY (l.status = 'confirmed') DESC, l.created_at, l.id"
        ),
        {"d": did, "named_prefix": _NAMED_PREFIX + "%"},
    ).mappings().fetchall()
    return collect_step_links(rows)


def live_link_for_step(session: Any, step_id: Any) -> dict | None:
    """その手順（``knowledge_derivation_steps.id``）の生きている結び付け（無ければ ``None``）。

    手順 1 つに生きている結び付けは 1 つまで（§22.2）。名前のある手法に限らず、``derivation_step`` の
    候補・確定のリンクがあれば返す（新しく作らない判断に使う）。
    """
    sid = _uuid(step_id)
    if sid is None:
        return None
    raw = session.execute(
        sa_text(
            "SELECT l.id::text AS id, l.status, l.shared_part_id::text AS shared_part_id "
            "FROM element_identity_links l "
            "WHERE l.instance_element_type = 'derivation_step' AND l.instance_element_id = :s "
            "AND l.status IN ('candidate', 'confirmed') "
            "ORDER BY (l.status = 'confirmed') DESC, l.created_at LIMIT 1"
        ),
        {"s": sid},
    ).mappings().fetchone()
    return dict(raw) if raw else None


def appears_in(session: Any, entry_id: Any) -> list[str]:
    """確定の結び付けがある教材の ID の列（live の手順だけ・重複なし・作成順）。可視性は呼び出し側が絞る。"""
    eid = _uuid(entry_id)
    if eid is None:
        return []
    rows = session.execute(
        sa_text(
            "SELECT l.instance_document_id::text AS document_id, min(l.created_at) AS first_at "
            "FROM element_identity_links l "
            "JOIN knowledge_derivation_steps s ON s.id::text = l.instance_element_id "
            "WHERE l.instance_element_type = 'derivation_step' "
            "AND l.shared_part_id = CAST(:e AS uuid) AND l.status = 'confirmed' "
            "AND s.superseded_at IS NULL "
            "GROUP BY l.instance_document_id ORDER BY first_at"
        ),
        {"e": eid},
    ).mappings().fetchall()
    return [str(r.get("document_id") or "") for r in rows if r.get("document_id")]


def document_titles(session: Any, document_ids: Iterable[Any]) -> dict[str, str]:
    """``{document_id: 題名}``（内部 ID を画面に出さないための名前引き・SELECT のみ）。"""
    keys = sorted({d for d in (_uuid(x) for x in document_ids or []) if d})
    if not keys:
        return {}
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, COALESCE(NULLIF(title, ''), filename, '') AS title FROM documents "
            "WHERE id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": keys},
    ).mappings().fetchall()
    return {str(r.get("id") or ""): str(r.get("title") or "") for r in rows}


__all__ = [
    "LIVE_LINK_STATUSES",
    "document_titles",
    "appears_in",
    "collect_step_links",
    "link_row",
    "live_link_for_step",
    "load_step_links",
]
