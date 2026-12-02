"""手法のカード — 教員向け API（Phase 1・GET のみ）。

設計: ``docs/features/method_cards_design.md`` §11 / §20.3。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する
（admin.router に子ルーターを include しない — Tier 3-17c）。

- ``GET /api/admin/method-cards``             教員  系統 → 族 → 型の一望
  ``{groups: [{group, label, families: [{card_ref, kinds: [card_ref…]}]}]}``（参照に ``available``）
- ``GET /api/admin/method-cards/unclear-insights``  教員  「まだ分からない」の k-匿名の集約（Phase 4・§9.1・
  制度指標 ``method-card-unclear``）。``{card_key}`` のルートより前に宣言する。
- ``GET /api/admin/method-cards/{card_key}``  教員  カードの DTO（Phase 4 で ``prerequisites`` を追加）。``document_id`` と ``step``
  （``{derivation_id}:{step_id}``）を付けると §6.4 の ``context`` つき（document の閲覧ゲート。不可視と不在は同じ 404）。
  カードが無い（未取込）・語彙に無いキーは 404 ではなく ``available:false`` + 事実文（MC11）。

Phase 2（§21.4・式の手順の型の読み取り）:

- ``POST  /api/admin/documents/{document_id}/method-kinds/propose``  教員・編集  型の読み取り（AI・候補で保存）。
  順は 権限 → モデル検証 → 材料 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。上限超過は 429、LLM 失敗は 200 + 事実文
- ``POST  /api/admin/documents/{document_id}/method-kinds``          教員・編集  教員が手で付ける ``{step, card_key}``（確定で入る）
- ``PATCH /api/admin/method-step-kinds/{reading_id}``                教員・編集  ``{action: approve | dismiss}``。不在・権限なしは同じ 404

Phase 3（§22.5・名前のある手法）:

- ``POST /api/admin/documents/{document_id}/method-names``        教員・編集  教員が手で結ぶ ``{step, card_key}``（``named:…``・確定で入る）
- ``POST /api/admin/documents/{document_id}/method-names/draft``  教員・編集  ``{step, model?}`` 名前のある手法の原案（AI・候補）。
  上限超過は 429、LLM 失敗は 200 + 事実文。結び付けの判断は既存の同一性リンクの API。

カードの編集・確定・凍結は既存のライブラリの API（§11）。DELETE なし（MC9）。LLM を呼ぶのは propose と draft だけ
（``core/method_cards/kind_builder.py`` / ``name_builder.py`` が唯一の入口）。教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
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
from core.method_cards import named_links, projection, readings, resolve, schema, store, vocab
from core.postgres import get_session
from core.schema import AUDIT_ENTITY_DELIBERATION, AUDIT_ENTITY_LIBRARY_ENTRY, AUDIT_ENTITY_METHOD_STEP_KIND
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


def _load_strategy_cards() -> dict:
    """攻略の型のカード（手法のカードの ``serves_strategies`` の名前引き）。読めなければ空（fail-soft・AK11）。"""
    from core.attack_patterns import store as attack_store

    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        return {}
    try:
        return attack_store.load_cards(session)
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: failed to load strategy cards", exc_info=True)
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


@router.get("/method-cards/unclear-insights", response_model=None)
def get_method_card_unclear_insights(current_user: dict = Depends(_require_teacher)) -> dict:
    """「まだ分からない」の k-匿名の集約（Phase 4・§9.1・MC-O2）。カード × 版・件数はレンジだけ・個人を出さない。

    k の判定とレンジは ``core/method_cards/unclear.py``（``core/privacy.py`` 委譲）。ルート層で閾値を判定しない。
    ``{card_key}`` のルートより前に宣言する（パスの先食いを防ぐ）。読めなければ空 + 事実文（fail-soft）。
    """
    from core.method_cards import unclear

    rows: list = []
    try:
        session = get_session()
        try:
            rows = unclear.aggregate_unclear(session)
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: unclear insights unavailable", exc_info=True)
        rows = []
    dto = unclear.insights_dto(rows, _load_cards())
    dto["indicator_id"] = "method-card-unclear"
    return dto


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
    cards = _load_cards()
    dto = projection.build_card_dto(cards, card_key, _load_strategy_cards())
    if dto.get("available"):
        # Phase 4（§9.2）: 「先に知っておくこと」= 確定済みの requires の 1 段（教員は下書きの名前）。
        dto["prerequisites"] = _prerequisites(str(dto.get("entry_id") or ""), cards)
    if context is not None:
        dto["context"] = context
    if dto.get("available") and dto.get("level") == vocab.LEVEL_NAMED:
        dto["appears_in"] = _appears_in(str(dto.get("entry_id") or ""), current_user)
    return dto


def _prerequisites(entry_id: str, cards: dict) -> list[dict]:
    """確定済みの ``requires`` の 1 段（教員向け・下書きの名前）。読めなければ空（fail-soft）。"""
    from core.method_cards import learner

    if not entry_id:
        return []
    try:
        session = get_session()
        try:
            rows = store.load_requires(session, entry_id)
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: failed to load requires", exc_info=True)
        return []
    return learner.prerequisites_dto(rows, cards, learner=False)


def _appears_in(entry_id: str, current_user: dict) -> dict:
    """名前のある手法が確定して結ばれている教材（閲覧できるものの題名だけ・件数なし・§22.5）。

    ``{"documents": [{document_id, title}], "hidden": bool, "facts": [...]}``。閲覧できない教材があるかは
    真偽値だけ（題名も数も出さない）。引けなければ空 + 事実文（fail-soft）。
    """
    from services import resolve_document_access

    try:
        session = get_session()
        try:
            document_ids = named_links.appears_in(session, entry_id)
            visible: list[str] = []
            hidden = False
            for doc_id in document_ids:
                try:
                    ok = bool(resolve_document_access(current_user.get("id"), doc_id).can_view)
                except Exception:  # noqa: BLE001 — 判定できないものは見せない（fail-closed）
                    ok = False
                if ok:
                    visible.append(doc_id)
                else:
                    hidden = True
            titles = named_links.document_titles(session, visible)
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("method_cards: appears_in unavailable", exc_info=True)
        return {"documents": [], "hidden": False, "facts": [schema.FACT_NAMED_NO_APPEARANCES]}
    documents = [{"document_id": d, "title": titles.get(d, "")} for d in visible if titles.get(d, "")]
    facts = [] if documents or hidden else [schema.FACT_NAMED_NO_APPEARANCES]
    return {"documents": documents, "hidden": hidden, "facts": facts}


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


# ---------------------------------------------------------------------------
# Phase 3: 名前のある手法（§22.5）
# ---------------------------------------------------------------------------

_method_name_cost_gate = CostGate()

NAME_QUOTA_MESSAGE = "本日の名前のある手法の原案を作る操作の上限に達しました。明日以降に再度お試しください。"
NAMED_LINK_CONFLICT = "この手順にはすでに別の名前のある手法が結ばれています。先にその結び付けを見送るか取り消してください。"
NAMED_LINK_PRIOR_DECISION = (
    "この手順とこの手法の組は以前に見送られたか、確定が取り消されています。判断し直すときは、その結び付けを候補に戻してください。"
)


class MethodNameCreateRequest(BaseModel):
    step: str
    card_key: str


class MethodNameDraftRequest(BaseModel):
    step: str
    model: str | None = None


def _public_named_link(link: dict, name: str, step_ref: str) -> dict:
    """画面に返す結び付け（``method_link_dto`` の形 + 手順の参照）。確信度は返さない。"""
    dto = projection.method_link_dto({**link, "name": name}) or {}
    return {**dto, "step_ref": step_ref}


def _effective_family_for_step(session, document_id: str, step_row: dict) -> str:
    from core.method_cards import name_material

    found = readings.load_step_readings(session, document_id)
    reading = None
    for key in readings.step_ref_keys(step_row.get("agent_derivation_id"), step_row.get("agent_step_id")):
        if key in found:
            reading = found[key]
            break
    return name_material.effective_family_and_kind(step_row, reading)[0]


@router.post("/documents/{document_id}/method-names", status_code=201)
def create_method_name(
    document_id: str,
    body: MethodNameCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員が手で手順を名前のある手法に結ぶ（確定で入る）。``card_key`` は ``named:…`` だけ受ける。

    判断（確定・見送り・取り消し・候補に戻す）は既存の同一性リンクの API（§22.2）。手順 1 つに生きている
    結び付けは 1 つまで — 別の手法が結ばれていれば 409、同じ手法の候補があればそれを確定する。
    """
    from core.deliberation import identity_links
    from core.method_cards import name_builder

    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)
    parsed = store.parse_step_ref(body.step)
    if parsed is None:
        raise HTTPException(status_code=422, detail="step は {derivation_id}:{step_id} の形で指定してください。")
    card_parsed = vocab.parse_card_key(body.card_key)
    if card_parsed is None or card_parsed[0] != vocab.LEVEL_NAMED:
        raise HTTPException(status_code=422, detail="card_key は named:… のキーにしてください。")
    cards = _load_cards()
    row = cards.get(str(body.card_key).strip())
    if row is None:
        raise HTTPException(status_code=422, detail="この名前のある手法のカードは取り込まれていません。")
    card_family = str((row.get("method_card") or {}).get("family") or "")
    session = get_session()
    try:
        step_row = readings.find_live_step(session, canonical, parsed[0], parsed[1])
        if step_row is None:
            raise HTTPException(status_code=404, detail="Derivation step not found")
        family = _effective_family_for_step(session, canonical, step_row)
        existing = named_links.live_link_for_step(session, step_row["id"])
    finally:
        session.close()
    if family and card_family != family:
        from core.theory_modules.schema import icon_family_label

        raise HTTPException(
            status_code=422,
            detail=(
                f"名前のある手法は、この手順の族（{icon_family_label(family)}）の一覧から選んでください。"
                "族が違うときは、先に手順の型を付け直してください。"
            ),
        )
    entry_id = str(row.get("entry_id") or "")
    name = str(row.get("name") or "")
    step_ref = str(body.step or "").strip()
    actor = current_user.get("id")
    if existing is not None and str(existing.get("shared_part_id") or "") != entry_id:
        raise HTTPException(status_code=409, detail=NAMED_LINK_CONFLICT)
    if existing is not None and str(existing.get("status") or "") == "confirmed":
        link = identity_links.get_by_id(str(existing["id"])) or {}
        return {"link": _public_named_link(link, name, step_ref), "card_ref": resolve.card_ref_for_named(row)}
    if existing is not None:
        link = identity_links.get_by_id(str(existing["id"])) or {}
    else:
        link = name_builder.create_step_link(
            document_id=canonical, step_row=step_row, entry_id=entry_id, name=name,
            justification="manual_curation", created_by=actor,
            reason="教員がこの手順を名前のある手法に結びました。",
        )
        outcome = str(link.get("outcome") or "")
        if outcome in ("existing_rejected", "existing_revoked"):
            raise HTTPException(status_code=409, detail=NAMED_LINK_PRIOR_DECISION)
        if outcome == "created":
            record_review_event(
                AUDIT_ENTITY_DELIBERATION, link["id"], "", link["status"], actor,
                {
                    "action": "identity_link.create",
                    "instance_element_type": "derivation_step",
                    "instance_element_id": str(step_row["id"]),
                    "instance_document_id": canonical,
                    "shared_part_id": entry_id,
                    "card_key": body.card_key,
                },
            )
    if str(link.get("status") or "") == "candidate":
        decided = identity_links.decide(str(link["id"]), status="confirmed", decided_by=str(actor))
        if decided is None:
            raise HTTPException(status_code=409, detail="identity link already decided")
        record_review_event(
            AUDIT_ENTITY_DELIBERATION, decided["id"], "candidate", "confirmed", actor,
            {"action": "identity_link.confirmed", "card_key": body.card_key},
        )
        link = decided
    return {"link": _public_named_link(link, name, step_ref), "card_ref": resolve.card_ref_for_named(row)}


@router.post("/documents/{document_id}/method-names/draft")
def draft_method_name(
    document_id: str,
    body: MethodNameDraftRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """手順 1 つの名前のある手法の原案（AI・候補）。順序は 権限 → モデル検証 → 材料 → 日次上限 → 生成 → 保存 → 監査。"""
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)
    if store.parse_step_ref(body.step) is None:
        raise HTTPException(status_code=422, detail="step は {derivation_id}:{step_id} の形で指定してください。")
    requested_model = str(body.model or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_METHOD_CARDS, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    def _consume() -> None:
        consume_daily_quota(
            _method_name_cost_gate,
            user_id=current_user.get("id"),
            limit=int(getattr(get_settings(), "method_name_max_calls_per_day", 20) or 0),
            message=NAME_QUOTA_MESSAGE,
        )

    session = get_session()
    try:
        from core.method_cards import name_builder

        try:
            result = name_builder.build_and_store_draft(
                session, canonical, str(body.step).strip(), user_id=current_user.get("id"),
                model=requested_model, before_llm=_consume,
            )
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001 — 500 にしない（何も保存しない）
            logger.warning("method names: draft failed for %s", canonical, exc_info=True)
            result = {"status": "failed", "decision": "", "link": None, "card_ref": None,
                      "created_entry_id": "", "facts": [schema.FACT_NAMES_LLM_FAILED]}
    finally:
        session.close()

    step_ref = str(body.step or "").strip()
    link = result.get("link")
    public_link = _public_named_link(link, str(link.get("name") or ""), step_ref) if link else None
    record_review_event(
        AUDIT_ENTITY_LIBRARY_ENTRY, str(result.get("created_entry_id") or canonical), "",
        str(result.get("status") or ""), current_user.get("id"),
        {
            "action": "method_name.draft",
            "document_id": canonical,
            "step": step_ref,
            "model": requested_model,
            "decision": result.get("decision") or "",
            "link_id": (link or {}).get("id") or "",
            "created_entry_id": result.get("created_entry_id") or "",
        },
    )
    return {
        "status": result.get("status"),
        "decision": result.get("decision") or "",
        "link": public_link,
        "card_ref": result.get("card_ref"),
        "facts": list(result.get("facts") or []),
    }
