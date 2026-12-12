"""2 本の比較: 語（概念）の重なりと添字の \\ell（IK-1420・paper_pair_compare_design.md §9）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from core.display_projection import FORBIDDEN_KEYS_TEACHER  # noqa: E402
from core.paper_compare import schema  # noqa: E402
from core.paper_compare.compare import (  # noqa: E402
    Side,
    compare_concepts,
    compare_sides,
    compare_symbol_key,
    symbol_entry,
)

ATLAS = {
    "lqg": {
        "name": "ループ量子重力",
        "nodes": {
            "geo": ("量子幾何", ""),
            "area": ("面積演算子", "量子幾何"),
            "foam": ("スピンフォーム", "共変形式"),
        },
    }
}


def _p(doc, node, perspective="subject", status="inferred", current=True):
    return {"document_id": doc, "domain_key": "lqg", "node_id": node, "perspective": perspective,
            "status": status, "current_node_id": node if current else None}


def test_index_ell_folds_to_l_but_not_other_indices():
    assert compare_symbol_key(r"h_{\ell}") == compare_symbol_key("h_l")
    assert compare_symbol_key(r"j_{\ell}") == compare_symbol_key("j_l")
    assert compare_symbol_key(r"h_{\ell_i}") == compare_symbol_key("h_{l_i}")
    assert compare_symbol_key("j_l") != compare_symbol_key("j_f")  # 別の添字の字は別の量
    assert compare_symbol_key(r"\ell_{\rm Pl}") != compare_symbol_key("l_{Pl}")  # 基底の \ell は畳まない
    a, b = Side("A", "A"), Side("B", "B")
    a.symbols = [symbol_entry(r"j_{\ell}", definitions=["spin of the link"])]
    b.symbols = [symbol_entry("j_l", definitions=["spin on the link l"])]
    out = compare_sides(a, b)
    assert len(out["symbols"]["both"]) == 1


def test_concepts_lists_shared_nodes_with_provenance_and_no_ids_or_numbers():
    a, b = Side("A", "論文 A"), Side("B", "論文 B")
    placements = [
        _p("A", "geo"), _p("B", "geo", perspective="theory", status="confirmed"),
        _p("A", "area"), _p("B", "foam"),
        _p("A", "old", current=False),
    ]
    out = compare_concepts(a, b, placements, ATLAS)
    assert [i["label"] for i in out["both"]] == ["量子幾何"]
    item = out["both"][0]
    assert item["domain_label"] == "ループ量子重力"
    assert item["a"]["provenance_labels"] == ["AIによる推定（未確認）"]
    assert item["b"]["provenance_labels"] == ["教員確認済み"]
    assert schema.FACT_CONCEPTS_INFERRED in out["facts"]
    assert schema.FACT_CONCEPTS_UNMAPPED in out["facts"]
    text = repr(out)
    for internal in ("geo", "area", "foam", "lqg"):
        assert f"'{internal}'" not in text
    keys = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                keys.add(k)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(out)
    assert not keys & FORBIDDEN_KEYS_TEACHER
    assert not any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in _values(out))


def _values(v):
    if isinstance(v, dict):
        for x in v.values():
            yield from _values(x)
    elif isinstance(v, list):
        for x in v:
            yield from _values(x)
    else:
        yield v


def test_concepts_facts_when_not_placed_or_no_overlap():
    a, b = Side("A", "論文 A"), Side("B", "論文 B")
    out = compare_concepts(a, b, [_p("A", "geo")], ATLAS)
    assert out["both"] == []
    assert schema.FACT_CONCEPTS_NOT_PLACED_TEMPLATE.format(title="論文 B") in out["facts"]
    out = compare_concepts(a, b, [_p("A", "geo"), _p("B", "foam")], ATLAS)
    assert schema.FACT_CONCEPTS_NONE in out["facts"]
    # ラベルが引けないノードは並べない（内部 ID を表示名にしない）
    out = compare_concepts(a, b, [_p("A", "x"), _p("B", "x")], ATLAS)
    assert out["both"] == []


def test_compare_sides_has_concepts_section():
    out = compare_sides(Side("A", "A"), Side("B", "B"))
    assert out["concepts"]["label"] == schema.CONCEPTS_LABEL


def test_ui_renders_concepts_without_numbers():
    root = Path(__file__).resolve().parents[2] / "frontend" / "public"
    js = (root / "js" / "admin-paper-compare.js").read_text(encoding="utf-8")
    assert "renderConcepts(data.concepts)" in js
    body = js[js.index("function renderConcepts"):js.index("function libraryItem")]
    assert ".length +" not in body and "count" not in body  # 件数を描かない
    html = (root / "admin.html").read_text(encoding="utf-8")
    assert "admin-paper-compare.js?v=" in html and "-cpt1" in html
