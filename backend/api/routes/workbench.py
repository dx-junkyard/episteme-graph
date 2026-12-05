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
from core.workbench import library_lookup as wb_library
from core.workbench import material as wb_material
from core.workbench import paper_elements as wb_elements
from core.workbench import rival as wb_rival
from core.workbench import schema, share as wb_share, store
from core.workbench import titles as wb_titles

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
    #: 置き方は論文 × 軸で 1 行（migration 104）。place 以外で軸を指すとき（軸ノードの id）。
    axis_id: str | None = None


class ChallengeResponseRequest(BaseModel):
    status: Literal["addressed", "dismissed"]
    response_note: str = ""


class AttackReadingBody(BaseModel):
    """攻略の読みの本文（attack_pattern_library_design.md §11）。語彙外の値は store が揃える。"""

    document_id: str
    obstacle_kind: str = ""
    strategy_key: str = ""
    strategy_name: str = ""
    concession_kind: str = ""
    note: str = ""


class PartCreateRequest(BaseModel):
    layer: Literal["term", "equation", "procedure", "assumption", "verification", "attack_reading"]
    name: str
    statement: str = ""
    interface: dict[str, Any] = Field(default_factory=dict)
    status: Literal["draft", "active"] = "draft"
    attack_reading: AttackReadingBody | None = None


class PartUpdateRequest(BaseModel):
    layer: Literal["term", "equation", "procedure", "assumption", "verification", "attack_reading"] | None = None
    name: str | None = None
    statement: str | None = None
    interface: dict[str, Any] | None = None
    status: Literal["draft", "active", "retired"] | None = None
    attack_reading: AttackReadingBody | None = None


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
    """読める論文だけの表示する題（読めない論文は鍵ごと現れない）。

    題がファイル名のときは arXiv のメタデータの写しの題、同じ題の論文が読める論文の中に
    2 本以上あれば形式と取り込み日を添える（``core/workbench/titles.py`` が正本）。
    """
    ids = sorted(set(document_ids) & set(visible))
    if not ids:
        return {}
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, COALESCE(title, '') AS title, COALESCE(filename, '') AS filename, "
            "COALESCE(source_url, '') AS source_url, created_at "
            "FROM documents WHERE id::text = ANY(CAST(:ids AS text[]))"
        ),
        {"ids": sorted(set(visible))},
    ).mappings().fetchall()
    rows = [dict(r) for r in rows or []]
    from core.paper_discovery.schema import arxiv_id_from_filename, normalize_arxiv_id

    for r in rows:
        r["arxiv_id"] = normalize_arxiv_id(r.get("source_url")) or arxiv_id_from_filename(r.get("filename")) or ""
    wanted = sorted({r["arxiv_id"] for r in rows if r["arxiv_id"] and wb_titles.looks_like_filename(r["title"], r["filename"])})
    arxiv_titles: dict[str, str] = {}
    if wanted:
        try:
            cached = session.execute(
                sa_text(
                    "SELECT arxiv_id, title FROM paper_discovery_arxiv_metadata_cache "
                    "WHERE arxiv_id = ANY(CAST(:ids AS text[]))"
                ),
                {"ids": wanted},
            ).fetchall()
            arxiv_titles = {str(a): str(t or "") for a, t in cached or []}
        except Exception:  # noqa: BLE001 — 写しが読めなければファイル名のまま
            logger.debug("workbench: arxiv metadata cache unavailable", exc_info=True)
            session.rollback()
    titles = wb_titles.display_titles(rows, arxiv_titles)
    return {d: titles[d] for d in ids if d in titles}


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


def _axis_id(axis: str | None) -> str | None:
    """置き方の軸（軸の外のまとまりは ``None``）。"""
    return None if not axis or axis == schema.NO_AXIS_KEY else axis


def _placement_dto(row: dict, titles: dict[str, str], node_labels: dict[str, str]) -> dict | None:
    doc = row.get("document_id")
    if doc not in titles:
        return None
    node_id = row.get("node_id")
    if row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
        node_id = None
    axis = _axis_id(row.get("axis") or row.get("axis_key"))
    return {
        "document_id": doc,
        "title": titles[doc],
        "node_id": node_id,
        "node_label": node_labels.get(node_id or "", ""),
        "axis_id": axis,
        "axis_label": node_labels.get(axis or "", ""),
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
    axes = [
        {
            "axis_id": _axis_id(axis),
            "label": node_labels.get(_axis_id(axis) or "", ""),
            "placed_count": len({d for docs in (entry.get("nodes") or {}).values() for d in docs or []}),
            "overflow_count": len(entry.get("overflow") or []),
            "overflow": _doc_items(entry.get("overflow") or [], titles),
        }
        for axis, entry in (detail.get("axes") or {}).items()
    ]
    return {
        "id": fit.get("id"),
        "frame_revision": int(fit.get("frame_revision") or 0),
        "computed_at": fit.get("computed_at"),
        "placed_count": int(fit.get("placed_count") or 0),
        "overflow_count": int(fit.get("overflow_count") or 0),
        "available": bool(detail.get("available", True)),
        "facts": list(detail.get("facts") or []),
        "method": detail.get("method"),
        "method_label": schema.WORKBENCH_FIT_METHOD_LABELS.get(detail.get("method") or "", ""),
        "nodes": nodes,
        "axes": axes,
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
    for entry in (detail.get("axes") or {}).values():
        ids.extend((entry or {}).get("overflow") or [])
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


def _part_dto(
    part: dict,
    instances: list[dict] | None = None,
    titles: dict[str, str] | None = None,
    elements: dict[tuple[str, str, str], dict] | None = None,
) -> dict:
    """部品の DTO。現れ方は論文の中の式・モジュールに解決できたものだけ、式そのもの（LaTeX）・
    表示ラベル・章を添える（``elements`` = ``{(document_id, element_type, element_id): 項目}``）。
    解決できない番号（自由記入の名残）は内部の文字列を出さず ``element_resolved: False``。"""
    titles = titles or {}
    elements = elements or {}

    def _element(i: dict) -> dict:
        key = (str(i.get("document_id") or ""), str(i.get("element_type") or ""), str(i.get("element_id") or ""))
        item = elements.get(key)
        if item:
            return {
                "element_resolved": True,
                "element_label": item.get("display_label") or "",
                "element_latex": item.get("latex") or "",
                "element_section": item.get("section_title") or "",
            }
        return {
            "element_resolved": False,
            "element_label": "",
            "element_latex": "",
            "element_section": "",
            # 解決できない自由記入（「木レベルの Kaiser 項」など）は本人のメモとして見せる。
            "element_note": ""
            if wb_elements.looks_like_internal_id(i.get("element_id"))
            else str(i.get("element_id") or ""),
        }

    attack = _attack_reading_dto(part.get("attack_reading"), titles) if (
        part.get("layer") == schema.PART_LAYER_ATTACK_READING
    ) else None
    extra: dict[str, Any] = {"attack_reading": attack} if attack is not None else {}
    return {
        **extra,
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
                **_element(i),
                "symbol_map": [{"symbol": k, "meaning": v} for k, v in (i.get("symbol_map") or {}).items()],
                "quote": i.get("quote") or "",
                "note": i.get("note") or "",
                "created_at": i.get("created_at"),
            }
            for i in (instances or [])
        ],
    }


def _attack_reading_dto(reading: Any, titles: dict[str, str] | None) -> dict:
    """攻略の読みの DTO（本人が置いた値 + 語彙の名前・論文は読める論文の題だけ）。"""
    from core.attack_patterns import vocab as attack_vocab

    data = schema.normalize_attack_reading(reading)
    doc = data["document_id"]
    return {
        "document_id": doc or None,
        "document_title": (titles or {}).get(doc, ""),
        "obstacle_kind": data["obstacle_kind"],
        "obstacle_name": attack_vocab.obstacle_name(data["obstacle_kind"]),
        "strategy_key": data["strategy_key"],
        "strategy_name": data["strategy_name"],
        "concession_kind": data["concession_kind"],
        "concession_name": attack_vocab.concession_name(data["concession_kind"]) if data["concession_kind"] else "",
        "note": data["note"],
    }


def _attack_reading_payload(body: Any, session: Any) -> dict | None:
    """リクエストの攻略の読み → 保存する本文。攻略の型のキーは凍結版のあるカードだけ残し、名前を写す
    （凍結版の無いキーは落とし、自由記述の名前があればそれを残す — AK-O1）。"""
    if body is None:
        return None
    data = body.model_dump() if hasattr(body, "model_dump") else dict(body)
    key = str(data.get("strategy_key") or "").strip()
    if key:
        cards: dict = {}
        try:
            from core.attack_patterns import learner as attack_learner

            cards = attack_learner.load_frozen_strategy_cards(session)
        except Exception:  # noqa: BLE001 — 読めなければキーを落とす（名前だけ残る）
            logger.debug("workbench: frozen strategy cards unavailable", exc_info=True)
        row = cards.get(key)
        if row is None:
            data["strategy_key"] = ""
        elif not str(data.get("strategy_name") or "").strip():
            data["strategy_name"] = str(row.get("name") or "")
    return data


def _instance_elements(session: Any, instances: list[dict], visible: list[str]) -> dict:
    """現れ方が指す式・モジュールを論文ごとにまとめて解決する（読める論文だけ）。"""
    by_doc: dict[str, list[tuple[str, str]]] = {}
    for inst in instances or []:
        if inst.get("element_type") in wb_elements.VERIFIABLE_ELEMENT_TYPES and inst.get("element_id"):
            by_doc.setdefault(str(inst.get("document_id") or ""), []).append(
                (str(inst["element_type"]), str(inst["element_id"]))
            )
    out: dict[tuple[str, str, str], dict] = {}
    for doc, refs in by_doc.items():
        try:
            found = wb_elements.resolve_elements(
                session, document_id=doc, element_refs=refs, allowed_document_ids=visible
            )
        except Exception:  # noqa: BLE001 — 解決できなければ式を添えないだけ
            logger.debug("workbench: element resolution failed", exc_info=True)
            found = {}
        for (etype, eid), item in found.items():
            out[(doc, etype, eid)] = item
    return out


def _scope_additions(session: Any, frame: dict, visible: list[str], scope: set[str]) -> list[str]:
    """範囲が「選んだ論文」の枠で、範囲の外にあり、枠を作った後に取り込まれた読める論文。"""
    if frame.get("scope_mode") != schema.SCOPE_SELECTED:
        return []  # 「読める論文すべて」の枠は、読めるようになった論文が自動で範囲に入る
    outside = sorted(set(visible) - scope)
    if not outside or not frame.get("created_at"):
        return []
    try:
        rows = session.execute(
            sa_text(
                "SELECT id::text FROM documents WHERE id::text = ANY(CAST(:ids AS text[])) "
                "AND created_at > CAST(:since AS timestamptz) ORDER BY created_at"
            ),
            {"ids": outside, "since": str(frame.get("created_at"))},
        ).fetchall()
    except Exception:  # noqa: BLE001 — 読めなければ出さない
        logger.debug("workbench: scope additions unavailable", exc_info=True)
        session.rollback()
        return []
    return [str(r[0]) for r in rows or []]


def _with_reason(dto: dict, reasons: dict) -> dict:
    """自動で置かれた行に、ノードの説明と論文の要点に共通する語（直近の計算の記録から）を添える。"""
    terms = []
    if dto.get("source") != schema.PLACEMENT_SOURCE_SELF and dto.get("node_id"):
        terms = list(((reasons or {}).get(dto["document_id"]) or {}).get(dto["node_id"]) or [])
    return {**dto, "reason_terms": terms}


def _frame_detail(session: Any, user_id: str, frame: dict, visible: list[str]) -> dict:
    nodes = store.list_nodes(session, owner_id=user_id, frame_id=frame["id"])
    node_labels = {n["id"]: n.get("label") or "" for n in nodes}
    node_axis = wb_fit.node_axis_keys([n for n in nodes if n.get("status") != schema.NODE_STATUS_RETIRED])
    placements = wb_fit.effective_placements(
        store.list_placements(session, owner_id=user_id, frame_id=frame["id"], allowed_document_ids=visible),
        node_axis,
    )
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
    reasons = ((latest or {}).get("detail") or {}).get("reasons") or {}
    stale = bool(latest) and int(latest.get("frame_revision") or 0) < int(frame.get("revision") or 0)
    scope_additions = _scope_additions(session, frame, visible, set(scope_docs))
    titles.update(_document_titles(session, scope_additions, visible))
    live_axes = [
        n for n in nodes if n.get("kind") == schema.NODE_KIND_AXIS and n.get("status") != schema.NODE_STATUS_RETIRED
    ]
    used_axes = sorted(set(node_axis.values()))
    return {
        "frame": _frame_dto(frame),
        "scope_documents": _doc_items(scope_docs, titles),
        "nodes": [{**_node_dto(n), "axis_id": _axis_id(node_axis.get(n["id"]))} for n in nodes],
        # 論文は軸ごとに 1 つずつ置かれる。2 軸なら画面は交差表（升目）を描く。
        "axes": [
            {"axis_id": n["id"], "label": n.get("label") or ""}
            for n in live_axes
            if n["id"] in used_axes
        ]
        + ([{"axis_id": None, "label": ""}] if schema.NO_AXIS_KEY in used_axes else []),
        "placements": [
            _with_reason(d, reasons) for d in (_placement_dto(p, titles, node_labels) for p in placements) if d
        ],
        "fits": [_fit_dto(f, titles, node_labels) for f in fits],
        # 範囲が「選んだ論文」の枠で、枠を作った後に読めるようになった論文（黙って範囲に入れない — WB3）。
        "scope_additions": _doc_items(scope_additions, titles),
        "scope_additions_fact": schema.FACT_SCOPE_ADDITIONS if scope_additions else "",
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
    nodes_a = store.list_nodes(session, owner_id=user_id, frame_id=frame_a["id"])
    nodes_b = store.list_nodes(session, owner_id=user_id, frame_id=frame_b["id"])
    result = wb_compare.compare_frames(
        scope_a=wb_fit.scope_documents(frame_a, visible),
        scope_b=wb_fit.scope_documents(frame_b, visible),
        placements_a=store.list_placements(
            session, owner_id=user_id, frame_id=frame_a["id"], allowed_document_ids=visible
        ),
        placements_b=store.list_placements(
            session, owner_id=user_id, frame_id=frame_b["id"], allowed_document_ids=visible
        ),
        node_axis_a=wb_fit.node_axis_keys(nodes_a),
        node_axis_b=wb_fit.node_axis_keys(nodes_b),
    )
    titles = _document_titles(session, result["common_document_ids"], visible)
    labels_a = {n["id"]: n.get("label") or "" for n in nodes_a}
    labels_b = {n["id"]: n.get("label") or "" for n in nodes_b}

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
        # 同じ論文が 2 つの枠でどのノードに入ったか（ノードの組ごとの束。None ははみ出し）。
        "cross": [
            {
                "a_node_label": labels_a.get(c["a_node_id"] or "", "") if c["a_node_id"] else "",
                "b_node_label": labels_b.get(c["b_node_id"] or "", "") if c["b_node_id"] else "",
                "documents": _doc_items(c["document_ids"], titles),
            }
            for c in result["cross"]
            if any(d in titles for d in c["document_ids"])
        ],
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
        cur_nodes = wb_fit.document_nodes((result["fit"] or {}).get("detail"))
        doc_ids = _fit_document_ids(result["fit"]) + _fit_document_ids(result.get("previous_fit"))
        doc_ids += list(diff["newly_placed"]) + list(diff["newly_overflow"])
        doc_ids += [m["document_id"] for m in diff.get("moved") or []]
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
                "newly_placed": [
                    {**item, "to_labels": [node_labels.get(n, "") for n in sorted(cur_nodes.get(item["document_id"], set())) if node_labels.get(n)]}
                    for item in _doc_items(diff["newly_placed"], titles)
                ],
                "facts": list(diff.get("facts") or []),
                "newly_overflow": _doc_items(diff["newly_overflow"], titles),
                # ノードを移った論文（前 → 後）。置けた数が変わらなくても、直した効果がここに出る。
                "moved": [
                    {
                        "document_id": m["document_id"],
                        "title": titles[m["document_id"]],
                        "from_labels": [node_labels.get(n, "") for n in m["from_node_ids"] if node_labels.get(n)],
                        "to_labels": [node_labels.get(n, "") for n in m["to_node_ids"] if node_labels.get(n)],
                    }
                    for m in diff.get("moved") or []
                    if m["document_id"] in titles
                ],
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
                axis_id=body.axis_id,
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
        doc_ids += [
            str((p.get("attack_reading") or {}).get("document_id") or "")
            for p in parts if (p.get("attack_reading") or {}).get("document_id")
        ]
        titles = _document_titles(session, doc_ids, visible)
        elements = _instance_elements(session, [i for rows in instances.values() for i in rows], visible)
        return {"parts": [_part_dto(p, instances.get(p["id"]), titles, elements) for p in parts]}
    finally:
        session.close()


@me_router.post("/parts", status_code=201)
def create_workbench_part(body: PartCreateRequest, current_user: dict = Depends(_get_current_user)) -> dict:
    user_id = _uid(current_user)
    session = _session()
    try:
        extra: dict[str, Any] = {}
        visible: list[str] = []
        if body.layer == schema.PART_LAYER_ATTACK_READING:
            # 攻略の読みは読める論文の中だけ（WB3）。本文が無ければ 422（論文を選ばせる）。
            if body.attack_reading is None:
                raise HTTPException(status_code=422, detail=schema.FACT_ATTACK_READING_DOCUMENT)
            visible = _visible(user_id)
            extra = {
                "attack_reading": _attack_reading_payload(body.attack_reading, session),
                "allowed_document_ids": visible,
            }
        try:
            part = store.create_part(
                session,
                owner_id=user_id,
                layer=body.layer,
                name=body.name,
                statement=body.statement,
                interface=body.interface,
                status=body.status,
                **extra,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        session.commit()
        titles = _attack_titles(session, part, visible)
        return {"part": _part_dto(part, None, titles)}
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
            extra: dict[str, Any] = {}
            visible: list[str] = []
            if body.attack_reading is not None or body.layer == schema.PART_LAYER_ATTACK_READING:
                visible = _visible(user_id)
                extra = {
                    "attack_reading": _attack_reading_payload(body.attack_reading, session),
                    "allowed_document_ids": visible,
                }
            part = store.update_part(
                session,
                owner_id=user_id,
                part_id=part_id,
                layer=body.layer,
                name=body.name,
                statement=body.statement,
                interface=body.interface,
                status=body.status,
                **extra,
            )
        except store.WorkbenchStateError as exc:
            session.rollback()
            raise _state_error(exc) from exc
        if part is None:
            session.rollback()
            raise _not_found()
        session.commit()
        titles = _attack_titles(session, part, visible or (_visible(user_id) if part.get("attack_reading") else []))
        return {"part": _part_dto(part, None, titles)}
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
        element_id = (body.element_id or "").strip()
        if body.element_type in wb_elements.VERIFIABLE_ELEMENT_TYPES and element_id:
            # 式・理論モジュールは論文の中に実在するものだけを結ぶ（S2-F6: 存在しない ID が通っていた）。
            # 自由記入はメモ（note）へ。
            found = wb_elements.resolve_elements(
                session,
                document_id=body.document_id,
                element_refs=[(body.element_type, element_id)],
                allowed_document_ids=visible,
            )
            if (body.element_type, element_id) not in found:
                raise HTTPException(status_code=422, detail=schema.FACT_ELEMENT_NOT_FOUND)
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
        elements = _instance_elements(session, [row], visible)
        return {"part": _part_dto(part or {"id": part_id}, [row], titles, elements), "instance_id": row["id"]}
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
        links = result.get("link_candidates") or []
        fact = "共通ライブラリの候補に出しました。教員が確かめるまで、候補のままです。"
        if links:
            fact += "結んだ式は、ライブラリの項目と同じものかどうかを教員が確かめる候補になりました。"
        return {
            "part": _part_dto(result["part"]),
            "created": bool(result["created"]),
            "link_candidate_count": len(links),
            "fact": fact,
        }
    finally:
        session.close()


def _attack_titles(session: Any, part: dict | None, visible: list[str]) -> dict[str, str]:
    doc = str(((part or {}).get("attack_reading") or {}).get("document_id") or "")
    if not doc or not visible:
        return {}
    try:
        return _document_titles(session, [doc], visible)
    except Exception:  # noqa: BLE001 — 題が引けなくても部品は返す
        logger.debug("workbench: attack reading title unavailable", exc_info=True)
        return {}


@me_router.get("/attack-vocab")
def get_workbench_attack_vocab(current_user: dict = Depends(_get_current_user)) -> dict:
    """攻略の読みの選択肢（妨げ・手放すものの名前と見分け方 + 凍結版のある攻略の型だけ）。"""
    from core.attack_patterns import learner as attack_learner
    from core.attack_patterns import vocab as attack_vocab

    _uid(current_user)
    strategies: list[dict] = []
    try:
        session = _session()
        try:
            cards = attack_learner.load_frozen_strategy_cards(session)
        finally:
            session.close()
        for row in cards.values():
            ref = attack_learner._strategy_ref(row)  # noqa: SLF001 — 学習者向けの参照の正本
            if ref:
                strategies.append(ref)
    except Exception:  # noqa: BLE001 — カードが読めなくても語彙は返す
        logger.warning("workbench: frozen strategy cards unavailable", exc_info=True)
    strategies.sort(key=lambda r: (r["name"], r["card_key"]))
    return {
        "obstacle_kinds": attack_vocab.obstacle_vocab_dto(),
        "concession_kinds": attack_vocab.concession_vocab_dto(),
        "strategies": strategies,
        "facts": [] if strategies else [schema.FACT_ATTACK_NO_FROZEN_STRATEGIES],
    }


@me_router.get("/parts/{part_id}/attack-compare")
def get_workbench_attack_compare(part_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """本人の攻略の読みと、教員が確定した読み取り（その論文・本人が読めるとき）を並べる（採点しない — UC2）。"""
    from core.attack_patterns import learner as attack_learner

    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        part = store.get_part(session, owner_id=user_id, part_id=part_id)
        if part is None:
            raise _not_found()
        if part.get("layer") != schema.PART_LAYER_ATTACK_READING:
            raise HTTPException(status_code=422, detail=schema.FACT_ATTACK_READING_NOT_ATTACK)
        doc = str((part.get("attack_reading") or {}).get("document_id") or "")
        titles = _document_titles(session, [doc], visible) if doc else {}
        facts: list[str] = []
        if doc and doc in visible:
            try:
                teacher = attack_learner.learner_storyline(
                    session, doc, allowed_document_ids=visible, with_predict=False
                )
            except Exception:  # noqa: BLE001 — 読めなくても自分の読みは返す
                logger.warning("workbench: attack storyline failed", exc_info=True)
                teacher = attack_learner.unavailable_storyline()
        else:
            teacher = attack_learner.unavailable_storyline(schema.FACT_ATTACK_READING_TEACHER_HIDDEN)
        return {
            "mine": _attack_reading_dto(part.get("attack_reading"), titles),
            "teacher": teacher,
            "label": schema.ATTACK_COMPARE_LABEL,
            "facts": facts,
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
        display = _document_titles(session, [str(r[0]) for r in rows or []], visible)
    finally:
        session.close()
    return {
        "papers": [
            {
                "document_id": str(r[0]),
                "title": display.get(str(r[0])) or str(r[1] or ""),
                "status": str(r[2] or ""),
                "is_mine": bool(r[3]),
                "created_at": r[4].isoformat() if hasattr(r[4], "isoformat") else (str(r[4]) if r[4] else None),
            }
            for r in rows or []
        ]
    }


@me_router.get("/papers/{document_id}/elements")
def list_workbench_paper_elements(document_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """論文の中の式・理論モジュールの一覧（部品の現れ方のピッカー。読める論文だけ・読み取り専用）。"""
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        result = wb_elements.list_paper_elements(session, document_id=document_id, allowed_document_ids=visible)
    finally:
        session.close()
    if result is None:
        raise _not_found()
    facts = []
    if not result["equations"] and not result["modules"]:
        facts.append(schema.FACT_NO_PAPER_ELEMENTS)
    elif not result["modules"]:
        # 保存行（knowledge_theory_modules_live）が無い教材。読み時の組み立ては全段の artifact と
        # 理論操作グラフを読むので（IK-1207）ピッカーでは行わず、事実で言う（N6）。
        facts.append(schema.FACT_NO_SAVED_MODULES)
    if result["truncated"]:
        facts.append(schema.FACT_PAPER_ELEMENTS_TRUNCATED)
    return {**result, "facts": facts}


@me_router.get("/papers/{document_id}/summary")
def get_workbench_paper_summary(document_id: str, current_user: dict = Depends(_get_current_user)) -> dict:
    """論文の中心の問い・中心命題（解析の成果からの要約。AI の指摘の根拠を確かめる入口）。"""
    user_id = _uid(current_user)
    visible = _visible(user_id)
    doc = store.allowed_set([document_id])
    if not doc or doc[0] not in set(visible):
        raise _not_found()
    session = _session()
    try:
        titles = _document_titles(session, doc, visible)
        theses = wb_material.default_thesis_loader(session, doc)
    finally:
        session.close()
    thesis = theses.get(doc[0]) or {}
    return {
        "document_id": doc[0],
        "title": titles.get(doc[0], ""),
        "central_question": thesis.get("central_question") or "",
        "central_thesis": thesis.get("central_thesis") or "",
        "source_note": schema.FACT_SUMMARY_SOURCE,
    }


class LibraryLookupRequest(BaseModel):
    name: str = ""
    statement: str = ""
    #: 自分の部品を指すと、結んだ現れ方の式（LaTeX）も式の形の照合に使う（第 3 周 M6）。
    part_id: str | None = None


@me_router.post("/library/lookup")
def lookup_workbench_library(body: LibraryLookupRequest, current_user: dict = Depends(_get_current_user)) -> dict:
    """部品の名前・内容に似た、共通ライブラリの確定済みの項目（決定論・埋め込みなし・読み取り専用）。"""
    user_id = _uid(current_user)
    statement = body.statement or ""
    session = _session()
    try:
        entries = wb_library.load_confirmed_entries(session)
        if body.part_id:
            visible = _visible(user_id)
            instances = store.list_instances(
                session, owner_id=user_id, part_id=body.part_id, allowed_document_ids=visible
            )
            latex = [
                item.get("latex") or ""
                for item in _instance_elements(session, instances, visible).values()
                if item.get("latex")
            ]
            statement = " ".join([statement, *(f"${x}$" for x in latex)]).strip()
    finally:
        session.close()
    matches = wb_library.match_entries(entries, name=body.name, statement=statement)
    facts = [] if matches else [wb_library.FACT_NO_MATCH if entries else wb_library.FACT_EMPTY_LIBRARY]
    return {"matches": matches, "facts": facts}


@me_router.get("/hints")
def get_workbench_hints(current_user: dict = Depends(_get_current_user)) -> dict:
    """枠を作る場面の手がかり（名前の列挙だけ）: 読める論文・自分の部品・共通ライブラリの確定済みの項目。

    AI は呼ばない。決めるのは本人（WB4）— 手がかりは本人の枠に書き込まれない。
    """
    user_id = _uid(current_user)
    visible = _visible(user_id)
    session = _session()
    try:
        titles = _document_titles(session, visible, visible)
        parts = [p for p in store.list_parts(session, owner_id=user_id, include_retired=False)]
        entries = wb_library.load_confirmed_entries(session)
    finally:
        session.close()
    papers = sorted({t for t in titles.values() if t})
    return {
        "papers": papers[: wb_library.MAX_LISTED],
        "papers_truncated": len(papers) > wb_library.MAX_LISTED,
        "parts": [
            {"name": p.get("name") or "", "layer_label": schema.WORKBENCH_PART_LAYER_LABELS.get(p.get("layer"), "")}
            for p in parts
        ],
        "library": wb_library.listing(entries),
        "facts": [] if entries else [wb_library.FACT_EMPTY_LIBRARY],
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
