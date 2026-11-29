"""2 つの枠を同じ論文の集合で並べる（LLM を呼ばない純関数。設計書 §7「比較」）。

論文の集合 = 両者の範囲の積（さらに呼び出し側が読める論文で絞った集合）。各枠の**最新の
置き方**（``workbench_frame_placements`` の行。論文 × 軸ごとにいちばん新しい行）を、その集合の
上で数える。どちらかの枠で置き方の行がまだ無い論文は ``undetermined`` に分け、置けた・
はみ出したのどちらにも数えない。

置けた数・はみ出した数だけでは、両方の枠で全部置けたとき差が 0 に見える（S1 所見 8）。
**同じ論文が 2 つの枠でどのノードに入ったか**の対応（``pairs`` と、ノードの組ごとの束
``cross``）も返す。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from core.workbench import fit as wb_fit
from core.workbench import schema


def _state(
    placements: Sequence[Mapping[str, Any]],
    docs: set[str],
    node_axis: Mapping[str, str] | None,
) -> dict[str, list[str]]:
    """``{document_id: [node_id, ...]}``（行がある論文だけ。空 = はみ出し）。"""
    out: dict[str, set[str]] = {}
    for row in wb_fit.effective_placements(placements, node_axis):
        doc = str(row.get("document_id") or "")
        if doc not in docs:
            continue
        node = row.get("node_id")
        if row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
            node = None
        bucket = out.setdefault(doc, set())
        if node:
            bucket.add(str(node))
    return {doc: sorted(nodes) for doc, nodes in out.items()}


def compare_frames(
    *,
    scope_a: Iterable[str],
    scope_b: Iterable[str],
    placements_a: Sequence[Mapping[str, Any]],
    placements_b: Sequence[Mapping[str, Any]],
    node_axis_a: Mapping[str, str] | None = None,
    node_axis_b: Mapping[str, str] | None = None,
) -> dict:
    """両者の範囲の積で 2 つの枠の置き方を並べる。

    戻り値: ``common_document_ids`` / ``a`` と ``b``（``placed_count`` / ``overflow_count`` /
    ``placed_document_ids`` / ``overflow_document_ids``）/ ``only_a_placed`` / ``only_b_placed`` /
    ``both_overflow`` / ``undetermined``（どちらかに置き方の行が無い論文）/
    ``pairs``（``[{document_id, a_node_ids, b_node_ids}]``・両方で決まった論文）/
    ``cross``（``[{a_node_id|None, b_node_id|None, document_ids}]``・同じ組に入った論文の束。
    束の大きい順 → ノード id の順。None ははみ出し）。
    """
    common = set(str(d) for d in scope_a) & set(str(d) for d in scope_b)
    state_a = _state(placements_a, common, node_axis_a)
    state_b = _state(placements_b, common, node_axis_b)
    determined = set(state_a) & set(state_b)

    def _side(state: Mapping[str, list[str]]) -> dict:
        placed = sorted(d for d in determined if state.get(d))
        overflow = sorted(d for d in determined if not state.get(d))
        return {
            "placed_count": len(placed),
            "overflow_count": len(overflow),
            "placed_document_ids": placed,
            "overflow_document_ids": overflow,
        }

    pairs = [
        {"document_id": d, "a_node_ids": list(state_a[d]), "b_node_ids": list(state_b[d])}
        for d in sorted(determined)
    ]
    buckets: dict[tuple[str, str], list[str]] = {}
    for pair in pairs:
        for a_node in pair["a_node_ids"] or [None]:
            for b_node in pair["b_node_ids"] or [None]:
                buckets.setdefault((a_node or "", b_node or ""), []).append(pair["document_id"])
    cross = [
        {"a_node_id": a or None, "b_node_id": b or None, "document_ids": sorted(docs)}
        for (a, b), docs in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]

    return {
        "common_document_ids": sorted(common),
        "a": _side(state_a),
        "b": _side(state_b),
        "only_a_placed": sorted(d for d in determined if state_a.get(d) and not state_b.get(d)),
        "only_b_placed": sorted(d for d in determined if state_b.get(d) and not state_a.get(d)),
        "both_overflow": sorted(d for d in determined if not state_a.get(d) and not state_b.get(d)),
        "undetermined": sorted(common - determined),
        "pairs": pairs,
        "cross": cross,
    }


__all__ = ["compare_frames"]
