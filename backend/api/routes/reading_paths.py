"""紹介の枠（Reading Path）API — 指導者が、読む順と見る所と問いを若手に渡す面。

正本: ``docs/features/reading_path_design.md``（RP1〜RP8・§5 API）。

- **書き手（``admin_router`` = ``/api/admin/reading-paths``）**: ``_require_teacher`` + ``core/route_capabilities.py`` の
  ``research.work`` 宣言（研究者・教員・管理者）。読む順は ``owner_id`` を SQL の中で絞り、他人の行は 404（RP1）。
  項目に置ける論文は書き手が閲覧できる論文だけ（``list_research_visible_document_ids``）。見る所は論文層の DTO から
  選んだ参照だけを受け、ラベルはサーバが付け直す（RP4）。``public`` は ``teach`` を持つ人だけ（RP2 / RC-O2）。
- **読み手（``learning_router`` = ``/api/learning/reading-paths``・``LearnerDisplayRoute``・全ロール）**: 本人が書いたもの・
  所属グループ宛て・公開の読む順を読み取り専用で返す。閲覧できない論文の項目は事実文だけ（RP3）。読んだ印・閲覧の
  事実は記録しない（RP5）。
- DELETE メソッドは無い（RP7）。共有の操作は ``AUDIT_ENTITY_READING_PATH`` に記帳する（RP8・本文は載せない）。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from dependencies import _get_current_user, _has_capability, _require_teacher
from display_route import LearnerDisplayRoute
from services import list_research_visible_document_ids, record_review_event

from core.account_display import fetch_display_labels, label_or_unregistered
from core.postgres import get_session as _pg_session
from core.reading_paths import look_choices as rp_look
from core.reading_paths import projection as rp_projection
from core.reading_paths import schema as rp_schema
from core.reading_paths import store as rp_store
from core.role_policy import CAP_TEACH
from core.schema import AUDIT_ENTITY_READING_PATH

logger = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/api/admin/reading-paths", tags=["Reading Paths"])
learning_router = APIRouter(
    prefix="/api/learning/reading-paths", tags=["Reading Paths"], route_class=LearnerDisplayRoute
)

_NOT_FOUND = "対象が見つかりません。"


class ReadingPathIn(BaseModel):
    title: str = Field("", max_length=2000)
    intro: str = Field("", max_length=8000)
    visibility: str = rp_schema.VISIBILITY_PRIVATE
    group_id: str | None = None
    items: list[dict] = Field(default_factory=list)


class ReadingPathUpdateIn(ReadingPathIn):
    revision: int


def _uid(current_user: dict) -> str:
    return str(current_user.get("id") or "")


def _session():
    return _pg_session()


def _visible(user_id: str) -> set[str]:
    """研究の面と document 直付け discuss の ``can_view`` と同じ直接の可視（RP3）。例外は空集合（fail-closed）。"""
    try:
        return {str(d) for d in list_research_visible_document_ids(user_id)}
    except Exception:  # pragma: no cover - 防御的
        logger.warning("reading_paths: visible set unavailable (fail-closed)", exc_info=True)
        return set()


def _paper_layer_loader(document_id: str) -> dict:
    """論文層 DTO（``routes/theory_components.build_paper_layer_for_document``）。テストはここを差し替える。"""
    from routes.theory_components import build_paper_layer_for_document

    return build_paper_layer_for_document(document_id)


#: 差し替え口（テスト用）。
paper_layer_loader: Callable[[str], dict] = _paper_layer_loader


def _look_choices(document_id: str) -> dict:
    try:
        return rp_look.build_look_choices(paper_layer_loader(document_id))
    except Exception:
        logger.warning("reading_paths: paper layer unavailable for %s", document_id, exc_info=True)
        return {"available": False, "sections": []}


def _audit(path_id: str, old_status: str, new_status: str, user_id: str, metadata: dict) -> None:
    try:
        record_review_event(AUDIT_ENTITY_READING_PATH, path_id, old_status, new_status, user_id, metadata)
    except Exception:  # pragma: no cover - 監査は best-effort
        logger.warning("reading_paths: audit failed", exc_info=True)


def _validated_body(body: ReadingPathIn, current_user: dict, session: Any, *, previous: dict | None) -> dict:
    """入力の検査（422）。見る所のラベルは論文層から付け直す（RP4）。"""
    user_id = _uid(current_user)
    title = rp_schema.clean_text(body.title, limit=rp_schema.MAX_TITLE)
    if not title:
        raise HTTPException(status_code=422, detail="題を入れてください。")
    intro = rp_schema.clean_text(body.intro, limit=rp_schema.MAX_INTRO)
    try:
        visibility = rp_schema.normalize_visibility(body.visibility)
        items = rp_schema.normalize_items(body.items)
    except rp_schema.ReadingPathValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if visibility == rp_schema.VISIBILITY_PUBLIC and not _has_capability(current_user, CAP_TEACH):
        raise HTTPException(status_code=422, detail="「公開」にできるのは教員だけです。グループか自分だけを選んでください。")
    group_id: str | None = None
    if visibility == rp_schema.VISIBILITY_GROUP:
        group_id = str(body.group_id or "").strip() or None
        if not group_id or not rp_store.user_in_group(session, user_id=user_id, group_id=group_id):
            raise HTTPException(status_code=422, detail="宛先のグループは、自分が所属するグループから選んでください。")

    visible = _visible(user_id)
    previous_docs = set(rp_schema.paper_document_ids((previous or {}).get("items") or []))
    previous_looks: dict[tuple, dict] = {}
    for prev in (previous or {}).get("items") or []:
        if isinstance(prev, dict) and isinstance(prev.get("look_at"), dict):
            la = prev["look_at"]
            key = (prev.get("document_id"), la.get("kind"), la.get("section_id"), la.get("equation_id"))
            previous_looks[key] = la
    choices_cache: dict[str, dict] = {}
    for item in items:
        if item.get("kind") != rp_schema.ITEM_PAPER:
            continue
        document_id = item["document_id"]
        if document_id not in visible and document_id not in previous_docs:
            # 書き手が閲覧できない論文は新しく置けない（既に置いてある項目は残す = 黙って落とさない）。
            raise HTTPException(status_code=422, detail="閲覧できない論文は項目に置けません。")
        look = item.get("look_at")
        if not look:
            continue
        key = (document_id, look.get("kind"), look.get("section_id"), look.get("equation_id"))
        if key in previous_looks and previous_looks[key].get("label"):
            # 変えていない見る所は、前回サーバが付けたラベルを保つ（論文層を組み直さない）。
            item["look_at"] = dict(previous_looks[key])
            continue
        if document_id not in visible:
            raise HTTPException(status_code=422, detail="閲覧できない論文の見る所は選べません。")
        if document_id not in choices_cache:
            choices_cache[document_id] = _look_choices(document_id)
        resolved = rp_look.resolve_look_at(look, choices_cache[document_id])
        if resolved is None:
            raise HTTPException(status_code=422, detail="見る所は、その論文の章か式から選んでください。")
        item["look_at"] = resolved
    return {"title": title, "intro": intro, "visibility": visibility, "group_id": group_id, "items": items}


def _owner_dto(path: dict, doc_rows: dict[str, dict] | None = None) -> dict:
    """書き手の編集用の DTO（本人の本文をそのまま返す）。

    ``doc_rows`` は書き手の可視集合との積で引いた論文の行（RP3 は書き手にも同じ — 閲覧できなくなった論文の題は出さない）。
    """
    items = []
    for item in path.get("items") or []:
        if not isinstance(item, dict):
            continue
        out = dict(item)
        if item.get("kind") == rp_schema.ITEM_PAPER and doc_rows is not None:
            row = doc_rows.get(str(item.get("document_id") or ""))
            if row is None:
                out["state_fact"] = rp_schema.FACT_NOT_VISIBLE
            else:
                out["paper_title"] = row.get("title") or ""
                fact = rp_schema.fact_for_open_state(rp_schema.open_state_for_status(row.get("status")))
                if fact:
                    out["state_fact"] = fact
        items.append(out)
    return {
        "id": path.get("id"),
        "title": path.get("title"),
        "intro": path.get("intro"),
        "visibility": path.get("visibility"),
        "visibility_label": rp_schema.VISIBILITY_LABELS.get(str(path.get("visibility") or ""), ""),
        "group_id": path.get("group_id"),
        "items": items,
        "status": path.get("status"),
        "revision": path.get("revision"),
        "updated_at": path.get("updated_at"),
    }


def _owner_doc_rows(session: Any, user_id: str, paths: list[dict]) -> dict[str, dict]:
    ids: list[str] = []
    for path in paths:
        ids.extend(rp_schema.paper_document_ids(path.get("items") or []))
    return rp_store.fetch_document_rows(session, ids, allowed_document_ids=_visible(user_id))


# ---------------------------------------------------------------------------
# 書き手
# ---------------------------------------------------------------------------


@admin_router.get("")
def list_my_reading_paths(current_user: dict = Depends(_require_teacher)) -> dict:
    session = _session()
    try:
        rows = rp_store.list_owned(session, owner_id=_uid(current_user))
    finally:
        session.close()
    # 一覧には項目の中身を出さない（題・宛先・状態だけ）。編集は 1 本ずつ GET で取る。
    return {"paths": [{k: v for k, v in _owner_dto(r).items() if k != "items"} for r in rows]}


@admin_router.post("", status_code=201)
def create_reading_path(body: ReadingPathIn, current_user: dict = Depends(_require_teacher)) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        data = _validated_body(body, current_user, session, previous=None)
        row = rp_store.create_path(session, owner_id=user_id, **data)
        session.commit()
        doc_rows = _owner_doc_rows(session, user_id, [row])
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    _audit(row["id"], "", rp_schema.STATUS_ACTIVE, user_id, {"action": "create", "visibility": row["visibility"]})
    return _owner_dto(row, doc_rows)


# 「documents」は {path_id} より前に宣言する（パスの取り違えを防ぐ）。
@admin_router.get("/documents")
def search_reading_path_documents(
    q: str = Query("", max_length=200), current_user: dict = Depends(_require_teacher)
) -> dict:
    visible = _visible(_uid(current_user))
    session = _session()
    try:
        rows = rp_store.search_documents(
            session, query=rp_schema.clean_text(q, limit=200), allowed_document_ids=visible
        )
    finally:
        session.close()
    out = []
    for row in rows:
        state = rp_schema.open_state_for_status(row.get("status"))
        entry = {"document_id": row["document_id"], "title": row["title"], "open_state": state}
        fact = rp_schema.fact_for_open_state(state)
        if fact:
            entry["state_fact"] = fact
        out.append(entry)
    return {"documents": out}


@admin_router.get("/documents/{document_id}/look-choices")
def get_reading_path_look_choices(document_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    canonical = rp_schema.canonical_uuid(document_id)
    if not canonical or canonical not in _visible(_uid(current_user)):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return _look_choices(canonical)


@admin_router.get("/{path_id}")
def get_my_reading_path(path_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    if not rp_schema.canonical_uuid(path_id):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    session = _session()
    try:
        row = rp_store.get_owned(session, owner_id=_uid(current_user), path_id=path_id)
        doc_rows = _owner_doc_rows(session, _uid(current_user), [row]) if row else {}
    finally:
        session.close()
    if row is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return _owner_dto(row, doc_rows)


@admin_router.put("/{path_id}")
def update_reading_path(
    path_id: str, body: ReadingPathUpdateIn, current_user: dict = Depends(_require_teacher)
) -> dict:
    if not rp_schema.canonical_uuid(path_id):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    user_id = _uid(current_user)
    session = _session()
    try:
        previous = rp_store.get_owned(session, owner_id=user_id, path_id=path_id)
        if previous is None:
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        data = _validated_body(body, current_user, session, previous=previous)
        try:
            row = rp_store.update_path(
                session, owner_id=user_id, path_id=path_id, expected_revision=body.revision, **data
            )
        except rp_store.ReadingPathConflictError as exc:
            raise HTTPException(
                status_code=409, detail="別の画面で先に保存されています。読み込み直してから保存してください。"
            ) from exc
        session.commit()
        doc_rows = _owner_doc_rows(session, user_id, [row])
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    if previous.get("visibility") != row.get("visibility") or previous.get("group_id") != row.get("group_id"):
        _audit(
            path_id,
            str(previous.get("visibility") or ""),
            str(row.get("visibility") or ""),
            user_id,
            {"action": "change_audience"},
        )
    return _owner_dto(row, doc_rows)


def _transition(path_id: str, current_user: dict, status: str) -> dict:
    if not rp_schema.canonical_uuid(path_id):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    user_id = _uid(current_user)
    session = _session()
    try:
        result = rp_store.set_status(session, owner_id=user_id, path_id=path_id, status=status)
        if result is None:
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        session.commit()
        doc_rows = _owner_doc_rows(session, user_id, [result[0]])
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    row, old = result
    if old != status:
        _audit(path_id, old, status, user_id, {"action": "retire" if status == rp_schema.STATUS_RETIRED else "restore"})
    return _owner_dto(row, doc_rows)


@admin_router.post("/{path_id}/retire")
def retire_reading_path(path_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    return _transition(path_id, current_user, rp_schema.STATUS_RETIRED)


@admin_router.post("/{path_id}/restore")
def restore_reading_path(path_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    return _transition(path_id, current_user, rp_schema.STATUS_ACTIVE)


# ---------------------------------------------------------------------------
# 読み手（全ロール・読み取り専用）
# ---------------------------------------------------------------------------


def _author_labels(session: Any, owner_ids: list[str]) -> dict[str, str]:
    try:
        labels = fetch_display_labels(session, owner_ids)
    except Exception:  # pragma: no cover - 防御的
        labels = {}
    return {oid: label_or_unregistered(labels.get(oid)) for oid in owner_ids}


@learning_router.get("")
def list_reading_paths_for_me(current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        rows = rp_store.list_readable(session, user_id=user_id)
        labels = _author_labels(session, sorted({str(r.get("owner_id") or "") for r in rows}))
    finally:
        session.close()
    return {
        "paths": [
            rp_projection.project_path_summary(
                r,
                author_label=labels.get(str(r.get("owner_id") or ""), ""),
                is_mine=str(r.get("owner_id") or "") == user_id,
            )
            for r in rows
        ]
    }


@learning_router.get("/{path_id}")
def get_reading_path_for_me(path_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    if not rp_schema.canonical_uuid(path_id):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        row = rp_store.get_readable(session, user_id=user_id, path_id=path_id)
        if row is None:
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        doc_rows = rp_store.fetch_document_rows(
            session, rp_schema.paper_document_ids(row.get("items") or []), allowed_document_ids=visible
        )
        owner_id = str(row.get("owner_id") or "")
        labels = _author_labels(session, [owner_id])
    finally:
        session.close()
    return rp_projection.project_path_for_reader(
        row,
        allowed_document_ids=visible,
        document_rows=doc_rows,
        author_label=labels.get(owner_id, ""),
        is_mine=owner_id == user_id,
    )
