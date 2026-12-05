"""手法のカード — 式の手順の「型」の読み取りの store（``method_step_kinds``・migration 105・§21.2 / §21.3）。

設計: ``docs/features/method_cards_design.md`` §21。DDL の正本は ``backend/db/105_method_step_kinds.sql``。

- セッションは呼び出し側が管理する（commit / rollback / close を行わない）。
- **MC9 行を消さない**: DELETE 文は無い。退かせるときは ``status`` を遷移させる。
- **MC6 確定は人**: AI の読み取りは候補で入る。行のある手順（候補・確定・見送り）には新しい候補を作らない。
  確定・見送りを AI が上書きしない（``insert_candidates`` は行のある手順を飛ばす）。
- 読み手は **live の手順に結べる行だけ**を読む（``knowledge_derivation_steps.superseded_at IS NULL``）。
  結べない行は表示に出ない（消さない・付け替えない）。
- 語彙（族・型）は CHECK ではなくコードで検査する（語彙から外した型の行を残すため）。行き先に使うかは
  ``resolve.reading_kind_key`` / ``reading_family`` が決める。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.method_cards import schema

logger = logging.getLogger(__name__)

_COLUMNS = (
    "r.id::text AS id, r.document_id::text AS document_id, r.step_id::text AS step_id, r.family, "
    "r.kind_key, r.analysis_family, r.evidence_quote, r.origin, r.status, r.basis, r.created_by, "
    "r.decided_by, r.decided_at, r.created_at"
)

_STEP_COLUMNS = (
    "s.id::text AS id, s.agent_derivation_id, s.agent_step_id, s.operation, s.chain_type, "
    "s.input_equation_ids, s.output_equation_ids, s.source_evidence_ids, s.assumption_ids, s.agent_payload"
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


def _row(raw: Mapping[str, Any]) -> dict:
    basis = raw.get("basis")
    if isinstance(basis, str):
        try:
            basis = json.loads(basis)
        except ValueError:
            basis = {}
    return {
        "id": str(raw.get("id") or ""),
        "document_id": str(raw.get("document_id") or ""),
        "step_id": str(raw.get("step_id") or ""),
        "family": str(raw.get("family") or ""),
        "kind_key": str(raw.get("kind_key") or ""),
        "analysis_family": str(raw.get("analysis_family") or ""),
        "evidence_quote": str(raw.get("evidence_quote") or ""),
        "origin": str(raw.get("origin") or ""),
        "status": str(raw.get("status") or ""),
        "basis": basis if isinstance(basis, dict) else {},
        "created_by": raw.get("created_by"),
        "decided_by": raw.get("decided_by"),
        "decided_at": _iso(raw.get("decided_at")),
        "created_at": _iso(raw.get("created_at")),
    }


def step_ref_keys(agent_derivation_id: Any, agent_step_id: Any) -> list[str]:
    """手順の行の参照キー（``{derivation_id}:{step_id}``）。合成前の裸の step_id の行（旧 run）も合成して返す。"""
    from core.knowledge_objects.stable_key import derivation_step_agent_id

    did = str(agent_derivation_id or "").strip()
    sid = str(agent_step_id or "").strip()
    keys: list[str] = []
    if sid:
        keys.append(sid)
        if did and not sid.startswith(f"{did}:"):
            keys.append(derivation_step_agent_id(did, sid))
    return keys


def get(session: Any, reading_id: Any) -> dict | None:
    """行 1 件。UUID でない・不在は ``None``（SQL を出さない / 404 に写す）。"""
    rid = _uuid(reading_id)
    if rid is None:
        return None
    raw = session.execute(
        sa_text(f"SELECT {_COLUMNS} FROM method_step_kinds r WHERE r.id = CAST(:id AS uuid)"),
        {"id": rid},
    ).mappings().fetchone()
    return _row(raw) if raw else None


def load_step_readings(session: Any, document_id: Any) -> dict[str, dict]:
    """``{手順の参照キー: 読み取り}``（live の手順に結べる candidate / confirmed だけ）。

    キーは ``agent_step_id``（合成 ID ``{derivation_id}:{step_id}``）。旧 run の裸の step_id の行は
    合成した形のキーでも引ける。
    """
    did = _uuid(document_id)
    if did is None:
        return {}
    rows = session.execute(
        sa_text(
            f"SELECT {_COLUMNS}, s.agent_derivation_id, s.agent_step_id "
            "FROM method_step_kinds r "
            "JOIN knowledge_derivation_steps s ON s.id = r.step_id "
            "WHERE r.document_id = CAST(:d AS uuid) "
            "AND r.status IN ('candidate', 'confirmed') "
            "AND s.superseded_at IS NULL "
            "ORDER BY r.created_at, r.id"
        ),
        {"d": did},
    ).mappings().fetchall()
    out: dict[str, dict] = {}
    for raw in rows:
        reading = _row(raw)
        for key in step_ref_keys(raw.get("agent_derivation_id"), raw.get("agent_step_id")):
            out[key] = reading
    return out


def steps_with_any_reading(session: Any, document_id: Any) -> set[str]:
    """候補・確定・見送りの行がある手順の UUID（再提案しない = MC6）。"""
    did = _uuid(document_id)
    if did is None:
        return set()
    rows = session.execute(
        sa_text(
            "SELECT DISTINCT step_id::text AS step_id FROM method_step_kinds "
            "WHERE document_id = CAST(:d AS uuid) "
            "AND status IN ('candidate', 'confirmed', 'dismissed')"
        ),
        {"d": did},
    ).mappings().fetchall()
    return {str(r.get("step_id") or "") for r in rows if r.get("step_id")}


def load_live_steps(session: Any, document_id: Any) -> list[dict]:
    """live の手順の行（読み取りの材料・手での付与の照合）。SELECT のみ。"""
    did = _uuid(document_id)
    if did is None:
        return []
    rows = session.execute(
        sa_text(
            f"SELECT {_STEP_COLUMNS} FROM knowledge_derivation_steps s "
            "WHERE s.document_id = CAST(:d AS uuid) AND s.superseded_at IS NULL "
            "ORDER BY s.agent_derivation_id, s.step_index, s.agent_step_id"
        ),
        {"d": did},
    ).mappings().fetchall()
    return [dict(r) for r in rows]


def find_live_step(session: Any, document_id: Any, derivation_id: str, step_id: str) -> dict | None:
    """``{derivation_id}:{step_id}`` の live の手順 1 行（無ければ ``None``）。"""
    from core.knowledge_objects.stable_key import derivation_step_agent_id

    did = _uuid(document_id)
    if did is None:
        return None
    raw = session.execute(
        sa_text(
            f"SELECT {_STEP_COLUMNS} FROM knowledge_derivation_steps s "
            "WHERE s.document_id = CAST(:d AS uuid) "
            "AND s.agent_derivation_id = :derivation_id "
            "AND s.agent_step_id IN (:agent_step_id, :step_id) "
            "AND s.superseded_at IS NULL "
            "ORDER BY (s.agent_step_id = :agent_step_id) DESC LIMIT 1"
        ),
        {
            "d": did,
            "derivation_id": derivation_id,
            "agent_step_id": derivation_step_agent_id(derivation_id, step_id),
            "step_id": step_id,
        },
    ).mappings().fetchone()
    return dict(raw) if raw else None


def _insert(
    session: Any, *, document_id: str, step_id: str, family: str, kind_key: str, analysis_family: str,
    evidence_quote: str, origin: str, status: str, basis: Mapping[str, Any], created_by: Any, decided: bool,
) -> dict:
    by = None if created_by is None else str(created_by)
    raw = session.execute(
        sa_text(
            "INSERT INTO method_step_kinds AS r "
            "(document_id, step_id, family, kind_key, analysis_family, evidence_quote, origin, status, basis, "
            "created_by, decided_by, decided_at) "
            "VALUES (CAST(:d AS uuid), CAST(:s AS uuid), :family, :kind, :analysis, :quote, :origin, :status, "
            "CAST(:basis AS jsonb), :by, :decided_by, CASE WHEN :decided THEN now() ELSE NULL END) "
            f"RETURNING {_COLUMNS}"
        ),
        {
            "d": document_id, "s": step_id, "family": family, "kind": kind_key or "",
            "analysis": analysis_family or "", "quote": evidence_quote or "", "origin": origin,
            "status": status, "basis": json.dumps(dict(basis or {}), ensure_ascii=False),
            "by": by, "decided_by": by if decided else None, "decided": decided,
        },
    ).mappings().fetchone()
    return _row(raw)


def insert_candidates(
    session: Any,
    *,
    document_id: Any,
    items: Iterable[Mapping[str, Any]],
    created_by: Any = None,
    basis: Mapping[str, Any] | None = None,
) -> dict:
    """AI の読み取りを候補として入れる。行のある手順（候補・確定・見送り）は飛ばす（MC6）。

    ``items`` の各要素 = ``{step_id, family, kind_key, analysis_family, evidence_quote}``。
    戻り値 ``{"created": [行…], "skipped": [step_id…]}``。
    """
    did = _uuid(document_id)
    if did is None:
        return {"created": [], "skipped": []}
    taken = steps_with_any_reading(session, did)
    created: list[dict] = []
    skipped: list[str] = []
    for item in items or []:
        sid = _uuid(item.get("step_id"))
        if sid is None or sid in taken:
            skipped.append(str(item.get("step_id") or ""))
            continue
        taken.add(sid)
        created.append(_insert(
            session, document_id=did, step_id=sid, family=str(item.get("family") or ""),
            kind_key=str(item.get("kind_key") or ""), analysis_family=str(item.get("analysis_family") or ""),
            evidence_quote=str(item.get("evidence_quote") or ""), origin=schema.READING_ORIGIN_AI,
            status=schema.READING_CANDIDATE, basis=basis or {}, created_by=created_by, decided=False,
        ))
    return {"created": created, "skipped": skipped}


def decide(session: Any, *, reading_id: Any, action: str, actor_id: Any) -> dict:
    """確定（candidate → confirmed）・見送り（candidate / confirmed → dismissed）。行は消さない。"""
    row = get(session, reading_id)
    if row is None:
        raise ReadingStateError("読み取りが見つかりません。")
    if action == schema.READING_ACTION_APPROVE:
        allowed, new_status = (schema.READING_CANDIDATE,), schema.READING_CONFIRMED
    elif action == schema.READING_ACTION_DISMISS:
        allowed, new_status = schema.READING_LIVE_STATUSES, schema.READING_DISMISSED
    else:
        raise ReadingStateError("action は approve か dismiss です。")
    if row["status"] not in allowed:
        raise ReadingStateError("この読み取りはすでに判断済みです。")
    raw = session.execute(
        sa_text(
            "UPDATE method_step_kinds AS r SET status = :status, decided_by = :by, decided_at = now(), "
            "updated_at = now() "
            "WHERE r.id = CAST(:id AS uuid) AND r.status = :old "
            f"RETURNING {_COLUMNS}"
        ),
        {"status": new_status, "by": None if actor_id is None else str(actor_id), "id": row["id"],
         "old": row["status"]},
    ).mappings().fetchone()
    if raw is None:
        raise ReadingStateError("この読み取りはすでに判断済みです。")
    return _row(raw)


def set_by_teacher(
    session: Any,
    *,
    document_id: Any,
    step_id: Any,
    family: str,
    kind_key: str,
    analysis_family: str,
    actor_id: Any,
) -> dict:
    """教員が手で付ける（確定で入れる）。前の生きている行は ``superseded`` に倒す（消さない）。"""
    did = _uuid(document_id)
    sid = _uuid(step_id)
    if did is None or sid is None:
        raise ReadingStateError("手順が見つかりません。")
    session.execute(
        sa_text(
            "UPDATE method_step_kinds SET status = 'superseded', updated_at = now() "
            "WHERE step_id = CAST(:s AS uuid) AND document_id = CAST(:d AS uuid) "
            "AND status IN ('candidate', 'confirmed')"
        ),
        {"s": sid, "d": did},
    )
    return _insert(
        session, document_id=did, step_id=sid, family=family, kind_key=kind_key or "",
        analysis_family=analysis_family or "", evidence_quote="", origin=schema.READING_ORIGIN_TEACHER,
        status=schema.READING_CONFIRMED, basis={}, created_by=actor_id, decided=True,
    )


__all__ = [
    "ReadingStateError",
    "decide",
    "find_live_step",
    "get",
    "insert_candidates",
    "load_live_steps",
    "load_step_readings",
    "set_by_teacher",
    "step_ref_keys",
    "steps_with_any_reading",
]
