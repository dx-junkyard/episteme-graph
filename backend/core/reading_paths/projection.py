"""読み手の DTO（RP3 / RP5 / RP6）。

設計書: ``docs/features/reading_path_design.md`` §3・§5。純関数・FastAPI 非 import。

- ``allowed_document_ids`` は**必須キーワード引数**。可視集合に無い論文の項目は、題・なぜ読むか・
  見る所・問い・探す方向を出さず、事実文だけにする（RP3）。
- 数（項目の数・読んだ人数）を DTO に入れない（RP6）。
"""

from __future__ import annotations

from typing import Any, Iterable

from core.reading_paths.schema import (
    FACT_MISSING,
    ITEM_HEADING,
    ITEM_PAPER,
    OPEN_STATE_NOT_VISIBLE,
    OPEN_STATE_OPEN,
    VISIBILITY_LABELS,
    fact_for_open_state,
    open_state_for_status,
)


def project_item_for_reader(item: dict, *, allowed: set[str], document_rows: dict[str, dict]) -> dict | None:
    kind = item.get("kind")
    if kind == ITEM_HEADING:
        return {"kind": ITEM_HEADING, "text": str(item.get("text") or "")}
    if kind != ITEM_PAPER:
        return None
    document_id = str(item.get("document_id") or "")
    if document_id not in allowed:
        # RP3: 題も問いも出さない。document_id も返さない（存在の手がかりを減らす）。
        return {
            "kind": ITEM_PAPER,
            "available": False,
            "open_state": OPEN_STATE_NOT_VISIBLE,
            "state_fact": fact_for_open_state(OPEN_STATE_NOT_VISIBLE),
        }
    row = document_rows.get(document_id)
    if row is None:
        return {
            "kind": ITEM_PAPER,
            "available": False,
            "open_state": OPEN_STATE_NOT_VISIBLE,
            "state_fact": FACT_MISSING,
        }
    state = open_state_for_status(row.get("status"))
    look_at = item.get("look_at") if isinstance(item.get("look_at"), dict) else None
    out: dict[str, Any] = {
        "kind": ITEM_PAPER,
        "available": True,
        "document_id": document_id,
        "paper_title": str(row.get("title") or ""),
        "why": str(item.get("why") or ""),
        "questions": [str(q) for q in (item.get("questions") or []) if str(q).strip()],
        "direction": str(item.get("direction") or ""),
        "open_state": state,
        "can_open": state == OPEN_STATE_OPEN,
    }
    fact = fact_for_open_state(state)
    if fact:
        out["state_fact"] = fact
    if look_at and look_at.get("label"):
        out["look_at"] = {
            "kind": str(look_at.get("kind") or ""),
            "look_label": str(look_at.get("label") or ""),
            "section_label": str(look_at.get("section_label") or ""),
        }
    return out


def project_path_for_reader(
    path: dict,
    *,
    allowed_document_ids: Iterable[str],
    document_rows: dict[str, dict],
    author_label: str,
    is_mine: bool,
) -> dict:
    allowed = {str(d) for d in (allowed_document_ids or [])}
    items = []
    for item in path.get("items") or []:
        if not isinstance(item, dict):
            continue
        projected = project_item_for_reader(item, allowed=allowed, document_rows=document_rows)
        if projected is not None:
            items.append(projected)
    return {
        "id": str(path.get("id") or ""),
        "title": str(path.get("title") or ""),
        "intro": str(path.get("intro") or ""),
        "author_label": author_label,
        "visibility_label": VISIBILITY_LABELS.get(str(path.get("visibility") or ""), ""),
        "is_mine": bool(is_mine),
        "updated_at": path.get("updated_at"),
        "items": items,
    }


def project_path_summary(path: dict, *, author_label: str, is_mine: bool) -> dict:
    """一覧の 1 行（項目の中身・数は出さない）。"""
    return {
        "id": str(path.get("id") or ""),
        "title": str(path.get("title") or ""),
        "author_label": author_label,
        "visibility_label": VISIBILITY_LABELS.get(str(path.get("visibility") or ""), ""),
        "is_mine": bool(is_mine),
        "updated_at": path.get("updated_at"),
    }
