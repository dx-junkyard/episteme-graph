"""自分の部品を共通ライブラリの候補に出す（WB2: 本人の明示操作 1 つ・その先は既存の弁）。

既存のレジストリ関数（``core/library/store.py::create_entry``）で candidate エントリを作る:
``review_status='candidate'``（凍結できない = 教員が確定するまでパイプライン retrieval にも
学習者にも届かない — KR2）・``mapping_justification='manual_curation'``・出所 ``created_by`` に
本人の user_id・``domain_key='unassigned'``。

同じ部品を 2 回出しても行は増えない（``candidate_key = cand|wb|{part_id}`` で畳む）。
見送られた（dismissed）候補は再提案しない。

結んだ現れ方のうち、論文の中に実在する式・理論モジュール（``paper_elements.resolve_elements``）は
共通ライブラリの項目との**同一性リンクの候補**（``element_identity_links`` ・``status='candidate'``・
``mapping_justification='manual_curation'``）にする（S2-F7: 層「式」で出しても式どうしの同一性を
確かめる行が生まれなかった）。確定は教員の既存の弁（W層 identity-links confirm/reject）。もう一度
「出す」と、まだリンクの無い現れ方だけ候補が足される（既存の行は上書きしない）。監査は注入された ``record_audit`` を通す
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
    create_link_candidate: Callable[..., dict] | None = None,
    resolve_elements: Callable[..., dict] | None = None,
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
    if part.get("layer") == schema.PART_LAYER_ATTACK_READING:
        # 攻略の読みは本人の読みで、共通ライブラリの部品ではない（attack_pattern_library_design.md §11）。
        raise WorkbenchShareError(schema.FACT_ATTACK_READING_NOT_SHAREABLE)

    key = candidate_key_for_part(part["id"])
    existing = get_entry_by_candidate_key(key)
    created = False
    instances = store.list_instances(
        session, owner_id=owner_id, part_id=part["id"], allowed_document_ids=allowed_document_ids
    )
    if existing is not None:
        if existing.get("review_status") == "dismissed":
            raise WorkbenchShareError("この部品は共通ライブラリの候補として見送られています。")
        entry = existing
    else:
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

    links = link_instances(
        session,
        owner_id=owner_id,
        entry_id=str(entry["id"]),
        instances=instances,
        allowed_document_ids=allowed_document_ids,
        create_link_candidate=create_link_candidate,
        resolve_elements=resolve_elements,
    )
    updated = store.mark_part_shared(session, owner_id=owner_id, part_id=part["id"], entry_id=entry["id"]) or part
    try:
        record_audit(
            entity_type=AUDIT_ENTITY_WORKBENCH,
            entity_id=part["id"],
            old_status=part.get("status") or "",
            new_status="shared",
            actor_id=str(owner_id),
            metadata={
                "action": AUDIT_ACTION_PART_SHARED,
                "entry_id": entry["id"],
                "created": created,
                "link_candidates": len(links),
            },
        )
    except Exception:  # noqa: BLE001 — 監査は best-effort（共有そのものは止めない）
        logger.warning("workbench share: audit failed", exc_info=True)
    return {"part": updated, "entry": entry, "created": created, "link_candidates": links}


def link_instances(
    session: Any,
    *,
    owner_id: str,
    entry_id: str,
    instances: list[dict],
    allowed_document_ids: Any,
    create_link_candidate: Callable[..., dict] | None = None,
    resolve_elements: Callable[..., dict] | None = None,
) -> list[dict]:
    """実在する式・理論モジュールの現れ方を、同一性リンクの候補にする（失敗した 1 件は飛ばす）。"""
    if create_link_candidate is None:
        from core.deliberation.identity_links import create_candidate as create_link_candidate
    if resolve_elements is None:
        from core.workbench.paper_elements import resolve_elements
    from core.deliberation.schema import SCOPE_DOCUMENT, ElementRef

    by_doc: dict[str, list[dict]] = {}
    for inst in instances or []:
        # 式だけを候補にする（理論モジュールの同一性リンクは行 id を指す既存の規則と食い違うため対象外）。
        if inst.get("element_type") == "equation" and inst.get("element_id"):
            by_doc.setdefault(str(inst.get("document_id") or ""), []).append(inst)
    out: list[dict] = []
    for document_id, rows in sorted(by_doc.items()):
        if not document_id:
            continue
        found = resolve_elements(
            session,
            document_id=document_id,
            element_refs=[(r["element_type"], r["element_id"]) for r in rows],
            allowed_document_ids=allowed_document_ids,
        )
        for inst in rows:
            item = found.get((inst["element_type"], inst["element_id"]))
            if not item:
                continue  # 論文の中に無い番号（自由記入の名残）は候補にしない
            try:
                link = create_link_candidate(
                    ElementRef(
                        scope=SCOPE_DOCUMENT,
                        element_type=inst["element_type"],
                        element_id=inst["element_id"],
                        document_id=document_id,
                    ),
                    entry_id,
                    local_expression={"latex": item.get("latex") or "", "label": item.get("display_label") or ""},
                    evidence=[{"basis": "workbench_part_instance", "instance_id": inst.get("id")}],
                    reason="作業台で利用者が、この現れ方を自分の部品として結びました。",
                    created_by=str(owner_id),
                    mapping_justification=SHARE_JUSTIFICATION,
                )
            except Exception:  # noqa: BLE001 — 1 件の失敗で共有全体を止めない
                logger.warning("workbench share: identity link candidate failed", exc_info=True)
                continue
            out.append({"instance_id": inst.get("id"), "link_id": (link or {}).get("id"), "outcome": (link or {}).get("outcome")})
    return out


__all__ = [
    "AUDIT_ACTION_PART_SHARED",
    "WorkbenchShareError",
    "candidate_key_for_part",
    "entry_type_for_layer",
    "link_instances",
    "share_part",
]
