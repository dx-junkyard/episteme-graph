"""攻略の型のライブラリ — 教員向け API（Phase 1 + Phase 2）。

設計: ``docs/features/attack_pattern_library_design.md`` §9（API）/ §15。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する
（admin.router に子ルーターを include しない — Tier 3-17c）。

- ``GET   /api/admin/attack-patterns``                                 教員  攻略の表 + 語彙。各行に確定した読み取りで
  使われた攻略の型（``used_strategies``）と現れる論文（``papers``・閲覧できる教材の題だけ）
- ``GET   /api/admin/attack-patterns/compare?about=…&obstacle=…``     教員  同じ対象（または妨げ）についての別の攻略の組
  （確定した読み取り・閲覧できる教材だけ。**``{strategy_key}`` より前に宣言する**）
- ``GET   /api/admin/attack-patterns/{strategy_key}``                 教員  カード 1 枚（実現する手法・別の攻略・現れる論文）。
  未取込・形の違うキーは 404 ではなく ``available:false`` + 事実文（AK11）
- ``GET   /api/admin/documents/{document_id}/attack-readings``         教員・閲覧  論文の筋・確定と候補の読み取り・逆引き・
  手で作るときの選択肢（不可視と不在は同じ 404）
- ``POST  /api/admin/documents/{document_id}/attack-readings/propose`` 教員・編集  AI の読み取り（候補で保存）。
  順は 権限 → モデル検証 → 材料 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。上限超過は 429、LLM 失敗は 200 + 事実文
- ``POST  /api/admin/documents/{document_id}/attack-readings``         教員・編集  教員が手で 1 行作る（確定で入る）
- ``PATCH /api/admin/attack-readings/{reading_id}``                    教員・編集  ``{action: approve | dismiss | reassign}``。
  不在・権限なしは同じ 404

DELETE なし（AK8）。数（本数・割合・確信度）を返さない（AK7）。LLM を呼ぶのは propose だけ
（``core/attack_patterns/builder.py`` が唯一の入口）。D層の台帳に結ばない（AK-O2）。
教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from dependencies import _require_teacher
from display_route import TeacherDisplayRoute
from quota import consume_daily_quota
import services
from services import record_review_event
from core import llm_policy
from core.attack_patterns import derive, projection, readings_store, schema, store, vocab
from core.config import get_settings
from core.llm_worker.cost_gate import CostGate
from core.postgres import get_session
from core.schema import AUDIT_ENTITY_ATTACK_READING
from routes.theory_components import _ensure_document_editable, _ensure_document_viewable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["attack-patterns"], route_class=TeacherDisplayRoute)

_attack_reading_cost_gate = CostGate()

QUOTA_MESSAGE = "本日の攻略を読み取る操作の上限に達しました。明日以降に再度お試しください。"
READING_NOT_FOUND = "Attack reading not found"


def _load_strategy_cards() -> dict:
    """攻略の型のカード。DB に届かないときは空（画面は事実文に落ちる = AK11）。"""
    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns: DB session unavailable", exc_info=True)
        return {}
    try:
        return store.load_cards(session)
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns: failed to load cards", exc_info=True)
        return {}
    finally:
        session.close()


def _load_method_cards() -> dict:
    """手法のカード（実現する手法・逆引きの材料）。読めなければ空。"""
    from core.method_cards import store as method_store

    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        return {}
    try:
        return method_store.load_cards(session)
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns: failed to load method cards", exc_info=True)
        return {}
    finally:
        session.close()


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    for chunk in chunks or []:
        if chunk.get("document_id"):
            return str(chunk["document_id"])
    return fallback


def _visible_documents(current_user: dict) -> set[str]:
    """研究の面で読める document の集合（判定できなければ空 = fail-closed）。

    論文単位で開ける論文だけ（所有・公開・グループ・共有）。コース経由の開示（公開テンプレートのコースの
    sources）は含めない — 着いた先（グラフレビュー・比較）の ``_ensure_document_viewable`` と同じ範囲に揃える
    （ks_loop 第 1 周 B1 / IK-1322。正本は ``services.list_research_visible_document_ids``）。
    """
    try:
        resolver = getattr(services, "list_research_visible_document_ids")
        return {str(d) for d in resolver(current_user.get("id")) or ()}
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns: visible documents unavailable", exc_info=True)
        return set()


def _titles(session, document_ids) -> dict:
    return derive.load_document_titles(session, document_ids)


def _record(entity_id: str, action: str, old: str, new: str, user: dict, extra: dict) -> None:
    record_review_event(
        AUDIT_ENTITY_ATTACK_READING, entity_id, old, new, user.get("id"), {"action": action, **extra}
    )


# ---------------------------------------------------------------------------
# 攻略の表・比較・カード
# ---------------------------------------------------------------------------


@router.get("/attack-patterns", response_model=None)
def list_attack_patterns(current_user: dict = Depends(_require_teacher)) -> dict:
    """攻略の表（妨げの型ごとの攻略の型の列・どの妨げにも使われる段・語彙・確定した読み取りの現れ方）。"""
    cards = _load_strategy_cards()
    visible = _visible_documents(current_user)
    usage: dict | None = None
    hidden = False
    try:
        session = get_session()
        try:
            # 教員・研究者の面: 確定と候補（未確認）を分けて並べる（学習者向けは確定だけ = AK-O1）。
            rows, cand = derive.split_by_status(readings_store.load_readings(
                session, visible_document_ids=visible, statuses=readings_store.LISTABLE_STATUSES))
            hidden = readings_store.confirmed_outside_exists(session, visible_document_ids=visible)
            usage = derive.table_usage(
                rows, cards, _titles(session, {r["document_id"] for r in rows + cand}), candidate_rows=cand,
            )
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 読み取りが読めなくても表は返す（AK11）
        logger.warning("attack_patterns: failed to load confirmed readings", exc_info=True)
        usage, hidden = None, False
    return projection.build_table(cards, usage, papers_hidden=hidden)


@router.get("/attack-patterns/compare", response_model=None)
def compare_attack_patterns(
    about: str | None = Query(default=None),
    obstacle: str | None = Query(default=None),
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """同じ対象についての妨げに、別の攻略を当てた論文（確定した読み取り・閲覧できる教材だけ）。"""
    about_id = str(about or "").strip()
    obstacle_key = str(obstacle or "").strip()
    if not about_id and not obstacle_key:
        raise HTTPException(status_code=422, detail="about か obstacle のどちらかを指定してください。")
    if obstacle_key and vocab.obstacle_row(obstacle_key) is None:
        raise HTTPException(status_code=422, detail="obstacle は妨げの型の語彙のキーにしてください。")
    if about_id and readings_store._uuid(about_id) is None:
        raise HTTPException(status_code=422, detail="about はライブラリのエントリの ID にしてください。")
    cards = _load_strategy_cards()
    visible = _visible_documents(current_user)
    facts: list[str] = []
    about_dto = None
    groups: list = []
    candidate_groups: list = []
    hidden = False
    try:
        session = get_session()
        try:
            filters = {
                "about_entry_id": about_id or None,
                "obstacle_kind": obstacle_key or None,
            }
            rows, cand = derive.split_by_status(readings_store.load_readings(
                session, visible_document_ids=visible, statuses=readings_store.LISTABLE_STATUSES, **filters))
            hidden = readings_store.confirmed_outside_exists(session, visible_document_ids=visible, **filters)
            titles = _titles(session, {r["document_id"] for r in rows + cand})
            groups = derive.compare_groups(rows, cards, titles, by_about=bool(about_id))
            candidate_groups = derive.compare_groups(cand, cards, titles, by_about=bool(about_id))
            if about_id:
                name = derive.load_entry_names(session, [about_id]).get(about_id, "")
                about_dto = {"entry_id": about_id, "name": name} if name else None
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns: compare failed", exc_info=True)
        groups, candidate_groups, hidden = [], [], False
    if not about_id:
        facts.append(schema.FACT_ABOUT_NOT_SPLIT)
    if not groups:
        facts.append(schema.FACT_COMPARE_CONFIRMED_EMPTY if candidate_groups else schema.FACT_COMPARE_EMPTY)
    if hidden:
        facts.append(schema.FACT_HIDDEN_PAPERS)
    return {
        "about": about_dto,
        "obstacle": ({"key": obstacle_key, "name": vocab.obstacle_name(obstacle_key)} if obstacle_key else None),
        "groups": groups,
        "confirmed_label": schema.CONFIRMED_SECTION_LABEL,
        "candidate_groups": candidate_groups,
        "candidate_label": schema.CANDIDATE_SECTION_LABEL,
        "papers_hidden": hidden,
        "facts": facts,
    }


@router.get("/attack-patterns/{strategy_key}", response_model=None)
def get_attack_pattern(strategy_key: str, current_user: dict = Depends(_require_teacher)) -> dict:
    """カード 1 枚（``intent`` は出さない）。現れる論文は確定した読み取りから（閲覧できる教材の題だけ）。"""
    cards = _load_strategy_cards()
    row = cards.get(str(strategy_key or "").strip())
    papers = None
    if row is not None and row.get("entry_id"):
        visible = _visible_documents(current_user)
        try:
            session = get_session()
            try:
                rows, cand = derive.split_by_status(readings_store.load_readings(
                    session, visible_document_ids=visible, statuses=readings_store.LISTABLE_STATUSES,
                    strategy_entry_id=row["entry_id"],
                ))
                hidden = readings_store.confirmed_outside_exists(
                    session, visible_document_ids=visible, strategy_entry_id=row["entry_id"],
                )
                details = derive.paper_details(session, rows + cand, strategy_cards=cards)
                papers = derive.papers_dto(
                    rows, _titles(session, {r["document_id"] for r in rows + cand}), hidden=hidden,
                    candidate_rows=cand, details=details,
                )
            finally:
                session.close()
        except Exception:  # noqa: BLE001
            logger.warning("attack_patterns: papers unavailable", exc_info=True)
            papers = None
    return projection.build_card_dto(cards, _load_method_cards(), strategy_key, papers=papers)


# ---------------------------------------------------------------------------
# 教材の攻略の読み取り
# ---------------------------------------------------------------------------


@router.get("/documents/{document_id}/attack-readings", response_model=None)
def get_attack_readings(document_id: str, current_user: dict = Depends(_require_teacher)) -> dict:
    """論文の筋・確定と候補の読み取り・手法からの逆引き・手で作るときの選択肢。"""
    chunks = _ensure_document_viewable(document_id, current_user)  # 不可視と不在は同じ 404
    canonical = _canonical_document_id(chunks, document_id)
    dto = derive.build_document_view(
        get_session, canonical, strategy_cards=_load_strategy_cards(), method_cards=_load_method_cards(),
    )
    # 教材の編集権限（読み取り・確定・見送り・付け替え・手で作るの可否）。画面はこれで事前にボタンを
    # 無効にして理由を出す（判定は書き込みの各 API でもサーバが強制する）。
    dto["can_edit"] = _can_edit_document(document_id, current_user)
    return dto


def _can_edit_document(document_id: str, current_user: dict) -> bool:
    try:
        _ensure_document_editable(document_id, current_user)
    except HTTPException:
        return False
    except Exception:  # noqa: BLE001 — 判定できなければ編集できない側に倒す（fail-closed）
        logger.warning("attack_patterns: edit permission check failed", exc_info=True)
        return False
    return True


class AttackReadingsProposeRequest(BaseModel):
    model: str | None = None


class AttackReadingCreateRequest(BaseModel):
    obstacle_kind: str
    obstacle_claim_keys: list[str] = Field(default_factory=list)
    strategy_key: str = ""
    step_keys: list[str] = Field(default_factory=list)
    concession_claim_keys: list[str] = Field(default_factory=list)
    concession_kind: str = ""


class AttackReadingPatch(BaseModel):
    action: str
    reason: str = ""
    strategy_key: str | None = None
    obstacle_kind: str | None = None
    concession_kind: str | None = None


def _public_rows(session, document_id: str, rows: list[dict], strategy_cards: dict) -> list[dict]:
    """画面に返す行（参照を解決した DTO・作成者や basis は返さない）。"""
    ref_index = derive.load_ref_index(session, document_id, rows)
    names = derive.load_entry_names(session, derive.collect_keys(rows)[2])
    return [
        derive.strip_private(derive.reading_dto(r, ref_index, strategy_cards=strategy_cards, entry_names=names))
        for r in rows
    ]


@router.post("/documents/{document_id}/attack-readings/propose")
def propose_attack_readings(
    document_id: str,
    body: AttackReadingsProposeRequest | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """攻略の読み取り（AI・候補）。順序は 権限 → モデル検証 → 材料 → 日次上限 → 生成 → 保存 → 監査。"""
    body = body or AttackReadingsProposeRequest()
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)

    requested_model = str(body.model or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_ATTACK_PATTERNS, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    def _consume() -> None:
        consume_daily_quota(
            _attack_reading_cost_gate,
            user_id=current_user.get("id"),
            limit=int(getattr(get_settings(), "attack_reading_max_calls_per_day", 20) or 0),
            message=QUOTA_MESSAGE,
        )

    strategy_cards = _load_strategy_cards()
    created: list[dict] = []
    session = get_session()
    try:
        from core.attack_patterns import builder

        try:
            result = builder.build_and_store_readings(
                session, canonical, user_id=current_user.get("id"), model=requested_model, before_llm=_consume,
            )
            session.commit()
        except HTTPException:
            session.rollback()
            raise
        except Exception:  # noqa: BLE001 — 500 にしない（何も保存しない）
            session.rollback()
            logger.warning("attack readings: build failed for %s", canonical, exc_info=True)
            result = {"status": "failed", "created": [], "dropped": [], "dropped_handles": [], "coverage": {},
                      "superseded": [], "facts": [schema.FACT_READINGS_LLM_FAILED]}
        try:
            created = _public_rows(session, canonical, result.get("created") or [], strategy_cards)
        except Exception:  # noqa: BLE001
            logger.warning("attack readings: projection failed for %s", canonical, exc_info=True)
            created = []
    finally:
        session.close()

    _record(
        canonical, "attack_reading.propose", "", str(result.get("status") or ""), current_user,
        {
            "document_id": canonical,
            "model": requested_model,
            "saved_ids": [r.get("id") for r in result.get("created") or []],
            "superseded_ids": list(result.get("superseded") or []),
            "dropped_readings": len(result.get("dropped") or []),
        },
    )
    return {
        "status": result.get("status"),
        "created": created,
        "coverage": result.get("coverage"),
        "facts": list(result.get("facts") or []),
        "dropped": list(result.get("dropped") or []),
        "dropped_handles": list(result.get("dropped_handles") or []),
    }


def _strategy_for_key(cards: dict, key: str) -> tuple[str, str | None]:
    """攻略の型のキー → ``(card_key, entry_id)``。空は ``("", None)``。語彙・取り込みに無ければ 422。"""
    text = str(key or "").strip()
    if not text:
        return "", None
    row = cards.get(text)
    if row is None or not row.get("entry_id"):
        raise HTTPException(status_code=422, detail="strategy_key は取り込まれている攻略の型のカードのキーにしてください。")
    return text, str(row["entry_id"])


@router.post("/documents/{document_id}/attack-readings", status_code=201)
def create_attack_reading(
    document_id: str,
    body: AttackReadingCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員が手で 1 行作る（確定で入る・§7.5）。参照は当該教材の live 行の stable_key だけ。"""
    chunks = _ensure_document_editable(document_id, current_user)
    canonical = _canonical_document_id(chunks, document_id)
    if vocab.obstacle_row(body.obstacle_kind) is None:
        raise HTTPException(status_code=422, detail="obstacle_kind は妨げの型の語彙のキーにしてください。")
    if body.concession_kind and vocab.concession_row(body.concession_kind) is None:
        raise HTTPException(status_code=422, detail="concession_kind は手放すものの型の語彙のキーにしてください。")
    if len(body.obstacle_claim_keys) > readings_store.OBSTACLE_CLAIMS_MAX:
        raise HTTPException(status_code=422, detail="妨げの文は 2 つまでです。")
    if len(body.concession_claim_keys) > readings_store.CONCESSION_CLAIMS_MAX:
        raise HTTPException(status_code=422, detail="手放した文は 3 つまでです。")
    if not (body.obstacle_claim_keys or body.step_keys or body.concession_claim_keys):
        raise HTTPException(status_code=422, detail="妨げの文・手順・手放した文のどれかを選んでください。")
    cards = _load_strategy_cards()
    strategy_key, entry_id = _strategy_for_key(cards, body.strategy_key)
    session = get_session()
    try:
        probe = {
            "obstacle_claim_keys": body.obstacle_claim_keys,
            "concession_claim_keys": body.concession_claim_keys,
            "step_keys": body.step_keys,
        }
        index = derive.load_ref_index(session, canonical, [probe])
        missing_claims = [k for k in body.obstacle_claim_keys + body.concession_claim_keys
                          if k not in index["claims"]]
        missing_steps = [k for k in body.step_keys if k not in index["steps"]]
        if missing_claims or missing_steps:
            raise HTTPException(status_code=422, detail="この教材の主張・手順に無い参照があります。")
        about: list[str] = []
        for key in body.obstacle_claim_keys:
            for e in index["claims"][key].get("about_entry_ids") or []:
                if e not in about and len(about) < readings_store.ABOUT_MAX:
                    about.append(e)
        item = {
            "obstacle_kind": body.obstacle_kind,
            "strategy_key": strategy_key,
            "strategy_entry_id": entry_id,
            "concession_kind": body.concession_kind,
            "obstacle_claim_keys": body.obstacle_claim_keys,
            "concession_claim_keys": body.concession_claim_keys,
            "step_keys": body.step_keys,
            "about_entry_ids": about,
        }
        try:
            row = readings_store.create_by_teacher(session, document_id=canonical, item=item,
                                                   actor_id=current_user.get("id"))
            session.commit()
        except readings_store.ReadingStateError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail=str(exc))
        public = _public_rows(session, canonical, [row], cards)[0]
    finally:
        session.close()
    _record(row["id"], "attack_reading.create", "", row["status"], current_user,
            {"document_id": canonical, "strategy_key": strategy_key, "obstacle_kind": row["obstacle_kind"]})
    return {"reading": public}


@router.patch("/attack-readings/{reading_id}")
def patch_attack_reading(
    reading_id: str,
    body: AttackReadingPatch,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """確定・見送り（理由必須）・付け替え。不在・権限なしは同じ 404（行の document の編集権限で判定する）。"""
    if body.action not in readings_store.ACTIONS:
        raise HTTPException(status_code=422, detail="action は approve か dismiss か reassign です。")
    if body.action == readings_store.ACTION_DISMISS_READING and not body.reason.strip():
        raise HTTPException(status_code=422, detail="見送るときは理由を書いてください。")
    cards = _load_strategy_cards()
    changes: dict = {}
    if body.action == readings_store.ACTION_REASSIGN:
        if body.strategy_key is not None:
            key, entry_id = _strategy_for_key(cards, body.strategy_key)
            changes["strategy_key"] = key
            changes["strategy_entry_id"] = entry_id
        if body.obstacle_kind is not None:
            if vocab.obstacle_row(body.obstacle_kind) is None:
                raise HTTPException(status_code=422, detail="obstacle_kind は妨げの型の語彙のキーにしてください。")
            changes["obstacle_kind"] = body.obstacle_kind
        if body.concession_kind is not None:
            if body.concession_kind and vocab.concession_row(body.concession_kind) is None:
                raise HTTPException(status_code=422, detail="concession_kind は手放すものの型の語彙のキーにしてください。")
            changes["concession_kind"] = body.concession_kind
        if not changes:
            raise HTTPException(status_code=422, detail="付け替える項目を指定してください。")
    session = get_session()
    try:
        row = readings_store.get(session, reading_id)
        if row is None:
            raise HTTPException(status_code=404, detail=READING_NOT_FOUND)
        try:
            _ensure_document_editable(row["document_id"], current_user)
        except HTTPException as exc:
            if exc.status_code in (403, 404):
                raise HTTPException(status_code=404, detail=READING_NOT_FOUND)
            raise
        try:
            if body.action == readings_store.ACTION_REASSIGN:
                new = readings_store.reassign(
                    session, reading_id=row["id"], actor_id=current_user.get("id"), changes=changes,
                    current_strategy_key=derive.strategy_key_for_entry(cards, row.get("strategy_entry_id")),
                )
            else:
                new = readings_store.decide(session, reading_id=row["id"], action=body.action,
                                            actor_id=current_user.get("id"), reason=body.reason)
            session.commit()
        except readings_store.ReadingStateError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail=str(exc))
        public = _public_rows(session, row["document_id"], [new], cards)[0]
    finally:
        session.close()
    extra = {"document_id": row["document_id"]}
    if body.action in (readings_store.ACTION_DISMISS_READING, readings_store.ACTION_APPROVE) and body.reason.strip():
        # 確定の理由は任意（見送りは必須）。どちらも監査の記録にだけ残す（行の列は増やさない）。
        extra["reason"] = body.reason.strip()[:500]
        if body.action == readings_store.ACTION_APPROVE:
            # 書いた理由をその場で見せる（GET は監査の記録から読む — Y7）。
            public["confirm_reason"] = extra["reason"]
            public["confirm_reason_label"] = schema.CONFIRM_REASON_LABEL
    if body.action == readings_store.ACTION_REASSIGN:
        extra["revision_of"] = row["id"]
        extra["changes"] = {k: v for k, v in changes.items() if k != "strategy_entry_id"}
    _record(new["id"], f"attack_reading.{body.action}", row["status"], new["status"], current_user, extra)
    return {"reading": public}
