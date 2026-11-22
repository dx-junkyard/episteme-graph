"""2 つの枠の比べ合わせ（``core/workbench/compare.py``）のテスト（純関数）。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.workbench.compare import compare_frames  # noqa: E402


def _row(doc, node=None, status="proposed", source="vector"):
    return {"document_id": doc, "node_id": node, "status": status, "source": source}


def test_compares_on_the_intersection_of_scopes():
    result = compare_frames(
        scope_a=["d1", "d2", "d3", "d4"],
        scope_b=["d2", "d3", "d4", "d5"],
        placements_a=[_row("d1", "a"), _row("d2", "a"), _row("d3"), _row("d4", "a")],
        placements_b=[_row("d2"), _row("d3"), _row("d4", "b"), _row("d5", "b")],
    )
    assert result["common_document_ids"] == ["d2", "d3", "d4"]
    assert result["only_a_placed"] == ["d2"]
    assert result["only_b_placed"] == []
    assert result["both_overflow"] == ["d3"]
    assert result["a"]["placed_count"] == 2 and result["a"]["overflow_count"] == 1
    assert result["b"]["placed_count"] == 1 and result["b"]["overflow_count"] == 2
    assert result["undetermined"] == []


def test_documents_without_a_placement_row_are_undetermined():
    result = compare_frames(
        scope_a=["d1", "d2"], scope_b=["d1", "d2"],
        placements_a=[_row("d1", "a"), _row("d2", "a")],
        placements_b=[_row("d1", "b")],
    )
    assert result["undetermined"] == ["d2"]
    assert result["a"]["placed_count"] == 1  # d2 は比べられないので数えない


def test_rejected_rows_count_as_overflow():
    result = compare_frames(
        scope_a=["d1"], scope_b=["d1"],
        placements_a=[_row("d1", "a", status="rejected", source="self")],
        placements_b=[_row("d1", "b")],
    )
    assert result["only_b_placed"] == ["d1"]
