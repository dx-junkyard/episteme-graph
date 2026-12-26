"""紹介の枠の永続化（SQL の正本）。

設計書: ``docs/features/reading_path_design.md`` §3〜§5。

- **DELETE 文を持たない**（RP7）。退役は ``status`` の遷移。
- 書き手の操作は全関数が ``owner_id`` を必須で受け、SQL の中で持ち主を絞る（他人の行は ``None`` = 404）。
- 読み手の絞り（本人が書いたもの・所属グループ宛て・公開）も SQL の中で行う（RP2）。
- 論文の題は ``allowed_document_ids`` を**必須キーワード引数**で受け、``ANY(:doc_ids)`` で可視集合との積だけを
  引く（RP3。空集合は SQL を発行しない）。

FastAPI を import しない。セッションの寿命は呼び出し側。
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from core.reading_paths.schema import STATUS_ACTIVE, STATUS_RETIRED, STATUSES


class ReadingPathConflictError(Exception):
    """``revision`` が一致しない（route は 409）。"""


_COLUMNS = (
    "id::text AS id, owner_id::text AS owner_id, title, intro, visibility, "
    "group_id::text AS group_id, items, status, revision, created_at, updated_at"
)


def _sa_text(sql: str):
    from sqlalchemy import text as sa_text

    return sa_text(sql)


def _row_to_dict(row: Any) -> dict:
    data = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
    items = data.get("items")
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except ValueError:
            items = []
    data["items"] = items if isinstance(items, list) else []
    for key in ("created_at", "updated_at"):
        value = data.get(key)
        if value is not None and hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return data


def create_path(
    session: Any,
    *,
    owner_id: str,
    title: str,
    intro: str,
    visibility: str,
    group_id: str | None,
    items: list[dict],
) -> dict:
    row = session.execute(
        _sa_text(
            "INSERT INTO reading_paths (owner_id, title, intro, visibility, group_id, items) "
            "VALUES (CAST(:owner AS uuid), :title, :intro, :visibility, CAST(:group_id AS uuid), "
            "CAST(:items AS jsonb)) RETURNING " + _COLUMNS
        ),
        {
            "owner": owner_id,
            "title": title,
            "intro": intro,
            "visibility": visibility,
            "group_id": group_id,
            "items": json.dumps(items, ensure_ascii=False),
        },
    ).fetchone()
    return _row_to_dict(row)


def list_owned(session: Any, *, owner_id: str) -> list[dict]:
    rows = session.execute(
        _sa_text(
            "SELECT " + _COLUMNS + " FROM reading_paths "
            "WHERE owner_id = CAST(:owner AS uuid) ORDER BY status, updated_at DESC"
        ),
        {"owner": owner_id},
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_owned(session: Any, *, owner_id: str, path_id: str) -> dict | None:
    row = session.execute(
        _sa_text(
            "SELECT " + _COLUMNS + " FROM reading_paths "
            "WHERE id = CAST(:pid AS uuid) AND owner_id = CAST(:owner AS uuid)"
        ),
        {"pid": path_id, "owner": owner_id},
    ).fetchone()
    return _row_to_dict(row) if row else None


def update_path(
    session: Any,
    *,
    owner_id: str,
    path_id: str,
    expected_revision: int,
    title: str,
    intro: str,
    visibility: str,
    group_id: str | None,
    items: list[dict],
) -> dict | None:
    """全置換。行が無ければ ``None``、``revision`` 不一致は :class:`ReadingPathConflictError`。"""
    current = get_owned(session, owner_id=owner_id, path_id=path_id)
    if current is None:
        return None
    row = session.execute(
        _sa_text(
            "UPDATE reading_paths SET title = :title, intro = :intro, visibility = :visibility, "
            "group_id = CAST(:group_id AS uuid), items = CAST(:items AS jsonb), "
            "revision = revision + 1, updated_at = now() "
            "WHERE id = CAST(:pid AS uuid) AND owner_id = CAST(:owner AS uuid) AND revision = :rev "
            "RETURNING " + _COLUMNS
        ),
        {
            "pid": path_id,
            "owner": owner_id,
            "rev": int(expected_revision),
            "title": title,
            "intro": intro,
            "visibility": visibility,
            "group_id": group_id,
            "items": json.dumps(items, ensure_ascii=False),
        },
    ).fetchone()
    if row is None:
        raise ReadingPathConflictError()
    return _row_to_dict(row)


def set_status(session: Any, *, owner_id: str, path_id: str, status: str) -> tuple[dict, str] | None:
    """状態遷移（RP7）。``(新しい行, 前の状態)`` を返す。行が無ければ ``None``。"""
    if status not in STATUSES:
        raise ValueError(f"unknown status: {status!r}")
    current = get_owned(session, owner_id=owner_id, path_id=path_id)
    if current is None:
        return None
    row = session.execute(
        _sa_text(
            "UPDATE reading_paths SET status = :status, updated_at = now() "
            "WHERE id = CAST(:pid AS uuid) AND owner_id = CAST(:owner AS uuid) RETURNING " + _COLUMNS
        ),
        {"pid": path_id, "owner": owner_id, "status": status},
    ).fetchone()
    return _row_to_dict(row), str(current.get("status") or "")


_READABLE_WHERE = (
    "rp.status = '" + STATUS_ACTIVE + "' AND ("
    "rp.owner_id = CAST(:uid AS uuid) "
    "OR rp.visibility = 'public' "
    "OR (rp.visibility = 'group' AND rp.group_id IS NOT NULL AND EXISTS ("
    "SELECT 1 FROM group_members gm WHERE gm.group_id = rp.group_id AND gm.user_id = CAST(:uid AS uuid))))"
)


def list_readable(session: Any, *, user_id: str) -> list[dict]:
    """本人に宛てられた読む順（退役は出さない）。"""
    rows = session.execute(
        _sa_text(
            "SELECT " + ", ".join("rp." + c.strip() for c in _COLUMNS.split(", ")) +
            " FROM reading_paths rp WHERE " + _READABLE_WHERE + " ORDER BY rp.updated_at DESC"
        ),
        {"uid": user_id},
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_readable(session: Any, *, user_id: str, path_id: str) -> dict | None:
    row = session.execute(
        _sa_text(
            "SELECT " + ", ".join("rp." + c.strip() for c in _COLUMNS.split(", ")) +
            " FROM reading_paths rp WHERE rp.id = CAST(:pid AS uuid) AND " + _READABLE_WHERE
        ),
        {"uid": user_id, "pid": path_id},
    ).fetchone()
    return _row_to_dict(row) if row else None


def user_in_group(session: Any, *, user_id: str, group_id: str) -> bool:
    row = session.execute(
        _sa_text(
            "SELECT 1 FROM group_members WHERE group_id = CAST(:gid AS uuid) AND user_id = CAST(:uid AS uuid)"
        ),
        {"gid": group_id, "uid": user_id},
    ).fetchone()
    return row is not None


def fetch_document_rows(
    session: Any, document_ids: Iterable[str], *, allowed_document_ids: Iterable[str]
) -> dict[str, dict]:
    """``document_id -> {title, status}``。**可視集合との積だけ**を引く（RP3）。

    ``allowed_document_ids`` は必須。積が空なら SQL を発行しない（fail-closed）。
    """
    allowed = {str(d) for d in (allowed_document_ids or [])}
    wanted = [str(d) for d in (document_ids or []) if str(d) in allowed]
    if not wanted:
        return {}
    rows = session.execute(
        _sa_text(
            "SELECT id::text AS id, title, status FROM documents "
            "WHERE id::text = ANY(:doc_ids)"
        ),
        {"doc_ids": wanted},
    ).fetchall()
    out: dict[str, dict] = {}
    for row in rows:
        data = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
        out[str(data["id"])] = {"title": str(data.get("title") or ""), "status": data.get("status")}
    return out


def search_documents(session: Any, *, query: str, allowed_document_ids: Iterable[str], limit: int = 30) -> list[dict]:
    """書き手が項目に選べる論文（可視集合の中だけ・題の部分一致）。"""
    allowed = sorted({str(d) for d in (allowed_document_ids or [])})
    if not allowed:
        return []
    params: dict[str, Any] = {"doc_ids": allowed, "limit": int(limit)}
    where = "id::text = ANY(:doc_ids)"
    if query:
        where += " AND title ILIKE :q"
        params["q"] = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = session.execute(
        _sa_text(
            "SELECT id::text AS id, title, status FROM documents WHERE " + where +
            " ORDER BY created_at DESC LIMIT :limit"
        ),
        params,
    ).fetchall()
    return [
        {"document_id": str(r._mapping["id"]), "title": str(r._mapping["title"] or ""), "status": r._mapping["status"]}
        for r in rows
    ]


__all__ = [
    "ReadingPathConflictError",
    "STATUS_ACTIVE",
    "STATUS_RETIRED",
    "create_path",
    "fetch_document_rows",
    "get_owned",
    "get_readable",
    "list_owned",
    "list_readable",
    "search_documents",
    "set_status",
    "update_path",
    "user_in_group",
]
