"""攻略の型のライブラリ — 論文の攻略の読み取りの store（``paper_attack_readings``・migration 108・§7.2 / §7.4 / §7.5）。

設計: ``docs/features/attack_pattern_library_design.md`` §7。DDL の正本は ``backend/db/108_paper_attack_readings.sql``。

- セッションは呼び出し側が管理する（commit / rollback / close を行わない）。
- **AK8 行を消さない**: DELETE 文は無い。退かせるときは ``status`` を遷移させる。
- **AK3 確定は人**: AI の読み取りは候補で入る。行のある ``reading_key``（候補・確定・見送り）は読み直さない
  （``insert_candidates`` が飛ばす）。作り直しで倒すのは候補だけ（``candidate_flow.select_supersedable``）。
- 確定・見送りの遷移は ``candidate_flow.resolve_transition``（見送りは理由必須・actor 必須）。
- 教員が手で作る行はその場で確定。攻略の型・妨げの型の付け替えは新しい行を作り、前の行を superseded にする。
- 参照（主張・手順）は stable_key の配列で持つ。**D層の台帳・前提には結ばない**（AK-O2）。
- 理論モジュールの builder・同一性候補の材料にしない（AK10）。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.attack_patterns import vocab
from core.candidate_flow import (
    ACTION_CONFIRM,
    ACTION_DISMISS,
    CandidateTransitionError,
    CandidateVocabulary,
    resolve_transition,
    select_supersedable,
)

logger = logging.getLogger(__name__)

STATUS_CANDIDATE = "candidate"
STATUS_CONFIRMED = "confirmed"
STATUS_DISMISSED = "dismissed"
STATUS_SUPERSEDED = "superseded"

ORIGIN_AI = "ai_reading"
ORIGIN_TEACHER = "teacher"

#: 状態語彙（``candidate_flow`` への宣言）。
VOCABULARY = CandidateVocabulary(
    candidate=STATUS_CANDIDATE,
    accepted=STATUS_CONFIRMED,
    dismissed=STATUS_DISMISSED,
    superseded=STATUS_SUPERSEDED,
)

#: PATCH の操作の語彙（ルートの 422 の判定に使う）。
ACTION_APPROVE = "approve"
ACTION_DISMISS_READING = "dismiss"
ACTION_REASSIGN = "reassign"
ACTIONS: tuple[str, ...] = (ACTION_APPROVE, ACTION_DISMISS_READING, ACTION_REASSIGN)

#: 参照の上限（§7.1）。
OBSTACLE_CLAIMS_MAX = 2
CONCESSION_CLAIMS_MAX = 3
STEPS_MAX = 12
ABOUT_MAX = 2

READING_KEY_PREFIX = "ar1:"

_COLUMNS = (
    "id::text AS id, document_id::text AS document_id, obstacle_kind, strategy_entry_id::text AS strategy_entry_id, "
    "concession_kind, obstacle_claim_keys, concession_claim_keys, step_keys, about_entry_ids, status, origin, "
    "reading_key, basis, decided_by, decided_at, dismiss_reason, created_by, created_at"
)


class ReadingStateError(ValueError):
    """状態として許されない操作（ルートは 409 / 422 に写す）。"""


def _uuid(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return str(uuid.UUID(text))
    except (ValueError, AttributeError, TypeError):
        return None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _keys(value: Any, limit: int) -> list[str]:
    out: list[str] = []
    for item in _as_list(value) if not isinstance(value, (list, tuple)) else list(value):
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def normalize_obstacle_kind(value: Any) -> str:
    """語彙外の妨げの型は ``other`` に倒す（AK1・捨てない）。"""
    key = str(value or "").strip()
    return key if vocab.obstacle_row(key) is not None else vocab.OTHER


def normalize_concession_kind(value: Any) -> str:
    """語彙外・空は ``""``（= 攻略の型のカードの手放すもの）。"""
    key = str(value or "").strip()
    return key if vocab.concession_row(key) is not None else ""


def reading_key(document_id: Any, obstacle_kind: Any, obstacle_claim_keys: Iterable[Any], strategy_key: Any) -> str:
    """document + 妨げの型 + 妨げの文の stable_key の集合 + 攻略の型 → 決定論のキー（§7.2）。

    ``strategy_key`` は攻略の型のカードのキー（``strategy:{slug}``）。未定は ``""``。
    """
    material = json.dumps(
        {
            "d": str(_uuid(document_id) or document_id or "").strip(),
            "o": normalize_obstacle_kind(obstacle_kind),
            "c": sorted({str(k or "").strip() for k in obstacle_claim_keys or [] if str(k or "").strip()}),
            "s": str(strategy_key or "").strip(),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return READING_KEY_PREFIX + hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


def row_from_raw(raw: Mapping[str, Any]) -> dict:
    return {
        "id": str(raw.get("id") or ""),
        "document_id": str(raw.get("document_id") or ""),
        "obstacle_kind": str(raw.get("obstacle_kind") or vocab.OTHER),
        "strategy_entry_id": str(raw.get("strategy_entry_id") or "") or None,
        "concession_kind": str(raw.get("concession_kind") or ""),
        "obstacle_claim_keys": [str(x) for x in _as_list(raw.get("obstacle_claim_keys")) if x],
        "concession_claim_keys": [str(x) for x in _as_list(raw.get("concession_claim_keys")) if x],
        "step_keys": [str(x) for x in _as_list(raw.get("step_keys")) if x],
        "about_entry_ids": [str(x) for x in _as_list(raw.get("about_entry_ids")) if x],
        "status": str(raw.get("status") or ""),
        "origin": str(raw.get("origin") or ""),
        "reading_key": str(raw.get("reading_key") or ""),
        "basis": _as_dict(raw.get("basis")),
        "decided_by": raw.get("decided_by"),
        "decided_at": _iso(raw.get("decided_at")),
        "dismiss_reason": str(raw.get("dismiss_reason") or ""),
        "created_by": raw.get("created_by"),
        "created_at": _iso(raw.get("created_at")),
    }


# ---------------------------------------------------------------------------
# 読み出し
# ---------------------------------------------------------------------------


def get(session: Any, reading_id: Any) -> dict | None:
    """行 1 件。UUID でない・不在は ``None``（SQL を出さない / 404 に写す）。"""
    rid = _uuid(reading_id)
    if rid is None:
        return None
    raw = session.execute(
        sa_text(f"SELECT {_COLUMNS} FROM paper_attack_readings WHERE id = CAST(:id AS uuid)"),
        {"id": rid},
    ).mappings().fetchone()
    return row_from_raw(raw) if raw else None


def load_document_readings(session: Any, document_id: Any, *, statuses: Iterable[str] = (
    STATUS_CANDIDATE, STATUS_CONFIRMED,
)) -> list[dict]:
    """教材の読み取りの行（既定は候補と確定）。古い順。"""
    did = _uuid(document_id)
    wanted = [s for s in statuses or () if s]
    if did is None or not wanted:
        return []
    rows = session.execute(
        sa_text(
            f"SELECT {_COLUMNS} FROM paper_attack_readings "
            "WHERE document_id = CAST(:d AS uuid) AND status = ANY(:statuses) "
            "ORDER BY created_at, id"
        ),
        {"d": did, "statuses": wanted},
    ).mappings().fetchall()
    return [row_from_raw(r) for r in rows]


#: 確定の理由を監査の記録から読む（Y7・IK-1345）。行の列は足さない（理由は監査にだけ残す — §19.7）。
_CONFIRM_REASONS_SQL = """
    SELECT DISTINCT ON (entity_id) entity_id, metadata->>'reason' AS reason
      FROM theory_review_events
     WHERE entity_type = :entity_type
       AND entity_id = ANY(:ids)
       AND metadata->>'action' = :action
     ORDER BY entity_id, created_at DESC
"""


def load_confirm_reasons(session: Any, reading_ids: Iterable[Any]) -> dict[str, str]:
    """``{reading_id: 確定の理由}``（理由が空の行は含めない・SELECT のみ）。教員の面だけが呼ぶ。

    学習者向けの経路（``learner.py`` / ``routes/attack_patterns_learning.py``）からは呼ばない（ガードレールで固定）。
    """
    from core.schema import AUDIT_ENTITY_ATTACK_READING

    ids = sorted({rid for rid in (_uuid(x) for x in reading_ids or ()) if rid})
    if not ids:
        return {}
    rows = session.execute(
        sa_text(_CONFIRM_REASONS_SQL),
        {"entity_type": AUDIT_ENTITY_ATTACK_READING, "ids": ids, "action": f"attack_reading.{ACTION_APPROVE}"},
    ).mappings().fetchall()
    return {str(r.get("entity_id")): str(r.get("reason") or "").strip()
            for r in rows if str(r.get("reason") or "").strip()}


def keys_with_any_row(session: Any, document_id: Any) -> set[str]:
    """候補・確定・見送りの行がある ``reading_key``（AI が読み直さない・再提案しない = AK3）。"""
    did = _uuid(document_id)
    if did is None:
        return set()
    rows = session.execute(
        sa_text(
            "SELECT DISTINCT reading_key FROM paper_attack_readings "
            "WHERE document_id = CAST(:d AS uuid) AND status IN ('candidate', 'confirmed', 'dismissed')"
        ),
        {"d": did},
    ).mappings().fetchall()
    return {str(r.get("reading_key") or "") for r in rows if r.get("reading_key")}


def live_row_for_key(session: Any, key: str) -> dict | None:
    raw = session.execute(
        sa_text(
            f"SELECT {_COLUMNS} FROM paper_attack_readings "
            "WHERE reading_key = :k AND status IN ('candidate', 'confirmed') LIMIT 1"
        ),
        {"k": key},
    ).mappings().fetchone()
    return row_from_raw(raw) if raw else None


#: 一覧・表・比較で読んでよい状態（見送り・置き換わりは画面の並びに出さない）。
LISTABLE_STATUSES: tuple[str, ...] = (STATUS_CONFIRMED, STATUS_CANDIDATE)


def _status_clause(statuses: Iterable[str] | None) -> list[str] | None:
    """``statuses`` を語彙の中だけに絞る（空・語彙外だけなら ``None`` = SQL を出さない）。"""
    wanted = [s for s in (statuses or ()) if s in LISTABLE_STATUSES]
    return sorted(set(wanted)) or None


def _filter_clauses(
    clauses: list[str],
    params: dict[str, Any],
    *,
    strategy_entry_id: Any,
    obstacle_kind: Any,
    about_entry_id: Any,
) -> bool:
    """絞り込みの条件を足す。``strategy_entry_id`` が UUID でなければ ``False``（何も当たらない）。"""
    if strategy_entry_id is not None:
        sid = _uuid(strategy_entry_id)
        if sid is None:
            return False
        clauses.append("strategy_entry_id = CAST(:sid AS uuid)")
        params["sid"] = sid
    if obstacle_kind is not None:
        clauses.append("obstacle_kind = :ok")
        params["ok"] = str(obstacle_kind or "")
    if about_entry_id is not None:
        clauses.append("about_entry_ids @> CAST(:about AS jsonb)")
        params["about"] = json.dumps([str(about_entry_id)])
    return True


def load_readings(
    session: Any,
    *,
    visible_document_ids: Iterable[Any],
    statuses: Iterable[str],
    strategy_entry_id: Any = None,
    obstacle_kind: Any = None,
    about_entry_id: Any = None,
) -> list[dict]:
    """閲覧できる教材の読み取り（``statuses`` は確定・候補の中から選ぶ）。

    **教員・研究者の面だけが候補を含めて呼ぶ**（現れる論文・攻略の表・比較の「候補（未確認）」の段）。
    学習者向けの経路は ``load_confirmed_readings`` だけを使う（AK-O1・ガードレールで固定）。
    ``visible_document_ids`` は必須キーワード引数。空集合なら SQL を出さず ``[]``（fail-closed）。
    """
    visible = sorted({d for d in (_uuid(x) for x in visible_document_ids or ()) if d})
    wanted = _status_clause(statuses)
    if not visible or not wanted:
        return []
    clauses = ["status = ANY(:statuses)", "document_id = ANY(CAST(:docs AS uuid[]))"]
    params: dict[str, Any] = {"docs": visible, "statuses": wanted}
    if not _filter_clauses(clauses, params, strategy_entry_id=strategy_entry_id,
                           obstacle_kind=obstacle_kind, about_entry_id=about_entry_id):
        return []
    rows = session.execute(
        sa_text(
            f"SELECT {_COLUMNS} FROM paper_attack_readings WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at, id"
        ),
        params,
    ).mappings().fetchall()
    return [row_from_raw(r) for r in rows]


def load_confirmed_readings(
    session: Any,
    *,
    visible_document_ids: Iterable[Any],
    strategy_entry_id: Any = None,
    obstacle_kind: Any = None,
    about_entry_id: Any = None,
) -> list[dict]:
    """閲覧できる教材の確定した読み取り（§8 の 現れる論文・表・組の材料。学習者向けはこれだけ）。

    ``visible_document_ids`` は必須キーワード引数。空集合なら SQL を出さず ``[]``（fail-closed）。
    """
    return load_readings(
        session, visible_document_ids=visible_document_ids, statuses=(STATUS_CONFIRMED,),
        strategy_entry_id=strategy_entry_id, obstacle_kind=obstacle_kind, about_entry_id=about_entry_id,
    )


def confirmed_document_ids(session: Any, *, document_ids: Iterable[Any]) -> set[str]:
    """渡した教材のうち、確定した読み取りを持つものの ID の集合（学習者の開幕の印・Phase 3）。

    ``document_ids`` は必須キーワード引数。空なら SQL を出さず空集合（fail-closed）。
    """
    docs = sorted({d for d in (_uuid(x) for x in document_ids or ()) if d})
    if not docs:
        return set()
    rows = session.execute(
        sa_text(
            "SELECT DISTINCT document_id::text AS document_id FROM paper_attack_readings "
            "WHERE status = 'confirmed' AND document_id = ANY(CAST(:docs AS uuid[]))"
        ),
        {"docs": docs},
    ).mappings().fetchall()
    return {str(r.get("document_id") or "") for r in rows if r.get("document_id")}


def confirmed_outside_exists(
    session: Any,
    *,
    visible_document_ids: Iterable[Any],
    strategy_entry_id: Any = None,
    obstacle_kind: Any = None,
    about_entry_id: Any = None,
) -> bool:
    """閲覧できない教材に確定した読み取りがあるか（真偽だけ・題も数も出さない）。

    ``visible_document_ids`` が空なら SQL を出さず ``False``（fail-closed）。
    """
    visible = sorted({d for d in (_uuid(x) for x in visible_document_ids or ()) if d})
    if not visible:
        return False
    clauses = ["status = 'confirmed'", "NOT (document_id = ANY(CAST(:docs AS uuid[])))"]
    params: dict[str, Any] = {"docs": visible}
    if not _filter_clauses(clauses, params, strategy_entry_id=strategy_entry_id,
                           obstacle_kind=obstacle_kind, about_entry_id=about_entry_id):
        return False
    raw = session.execute(
        sa_text(f"SELECT EXISTS (SELECT 1 FROM paper_attack_readings WHERE {' AND '.join(clauses)}) AS found"),
        params,
    ).mappings().fetchone()
    return bool(raw and raw.get("found"))


# ---------------------------------------------------------------------------
# 書き込み
# ---------------------------------------------------------------------------


def _insert(
    session: Any,
    *,
    document_id: str,
    item: Mapping[str, Any],
    key: str,
    origin: str,
    status: str,
    basis: Mapping[str, Any] | None,
    created_by: Any,
    decided: bool,
) -> dict:
    by = None if created_by is None else str(created_by)
    raw = session.execute(
        sa_text(
            "INSERT INTO paper_attack_readings "
            "(document_id, obstacle_kind, strategy_entry_id, concession_kind, obstacle_claim_keys, "
            "concession_claim_keys, step_keys, about_entry_ids, status, origin, reading_key, basis, "
            "created_by, decided_by, decided_at) "
            "VALUES (CAST(:d AS uuid), :ok, CAST(:sid AS uuid), :ck, CAST(:oc AS jsonb), CAST(:cc AS jsonb), "
            "CAST(:sk AS jsonb), CAST(:about AS jsonb), :status, :origin, :key, CAST(:basis AS jsonb), "
            ":by, :decided_by, CASE WHEN :decided THEN now() ELSE NULL END) "
            f"RETURNING {_COLUMNS}"
        ),
        {
            "d": document_id,
            "ok": normalize_obstacle_kind(item.get("obstacle_kind")),
            "sid": _uuid(item.get("strategy_entry_id")),
            "ck": normalize_concession_kind(item.get("concession_kind")),
            "oc": json.dumps(_keys(item.get("obstacle_claim_keys") or [], OBSTACLE_CLAIMS_MAX), ensure_ascii=False),
            "cc": json.dumps(_keys(item.get("concession_claim_keys") or [], CONCESSION_CLAIMS_MAX), ensure_ascii=False),
            "sk": json.dumps(_keys(item.get("step_keys") or [], STEPS_MAX), ensure_ascii=False),
            "about": json.dumps(_keys(item.get("about_entry_ids") or [], ABOUT_MAX), ensure_ascii=False),
            "status": status,
            "origin": origin,
            "key": key,
            "basis": json.dumps(dict(basis or {}), ensure_ascii=False),
            "by": by,
            "decided_by": by if decided else None,
            "decided": decided,
        },
    ).mappings().fetchone()
    return row_from_raw(raw)


def _set_status(session: Any, reading_id: str, status: str, *, actor_id: Any, reason: str = "",
                decided: bool) -> dict:
    by = None if actor_id is None else str(actor_id)
    raw = session.execute(
        sa_text(
            "UPDATE paper_attack_readings SET status = :status, updated_at = now(), "
            "dismiss_reason = CASE WHEN :reason <> '' THEN :reason ELSE dismiss_reason END, "
            "decided_by = CASE WHEN :decided THEN :by ELSE decided_by END, "
            "decided_at = CASE WHEN :decided THEN now() ELSE decided_at END "
            f"WHERE id = CAST(:id AS uuid) RETURNING {_COLUMNS}"
        ),
        {"status": status, "reason": str(reason or ""), "decided": decided, "by": by, "id": reading_id},
    ).mappings().fetchone()
    return row_from_raw(raw)


def insert_candidates(
    session: Any,
    *,
    document_id: Any,
    items: Iterable[Mapping[str, Any]],
    created_by: Any = None,
    basis: Mapping[str, Any] | None = None,
    supersede_unproduced: bool = True,
) -> dict:
    """AI の読み取りを候補として入れる（§7.4）。

    ``items`` の各要素 = ``{obstacle_kind, strategy_entry_id, strategy_key, concession_kind, obstacle_claim_keys,
    concession_claim_keys, step_keys, about_entry_ids}``。

    - 行のある ``reading_key``（候補・確定・見送り）は飛ばす（AK3）。
    - ``supersede_unproduced`` が真なら、今回の読み取りに現れなかった**候補**を superseded に倒す
      （``select_supersedable`` が人の確定・見送りを返さないことに依る）。
    戻り値 ``{"created": [行…], "skipped": [reading_key…], "superseded": [id…]}``。
    """
    did = _uuid(document_id)
    if did is None:
        return {"created": [], "skipped": [], "superseded": []}
    taken = keys_with_any_row(session, did)
    produced: set[str] = set()
    created: list[dict] = []
    skipped: list[str] = []
    for item in items or []:
        key = reading_key(did, item.get("obstacle_kind"), item.get("obstacle_claim_keys") or [],
                          item.get("strategy_key"))
        produced.add(key)
        if key in taken:
            skipped.append(key)
            continue
        taken.add(key)
        created.append(_insert(
            session, document_id=did, item=item, key=key, origin=ORIGIN_AI, status=STATUS_CANDIDATE,
            basis=basis, created_by=created_by, decided=False,
        ))
    superseded: list[str] = []
    if supersede_unproduced:
        existing = load_document_readings(session, did, statuses=(STATUS_CANDIDATE,))
        for row in select_supersedable(existing, vocab=VOCABULARY):
            if row["reading_key"] in produced or row["id"] in {c["id"] for c in created}:
                continue
            _set_status(session, row["id"], STATUS_SUPERSEDED, actor_id=None, decided=False)
            superseded.append(row["id"])
    return {"created": created, "skipped": skipped, "superseded": superseded}


def create_by_teacher(
    session: Any,
    *,
    document_id: Any,
    item: Mapping[str, Any],
    actor_id: Any,
) -> dict:
    """教員が手で 1 行作る（その場で確定・§7.5）。

    同じ ``reading_key`` の確定があれば 409 相当（``ReadingStateError``）。候補があればそれを superseded に倒して
    確定の行を入れる。見送り済みのキーでも教員の明示操作なので作れる。
    """
    did = _uuid(document_id)
    if did is None:
        raise ReadingStateError("document_id が不正です。")
    if not str(actor_id or "").strip():
        raise ReadingStateError("操作した人が分かりません。")
    key = reading_key(did, item.get("obstacle_kind"), item.get("obstacle_claim_keys") or [], item.get("strategy_key"))
    live = live_row_for_key(session, key)
    if live is not None:
        if live["status"] == STATUS_CONFIRMED:
            raise ReadingStateError("同じ妨げの文と攻略の型の読み取りが、すでに確定しています。")
        _set_status(session, live["id"], STATUS_SUPERSEDED, actor_id=actor_id, decided=False)
    return _insert(
        session, document_id=did, item=item, key=key, origin=ORIGIN_TEACHER, status=STATUS_CONFIRMED,
        basis={"origin": "teacher"}, created_by=actor_id, decided=True,
    )


def decide(session: Any, *, reading_id: Any, action: str, actor_id: Any, reason: str = "") -> dict:
    """確定・見送り（見送りは理由必須）。遷移の可否は ``candidate_flow.resolve_transition``。"""
    row = get(session, reading_id)
    if row is None:
        raise ReadingStateError("読み取りがありません。")
    flow_action = {ACTION_APPROVE: ACTION_CONFIRM, ACTION_DISMISS_READING: ACTION_DISMISS}.get(action)
    if flow_action is None:
        raise ReadingStateError("action は approve か dismiss です。")
    try:
        new_status = resolve_transition(
            row["status"], flow_action, vocab=VOCABULARY, actor_id=None if actor_id is None else str(actor_id),
            reason=reason, require_dismiss_reason=True,
        )
    except CandidateTransitionError as exc:
        raise ReadingStateError(_transition_message(row["status"], flow_action, exc)) from exc
    return _set_status(session, row["id"], new_status, actor_id=actor_id,
                       reason=reason if flow_action == ACTION_DISMISS else "", decided=True)


def _transition_message(status: str, action: str, exc: Exception) -> str:
    if action == ACTION_DISMISS and "reason" in str(exc):
        return "見送るときは理由を書いてください。"
    if status == STATUS_CONFIRMED:
        return "この読み取りはすでに確定しています。"
    if status == STATUS_DISMISSED:
        return "この読み取りはすでに見送られています。"
    if status == STATUS_SUPERSEDED:
        return "この読み取りはすでに置き換わっています。"
    return "この操作はいまの状態ではできません。"


def reassign(
    session: Any,
    *,
    reading_id: Any,
    actor_id: Any,
    changes: Mapping[str, Any],
    current_strategy_key: str = "",
) -> dict:
    """攻略の型（と妨げの型・手放すものの型）の付け替え（§7.5）。

    前の行（候補か確定）を superseded にし、変更を当てた行を確定で入れる（教員の操作なので確定）。
    ``changes`` = ``{strategy_entry_id?, strategy_key?, obstacle_kind?, concession_kind?}``（与えたキーだけ変える）。
    ``current_strategy_key`` はいまの行の攻略の型のカードのキー（``reading_key`` の材料。呼び出し側が引く）。
    """
    row = get(session, reading_id)
    if row is None:
        raise ReadingStateError("読み取りがありません。")
    if not str(actor_id or "").strip():
        raise ReadingStateError("操作した人が分かりません。")
    if row["status"] not in (STATUS_CANDIDATE, STATUS_CONFIRMED):
        raise ReadingStateError(_transition_message(row["status"], "reassign", ValueError()))
    item = {
        "obstacle_kind": row["obstacle_kind"],
        "strategy_entry_id": row["strategy_entry_id"],
        "strategy_key": str(current_strategy_key or ""),
        "concession_kind": row["concession_kind"],
        "obstacle_claim_keys": row["obstacle_claim_keys"],
        "concession_claim_keys": row["concession_claim_keys"],
        "step_keys": row["step_keys"],
        "about_entry_ids": row["about_entry_ids"],
    }
    if "strategy_key" in changes:
        item["strategy_key"] = str(changes.get("strategy_key") or "")
        item["strategy_entry_id"] = changes.get("strategy_entry_id")
    if "obstacle_kind" in changes:
        item["obstacle_kind"] = normalize_obstacle_kind(changes.get("obstacle_kind"))
    if "concession_kind" in changes:
        item["concession_kind"] = normalize_concession_kind(changes.get("concession_kind"))
    key = reading_key(row["document_id"], item["obstacle_kind"], item["obstacle_claim_keys"], item["strategy_key"])
    unchanged = (
        key == row["reading_key"]
        and normalize_concession_kind(item["concession_kind"]) == row["concession_kind"]
    )
    if unchanged:
        raise ReadingStateError("付け替える中身がありません。")
    if key != row["reading_key"]:
        other = live_row_for_key(session, key)
        if other is not None and other["id"] != row["id"]:
            raise ReadingStateError("付け替え先と同じ読み取りが、すでにあります。")
    _set_status(session, row["id"], STATUS_SUPERSEDED, actor_id=actor_id, decided=False)
    return _insert(
        session, document_id=row["document_id"], item=item, key=key, origin=ORIGIN_TEACHER,
        status=STATUS_CONFIRMED, basis={"origin": "teacher", "revision_of": row["id"]},
        created_by=actor_id, decided=True,
    )


__all__ = [
    "ACTIONS",
    "ACTION_APPROVE",
    "ACTION_DISMISS_READING",
    "ACTION_REASSIGN",
    "ABOUT_MAX",
    "CONCESSION_CLAIMS_MAX",
    "OBSTACLE_CLAIMS_MAX",
    "ORIGIN_AI",
    "ORIGIN_TEACHER",
    "ReadingStateError",
    "STATUS_CANDIDATE",
    "STATUS_CONFIRMED",
    "STATUS_DISMISSED",
    "STATUS_SUPERSEDED",
    "STEPS_MAX",
    "VOCABULARY",
    "confirmed_document_ids",
    "confirmed_outside_exists",
    "create_by_teacher",
    "decide",
    "get",
    "insert_candidates",
    "keys_with_any_row",
    "live_row_for_key",
    "load_confirmed_readings",
    "load_readings",
    "LISTABLE_STATUSES",
    "load_document_readings",
    "normalize_concession_kind",
    "normalize_obstacle_kind",
    "reading_key",
    "reassign",
    "row_from_raw",
]
