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
        for name in ("openPaperLocation", "showPaperSection", "moduleLocationBlock", "moduleLocationRows"):
            assert "scrollIntoView" not in _function_block(GRAPH_SRC, name), name
        # 章への送りは章 ID で引く共通の 1 関数（IK-1413）。
        assert "showPaperSection(" in _function_block(GRAPH_SRC, "openPaperLocation")
        assert "container.scrollTop" in _function_block(GRAPH_SRC, "showPaperSection")

    def test_switches_to_paper_view_and_marks_section(self):
        block = _function_block(GRAPH_SRC, "showPaperSection")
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
        assert "!visVisible || (handoff ? false : !touches)" in block
        assert "spec.label" not in block
        assert "spec.title" not in block
        assert "visual_equation_labels" in ARCH_SRC

    def test_set_selected_public_and_called(self):
        assert "setSelected: setSelected" in ARCH_SRC
        assert "edgeSet.update(" in ARCH_SRC
        assert "state.archView.setSelected(" in _function_block(GRAPH_SRC, "selectModule")
        assert "state.archView = null" in _function_block(GRAPH_SRC, "renderNetwork")

    def test_legend_sentence(self):
        # 第 2 周: 結線の説明は凡例から右ペインの「図の読み方」へ移した。
        assert "札や帯を押すと、中身・つながり（線）・論文での場所が出ます" in GRAPH_SRC
        assert "部品を選ぶと" in MANUAL_SRC


class TestStandardBoxDrawing:
    """札は vis 標準の box（当たり判定・ドラッグ・辺の端は vis）。中身は afterDrawing で重ねる。"""

    def test_nodes_are_standard_boxes(self):
        spec = _function_block(ARCH_SRC, "visNodeSpec")
        assert 'shape: "box"' in spec
        assert "widthConstraint" in spec and "heightConstraint" in spec
        assert "borderDashes" not in spec  # 枠は実線に統一（確認状況は角の印 = IC4）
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


class TestImprovementLoop1:
    def test_card_text_rows_and_no_title(self):
        assert "headline" in ARCH_SRC
        assert "MORE_TEXT" not in ARCH_SRC and "rowItemsOf" not in ARCH_SRC  # 小さな族の行は札に描かない
        spec = _function_block(ARCH_SRC, "visNodeSpec")
        assert "title:" not in spec
        assert "nodeTitle" not in ARCH_SRC
        assert "nodeTitle" not in GRAPH_SRC

    def test_edge_tooltips_remain(self):
        assert "title" in _function_block(ARCH_SRC, "buildModel")  # 線の式は詳細ペインで見る（第 7 周: vis の線を使わず title は付けない）

    def test_zone_title_and_hint(self):
        zones = _function_block(ARCH_SRC, "drawZones")
        assert "ZONE_TITLE_FONT" in zones and "stageHints" in zones
        assert "stage_hints" in ARCH_SRC
        # 説明文は JS に書かない（サーバの STAGE_HINTS）。
        for text in ("出発点になる定義と仮定", "不要な量を消す"):
            assert text not in ARCH_SRC

    def test_row_width_follows_canvas_aspect(self):
        assert "opts.aspect" in ARCH_SRC
        assert "container.clientWidth" in _function_block(ARCH_SRC, "mount")

    def test_legend_sentences(self):
        assert "原文との対応が未確認" in ARCH_SRC
        assert "札の名前・見出しは AI によるもので、教員の確認前のものを含みます" in ARCH_SRC
        assert "区画の番号（①②…）は読む順です" in GRAPH_SRC
        assert "点線の枠: 要確認" not in ARCH_SRC

    def test_sink_heading_from_dto(self):
        assert "data.heading" in _function_block(ARCH_SRC, "headTextOf")

    def test_summary_band(self):
        block = _function_block(GRAPH_SRC, "renderPaperSummary")
        assert "paperData()" in block and "richText(row.text)" in block
        assert "MODULE_SUMMARY_SOURCE_LABEL" in block
        assert '"AI による読み取り（未確認）"' in GRAPH_SRC
        for heading in ('"問い"', '"ねらい"', '"導いたこと"'):
            assert heading in GRAPH_SRC
        assert "renderPaperSummary(true)" in _function_block(GRAPH_SRC, "renderModuleArchitecture")
        assert "renderPaperSummary(false)" in _function_block(GRAPH_SRC, "renderNetwork")
        assert "renderPaperSummary(false)" in _function_block(GRAPH_SRC, "setView")

    def test_guide_and_notes_fold(self):
        detail = _function_block(GRAPH_SRC, "renderModuleDetail")
        assert "moduleGuideHtml()" in detail and "moduleNotesHtml(notes)" in detail
        assert "<details" in _function_block(GRAPH_SRC, "moduleNotesHtml")
        assert '"解析上の注記"' in GRAPH_SRC
        assert "notes.push(" in _function_block(GRAPH_SRC, "relatedModulesHtml")

    def test_member_equation_summary_labelled_once(self):
        block = _function_block(GRAPH_SRC, "memberEquationsHtml")
        assert "MODULE_SUMMARY_SOURCE_LABELS[" in block and "seen[label]" in block
        assert GRAPH_SRC.count('"解析による要約（未確認）"') == 1
        assert "item.summary" in block

    def test_manual_describes_new_reading(self):
        for word in ("要点の帯", "読む順", "区画の説明", "解析上の注記"):
            assert word in MANUAL_SRC, word


class TestImprovementLoop2:
    def test_card_rows_headline_first(self):
        block = _function_block(ARCH_SRC, "drawContents")
        assert block.index("headTextOf(node)") < block.index("symbolTextOf(node)")
        assert "HEAD_FONT" in block
        assert 'HEAD_FONT = "bold 19px' in ARCH_SRC
        assert "symbolTextOf(node)" in block  # 日本語の見出しが無い札は記号の行を出さない
        assert "no headline" not in ARCH_SRC

    def test_sink_card_lines(self):
        assert '"結果の式: "' in ARCH_SRC
        assert "visual_outputs" in ARCH_SRC

    def test_zone_number_marks(self):
        assert "CIRCLED" in _function_block(ARCH_SRC, "drawZones")
        assert "①②③" in ARCH_SRC

    def test_legend_is_short(self):
        block = _function_block(ARCH_SRC, "legendHtml")
        assert "headline_source" in block and "stateSummary(flags.marks" in block
        for gone in ("水色の札:", "重なった四角", "細い枠", "区画: 同じ段階", "点線の枠:", "is-sink", "is-bus", "icon_groups"):
            assert gone not in block, gone

    def test_backing_chip_table_is_local(self):
        assert "MODULE_BACKING_LABELS" in _function_block(GRAPH_SRC, "moduleDetailHtml")
        assert "未確認" in GRAPH_SRC and "一部のみ確認" in GRAPH_SRC
        assert "review_required: " in GRAPH_SRC

    def test_sink_detail_leads_with_thesis_and_folds_inputs(self):
        block = _function_block(GRAPH_SRC, "sinkDetailHtml")
        assert "sinkThesisHtml()" in block and "MODULE_SINK_INPUTS_SUMMARY" in block
        assert "<details" in block
        thesis = _function_block(GRAPH_SRC, "sinkThesisHtml")
        assert "central_thesis" in thesis and "MODULE_SUMMARY_SOURCE_LABEL" in thesis

    def test_headline_source_chip_in_detail(self):
        assert "headline_source" in _function_block(GRAPH_SRC, "moduleHeadlineHtml")
        assert "moduleHeadlineHtml(module)" in _function_block(GRAPH_SRC, "moduleDetailHtml")

    def test_unnumbered_prefix_dropped_on_chips_only(self):
        assert "withoutUnnumberedPrefix(" in _function_block(GRAPH_SRC, "paperStaticChips")


class TestImprovementLoop3:
    def test_english_summary_never_on_card(self):
        block = _function_block(ARCH_SRC, "aiHeadlineOf")
        assert '"explanation"' in block
        head = _function_block(ARCH_SRC, "headTextOf")
        # IK-1275: 名前の無い札は「主役の工程 + 記号（2 つまで）」の 1 行。説明の文は札に載せない。
        assert "aiHeadlineOf(node)" not in head
        assert "primaryWordOf(node)" in head and "cardSymbolsOf(node)" in head
        assert "process_icons" in _function_block(ARCH_SRC, "primaryWordOf")
        assert "SYMBOL_TOP_NO_HEAD" not in ARCH_SRC

    def test_headline_up_to_three_lines(self):
        assert "HEAD_MAX_LINES = 3" in ARCH_SRC
        assert "HEAD_MAX_LINES" in _function_block(ARCH_SRC, "drawContents")

    def test_bus_two_rows_and_sink_lines(self):
        assert "BUS_H = 56" in ARCH_SRC
        block = _function_block(ARCH_SRC, "drawContents")
        assert "busHead" in block and "sinkHead" in block

    def test_reading_order_line(self):
        assert "READING_ORDER_PREFIX" in ARCH_SRC and '"読む順: "' in ARCH_SRC
        assert '"結果のまとめ"' in ARCH_SRC
        assert "readingOrderText" in _function_block(GRAPH_SRC, "renderPaperSummary")
        assert GRAPH_SRC.index('key: "central_question"') < GRAPH_SRC.index('key: "central_thesis"') < GRAPH_SRC.index('key: "goal"')

    def test_legend_samples(self):
        block = _function_block(ARCH_SRC, "legendHtml")
        assert "is-inner" in block
        assert "原文との対応が未確認" in block and "一部のみ確認" in block
        samples = _function_block(ARCH_SRC, "samplesHtml")
        assert "is-sink" in samples and "is-bus" in samples and "icon_groups" in samples

    def test_guide_is_three_lines(self):
        start = GRAPH_SRC.index("var MODULE_GUIDE_LINES = [")
        end = GRAPH_SRC.index("];", start)
        assert GRAPH_SRC[start:end].count('",\n') + 1 == 3 or GRAPH_SRC[start:end].count('"札') + GRAPH_SRC[start:end].count('"区画') == 2

    def test_empty_section_text(self):
        assert '"この章は、図の部品と対応づけられていません。"' in GRAPH_SRC
        assert "このフレームには掛かっていません" not in GRAPH_SRC


class TestIconRedesign:
    """設計書 §13（IC1〜IC6）。"""

    def test_glyphs_are_filled_silhouettes(self):
        assert 'fill="currentColor"' in _function_block(ARCH_SRC, "iconSvg")
        assert 'fill-rule="evenodd"' in _function_block(ARCH_SRC, "iconSvg")
        assert "ctx.stroke(pathFor" not in ARCH_SRC
        assert 'ctx.fill(pathFor(family), "evenodd")' in ARCH_SRC

    def test_glyph_outlines_are_all_different(self):
        start = ARCH_SRC.index("var GLYPHS = {")
        block = ARCH_SRC[start: ARCH_SRC.index("};", start)]
        paths = re.findall(r'^\s{4}\w+: "([^"]+)"', block, flags=re.MULTILINE)
        assert len(paths) == len(set(paths)) == 13

    def test_group_style_table_has_colour_and_shape_and_no_names(self):
        start = ARCH_SRC.index("var GROUP_STYLES = {")
        block = ARCH_SRC[start: ARCH_SRC.index("};", start)]
        for shape in ("circle", "square", "hexagon", "diamond"):
            assert shape in block
        assert block.count("color:") == block.count("shape:") == 6
        # 族 → 系統の対応は DTO の icon_groups から引く（JS に対応表を持たない）。
        groups = _function_block(ARCH_SRC, "groupMapOf")
        assert "dto.icon_groups" in groups
        for family in ("defines", "approximates", "diagnoses"):
            assert family not in groups

    def test_primary_badge_and_hit_area(self):
        assert "primary_family" in _function_block(ARCH_SRC, "badgeFamilyOf")
        layout = _function_block(ARCH_SRC, "cardLayout")
        assert "Math.round(h * 0.4)" in layout
        assert "hits.push" in layout
        assert "cardLayout(target, bb).hits" in ARCH_SRC
        assert "drawBadge(ctx, lay.badge)" in _function_block(ARCH_SRC, "drawContents")

    def test_corner_marks_replace_dashed_frames(self):
        style = _function_block(ARCH_SRC, "styleFromVisSpec")
        assert 'mark: ' in style and '"unconfirmed"' in style and '"partial"' in style
        assert "drawStateMark(ctx, node.drawMark" in _function_block(ARCH_SRC, "drawContents")
        assert '"？"' in ARCH_SRC and "partial" in _function_block(ARCH_SRC, "drawStateMark")

    def test_rail_and_goal_marks(self):
        assert "rail:" in ARCH_SRC and "goal:" in ARCH_SRC
        block = _function_block(ARCH_SRC, "drawContents")
        assert '"rail"' in block
        assert "badge.goal" in _function_block(ARCH_SRC, "drawBadge")

    def test_card_colour_is_uniform_and_stage_colour_goes_to_zones(self):
        spec = _function_block(ARCH_SRC, "visNodeSpec")
        assert "COLOR_CARD_BG" in spec and "style.background" not in spec
        assert "box.color" in _function_block(ARCH_SRC, "drawZones")
        assert "model.zones[zi].color" in _function_block(ARCH_SRC, "mount")

    def test_legend_has_three_rows_from_dto(self):
        # 第 6 周: 系統の見本は図の上の帯（samplesHtml）へ移し、凡例は族の絵柄 + ラベルから。
        assert "icon_families" in _function_block(ARCH_SRC, "legendHtml")
        samples = _function_block(ARCH_SRC, "samplesHtml")
        assert "icon_groups" in samples and "shapeSvg(" in samples


class TestShortNames:
    """設計書 §12.6。"""

    def test_name_is_first_line_when_present(self):
        block = _function_block(ARCH_SRC, "drawContents")
        assert "nameTextOf(node)" in block
        assert "else if (name)" in block and "NAME_FONT" in block
        assert "data.name" in _function_block(ARCH_SRC, "nameTextOf")

    def test_name_ui_wired_to_endpoints(self):
        assert '"/theory-modules/names/propose"' in GRAPH_SRC
        assert '"/theory-modules/names"' in GRAPH_SRC
        assert '"/admin/theory-part-names/"' in GRAPH_SRC
        assert "PART_NAME_MAX_CHARS = 14" in GRAPH_SRC
        info = _function_block(GRAPH_SRC, "selectedPartInfo")
        assert '"sink:"' in info and '"eq:"' in info and ".sort()" in info

    def test_propose_button_only_in_module_view_and_confirms(self):
        assert 'data-ui-anchor="graph-review.module-names-propose"' in GRAPH_SRC
        btn = _function_block(GRAPH_SRC, "renderNamesButton")
        assert "state.moduleView" in btn and 'state.view === "graph"' in btn
        propose = _function_block(GRAPH_SRC, "proposePartNames")
        assert "window.confirm(PART_NAMES_PROPOSE_CONFIRM)" in propose
        assert "state.namesBusy" in propose
        assert "外部の AI に送り" in GRAPH_SRC

    def test_name_operations_and_states(self):
        block = _function_block(GRAPH_SRC, "moduleNameHtml")
        for label in ("この名前で確定", "直す", "見送る", "名前を付ける"):
            assert label in block
        assert 'data-ui-anchor="graph-review.module-name-edit"' in block
        for text in ("AI の候補（未確認）", "確認済み", "教員が付けた名前"):
            assert text in GRAPH_SRC
        assert "moduleNameHtml(key)" in _function_block(GRAPH_SRC, "renderModuleDetail")

    def test_reload_keeps_selection_and_view(self):
        block = _function_block(GRAPH_SRC, "reloadTheoryModulesKeepingView")
        assert "state.preserveViewOnce = true" in block
        assert "selectedModuleKey" not in block

    def test_failures_show_server_detail(self):
        assert "body.detail" in _function_block(GRAPH_SRC, "errorDetailText") or "body && body.detail" in _function_block(GRAPH_SRC, "errorDetailText")
        assert "PART_NAME_FORBIDDEN_TEXT" in _function_block(GRAPH_SRC, "submitPartName")

    def test_manual_has_names_section(self):
        assert "{#theory-module-names}" in MANUAL_SRC
        assert "名前の候補を作る" in MANUAL_SRC


class TestImprovementLoop6:
    def test_uniform_state_draws_no_mark_and_one_sentence(self):
        block = _function_block(ARCH_SRC, "stateSummary")
        assert "uniform" in block and "mixed" in block
        mount = _function_block(ARCH_SRC, "mount")
        assert "summary.mixed" in mount and "drawMark" in mount
        assert "すべて原文との対応が未確認です" in ARCH_SRC
        assert "すべて原文との対応が一部のみ確認です" in ARCH_SRC
        legend = _function_block(ARCH_SRC, "legendHtml")
        assert legend.index("UNIFORM_STATE_TEXTS") < legend.index("icon_families")
        assert "COLOR_MARK_UNCONFIRMED" not in ARCH_SRC and "#be123c" not in ARCH_SRC
        assert "stateSummary" in _function_block(GRAPH_SRC, "renderArchLegend") or "marks:" in _function_block(GRAPH_SRC, "renderArchLegend")

    def test_card_has_only_name_and_symbol(self):
        block = _function_block(ARCH_SRC, "drawContents")
        assert "NAME_LINE_H" in block
        assert "slot" not in block and "lay.slots" not in block
        layout = _function_block(ARCH_SRC, "cardLayout")
        assert layout.count("hits.push") == 1  # 当たり判定はバッジだけ

    def test_group_samples_above_canvas(self):
        assert 'id="graph-review-arch-samples"' in GRAPH_SRC
        assert "renderArchSamples(" in _function_block(GRAPH_SRC, "renderArchLegend")
        samples = _function_block(ARCH_SRC, "samplesHtml")
        assert "横長の帯 = 複数の部品が共通に使う式" in samples
        assert "水色の札 = 論文全体の結果" in samples

    def test_bus_row_heading(self):
        assert "drawBusHeading(ctx, model, network)" in _function_block(ARCH_SRC, "drawZones")
        heading = _function_block(ARCH_SRC, "drawBusHeading")
        assert "BUS_PREFIX_TEXT" in heading
        assert 'BUS_PREFIX_TEXT = "共通に使う式"' in ARCH_SRC
        assert "BUS_PREFIX_TEXT +" not in _function_block(ARCH_SRC, "nodeTextOf")

    def test_empty_chapters_fold_in_paper_order(self):
        block = _function_block(GRAPH_SRC, "paperSectionHtml")
        assert "<details" in block and "is-empty-section" in block and "PAPER_SECTION_EMPTY_TEXT" in block
        assert 'tagName === "DETAILS"' in _function_block(GRAPH_SRC, "showPaperSection")
        assert ".open = true" in _function_block(GRAPH_SRC, "showPaperSection")


ROUTER_SRC = (JS_DIR / "theory-architecture-router.js").read_text(encoding="utf-8")


class TestRouter:
    """設計書 §15（RT1〜RT8）。"""

    def test_router_is_pure_es5(self):
        assert "=>" not in ROUTER_SRC
        assert not re.search(r"\bconst\s", ROUTER_SRC) and not re.search(r"\blet\s", ROUTER_SRC)
        assert "`" not in ROUTER_SRC
        for forbidden in ("document", "window.vis", "vis.", "getContext", "Math.random"):
            assert forbidden not in ROUTER_SRC, forbidden

    def test_public_api(self):
        assert "window.TheoryArchitectureRouter = {" in ROUTER_SRC
        assert "route: route" in ROUTER_SRC and "straightMetrics: straightMetrics" in ROUTER_SRC
        assert "return { paths: {}, metrics: null }" in ROUTER_SRC  # 失敗は例外にしない

    def test_cost_has_overlap_and_crossing_penalties(self):
        assert "DEFAULT_SAME_DIR_COST = 8" in ROUTER_SRC and "DEFAULT_CROSS_COST = 10" in ROUTER_SRC
        assert "DEFAULT_TURN_COST = 4" in ROUTER_SRC
        assert "occH" in ROUTER_SRC and "occV" in ROUTER_SRC
        assert "Heap.prototype.push" in ROUTER_SRC  # 二分ヒープは自前
        assert "metrics" in ROUTER_SRC and "boxHits" in ROUTER_SRC and "crossings" in ROUTER_SRC

    def test_ports_are_spread_on_a_side(self):
        assert "PORT_EDGE_FRACTION = 0.15" in ROUTER_SRC

    def test_arrows_drawn_by_the_diagram_not_the_library(self):
        block = _function_block(ARCH_SRC, "edgeSpec")
        assert "hidden: !visVisible" in block
        assert "spec.title" not in block  # 線のツールチップは無い
        mount = _function_block(ARCH_SRC, "mount")
        assert "drawRoutedEdges(ctx);" in mount
        assert mount.index("drawZones(ctx, model, network, opts);") < mount.index("drawRoutedEdges(ctx);")
        assert "router.route(" in mount

    def test_reroute_only_on_mount_selection_and_drag_end(self):
        mount = _function_block(ARCH_SRC, "mount")
        assert mount.count("reroute();") >= 3
        assert 'network.on("dragEnd"' in mount and 'network.once("afterDrawing"' in mount
        assert "reroute();" not in _function_block(ARCH_SRC, "drawContents")
        # 描画のたびに探索しない
        beforeDrawing = mount[mount.index('network.on("beforeDrawing"'): mount.index('network.on("dragging"')]
        assert "reroute" not in beforeDrawing

    def test_falls_back_to_library_lines(self):
        mount = _function_block(ARCH_SRC, "mount")
        assert "visFallback" in mount and "switchToLibraryLines" in mount
        assert "res.metrics === null" in mount
        assert "routeMetrics: function" in mount

    def test_edge_sets_keep_rt8(self):
        block = _function_block(ARCH_SRC, "activeEdges")
        assert 'edge.kind !== "handoff" && !touches' in block
        assert "normal.concat(strong)" in block

    def test_layout_reorders_by_neighbours_and_widens_passages(self):
        assert "reorderZones();" in _function_block(ARCH_SRC, "buildModel")
        for const in ("GAP_X = 64", "GAP_Y = 64", "ZONE_GAP = 64", "BAND_GAP = 64", "BUS_GAP = 56"):
            assert const in ARCH_SRC, const

    def test_load_order_and_versions(self):
        router = HTML_SRC.index("/js/theory-architecture-router.js?v=")
        arch = HTML_SRC.index("/js/theory-architecture.js?v=")
        graph = HTML_SRC.index("/js/admin-graph-review.js?v=")
        assert router < arch < graph

    def test_manual_describes_routed_arrows(self):
        assert "部品を避けた折れ線" in MANUAL_SRC
        assert "引き直されます" in MANUAL_SRC


class TestRouterRound2:
    def test_lane_pass_after_routing(self):
        assert "resolveLanes(paths, boxes, boxById, edges, laneStep, laneMin)" in ROUTER_SRC
        route = ROUTER_SRC[ROUTER_SRC.index("function routeInner"): ROUTER_SRC.index("function resolveLanes")]
        assert route.index("resolveLanes(") > route.index("search(startIdx")
        assert route.index("resolveLanes(") < route.index("computeMetrics(boxes, edges, paths, unrouted)", route.index("resolveLanes("))
        lanes = ROUTER_SRC[ROUTER_SRC.index("function resolveLanes"):]
        assert "fixed" in lanes and "k === 0" in lanes  # 始点・終点の箱に接する線分は動かさない
        assert "blockedBox" in lanes  # 箱に入るならずらさない
        assert "laneMin" in lanes

    def test_retry_long_detours_once(self):
        assert "detourFactor * straightCells" in ROUTER_SRC
        assert "search(startIdx, goalIdx, sc, gc, startPort.side, fromBundle, toBundle, 0.5)" in ROUTER_SRC

    def test_options_are_passed_from_the_diagram(self):
        assert "var ROUTE_OPTS = {" in ARCH_SRC
        for key in ("cell: 10", "turnCost: 4", "sameDirCost: 8", "crossCost: 10", "laneStep: 6", "laneMin: 3", "detourFactor: 3"):
            assert key in ARCH_SRC, key
        assert "ROUTE_OPTS" in _function_block(ARCH_SRC, "mount")

    def test_routing_order_is_short_first_and_separate_from_draw_order(self):
        block = _function_block(ARCH_SRC, "routingOrder")
        assert "Math.abs(a.x - b.x) + Math.abs(a.y - b.y)" in block
        assert "p.d - q.d" in block
        mount = _function_block(ARCH_SRC, "mount")
        assert "routingOrder(list, boxes)" in mount
        assert "routed.edges" in mount and "activeEdges(model, selectedNow)" in mount  # 描く順は従来どおり

    def test_arrow_look(self):
        assert "ARROW_WIDTH = 1.8" in ARCH_SRC and "ARROW_WIDTH_STRONG = 3" in ARCH_SRC
        assert "ARROW_HEAD_SIZE = 11" in ARCH_SRC and "ARROW_DIM_ALPHA = 0.25" in ARCH_SRC
        palette = ARCH_SRC[ARCH_SRC.index("var SOURCE_COLORS = ["): ARCH_SRC.index("];", ARCH_SRC.index("var SOURCE_COLORS = [")) + 2]
        assert palette.count('"#') == 6
        draw = _function_block(ARCH_SRC, "mount")
        assert "SOURCE_COLORS[colorIndex[e.from]]" in draw
        assert "ctx.arc(pts[0].x, pts[0].y, 3.5" in draw  # 出口の点

    def test_zone_adjacent_swap_pass(self):
        build = _function_block(ARCH_SRC, "buildModel")
        assert "swapPass();" in build and "swapCost(list, cols)" in build
        assert build.index("reorderZones();") < build.index("swapPass();")
