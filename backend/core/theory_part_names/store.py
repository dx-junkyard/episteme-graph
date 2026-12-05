"""部品の短い名前 — 行の読み書き（``theory_part_names``・migration 103）。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12.3 / §12.5。
DDL の正本は ``backend/db/103_theory_part_names.sql``。

- セッションは呼び出し側が管理する（commit / rollback / close を行わない）。
- **PN5 行を消さない**: DELETE 文は無い。退かせるときは ``status`` を遷移させる。
- **PN4 作り直しで倒すのは candidate だけ**: ``candidate_flow.select_supersedable`` を通す。
  approved の行・教員が付けた行は上書きしない。見送り済みと同じ部品・同じ文字列は入れない。
- 戻り値は素の dict（uuid 列は ``::text``・時刻は ISO 文字列）。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.candidate_flow import select_supersedable
from core.theory_part_names import schema

logger = logging.getLogger(__name__)

_COLUMNS = (
    "id::text AS id, document_id::text AS document_id, part_key, part_kind, name, status, origin, "
    "basis, created_by, decided_by, created_at, decided_at"
)


class PartNameStateError(ValueError):
    """語彙外・状態として許されない操作（ルートは 409 / 422 に写す）。"""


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
        "part_key": str(raw.get("part_key") or ""),
        "part_kind": str(raw.get("part_kind") or ""),
        "name": str(raw.get("name") or ""),
        "status": str(raw.get("status") or ""),
        "origin": str(raw.get("origin") or ""),
        "basis": basis if isinstance(basis, dict) else {},
        "created_by": raw.get("created_by"),
        "decided_by": raw.get("decided_by"),
        "created_at": _iso(raw.get("created_at")),
        "decided_at": _iso(raw.get("decided_at")),
    }


def _fetchall(session: Any, sql: str, params: dict) -> list[dict]:
    return [_row(r) for r in session.execute(sa_text(sql), params).mappings().fetchall()]


def get(session: Any, name_id: Any) -> dict | None:
    """行 1 件。UUID でない・不在は ``None``（SQL を出さない / 404 に写す）。"""
    nid = _uuid(name_id)
    if nid is None:
        return None
    row = session.execute(
        sa_text(f"SELECT {_COLUMNS} FROM theory_part_names WHERE id = CAST(:id AS uuid)"),
        {"id": nid},
    ).mappings().fetchone()
    return _row(row) if row else None


def list_live(session: Any, document_id: Any) -> list[dict]:
    """live（candidate / approved）の行。部品ごとに 1 つ（部分一意索引）。"""
    did = _uuid(document_id)
    if did is None:
        return []
    return _fetchall(
        session,
        f"SELECT {_COLUMNS} FROM theory_part_names "
        "WHERE document_id = CAST(:d AS uuid) AND status IN ('candidate', 'approved') "
        "ORDER BY created_at, id",
        {"d": did},
    )


def dismissed_names(session: Any, document_id: Any) -> dict[str, set[str]]:
    """``{part_key: {casefold した見送り済みの名前}}``（PN4: 同じ文字列を再提案しない）。"""
    did = _uuid(document_id)
    if did is None:
        return {}
    rows = _fetchall(
        session,
        f"SELECT {_COLUMNS} FROM theory_part_names "
        "WHERE document_id = CAST(:d AS uuid) AND status = 'dismissed'",
        {"d": did},
    )
    out: dict[str, set[str]] = {}
    for row in rows:
        out.setdefault(row["part_key"], set()).add(schema.clean_name(row["name"]).casefold())
    return out


def _insert(
    session: Any, *, document_id: str, part_key: str, part_kind: str, name: str,
    status: str, origin: str, basis: Mapping[str, Any], created_by: Any, decided: bool,
) -> dict:
    row = session.execute(
        sa_text(
            "INSERT INTO theory_part_names "
            "(document_id, part_key, part_kind, name, status, origin, basis, created_by, decided_by, decided_at) "
            "VALUES (CAST(:d AS uuid), :k, :kind, :name, :status, :origin, CAST(:basis AS jsonb), :by, "
            ":decided_by, CASE WHEN :decided THEN now() ELSE NULL END) "
            f"RETURNING {_COLUMNS}"
        ),
        {
            "d": document_id, "k": part_key, "kind": part_kind, "name": name, "status": status,
            "origin": origin, "basis": json.dumps(dict(basis or {}), ensure_ascii=False),
            "by": None if created_by is None else str(created_by),
            "decided_by": (None if created_by is None else str(created_by)) if decided else None,
            "decided": decided,
        },
    ).mappings().fetchone()
    return _row(row)


def _set_status(session: Any, name_id: str, status: str, actor_id: Any) -> None:
    session.execute(
        sa_text(
            "UPDATE theory_part_names SET status = :s, decided_by = :by, decided_at = now() "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"s": status, "by": None if actor_id is None else str(actor_id), "id": name_id},
    )


def insert_candidates(
    session: Any, *, document_id: Any, items: Iterable[Mapping[str, Any]], created_by: Any = None,
) -> dict:
    """AI の候補を入れる。``items`` は ``{part_key, part_kind, name, basis?}``。

    - 同じ部品に approved（確定・教員が付けた）名前があれば入れない（PN4）。
    - 見送り済みと同じ文字列は入れない（PN4）。
    - その部品の既存の candidate だけを superseded に倒してから入れる。
    - 空の ``items`` では SQL を出さない。
    返り値は ``{created: [row], skipped: [{part_key, name, reason}]}``。
    """
    did = _uuid(document_id)
    wanted = [dict(i) for i in (items or [])]
    result: dict = {"created": [], "skipped": []}
    if did is None or not wanted:
        return result

    live = list_live(session, did)
    approved_keys = {r["part_key"] for r in live if r["status"] == schema.STATUS_APPROVED}
    dismissed = dismissed_names(session, did)

    accepted: list[dict] = []
    seen_keys: set[str] = set()
    for item in wanted:
        key = str(item.get("part_key") or "").strip()
        name = schema.clean_name(item.get("name"))
        kind = str(item.get("part_kind") or "")
        if not key or not name or kind not in schema.PART_KINDS:
            raise PartNameStateError("part_key / name / part_kind が不正です")
        if key in approved_keys or key in seen_keys:
            result["skipped"].append({"part_key": key, "name": name, "reason": "確定済みの名前があります。"})
            continue
        if name.casefold() in dismissed.get(key, set()):
            result["skipped"].append({"part_key": key, "name": name, "reason": schema.REASON_DISMISSED})
            continue
        seen_keys.add(key)
        accepted.append({"part_key": key, "part_kind": kind, "name": name, "basis": item.get("basis") or {}})

    if not accepted:
        return result

    keys = {a["part_key"] for a in accepted}
    for row in select_supersedable(
        [r for r in live if r["part_key"] in keys], vocab=schema.VOCAB
    ):
        _set_status(session, row["id"], schema.STATUS_SUPERSEDED, None)
    for item in accepted:
        result["created"].append(
            _insert(
                session, document_id=did, part_key=item["part_key"], part_kind=item["part_kind"],
                name=item["name"], status=schema.STATUS_CANDIDATE, origin=schema.ORIGIN_AI,
                basis=item["basis"], created_by=created_by, decided=False,
            )
        )
    return result


def approve(session: Any, *, name_id: Any, actor_id: Any) -> dict:
    """candidate → approved。approved は冪等（そのまま返す）。それ以外は ``PartNameStateError``。"""
    row = get(session, name_id)
    if row is None:
        raise PartNameStateError("not found")
    if row["status"] == schema.STATUS_APPROVED:
        return row
    if row["status"] != schema.STATUS_CANDIDATE:
        raise PartNameStateError("この名前はすでに確定・見送り・置き換え済みです。")
    _set_status(session, row["id"], schema.STATUS_APPROVED, actor_id)
    return get(session, row["id"]) or row


def dismiss(session: Any, *, name_id: Any, actor_id: Any) -> dict:
    """live（candidate / approved）→ dismissed。見送りは理由不要（名前は表示の補助）。"""
    row = get(session, name_id)
    if row is None:
        raise PartNameStateError("not found")
    if row["status"] == schema.STATUS_DISMISSED:
        return row
    if row["status"] not in schema.LIVE_STATUSES:
        raise PartNameStateError("この名前はすでに置き換え済みです。")
    _set_status(session, row["id"], schema.STATUS_DISMISSED, actor_id)
    return get(session, row["id"]) or row


def rename(session: Any, *, name_id: Any, name: str, actor_id: Any) -> dict:
    """教員が直す: 新しい行（origin=teacher・approved）を作り、旧行を superseded にする。"""
    old = get(session, name_id)
    if old is None:
        raise PartNameStateError("not found")
    if old["status"] not in schema.LIVE_STATUSES:
        raise PartNameStateError("この名前はすでに見送り・置き換え済みです。")
    cleaned = schema.clean_name(name)
    if not cleaned:
        raise PartNameStateError("名前が空です。")
    if len(cleaned) > schema.NAME_MAX_CHARS:
        raise PartNameStateError(schema.REASON_TOO_LONG.format(limit=schema.NAME_MAX_CHARS))
    if "\n" in str(name).strip():
        raise PartNameStateError(schema.REASON_MULTILINE)
    # 部分一意索引に当たらないよう、旧行を先に倒す。
    _set_status(session, old["id"], schema.STATUS_SUPERSEDED, actor_id)
    return _insert(
        session, document_id=old["document_id"], part_key=old["part_key"], part_kind=old["part_kind"],
        name=cleaned, status=schema.STATUS_APPROVED, origin=schema.ORIGIN_TEACHER,
        basis={"renamed_from": old["id"]}, created_by=actor_id, decided=True,
    )


def create_by_teacher(
    session: Any, *, document_id: Any, part_key: str, part_kind: str, name: str, actor_id: Any,
) -> dict:
    """教員が白紙から付ける: origin=teacher・approved。その部品の live 行は superseded にする。"""
    did = _uuid(document_id)
    if did is None:
        raise PartNameStateError("not found")
    key = str(part_key or "").strip()
    if not key:
        raise PartNameStateError("part_key が空です。")
    if part_kind not in schema.PART_KINDS:
        raise PartNameStateError("part_kind が不正です。")
    cleaned = schema.clean_name(name)
    if not cleaned:
        raise PartNameStateError("名前が空です。")
    if len(cleaned) > schema.NAME_MAX_CHARS:
        raise PartNameStateError(schema.REASON_TOO_LONG.format(limit=schema.NAME_MAX_CHARS))
    for row in list_live(session, did):
        if row["part_key"] == key:
            _set_status(session, row["id"], schema.STATUS_SUPERSEDED, actor_id)
    return _insert(
        session, document_id=did, part_key=key, part_kind=part_kind, name=cleaned,
        status=schema.STATUS_APPROVED, origin=schema.ORIGIN_TEACHER, basis={},
        created_by=actor_id, decided=True,
    )
