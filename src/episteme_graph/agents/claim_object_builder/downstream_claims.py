"""後段（dsl_linking / component_assembly）が主張を入力に載せるときの共通規則。

claim object の ID は 3 つの空間（採択 span = 親 / atomic な子 / 非 atomic な子）に分かれ、
thesis は span 単位 = 親の ID を指す。後段の入力は atomic な子を載せるので、親の参照は子へ
展開し（IK-1462）、入力の上限は thesis が指す主張を落とさない形で掛ける（IK-1460）。
"""
from __future__ import annotations

from episteme_graph.agents.claim_selection import (
    ClaimSelection,
    select_claim_rows,
    thesis_claim_id_set,
)
from episteme_graph.agents.id_canonicalization import (
    canonicalize_claim_refs,
    claim_aliases_from_accepted_claims,
)

#: 後段の入力に載せる「thesis が参照しない主張」の既定の上限（文脈サンプリング）。
#: env で変えられ、0 は上限なし。
DEFAULT_MAX_CLAIMS = 48

_NON_ATOMIC_VALUES = frozenset({
    "composite",
    "split_required",
    "compound",
    "non_atomic",
    "split_pending",
})


def claim_is_non_atomic(claim: object) -> bool:
    atomicity = str(getattr(claim, "atomicity", "atomic") or "atomic").lower()
    is_atomic = bool(getattr(claim, "is_atomic", atomicity == "atomic"))
    return atomicity in _NON_ATOMIC_VALUES or not is_atomic


def parent_to_atomic_children(claims: list) -> dict[str, list[str]]:
    """親 claim_id → atomic な子 claim_id の列（claim object の順）。

    子の ``parent_claim_id`` と親の ``subclaim_ids`` の両方から張る。atomic で
    ない子（split_required / split_pending）は置き換え先に数えない。
    """
    by_id = {
        str(getattr(c, "claim_id", "") or ""): c
        for c in claims
        if getattr(c, "claim_id", None)
    }
    children: dict[str, list[str]] = {}

    def _add(parent_id: str, child_id: str) -> None:
        child = by_id.get(child_id)
        if not parent_id or child is None or claim_is_non_atomic(child):
            return
        bucket = children.setdefault(parent_id, [])
        if child_id not in bucket:
            bucket.append(child_id)

    for claim in claims:
        cid = str(getattr(claim, "claim_id", "") or "")
        parent = str(getattr(claim, "parent_claim_id", "") or "")
        if parent:
            _add(parent, cid)
        for sub in getattr(claim, "subclaim_ids", None) or []:
            _add(cid, str(sub))
    # 階層リンクの無い旧 artifact: 親の split_suggestions が同じ節の atomic な
    # claim object と ID か本文で一致するときだけ、それを子とみなす。
    for claim in claims:
        cid = str(getattr(claim, "claim_id", "") or "")
        if not cid or cid in children or not claim_is_non_atomic(claim):
            continue
        section = str(getattr(claim, "section_id", "") or "")
        for sug in getattr(claim, "split_suggestions", None) or []:
            if not isinstance(sug, dict):
                continue
            sug_id = str(sug.get("claim_id") or "")
            sug_text = " ".join(str(sug.get("text") or "").split())
            for other in claims:
                oid = str(getattr(other, "claim_id", "") or "")
                if oid == cid or claim_is_non_atomic(other):
                    continue
                if str(getattr(other, "section_id", "") or "") != section:
                    continue
                other_text = " ".join(str(getattr(other, "text", "") or "").split())
                if (sug_id and sug_id == oid) or (sug_text and sug_text == other_text):
                    _add(cid, oid)
    return children


def expand_parent_refs(ids, parent_children: dict[str, list[str]], ordered: bool = False):
    """原子化された親の参照を atomic な子の参照に置き換える。"""
    out: list[str] = []
    for ref in ids or []:
        value = str(ref)
        for target in parent_children.get(value) or [value]:
            if target not in out:
                out.append(target)
    return out if ordered else set(out)


def _norm_text(value) -> str:
    return " ".join(str(value or "").split())


def _span_texts(record) -> set[str]:
    texts = {_norm_text(getattr(record, "text", ""))}
    # A fragment's claim carries the wording the agent supplied (IK-1484).
    edits = getattr(record, "edit_suggestions", None) or {}
    texts.add(_norm_text(edits.get("normalized_text_hint")))
    for cand in getattr(record, "atomic_claims", None) or []:
        if isinstance(cand, dict):
            for key in ("normalized_text", "text"):
                if cand.get(key):
                    texts.add(_norm_text(cand.get(key)))
    texts.discard("")
    return texts


def match_span_record(claim: object, records: list, parent_record=None):
    """claim object を qualified span に突合する（block_id を補うため）。

    span_id はブロックごとに振り直されるので、同じ節に同じ span_id が複数ある。
    節 + span_id で 1 つに絞れなければ本文（span 本文 / atomic 候補の本文）で、
    それでも決まらなければ親の突合先を継ぐ。決まらなければ None（推測しない）。
    """
    span_ids = [str(v) for v in getattr(claim, "source_span_ids", None) or [] if v]
    if not span_ids:
        return parent_record
    section = str(getattr(claim, "section_id", "") or "")
    candidates = [
        r for r in records
        if str(getattr(r, "span_id", "") or "") in span_ids
        and (not section or str(getattr(r, "section_id", "") or "") == section)
    ]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        return parent_record
    text = _norm_text(getattr(claim, "text", ""))
    by_text = [r for r in candidates if text and text in _span_texts(r)]
    if len(by_text) == 1:
        return by_text[0]
    if parent_record is not None and parent_record in candidates:
        return parent_record
    return None


def thesis_refs_in_rows(thesis, rows: list[dict], claim_objects=None) -> set[str]:
    """thesis が参照する主張を、入力行と同じ ID 空間（atomic な子へ展開済み）で返す。"""
    canonical = canonicalize_claim_refs(
        {"claim_ids": sorted(thesis_claim_id_set(thesis))},
        claim_objects,
        claim_aliases_from_accepted_claims(rows),
    )["claim_ids"]
    return expand_parent_refs(
        canonical,
        parent_to_atomic_children(list(getattr(claim_objects, "claims", []) or [])),
    )


def select_rows_keeping_thesis_refs(
    rows: list[dict],
    limit: int,
    *,
    stage: str,
    thesis_claim_ids: set[str],
    headline_text: str = "",
) -> ClaimSelection:
    """thesis が参照する行を必ず残し、残りの行にだけ上限を掛ける。

    上限は節単位の層化サンプリングで配る（``limit <= 0`` は上限なし）。thesis の参照先が
    上限で落ちると、同じ入力の中で指し先の無い ID が後段へ渡る（IK-1460）。
    """
    rows = list(rows or [])
    refs = {str(v) for v in thesis_claim_ids or set() if v}
    others = [r for r in rows if str(r.get("claim_id") or "") not in refs]
    picked = select_claim_rows(
        others,
        limit,
        stage=stage,
        headline_text=headline_text,
        section_key_of=lambda row: str(row.get("section_id") or ""),
    )
    kept = {id(r) for r in picked.selected}
    dropped_rows = [r for r in others if id(r) not in kept]
    for entry, row in zip(picked.excluded, dropped_rows):
        entry["section_id"] = str(row.get("section_id") or "")
    dropped = {id(r) for r in dropped_rows}
    return ClaimSelection(
        selected=[r for r in rows if id(r) not in dropped],
        excluded=picked.excluded,
    )


def claim_input_coverage(selection: ClaimSelection) -> dict:
    """主張の入力の母集合・処理数（``build_coverage_report`` の引数の形）。"""
    sections: list[str] = []
    for entry in selection.excluded:
        section = str(entry.get("section_id") or "")
        if section and section not in sections:
            sections.append(section)
    return {
        "population": len(selection.selected) + len(selection.excluded),
        "processed": len(selection.selected),
        "reasons": ["max_claims"] if selection.excluded else [],
        "unit": "claims",
        "details": {"unprocessed_sections": sections} if sections else {},
    }
