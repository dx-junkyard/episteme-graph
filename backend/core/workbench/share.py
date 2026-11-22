"""自分の部品を共通ライブラリの候補に出す（WB2: 本人の明示操作 1 つ・その先は既存の弁）。

既存のレジストリ関数（``core/library/store.py::create_entry``）で candidate エントリを作る:
``review_status='candidate'``（凍結できない = 教員が確定するまでパイプライン retrieval にも
学習者にも届かない — KR2）・``mapping_justification='manual_curation'``・出所 ``created_by`` に
本人の user_id・``domain_key='unassigned'``。

同じ部品を 2 回出しても行は増えない（``candidate_key = cand|wb|{part_id}`` で畳む）。
見送られた（dismissed）候補は再提案しない。監査は注入された ``record_audit`` を通す
（entity_type は ``core.schema.AUDIT_ENTITY_WORKBENCH``）。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from core.schema import AUDIT_ENTITY_WORKBENCH
from core.workbench import schema, store

logger = logging.getLogger(__name__)

AUDIT_ACTION_PART_SHARED = "part_shared"
SHARE_DOMAIN_KEY = "unassigned"
SHARE_JUSTIFICATION = "manual_curation"


class WorkbenchShareError(ValueError):
    """共有できない状態（退いた部品・見送られた候補）。ルートは 409 / 422 に写す。"""


def candidate_key_for_part(part_id: str) -> str:
    from core.library import schema as library_schema

    return library_schema.KEY_SEPARATOR.join((library_schema.CANDIDATE_KEY_PREFIX, "wb", str(part_id)))


def entry_type_for_layer(layer: str) -> str:
    entry_type = schema.PART_LAYER_TO_ENTRY_TYPE.get(layer)
    if not entry_type:
        raise WorkbenchShareError(f"invalid layer: {layer!r}")
    return entry_type


def share_part(
    session: Any,
    *,
    owner_id: str,
    part_id: str,
    allowed_document_ids: Any,
    record_audit: Callable[..., Any],
    create_entry: Callable[..., dict] | None = None,
    get_entry_by_candidate_key: Callable[[str], dict | None] | None = None,
) -> dict | None:
    """部品を候補エントリとして出す。他人の部品は ``None``。

    戻り値: ``{"part": 部品の行, "entry": エントリ, "created": bool}``。commit は呼び出し側
    （エントリ自体は ``create_entry`` が自分のセッションで確定する）。
    """
    if create_entry is None or get_entry_by_candidate_key is None:
        from core.library import store as library_store

        create_entry = create_entry or library_store.create_entry
        get_entry_by_candidate_key = get_entry_by_candidate_key or library_store.get_entry_by_candidate_key

    part = store.get_part(session, owner_id=owner_id, part_id=part_id)
    if part is None:
        return None
    if part.get("status") == schema.PART_STATUS_RETIRED:
        raise WorkbenchShareError("退いた部品は共有できません。")

    key = candidate_key_for_part(part["id"])
    existing = get_entry_by_candidate_key(key)
    created = False
    if existing is not None:
        if existing.get("review_status") == "dismissed":
            raise WorkbenchShareError("この部品は共通ライブラリの候補として見送られています。")
        entry = existing
    else:
        instances = store.list_instances(
            session, owner_id=owner_id, part_id=part["id"], allowed_document_ids=allowed_document_ids
        )
        document_ids = sorted({str(i["document_id"]) for i in instances if i.get("document_id")})
        entry = create_entry(
            domain_key=SHARE_DOMAIN_KEY,
            entry_type=entry_type_for_layer(part["layer"]),
            name=part["name"],
            summary=part.get("statement") or "",
            body={
                "origin": "workbench",
                "workbench_part": {
                    "layer": part["layer"],
                    "statement": part.get("statement") or "",
                    "interface": part.get("interface") or {},
                },
            },
            source_document_ids=document_ids,
            created_by=str(owner_id),
            review_status="candidate",
            mapping_justification=SHARE_JUSTIFICATION,
            candidate_key=key,
        )
        created = True

    updated = store.mark_part_shared(session, owner_id=owner_id, part_id=part["id"], entry_id=entry["id"]) or part
    try:
        record_audit(
            entity_type=AUDIT_ENTITY_WORKBENCH,
            entity_id=part["id"],
            old_status=part.get("status") or "",
            new_status="shared",
            actor_id=str(owner_id),
            metadata={"action": AUDIT_ACTION_PART_SHARED, "entry_id": entry["id"], "created": created},
        )
    except Exception:  # noqa: BLE001 — 監査は best-effort（共有そのものは止めない）
        logger.warning("workbench share: audit failed", exc_info=True)
    return {"part": updated, "entry": entry, "created": created}


__all__ = [
    "AUDIT_ACTION_PART_SHARED",
    "WorkbenchShareError",
    "candidate_key_for_part",
    "entry_type_for_layer",
    "share_part",
]
