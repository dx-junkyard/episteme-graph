"""知識の空間 — 読み取り（SELECT のみ・``docs/features/knowledge_space_design.md`` §5 / §9）。

- 論文に触れる関数は ``allowed_document_ids`` を**必須のキーワード引数**に持ち、SQL の内側で
  ``= ANY(...)`` に絞る。空集合なら SQL を出さない（KS3・fail-closed）。
- 既存の読み手を呼ぶ: カードの行の解釈は ``core.method_cards.store.card_row`` /
  ``core.attack_patterns.store.card_row``、地図は ``core.atlas_store``（凍結版の一覧と履歴）と
  ``core.atlas_correspondence.build_node_resolver``（現行版への読み替え）。
- 論文をまたぐ「候補を含む現れ方」の読み口は既存に無い（既存は 1 論文ずつか確定だけ）ので、
  ここで 1 表 1 文の SELECT を持つ（N+1 にしない）。
- セッションは呼び出し側が管理する。書き込みの SQL を書かない（KS1）。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Iterable

from sqlalchemy import text as sa_text

logger = logging.getLogger(__name__)

_LINK_STATUSES = ["candidate", "confirmed"]
_PLACEMENT_STATUSES = ["confirmed", "inferred"]


def _uuid_list(values: Iterable[Any] | None) -> list[str]:
    out: set[str] = set()
    for value in values or ():
        try:
            out.add(str(uuid.UUID(str(value).strip())))
        except (ValueError, AttributeError, TypeError):
            continue
    return sorted(out)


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


# ---------------------------------------------------------------------------
# ライブラリのエントリ（論文に触れない）
# ---------------------------------------------------------------------------

_ENTRY_SQL = """
    SELECT id::text AS id, entry_type, name, aliases, summary, body, review_status, status,
           latest_version_no, candidate_key, source_document_ids
      FROM library_entries
     WHERE status = 'active'
       AND review_status <> 'dismissed'
"""


def load_entries(session: Any) -> list[dict]:
    """active・見送りでないエントリ。手法・攻略の型のカードは既存の ``card_row`` で解釈して添える。"""
    from core.attack_patterns import store as attack_store
    from core.method_cards import store as method_store

    rows = session.execute(sa_text(_ENTRY_SQL)).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        data = dict(raw)
        method_row = method_store.card_row(data) if str(data.get("candidate_key") or "").startswith("mc|") else None
        attack_row = attack_store.card_row(data) if data.get("entry_type") == "strategy" else None
        out.append({
            "entry_id": str(data.get("id") or "").lower(),
            "entry_type": str(data.get("entry_type") or ""),
            "name": str(data.get("name") or ""),
            "aliases": [str(a) for a in _as_list(data.get("aliases")) if str(a or "").strip()],
            "summary": str(data.get("summary") or ""),
            "review_status": str(data.get("review_status") or ""),
            "source_document_ids": [str(d).lower() for d in _as_list(data.get("source_document_ids")) if d],
            "method_card": method_row,
            "attack_card": attack_row,
        })
    return out


# ---------------------------------------------------------------------------
# 論文に触れる読み取り（allowed_document_ids 必須）
# ---------------------------------------------------------------------------


def load_document_titles(session: Any, *, allowed_document_ids: Iterable[Any]) -> dict[str, str]:
    """``{document_id: 題}``（読める論文だけ）。"""
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return {}
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, COALESCE(NULLIF(title, ''), NULLIF(filename, ''), '') AS title "
            "FROM documents WHERE id = ANY(CAST(:docs AS uuid[]))"
        ),
        {"docs": docs},
    ).mappings().fetchall()
    return {str(r.get("id") or "").lower(): str(r.get("title") or "") for r in rows if r.get("id")}


def load_identity_appearances(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """同一性リンク（候補・確定）→ ``[{entry_id, document_id, sure, note}]``。"""
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT instance_document_id::text AS document_id, shared_part_id::text AS entry_id, "
            "status, local_expression FROM element_identity_links "
            "WHERE status = ANY(:statuses) AND instance_document_id = ANY(CAST(:docs AS uuid[])) "
            "ORDER BY created_at, id"
        ),
        {"statuses": _LINK_STATUSES, "docs": docs},
    ).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        expr = _as_dict(raw.get("local_expression"))
        note = expr.get("label") or expr.get("name") or expr.get("text") or ""
        out.append({
            "entry_id": str(raw.get("entry_id") or "").lower(),
            "document_id": str(raw.get("document_id") or "").lower(),
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": str(note or ""),
        })
    return out


def load_method_kind_appearances(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """手法の型の読み取り（候補・確定）→ ``[{card_key, document_id, sure, note}]``。

    行 → カードのキーは手法のカードの解決器（``reading_kind_key`` / ``reading_family``）を通す。
    """
    from core.method_cards import resolve as mc_resolve
    from core.method_cards import vocab as mc_vocab

    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT document_id::text AS document_id, family, kind_key, status, evidence_quote "
            "FROM method_step_kinds WHERE status = ANY(:statuses) "
            "AND document_id = ANY(CAST(:docs AS uuid[])) ORDER BY created_at, id"
        ),
        {"statuses": _LINK_STATUSES, "docs": docs},
    ).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        reading = {"family": raw.get("family"), "kind_key": raw.get("kind_key")}
        kind = mc_resolve.reading_kind_key(reading)
        family = mc_resolve.reading_family(reading)
        card_key = mc_vocab.card_key_for_kind(kind) if kind else (
            mc_vocab.card_key_for_family(family) if family else ""
        )
        if not card_key:
            continue
        out.append({
            "card_key": card_key,
            "document_id": str(raw.get("document_id") or "").lower(),
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": str(raw.get("evidence_quote") or ""),
        })
    return out


def load_attack_appearances(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """攻略の読み取り（候補・確定）→ ``[{entry_id, document_id, sure, note}]``。"""
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT document_id::text AS document_id, strategy_entry_id::text AS entry_id, status "
            "FROM paper_attack_readings WHERE status = ANY(:statuses) "
            "AND document_id = ANY(CAST(:docs AS uuid[])) ORDER BY created_at, id"
        ),
        {"statuses": _LINK_STATUSES, "docs": docs},
    ).mappings().fetchall()
    return [
        {
            "entry_id": str(r.get("entry_id") or "").lower(),
            "document_id": str(r.get("document_id") or "").lower(),
            "sure": str(r.get("status") or "") == "confirmed",
            "note": "",
        }
        for r in rows
        if r.get("entry_id")
    ]


def load_placements(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """論文の位置づけ（confirmed / inferred）→ ``[{domain_key, node_id, document_id, sure, note}]``。

    ``node_id`` は保存されたまま（現行版への読み替えは builder が地図の解決器で行う）。
    """
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT document_id::text AS document_id, domain_key, node_id, status, evidence "
            "FROM landscape_placements WHERE status = ANY(:statuses) "
            "AND document_id = ANY(CAST(:docs AS uuid[])) ORDER BY created_at, id"
        ),
        {"statuses": _PLACEMENT_STATUSES, "docs": docs},
    ).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        quote = ""
        for item in _as_list(raw.get("evidence")):
            if isinstance(item, dict) and str(item.get("quote") or "").strip():
                quote = str(item["quote"])
                break
        out.append({
            "domain_key": str(raw.get("domain_key") or ""),
            "node_id": str(raw.get("node_id") or ""),
            "document_id": str(raw.get("document_id") or "").lower(),
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": quote,
        })
    return out


# ---------------------------------------------------------------------------
# 凍結済みの地図（論文に触れない）
# ---------------------------------------------------------------------------


def load_frozen_maps(session: Any) -> list[dict]:
    """凍結版のある分野すべて → ``[{domain_key, domain_name, lifecycle, skeleton, resolver}]``。

    現行の骨格は凍結版の履歴の最新（無ければ ``load_learner_skeleton`` の同梱へ縮退）。
    読み替えは ``build_node_resolver``（履歴が読めなければ現行骨格だけで組む）。
    """
    from core import atlas_correspondence, atlas_store

    out: list[dict] = []
    for domain in atlas_store.list_domains(session) or []:
        domain_key = str(domain.get("domain_key") or "")
        if not domain_key or not str(domain.get("frozen_version") or ""):
            continue
        try:
            history = atlas_store.load_frozen_history(session, domain_key)
        except Exception:  # noqa: BLE001 — 読み取り専用。巻き戻して続ける
            logger.warning("knowledge_space: frozen history unavailable for %s", domain_key, exc_info=True)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass
            history = []
        skeleton = history[-1] if history else atlas_store.load_learner_skeleton(domain_key, session)
        if skeleton is None:
            continue
        resolver = atlas_correspondence.build_node_resolver(history or [skeleton])
        out.append({
            "domain_key": domain_key,
            "domain_name": str(domain.get("domain_name") or ""),
            "lifecycle": str(domain.get("lifecycle") or "active"),
            "skeleton": skeleton,
            "resolver": resolver,
        })
    return out


# ---------------------------------------------------------------------------
# まとめ
# ---------------------------------------------------------------------------


def load_space_material(session: Any, *, allowed_document_ids: Iterable[Any]) -> dict:
    """builder の材料（固定の本数の SELECT・N+1 にしない）。

    戻り値: ``{visible_document_ids, documents, entries, appearances, method_appearances, placements, maps}``。
    """
    visible = _uuid_list(allowed_document_ids)
    return {
        "visible_document_ids": visible,
        "documents": load_document_titles(session, allowed_document_ids=visible),
        "entries": load_entries(session),
        "appearances": (
            load_identity_appearances(session, allowed_document_ids=visible)
            + load_attack_appearances(session, allowed_document_ids=visible)
        ),
        "method_appearances": load_method_kind_appearances(session, allowed_document_ids=visible),
        "placements": load_placements(session, allowed_document_ids=visible),
        "maps": load_frozen_maps(session),
    }


__all__ = [
    "load_attack_appearances",
    "load_document_titles",
    "load_entries",
    "load_frozen_maps",
    "load_identity_appearances",
    "load_method_kind_appearances",
    "load_placements",
    "load_space_material",
]
