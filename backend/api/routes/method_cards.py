"""手法のカード — 教員向け API（Phase 1・GET のみ）。

設計: ``docs/features/method_cards_design.md`` §11 / §20.3。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する
（admin.router に子ルーターを include しない — Tier 3-17c）。

- ``GET /api/admin/method-cards``             教員  系統 → 族 → 型の一望
  ``{groups: [{group, label, families: [{card_ref, kinds: [card_ref…]}]}]}``（参照に ``available``）
- ``GET /api/admin/method-cards/{card_key}``  教員  カードの DTO。``document_id`` と ``step``
  （``{derivation_id}:{step_id}``）を付けると §6.4 の ``context`` つき（document の閲覧ゲート。不可視と不在は同じ 404）。
  カードが無い（未取込）・語彙に無いキーは 404 ではなく ``available:false`` + 事実文（MC11）。

**書き込みの API を作らない**（カードの編集・確定・凍結は既存のライブラリの API — §11）。DELETE なし（MC9）。
LLM は呼ばない（Phase 1 は LLM 0 回）。教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from dependencies import _require_teacher
from display_route import TeacherDisplayRoute
from core.method_cards import projection, store
from core.postgres import get_session
from routes.theory_components import _ensure_document_viewable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["method-cards"], route_class=TeacherDisplayRoute)


def _load_cards() -> dict:
    """カードを読む。DB に届かないときは空（画面は ``available:false`` の事実文に落ちる = MC11）。"""
    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: DB session unavailable", exc_info=True)
        return {}
    try:
        return store.load_cards(session)
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: failed to load cards", exc_info=True)
        return {}
    finally:
        session.close()


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    for chunk in chunks or []:
        if chunk.get("document_id"):
            return str(chunk["document_id"])
    return fallback


def _step_context(document_id: str, step: str, current_user: dict) -> dict:
    chunks = _ensure_document_viewable(document_id, current_user)  # 不可視と不在は同じ 404
    parsed = store.parse_step_ref(step)
    if parsed is None:
        raise HTTPException(status_code=422, detail="step は {derivation_id}:{step_id} の形で指定してください。")
    canonical = _canonical_document_id(chunks, document_id)
    material = None
    try:
        session = get_session()
        try:
            material = store.load_step_material(session, canonical, parsed[0], parsed[1])
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 材料が読めなくてもカードは返す（事実文に落とす）
        logger.warning("method_cards: failed to load step material", exc_info=True)
        material = None
    return projection.build_step_context(material)


@router.get("/method-cards", response_model=None)
def list_method_cards(current_user: dict = Depends(_require_teacher)) -> dict:
    """系統 → 族 → 型の一望（件数は出さない）。"""
    return projection.build_catalog(_load_cards())


@router.get("/method-cards/{card_key}", response_model=None)
def get_method_card(
    card_key: str,
    document_id: str | None = None,
    step: str | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """カードの DTO（``intent`` は出さない）。``document_id`` + ``step`` で §6.4 の区画を足す。"""
    if bool(document_id) != bool(step):
        raise HTTPException(status_code=422, detail="document_id と step は両方を指定してください。")
    context = _step_context(document_id, step, current_user) if document_id and step else None
    dto = projection.build_card_dto(_load_cards(), card_key)
    if context is not None:
        dto["context"] = context
    return dto
