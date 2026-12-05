"""攻略の型のライブラリ — 学習者向け API（Phase 3・§11・AK-O1）。

設計: ``docs/features/attack_pattern_library_design.md`` §8 / §11 / §14（AK-O1 は推奨どおり「未確定は見せない」で実装・
裁定待ち）。ルーター自身が ``/api/learning`` プレフィックスを持ち、``main.py`` から直接 include する
（``method_cards_learning`` と同型）。戻り値は ``LearnerDisplayRoute`` が ``project_for_learner`` に通す（DP1。
攻略の型の一般形は ``display_projection.VERBATIM_KEYS`` の ``general_form`` で書き換えを止める）。

- ``GET /api/learning/courses/{course_id}/attack-patterns/{strategy_key}``  受講  凍結版の攻略の型のカード。
  凍結版の無いカード・形の違うキーは 404 ではなく ``available:false`` + 事実文（画面はボタンを出さない）。
  実現する手法・別の攻略は凍結版のあるものだけ、現れる論文はこのコースの教材の中の題だけ。
- ``GET /api/learning/courses/{course_id}/documents/{document_id}/attack-storyline``  受講  論文の筋
  （確定した読み取りだけ）。document は**このコースのソースの中だけ**（それ以外は不可視と不在を区別しない 404）。
  確定が無ければ ``available:false``（区画を出させない）。
- ``GET /api/learning/documents/{document_ref}/attack-storyline``  閲覧  document 直付けの discuss 向け
  （``resolve_document_access`` の ``can_view`` ゲート・不可視と不在は同じ 404）。

LLM を呼ばない（学習者の経路は LLM 0 回）。書き込みなし・痕跡なし（予想は保存しない — §11 の設計判断）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from dependencies import _get_current_user
from display_route import LearnerDisplayRoute  # DP1: 学習者向けルートは表示投影を必ず通る
from services import get_accessible_course_data, list_course_source_document_ids, resolve_document_access
from core.attack_patterns import learner
from core.postgres import get_session

logger = logging.getLogger(__name__)

learning_router = APIRouter(prefix="/api/learning", tags=["Learning"], route_class=LearnerDisplayRoute)

_DETAIL_COURSE_NOT_FOUND = "Course not found"
_DETAIL_DOCUMENT_NOT_FOUND = "この教材はこのコースにありません。"
_DETAIL_DOCUMENT_REF_NOT_FOUND = "Document not found"


def _require_course(user_id: str, course_id: str) -> dict:
    course_data = get_accessible_course_data(user_id, course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail=_DETAIL_COURSE_NOT_FOUND)
    return course_data


def _course_documents(course_data: dict) -> set[str]:
    try:
        return {str(d) for d in list_course_source_document_ids(course_data) or set() if d}
    except Exception:  # noqa: BLE001 — 解決できなければ何も見えない（fail-closed）
        logger.warning("attack_patterns learner: course sources unavailable", exc_info=True)
        return set()


def _course_document_id(course_docs: set[str], document_id: str) -> str:
    wanted = str(document_id or "").strip().lower()
    for doc in course_docs:
        if wanted and str(doc).strip().lower() == wanted:
            return str(doc)
    raise HTTPException(status_code=404, detail=_DETAIL_DOCUMENT_NOT_FOUND)


def _storyline(document_id: str, allowed: set[str]) -> dict:
    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns learner: DB session unavailable", exc_info=True)
        return learner.unavailable_storyline()
    try:
        return learner.learner_storyline(session, document_id, allowed_document_ids=allowed)
    except Exception:  # noqa: BLE001 — 読めなくても区画を出させないだけ（AK11）
        logger.warning("attack_patterns learner: storyline failed", exc_info=True)
        return learner.unavailable_storyline()
    finally:
        session.close()


@learning_router.get("/courses/{course_id}/attack-patterns/{strategy_key}", response_model=None)
def get_learner_attack_pattern(
    course_id: str,
    strategy_key: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """凍結版の攻略の型のカード（AK-O1）。凍結版が無ければ ``available:false``。"""
    course_data = _require_course(current_user["id"], course_id)
    key = str(strategy_key or "").strip()
    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns learner: DB session unavailable", exc_info=True)
        return learner.unavailable_card(key)
    try:
        try:
            strategy_cards = learner.load_frozen_strategy_cards(session)
        except Exception:  # noqa: BLE001
            logger.warning("attack_patterns learner: frozen cards unavailable", exc_info=True)
            return learner.unavailable_card(key)
        try:
            from core.method_cards import store as mc_store

            method_cards = mc_store.load_frozen_cards(session) or {}
        except Exception:  # noqa: BLE001
            method_cards = {}
        row = strategy_cards.get(key)
        papers = None
        if row is not None:
            try:
                papers = learner.learner_card_papers(
                    session, row, allowed_document_ids=_course_documents(course_data)
                )
            except Exception:  # noqa: BLE001 — 論文が読めなくてもカードは返す
                logger.warning("attack_patterns learner: papers unavailable", exc_info=True)
                papers = None
        return learner.build_learner_card(strategy_cards, method_cards, key, papers=papers)
    finally:
        session.close()


@learning_router.get("/courses/{course_id}/documents/{document_id}/attack-storyline", response_model=None)
def get_learner_course_attack_storyline(
    course_id: str,
    document_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """このコースの教材 1 本の筋（確定した読み取りだけ）。コースの外の教材は 404。"""
    course_data = _require_course(current_user["id"], course_id)
    course_docs = _course_documents(course_data)
    canonical = _course_document_id(course_docs, document_id)
    return _storyline(canonical, course_docs)


@learning_router.get("/documents/{document_ref}/attack-storyline", response_model=None)
def get_learner_document_attack_storyline(
    document_ref: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """document 直付けの discuss 向けの筋（閲覧できる教材だけ・不可視と不在は同じ 404）。"""
    access = resolve_document_access(current_user["id"], document_ref)
    if not access.found or not access.can_view:
        raise HTTPException(status_code=404, detail=_DETAIL_DOCUMENT_REF_NOT_FOUND)
    document_id = str(access.document_id)
    return _storyline(document_id, {document_id})
