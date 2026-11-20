"""論文の図解（PV層）— 図ごとの読み上げ音声の API（担当 C）。

設計: ``docs/features/paper_visual_explainer_design.md`` §9.2・§9.3・§11。
2 つのルーターはどちらも自分のプレフィックスを持ち、``main.py`` から直接 include する。

``admin_router``（``/api/admin``）:

- ``POST /api/admin/visual-plates/{plate_id}/audio``  教員・編集。承認済みでなければ 422。
  日次上限 ``visual_explainer_audio_max_calls_per_day``。U層 ``admin:visual_explainer_tts``
- ``GET  /api/admin/visual-plates/{plate_id}/audio``  教員・閲覧（試聴）

``learning_router``（``/api/learning``・``LearnerDisplayRoute``）— キャッシュの配信だけ（PV8）:

- ``GET /api/learning/courses/{course_id}/visual-plates/{plate_id}/audio``
- ``GET /api/learning/documents/{ref}/visual-plates/{plate_id}/audio``

条件（受講できるコースのソースの document / document の閲覧可・承認済み・その document の行・
``text_hash`` 一致）をどれも満たすときだけ返し、どれが欠けても同じ 404・同じ detail
（不可視・不在・未承認・音声なしを区別させない）。既存のレクチャー音声の配信の形（受講を
確かめない — IK-1193）は踏襲しない。学習者の経路では音声合成も LLM も呼ばない（PV8）。
DELETE ルートは作らない。
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dependencies import _get_current_user, _require_teacher
from display_route import LearnerDisplayRoute  # DP1: 学習者向けルートは表示投影を必ず通る
from services import (
    get_accessible_course_data,
    list_course_source_document_ids,
    record_review_event,
    resolve_document_access,
)

from core.config import get_settings
from core.element_explanations import STATUS_APPROVED
from core.llm_worker.cost_gate import CostGate
from core.postgres import get_session as _pg_session
from core.schema import AUDIT_ENTITY_ELEMENT_EXPLANATION
from core.tts import TtsFatalError
from core.visual_explainer import audio as plate_audio
from core.visual_explainer import store as plate_store
from core.visual_explainer.schema import ROLE as ROLE_VISUAL_PLATE

from quota import consume_daily_quota

logger = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/api/admin", tags=["visual-explainer"])
learning_router = APIRouter(
    prefix="/api/learning", tags=["visual-explainer"], route_class=LearnerDisplayRoute
)

#: 図の音声生成の日次上限（ユーザー単位・プロセスローカル）。
_audio_cost_gate = CostGate()

#: 学習者向け: どの条件が欠けても同じ文（不可視・不在・未承認・音声なしを区別させない）。
LEARNER_NOT_FOUND_DETAIL = "音声が見つかりません。"
#: 教員向け: 不在・権限なしを区別しない。
ADMIN_NOT_FOUND_DETAIL = "図が見つかりません。"
ADMIN_AUDIO_NOT_FOUND_DETAIL = "この図の音声はまだありません。"
NOT_APPROVED_DETAIL = "承認済みの図だけ音声を作れます。"
EMPTY_NARRATION_DETAIL = "読み上げ原稿が空の図には音声を作れません。"
QUOTA_DETAIL = "本日の図の音声生成の上限に達しました。明日もう一度試してください。"
TTS_FATAL_DETAIL = "音声合成の設定に問題があり、音声を作れませんでした。管理者に連絡してください。"


class PlateAudioResponse(BaseModel):
    """図 1 枚ぶんの音声（キャッシュの配信）。"""

    plate_id: str
    audio_base64: str
    duration_ms: int
    content_type: str


class PlateAudioGenerateResponse(BaseModel):
    """教員の音声生成の結果（数値を含めない）。"""

    plate_id: str
    generated: bool
    has_audio: bool
    notice: str | None = None


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return False
    return True


def _load_plate(session, plate_id: str) -> dict | None:
    """図の行（``role='visual_plate'`` のみ）。UUID の形でなければ問い合わせない。"""
    if not _is_uuid(plate_id):
        return None
    row = plate_store.get_plate(session, plate_id)
    if not isinstance(row, dict):
        return None
    # store.get_plate は visual_plate 以外を None にする約束だが、ここでも確かめる。
    if row.get("role") != ROLE_VISUAL_PLATE:
        return None
    return row


def _audio_payload(plate_id: str, cached: dict) -> dict:
    return {
        "plate_id": plate_id,
        "audio_base64": cached["audio_base64"],
        "duration_ms": int(cached.get("duration_ms") or 0),
        "content_type": cached.get("content_type") or plate_audio.AUDIO_CONTENT_TYPE,
    }


# ---------------------------------------------------------------------------
# 教員
# ---------------------------------------------------------------------------


@admin_router.post(
    "/visual-plates/{plate_id}/audio", response_model=PlateAudioGenerateResponse
)
def generate_plate_audio(plate_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    """承認済みの図 1 枚ぶんの音声を作る（教員の明示操作・編集権限）。

    順序: 権限 → 状態 → 既存音声の確認 → 日次上限 → 合成。
    いまの原稿に対する音声が既に在れば合成を呼ばず、上限も消費しない。
    """
    user_id = str(current_user["id"])
    session = _pg_session()
    try:
        row = _load_plate(session, plate_id)
        if row is None:
            raise HTTPException(status_code=404, detail=ADMIN_NOT_FOUND_DETAIL)
        access = resolve_document_access(user_id, str(row.get("document_id") or ""))
        if not (access.found and access.can_edit):
            raise HTTPException(status_code=404, detail=ADMIN_NOT_FOUND_DETAIL)
        if row.get("status") != STATUS_APPROVED:
            raise HTTPException(status_code=422, detail=NOT_APPROVED_DETAIL)
        if plate_audio.get_cached_audio(session, row) is not None:
            return {"plate_id": str(row["id"]), "generated": False, "has_audio": True, "notice": None}

        consume_daily_quota(
            _audio_cost_gate,
            user_id=user_id,
            limit=int(get_settings().visual_explainer_audio_max_calls_per_day),
            message=QUOTA_DETAIL,
        )
        try:
            result = plate_audio.generate_and_store(session, row, user_id=user_id)
        except ValueError:
            raise HTTPException(status_code=422, detail=EMPTY_NARRATION_DETAIL)
        except TtsFatalError:
            logger.warning("visual plate TTS fatal error plate=%s", plate_id, exc_info=True)
            raise HTTPException(status_code=502, detail=TTS_FATAL_DETAIL)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    generated = bool(result.get("generated"))
    if generated:
        record_review_event(
            AUDIT_ENTITY_ELEMENT_EXPLANATION,
            str(row["id"]),
            STATUS_APPROVED,
            STATUS_APPROVED,
            user_id,
            {
                "action": "visual_plate.audio_generate",
                "document_id": str(row.get("document_id") or ""),
                "role": ROLE_VISUAL_PLATE,
            },
        )
    return {
        "plate_id": str(row["id"]),
        "generated": generated,
        "has_audio": bool(result.get("has_audio")),
        "notice": result.get("notice"),
    }


@admin_router.get("/visual-plates/{plate_id}/audio", response_model=PlateAudioResponse)
def preview_plate_audio(plate_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    """試聴（閲覧権限）。候補の図でも、いまの原稿に対する音声が在れば返す。合成はしない。"""
    user_id = str(current_user["id"])
    session = _pg_session()
    try:
        row = _load_plate(session, plate_id)
        if row is None:
            raise HTTPException(status_code=404, detail=ADMIN_NOT_FOUND_DETAIL)
        access = resolve_document_access(user_id, str(row.get("document_id") or ""))
        if not (access.found and access.can_view):
            raise HTTPException(status_code=404, detail=ADMIN_NOT_FOUND_DETAIL)
        cached = plate_audio.get_cached_audio(session, row)
    finally:
        session.close()
    if cached is None:
        raise HTTPException(status_code=404, detail=ADMIN_AUDIO_NOT_FOUND_DETAIL)
    return _audio_payload(str(row["id"]), cached)


# ---------------------------------------------------------------------------
# 学習者（キャッシュの配信だけ — PV8）
# ---------------------------------------------------------------------------


def _learner_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=LEARNER_NOT_FOUND_DETAIL)


def _approved_plate_cached_audio(plate_id: str, allowed_document_ids: set[str]) -> dict:
    """承認済み・許された document の行・いまの原稿に対する音声、の全部が揃えば応答の dict。

    どれかが欠けたら同じ 404。合成は呼ばない（読み出しだけ）。
    """
    if not allowed_document_ids or not _is_uuid(plate_id):
        raise _learner_not_found()
    session = _pg_session()
    try:
        row = _load_plate(session, plate_id)
        if row is None or row.get("status") != STATUS_APPROVED:
            raise _learner_not_found()
        if str(row.get("document_id") or "").lower() not in allowed_document_ids:
            raise _learner_not_found()
        cached = plate_audio.get_cached_audio(session, row)
    finally:
        session.close()
    if cached is None:
        raise _learner_not_found()
    return _audio_payload(str(row["id"]), cached)


@learning_router.get(
    "/courses/{course_id}/visual-plates/{plate_id}/audio", response_model=PlateAudioResponse
)
def get_course_plate_audio(
    course_id: str, plate_id: str, current_user: dict = Depends(_get_current_user)
) -> dict:
    """コース経由の配信。受講できるコースのソースの document の承認済みの図だけ。"""
    course_data = get_accessible_course_data(str(current_user["id"]), course_id)
    if not course_data:
        raise _learner_not_found()
    allowed = {str(d).lower() for d in (list_course_source_document_ids(course_data) or set()) if d}
    return _approved_plate_cached_audio(plate_id, allowed)


@learning_router.get(
    "/documents/{ref}/visual-plates/{plate_id}/audio", response_model=PlateAudioResponse
)
def get_document_plate_audio(
    ref: str, plate_id: str, current_user: dict = Depends(_get_current_user)
) -> dict:
    """document 直付けの配信。閲覧できる document の承認済みの図だけ（ref は UUID / material_id）。"""
    access = resolve_document_access(str(current_user["id"]), ref)
    if not (access.found and access.can_view):
        raise _learner_not_found()
    return _approved_plate_cached_audio(plate_id, {str(access.document_id).lower()})


__all__ = [
    "LEARNER_NOT_FOUND_DETAIL",
    "PlateAudioGenerateResponse",
    "PlateAudioResponse",
    "admin_router",
    "learning_router",
]
