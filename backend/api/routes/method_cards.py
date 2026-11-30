"""手法のカード — 教員向け API（Phase 1・GET のみ）。

設計: ``docs/features/method_cards_design.md`` §11 / §20.3。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する
（admin.router に子ルーターを include しない — Tier 3-17c）。

- ``GET /api/admin/method-cards``             教員  系統 → 族 → 型の一望
  ``{groups: [{group, label, families: [{card_ref, kinds: [card_ref…]}]}]}``（参照に ``available``）
- ``GET /api/admin/method-cards/{card_key}``  教員  カードの DTO。``document_id`` と ``step``
  （``{derivation_id}:{step_id}``）を付けると §6.4 の ``context`` つき（document の閲覧ゲート。不可視と不在は同じ 404）。
  カードが無い（未取込）・語彙に無いキーは 404 ではなく ``available:false`` + 事実文（MC11）。

Phase 2（§21.4・式の手順の型の読み取り）:

- ``POST  /api/admin/documents/{document_id}/method-kinds/propose``  教員・編集  型の読み取り（AI・候補で保存）。
  順は 権限 → モデル検証 → 材料 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。上限超過は 429、LLM 失敗は 200 + 事実文
- ``POST  /api/admin/documents/{document_id}/method-kinds``          教員・編集  教員が手で付ける ``{step, card_key}``（確定で入る）
- ``PATCH /api/admin/method-step-kinds/{reading_id}``                教員・編集  ``{action: approve | dismiss}``。不在・権限なしは同じ 404

カードの編集・確定・凍結は既存のライブラリの API（§11）。DELETE なし（MC9）。LLM を呼ぶのは propose だけ
（``core/method_cards/kind_builder.py`` が唯一の入口）。教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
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
from core.method_cards import projection, readings, resolve, schema, store, vocab
from core.postgres import get_session
from core.schema import AUDIT_ENTITY_METHOD_STEP_KIND
from routes.theory_components import _ensure_document_editable, _ensure_document_viewable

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
    context = projection.build_step_context(material)
    reading = _reading_for_step_ref(canonical, step)
    if reading is not None:
        analysis = _analysis_family((material or {}).get("step", {}).get("operation") if material else "")
        reading_dto = projection.reading_context_dto(reading, analysis or reading.get("analysis_family"))
        if reading_dto is not None:
            context["reading"] = reading_dto
    return context


def _analysis_family(operation) -> str:
    from core.theory_modules.builder import analysis_family_for_operation

    return analysis_family_for_operation(str(operation or ""))


def _reading_for_step_ref(document_id: str, step: str) -> dict | None:
    """手順の参照（``{derivation_id}:{step_id}``）の読み取り。読めなければ ``None``（fail-soft）。"""
    try:
        session = get_session()
        try:
            found = readings.load_step_readings(session, document_id)
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: failed to load step readings", exc_info=True)
        return None
    return found.get(str(step or "").strip())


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


# ---------------------------------------------------------------------------
# Phase 2: 式の手順の型の読み取り（§21.4）
# ---------------------------------------------------------------------------

_method_kind_cost_gate = CostGate()

QUOTA_MESSAGE = "本日の手法の型を読み取る操作の上限に達しました。明日以降に再度お試しください。"
READING_NOT_FOUND = "Method step kind not found"


class MethodKindsProposeRequest(BaseModel):
    model: str | None = None


class MethodKindCreateRequest(BaseModel):
    step: str
    card_key: str


class MethodKindPatch(BaseModel):
    action: str


def _public_reading(row: dict, step_ref: str = "") -> dict:
    """画面に返す行（素材の要約 ``basis``・作成者は返さない。件数・確信度も返さない）。"""
    dto = projection.kind_reading_dto(row, row.get("analysis_family")) or {}
    return {
        "id": row.get("id") or "",
        "step_ref": step_ref,
        "status": row.get("status") or "",
        "status_label": schema.reading_status_label(row.get("status")),
        "family_label": dto.get("family_label") or "",
        "name": dto.get("name") or "",
        "mark": dto.get("mark"),
        "quote": dto.get("quote") or "",
        "family_differs": bool(dto.get("family_differs")),
        "analysis_family_label": dto.get("analysis_family_label") or "",
        "origin_label": schema.reading_origin_label(row.get("origin")),
        "card_ref": resolve.card_ref_for_step("", row.get("analysis_family"), row),
    }


def _record(entity_id: str, action: str, old: str, new: str, user: dict, extra: dict) -> None:
    record_review_event(
        AUDIT_ENTITY_METHOD_STEP_KIND, entity_id, old, new, user.get("id"), {"action": action, **extra}
    )


@router.post("/documents/{document_id}/method-kinds/propose")
def propose_method_kinds(
    document_id: str,
    body: MethodKindsProposeRequest | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """型の読み取り（AI・候補）。順序は 権限 → モデル検証 → 材料 → 日次上限 → 生成 → 保存 → 監査。"""
    body = body or MethodKindsProposeRequest()
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)

    requested_model = str(body.model or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_METHOD_CARDS, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    def _consume() -> None:
        consume_daily_quota(
            _method_kind_cost_gate,
            user_id=current_user.get("id"),
            limit=int(getattr(get_settings(), "method_kind_max_calls_per_day", 20) or 0),
            message=QUOTA_MESSAGE,
        )

    session = get_session()
    try:
        from core.method_cards import kind_builder

        try:
            result = kind_builder.build_and_store_readings(
                session, canonical, user_id=current_user.get("id"), model=requested_model, before_llm=_consume,
            )
            session.commit()
        except HTTPException:
            session.rollback()
            raise
        except Exception:  # noqa: BLE001 — 500 にしない（何も保存しない）
            session.rollback()
            logger.warning("method kinds: build failed for %s", canonical, exc_info=True)
            result = {"status": "failed", "created": [], "dropped": [], "coverage": None,
                      "facts": [schema.FACT_KINDS_LLM_FAILED]}
    finally:
        session.close()

    created = [_public_reading(row) for row in result.get("created") or []]
    _record(
        canonical, "method_step_kind.propose", "", str(result.get("status") or ""), current_user,
        {
            "document_id": canonical,
            "model": requested_model,
            "saved_ids": [r["id"] for r in created],
            "saved_readings": len(created),
            "dropped_readings": len(result.get("dropped") or []),
        },
    )
    return {
        "status": result.get("status"),
        "created": created,
        "coverage": result.get("coverage"),
        "facts": list(result.get("facts") or []),
        "dropped": list(result.get("dropped") or []),
    }


def _family_and_kind_for_card_key(card_key: str) -> tuple[str, str]:
    """``family:x`` / ``kind:a.b`` → ``(族, 型)``。語彙に無ければ 422。"""
    parsed = vocab.parse_card_key(card_key)
    if parsed is not None:
        level, rest = parsed
        if level == vocab.LEVEL_FAMILY and resolve.card_ref_for_family(rest) is not None:
            return rest, ""
        if level == vocab.LEVEL_KIND:
            row = vocab.kind_row(rest)
            if row is not None:
                return row[1], row[0]
    raise HTTPException(status_code=422, detail="card_key は family:… か kind:… の、語彙にあるキーにしてください。")


@router.post("/documents/{document_id}/method-kinds", status_code=201)
def create_method_kind(
    document_id: str,
    body: MethodKindCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員が手で型（または族）を付ける。確定で入り、前の生きている読み取りは superseded に倒す。"""
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)
    parsed = store.parse_step_ref(body.step)
    if parsed is None:
        raise HTTPException(status_code=422, detail="step は {derivation_id}:{step_id} の形で指定してください。")
    family, kind_key = _family_and_kind_for_card_key(body.card_key)
    session = get_session()
    try:
        step_row = readings.find_live_step(session, canonical, parsed[0], parsed[1])
        if step_row is None:
            raise HTTPException(status_code=404, detail="Derivation step not found")
        try:
            row = readings.set_by_teacher(
                session, document_id=canonical, step_id=step_row["id"], family=family, kind_key=kind_key,
                analysis_family=_analysis_family(step_row.get("operation")), actor_id=current_user.get("id"),
            )
            session.commit()
        except readings.ReadingStateError as exc:
            session.rollback()
            raise HTTPException(status_code=422, detail=str(exc))
    finally:
        session.close()
    _record(row["id"], "method_step_kind.create", "", row["status"], current_user,
            {"document_id": canonical, "card_key": body.card_key})
    return {"reading": _public_reading(row, str(body.step or "").strip())}


@router.patch("/method-step-kinds/{reading_id}")
def patch_method_kind(
    reading_id: str,
    body: MethodKindPatch,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """確定・見送り。不在・権限なしは同じ 404（行の document の編集権限で判定する）。"""
    if body.action not in schema.READING_ACTIONS:
        raise HTTPException(status_code=422, detail="action は approve か dismiss です。")
    session = get_session()
    try:
        row = readings.get(session, reading_id)
        if row is None:
            raise HTTPException(status_code=404, detail=READING_NOT_FOUND)
        try:
            _ensure_document_editable(row["document_id"], current_user)
        except HTTPException as exc:
            if exc.status_code in (403, 404):
                raise HTTPException(status_code=404, detail=READING_NOT_FOUND)
            raise
        try:
            new = readings.decide(session, reading_id=row["id"], action=body.action, actor_id=current_user.get("id"))
            session.commit()
        except readings.ReadingStateError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail=str(exc))
    finally:
        session.close()
    _record(new["id"], f"method_step_kind.{body.action}", row["status"], new["status"], current_user,
            {"document_id": row["document_id"]})
    return {"reading": _public_reading(new)}
