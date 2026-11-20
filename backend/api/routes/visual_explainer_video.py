"""論文の図解（PV層）— 音声解説つきの動画の API。

設計: ``docs/features/paper_visual_explainer_design.md`` §17.5。
2 つのルーターはどちらも自分のプレフィックスを持ち、``main.py`` から直接 include する。

``admin_router``（``/api/admin``）:

- ``POST /api/admin/documents/{document_id}/visual-explainer/video`` 教員・編集 → 202
  順序: 権限（無ければ 404）→ 承認済みの図が 1 枚以上（422）→ 描画環境が設定済み（503）→
  作成中でない（409）→ 日次上限 ``visual_explainer_video_max_calls_per_day``（429・数値なし）→
  行を ``rendering`` にして commit → 裏スレッドで ``video.run_video_job`` → 監査
- ``GET  /api/admin/documents/{document_id}/visual-explainer/video``  教員・閲覧（試写・``video/mp4``）

``learning_router``（``/api/learning``・``LearnerDisplayRoute``。``Response`` は射影を素通し）—
キャッシュの配信だけ（PV8: この経路で AI・音声合成・描画を呼ばない）:

- ``GET /api/learning/courses/{course_id}/documents/{document_id}/visual-video``
- ``GET /api/learning/documents/{ref}/visual-video``

条件（受講できるコースのソースの document / document の閲覧可・``ready``・いまの承認済みの図と
ハッシュ一致）がどれか欠ければ同じ 404・同じ detail。DELETE ルートは作らない。
"""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from dependencies import _get_current_user, _require_teacher
from display_route import LearnerDisplayRoute  # DP1: 学習者向けルートは表示投影を必ず通る
from quota import consume_daily_quota
from services import (
    get_accessible_course_data,
    list_course_source_document_ids,
    record_review_event,
    resolve_document_access,
)

from core.config import get_settings
from core.element_explanations import ELEMENT_TYPE_DOCUMENT
from core.label_vocab import PLATE_VIDEO_STATUS_LABELS
from core.llm_worker.cost_gate import CostGate
from core.postgres import get_session as _pg_session
from core.schema import AUDIT_ENTITY_ELEMENT_EXPLANATION
from core.visual_explainer import render_client as plate_render_client
from core.visual_explainer import store as plate_store
from core.visual_explainer import video as plate_video
from core.visual_explainer.schema import ROLE as ROLE_VISUAL_PLATE
from routes.theory_components import _ensure_document_editable, _ensure_document_viewable

logger = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/api/admin", tags=["visual-explainer"])
learning_router = APIRouter(
    prefix="/api/learning", tags=["visual-explainer"], route_class=LearnerDisplayRoute
)

#: 動画を作る操作の日次上限（ユーザー単位・プロセスローカル）。
_video_cost_gate = CostGate()

LEARNER_NOT_FOUND_DETAIL = "動画が見つかりません。"
ADMIN_VIDEO_NOT_FOUND_DETAIL = "この論文の動画はまだありません。"
NO_APPROVED_DETAIL = "承認済みの図が無いため、動画を作れません。図を承認してから作ってください。"
RENDERER_NOT_CONFIGURED_DETAIL = "動画の描画環境が設定されていないため、動画を作れません。管理者に連絡してください。"
RENDERING_DETAIL = "この論文の動画はいま作成中です。終わってから作り直してください。"
QUOTA_DETAIL = "本日の動画を作る操作の上限に達しました。明日もう一度試してください。"
ACCEPTED_NOTICE = "動画の作成を始めました。しばらくしてから「更新」で状態を確かめてください。"

#: 学習者向けの配信ヘッダ（共有キャッシュに残さない）。
_LEARNER_HEADERS = {"Cache-Control": "private, no-store"}


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    for chunk in chunks or []:
        if chunk.get("document_id"):
            return str(chunk["document_id"])
    return fallback


def _start_job(document_id: str, user_id: str, started_at) -> None:
    """裏スレッドで動画を作る（テストはこの関数を差し替える）。"""
    thread = threading.Thread(
        target=plate_video.run_video_job,
        args=(document_id,),
        kwargs={"user_id": user_id, "started_at": started_at},
        daemon=True,
        name=f"visual-explainer-video-{document_id}",
    )
    thread.start()


# ---------------------------------------------------------------------------
# 教員
# ---------------------------------------------------------------------------


@admin_router.post("/documents/{document_id}/visual-explainer/video", status_code=202)
def generate_visual_explainer_video(
    document_id: str, current_user: dict = Depends(_require_teacher)
) -> dict:
    """承認済みの図から音声解説つきの動画を作り始める（教員の明示操作・編集権限）。"""
    user_id = str(current_user["id"])
    chunks = _ensure_document_editable(document_id, current_user)
    canonical_document_id = _canonical_document_id(chunks, document_id)

    session = _pg_session()
    try:
        rows = plate_store.approved_plates_for_document(session, canonical_document_id)
        if not rows:
            raise HTTPException(status_code=422, detail=NO_APPROVED_DETAIL)
        if not plate_render_client.render_client_from_settings(get_settings()).configured:
            raise HTTPException(status_code=503, detail=RENDERER_NOT_CONFIGURED_DETAIL)
        state = plate_video.read_state(session, canonical_document_id, rows)
        if state.get("status") == plate_video.STATUS_RENDERING:
            raise HTTPException(status_code=409, detail=RENDERING_DETAIL)

        consume_daily_quota(
            _video_cost_gate,
            user_id=user_id,
            limit=int(get_settings().visual_explainer_video_max_calls_per_day),
            message=QUOTA_DETAIL,
        )
        language = next(
            (
                str((r.get("evidence") or {}).get("language")).strip()
                for r in rows
                if isinstance(r.get("evidence"), dict)
                and str((r.get("evidence") or {}).get("language") or "").strip()
            ),
            plate_video.FALLBACK_LANGUAGE,
        )
        started_at = plate_video.begin_render(
            session,
            canonical_document_id,
            content_hash=plate_video.content_hash(rows),
            language=language,
            created_by=user_id,
        )
        if started_at is None:  # 別の要求が先に作成を始めた
            session.rollback()
            raise HTTPException(status_code=409, detail=RENDERING_DETAIL)
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    _start_job(canonical_document_id, user_id, started_at)

    record_review_event(
        AUDIT_ENTITY_ELEMENT_EXPLANATION,
        canonical_document_id,
        "",
        plate_video.STATUS_RENDERING,
        user_id,
        {
            "action": "visual_plate.video_generate",
            "document_id": canonical_document_id,
            "element_type": ELEMENT_TYPE_DOCUMENT,
            "role": ROLE_VISUAL_PLATE,
            "plate_ids": [str(r.get("id")) for r in rows],
        },
    )
    return {
        "status": plate_video.STATUS_RENDERING,
        "status_label": PLATE_VIDEO_STATUS_LABELS[plate_video.STATUS_RENDERING],
        "notice": ACCEPTED_NOTICE,
    }


@admin_router.get("/documents/{document_id}/visual-explainer/video")
def preview_visual_explainer_video(
    document_id: str, current_user: dict = Depends(_require_teacher)
) -> Response:
    """試写（閲覧権限）。``ready`` の動画なら図が変わっていても返す。描画はしない。"""
    chunks = _ensure_document_viewable(document_id, current_user)
    canonical_document_id = _canonical_document_id(chunks, document_id)
    session = _pg_session()
    try:
        data = plate_video.get_video_for_teacher(session, canonical_document_id)
    finally:
        session.close()
    if not data:
        raise HTTPException(status_code=404, detail=ADMIN_VIDEO_NOT_FOUND_DETAIL)
    return Response(
        content=data,
        media_type=plate_video.VIDEO_CONTENT_TYPE,
        headers={"Cache-Control": "private, no-store"},
    )


# ---------------------------------------------------------------------------
# 学習者（キャッシュの配信だけ — PV8）
# ---------------------------------------------------------------------------


def _learner_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=LEARNER_NOT_FOUND_DETAIL)


def _ready_video_response(document_id: str, allowed_document_ids: set[str]) -> Response:
    """許された document の、いまの承認済みの図と一致する ``ready`` の動画。欠ければ同じ 404。"""
    doc = str(document_id or "").lower()
    if not doc or not allowed_document_ids or doc not in allowed_document_ids:
        raise _learner_not_found()
    session = _pg_session()
    try:
        rows = plate_store.approved_plates_for_document(session, doc)
        data = plate_video.get_ready_video(session, doc, rows) if rows else None
    finally:
        session.close()
    if not data:
        raise _learner_not_found()
    return Response(content=data, media_type=plate_video.VIDEO_CONTENT_TYPE, headers=dict(_LEARNER_HEADERS))


@learning_router.get("/courses/{course_id}/documents/{document_id}/visual-video")
def get_course_visual_video(
    course_id: str, document_id: str, current_user: dict = Depends(_get_current_user)
) -> Response:
    """コース経由の配信。受講できるコースのソースの document の動画だけ。"""
    course_data = get_accessible_course_data(str(current_user["id"]), course_id)
    if not course_data:
        raise _learner_not_found()
    allowed = {str(d).lower() for d in (list_course_source_document_ids(course_data) or set()) if d}
    return _ready_video_response(document_id, allowed)


@learning_router.get("/documents/{ref}/visual-video")
def get_document_visual_video(ref: str, current_user: dict = Depends(_get_current_user)) -> Response:
    """document 直付けの配信。閲覧できる document の動画だけ（ref は UUID / material_id）。"""
    access = resolve_document_access(str(current_user["id"]), ref)
    if not (access.found and access.can_view) or not access.document_id:
        raise _learner_not_found()
    canonical = str(access.document_id).lower()
    return _ready_video_response(canonical, {canonical})


__all__ = [
    "ACCEPTED_NOTICE",
    "LEARNER_NOT_FOUND_DETAIL",
    "admin_router",
    "learning_router",
]
