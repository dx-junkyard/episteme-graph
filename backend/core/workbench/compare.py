"""2 つの枠を同じ論文の集合で並べる（LLM を呼ばない純関数。設計書 §7「比較」）。

論文の集合 = 両者の範囲の積（さらに呼び出し側が読める論文で絞った集合）。各枠の**最新の
置き方**（``workbench_frame_placements`` の行）を、その集合の上で数える。どちらかの枠で
置き方の行がまだ無い論文は ``undetermined`` に分け、置けた・はみ出したのどちらにも数えない。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from core.workbench import schema


def _state(placements: Sequence[Mapping[str, Any]], docs: set[str]) -> dict[str, str | None]:
    """``{document_id: node_id | None}``（行がある論文だけ。None = はみ出し）。"""
    out: dict[str, str | None] = {}
    for row in placements or ():
        doc = str(row.get("document_id") or "")
        if doc not in docs:
            continue
        node = row.get("node_id")
        if row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
            node = None
        out[doc] = str(node) if node else None
    return out


def compare_frames(
    *,
    scope_a: Iterable[str],
    scope_b: Iterable[str],
    placements_a: Sequence[Mapping[str, Any]],
    placements_b: Sequence[Mapping[str, Any]],
) -> dict:
    """両者の範囲の積で 2 つの枠の置き方を並べる。

    戻り値: ``common_document_ids`` / ``a`` と ``b``（``placed_count`` / ``overflow_count`` /
    ``placed_document_ids`` / ``overflow_document_ids``）/ ``only_a_placed`` / ``only_b_placed`` /
    ``both_overflow`` / ``undetermined``（どちらかに置き方の行が無い論文）。
    """
    common = set(str(d) for d in scope_a) & set(str(d) for d in scope_b)
    state_a = _state(placements_a, common)
    state_b = _state(placements_b, common)
    determined = set(state_a) & set(state_b)

    def _side(state: Mapping[str, str | None]) -> dict:
        placed = sorted(d for d in determined if state.get(d))
        overflow = sorted(d for d in determined if not state.get(d))
        return {
            "placed_count": len(placed),
            "overflow_count": len(overflow),
            "placed_document_ids": placed,
            "overflow_document_ids": overflow,
        }

    return {
        "common_document_ids": sorted(common),
        "a": _side(state_a),
        "b": _side(state_b),
        "only_a_placed": sorted(d for d in determined if state_a.get(d) and not state_b.get(d)),
        "only_b_placed": sorted(d for d in determined if state_b.get(d) and not state_a.get(d)),
        "both_overflow": sorted(d for d in determined if not state_a.get(d) and not state_b.get(d)),
        "undetermined": sorted(common - determined),
    }


__all__ = ["compare_frames"]
