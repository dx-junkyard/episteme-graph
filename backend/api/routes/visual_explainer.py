"""論文の図解（Paper Visual Explainer, PV層）— 教員向け API（担当 A）。

設計: ``docs/features/paper_visual_explainer_design.md`` §11。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する
（admin.router に子ルーターを include しない — Tier 3-17c）。

- ``GET  /api/admin/documents/{document_id}/visual-explainer``         教員・閲覧
  図の行（候補・承認済み・見送り）、鮮度、音声の有無、照合の指摘（``projection.project_plates_for_teacher``）
- ``POST /api/admin/documents/{document_id}/visual-explainer/propose`` 教員・編集
  生成 + 照合（``builder.build_and_store_plates``）。body ``{use_findings?: bool, model?: str}``。
  日次上限 ``visual_explainer_max_calls_per_day``（図解を作る操作の回数。``api/quota.consume_daily_quota``・
  超過は 429）、素材なしは 422（数値なしの事実文）
- ``GET  /api/admin/visual-plates/catalog``                             教員・読み取り
  絵の部品ライブラリの目録（``catalog.build_catalog``。LLM 0 回・DB 非アクセス）
- ``PATCH /api/admin/visual-plates/{plate_id}``                        教員・編集
  ``{body?, narration?}``（``store.update_plate_text``）

承認・見送り・一括は既存の説明レビュー API（``routes/element_explanations.py``）に乗る。
音声の API は ``routes/visual_explainer_audio.py``。DELETE ルートは作らない（PV6）。

教員向けの投影は ``projection.project_plates_for_teacher`` の中で ``project_for_teacher`` を
通す（DP7）。ルーター全体には ``TeacherDisplayRoute`` を掛けない（propose の ``dropped`` の理由文
などは投影の外で組み立てた事実文）。
"""

from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dependencies import _require_teacher
from quota import consume_daily_quota
from services import record_review_event
from core import element_explanations as ee
from core import llm_policy
from core.config import get_settings
from core.llm_worker.cost_gate import CostGate
from core.postgres import get_session
from core.schema import AUDIT_ENTITY_ELEMENT_EXPLANATION
from core.visual_explainer import projection, schema, store
from routes.theory_components import _ensure_document_editable, _ensure_document_viewable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["visual-explainer"])

#: 図解を作る操作の日次上限（1 操作 = 1 消費。中で生成 1 + 照合 1 の LLM 呼び出しがある）。
_visual_explainer_cost_gate = CostGate()

QUOTA_MESSAGE = "本日の図解を作る操作の上限に達しました。明日以降に再度お試しください。"
NO_MATERIAL_NOTICE = "この論文には図解の素材（論文の骨格・中心命題）がまだありません。"
FAILED_NOTICE = "図解を作れませんでした。時間をおいて再度お試しください。"
NOT_FOUND = "Visual plate not found"

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    """閲覧・編集ゲートが返したチャンクの document_id（UUID）。material_id の形を UUID に寄せる。"""
    for chunk in chunks or []:
        if chunk.get("document_id"):
            return str(chunk["document_id"])
    return fallback


def _audio_flags(session, rows: list[dict]) -> dict:
    """音声の有無（担当 C の ``audio.audio_flags``）。例外・未実装はすべて「音声なし」に倒す。"""
    if not rows:
        return {}
    try:
        from core.visual_explainer import audio

        flags = audio.audio_flags(session, rows)
        return flags if isinstance(flags, dict) else {}
    except Exception:  # noqa: BLE001 — 音声の有無が引けなくても図の確認画面は止めない
        logger.warning("visual explainer: audio flags unavailable", exc_info=True)
        return {}


def _can_edit(document_id: str, current_user: dict) -> bool:
    """この教員が document を編集できるか（画面のボタンの有効・無効にだけ使う）。

    書き込みのルート（propose・PATCH）が通すのと**同じゲート** ``_ensure_document_editable`` を
    そのまま呼ぶ（所有者 / editor 共有 / コース経由の編集 / SYSTEM_ADMIN）。別の判定を書くと、
    ボタンは押せないのに API は通る、という食い違いが出る。ゲートが拒んだとき（404）と、
    判定できないとき（DB 不達など）は false に倒す。
    """
    try:
        _ensure_document_editable(document_id, current_user)
        return True
    except HTTPException:
        return False
    except Exception:  # noqa: BLE001 — 判定できなければ押せない側に倒す
        logger.warning("visual explainer: edit permission unresolved for %s", document_id, exc_info=True)
        return False


#: 動画が図の変更に追いついていない（学習者には出ていない）ときの事実文。
VIDEO_STALE_NOTICE = "図が変わったため、この動画は学習者に出ていません。作り直してください。"


def _video_block(session, document_id: str, rows: list[dict]) -> dict:
    """動画の状態（§17.5）。読み出しの失敗は「まだありません」に倒す（確認画面は止めない）。

    ``can_generate`` はここでは状態だけで決める（承認済みが 1 枚以上・描画環境あり・作成中でない）。
    編集権限は GET で ``can_edit`` と掛け合わせる。
    """
    from core.label_vocab import PLATE_VIDEO_STATUS_LABELS

    approved = [r for r in rows if r.get("status") == ee.STATUS_APPROVED]
    renderer_configured = False
    try:
        from core.visual_explainer import render_client

        renderer_configured = render_client.render_client_from_settings(get_settings()).configured
    except Exception:  # noqa: BLE001
        logger.warning("visual explainer: renderer config unavailable", exc_info=True)
    try:
        from core.visual_explainer import video

        state = video.read_state(session, document_id, approved)
    except Exception:  # noqa: BLE001 — 動画の状態が引けなくても図の確認画面は止めない
        logger.warning("visual explainer: video state unavailable for %s", document_id, exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        state = {"status": "none", "stale": False, "degraded": False, "notice": "", "has_video": False}
    status = str(state.get("status") or "none")
    if status not in PLATE_VIDEO_STATUS_LABELS:
        status = "none"
    block = {
        "status": status,
        "status_label": PLATE_VIDEO_STATUS_LABELS[status],
        "stale": bool(state.get("stale")),
        "notice": str(state.get("notice") or ""),
        "degraded": bool(state.get("degraded")),
        "has_video": bool(state.get("has_video")),
        "can_generate": bool(approved) and renderer_configured and status != "rendering",
        "renderer_configured": renderer_configured,
    }
    if block["stale"]:
        block["stale_notice"] = VIDEO_STALE_NOTICE
    return block


def _teacher_payload(document_id: str) -> dict:
    """GET と propose の応答本体（教員向けの投影・鮮度・素材の有無・動画の状態）。"""
    session = get_session()
    try:
        rows = store.list_plates(session, document_id)
        audio_flags = _audio_flags(session, rows)
        video_block = _video_block(session, document_id, rows)
    finally:
        session.close()
    material = store.document_material_state(document_id)
    stale_ids = (
        projection.stale_plate_ids(rows, material.get("fingerprint"))
        if projection.needs_fingerprint(rows)
        else set()
    )
    payload: dict = {
        "plates": projection.project_plates_for_teacher(
            rows, audio_flags=audio_flags, stale_ids=stale_ids
        ),
        "has_material": bool(material.get("has_material")),
        "video": video_block,
    }
    if not payload["has_material"]:
        payload["notice"] = NO_MATERIAL_NOTICE
    return payload


@router.get("/documents/{document_id}/visual-explainer")
def get_visual_explainer(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """document の図（候補・承認済み・見送り。superseded は出さない）を教員向けに返す。"""
    chunks = _ensure_document_viewable(document_id, current_user)
    canonical_document_id = _canonical_document_id(chunks, document_id)
    payload = _teacher_payload(canonical_document_id)
    payload["can_edit"] = _can_edit(canonical_document_id, current_user)
    video_block = payload.get("video")
    if isinstance(video_block, dict):
        video_block["can_generate"] = bool(video_block.get("can_generate")) and payload["can_edit"]
    return payload


class VisualExplainerProposeRequest(BaseModel):
    use_findings: bool = False
    model: str | None = None


def _normalize_builder_result(result: object) -> dict:
    """builder の戻り値を ``{status, saved_ids, dropped, notice, verification_ran}`` に揃える。"""
    if not isinstance(result, dict):
        return {"status": "failed", "saved_ids": [], "dropped": [], "notice": FAILED_NOTICE,
                "verification_ran": False}
    status = str(result.get("status") or "")
    saved_ids = [str(i) for i in result.get("saved_ids") or [] if str(i or "").strip()]
    if status not in ("saved", "skipped", "failed"):
        if result.get("skipped_reason"):
            status = "skipped"
        elif saved_ids:
            status = "saved"
        else:
            status = "failed"
    notice = str(result.get("notice") or "").strip()
    if not notice:
        facts = result.get("facts")
        if isinstance(facts, list):
            notice = " ".join(str(f) for f in facts if str(f or "").strip())
    if not notice and status == "skipped":
        notice = NO_MATERIAL_NOTICE
    if not notice and status == "failed":
        notice = FAILED_NOTICE
    dropped = []
    for item in result.get("dropped") or []:
        if isinstance(item, dict):
            dropped.append({
                "title": str(item.get("title") or ""),
                "reason": str(item.get("reason") or ""),
            })
    return {
        "status": status,
        "saved_ids": saved_ids,
        "dropped": dropped,
        "notice": notice,
        "verification_ran": bool(result.get("verification_ran")),
    }


@router.post("/documents/{document_id}/visual-explainer/propose")
def propose_visual_explainer(
    document_id: str,
    body: VisualExplainerProposeRequest | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """図の候補を作る（生成 + 照合）。順序は 権限 → モデル検証 → 日次上限 → builder → 監査。"""
    body = body or VisualExplainerProposeRequest()
    chunks = _ensure_document_editable(document_id, current_user)
    canonical_document_id = _canonical_document_id(chunks, document_id)

    requested_model = str(body.model or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_VISUAL_EXPLAINER, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    consume_daily_quota(
        _visual_explainer_cost_gate,
        user_id=current_user.get("id"),
        limit=int(getattr(get_settings(), "visual_explainer_max_calls_per_day", 20) or 0),
        message=QUOTA_MESSAGE,
    )

    try:
        from core.visual_explainer import builder

        raw = builder.build_and_store_plates(
            canonical_document_id,
            user_id=current_user.get("id"),
            use_findings=bool(body.use_findings),
            model=requested_model,
        )
    except Exception:  # noqa: BLE001 — チャット型と同じ degraded（500 にしない）
        logger.warning("visual explainer: build failed for %s", canonical_document_id, exc_info=True)
        raw = {"status": "failed", "notice": FAILED_NOTICE}
    result = _normalize_builder_result(raw)

    record_review_event(
        AUDIT_ENTITY_ELEMENT_EXPLANATION,
        canonical_document_id,
        "",
        result["status"],
        current_user.get("id"),
        {
            "action": "visual_plate.propose",
            "document_id": canonical_document_id,
            "element_type": ee.ELEMENT_TYPE_DOCUMENT,
            "role": ee.ROLE_VISUAL_PLATE,
            "use_findings": bool(body.use_findings),
            "model": requested_model,
            "saved_ids": result["saved_ids"],
            "saved_plates": len(result["saved_ids"]),
            "dropped_plates": len(result["dropped"]),
            "verification_ran": result["verification_ran"],
        },
    )

    if result["status"] == "skipped":
        raise HTTPException(status_code=422, detail=result["notice"])
    if result["status"] == "failed":
        # なぜ 0 枚になったか（照合で落とした図の題と理由）を失敗の応答にも載せる。
        return {"status": "failed", "notice": result["notice"], "dropped": result["dropped"]}

    payload = _teacher_payload(canonical_document_id)
    payload.update(
        {
            "status": "saved",
            "dropped": result["dropped"],
            # propose はここまで編集ゲートを通っているので編集可。
            "can_edit": True,
            "verification_ran": result["verification_ran"],
        }
    )
    if result["notice"]:
        payload["notice"] = result["notice"]
    return payload


class VisualPlatePatch(BaseModel):
    body: str | None = None
    narration: str | None = None


@router.get("/visual-plates/catalog")
def get_visual_plates_catalog(current_user: dict = Depends(_require_teacher)):
    """絵の部品ライブラリの目録（契約 §1・設計書 §20）。TEACHER 以上・読み取りのみ・LLM 0 回・DB 非アクセス。

    目録は schema / targets / label_vocab と見本の正本（``catalog_samples.json``）から導いた静的な内容で、
    人ごとの値を持たない。``project_for_teacher`` を通しても内容が変わらないことはテストが固定する
    （見本の LaTeX・欄名は射影で書き換わらない）。
    """
    from core.visual_explainer import catalog

    return catalog.build_catalog()


@router.patch("/visual-plates/{plate_id}")
def update_visual_plate(
    plate_id: str,
    patch: VisualPlatePatch,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """説明文・読み上げ原稿を直す（新しい行を作って旧行を superseded に倒す）。

    不在・role 違い・権限なしは同じ 404。新しい行の ID を返す（古い音声は配信されなくなる）。
    """
    if patch.body is None and patch.narration is None:
        raise HTTPException(status_code=422, detail="body または narration を指定してください")
    if patch.narration is not None and len(patch.narration.strip()) > schema.NARRATION_MAX_CHARS:
        raise HTTPException(status_code=422, detail="読み上げ原稿が長すぎます")
    if patch.body is not None and len(patch.body.strip()) > schema.CAPTION_MAX_CHARS:
        raise HTTPException(status_code=422, detail="説明文が長すぎます")
    if not _UUID_RE.match(str(plate_id or "")):
        raise HTTPException(status_code=404, detail=NOT_FOUND)

    session = get_session()
    try:
        existing = store.get_plate(session, plate_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        _ensure_document_editable(str(existing["document_id"]), current_user)
        new_row = store.update_plate_text(
            session,
            plate_id,
            body=patch.body,
            narration=patch.narration,
            user_id=current_user.get("id"),
        )
        if new_row is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        session.commit()
    except ee.ElementExplanationError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    record_review_event(
        AUDIT_ENTITY_ELEMENT_EXPLANATION,
        new_row.get("id", plate_id),
        existing.get("status", ""),
        new_row.get("status", ""),
        current_user.get("id"),
        {
            "action": "visual_plate.edit",
            "document_id": existing.get("document_id"),
            "element_type": existing.get("element_type"),
            "element_id": existing.get("element_id"),
            "kind": existing.get("kind"),
            "role": ee.ROLE_VISUAL_PLATE,
            "superseded_id": plate_id,
            "edited_body": patch.body is not None,
            "edited_narration": patch.narration is not None,
        },
    )

    material = store.document_material_state(str(new_row.get("document_id") or ""))
    stale_ids = projection.stale_plate_ids([new_row], material.get("fingerprint"))
    plate = projection.project_plates_for_teacher([new_row], audio_flags={}, stale_ids=stale_ids)
    return {"plate": plate[0] if plate else None, "superseded_id": plate_id}
