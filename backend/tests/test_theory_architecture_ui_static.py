"""理論の構成図 — フロント（UI）の静的検証。

正本: ``docs/features/theory_architecture_diagram_design.md`` §5〜§7（AD1〜AD9）。
theory-architecture.js（ES5・TheoryArchitecture）と admin-graph-review.js の委譲・該当箇所の
ボタン・admin.html の読み込み順を、Node 実行なしのソース検査で確認する。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
ARCH_SRC = (JS_DIR / "theory-architecture.js").read_text(encoding="utf-8")
GRAPH_SRC = (JS_DIR / "admin-graph-review.js").read_text(encoding="utf-8")
HTML_SRC = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
MANUAL_SRC = (ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md").read_text(encoding="utf-8")


def _function_block(src: str, name: str) -> str:
    start = src.index("  function " + name + "(")
    end = src.find("\n  function ", start + 1)
    return src[start: end if end >= 0 else len(src)]


def _glyph_keys() -> set[str]:
    start = ARCH_SRC.index("var GLYPHS = {")
    end = ARCH_SRC.index("};", start)
    body = ARCH_SRC[start:end]
    return set(re.findall(r"^\s{4}([a-z]+):\s*\"", body, flags=re.MULTILINE))


class TestGlyphVocabulary:
    def test_keys_equal_server_vocabulary(self):
        from core.theory_modules.schema import ICON_FAMILIES, ICON_FAMILY_OTHER

        expected = {family for family, _verb in ICON_FAMILIES} | {ICON_FAMILY_OTHER}
        assert _glyph_keys() == expected

    def test_no_japanese_family_labels_in_js(self):
        # 凡例・詳細の族名はサーバの DTO（icon_families / process_icons）から取る（AD7）。
        for label in (
            "定義", "構成", "正規化", "線形化", "近似", "代入", "求解", "消去",
            "導出", "制約", "診断", "比較", "その他の操作",
        ):
            assert label not in ARCH_SRC, label

    def test_no_it_equipment_glyph_words(self):
        # 絵柄の表（コメントを含む）に機器の絵を示す語を書かない（AD2）。
        start = ARCH_SRC.index("var GLYPHS = {")
        table = ARCH_SRC[start: ARCH_SRC.index("};", start)].lower()
        for word in ("server", "router", "database", "cylinder"):
            assert word not in table, word

    def test_es5_only(self):
        assert "=>" not in ARCH_SRC
        assert not re.search(r"\bconst\s", ARCH_SRC)
        assert not re.search(r"\blet\s", ARCH_SRC)
        assert "`" not in ARCH_SRC


class TestNoCountsNoInternalIds:
    def test_overflow_is_an_ellipsis_not_a_count(self):
        assert '"…"' in ARCH_SRC
        assert '"+" + ' not in ARCH_SRC
        assert "'+' + " not in ARCH_SRC
        assert '"+"' not in ARCH_SRC

    def test_internal_ids_not_drawn(self):
        for token in ("eq_op_", "theory_op_", "eq_tex_", "equation_id", "module_key"):
            # ノード ID として内部で参照するのは可。描画文字列に載せない。
            for line in ARCH_SRC.splitlines():
                if token in line:
                    assert "fillText" not in line and "title" not in line.split(token)[0], line

    def test_draw_text_comes_from_labels(self):
        assert "visual_theory_object" in ARCH_SRC
        assert "visual_label" in ARCH_SRC
        assert "process_icons" in ARCH_SRC


class TestFailSoft:
    def test_mount_returns_null_when_unavailable(self):
        block = _function_block(ARCH_SRC, "mount")
        assert "return null;" in block
        assert "probeRenderers(" in block
        assert "catch (e)" in block

    def test_zone_skipped_when_foreign_part_inside(self):
        block = _function_block(ARCH_SRC, "zoneBoxes")
        assert "foreign" in block
        assert "visibleBox(network, " in block


class TestGraphReviewDelegation:
    def test_render_module_network_delegates_and_falls_back(self):
        block = _function_block(GRAPH_SRC, "renderModuleNetwork")
        assert "renderModuleArchitecture(container, savedPosition, savedScale)" in block
        assert "renderModuleNetworkBoxes(container, savedPosition, savedScale)" in block
        arch = _function_block(GRAPH_SRC, "renderModuleArchitecture")
        assert "arch.mount(" in arch
        assert "return false;" in arch

    def test_click_routes_icon_family(self):
        arch = _function_block(GRAPH_SRC, "renderModuleArchitecture")
        assert "result.iconAt(" in arch
        assert "selectModule(id, family)" in arch
        select = _function_block(GRAPH_SRC, "selectModule")
        assert "state.selectedModuleFamily" in select

    def test_legend_only_for_module_map(self):
        assert "arch.legendHtml(" in _function_block(GRAPH_SRC, "renderArchLegend")
        assert "renderArchLegend(true)" in _function_block(GRAPH_SRC, "renderModuleArchitecture")
        assert "renderArchLegend(false)" in _function_block(GRAPH_SRC, "renderNetwork")

    def test_bus_detail_added(self):
        detail = _function_block(GRAPH_SRC, "renderModuleDetail")
        assert "busDetailHtml(" in detail
        assert "MODULE_BUS_PREFIX" in detail
        assert "latex_snippet" in _function_block(GRAPH_SRC, "busDetailHtml")

    def test_process_and_member_icons(self):
        assert "process_icons" in _function_block(GRAPH_SRC, "moduleDetailHtml")
        assert "member.family" in _function_block(GRAPH_SRC, "moduleMembersHtml")


class TestPaperLocation:
    def test_button_has_anchor(self):
        block = _function_block(GRAPH_SRC, "moduleLocationBlock")
        assert 'data-ui-anchor="graph-review.module-paper-location"' in block
        assert "MODULE_LOCATION_NONE_TEXT" in block
        assert '"この部品の式は、論文の章との対応が取れていません。"' in GRAPH_SRC

    def test_no_page_scroll_in_location_path(self):
        for name in ("openPaperLocation", "moduleLocationBlock", "moduleLocationRows"):
            assert "scrollIntoView" not in _function_block(GRAPH_SRC, name), name
        assert "container.scrollTop" in _function_block(GRAPH_SRC, "openPaperLocation")

    def test_switches_to_paper_view_and_marks_section(self):
        block = _function_block(GRAPH_SRC, "openPaperLocation")
        assert 'setView("paper")' in block
        assert "state.paperHighlight" in block
        section = _function_block(GRAPH_SRC, "paperSectionHtml")
        assert "data-graph-review-section-id" in section
        assert "is-located" in section

    def test_equation_ids_not_written_to_dom_attributes(self):
        block = _function_block(GRAPH_SRC, "moduleLocationBlock")
        assert "data-graph-review-paper-loc=" in block
        assert "eqIds" not in block.split("data-graph-review-paper-loc=")[1].split("+")[0]
        assert 'data-graph-review-equation' not in GRAPH_SRC

    def test_section_resolution_not_reimplemented(self):
        rows = _function_block(GRAPH_SRC, "moduleLocationRows")
        assert "paperNodeEntry(" in rows
        assert "block_section" not in rows
        assert "block_id" not in rows


class TestAssets:
    def test_script_order_and_cache_busting(self):
        arch = HTML_SRC.index("/js/theory-architecture.js?v=")
        graph = HTML_SRC.index("/js/admin-graph-review.js?v=")
        assert arch < graph
        match = re.search(r'/js/admin-graph-review\.js\?v=([^"]+)"', HTML_SRC)
        assert match and "architecture" in match.group(1)

    def test_manual_sections(self):
        assert "{#theory-module-paper-location}" in MANUAL_SRC
        assert "母線" in MANUAL_SRC
        assert "論文の順で開く" in MANUAL_SRC


class TestEdgeWiring:
    def test_edge_kinds(self):
        for kind in ('"handoff"', '"bus"', '"sink"'):
            assert kind in ARCH_SRC, kind

    def test_bus_and_sink_hidden_by_default_and_handoff_unlabelled(self):
        block = _function_block(ARCH_SRC, "edgeSpec")
        assert "hidden: handoff ? false : !touches" in block
        assert "label" not in block.replace("label:", "").replace("labels", "") or "spec.label" not in block
        assert "spec.label" not in block
        assert "spec.title = edge.title" in block
        assert "visual_equation_labels" in ARCH_SRC

    def test_set_selected_public_and_called(self):
        assert "setSelected: setSelected" in ARCH_SRC
        assert "edgeSet.update(" in ARCH_SRC
        assert "state.archView.setSelected(" in _function_block(GRAPH_SRC, "selectModule")
        assert "state.archView = null" in _function_block(GRAPH_SRC, "renderNetwork")

    def test_legend_sentence(self):
        assert "共通に使う式・結果のまとめとのつながりは、部品を選ぶと表示されます" in ARCH_SRC
        assert "部品を選ぶと" in MANUAL_SRC


class TestStandardBoxDrawing:
    """札は vis 標準の box（当たり判定・ドラッグ・辺の端は vis）。中身は afterDrawing で重ねる。"""

    def test_nodes_are_standard_boxes(self):
        spec = _function_block(ARCH_SRC, "visNodeSpec")
        assert 'shape: "box"' in spec
        assert "widthConstraint" in spec and "heightConstraint" in spec
        assert "borderDashes" in spec
        assert 'shape: "custom"' not in ARCH_SRC
        assert "ctxRenderer" not in ARCH_SRC
        assert "nodeDimensions" not in ARCH_SRC

    def test_contents_drawn_in_after_drawing_from_real_box(self):
        mount = _function_block(ARCH_SRC, "mount")
        assert 'network.on("afterDrawing"' in mount
        assert "visibleBox(network, " in mount
        assert "drawContents(ctx" in mount

    def test_draw_and_hit_test_share_one_layout(self):
        assert "cardLayout(node, box)" in _function_block(ARCH_SRC, "drawContents")
        assert "cardLayout(target, bb)" in ARCH_SRC
        assert "visibleBox(network, target)" in ARCH_SRC

    def test_zones_use_real_boxes(self):
        zones = _function_block(ARCH_SRC, "zoneBoxes")
        assert "visibleBox(network, " in zones
        assert "node.w" not in zones

    def test_probe_draws_glyphs_on_scratch_canvas(self):
        probe = _function_block(ARCH_SRC, "probeRenderers")
        assert 'createElement("canvas")' in probe
        assert "drawContents(ctx" in probe


class TestVisibleBox:
    """札の中身は「実際に描かれる箱」から配置する（設計書 §10: 描画ライブラリの箱は角丸の半径の分だけ
    外側に広く、そのまま使うと絵柄が枠に乗り、母線のラベルが帯の外から始まった）。"""

    def test_visible_box_is_the_only_reader_of_the_library_bounding_box(self):
        assert ARCH_SRC.count("network.getBoundingBox(") == 1
        start = ARCH_SRC.index("function visibleBox(")
        block = ARCH_SRC[start:ARCH_SRC.index("function cardLayout(", start)]
        assert "network.getBoundingBox(node.id)" in block
        assert "cornerRadius(node)" in block

    def test_corner_radius_has_one_source(self):
        assert "borderRadius: cornerRadius(node)" in ARCH_SRC
