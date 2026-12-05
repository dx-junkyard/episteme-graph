"""手法のカード — 学習者向け API（Phase 4・§11・MC-O1 / MC-O2）。

設計: ``docs/features/method_cards_design.md`` §8.2 / §9.1 / §10.3 / §11 / §15。
ルーター自身が ``/api/learning`` プレフィックスを持ち、``main.py`` から直接 include する（cycle / descent と同型）。
戻り値は ``LearnerDisplayRoute`` が ``project_for_learner`` に通す（DP1。式と絵の仕様のキーは
``display_projection.VERBATIM_KEYS`` で書き換えを止める）。

- ``GET  /api/learning/courses/{course_id}/method-cards/{card_key}``  受講  凍結版のカード（MC-O1）。
  凍結版の無いカード・語彙に無いキーは 404 ではなく ``available:false`` + 事実文（画面はボタンを出さない）。
  ``document_id`` + ``step``（``{derivation_id}:{step_id}``）を付けると §6.4 の ``context``。document は
  **このコースのソースの中だけ**（それ以外は不可視と不在を区別しない 404）。読み取り・結び付けは確定済みだけ。
- ``POST /api/learning/courses/{course_id}/method-cards/{card_key}/unclear``  受講  「まだ分からない」の痕跡
  （kind ``card_unclear``・payload はカードのキー・版・段だけ）。凍結版の無いカードは 404。教員ロールは
  痕跡にしない（200 + ``recorded:false`` + 事実文 — §9.1）。同じカード・同じ版に有効な痕跡があれば作らない。
- ``POST /api/learning/method-cards/unclear/{trace_id}/withdraw``  本人  取り消し（``dismissed`` 遷移のみ・
  行を消さない）。他人・不在は同じ 404（``corpus`` の frontier-interest の取り消しと同型）。

LLM を呼ばない（学習者の経路は LLM 0 回 — §12）。DELETE なし（MC9）。閲覧を記録しない（§14）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from core.role_policy import CAP_TEACH, has_capability
from dependencies import ROLE_STUDENT, _get_current_user  # noqa: F401
from display_route import LearnerDisplayRoute  # DP1: 学習者向けルートは表示投影を必ず通る
from services import get_accessible_course_data, list_course_source_document_ids, record_interest_trace
from core.method_cards import learner, named_links, readings, store, unclear, vocab
from core.postgres import get_session

logger = logging.getLogger(__name__)

learning_router = APIRouter(prefix="/api/learning", tags=["Learning"], route_class=LearnerDisplayRoute)

_DETAIL_COURSE_NOT_FOUND = "Course not found"
_DETAIL_DOCUMENT_NOT_FOUND = "この教材はこのコースにありません。"
_DETAIL_STEP_SHAPE = "step は {derivation_id}:{step_id} の形で指定してください。"
_DETAIL_BOTH = "document_id と step は両方を指定してください。"
_DETAIL_CARD_NOT_AVAILABLE = "このカードは表示できません。"
_DETAIL_TRACE_NOT_FOUND = "記録が見つかりません。"
_DETAIL_RECORD_FAILED = "記録に失敗しました。時間をおいて再度お試しください。"


def _require_course(user_id: str, course_id: str) -> dict:
    course_data = get_accessible_course_data(user_id, course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail=_DETAIL_COURSE_NOT_FOUND)
    return course_data


def _load_frozen_cards() -> dict:
    """凍結版のカード。DB に届かないときは空（``available:false`` の事実文に落ちる = MC11）。"""
    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards learner: DB session unavailable", exc_info=True)
        return {}
    try:
        return store.load_frozen_cards(session)
    except Exception:  # noqa: BLE001
        logger.warning("method_cards learner: failed to load frozen cards", exc_info=True)
        return {}
    finally:
        session.close()


def _load_frozen_strategy_cards() -> dict:
    """凍結版のある攻略の型のカード（``serves_strategies`` の名前引き）。読めなければ空（キーを付けない）。"""
    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        return {}
    try:
        from core.attack_patterns import learner as attack_learner

        return attack_learner.load_frozen_strategy_cards(session)
    except Exception:  # noqa: BLE001
        logger.debug("method_cards learner: frozen strategy cards unavailable", exc_info=True)
        return {}
    finally:
        session.close()


def _load_requires(entry_id: str) -> list[dict]:
    if not entry_id:
        return []
    try:
        session = get_session()
        try:
            return store.load_requires(session, entry_id)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 前提が読めなくてもカードは返す
        logger.warning("method_cards learner: failed to load requires", exc_info=True)
        return []


def _course_document_id(course_data: dict, document_id: str) -> str:
    """コースのソースに含まれる document の ID（含まれなければ 404 — 不可視と不在を区別しない）。"""
    wanted = str(document_id or "").strip().lower()
    for doc in list_course_source_document_ids(course_data) or set():
        if str(doc).strip().lower() == wanted and wanted:
            return str(doc)
    raise HTTPException(status_code=404, detail=_DETAIL_DOCUMENT_NOT_FOUND)


def _learner_context(document_id: str, step: str, cards: dict, card_key: str) -> dict:
    parsed = store.parse_step_ref(step)
    if parsed is None:
        raise HTTPException(status_code=422, detail=_DETAIL_STEP_SHAPE)
    material = None
    reading = None
    link = None
    try:
        session = get_session()
        try:
            material = store.load_step_material(session, document_id, parsed[0], parsed[1])
            try:
                reading = (readings.load_step_readings(session, document_id) or {}).get(step)
            except Exception:  # noqa: BLE001
                logger.debug("method_cards learner: readings unavailable", exc_info=True)
            try:
                link = (named_links.load_step_links(session, document_id) or {}).get(step)
            except Exception:  # noqa: BLE001
                logger.debug("method_cards learner: links unavailable", exc_info=True)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 材料が読めなくてもカードは返す（事実文に落とす）
        logger.warning("method_cards learner: failed to load step material", exc_info=True)
    return learner.learner_step_context(material, reading=reading, link=link, cards=cards, card_key=card_key)


@learning_router.get("/courses/{course_id}/method-cards/{card_key}", response_model=None)
def get_learner_method_card(
    course_id: str,
    card_key: str,
    document_id: str | None = None,
    step: str | None = None,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """凍結版のカードの DTO（MC-O1）。``document_id`` + ``step`` で §6.4 の区画を足す。"""
    if bool(document_id) != bool(step):
        raise HTTPException(status_code=422, detail=_DETAIL_BOTH)
    course_data = _require_course(current_user["id"], course_id)
    canonical = _course_document_id(course_data, document_id) if document_id and step else ""
    cards = _load_frozen_cards()
    row = cards.get(str(card_key or "").strip()) or {}
    dto = learner.build_learner_card_dto(
        cards, card_key, requires_rows=_load_requires(str(row.get("entry_id") or "")),
        strategy_cards=_load_frozen_strategy_cards() if row else {},
    )
    if canonical and dto.get("available"):
        dto["context"] = _learner_context(canonical, step, cards, str(card_key or "").strip())
    return dto


@learning_router.post("/courses/{course_id}/method-cards/{card_key}/unclear", status_code=201, response_model=None)
def post_learner_method_card_unclear(
    course_id: str,
    card_key: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """「まだ分からない」の 1 タップ（kind ``card_unclear``・本人の明示操作だけ — MC8）。"""
    _require_course(current_user["id"], course_id)
    key = str(card_key or "").strip()
    cards = _load_frozen_cards()
    row = cards.get(key)
    parsed = vocab.parse_card_key(key)
    if row is None or parsed is None:
        raise HTTPException(status_code=404, detail=_DETAIL_CARD_NOT_AVAILABLE)
    if has_capability(current_user.get("role"), CAP_TEACH):
        # 教員はその場でカードを直せるので痕跡にしない（§9.1）。
        return {"ok": True, "recorded": False, "trace_id": None, "fact": unclear.FACT_UNCLEAR_TEACHER_NOT_RECORDED}
    version_no = int(row.get("version_no") or row.get("latest_version_no") or 0)
    existing = None
    try:
        session = get_session()
        try:
            existing = unclear.open_trace_for(session, current_user["id"], course_id, key, version_no)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 重複の確認ができなくても記録は続ける（集約は人数で数える）
        logger.debug("method_cards learner: duplicate check failed", exc_info=True)
    if existing:
        return {"ok": True, "recorded": True, "trace_id": existing, "fact": unclear.FACT_UNCLEAR_RECORDED}
    trace_id = record_interest_trace(
        current_user["id"],
        course_id,
        None,
        kind=unclear.TRACE_KIND_CARD_UNCLEAR,
        text="",
        context_label="",
        extra_payload=unclear.build_payload(key, version_no, parsed[0]),
        status=unclear.STATUS_OPEN,
    )
    if trace_id is None:
        raise HTTPException(status_code=500, detail=_DETAIL_RECORD_FAILED)
    return {"ok": True, "recorded": True, "trace_id": trace_id, "fact": unclear.FACT_UNCLEAR_RECORDED}


@learning_router.post("/method-cards/unclear/{trace_id}/withdraw", response_model=None)
def post_learner_method_card_unclear_withdraw(
    trace_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """取り消し（``dismissed`` 遷移のみ — 行を消さない）。他人の行・存在しない行はどちらも 404。"""
    ok = False
    try:
        session = get_session()
        try:
            ok = unclear.withdraw(session, current_user["id"], trace_id)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards learner: withdraw failed", exc_info=True)
        ok = False
    if not ok:
        raise HTTPException(status_code=404, detail=_DETAIL_TRACE_NOT_FOUND)
    return {"ok": True, "fact": unclear.FACT_UNCLEAR_WITHDRAWN}
