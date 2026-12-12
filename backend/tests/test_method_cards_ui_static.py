"""手法のカード — 画面の静的ガードレール（method_cards_design.md §20.4 / §20.5）。

- ES5（アロー関数・let/const・テンプレート文字列なし）。
- ``window.MethodCard`` / ``window.MCSketch`` の公開。
- KaTeX を直接呼ばず ``EGMath`` を通す。
- 族名・型名・型の印を JS に持たない（DTO の値を描く）。下絵の型の集合 = 契約。
- admin.html の読み込み順・アンカー。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
CARD_JS = (JS_DIR / "method-card.js").read_text(encoding="utf-8")
SKETCH_JS = (JS_DIR / "method-card-sketch.js").read_text(encoding="utf-8")
GRAPH_JS = (JS_DIR / "admin-graph-review.js").read_text(encoding="utf-8")
ARCH_JS = (JS_DIR / "theory-architecture.js").read_text(encoding="utf-8")
ADMIN_JS = (JS_DIR / "admin.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend" / "public" / "css" / "method-card.css").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
CONTRACT = json.loads(
    (ROOT / "backend" / "core" / "method_cards" / "sketch_contract.json").read_text(encoding="utf-8")
)
SAMPLE_SKETCH = (ROOT / "docs" / "features" / "samples" / "method_cards" / "mc-sketch.js").read_text(encoding="utf-8")
MANUAL = (ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md").read_text(encoding="utf-8")


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", src)


class TestEs5:
    def test_no_es6_syntax(self):
        for name, src in (("method-card.js", CARD_JS), ("method-card-sketch.js", SKETCH_JS)):
            code = _strip_comments(src)
            assert "=>" not in code, name
            assert "`" not in code, name
            assert not re.search(r"\b(let|const)\s", code), name


class TestPublicApi:
    def test_method_card_api(self):
        assert "window.MethodCard = {" in CARD_JS
        for name in ("open: open", "close: close", "init:"):
            assert name in CARD_JS

    def test_sketch_api(self):
        assert "window.MCSketch = {" in SKETCH_JS

    def test_sketch_is_the_sample_unchanged(self):
        assert SKETCH_JS == SAMPLE_SKETCH

    def test_admin_injects_api_fetch(self):
        assert "window.MethodCard.init({ apiFetch: apiFetch })" in ADMIN_JS


class TestMath:
    def test_no_direct_katex(self):
        for src in (CARD_JS, SKETCH_JS):
            assert "katex.render" not in src
            assert "katex." not in _strip_comments(src)
        assert "window.EGMath" in CARD_JS and "renderToString" in CARD_JS

    def test_fit_math(self):
        assert "function fitMath" in CARD_JS and "scrollWidth" in CARD_JS


class TestNoDuplicatedVocab:
    def test_no_family_or_kind_labels_in_js(self):
        import sys

        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from core.method_cards import vocab
        from core.theory_modules.schema import icon_family_label, ICON_FAMILIES

        family_labels = {icon_family_label(fam) for fam, _ in ICON_FAMILIES if icon_family_label(fam)}
        kind_labels = {row[2] for row in vocab.METHOD_KINDS}
        marks = {row[3] for row in vocab.METHOD_KINDS if row[3]}
        for label in family_labels | kind_labels:
            assert f'"{label}"' not in CARD_JS, label
        # 型の印の表を JS に複製しない（印は DTO の mark）。1 字の印（→ や ! など）は一般の文字列と重なるので、
        # 「表らしい数の印の文字列が並んでいないこと」で見る。
        for src_name, src in (("method-card.js", CARD_JS), ("admin-graph-review.js", GRAPH_JS),
                              ("theory-architecture.js", ARCH_JS)):
            assert "KIND_MARKS" not in src, src_name
            hits = sorted(mark for mark in marks if f'"{mark}"' in src)
            assert len(hits) < 4, (src_name, hits)
            for mark in marks:
                if len(mark) >= 2:
                    assert f'"{mark}"' not in src, (src_name, mark)

    def test_mark_comes_from_dto(self):
        assert "dto.mark" in CARD_JS
        assert "ref.mark" in GRAPH_JS

    def test_status_label_from_dto(self):
        assert "dto.status_label" in CARD_JS
        assert "同梱予定の原案" not in CARD_JS

    def test_textcontent_for_text(self):
        assert "textContent" in CARD_JS
        # 文字の欄を innerHTML に流し込まない（innerHTML は数式 HTML・絵柄 SVG・空にする用途だけ）。
        for line in CARD_JS.splitlines():
            if ".innerHTML =" in line:
                assert any(ok in line for ok in ("html", '""', "shapeSvg", "iconSvg")), line


class TestSketchContract:
    def test_type_set_matches_contract(self):
        contract = {item["type"] for item in CONTRACT["types"]}
        match = re.search(r"var TYPE_NAMES = \[(.*?)\];", SKETCH_JS, re.S)
        assert match
        names = set(re.findall(r'"([a-z_]+)"', match.group(1)))
        assert names == contract

    def test_labels_rebuilt_from_list(self):
        assert "function sketchLabels" in CARD_JS and "it.slot" in CARD_JS


class TestFailClosed:
    def test_unavailable_is_one_fact(self):
        assert "dto.available === false" in CARD_JS
        assert "renderFact" in CARD_JS

    def test_close_on_escape_and_backdrop(self):
        assert '"Escape"' in CARD_JS
        assert "e.target === modal" in CARD_JS
        assert "returnFocus" in CARD_JS

    def test_button_only_with_ref(self):
        block = GRAPH_JS[GRAPH_JS.index("function methodCardButtonHtml"):]
        block = block[: block.index("\n  }\n")]
        assert "card_key" in block and 'return ""' in block


class TestWiring:
    def test_load_order(self):
        sketch = HTML.index("/js/method-card-sketch.js?v=")
        card = HTML.index("/js/method-card.js?v=")
        graph = HTML.index("/js/admin-graph-review.js?v=")
        math = HTML.index("/js/math-macros.js?v=")
        assert math < sketch < card < graph
        assert "/css/method-card.css?v=" in HTML

    def test_graph_review_entry_points(self):
        assert "method_card" in GRAPH_JS
        assert "member.method_card" in GRAPH_JS
        assert "sink.method_card" in GRAPH_JS
        assert "item.method_card" in GRAPH_JS
        assert "step_refs" in GRAPH_JS
        assert "wireMethodCardButtons(el)" in GRAPH_JS
        assert "entry.method_card" in ARCH_JS
        assert "groupStyle: groupStyleOf" in ARCH_JS

    def test_member_button_keeps_focus_button(self):
        assert 'data-ui-anchor="graph-review.module-member"' in GRAPH_JS

    def test_anchors(self):
        assert 'data-ui-anchor="graph-review.method-card"' in GRAPH_JS
        assert 'data-ui-anchor="graph-review.method-card"' in ARCH_JS
        assert '"method-card.modal"' in CARD_JS
        assert "{#method-cards}" in MANUAL
        assert "同梱予定の原案（未確認）" in MANUAL

    def test_css_prefix(self):
        selectors = re.findall(r"(?m)^\s*([^{}@/][^{}]*)\{", CSS)
        for sel in selectors:
            for part in sel.split(","):
                part = part.strip()
                if not part:
                    continue
                assert ".mc-" in part, part


class TestSketchRefitAfterAttach:
    """下絵の数式の縮小は DOM に付いた後に効く（2026-12-05 実機: カードの中で式が切れていた）。"""

    def test_mcsketch_exposes_refit_and_watches_unattached_renders(self):
        assert "refit: refit" in SKETCH_JS
        fn = SKETCH_JS[SKETCH_JS.index("function render(container, sketch, options)"):SKETCH_JS.index("window.MCSketch = {")]
        assert "if (!measurable(wrap)) watchUntilMeasured(wrap);" in fn
        watch = SKETCH_JS[SKETCH_JS.index("function watchUntilMeasured(wrap)"):SKETCH_JS.index("function refit(container)")]
        assert "ResizeObserver" in watch and "requestAnimationFrame" in watch

    def test_refit_resets_before_measuring(self):
        fit = SKETCH_JS[SKETCH_JS.index("function fitFigure(wrap)"):SKETCH_JS.index("function watchUntilMeasured(wrap)")]
        assert fit.index("resetFit(ctx)") < fit.index("fitMaths(ctx.maths)") < fit.index("unifyGroups(ctx.groups)")

    def test_method_card_refits_after_it_is_attached(self):
        fn = CARD_JS[CARD_JS.index("function scheduleFit(root)"):CARD_JS.index("function groupStyle(")]
        assert "window.MCSketch.refit(root)" in fn
