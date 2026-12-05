"""絵の部品ライブラリ — 部品ギャラリー（admin-plates-gallery.js）の静的ガードレール。

設計: ``docs/features/paper_visual_explainer_design.md`` §20（絵の部品ライブラリ）。

固定すること:

1. ES5・``innerHTML`` を使わない（文字は textContent）。
2. 目録 API（``GET /api/admin/visual-plates/catalog``）を読むのは 1 箇所・1 回だけ（開くたびに読み直さない・ポーリングしない）。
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
        assert code.count('"/api/admin/visual-plates/catalog"') == 1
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
