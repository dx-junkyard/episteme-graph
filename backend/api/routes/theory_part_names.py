"""理論モジュールの部品の短い名前 — 教員向け API。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する
（admin.router に子ルーターを include しない — Tier 3-17c）。

- ``POST  /api/admin/documents/{document_id}/theory-modules/names/propose``  教員・編集
  名前の候補を作る（素材が無ければ AI を呼ばず 200 + 事実文。日次上限 ``theory_part_names_max_calls_per_day``・
  超過は 429。LLM 失敗は 200 + 事実文）
- ``POST  /api/admin/documents/{document_id}/theory-modules/names``          教員・編集
  教員が白紙から名前を付ける（``{part_key, name}``。origin=teacher・approved）
- ``PATCH /api/admin/theory-part-names/{name_id}``                           教員・編集
  ``{action: approve | dismiss | rename, name?}``。不在・権限なしは 404

DELETE ルートは作らない（PN5）。教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dependencies import _require_teacher
from display_route import TeacherDisplayRoute
from quota import consume_daily_quota
from services import record_review_event
from core import llm_policy
from core.config import get_settings
from core.llm_worker.cost_gate import CostGate
from core.postgres import get_session
from core.schema import AUDIT_ENTITY_THEORY_PART_NAME
from core.theory_part_names import schema, store
from routes.theory_components import (
    _ensure_document_editable,
    build_paper_layer_for_document,
    build_theory_modules_for_document,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["theory-part-names"], route_class=TeacherDisplayRoute)

_theory_part_names_cost_gate = CostGate()

QUOTA_MESSAGE = "本日の部品の名前を作る操作の上限に達しました。明日以降に再度お試しください。"
NOT_FOUND = "Theory part name not found"


class PartNamesProposeRequest(BaseModel):
    model: str | None = None
    language: str | None = None


class PartNameCreateRequest(BaseModel):
    part_key: str
    name: str


class PartNamePatch(BaseModel):
    action: str
    name: str | None = None


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    for chunk in chunks or []:
        if chunk.get("document_id"):
            return str(chunk["document_id"])
    return fallback


def _public(row: dict) -> dict:
    """画面に返す行（素材の要約 ``basis`` は返さない）。"""
    return {
        "id": row["id"],
        "part_key": row["part_key"],
        "part_kind": row["part_kind"],
        "name": row["name"],
        "status": row["status"],
        "origin": row["origin"],
    }


def _record(entity_id: str, action: str, old: str, new: str, user: dict, extra: dict) -> None:
    record_review_event(
        AUDIT_ENTITY_THEORY_PART_NAME, entity_id, old, new, user.get("id"), {"action": action, **extra}
    )


@router.post("/documents/{document_id}/theory-modules/names/propose")
def propose_part_names(
    document_id: str,
    body: PartNamesProposeRequest | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """名前の候補を作る。順序は 権限 → モデル検証 → 素材 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。"""
    body = body or PartNamesProposeRequest()
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)

    requested_model = str(body.model or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_THEORY_PART_NAMES, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)
    language = str(body.language or "ja").strip().lower()
    if language not in ("ja", "en"):
        raise HTTPException(status_code=422, detail="language は ja か en にしてください。")

    dto = build_theory_modules_for_document(canonical)
    try:
        paper = (build_paper_layer_for_document(canonical) or {}).get("paper") or {}
    except Exception:  # noqa: BLE001 — 文脈が取れなくても名前は作れる
        logger.debug("theory part names: paper layer unavailable for %s", canonical, exc_info=True)
        paper = {}

    def _consume() -> None:
        consume_daily_quota(
            _theory_part_names_cost_gate,
            user_id=current_user.get("id"),
            limit=int(getattr(get_settings(), "theory_part_names_max_calls_per_day", 20) or 0),
            message=QUOTA_MESSAGE,
        )

    session = get_session()
    try:
        from core.theory_part_names import builder

        try:
            result = builder.build_and_store_names(
                session, canonical, dto=dto, paper=paper, user_id=current_user.get("id"),
                model=requested_model, language=language, before_llm=_consume,
            )
            session.commit()
        except HTTPException:
            session.rollback()
            raise
        except Exception:  # noqa: BLE001 — チャット型と同じ degraded（500 にしない）
            session.rollback()
            logger.warning("theory part names: build failed for %s", canonical, exc_info=True)
            result = {"status": "failed", "created": [], "dropped": [], "skipped_facts": [],
                      "facts": [schema.FACT_LLM_FAILED]}
    finally:
        session.close()

    created = [_public(r) for r in result.get("created") or []]
    _record(
        canonical, "theory_part_name.propose", "", str(result.get("status") or ""), current_user,
        {
            "document_id": canonical,
            "model": requested_model,
            "saved_ids": [r["id"] for r in created],
            "saved_names": len(created),
            "dropped_names": len(result.get("dropped") or []),
        },
    )
    return {
        "status": result.get("status"),
        "created": created,
        "skipped_facts": list(result.get("skipped_facts") or []),
        "facts": list(result.get("facts") or []),
        "dropped": list(result.get("dropped") or []),
    }


@router.post("/documents/{document_id}/theory-modules/names", status_code=201)
def create_part_name(
    document_id: str,
    body: PartNameCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員が白紙から名前を付ける（origin=teacher・approved）。"""
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)
    key = str(body.part_key or "").strip()
    kind = _kind_of_key(key)
    session = get_session()
    try:
        try:
            row = store.create_by_teacher(
                session, document_id=canonical, part_key=key, part_kind=kind, name=body.name,
                actor_id=current_user.get("id"),
            )
            session.commit()
        except store.PartNameStateError as exc:
            session.rollback()
            raise HTTPException(status_code=422, detail=str(exc))
    finally:
        session.close()
    _record(row["id"], "theory_part_name.create", "", row["status"], current_user,
            {"document_id": canonical, "part_key": key})
    return {"name": _public(row)}


def _kind_of_key(part_key: str) -> str:
    if part_key.startswith(schema.BUS_KEY_PREFIX):
        return schema.KIND_BUS
    if part_key.startswith(schema.SINK_KEY_PREFIX):
        return schema.KIND_SINK
    return schema.KIND_MODULE


@router.patch("/theory-part-names/{name_id}")
def patch_part_name(
    name_id: str,
    body: PartNamePatch,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """確定・見送り・直す。不在・権限なしは 404（行の document の編集権限で判定する）。"""
    if body.action not in schema.ACTIONS:
        raise HTTPException(status_code=422, detail="action は approve / dismiss / rename のどれかです。")
    session = get_session()
    try:
        row = store.get(session, name_id)
        if row is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        _ensure_document_editable(row["document_id"], current_user)  # 権限なしも 404
        actor = current_user.get("id")
        try:
            if body.action == schema.ACTION_APPROVE:
                new = store.approve(session, name_id=row["id"], actor_id=actor)
            elif body.action == schema.ACTION_DISMISS:
                new = store.dismiss(session, name_id=row["id"], actor_id=actor)
            else:
                new = store.rename(session, name_id=row["id"], name=body.name or "", actor_id=actor)
            session.commit()
        except store.PartNameStateError as exc:
            session.rollback()
            raise HTTPException(status_code=409 if row["status"] not in schema.LIVE_STATUSES else 422,
                                detail=str(exc))
    finally:
        session.close()
    _record(new["id"], f"theory_part_name.{body.action}", row["status"], new["status"], current_user,
            {"document_id": row["document_id"], "part_key": row["part_key"], "previous_id": row["id"]})
    return {"name": _public(new)}
