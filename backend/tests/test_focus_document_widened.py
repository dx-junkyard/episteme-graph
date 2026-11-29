"""学習者が範囲を明示的に広げた往復（discuss の all_visible）で、焦点が検索結果を狭めない（IK-1285）。"""

from __future__ import annotations

from core.focus_document import prefer_focus, resolve_focus_document, with_paper_versions


def _rows():
    return [
        {"id": "a1", "document_id": "A", "score": 0.62},
        {"id": "a2", "document_id": "A", "score": 0.60},
        {"id": "a3", "document_id": "A", "score": 0.58},
        {"id": "b1", "document_id": "B", "score": 0.55},
        {"id": "c1", "document_id": "C", "score": 0.20},
    ]


def test_previous_citation_still_narrows_without_widening():
    focus = resolve_focus_document(allowed_document_ids=["A", "B", "C"], previous_cited_document_ids=["A"])
    assert not focus.widened
    ids = [r["id"] for r in prefer_focus(_rows(), focus)]
    assert "b1" not in ids  # FD3（従来どおり）


def test_widened_scope_keeps_other_papers():
    focus = resolve_focus_document(
        allowed_document_ids=["A", "B", "C"], previous_cited_document_ids=["A"], learner_widened_scope=True,
    )
    assert focus.widened and focus.document_ids == ("A",)
    ids = [r["id"] for r in prefer_focus(_rows(), focus)]
    assert "b1" in ids and ids[:3] == ["a1", "a2", "a3"]


def test_widened_scope_reserves_one_slot_for_another_paper():
    focus = resolve_focus_document(
        allowed_document_ids=["A", "B"], previous_cited_document_ids=["A"], learner_widened_scope=True,
    )
    ids = [r["id"] for r in prefer_focus(_rows(), focus, limit=3)]
    assert ids == ["a1", "a2", "b1"]


def test_widened_flag_survives_version_merge():
    focus = resolve_focus_document(
        allowed_document_ids=["A", "A2"], previous_cited_document_ids=["A"], learner_widened_scope=True,
    )
    assert with_paper_versions(focus, {"A": ["A2"]}).widened


def test_route_passes_the_flag_only_for_explicit_all_visible():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "api" / "routes" / "learning.py").read_text(encoding="utf-8")
    assert 'learner_widened_scope=bool(_is_discuss and _discuss_scope == "all_visible")' in src
