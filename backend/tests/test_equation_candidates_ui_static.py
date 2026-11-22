"""式の候補の一覧の表示（shared_library_vision_design.md §12.5）— route の材料と admin.js の描画。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

ADMIN_JS = ROOT / "frontend" / "public" / "js" / "admin.js"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"
MANUAL = ROOT / "docs" / "manual" / "teacher" / "19-admin-knowledge-library.md"


def _link(doc, symbols, *, form=1, sub="", notation="x"):
    evidence = {
        "basis": "skeleton", "match_tier": "subexpression", "match_tier_label": "式の一部が同じ形",
        "form": form, "symbols": [{"placeholder": p, "symbol": s} for p, s in symbols],
        "skeleton_rule_version": "s2",
    }
    if sub:
        evidence["subexpression"] = sub
    return {
        "id": f"l-{doc}", "instance_element_type": "equation", "instance_element_id": "eq_1",
        "local_expression": {"name": "式 (3)", "notation": notation}, "evidence": [evidence],
    }


class TestRouteMaterials:
    def test_equation_match_view_has_no_internal_digest(self):
        from api.routes import library as route

        view = route._equation_match_view(_link("a", [("V1", "t")], sub="( 2 \\pi ) ^ { 3 }"))
        assert view["tier_label"] == "式の一部が同じ形"
        assert view["subexpression"].startswith("( 2")
        assert "digest" not in str(view) and "skeleton" not in view

    def test_non_equation_links_have_no_view(self):
        from api.routes import library as route

        assert route._equation_match_view({"instance_element_type": "theory_component"}) is None

    def test_symbol_table_pairs_by_placeholder(self):
        from api.routes import library as route

        items = [
            {"document_title": "A", "equation_match": route._equation_match_view(_link("a", [("V1", "t"), ("V2", "\\rho")]))},
            {"document_title": "B", "equation_match": route._equation_match_view(_link("b", [("V1", "\\tau"), ("V2", "n")]))},
        ]
        tables = route.equation_symbol_table(items)
        assert tables == [{"columns": ["A", "B"], "rows": [["t", "\\tau"], ["\\rho", "n"]]}]

    def test_single_visible_row_gives_no_table(self):
        from api.routes import library as route

        items = [{"document_title": "A", "equation_match": route._equation_match_view(_link("a", [("V1", "t")]))}]
        assert route.equation_symbol_table(items) == []


class TestAdminJs:
    def test_renders_tier_part_notation_and_symbols(self):
        js = ADMIN_JS.read_text(encoding="utf-8")
        for marker in (
            "_libraryEquationMatchHtml(link.equation_match)",
            "_libraryEquationSymbolTablesHtml(entry.equation_symbol_tables)",
            "data-identity-equation-form",
            "data-identity-name-provisional",
            "match.tier_label",
            "match.subexpression",
            "match.notation",
        ):
            assert marker in js, marker

    def test_math_uses_the_shared_renderer(self):
        js = ADMIN_JS.read_text(encoding="utf-8")
        body = js[js.index("function _libraryMathHtml"):js.index("function _libraryEquationMatchHtml")]
        assert "graphView" in body and "inlineMathHtml" in body and "escHtml(text)" in body

    def test_no_tier_vocabulary_mirrored_in_js(self):
        js = ADMIN_JS.read_text(encoding="utf-8")
        assert "記号と添字をまとめて読み替えると同じ形" not in js  # 段の訳語はサーバを素通し

    def test_cache_version_raised(self):
        assert "eqgroups1" in ADMIN_HTML.read_text(encoding="utf-8")


class TestManual:
    def test_manual_explains_equation_candidates(self):
        text = MANUAL.read_text(encoding="utf-8")
        for phrase in ("式の候補", "一致の段", "記号の対応", "仮の名前", "機械が候補から外しました"):
            assert phrase in text, phrase
