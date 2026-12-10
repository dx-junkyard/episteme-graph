"""絵の部品ライブラリ — 部品ギャラリー（admin-plates-gallery.js）の静的ガードレール。

設計: ``docs/features/paper_visual_explainer_design.md`` §20（絵の部品ライブラリ）。

固定すること:

1. ES5・``innerHTML`` を使わない（文字は textContent）。
2. 目録 API（``GET /api/admin/visual-plates/catalog``。apiFetch には ``/admin/...`` を渡す）を読むのは 1 箇所・1 回だけ（開くたびに読み直さない・ポーリングしない）。
3. 見本の絵は共有レンダラの ``PaperPlates.renderPicture`` で描く（絵の描画をこのファイルに持たない）。
4. アンカー 3 つ（``visual-explainer.parts-gallery`` / ``-filter`` / ``-copy``）。
5. 型の日本語の表を JS に持たない（文言は目録の値をそのまま出す）。
6. 読み込み順と DI（admin.html・admin.js）。
"""

from __future__ import annotations

import re
from pathlib import Path

from core.visual_explainer import schema as pv_schema

ROOT = Path(__file__).resolve().parents[2]
GALLERY_JS = ROOT / "frontend" / "public" / "js" / "admin-plates-gallery.js"
VE_JS = ROOT / "frontend" / "public" / "js" / "admin-visual-explainer.js"
ADMIN_JS = ROOT / "frontend" / "public" / "js" / "admin.js"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:\\\"'])//[^\n]*", r"\1", src)


class TestGallery:
    def test_es5_without_inner_html(self):
        code = _strip_comments(_read(GALLERY_JS))
        assert not re.search(r"\bconst\s", code) and not re.search(r"\blet\s", code)
        assert "=>" not in code and "`" not in code
        assert "innerHTML" not in code
        assert "window.PlatesGallery = {" in code

    def test_reads_the_catalog_once_and_never_polls(self):
        code = _strip_comments(_read(GALLERY_JS))
        # admin.js の apiFetch は "/api" を前に付ける。ここに /api を付けると /api/api/... になり
        # nginx の SPA フォールバック（HTML・200）が返って一覧が空白になる（2026-12-05 実機で発覚）。
        assert code.count('"/admin/visual-plates/catalog"') == 1
        assert '"/api/admin/visual-plates/catalog"' not in code
        assert code.count("deps.apiFetch(") == 1
        assert "if (state.catalog) { renderBody(); return; }" in code
        for poll in ("setInterval(", "setTimeout("):
            assert poll not in code, poll

    def test_pictures_come_from_the_shared_renderer(self):
        code = _strip_comments(_read(GALLERY_JS))
        assert "PP.renderPicture(" in code
        for own in ("createElementNS", "svgEl(", "newPic("):
            assert own not in code, own

    def test_three_anchors(self):
        gallery = _read(GALLERY_JS)
        assert '"visual-explainer.parts-gallery-filter"' in gallery
        assert '"visual-explainer.parts-gallery-copy"' in gallery
        assert '"visual-explainer.parts-gallery"' in _read(VE_JS)

    def test_no_type_label_table_in_js(self):
        code = _strip_comments(_read(GALLERY_JS))
        for plate_type in pv_schema.PLATE_TYPES:
            assert not re.search(r'["\']?' + plate_type + r'["\']?\s*:\s*"', code), plate_type
            assert '"' + plate_type + '"' not in code, plate_type
        # 名前・描かれるもの・いつ使うかは目録の値をそのまま出す。
        for field in ("t.label", "t.drawn", "t.use_when", "t.keys"):
            assert field in code, field

    def test_copy_writes_the_sample_spec(self):
        code = _strip_comments(_read(GALLERY_JS))
        assert "JSON.stringify(sample.spec || {}, null, 2)" in code
        assert "navigator.clipboard" in code

    def test_load_order_and_di(self):
        html = _read(ADMIN_HTML)
        assert html.index("/js/paper-plates-matter.js?v=") < html.index("/js/admin-plates-gallery.js?v=") < html.index("/js/admin-visual-explainer.js?v=")
        assert "window.PlatesGallery.init({ apiFetch: apiFetch });" in _read(ADMIN_JS)


class TestSketchGroup:
    """手法の下絵（method_cards_design.md §24 SK3・SK5・SK7）のまとまり。"""

    def test_sketches_are_drawn_with_mcsketch(self):
        code = _strip_comments(_read(GALLERY_JS))
        assert "MS.render(pic, sketchSpec(sk), { tex: sketchTex })" in code
        assert "(state.catalog || {}).sketches" in code
        assert 'var SKETCH_GROUP = "sketch";' in code
        # 描けない型は絵の枠に事実文（fail-soft）。
        assert "if (!drawn) pic.appendChild(el(\"p\", \"pg-status\", SKETCH_FAIL));" in code

    def test_labels_are_rebuilt_from_slot_value_list(self):
        code = _strip_comments(_read(GALLERY_JS))
        fn = code[code.index("function sketchLabels(list)"):code.index("function sketchSpec(sk)")]
        assert "out[str(it.slot)] = it.value;" in fn
        assert "labels: sketchLabels(sk.labels)" in code

    def test_tex_goes_through_egmath_only(self):
        code = _strip_comments(_read(GALLERY_JS))
        fn = code[code.index("function sketchTex("):code.index("function sketchSection(")]
        assert "window.EGMath" in fn and "renderToString" in fn
        # HTML を差し込むのは EGMath の出力の 1 箇所だけ。
        assert code.count("insertAdjacentHTML") == 1 and "insertAdjacentHTML" in fn

    def test_no_sketch_type_table_in_js(self):
        from core.method_cards import sketch_catalog

        code = _strip_comments(_read(GALLERY_JS))
        cat = sketch_catalog.build_sketch_catalog()
        assert len(cat["types"]) >= 30
        for t in cat["types"]:
            assert '"' + t["type"] + '"' not in code, t["type"]
            assert t["label"] not in code, t["label"]
            for sl in t["slots"]:
                if sl["description"]:
                    assert sl["description"] not in code, sl["description"]
        # 名前・描かれるもの・いつ使うか・欄・選択肢・使っているカードは目録の値をそのまま出す。
        for field in ("t.label", "t.draws", "t.use_when", "t.slots", "t.options", "t.used_by", "t.in_use", "t.variants"):
            assert field in code, field

    def test_option_switch_uses_variants_and_copy_uses_card_shape(self):
        code = _strip_comments(_read(GALLERY_JS))
        assert "findVariant(t, option, value)" in code
        assert '"visual-explainer.parts-gallery-sketch-option"' in code
        assert "JSON.stringify(sketchSpec(current.sketch), null, 2)" in code
        fn = code[code.index("function sketchSpec(sk)"):code.index("function sketchTex(")]
        assert "type: str(sk.type), labels: sketchLabels(sk.labels), options: opts" in fn

    def test_used_by_shows_names_not_counts(self):
        code = _strip_comments(_read(GALLERY_JS))
        fn = code[code.index("function sketchCard(t)"):code.index("function drawSketch(")]
        assert "used.length +" not in fn and "used_by.length +" not in fn
        assert "SKETCH_NOT_USED" in fn

    def test_mcsketch_is_loaded_before_the_gallery(self):
        html = _read(ADMIN_HTML)
        assert html.index("/js/method-card-sketch.js?v=") < html.index("/js/admin-plates-gallery.js?v=")
        assert html.index("/js/math-macros.js?v=") < html.index("/js/admin-plates-gallery.js?v=")


class TestLiveDefects20261205:
    """実機の確認（2026-12-05）で見つかった欠陥の再発防止。"""

    def test_load_failure_is_not_swallowed_as_an_empty_catalog(self):
        code = _strip_comments(_read(GALLERY_JS))
        fn = code[code.index("function load()"):code.index("function renderFilter()")]
        # JSON でない応答（SPA フォールバックの HTML）を空の目録 {} として飲み込まない。
        assert "return {};" not in fn
        assert "LOAD_FAIL_SHAPE" in fn
        assert "data.types instanceof Array" in fn

    def test_option_buttons_close_over_their_own_row(self):
        code = _strip_comments(_read(GALLERY_JS))
        card = code[code.index("function sketchCard(t)"):code.index("function drawSketch(")]
        # ループの中で var row を上書きし、クリック時に最後の行のボタンを切り替える誤りを作らない。
        assert "var row" not in card
        row_fn = code[code.index("function optionRow("):code.index("function optionButton(")]
        assert 'var row = el("div", "pg-option-row");' in row_fn
        btn_fn = code[code.index("function optionButton("):code.index("function composeSketch(")]
        assert 'row.querySelectorAll(".pg-option-btn")' in btn_fn

    def test_choice_combines_with_the_other_options(self):
        code = _strip_comments(_read(GALLERY_JS))
        btn_fn = code[code.index("function optionButton("):code.index("function composeSketch(")]
        assert "chosen[option] = value;" in btn_fn
        assert "composeSketch(t, chosen)" in btn_fn
        comp = code[code.index("function composeSketch("):code.index("function sketchCard(")]
        assert "findVariant(t, opt, chosen[opt])" in comp

    def test_duplicate_values_are_rendered_once(self):
        code = _strip_comments(_read(GALLERY_JS))
        row_fn = code[code.index("function optionRow("):code.index("function optionButton(")]
        assert "seen.hasOwnProperty(String(value))" in row_fn
