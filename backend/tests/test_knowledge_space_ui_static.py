"""知識の空間の画面（knowledge-space.js）の静的な契約（docs/features/knowledge_space_design.md §6）。

- ES5 で書かれている（アロー関数・テンプレート文字列・let/const を使わない）。
- 種類・関係・濃さ・出所・凡例の日本語を JS に持たない（KS5。DTO の legend / label から描く）。
- API 3 本（neighborhood / search / talk）を呼び、ポーリングしない。
- アンカー（knowledge-space.* 6 件 + グラフレビューの入口）の担体がある。
- innerHTML に DTO の値を直接入れない（骨格の固定文字列と、esc を通す mathHtml だけ）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "frontend" / "public" / "js" / "knowledge-space.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend" / "public" / "css" / "knowledge-space.css").read_text(encoding="utf-8")
GRAPH_REVIEW_JS = (ROOT / "frontend" / "public" / "js" / "admin-graph-review.js").read_text(encoding="utf-8")
ADMIN_JS = (ROOT / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
ADMIN_HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
MANUAL = ROOT / "docs" / "manual" / "teacher" / "30-admin-knowledge-space.md"

KS_ANCHORS = (
    "knowledge-space.canvas",
    "knowledge-space.list",
    "knowledge-space.spread",
    "knowledge-space.unfocus",
    "knowledge-space.open-target",
    "knowledge-space.talk",
    "knowledge-space.search",
    "knowledge-space.compare",
)


def _code_only(src: str) -> str:
    """コメントを除いた本文（文字列の中の // は残る程度の粗い除去で足りる）。"""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(line.split("//", 1)[0] if line.strip().startswith("//") else line for line in src.splitlines())


class TestEs5:
    def test_no_es6_syntax(self):
        code = _code_only(JS)
        assert "=>" not in code
        assert "`" not in code
        assert not re.search(r"\blet\s", code)
        assert not re.search(r"\bconst\s", code)

    def test_public_api(self):
        assert "window.KnowledgeSpace = {" in JS
        for name in ("init:", "open: open", "close: close"):
            assert name in JS


class TestVocabularyFromServer:
    # 種類・関係・濃さ・出所・凡例の文（正本は core/knowledge_space/schema.py）。
    FORBIDDEN = (
        "攻略の型", "式の形", "共通部品の候補", "手法（族）", "手法（型）", "名前のある手法",
        "分野（領域）", "分野（概念）",
        "論文との結びつきはまだ無い", "候補の結びつきがある", "論文 1 本に現れる", "別の論文 2 本以上に現れる",
        "現れる論文", "この論文に現れる部品", "ここに位置づく論文", "分野での位置", "含む概念", "属する領域",
        "この攻略を支える手法", "支える攻略",
        "教員確認済み", "AI の原案", "取り込み済みの論文", "教員が凍結した",
        "実線:", "点線:", "二重:", "左右と奥行きに意味", "このコーパスの中では",
    )

    def test_no_japanese_vocabulary_tables(self):
        found = [w for w in self.FORBIDDEN if w in JS]
        assert found == [], found

    def test_style_table_has_no_labels(self):
        m = re.search(r"var STYLE = \{(.*?)\};", JS, flags=re.S)
        assert m
        assert "label" not in m.group(1)
        assert not re.search(r"[぀-ヿ一-鿿]", m.group(1))

    def test_reads_legend_and_labels_from_dto(self):
        for key in ("legend.types", "legend.fills", "legend.lines", "legend.axis", "provenance_label",
                    "status_label", "g.label", "c.facts"):
            assert key in JS, key


class TestApi:
    def test_calls_three_endpoints(self):
        assert '"/admin/knowledge-space/neighborhood?node="' in JS
        assert '"/admin/knowledge-space/search?q="' in JS
        assert '"/admin/knowledge-space/talk"' in JS

    def test_no_polling(self):
        assert "setInterval" not in JS
        # 1 回きりのタイマーは、声の無い間にマイクを切る 1 か所だけ（音声対話の設計書 KV10。ポーリングではない）。
        assert JS.count("setTimeout(") == 1
        assert re.search(r"setTimeout\(function \(\) \{\s*if \(s === st && voiceActive\(\)\) stopVoice\(T\.voiceOffIdle\);", JS)

    def test_talk_history_is_bounded_and_not_stored(self):
        assert "TALK_HISTORY_TURNS = 8" in JS
        assert "localStorage" not in JS
        assert "sessionStorage" not in JS

    def test_handles_429_and_failure(self):
        assert "status === 429" in JS
        assert "応答を取得できませんでした。" in JS

    def test_reduced_motion(self):
        assert "prefers-reduced-motion" in JS


class TestSafety:
    def test_inner_html_only_static_or_escaped(self):
        rhs = re.findall(r"\.innerHTML\s*=\s*([^;]+);", JS)
        assert rhs, "innerHTML の代入が見つからない"
        for value in rhs:
            assert value.strip() in ("SKELETON_HTML", "mathHtml(text)"), value

    def test_math_html_escapes(self):
        m = re.search(r"function mathHtml\(text\) \{(.*?)\n  \}", JS, flags=re.S)
        assert m and "esc(" in m.group(1)


class TestAnchors:
    def test_anchor_carriers(self):
        for anchor in KS_ANCHORS:
            assert 'data-ui-anchor="' + anchor + '"' in JS or '"data-ui-anchor", "' + anchor + '"' in JS, anchor

    def test_anchors_registered_with_manual(self):
        import sys

        sys.path.insert(0, str(ROOT / "backend"))
        from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS, KNOWN_ADMIN_UI_ANCHOR_IDS
        from core.help_kb import manual

        manual_text = MANUAL.read_text(encoding="utf-8")
        for anchor in KS_ANCHORS:
            assert anchor in KNOWN_ADMIN_UI_ANCHOR_IDS
            ref = ADMIN_UI_ANCHORS[anchor]
            assert ref.startswith("teacher/30-admin-knowledge-space.md#"), ref
            assert "{#" + ref.split("#", 1)[1] + "}" in manual_text
        assert ADMIN_UI_ANCHORS["graph-review.open-knowledge-space"].startswith("teacher/26-admin-graph-review.md#")
        assert "30-admin-knowledge-space.md" in manual.RESEARCHER_TEACHER_FILES


class TestWiring:
    def test_graph_review_button(self):
        assert 'data-ui-anchor="graph-review.open-knowledge-space"' in GRAPH_REVIEW_JS
        assert "知識の空間で見る" in GRAPH_REVIEW_JS
        assert "window.KnowledgeSpace.open(" in GRAPH_REVIEW_JS
        assert '"paper:" + state.documentId' in GRAPH_REVIEW_JS
        # モジュールが無ければボタンを出さない
        assert "(window.KnowledgeSpace\n" in GRAPH_REVIEW_JS or "(window.KnowledgeSpace ?" in GRAPH_REVIEW_JS

    def test_open_target_uses_existing_screens(self):
        assert "window.GraphReview.open(" in JS
        assert "window.MethodCard.open(" in JS

    def test_admin_di_and_html(self):
        assert "window.KnowledgeSpace.init({ apiFetch: apiFetch, escHtml: escHtml })" in ADMIN_JS
        assert "/css/knowledge-space.css?v=" in ADMIN_HTML
        assert ADMIN_HTML.index("/js/knowledge-space.js?v=") < ADMIN_HTML.index("/js/admin.js?v=")

    def test_layering(self):
        # グラフレビュー（1200）・Copilot の印より上、手法のカード（12000）より下
        m = re.search(r"\.ks-overlay \{[^}]*z-index:\s*(\d+)", CSS, flags=re.S)
        assert m and 10060 < int(m.group(1)) < 12000
        assert "body.ks-open .admin-inspect-tooltip" in CSS

    def test_escape_defers_to_method_card(self):
        assert 'getElementById("method-card-modal")' in JS

    def test_copilot_capability(self):
        import sys

        sys.path.insert(0, str(ROOT / "backend"))
        from core.admin_assistant import capabilities as caps

        cap = caps.get_capability("materials.knowledge_space")
        assert cap is not None
        assert cap.kind == caps.KIND_GUIDANCE_ONLY
        assert cap.howto_doc == "admin_operations/materials.md#knowledge-space"
        ops = (ROOT / "docs" / "admin_operations" / "materials.md").read_text(encoding="utf-8")
        assert "{#knowledge-space}" in ops


class TestRound1Fixes:
    """ks_loop 第 1 周 担当 B（IK-1325〜IK-1329）の画面の契約。"""

    def test_notes_quote_only_paper_text(self):
        # 「」で囲むのは論文の文だけ。種別の名前はサーバの kind_label（JS に表を持たない）。
        assert 'paper ? "「" + text + "」" : text' in JS
        assert "nt.kind_label" in JS and "nt.role_label" in JS
        assert "context_facts" in JS
        code = _code_only(JS)
        assert "論文の文" not in code and "解析の要約" not in code
        assert "何に阻まれたか" not in code and "何を手放したか" not in code
        assert '"「" + item.note + "」"' not in JS

    def test_line_certainty_from_dto(self):
        # 束への線は中の確定の有無、2 つ先は preview[].sure。固定の実線にしない。
        assert "sure: anySure" in JS
        assert "sure: !!outer[m].sure" in JS
        assert "sure: true, near: false" not in JS
        assert "partial: partial" in JS and "T.figPartial" in JS

    def test_card_context_passes_paper_and_step(self):
        assert "cardContext()" in JS
        assert "MethodCard.open({ card_key: str(target.card_key) }, {})" not in JS
        assert "ctx.step_ref" in JS and "out.step" in JS
        assert "lastTrailPaper()" in JS

    def test_search_and_compare_entry(self):
        assert 'data-ui-anchor="knowledge-space.search"' in JS
        assert '"data-ui-anchor", "knowledge-space.compare"' in JS
        assert "window.PaperCompare.open(" in JS
        assert "data.fact" in JS

    def test_strip_shows_start_and_now_and_talk_sends_trail(self):
        assert "function renderStrip()" in JS and "T.stripFrom" in JS and "T.stripNow" in JS
        assert "trail: trailRefs" in JS

    def test_talk_window_does_not_cover_list(self):
        # 対話の窓は右の列の中（一覧の下）に開く — 固定配置で一覧を覆わない。
        m = re.search(r"\.ks-bot \{([^}]*)\}", CSS)
        assert m and "position: fixed" not in m.group(1)
        assert JS.index('class="ks-bot"') < JS.index('class="ks-side-foot"')


class TestWave2:
    """第 2 周の是正（X3〜X9）の画面の契約。"""

    def test_talk_window_is_a_third_column_on_wide_screens(self):
        assert "@media (min-width: 1200px)" in CSS
        assert ".ks-main.ks-talk-open" in CSS and "display: contents" in CSS
        assert '"ks-main" + (show ? " ks-talk-open" : "")' in JS

    def test_reason_and_search_hits_render_math_and_where(self):
        assert "ks-chip-reason" in JS and "setMath(rs, ch.reason)" in JS
        assert "n.where" in JS and "ks-hit-name" in JS
        assert "short(plainName(n), 28)" not in JS

    def test_row_meta_under_title_and_note_fact_from_server(self):
        assert "ks-meta" in JS and "item.note_fact" in JS

    def test_neighborhood_sends_from_and_draws_shared(self):
        assert '"&from="' in JS and "shared_with_origin" in JS
        assert "function comparePapers()" in JS

    def test_legend_node_and_edge_lines(self):
        assert "lines.node" in JS and "lines.edge" in JS
