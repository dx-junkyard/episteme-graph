"""作業台（Workbench）API — 利用者が自分の枠・部品を立て、コーパスにぶつけて鍛える場。

正本: ``docs/features/workbench_design.md``（WB1〜WB8・§5 API・§6 当てはまり）。
実パスは ``/api/me/workbench/...``（main.py が ``me_router`` を直接 include する）。

- **全ロール・本人のみ（WB1 / WB-O2）**: 依存は ``_get_current_user``。枠・部品・置き方・
  記録・指摘は ``owner_id == 本人`` を SQL の中で要求し、他人の行は存在を明かさず 404。
- **読める論文の中でだけ働く（WB3）**: 論文を扱う全経路が ``services.list_visible_document_ids``
  の集合を store / fit に**必須引数**で渡す。
- **数は本人に見せる（WB6 / WB-O4）**: 置けた・はみ出した・増減の数をそのまま返すため、
  このルーターは ``LearnerDisplayRoute`` を**付けない**（表示投影は ``count`` 等の数のキーを
  落とす）。代わりに内部 ID を表示に使わない — 論文は題、ノードは本人が付けた名前で返す
  （id は操作の宛先としてだけ返す）。対象外の理由は
  ``tests/test_display_projection_guardrails.py::EXCLUDED_ROUTE_MODULES`` に書いてある。
- **消さない（WB7）**: DELETE メソッドは無い。
- **AI を呼ぶ 2 本（§7）**: ``POST /frames/{id}/challenges``（反例役・``workbench:counterexample``）と
  ``POST /frames/{id}/rival``（対立する枠・``workbench:rival_frame``）。どちらも 1 回の呼び出しで、
  日次上限（``WORKBENCH_CHALLENGE_MAX_CALLS_PER_DAY`` / ``WORKBENCH_RIVAL_MAX_CALLS_PER_DAY``）は
  422 になり得る検査の後・LLM の前で消費する。LLM 関数はこのモジュールの
  ``generate_text_with_structured_output`` を core へ注入する（テストはここを差し替える）。
  呼び出しの失敗は 200 + ``available: false`` + 事実文で、指摘ゼロの成功と区別する。
- **AI が作った対立する枠は読み取りと退きだけ（WB4）**: ``origin='ai_rival'`` の枠へのノードの
  追加・変更、置き方の変更、題・問い・範囲の変更は 409。本人の枠へ写す API は作らない。
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text as sa_text

from dependencies import _get_current_user
from quota import consume_daily_quota
from routes.admin import _accept_material_source, _uploaded_source_kind
from services import list_visible_document_ids, record_review_event

from core.config import get_settings
from core.llm import generate_text_with_structured_output
from core.llm_worker.cost_gate import CostGate
from core.postgres import get_session as _pg_session
from core.workbench import challenger as wb_challenger
from core.workbench import compare as wb_compare
from core.workbench import fit as wb_fit
from core.workbench import material as wb_material
from core.workbench import rival as wb_rival
from core.workbench import schema, share as wb_share, store

logger = logging.getLogger(__name__)

me_router = APIRouter(prefix="/api/me/workbench", tags=["Workbench"])

#: 論文の取り込みの日次上限（本人キー・``WORKBENCH_UPLOAD_MAX_PER_DAY``）。
_upload_gate = CostGate()
#: 反例役の日次上限（本人キー・``WORKBENCH_CHALLENGE_MAX_CALLS_PER_DAY``）。
_challenge_gate = CostGate()
#: 対立する枠の日次上限（本人キー・``WORKBENCH_RIVAL_MAX_CALLS_PER_DAY``）。
_rival_gate = CostGate()

_NOT_FOUND = "対象が見つかりません。"
_UPLOAD_QUOTA_MESSAGE = "本日の論文の取り込み回数の上限に達しました。明日以降にもう一度お試しください。"
_CHALLENGE_QUOTA_MESSAGE = "本日の「反例を探す」の上限に達しました。明日以降にもう一度お試しください。"
_RIVAL_QUOTA_MESSAGE = "本日の「対立する枠を作る」の上限に達しました。明日以降にもう一度お試しください。"


# ---------------------------------------------------------------------------
# リクエスト
# ---------------------------------------------------------------------------


class FrameCreateRequest(BaseModel):
    title: str = ""
    question: str = ""
    scope_mode: Literal["all_visible", "selected"] = "all_visible"
    scope_document_ids: list[str] = Field(default_factory=list)


class FrameUpdateRequest(BaseModel):
    title: str | None = None
    question: str | None = None
    scope_mode: Literal["all_visible", "selected"] | None = None
    scope_document_ids: list[str] | None = None
    status: Literal["active", "archived"] | None = None


class NodeCreateRequest(BaseModel):
    kind: Literal["axis", "region", "concept"]
    label: str
    description: str = ""
    parent_id: str | None = None
    order_index: int | None = None


class NodeUpdateRequest(BaseModel):
    kind: Literal["axis", "region", "concept"] | None = None
    label: str | None = None
    description: str | None = None
    parent_id: str | None = None
    clear_parent: bool = False
    order_index: int | None = None
    status: Literal["active", "retired"] | None = None


class PlacementRequest(BaseModel):
    action: Literal["place", "confirm", "overflow", "reject", "release"]
    node_id: str | None = None
    note: str | None = None


class ChallengeResponseRequest(BaseModel):
    status: Literal["addressed", "dismissed"]
    response_note: str = ""


class PartCreateRequest(BaseModel):
    layer: Literal["term", "equation", "procedure", "assumption", "verification"]
    name: str
    statement: str = ""
    interface: dict[str, Any] = Field(default_factory=dict)
    status: Literal["draft", "active"] = "draft"


class PartUpdateRequest(BaseModel):
    layer: Literal["term", "equation", "procedure", "assumption", "verification"] | None = None
    name: str | None = None
    statement: str | None = None
    interface: dict[str, Any] | None = None
    status: Literal["draft", "active", "retired"] | None = None


class InstanceCreateRequest(BaseModel):
    document_id: str
    element_type: Literal["equation", "theory_claim", "theory_component", "theory_module", "passage"]
    element_id: str = ""
    symbol_map: dict[str, str] = Field(default_factory=dict)
    quote: str = ""
    note: str = ""


# ---------------------------------------------------------------------------
# 共通
# ---------------------------------------------------------------------------


def _uid(current_user: dict) -> str:
    return str(current_user.get("id") or "")


def _visible(user_id: str) -> list[str]:
    try:
        return store.allowed_set(list_visible_document_ids(user_id))
    except Exception:  # noqa: BLE001 — 解決できなければ何も見えない（fail-closed）
        logger.debug("workbench: visible documents unavailable", exc_info=True)
        return []


def _session():
    return _pg_session()


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=_NOT_FOUND)


def _state_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


def _document_titles(session: Any, document_ids: list[str], visible: list[str]) -> dict[str, str]:
    """読める論文だけの題（題が無ければファイル名）。読めない論文は鍵ごと現れない。"""
    ids = sorted(set(document_ids) & set(visible))
    if not ids:
        return {}
    rows = session.execute(
        sa_text(
            "SELECT id::text, COALESCE(NULLIF(BTRIM(title), ''), filename, '') "
            "FROM documents WHERE id::text = ANY(CAST(:ids AS text[]))"
        ),
        {"ids": ids},
    ).fetchall()
    return {str(r[0]): str(r[1] or "") for r in rows or []}


def _doc_items(ids: list[str], titles: dict[str, str]) -> list[dict]:
    """論文 id の並びを ``[{document_id, title}]`` に（読めない論文は落とす）。"""
    return [{"document_id": d, "title": titles[d]} for d in ids if d in titles]


def _frame_dto(frame: dict) -> dict:
    return {
        "id": frame["id"],
        "title": frame.get("title") or "",
        "question": frame.get("question") or "",
        "scope_mode": frame.get("scope_mode"),
        "scope_document_ids": list(frame.get("scope_document_ids") or []),
        "status": frame.get("status"),
        "revision": int(frame.get("revision") or 0),
        "origin": frame.get("origin"),
        "rival_of_frame_id": frame.get("rival_of_frame_id"),
        "created_at": frame.get("created_at"),
        "updated_at": frame.get("updated_at"),
    }


def _node_dto(node: dict) -> dict:
    return {
        "id": node["id"],
        "kind": node.get("kind"),
        "kind_label": schema.WORKBENCH_NODE_KIND_LABELS.get(node.get("kind"), ""),
        "label": node.get("label") or "",
        "description": node.get("description") or "",
        "parent_id": node.get("parent_id"),
        "order_index": int(node.get("order_index") or 0),
        "status": node.get("status"),
        "created_at": node.get("created_at"),
        "updated_at": node.get("updated_at"),
    }


def _placement_dto(row: dict, titles: dict[str, str], node_labels: dict[str, str]) -> dict | None:
    doc = row.get("document_id")
    if doc not in titles:
        return None
    node_id = row.get("node_id")
    if row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
        node_id = None
    return {
        "document_id": doc,
        "title": titles[doc],
        "node_id": node_id,
        "node_label": node_labels.get(node_id or "", ""),
        "source": row.get("source"),
        "source_label": schema.WORKBENCH_PLACEMENT_SOURCE_LABELS.get(row.get("source"), ""),
        "status": row.get("status"),
        "nearness": row.get("nearness"),
        "nearness_label": schema.WORKBENCH_NEARNESS_LABELS.get(row.get("nearness") or "", ""),
        "note": row.get("note") or "",
        "frame_revision": int(row.get("frame_revision") or 0),
        "updated_at": row.get("updated_at"),
    }


def _fit_dto(fit: dict | None, titles: dict[str, str], node_labels: dict[str, str]) -> dict | None:
    if not fit:
        return None
    detail = fit.get("detail") or {}
    nodes = [
        {"node_id": nid, "label": node_labels.get(nid, ""), "documents": _doc_items(docs or [], titles)}
        for nid, docs in (detail.get("nodes") or {}).items()
    ]
    return {
        "id": fit.get("id"),
        "frame_revision": int(fit.get("frame_revision") or 0),
        "computed_at": fit.get("computed_at"),
        "placed_count": int(fit.get("placed_count") or 0),
        "overflow_count": int(fit.get("overflow_count") or 0),
        "available": bool(detail.get("available", True)),
        "facts": list(detail.get("facts") or []),
        "nodes": nodes,
        "overflow": _doc_items(detail.get("overflow") or [], titles),
        "not_counted": _doc_items(detail.get("not_counted") or [], titles),
    }


def _fit_document_ids(fit: dict | None) -> list[str]:
    detail = (fit or {}).get("detail") or {}
    ids: list[str] = []
    for docs in (detail.get("nodes") or {}).values():
        ids.extend(docs or [])
    for key in ("overflow", "not_counted"):
        ids.extend(detail.get(key) or [])
    return [str(d) for d in ids]


def _challenge_dto(row: dict, titles: dict[str, str]) -> dict:
    doc = row.get("document_id")
    detail_kind, body = schema.split_counterexample_kind(row.get("statement") or "")
    return {
        "id": row["id"],
        "kind": row.get("kind"),
        "detail_kind": detail_kind,
        "detail_kind_label": schema.WORKBENCH_COUNTEREXAMPLE_KIND_LABELS.get(detail_kind or "", ""),
        "statement_body": body,
        "document_id": doc if doc in titles else None,
        "document_title": titles.get(doc or "", ""),
        "statement": row.get("statement") or "",
        "evidence_quote": row.get("evidence_quote") or "",
        "status": row.get("status"),
        "status_label": schema.WORKBENCH_CHALLENGE_STATUS_LABELS.get(row.get("status"), ""),
        "response_note": row.get("response_note") or "",
        "frame_revision": int(row.get("frame_revision") or 0),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _part_dto(part: dict, instances: list[dict] | None = None, titles: dict[str, str] | None = None) -> dict:
    titles = titles or {}
    return {
        "id": part["id"],
        "layer": part.get("layer"),
        "layer_label": schema.WORKBENCH_PART_LAYER_LABELS.get(part.get("layer"), ""),
        "name": part.get("name") or "",
        "statement": part.get("statement") or "",
        "interface": part.get("interface") or {},
        "status": part.get("status"),
        "shared": bool(part.get("shared_entry_id")),
        "shared_at": part.get("shared_at"),
        "created_at": part.get("created_at"),
        "updated_at": part.get("updated_at"),
        "instances": [
            {
                "id": i["id"],
                "document_id": i.get("document_id"),
                "document_title": titles.get(i.get("document_id") or "", ""),
                "element_type": i.get("element_type"),
                "element_id": i.get("element_id") or "",
                "symbol_map": [{"symbol": k, "meaning": v} for k, v in (i.get("symbol_map") or {}).items()],
                "quote": i.get("quote") or "",
                "note": i.get("note") or "",
                "created_at": i.get("created_at"),
            }
            for i in (instances or [])
        ],
    }


def _frame_detail(session: Any, user_id: str, frame: dict, visible: list[str]) -> dict:
    nodes = store.list_nodes(session, owner_id=user_id, frame_id=frame["id"])
    node_labels = {n["id"]: n.get("label") or "" for n in nodes}
    placements = store.list_placements(session, owner_id=user_id, frame_id=frame["id"], allowed_document_ids=visible)
    fits = store.list_fits(session, owner_id=user_id, frame_id=frame["id"], limit=2)
    challenges = store.list_challenges(session, owner_id=user_id, frame_id=frame["id"])
    scope_docs = wb_fit.scope_documents(frame, visible)
    doc_ids = list(scope_docs)
    doc_ids += [p["document_id"] for p in placements]
    for fit in fits:
        doc_ids += _fit_document_ids(fit)
    doc_ids += [c["document_id"] for c in challenges if c.get("document_id")]
    titles = _document_titles(session, doc_ids, visible)
    latest = fits[0] if fits else None
    stale = bool(latest) and int(latest.get("frame_revision") or 0) < int(frame.get("revision") or 0)
    return {
        "frame": _frame_dto(frame),
        "scope_documents": _doc_items(scope_docs, titles),
        "nodes": [_node_dto(n) for n in nodes],
        "placements": [d for d in (_placement_dto(p, titles, node_labels) for p in placements) if d],
        "fits": [_fit_dto(f, titles, node_labels) for f in fits],
        "fit_is_stale": stale,
        "stale_fact": schema.FACT_STALE_FIT if stale else "",
        "challenges": [
            _challenge_dto(c, titles) for c in challenges if c.get("status") == schema.CHALLENGE_STATUS_OPEN
        ],
    }


def _require_frame(session: Any, user_id: str, frame_id: str) -> dict:
    frame = store.get_frame(session, owner_id=user_id, frame_id=frame_id)
    if frame is None:
        raise _not_found()
    return frame


def _is_rival(frame: dict | None) -> bool:
    return (frame or {}).get("origin") == schema.FRAME_ORIGIN_AI_RIVAL


def _rival_read_only() -> HTTPException:
    return HTTPException(status_code=409, detail=schema.FACT_RIVAL_READ_ONLY)


def _require_own_editable_frame(session: Any, user_id: str, frame_id: str) -> dict:
    """本人の枠であること（404）+ AI が作った対立する枠ではないこと（409・WB4）。"""
    frame = _require_frame(session, user_id, frame_id)
    if _is_rival(frame):
        raise _rival_read_only()
    return frame


def _compare_payload(session: Any, user_id: str, frame_a: dict, frame_b: dict, visible: list[str]) -> dict:
    """2 つの枠を両者の範囲の積 ∩ 読める論文で並べる（``GET /compare`` と同じ形）。"""
    result = wb_compare.compare_frames(
        scope_a=wb_fit.scope_documents(frame_a, visible),
        scope_b=wb_fit.scope_documents(frame_b, visible),
        placements_a=store.list_placements(
            session, owner_id=user_id, frame_id=frame_a["id"], allowed_document_ids=visible
        ),
        placements_b=store.list_placements(
            session, owner_id=user_id, frame_id=frame_b["id"], allowed_document_ids=visible
        ),
    )
    titles = _document_titles(session, result["common_document_ids"], visible)

    def _side(frame: dict, side: dict) -> dict:
        return {
            "frame_id": frame["id"],
            "title": frame.get("title") or "",
            "placed_count": side["placed_count"],
            "overflow_count": side["overflow_count"],
            "placed": _doc_items(side["placed_document_ids"], titles),
            "overflow": _doc_items(side["overflow_document_ids"], titles),
        }

    return {
        "common_documents": _doc_items(result["common_document_ids"], titles),
        "a": _side(frame_a, result["a"]),
        "b": _side(frame_b, result["b"]),
        "only_a_placed": _doc_items(result["only_a_placed"], titles),
        "only_b_placed": _doc_items(result["only_b_placed"], titles),
        "both_overflow": _doc_items(result["both_overflow"], titles),
        "undetermined": _doc_items(result["undetermined"], titles),
    }


def _ai_material(session: Any, user_id: str, frame: dict, visible: list[str]) -> dict:
    """AI に渡す素材表（読める論文だけ・題は ``_document_titles`` で解決）。"""
    nodes = store.list_nodes(session, owner_id=user_id, frame_id=frame["id"], include_retired=False)
    placements = store.list_placements(session, owner_id=user_id, frame_id=frame["id"], allowed_document_ids=visible)
    scope_docs = wb_fit.scope_documents(frame, visible)
    titles = _document_titles(session, scope_docs, visible)
    return wb_material.build_material(
        session,
        frame=frame,
        nodes=nodes,
        placements=placements,
        titles=titles,
        allowed_document_ids=visible,
        thesis_loader=wb_material.default_thesis_loader,
    )


def _record_audit(**kwargs: Any) -> None:
    record_review_event(
        kwargs.get("entity_type", ""),
        kwargs.get("entity_id", ""),
        kwargs.get("old_status", ""),
        kwargs.get("new_status", ""),
        kwargs.get("actor_id"),
        kwargs.get("metadata") or {},
    )


# ---------------------------------------------------------------------------
# 枠
# ---------------------------------------------------------------------------


@me_router.get("/frames")
def list_workbench_frames(current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        frames = store.list_frames(session, owner_id=user_id)
    finally:
        session.close()
    return {"frames": [_frame_dto(f) for f in frames]}


@me_router.post("/frames", status_code=201)
def create_workbench_frame(body: FrameCreateRequest, current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    scope_ids = sorted(set(store.allowed_set(body.scope_document_ids)) & set(visible))
    session = _session()
    try:
        try:
            frame = store.create_frame(
                session,
                owner_id=user_id,
                title=body.title,
                question=body.question,
                scope_mode=body.scope_mode,
                scope_document_ids=scope_ids,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        session.commit()
        return _frame_detail(session, user_id, frame, visible)
    finally:
        session.close()


@me_router.get("/frames/{frame_id}")
def get_workbench_frame(frame_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        frame = _require_frame(session, user_id, frame_id)
        return _frame_detail(session, user_id, frame, visible)
    finally:
        session.close()


@me_router.patch("/frames/{frame_id}")
def update_workbench_frame(
    frame_id: str, body: FrameUpdateRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    scope_ids = None
    if body.scope_document_ids is not None:
        scope_ids = sorted(set(store.allowed_set(body.scope_document_ids)) & set(visible))
    session = _session()
    try:
        current = _require_frame(session, user_id, frame_id)
        edits_content = any(
            value is not None
            for value in (body.title, body.question, body.scope_mode, body.scope_document_ids)
        )
        if _is_rival(current) and edits_content:
            # AI が作った対立する枠は「しまう / 戻す」（status）だけ受け付ける（WB4）。
            raise _rival_read_only()
        try:
            frame = store.update_frame(
                session,
                owner_id=user_id,
                frame_id=frame_id,
                title=body.title,
                question=body.question,
                scope_mode=body.scope_mode,
                scope_document_ids=scope_ids,
                status=body.status,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if frame is None:
            session.rollback()
            raise _not_found()
        session.commit()
        return _frame_detail(session, user_id, frame, visible)
    finally:
        session.close()


@me_router.post("/frames/{frame_id}/nodes", status_code=201)
def create_workbench_node(
    frame_id: str, body: NodeCreateRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        _require_own_editable_frame(session, user_id, frame_id)
        try:
            node = store.create_node(
                session,
                owner_id=user_id,
                frame_id=frame_id,
                kind=body.kind,
                label=body.label,
                description=body.description,
                parent_id=body.parent_id,
                order_index=body.order_index,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if node is None:
            session.rollback()
            raise _not_found()
        frame = store.get_frame(session, owner_id=user_id, frame_id=frame_id)
        session.commit()
        return {"node": _node_dto(node), "frame_revision": int((frame or {}).get("revision") or 0)}
    finally:
        session.close()


@me_router.patch("/frames/{frame_id}/nodes/{node_id}")
def update_workbench_node(
    frame_id: str, node_id: str, body: NodeUpdateRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    kwargs: dict[str, Any] = {
        "label": body.label,
        "description": body.description,
        "kind": body.kind,
        "order_index": body.order_index,
        "status": body.status,
    }
    if body.clear_parent:
        kwargs["parent_id"] = None
    elif body.parent_id is not None:
        kwargs["parent_id"] = body.parent_id
    session = _session()
    try:
        _require_own_editable_frame(session, user_id, frame_id)
        try:
            node = store.update_node(session, owner_id=user_id, frame_id=frame_id, node_id=node_id, **kwargs)
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if node is None:
            session.rollback()
            raise _not_found()
        frame = store.get_frame(session, owner_id=user_id, frame_id=frame_id)
        session.commit()
        return {"node": _node_dto(node), "frame_revision": int((frame or {}).get("revision") or 0)}
    finally:
        session.close()


@me_router.post("/frames/{frame_id}/fit")
def compute_workbench_fit(frame_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """当てはまりを計算する（§6）。記録を 1 行足して結果を返す（埋め込みの上限・障害は 200 + 事実文）。"""
    user_id = _uid(current_user)
    visible = _visible(user_id)
    limit = int(getattr(get_settings(), "workbench_fit_max_calls_per_day", 30) or 0)
    session = _session()
    try:
        try:
            result = wb_fit.compute_fit(
                session, owner_id=user_id, frame_id=frame_id, allowed_document_ids=visible, daily_limit=limit
            )
        except Exception:
            session.rollback()
            raise
        if result is None:
            session.rollback()
            raise _not_found()
        session.commit()
        nodes = store.list_nodes(session, owner_id=user_id, frame_id=frame_id)
        node_labels = {n["id"]: n.get("label") or "" for n in nodes}
        diff = result["diff"]
        doc_ids = _fit_document_ids(result["fit"]) + _fit_document_ids(result.get("previous_fit"))
        doc_ids += list(diff["newly_placed"]) + list(diff["newly_overflow"])
        titles = _document_titles(session, doc_ids, visible)
        previous = result.get("previous_fit")
        return {
            "available": result["available"],
            "facts": result["facts"],
            "frame_revision": result["frame_revision"],
            "fit": _fit_dto(result["fit"], titles, node_labels),
            "previous_fit": _fit_dto(previous, titles, node_labels),
            "diff": {
                "has_previous": diff["has_previous"],
                "placed_change": (
                    int(result["fit"]["placed_count"]) - int(previous["placed_count"]) if previous else None
                ),
                "overflow_change": (
                    int(result["fit"]["overflow_count"]) - int(previous["overflow_count"]) if previous else None
                ),
                "newly_placed": _doc_items(diff["newly_placed"], titles),
                "newly_overflow": _doc_items(diff["newly_overflow"], titles),
            },
        }
    finally:
        session.close()


@me_router.put("/frames/{frame_id}/placements/{document_id}")
def put_workbench_placement(
    frame_id: str, document_id: str, body: PlacementRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        _require_own_editable_frame(session, user_id, frame_id)
        try:
            row = store.set_self_placement(
                session,
                owner_id=user_id,
                frame_id=frame_id,
                document_id=document_id,
                action=body.action,
                node_id=body.node_id,
                note=body.note,
                allowed_document_ids=visible,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if row is None:
            session.rollback()
            raise _not_found()
        session.commit()
        nodes = store.list_nodes(session, owner_id=user_id, frame_id=frame_id)
        titles = _document_titles(session, [row["document_id"]], visible)
        return {"placement": _placement_dto(row, titles, {n["id"]: n.get("label") or "" for n in nodes})}
    finally:
        session.close()


@me_router.get("/frames/{frame_id}/compare")
def compare_workbench_frames(
    frame_id: str, other: str = Query(...), current_user: dict = Depends(_get_current_user)
) -> dict:
    """2 つの枠を同じ論文の集合（両者の範囲の積 ∩ 読める論文）で並べる（LLM なし）。"""
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        frame_a = _require_frame(session, user_id, frame_id)
        frame_b = _require_frame(session, user_id, other)
        return _compare_payload(session, user_id, frame_a, frame_b, visible)
    finally:
        session.close()


@me_router.post("/frames/{frame_id}/challenges")
def request_workbench_challenges(frame_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """AI に反例を探させる（§7・1 回の呼び出し・``workbench:counterexample``）。

    順序: 本人の枠（404）→ 生きたノード・範囲の論文がある（422）→ 日次上限を消費（429）→ LLM。
    呼び出しの失敗は 200 + ``available: false`` + 事実文（指摘ゼロの成功と区別する）。
    """
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        frame = _require_frame(session, user_id, frame_id)
        live_nodes = store.list_nodes(session, owner_id=user_id, frame_id=frame["id"], include_retired=False)
        if not live_nodes:
            raise HTTPException(status_code=422, detail=schema.FACT_NO_NODES_FOR_CHALLENGE)
        material = _ai_material(session, user_id, frame, visible)
        if not material["documents"]:
            raise HTTPException(status_code=422, detail=schema.FACT_NO_DOCUMENTS)
        consume_daily_quota(
            _challenge_gate,
            user_id=user_id,
            limit=int(getattr(get_settings(), "workbench_challenge_max_calls_per_day", 20) or 0),
            message=_CHALLENGE_QUOTA_MESSAGE,
        )
        try:
            result = wb_challenger.run_counterexample(
                session,
                owner_id=user_id,
                frame=frame,
                material=material,
                allowed_document_ids=visible,
                structured_fn=generate_text_with_structured_output,
            )
        except Exception:
            session.rollback()
            raise
        session.commit()
        doc_ids = [c["document_id"] for c in result["challenges"] if c.get("document_id")]
        titles = _document_titles(session, doc_ids, visible)
        return {
            "available": bool(result["available"]),
            "facts": list(result["facts"]),
            "challenges": [
                {**_challenge_dto(c, titles), "title": titles.get(c.get("document_id") or "", "")}
                for c in result["challenges"]
            ],
            "dropped": bool(result["dropped"]),
        }
    finally:
        session.close()


@me_router.post("/frames/{frame_id}/rival")
def request_workbench_rival(frame_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """AI に対立する枠を作らせる（§7・1 回の呼び出し・``workbench:rival_frame``）。

    ``origin='ai_rival'`` の枠として保存し（範囲は元の枠と同じ）、当てはまりを計算して元の枠と
    並べて返す。本人の枠には書かない（WB4）。順序: 本人の枠（404）→ 範囲の論文がある（422）→
    日次上限を消費（429）→ LLM。呼び出しの失敗は 200 + ``available: false`` + 事実文。
    """
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        frame = _require_frame(session, user_id, frame_id)
        material = _ai_material(session, user_id, frame, visible)
        if not material["documents"]:
            raise HTTPException(status_code=422, detail=schema.FACT_NO_DOCUMENTS)
        consume_daily_quota(
            _rival_gate,
            user_id=user_id,
            limit=int(getattr(get_settings(), "workbench_rival_max_calls_per_day", 10) or 0),
            message=_RIVAL_QUOTA_MESSAGE,
        )
        try:
            result = wb_rival.run_rival(
                session,
                owner_id=user_id,
                frame=frame,
                material=material,
                allowed_document_ids=visible,
                structured_fn=generate_text_with_structured_output,
                fit_daily_limit=int(getattr(get_settings(), "workbench_fit_max_calls_per_day", 30) or 0),
            )
        except Exception:
            session.rollback()
            raise
        session.commit()
        rival = result.get("rival_frame")
        if not result["available"] or not rival:
            return {"available": False, "facts": list(result["facts"]), "rival": None, "compare": None}
        return {
            "available": True,
            "facts": list(result["facts"]),
            "rival": _frame_detail(session, user_id, rival, visible),
            "compare": _compare_payload(session, user_id, frame, rival, visible),
        }
    finally:
        session.close()


@me_router.patch("/challenges/{challenge_id}")
def respond_workbench_challenge(
    challenge_id: str, body: ChallengeResponseRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        try:
            row = store.respond_challenge(
                session,
                owner_id=user_id,
                challenge_id=challenge_id,
                status=body.status,
                response_note=body.response_note,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if row is None:
            session.rollback()
            raise _not_found()
        session.commit()
        titles = _document_titles(session, [row["document_id"]] if row.get("document_id") else [], visible)
        return {"challenge": _challenge_dto(row, titles)}
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 自分の部品
# ---------------------------------------------------------------------------


@me_router.get("/parts")
def list_workbench_parts(current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        parts = store.list_parts(session, owner_id=user_id)
        instances = {
            p["id"]: store.list_instances(session, owner_id=user_id, part_id=p["id"], allowed_document_ids=visible)
            for p in parts
        }
        doc_ids = [i["document_id"] for rows in instances.values() for i in rows]
        titles = _document_titles(session, doc_ids, visible)
        return {"parts": [_part_dto(p, instances.get(p["id"]), titles) for p in parts]}
    finally:
        session.close()


@me_router.post("/parts", status_code=201)
def create_workbench_part(body: PartCreateRequest, current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        try:
            part = store.create_part(
                session,
                owner_id=user_id,
                layer=body.layer,
                name=body.name,
                statement=body.statement,
                interface=body.interface,
                status=body.status,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        session.commit()
        return {"part": _part_dto(part)}
    finally:
        session.close()


@me_router.patch("/parts/{part_id}")
def update_workbench_part(
    part_id: str, body: PartUpdateRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        try:
            part = store.update_part(
                session,
                owner_id=user_id,
                part_id=part_id,
                layer=body.layer,
                name=body.name,
                statement=body.statement,
                interface=body.interface,
                status=body.status,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if part is None:
            session.rollback()
            raise _not_found()
        session.commit()
        return {"part": _part_dto(part)}
    finally:
        session.close()


@me_router.post("/parts/{part_id}/instances", status_code=201)
def add_workbench_part_instance(
    part_id: str, body: InstanceCreateRequest, current_user: dict = Depends(_get_current_user)
) -> dict:
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        try:
            row = store.add_instance(
                session,
                owner_id=user_id,
                part_id=part_id,
                document_id=body.document_id,
                element_type=body.element_type,
                element_id=body.element_id,
                symbol_map=body.symbol_map,
                quote=body.quote,
                note=body.note,
                allowed_document_ids=visible,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if row is None:
            session.rollback()
            raise _not_found()
        session.commit()
        titles = _document_titles(session, [row["document_id"]], visible)
        part = store.get_part(session, owner_id=user_id, part_id=part_id)
        return {"part": _part_dto(part or {"id": part_id}, [row], titles), "instance_id": row["id"]}
    finally:
        session.close()


@me_router.post("/parts/{part_id}/share")
def share_workbench_part(part_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """自分の部品を共通ライブラリの候補に出す（確定は既存の教員の弁 — WB2）。"""
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        try:
            result = wb_share.share_part(
                session,
                owner_id=user_id,
                part_id=part_id,
                allowed_document_ids=visible,
                record_audit=_record_audit,
            )
        except wb_share.WorkbenchShareError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if result is None:
            session.rollback()
            raise _not_found()
        session.commit()
        return {
            "part": _part_dto(result["part"]),
            "created": bool(result["created"]),
            "fact": "共通ライブラリの候補に出しました。教員が確かめるまで、候補のままです。",
        }
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 論文
# ---------------------------------------------------------------------------


@me_router.get("/papers")
def list_workbench_papers(current_user: dict = Depends(_get_current_user)) -> dict:
    """本人が読める論文（題・id・取り込み状態・自分が取り込んだか）。"""
    user_id = _uid(current_user)
    visible = _visible(user_id)
    if not visible:
        return {"papers": []}
    session = _session()
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT d.id::text, COALESCE(NULLIF(BTRIM(d.title), ''), d.filename, ''), d.status,
                       (d.uploaded_by::text = :uid) AS is_mine, d.created_at
                  FROM documents d
                 WHERE d.id::text = ANY(CAST(:ids AS text[]))
                 ORDER BY d.created_at DESC
                """
            ),
            {"ids": visible, "uid": user_id},
        ).fetchall()
    finally:
        session.close()
    return {
        "papers": [
            {
                "document_id": str(r[0]),
                "title": str(r[1] or ""),
                "status": str(r[2] or ""),
                "is_mine": bool(r[3]),
                "created_at": r[4].isoformat() if hasattr(r[4], "isoformat") else (str(r[4]) if r[4] else None),
            }
            for r in rows or []
        ]
    }


@me_router.post("/papers/upload", status_code=202)
def upload_workbench_paper(file: UploadFile = File(...), current_user: dict = Depends(_get_current_user)) -> dict:
    """論文を取り込む（全ロール・本人のみ閲覧・日ごとの上限。既存の受け入れ処理に合流）。

    ``documents.visibility`` の既定は ``'private'``（migration 009）で、``_accept_material_source`` は
    visibility を書かない = 本人だけが読める。教員向けの教材一覧・G層は所有者・可視性で絞って
    いるので混ざらない（``tests/test_workbench_api.py`` が確かめる）。図の vision 解析は付けず、
    モデルの指定もしない（解析は既定の設定で走る）。
    """
    source_kind = _uploaded_source_kind(file.filename)
    if source_kind is None:
        raise HTTPException(status_code=400, detail="PDF か TeX の .tar.gz だけを取り込めます。")
    source_bytes = file.file.read()
    if len(source_bytes) == 0:
        raise HTTPException(status_code=400, detail="ファイルが空です。")
    user_id = _uid(current_user)
    consume_daily_quota(
        _upload_gate,
        user_id=user_id,
        limit=int(getattr(get_settings(), "workbench_upload_max_per_day", 3) or 0),
        message=_UPLOAD_QUOTA_MESSAGE,
    )
    return _accept_material_source(
        source_bytes=source_bytes,
        filename=file.filename,
        source_kind=source_kind,
        analyze_images=False,
        models_option=None,
        current_user=current_user,
    )


__all__ = ["me_router"]
