"""手法の型の読み取り — 画面の静的ガードレール（method_cards_design.md §21.5）。

- ツールバーの「手法の型を読み取る」・手順の行の [確定] [見送り]・「型を選ぶ」とアンカー 3 点セット。
- 型の印の表を JS に持たない（印は DTO の ``mark``）。候補は輪郭だけ（``reading === "candidate"``）。
- 読み取りの結果は事実文だけ（件数・coverage の数値を画面に描かない）。
- POST / PATCH のパス。カードの ``context.reading``。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
GRAPH_JS = (JS_DIR / "admin-graph-review.js").read_text(encoding="utf-8")
ARCH_JS = (JS_DIR / "theory-architecture.js").read_text(encoding="utf-8")
CARD_JS = (JS_DIR / "method-card.js").read_text(encoding="utf-8")
CARD_CSS = (ROOT / "frontend" / "public" / "css" / "method-card.css").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
MANUAL = (ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md").read_text(encoding="utf-8")

NEW_ANCHORS = (
    "graph-review.method-kinds-propose",
    "graph-review.method-kind-decide",
    "graph-review.method-kind-pick",
)


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", src)


def _fn(src: str, name: str) -> str:
    """``function name(`` から対応する閉じ括弧までを切り出す（素朴な括弧の対応）。"""
    start = src.index("function " + name + "(")
    depth = 0
    for i in range(src.index("{", start), len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
    raise AssertionError(name)


class TestEs5:
    def test_new_functions_are_es5(self):
        for name in ("methodKindReadingHtml", "proposeMethodKinds", "submitMethodKind", "methodKindSelect",
                     "wireMethodKindControls", "renderMethodKindsButton", "loadMethodCatalog"):
            code = _strip_comments(_fn(GRAPH_JS, name))
            assert "=>" not in code, name
            assert "`" not in code, name
            assert not re.search(r"\b(let|const)\s", code), name
        for src, name in ((ARCH_JS, "kindLegendHtml"), (ARCH_JS, "drawKindMark"), (CARD_JS, "readingHtml")):
            code = _strip_comments(_fn(src, name))
            assert "=>" not in code and "`" not in code, name
            assert not re.search(r"\b(let|const)\s", code), name


class TestProposeButton:
    def test_button_and_anchor(self):
        assert 'id="graph-review-method-kinds-propose"' in GRAPH_JS
        assert 'data-ui-anchor="graph-review.method-kinds-propose"' in GRAPH_JS
        assert 'addEventListener("click", proposeMethodKinds)' in GRAPH_JS

    def test_same_visibility_as_names_button(self):
        block = _fn(GRAPH_JS, "renderMethodKindsButton")
        assert "state.moduleView" in block and "moduleMapAvailable()" in block
        assert "state.kindsBusy" in block
        assert "renderMethodKindsButton()" in _fn(GRAPH_JS, "renderNamesButton")

    def test_post_path_and_reload(self):
        block = _fn(GRAPH_JS, "proposeMethodKinds")
        assert '"/method-kinds/propose"' in block
        assert 'method: "POST"' in block
        assert "window.confirm" in block
        assert "reloadTheoryModulesKeepingView()" in block

    def test_result_is_facts_only(self):
        block = _fn(GRAPH_JS, "proposeMethodKinds")
        assert "body.facts" in block
        # 件数・取りこぼしの数値を画面に描かない（MC7）。
        for forbidden in ("coverage", "created.length", "dropped", ".population", ".processed"):
            assert forbidden not in block, forbidden


class TestStepRow:
    def test_reading_line_from_dto(self):
        block = _fn(GRAPH_JS, "methodKindReadingHtml")
        for key in ("kind_reading", "status_label", "family_label", "reading.name", "reading.quote",
                    "family_differs", "analysis_family_label"):
            assert key in block, key
        assert '" › "' in block

    def test_decide_buttons(self):
        block = _fn(GRAPH_JS, "methodKindReadingHtml")
        assert 'data-graph-review-kind-decide="approve"' in block
        assert 'data-graph-review-kind-decide="dismiss"' in block
        assert 'data-ui-anchor="graph-review.method-kind-decide"' in block
        # [確定] は候補のときだけ。
        approve_at = block.index('data-graph-review-kind-decide="approve"')
        assert "if (candidate)" in block[:approve_at]

    def test_pick_button_on_every_step(self):
        block = _fn(GRAPH_JS, "methodKindReadingHtml")
        assert 'data-ui-anchor="graph-review.method-kind-pick"' in block
        assert "data-graph-review-kind-pick" in block
        members = _fn(GRAPH_JS, "moduleMembersHtml")
        assert "methodKindReadingHtml(member, validStep)" in members

    def test_patch_and_post_paths(self):
        assert '"/admin/method-step-kinds/"' in _fn(GRAPH_JS, "decideMethodKind")
        assert 'method: "PATCH"' in _fn(GRAPH_JS, "decideMethodKind")
        pick = _fn(GRAPH_JS, "pickMethodKind")
        assert '"/method-kinds"' in pick and 'method: "POST"' in pick
        assert "card_key: cardKey" in pick and "step: stepRef" in pick
        assert '"/admin/method-cards"' in _fn(GRAPH_JS, "loadMethodCatalog")

    def test_errors_show_detail(self):
        assert "errorDetailText(res" in _fn(GRAPH_JS, "submitMethodKind")

    def test_wired_in_detail(self):
        assert "wireMethodKindControls(container)" in _fn(GRAPH_JS, "renderModuleDetail")

    def test_select_uses_text_content(self):
        block = _fn(GRAPH_JS, "methodKindSelect")
        assert "textContent" in block and "innerHTML" not in block
        assert "card_ref" in block and "kind.mark" in block


class TestMarks:
    def test_candidate_outline_in_row(self):
        block = _fn(GRAPH_JS, "methodCardMarkHtml")
        assert 'ref.reading' in block and '"candidate"' in block and "is-candidate" in block
        assert ".mc-step-mark.is-candidate" in CARD_CSS

    def test_canvas_primary_mark_from_dto(self):
        block = _fn(ARCH_JS, "drawKindMark")
        assert "primaryMark.mark" in block
        assert '"candidate"' in block
        assert "drawKindMark(ctx, (node.data || {}).primary_mark, lay.badge)" in ARCH_JS

    def test_legend_from_kind_legend(self):
        block = _fn(ARCH_JS, "kindLegendHtml")
        assert "data-method-card-key" in block
        assert 'data-ui-anchor="graph-review.method-card"' in block
        assert "ref.mark" in block and "ref.name" in block
        assert 'if (!items.length) return ""' in block
        assert "kindLegendHtml(data.kind_legend)" in ARCH_JS
        assert "輪郭だけの印は、AI の読み取りでまだ確認されていない型です。" in ARCH_JS

    def test_no_mark_table(self):
        for src in (GRAPH_JS, ARCH_JS):
            assert "KIND_MARKS" not in src

    def test_legend_draws_no_count(self):
        block = _fn(ARCH_JS, "kindLegendHtml")
        assert ".length +" not in block and "items.length)" not in block.replace("!items.length)", "")


class TestCardReading:
    def test_context_reading(self):
        block = _fn(CARD_JS, "readingHtml")
        for key in ("reading.status_label", "reading.name", "reading.quote", "reading.facts"):
            assert key in block, key
        assert "readingHtml(s, ctx.reading)" in _fn(CARD_JS, "contextHtml")


class TestAnchorsAndManual:
    def test_anchors_registered(self):
        import sys

        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from core.help_kb import admin_ui_anchors as mod

        for anchor in NEW_ANCHORS:
            assert anchor in mod.KNOWN_ADMIN_UI_ANCHOR_IDS, anchor
            assert anchor in mod.ADMIN_UI_ANCHORS, anchor
            target = mod.ADMIN_UI_ANCHORS[anchor].split("#", 1)[1]
            assert "{#" + target + "}" in MANUAL, target

    def test_manual_explains_disabled_buttons(self):
        assert "{#method-kinds-propose}" in MANUAL
        section = MANUAL[MANUAL.index("{#method-kinds-propose}"):MANUAL.index("{#method-kind-decide}")]
        assert "ボタンが使えない" in section

    def test_cache_busted(self):
        assert "admin-graph-review.js?v=theory-modules-architecture-20261130-method-kinds" in HTML
        assert "theory-architecture.js?v=theory-architecture-20261130-method-kinds" in HTML
        assert "method-card.js?v=method-kinds-20261130-" in HTML
