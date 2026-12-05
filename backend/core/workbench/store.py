"""作業台（Workbench）の DB プリミティブ（枠・ノード・置き方・記録・部品・現れ方・指摘）。

正本: ``docs/features/workbench_design.md`` §4。DDL の正本は ``backend/db/102_workbench.sql``。

``core/simulation_bridge/store.py`` と同じ流儀:

- セッションは **呼び出し側が管理する**（``core/postgres.get_session()`` + try/finally）。
  本モジュールは commit / rollback / close を行わない。
- 第1引数は ``session``、それ以外はキーワード引数。SQL は ``sqlalchemy.text``。
- 戻り値は素の dict（uuid 列は ``::text``・時刻は ISO 文字列）。

不変条項:

- **WB1 持ち主は本人**: 全関数が ``owner_id`` を**必須キーワード引数**に取り、SQL の中で
  持ち主を絞る（枠の子の表は ``workbench_frames.owner_id`` との JOIN / EXISTS で絞る）。
  他人の行・存在しない行・UUID でない id はすべて ``None``（ルートが 404 に写す）。
  原理 ``enforce-condition-in-query-with-required-argument``。
- **WB3 読める論文の中でだけ働く**: 論文を指す書き込み・読み出しは
  ``allowed_document_ids`` を**必須キーワード引数**に取り、SQL の中で
  ``= ANY(:allowed)`` で絞る（空集合は SQL を出さずに空 / None = fail-closed）。
- **WB7 消さない**: 本モジュールに DELETE 文は無い。枠は archived・ノードは retired・
  部品は retired の状態遷移で退く。当てはまりの記録は追記のみ。
- **本人が置いた行を自動の計算が上書きしない**: ``upsert_vector_placements`` の
  ``ON CONFLICT DO UPDATE`` は ``WHERE source <> 'self'`` を伴う。
- ノードを足す・変えるたびに枠の ``revision`` を +1 する（§9 ``stale-derivative-served``）。
  範囲（scope）を変えたときも当てはまりが古くなるので +1 する。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy import text as sa_text

from core.workbench import schema

logger = logging.getLogger(__name__)


class WorkbenchStateError(ValueError):
    """語彙外・上限超え・状態として許されない操作（ルートは 422 に写す）。"""


# ---------------------------------------------------------------------------
# 値の正規化
# ---------------------------------------------------------------------------


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _uuid(value: Any) -> str | None:
    """UUID の形なら正規形の文字列、そうでなければ ``None``（DB へ不正な CAST を流さない）。"""
    text = _clean(value)
    if not text:
        return None
    try:
        return str(uuid.UUID(text))
    except (ValueError, AttributeError, TypeError):
        return None


def _require_owner(owner_id: Any) -> str:
    owner = _clean(owner_id)
    if not owner:
        raise WorkbenchStateError("owner_id is required")
    return owner


def _clip(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def allowed_set(allowed_document_ids: Iterable[Any] | None) -> list[str]:
    """読める論文の集合を UUID 正規形の並びにする（UUID でない要素は落とす）。"""
    out: set[str] = set()
    for item in allowed_document_ids or ():
        doc = _uuid(item)
        if doc:
            out.add(doc)
    return sorted(out)


def _mapping(row: Any) -> dict:
    if row is None:
        return {}
    if isinstance(row, Mapping):
        return dict(row)
    mapping = getattr(row, "_mapping", None)
    if mapping is not None:
        return dict(mapping)
    return dict(row)


def _normalize(row: Any, *, json_dict: Sequence[str] = (), json_list: Sequence[str] = ()) -> dict:
    data = _mapping(row)
    for key in json_dict:
        if key in data:
            data[key] = _loads(data[key], {}) or {}
    for key in json_list:
        if key in data:
            data[key] = _loads(data[key], []) or []
    for key in ("created_at", "updated_at", "computed_at", "shared_at"):
        if key in data:
            data[key] = _iso(data[key])
    return data


# ---------------------------------------------------------------------------
# 枠
# ---------------------------------------------------------------------------

_FRAME_SELECT = """
    f.id::text AS id, f.owner_id, f.title, f.question, f.scope_mode, f.scope_document_ids,
    f.status, f.revision, f.origin, f.rival_of_frame_id::text AS rival_of_frame_id,
    f.created_at, f.updated_at
"""


def _frame(row: Any) -> dict:
    return _normalize(row, json_list=("scope_document_ids",))


def _scope_ids(values: Iterable[Any] | None) -> list[str]:
    ids = allowed_set(values)
    if len(ids) > schema.MAX_SCOPE_DOCUMENTS:
        raise WorkbenchStateError("範囲に入れられる論文の数の上限を超えています。")
    return ids


def create_frame(
    session: Any,
    *,
    owner_id: str,
    title: str,
    question: str = "",
    scope_mode: str = schema.SCOPE_ALL_VISIBLE,
    scope_document_ids: Iterable[Any] | None = None,
    origin: str = schema.FRAME_ORIGIN_SELF,
    rival_of_frame_id: str | None = None,
) -> dict:
    """枠を作る。``rival_of_frame_id`` は本人の枠であるときだけ刻む（他人の枠は無視して NULL）。"""
    owner = _require_owner(owner_id)
    if scope_mode not in schema.SCOPE_MODES:
        raise WorkbenchStateError(f"invalid scope_mode: {scope_mode!r}")
    if origin not in schema.FRAME_ORIGINS:
        raise WorkbenchStateError(f"invalid origin: {origin!r}")
    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_frames AS f
                (owner_id, title, question, scope_mode, scope_document_ids, origin, rival_of_frame_id)
            VALUES (
                :owner_id, :title, :question, :scope_mode, CAST(:scope_document_ids AS jsonb), :origin,
                (SELECT r.id FROM workbench_frames r
                  WHERE r.id = CAST(:rival_of_frame_id AS uuid) AND r.owner_id = :owner_id)
            )
            RETURNING {_FRAME_SELECT}
            """
        ),
        {
            "owner_id": owner,
            "title": _clip(title, schema.MAX_TITLE_CHARS),
            "question": _clip(question, schema.MAX_QUESTION_CHARS),
            "scope_mode": scope_mode,
            "scope_document_ids": _dumps(_scope_ids(scope_document_ids)),
            "origin": origin,
            "rival_of_frame_id": _uuid(rival_of_frame_id),
        },
    ).mappings().fetchone()
    return _frame(row)


def list_frames(session: Any, *, owner_id: str, include_archived: bool = True) -> list[dict]:
    owner = _require_owner(owner_id)
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_FRAME_SELECT}
              FROM workbench_frames f
             WHERE f.owner_id = :owner_id
               AND (:include_archived OR f.status = 'active')
             ORDER BY f.updated_at DESC, f.created_at DESC
            """
        ),
        {"owner_id": owner, "include_archived": bool(include_archived)},
    ).mappings().fetchall()
    return [_frame(r) for r in rows or []]


def get_frame(session: Any, *, owner_id: str, frame_id: str) -> dict | None:
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return None
    row = session.execute(
        sa_text(
            f"""
            SELECT {_FRAME_SELECT}
              FROM workbench_frames f
             WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
            """
        ),
        {"frame_id": fid, "owner_id": owner},
    ).mappings().fetchone()
    return _frame(row) if row else None


def update_frame(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    title: str | None = None,
    question: str | None = None,
    scope_mode: str | None = None,
    scope_document_ids: Iterable[Any] | None = None,
    status: str | None = None,
) -> dict | None:
    """題・問い・範囲・状態を変える（範囲を変えたら revision を +1）。他人の枠は ``None``。"""
    current = get_frame(session, owner_id=owner_id, frame_id=frame_id)
    if current is None:
        return None
    if scope_mode is not None and scope_mode not in schema.SCOPE_MODES:
        raise WorkbenchStateError(f"invalid scope_mode: {scope_mode!r}")
    if status is not None and status not in schema.FRAME_STATUSES:
        raise WorkbenchStateError(f"invalid status: {status!r}")
    new_scope_ids = (
        _scope_ids(scope_document_ids) if scope_document_ids is not None else current["scope_document_ids"]
    )
    new_scope_mode = scope_mode if scope_mode is not None else current["scope_mode"]
    scope_changed = (
        new_scope_mode != current["scope_mode"]
        or sorted(new_scope_ids) != sorted(current["scope_document_ids"] or [])
    )
    row = session.execute(
        sa_text(
            f"""
            UPDATE workbench_frames AS f
               SET title = :title,
                   question = :question,
                   scope_mode = :scope_mode,
                   scope_document_ids = CAST(:scope_document_ids AS jsonb),
                   status = :status,
                   revision = f.revision + CASE WHEN :scope_changed THEN 1 ELSE 0 END,
                   updated_at = now()
             WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
            RETURNING {_FRAME_SELECT}
            """
        ),
        {
            "frame_id": current["id"],
            "owner_id": _require_owner(owner_id),
            "title": _clip(title, schema.MAX_TITLE_CHARS) if title is not None else current["title"],
            "question": (
                _clip(question, schema.MAX_QUESTION_CHARS) if question is not None else current["question"]
            ),
            "scope_mode": new_scope_mode,
            "scope_document_ids": _dumps(sorted(new_scope_ids)),
            "status": status if status is not None else current["status"],
            "scope_changed": bool(scope_changed),
        },
    ).mappings().fetchone()
    return _frame(row) if row else None


def _bump_revision(session: Any, *, owner_id: str, frame_id: str) -> int | None:
    row = session.execute(
        sa_text(
            """
            UPDATE workbench_frames
               SET revision = revision + 1, updated_at = now()
             WHERE id = CAST(:frame_id AS uuid) AND owner_id = :owner_id
            RETURNING revision
            """
        ),
        {"frame_id": frame_id, "owner_id": owner_id},
    ).fetchone()
    return int(row[0]) if row else None


# ---------------------------------------------------------------------------
# ノード
# ---------------------------------------------------------------------------

_NODE_SELECT = """
    n.id::text AS id, n.frame_id::text AS frame_id, n.kind, n.label, n.description,
    n.parent_id::text AS parent_id, n.order_index, n.status,
    (n.embedding IS NOT NULL) AS has_embedding, n.embedding_source_hash,
    n.created_at, n.updated_at
"""


def list_nodes(session: Any, *, owner_id: str, frame_id: str, include_retired: bool = True) -> list[dict]:
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return []
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_NODE_SELECT}
              FROM workbench_frame_nodes n
              JOIN workbench_frames f ON f.id = n.frame_id
             WHERE n.frame_id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
               AND (:include_retired OR n.status = 'active')
             ORDER BY n.order_index, n.created_at
            """
        ),
        {"frame_id": fid, "owner_id": owner, "include_retired": bool(include_retired)},
    ).mappings().fetchall()
    return [_normalize(r) for r in rows or []]


def get_node(session: Any, *, owner_id: str, frame_id: str, node_id: str) -> dict | None:
    owner = _require_owner(owner_id)
    fid, nid = _uuid(frame_id), _uuid(node_id)
    if not fid or not nid:
        return None
    row = session.execute(
        sa_text(
            f"""
            SELECT {_NODE_SELECT}
              FROM workbench_frame_nodes n
              JOIN workbench_frames f ON f.id = n.frame_id
             WHERE n.id = CAST(:node_id AS uuid) AND n.frame_id = CAST(:frame_id AS uuid)
               AND f.owner_id = :owner_id
            """
        ),
        {"node_id": nid, "frame_id": fid, "owner_id": owner},
    ).mappings().fetchone()
    return _normalize(row) if row else None


def _count_nodes(session: Any, *, frame_id: str) -> int:
    row = session.execute(
        sa_text("SELECT COUNT(*) FROM workbench_frame_nodes WHERE frame_id = CAST(:frame_id AS uuid)"),
        {"frame_id": frame_id},
    ).fetchone()
    return int(row[0]) if row else 0


def _parent_ok(session: Any, *, frame_id: str, parent_id: str | None, self_id: str | None = None) -> bool:
    if parent_id is None:
        return True
    if self_id and parent_id == self_id:
        return False
    row = session.execute(
        sa_text(
            "SELECT 1 FROM workbench_frame_nodes "
            "WHERE id = CAST(:parent_id AS uuid) AND frame_id = CAST(:frame_id AS uuid)"
        ),
        {"parent_id": parent_id, "frame_id": frame_id},
    ).fetchone()
    return row is not None


def create_node(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    kind: str,
    label: str,
    description: str = "",
    parent_id: str | None = None,
    order_index: int | None = None,
) -> dict | None:
    """ノードを足し、枠の revision を +1 する。他人の枠は ``None``。"""
    frame = get_frame(session, owner_id=owner_id, frame_id=frame_id)
    if frame is None:
        return None
    if kind not in schema.NODE_KINDS:
        raise WorkbenchStateError(f"invalid kind: {kind!r}")
    text_label = _clip(label, schema.MAX_LABEL_CHARS)
    if not text_label:
        raise WorkbenchStateError("ノードの名前を入れてください。")
    if _count_nodes(session, frame_id=frame["id"]) >= schema.MAX_NODES_PER_FRAME:
        raise WorkbenchStateError("1 つの枠に置けるノードの上限に達しています。")
    parent = _uuid(parent_id) if parent_id else None
    if parent_id and not parent:
        raise WorkbenchStateError("親のノードが見つかりません。")
    if not _parent_ok(session, frame_id=frame["id"], parent_id=parent):
        raise WorkbenchStateError("親のノードが見つかりません。")
    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_frame_nodes AS n
                (frame_id, kind, label, description, parent_id, order_index)
            SELECT f.id, :kind, :label, :description, CAST(:parent_id AS uuid),
                   COALESCE(:order_index,
                            (SELECT COALESCE(MAX(x.order_index), -1) + 1
                               FROM workbench_frame_nodes x WHERE x.frame_id = f.id))
              FROM workbench_frames f
             WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
            RETURNING {_NODE_SELECT}
            """
        ),
        {
            "frame_id": frame["id"],
            "owner_id": _require_owner(owner_id),
            "kind": kind,
            "label": text_label,
            "description": _clip(description, schema.MAX_DESCRIPTION_CHARS),
            "parent_id": parent,
            "order_index": int(order_index) if order_index is not None else None,
        },
    ).mappings().fetchone()
    if not row:
        return None
    _bump_revision(session, owner_id=_require_owner(owner_id), frame_id=frame["id"])
    return _normalize(row)


_NODE_UNSET = object()


def update_node(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    node_id: str,
    label: str | None = None,
    description: str | None = None,
    kind: str | None = None,
    parent_id: Any = _NODE_UNSET,
    order_index: int | None = None,
    status: str | None = None,
) -> dict | None:
    """ノードを変える・退かせる（何か変わったら revision を +1）。他人の行は ``None``。

    ``parent_id`` は省略で据え置き、``None`` で親なし。ラベル・説明を変えても埋め込みは
    そのまま残り、``embedding_source_hash`` の不一致で次の当てはまり計算が作り直す。
    """
    current = get_node(session, owner_id=owner_id, frame_id=frame_id, node_id=node_id)
    if current is None:
        return None
    if kind is not None and kind not in schema.NODE_KINDS:
        raise WorkbenchStateError(f"invalid kind: {kind!r}")
    if status is not None and status not in schema.NODE_STATUSES:
        raise WorkbenchStateError(f"invalid status: {status!r}")
    new = {
        "label": _clip(label, schema.MAX_LABEL_CHARS) if label is not None else current["label"],
        "description": (
            _clip(description, schema.MAX_DESCRIPTION_CHARS) if description is not None else current["description"]
        ),
        "kind": kind if kind is not None else current["kind"],
        "order_index": int(order_index) if order_index is not None else int(current["order_index"] or 0),
        "status": status if status is not None else current["status"],
        "parent_id": current["parent_id"],
    }
    if not new["label"]:
        raise WorkbenchStateError("ノードの名前を入れてください。")
    if parent_id is not _NODE_UNSET:
        parent = _uuid(parent_id) if parent_id else None
        if parent_id and not parent:
            raise WorkbenchStateError("親のノードが見つかりません。")
        if not _parent_ok(session, frame_id=current["frame_id"], parent_id=parent, self_id=current["id"]):
            raise WorkbenchStateError("親のノードが見つかりません。")
        new["parent_id"] = parent
    changed = any(new[key] != current.get(key) for key in new)
    if not changed:
        return current
    row = session.execute(
        sa_text(
            f"""
            UPDATE workbench_frame_nodes AS n
               SET label = :label, description = :description, kind = :kind,
                   parent_id = CAST(:parent_id AS uuid), order_index = :order_index,
                   status = :status, updated_at = now()
              FROM workbench_frames f
             WHERE n.id = CAST(:node_id AS uuid) AND n.frame_id = f.id
               AND f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
            RETURNING {_NODE_SELECT}
            """
        ),
        {**new, "node_id": current["id"], "frame_id": current["frame_id"], "owner_id": _require_owner(owner_id)},
    ).mappings().fetchone()
    if not row:
        return None
    _bump_revision(session, owner_id=_require_owner(owner_id), frame_id=current["frame_id"])
    return _normalize(row)


def load_node_embeddings(session: Any, *, owner_id: str, frame_id: str) -> dict[str, tuple[str, Any]]:
    """本人の枠の生きたノードの ``{node_id: (embedding_source_hash, 埋め込みの生値)}``。"""
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return {}
    rows = session.execute(
        sa_text(
            """
            SELECT n.id::text, n.embedding_source_hash, n.embedding::text
              FROM workbench_frame_nodes n
              JOIN workbench_frames f ON f.id = n.frame_id
             WHERE n.frame_id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
               AND n.status = 'active' AND n.embedding IS NOT NULL
            """
        ),
        {"frame_id": fid, "owner_id": owner},
    ).fetchall()
    return {str(r[0]): (str(r[1] or ""), r[2]) for r in rows or []}


def set_node_embeddings(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    embeddings: Mapping[str, tuple[Sequence[float], str]],
) -> int:
    """ノードの埋め込みを書く（``{node_id: (vector, source_hash)}``）。本人の枠の行だけ。"""
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return 0
    written = 0
    for node_id, (vector, source_hash) in embeddings.items():
        nid = _uuid(node_id)
        if not nid or not vector:
            continue
        literal = "[" + ",".join(repr(float(v)) for v in vector) + "]"
        row = session.execute(
            sa_text(
                """
                UPDATE workbench_frame_nodes AS n
                   SET embedding = CAST(:embedding AS vector), embedding_source_hash = :source_hash
                  FROM workbench_frames f
                 WHERE n.id = CAST(:node_id AS uuid) AND n.frame_id = f.id
                   AND f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
                RETURNING n.id
                """
            ),
            {
                "embedding": literal,
                "source_hash": str(source_hash or ""),
                "node_id": nid,
                "frame_id": fid,
                "owner_id": owner,
            },
        ).fetchone()
        if row:
            written += 1
    return written


# ---------------------------------------------------------------------------
# 置き方
# ---------------------------------------------------------------------------

_PLACEMENT_SELECT = """
    p.id::text AS id, p.frame_id::text AS frame_id, p.document_id::text AS document_id,
    p.node_id::text AS node_id, p.axis_key::text AS axis_key, p.source, p.status, p.nearness, p.note,
    p.frame_revision, p.created_at, p.updated_at
"""


def list_placements(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    allowed_document_ids: Iterable[Any],
) -> list[dict]:
    """本人の枠の置き方のうち、いま読める論文の行だけ（WB3）。"""
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    allowed = allowed_set(allowed_document_ids)
    if not fid or not allowed:
        return []
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_PLACEMENT_SELECT}
              FROM workbench_frame_placements p
              JOIN workbench_frames f ON f.id = p.frame_id
             WHERE p.frame_id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
               AND p.document_id::text = ANY(CAST(:allowed AS text[]))
             ORDER BY p.created_at
            """
        ),
        {"frame_id": fid, "owner_id": owner, "allowed": allowed},
    ).mappings().fetchall()
    return [_normalize(r) for r in rows or []]


def set_self_placement(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    document_id: str,
    action: str,
    allowed_document_ids: Iterable[Any],
    node_id: str | None = None,
    note: str | None = None,
    axis_id: str | None = None,
) -> dict | None:
    """本人が置く・外す・はみ出しにする（``schema.PLACEMENT_ACTIONS``）。

    他人の枠・読めない論文・UUID でない id は ``None``。``place`` のノードは同じ枠の
    生きた領域・概念でなければならない（``confirm`` は自動の位置をそのまま引き受ける）。

    置き方は論文 × 軸で 1 行（migration 104）。軸は ``place`` ならノードの属する軸、それ以外は
    ``axis_id``（軸ノードの id。省略 = 軸の外のまとまり ``schema.NO_AXIS_KEY``）。
    """
    owner = _require_owner(owner_id)
    if action not in schema.PLACEMENT_ACTIONS:
        raise WorkbenchStateError(f"invalid action: {action!r}")
    frame = get_frame(session, owner_id=owner, frame_id=frame_id)
    doc = _uuid(document_id)
    allowed = allowed_set(allowed_document_ids)
    if frame is None or not doc or doc not in allowed:
        return None

    from core.workbench.fit import node_axis_keys  # 循環 import を避ける（fit は store を import する）

    node_axis = node_axis_keys(list_nodes(session, owner_id=owner, frame_id=frame["id"]))
    doc_rows = list_placements(session, owner_id=owner, frame_id=frame["id"], allowed_document_ids=[doc])

    def _axis_of(row: Mapping[str, Any]) -> str:
        return node_axis.get(row.get("node_id") or "", row.get("axis_key") or schema.NO_AXIS_KEY)

    if action == schema.PLACEMENT_ACTION_PLACE:
        axis = node_axis.get(_uuid(node_id) or "", schema.NO_AXIS_KEY)
    elif _uuid(axis_id):
        axis = _uuid(axis_id)
    else:
        # 軸を指定しない呼び出し（1 軸・軸なしの枠の従来の形）: 論文の行が 1 つの軸にしか無ければ
        # その軸、枠の置けるノードが 1 つの軸にまとまっていればその軸、どちらでもなければ軸の外。
        row_axes = {_axis_of(r) for r in doc_rows}
        frame_axes = set(node_axis.values())
        if len(row_axes) == 1:
            axis = next(iter(row_axes))
        elif len(frame_axes) == 1:
            axis = next(iter(frame_axes))
        else:
            axis = schema.NO_AXIS_KEY

    existing = None
    for row in doc_rows:
        if _axis_of(row) == axis:
            existing = row

    source = schema.PLACEMENT_SOURCE_SELF
    status = schema.PLACEMENT_STATUS_CONFIRMED
    nearness = None
    target_node: str | None = None
    if action == schema.PLACEMENT_ACTION_PLACE:
        target_node = _uuid(node_id)
        node = (
            get_node(session, owner_id=owner, frame_id=frame["id"], node_id=target_node) if target_node else None
        )
        if (
            node is None
            or node.get("status") != schema.NODE_STATUS_ACTIVE
            or node.get("kind") not in schema.PLACEABLE_NODE_KINDS
        ):
            raise WorkbenchStateError("置き先のノードは、この枠の生きた領域か概念を選んでください。")
    elif action == schema.PLACEMENT_ACTION_CONFIRM:
        if not existing or not existing.get("node_id"):
            raise WorkbenchStateError("自動で置かれた位置がまだありません。")
        target_node = existing["node_id"]
        nearness = existing.get("nearness")
    elif action == schema.PLACEMENT_ACTION_REJECT:
        status = schema.PLACEMENT_STATUS_REJECTED
    elif action == schema.PLACEMENT_ACTION_RELEASE:
        source = schema.PLACEMENT_SOURCE_VECTOR
        status = schema.PLACEMENT_STATUS_PROPOSED

    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_frame_placements AS p
                (frame_id, document_id, axis_key, node_id, source, status, nearness, note, frame_revision)
            SELECT f.id, CAST(:document_id AS uuid), CAST(:axis_key AS uuid), CAST(:node_id AS uuid),
                   :source, :status, :nearness, :note, f.revision
              FROM workbench_frames f
             WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
               AND CAST(:document_id AS text) = ANY(CAST(:allowed AS text[]))
            ON CONFLICT (frame_id, document_id, axis_key) DO UPDATE
               SET node_id = EXCLUDED.node_id, source = EXCLUDED.source, status = EXCLUDED.status,
                   nearness = EXCLUDED.nearness,
                   note = CASE WHEN :note_given THEN EXCLUDED.note ELSE p.note END,
                   frame_revision = EXCLUDED.frame_revision, updated_at = now()
            RETURNING {_PLACEMENT_SELECT}
            """
        ),
        {
            "frame_id": frame["id"],
            "owner_id": owner,
            "document_id": doc,
            "allowed": allowed,
            "axis_key": axis,
            "node_id": target_node,
            "source": source,
            "status": status,
            "nearness": nearness,
            "note": _clip(note, schema.MAX_NOTE_CHARS),
            "note_given": note is not None,
        },
    ).mappings().fetchone()
    return _normalize(row) if row else None


def upsert_vector_placements(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    rows: Sequence[Mapping[str, Any]],
    allowed_document_ids: Iterable[Any],
    frame_revision: int,
) -> int:
    """自動の置き方を書く（``[{document_id, axis_key?, node_id|None, nearness|None}]``・論文 × 軸で 1 行）。

    **本人が置いた行（source='self'）は上書きしない**（``ON CONFLICT ... WHERE``）。
    読めない論文・他人の枠の行は SQL の中で落ちる。書いた行数を返す。
    """
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    allowed = allowed_set(allowed_document_ids)
    if not fid or not allowed:
        return 0
    written = 0
    for item in rows or ():
        doc = _uuid(item.get("document_id"))
        if not doc or doc not in allowed:
            continue
        node = _uuid(item.get("node_id"))
        axis = _uuid(item.get("axis_key")) or schema.NO_AXIS_KEY
        nearness = item.get("nearness") if item.get("nearness") in schema.NEARNESS_VALUES else None
        result = session.execute(
            sa_text(
                """
                INSERT INTO workbench_frame_placements AS p
                    (frame_id, document_id, axis_key, node_id, source, status, nearness, frame_revision)
                SELECT f.id, CAST(:document_id AS uuid), CAST(:axis_key AS uuid), CAST(:node_id AS uuid),
                       'vector', 'proposed', :nearness, :frame_revision
                  FROM workbench_frames f
                 WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
                   AND CAST(:document_id AS text) = ANY(CAST(:allowed AS text[]))
                ON CONFLICT (frame_id, document_id, axis_key) DO UPDATE
                   SET node_id = EXCLUDED.node_id, nearness = EXCLUDED.nearness,
                       status = 'proposed', frame_revision = EXCLUDED.frame_revision, updated_at = now()
                 WHERE p.source <> 'self'
                RETURNING p.id
                """
            ),
            {
                "frame_id": fid,
                "owner_id": owner,
                "document_id": doc,
                "allowed": allowed,
                "axis_key": axis,
                "node_id": node if nearness else None,
                "nearness": nearness,
                "frame_revision": int(frame_revision),
            },
        ).fetchone()
        if result:
            written += 1
    return written


# ---------------------------------------------------------------------------
# 当てはまりの記録（追記のみ）
# ---------------------------------------------------------------------------

_FIT_SELECT = """
    t.id::text AS id, t.frame_id::text AS frame_id, t.frame_revision, t.computed_at,
    t.placed_count, t.overflow_count, t.detail
"""


def append_fit(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    frame_revision: int,
    placed_count: int,
    overflow_count: int,
    detail: Mapping[str, Any],
) -> dict | None:
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return None
    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_frame_fits AS t
                (frame_id, frame_revision, placed_count, overflow_count, detail)
            SELECT f.id, :frame_revision, :placed_count, :overflow_count, CAST(:detail AS jsonb)
              FROM workbench_frames f
             WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
            RETURNING {_FIT_SELECT}
            """
        ),
        {
            "frame_id": fid,
            "owner_id": owner,
            "frame_revision": int(frame_revision),
            "placed_count": int(placed_count),
            "overflow_count": int(overflow_count),
            "detail": _dumps(dict(detail or {})),
        },
    ).mappings().fetchone()
    return _normalize(row, json_dict=("detail",)) if row else None


def list_fits(session: Any, *, owner_id: str, frame_id: str, limit: int = 2) -> list[dict]:
    """新しい順の当てはまりの記録（既定は直近 2 回）。"""
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return []
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_FIT_SELECT}
              FROM workbench_frame_fits t
              JOIN workbench_frames f ON f.id = t.frame_id
             WHERE t.frame_id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
             ORDER BY t.computed_at DESC, t.id DESC
             LIMIT :limit
            """
        ),
        {"frame_id": fid, "owner_id": owner, "limit": max(1, int(limit))},
    ).mappings().fetchall()
    return [_normalize(r, json_dict=("detail",)) for r in rows or []]


# ---------------------------------------------------------------------------
# 自分の部品
# ---------------------------------------------------------------------------

_PART_SELECT = """
    w.id::text AS id, w.owner_id, w.layer, w.name, w.statement, w.interface, w.status,
    w.shared_entry_id::text AS shared_entry_id, w.shared_at, w.created_at, w.updated_at,
    w.attack_reading
"""


def normalize_interface(value: Any) -> dict[str, list[str]]:
    """``interface`` を 4 欄の文字列配列に揃える（欄外のキーは落とす・上限で切る）。"""
    data = value if isinstance(value, Mapping) else {}
    out: dict[str, list[str]] = {}
    for key in schema.PART_INTERFACE_KEYS:
        items = data.get(key) or []
        if isinstance(items, str):
            items = [items]
        cleaned = [_clip(v, schema.MAX_INTERFACE_ITEM_CHARS) for v in items if _clip(v, 1)]
        out[key] = cleaned[: schema.MAX_INTERFACE_ITEMS]
    return out


def _part(row: Any) -> dict:
    data = _normalize(row, json_dict=("interface", "attack_reading"))
    data["interface"] = normalize_interface(data.get("interface"))
    if data.get("layer") == schema.PART_LAYER_ATTACK_READING:
        data["attack_reading"] = schema.normalize_attack_reading(data.get("attack_reading"))
    else:
        data["attack_reading"] = {}
    return data


def _checked_attack_reading(value: Any, allowed_document_ids: Iterable[Any] | None) -> dict:
    """攻略の読みの本文を揃え、論文が読める論文の中にあるかを確かめる（WB3）。無ければ 422 用の例外。"""
    reading = schema.normalize_attack_reading(value)
    if not reading["document_id"] or reading["document_id"] not in allowed_set(allowed_document_ids):
        raise WorkbenchStateError(schema.FACT_ATTACK_READING_DOCUMENT)
    return reading


def create_part(
    session: Any,
    *,
    owner_id: str,
    layer: str,
    name: str,
    statement: str = "",
    interface: Any = None,
    status: str = schema.PART_STATUS_DRAFT,
    attack_reading: Any = None,
    allowed_document_ids: Iterable[Any] | None = None,
) -> dict:
    """部品を作る。``layer='attack_reading'`` のときは ``attack_reading`` の論文が
    ``allowed_document_ids``（読める論文）の中に無ければ例外（WB3）。ほかの種別では ``attack_reading`` を無視する。"""
    owner = _require_owner(owner_id)
    if layer not in schema.PART_LAYERS_ALL:
        raise WorkbenchStateError(f"invalid layer: {layer!r}")
    if status not in schema.PART_STATUSES or status == schema.PART_STATUS_RETIRED:
        raise WorkbenchStateError(f"invalid status: {status!r}")
    text_name = _clip(name, schema.MAX_LABEL_CHARS)
    if not text_name:
        raise WorkbenchStateError("部品の名前を入れてください。")
    reading = (
        _checked_attack_reading(attack_reading, allowed_document_ids)
        if layer == schema.PART_LAYER_ATTACK_READING else {}
    )
    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_parts AS w (owner_id, layer, name, statement, interface, status, attack_reading)
            VALUES (:owner_id, :layer, :name, :statement, CAST(:interface AS jsonb), :status,
                    CAST(:attack_reading AS jsonb))
            RETURNING {_PART_SELECT}
            """
        ),
        {
            "owner_id": owner,
            "layer": layer,
            "name": text_name,
            "statement": _clip(statement, schema.MAX_STATEMENT_CHARS),
            "interface": _dumps(normalize_interface(interface)),
            "status": status,
            "attack_reading": _dumps(reading),
        },
    ).mappings().fetchone()
    return _part(row)


def list_parts(session: Any, *, owner_id: str, include_retired: bool = True) -> list[dict]:
    owner = _require_owner(owner_id)
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_PART_SELECT}
              FROM workbench_parts w
             WHERE w.owner_id = :owner_id
               AND (:include_retired OR w.status <> 'retired')
             ORDER BY w.updated_at DESC, w.created_at DESC
            """
        ),
        {"owner_id": owner, "include_retired": bool(include_retired)},
    ).mappings().fetchall()
    return [_part(r) for r in rows or []]


def get_part(session: Any, *, owner_id: str, part_id: str) -> dict | None:
    owner = _require_owner(owner_id)
    pid = _uuid(part_id)
    if not pid:
        return None
    row = session.execute(
        sa_text(f"SELECT {_PART_SELECT} FROM workbench_parts w WHERE w.id = CAST(:id AS uuid) AND w.owner_id = :owner_id"),
        {"id": pid, "owner_id": owner},
    ).mappings().fetchone()
    return _part(row) if row else None


def update_part(
    session: Any,
    *,
    owner_id: str,
    part_id: str,
    layer: str | None = None,
    name: str | None = None,
    statement: str | None = None,
    interface: Any = None,
    status: str | None = None,
    attack_reading: Any = None,
    allowed_document_ids: Iterable[Any] | None = None,
) -> dict | None:
    current = get_part(session, owner_id=owner_id, part_id=part_id)
    if current is None:
        return None
    if layer is not None and layer not in schema.PART_LAYERS_ALL:
        raise WorkbenchStateError(f"invalid layer: {layer!r}")
    is_attack = current.get("layer") == schema.PART_LAYER_ATTACK_READING
    if layer is not None and (layer == schema.PART_LAYER_ATTACK_READING) != is_attack:
        raise WorkbenchStateError(schema.FACT_ATTACK_READING_LAYER_FIXED)
    reading = current.get("attack_reading") or {}
    if is_attack and attack_reading is not None:
        reading = _checked_attack_reading(attack_reading, allowed_document_ids)
    if status is not None and status not in schema.PART_STATUSES:
        raise WorkbenchStateError(f"invalid status: {status!r}")
    new_name = _clip(name, schema.MAX_LABEL_CHARS) if name is not None else current["name"]
    if not new_name:
        raise WorkbenchStateError("部品の名前を入れてください。")
    row = session.execute(
        sa_text(
            f"""
            UPDATE workbench_parts AS w
               SET layer = :layer, name = :name, statement = :statement,
                   interface = CAST(:interface AS jsonb), status = :status,
                   attack_reading = CAST(:attack_reading AS jsonb), updated_at = now()
             WHERE w.id = CAST(:id AS uuid) AND w.owner_id = :owner_id
            RETURNING {_PART_SELECT}
            """
        ),
        {
            "id": current["id"],
            "owner_id": _require_owner(owner_id),
            "layer": layer if layer is not None else current["layer"],
            "name": new_name,
            "statement": (
                _clip(statement, schema.MAX_STATEMENT_CHARS) if statement is not None else current["statement"]
            ),
            "interface": _dumps(
                normalize_interface(interface) if interface is not None else current["interface"]
            ),
            "status": status if status is not None else current["status"],
            "attack_reading": _dumps(reading if is_attack else {}),
        },
    ).mappings().fetchone()
    return _part(row) if row else None


def mark_part_shared(session: Any, *, owner_id: str, part_id: str, entry_id: str) -> dict | None:
    """共通ライブラリの候補エントリを刻む（本人の部品だけ）。"""
    owner = _require_owner(owner_id)
    pid, eid = _uuid(part_id), _uuid(entry_id)
    if not pid or not eid:
        return None
    row = session.execute(
        sa_text(
            f"""
            UPDATE workbench_parts AS w
               SET shared_entry_id = CAST(:entry_id AS uuid), shared_at = now(), updated_at = now()
             WHERE w.id = CAST(:id AS uuid) AND w.owner_id = :owner_id
            RETURNING {_PART_SELECT}
            """
        ),
        {"id": pid, "owner_id": owner, "entry_id": eid},
    ).mappings().fetchone()
    return _part(row) if row else None


# ---------------------------------------------------------------------------
# 部品の現れ方（DELETE は作らない）
# ---------------------------------------------------------------------------

_INSTANCE_SELECT = """
    i.id::text AS id, i.part_id::text AS part_id, i.document_id::text AS document_id,
    i.element_type, i.element_id, i.symbol_map, i.quote, i.note, i.created_at
"""


def _symbol_map(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, str] = {}
    for key, val in list(value.items())[: schema.MAX_INTERFACE_ITEMS]:
        k = _clip(key, schema.MAX_INTERFACE_ITEM_CHARS)
        if k:
            out[k] = _clip(val, schema.MAX_INTERFACE_ITEM_CHARS)
    return out


def add_instance(
    session: Any,
    *,
    owner_id: str,
    part_id: str,
    document_id: str,
    element_type: str,
    allowed_document_ids: Iterable[Any],
    element_id: str = "",
    symbol_map: Any = None,
    quote: str = "",
    note: str = "",
) -> dict | None:
    """現れ方を結ぶ。他人の部品・読めない論文は ``None``（SQL の中で絞る）。"""
    owner = _require_owner(owner_id)
    if element_type not in schema.INSTANCE_ELEMENT_TYPES:
        raise WorkbenchStateError(f"invalid element_type: {element_type!r}")
    pid, doc = _uuid(part_id), _uuid(document_id)
    allowed = allowed_set(allowed_document_ids)
    if not pid or not doc or doc not in allowed:
        return None
    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_part_instances AS i
                (part_id, document_id, element_type, element_id, symbol_map, quote, note)
            SELECT w.id, CAST(:document_id AS uuid), :element_type, :element_id,
                   CAST(:symbol_map AS jsonb), :quote, :note
              FROM workbench_parts w
             WHERE w.id = CAST(:part_id AS uuid) AND w.owner_id = :owner_id
               AND CAST(:document_id AS text) = ANY(CAST(:allowed AS text[]))
            RETURNING {_INSTANCE_SELECT}
            """
        ),
        {
            "part_id": pid,
            "owner_id": owner,
            "document_id": doc,
            "allowed": allowed,
            "element_type": element_type,
            "element_id": _clip(element_id, schema.MAX_LABEL_CHARS),
            "symbol_map": _dumps(_symbol_map(symbol_map)),
            "quote": _clip(quote, schema.MAX_QUOTE_CHARS),
            "note": _clip(note, schema.MAX_NOTE_CHARS),
        },
    ).mappings().fetchone()
    return _normalize(row, json_dict=("symbol_map",)) if row else None


def list_instances(
    session: Any,
    *,
    owner_id: str,
    part_id: str,
    allowed_document_ids: Iterable[Any],
) -> list[dict]:
    owner = _require_owner(owner_id)
    pid = _uuid(part_id)
    allowed = allowed_set(allowed_document_ids)
    if not pid or not allowed:
        return []
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_INSTANCE_SELECT}
              FROM workbench_part_instances i
              JOIN workbench_parts w ON w.id = i.part_id
             WHERE i.part_id = CAST(:part_id AS uuid) AND w.owner_id = :owner_id
               AND i.document_id::text = ANY(CAST(:allowed AS text[]))
             ORDER BY i.created_at
            """
        ),
        {"part_id": pid, "owner_id": owner, "allowed": allowed},
    ).mappings().fetchall()
    return [_normalize(r, json_dict=("symbol_map",)) for r in rows or []]


# ---------------------------------------------------------------------------
# AI の指摘（作成は後続の AI 実装が呼ぶ。ここは CRUD まで）
# ---------------------------------------------------------------------------

_CHALLENGE_SELECT = """
    c.id::text AS id, c.frame_id::text AS frame_id, c.kind, c.document_id::text AS document_id,
    c.statement, c.evidence_quote, c.status, c.response_note, c.frame_revision,
    c.created_at, c.updated_at
"""


def create_challenge(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    statement: str,
    evidence_quote: str,
    allowed_document_ids: Iterable[Any],
    kind: str = schema.CHALLENGE_KIND_COUNTEREXAMPLE,
    document_id: str | None = None,
) -> dict | None:
    """指摘を 1 行足す（本人の枠・読める論文だけ。論文を指さない指摘も可）。"""
    owner = _require_owner(owner_id)
    if kind not in schema.CHALLENGE_KINDS:
        raise WorkbenchStateError(f"invalid kind: {kind!r}")
    fid = _uuid(frame_id)
    if not fid:
        return None
    doc = _uuid(document_id) if document_id else None
    allowed = allowed_set(allowed_document_ids)
    if document_id and (not doc or doc not in allowed):
        return None
    row = session.execute(
        sa_text(
            f"""
            INSERT INTO workbench_challenges AS c
                (frame_id, kind, document_id, statement, evidence_quote, frame_revision)
            SELECT f.id, :kind, CAST(:document_id AS uuid), :statement, :evidence_quote, f.revision
              FROM workbench_frames f
             WHERE f.id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
               AND (CAST(:document_id AS text) IS NULL
                    OR CAST(:document_id AS text) = ANY(CAST(:allowed AS text[])))
            RETURNING {_CHALLENGE_SELECT}
            """
        ),
        {
            "frame_id": fid,
            "owner_id": owner,
            "kind": kind,
            "document_id": doc,
            "allowed": allowed,
            "statement": _clip(statement, schema.MAX_STATEMENT_CHARS),
            "evidence_quote": _clip(evidence_quote, schema.MAX_QUOTE_CHARS),
        },
    ).mappings().fetchone()
    return _normalize(row) if row else None


def list_challenges(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    status: str | None = None,
) -> list[dict]:
    owner = _require_owner(owner_id)
    fid = _uuid(frame_id)
    if not fid:
        return []
    if status is not None and status not in schema.CHALLENGE_STATUSES:
        raise WorkbenchStateError(f"invalid status: {status!r}")
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_CHALLENGE_SELECT}
              FROM workbench_challenges c
              JOIN workbench_frames f ON f.id = c.frame_id
             WHERE c.frame_id = CAST(:frame_id AS uuid) AND f.owner_id = :owner_id
               AND (CAST(:status AS text) IS NULL OR c.status = CAST(:status AS text))
             ORDER BY c.created_at DESC
            """
        ),
        {"frame_id": fid, "owner_id": owner, "status": status},
    ).mappings().fetchall()
    return [_normalize(r) for r in rows or []]


def get_challenge(session: Any, *, owner_id: str, challenge_id: str) -> dict | None:
    owner = _require_owner(owner_id)
    cid = _uuid(challenge_id)
    if not cid:
        return None
    row = session.execute(
        sa_text(
            f"""
            SELECT {_CHALLENGE_SELECT}
              FROM workbench_challenges c
              JOIN workbench_frames f ON f.id = c.frame_id
             WHERE c.id = CAST(:id AS uuid) AND f.owner_id = :owner_id
            """
        ),
        {"id": cid, "owner_id": owner},
    ).mappings().fetchone()
    return _normalize(row) if row else None


def respond_challenge(
    session: Any,
    *,
    owner_id: str,
    challenge_id: str,
    status: str,
    response_note: str,
) -> dict | None:
    """指摘に応じる（``addressed`` + どう直したか / ``dismissed`` + 理由。どちらも文が必須）。"""
    owner = _require_owner(owner_id)
    if status not in schema.CHALLENGE_RESPONSE_STATUSES:
        raise WorkbenchStateError(f"invalid status: {status!r}")
    note = _clip(response_note, schema.MAX_NOTE_CHARS)
    if not note:
        raise WorkbenchStateError("どう応じたかを一言書いてください。")
    cid = _uuid(challenge_id)
    if not cid:
        return None
    row = session.execute(
        sa_text(
            f"""
            UPDATE workbench_challenges AS c
               SET status = :status, response_note = :response_note, updated_at = now()
              FROM workbench_frames f
             WHERE c.id = CAST(:id AS uuid) AND c.frame_id = f.id AND f.owner_id = :owner_id
            RETURNING {_CHALLENGE_SELECT}
            """
        ),
        {"id": cid, "owner_id": owner, "status": status, "response_note": note},
    ).mappings().fetchone()
    return _normalize(row) if row else None


__all__ = [
    "WorkbenchStateError",
    "add_instance",
    "allowed_set",
    "append_fit",
    "create_challenge",
    "create_frame",
    "create_node",
    "create_part",
    "get_challenge",
    "get_frame",
    "get_node",
    "get_part",
    "list_challenges",
    "list_fits",
    "list_frames",
    "list_instances",
    "list_nodes",
    "list_parts",
    "list_placements",
    "load_node_embeddings",
    "mark_part_shared",
    "normalize_interface",
    "respond_challenge",
    "set_node_embeddings",
    "set_self_placement",
    "update_frame",
    "update_node",
    "update_part",
    "upsert_vector_placements",
]
