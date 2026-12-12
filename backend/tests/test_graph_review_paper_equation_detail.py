"""論文の順の式チップ・章の見出し・キャンバスの平文化（IK-1410〜1413）。

- 平文化の正本 ``plain_math`` が区切りの大きさの命令（``\\Big``）を字に残さず、時間微分の点を
  落とさず、波括弧なしの分数を開き、数式の中の ``\\l`` を ℓ にする。
- 式チップの既定は式そのものの詳細（結ぶ画面ではない）。結ぶのは詳細の中の操作。
- 同じ見出しのノードチップは 1 つに畳む。同名の章は章 ID で同定し、見出しに見分けを添える。
"""
from __future__ import annotations

import re
from pathlib import Path

from core.theory_modules.schema import canvas_math, plain_math

ROOT = Path(__file__).resolve().parents[2]
GRAPH_SRC = (ROOT / "frontend/public/js/admin-graph-review.js").read_text(encoding="utf-8")
MACROS_SRC = (ROOT / "frontend/public/js/math-macros.js").read_text(encoding="utf-8")


def _function_block(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    depth = 0
    for index in range(src.index("{", start), len(src)):
        if src[index] == "{":
            depth += 1
        elif src[index] == "}":
            depth -= 1
            if depth == 0:
                return src[start:index + 1]
    raise AssertionError(name)


class TestPlainMath:
    def test_sizing_commands_leave_no_letters(self):
        out = plain_math(r"$\Big(\frac{\dot{a}}{a}\Big)^2 = \frac{8\pi G}{3}\rho$")
        assert "Big" not in out
        assert out.startswith("(ȧ/a)")

    def test_bigl_bigr_and_bigg(self):
        assert plain_math(r"\bigl[ x \bigr] + \Bigg( y \Bigg)") == "[ x ] + ( y )"

    def test_dot_accents_survive(self):
        assert plain_math(r"\dot{q}_{ab}") == "q̇_ab"
        assert plain_math(r"\ddot x + \dot{\phi}") == "ẍ + φ̇"

    def test_other_decorations_still_dropped(self):
        assert plain_math(r"$\tilde{\delta}(t,{\bm{k}})$") == "δ(t,k)"
        assert plain_math(r"$\hat{n}\cdot\vec{k}$") == "n·k"

    def test_braceless_fractions(self):
        assert plain_math(r"\frac{S_N}\hbar=\frac12 \sum_n") == "S_N/ℏ=1/2 Σ_n"

    def test_undefined_l_in_math_is_ell(self):
        assert plain_math(r"\l_P^2 = \hbar") == "ℓ_P^2 = ℏ"
        # \left / \lambda は別の命令
        assert plain_math(r"\left( \lambda \right)") == "( λ )"

    def test_canvas_math_superscript_after_sizing(self):
        assert canvas_math(r"$\Big(\frac{\dot{a}}{a}\Big)^2$") == "(ȧ/a)²"


class TestKatexMacro:
    def test_l_is_ell_in_math(self):
        assert '"\\\\l": "\\\\ell"' in MACROS_SRC


class TestEquationChip:
    def test_static_chip_opens_equation_detail_not_link_dialog(self):
        block = _function_block(GRAPH_SRC, "paperStaticChips")
        assert "data-graph-review-eq-detail" in block
        assert "data-graph-review-link-eq" not in block
        assert "graph-review.link-shared-part" not in block

    def test_detail_has_full_latex_explanation_location_and_link(self):
        block = _function_block(GRAPH_SRC, "renderEquationDetail")
        assert "fullEquationHtml(latex)" in block
        assert "itemExplanationHtml(body.explanation)" in block
        assert "data-graph-review-eq-section" in block
        assert "linkButtonHtml(id)" in block
        assert "showPaperSection(" in block
        # 内部 ID を表示しない（equation_id は属性値にだけ使う）
        assert "esc(id)" not in block

    def test_render_detail_routes_to_equation(self):
        block = _function_block(GRAPH_SRC, "renderDetail")
        assert "renderEquationDetail(container)" in block
        assert 'state.selectedEquationId = ""' in _function_block(GRAPH_SRC, "selectNode")
        assert 'state.selectedEquationId = ""' in _function_block(GRAPH_SRC, "selectModule")

    def test_click_delegate(self):
        assert "[data-graph-review-eq-detail]" in GRAPH_SRC
        assert "openEquationDetail(eqEl.getAttribute" in GRAPH_SRC


class TestChipsAndSections:
    def test_same_label_node_chips_fold(self):
        block = _function_block(GRAPH_SRC, "paperNodeChips")
        assert "paperNodeChipGroups(" in block
        assert "data-graph-review-node-ids" in block

    def test_section_title_rendered_as_math(self):
        block = _function_block(GRAPH_SRC, "paperSectionHtml")
        assert "richText(paperSectionDisplayTitle(" in block
        assert not re.search(r"headHtml = esc\(title\)", block)

    def test_duplicate_titles_get_parent_or_ordinal(self):
        block = _function_block(GRAPH_SRC, "paperSectionTitles")
        assert "parent_section_id" in block
        assert "同名の章の" in block

    def test_location_rows_prefer_sections_holding_the_equation(self):
        block = _function_block(GRAPH_SRC, "moduleLocationRows")
        assert "Object.keys(rows[a].eqIds).length" in block
