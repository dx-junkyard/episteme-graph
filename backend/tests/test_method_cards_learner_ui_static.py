"""手法のカード Phase 4（学習者側）の UI 静的ガードレール。

設計: ``docs/features/method_cards_design.md`` §8.2 / §8.3 / §9 / §13（MC7 / MC8 / MC11）。

1. ``method-card.js`` の学習者モードは学習 API（``/learning/courses/{cid}/method-cards/``）だけを読み、
   教員向けの操作（一覧・攻略の表・攻略の型の区画・現れる論文・前提の文字列）を出さない。
2. ``available:false`` はカードを描かない（事実文 1 行）・降下路は参照があるときだけボタンを出す。
3. 「まだ分からない」の 3 つの出口に推奨の語が無い・数を描かない・取り消しがある。
4. 画面文脈は参照（``method_card_key``）だけで、カードの本文を載せない（SA1）。
5. アンカー（学習画面 2 件・管理画面 1 件）・``index.html`` の読み込み。
"""

from __future__ import annotations

import re
from pathlib import Path

from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS, KNOWN_ADMIN_UI_ANCHOR_IDS
from core.help_kb.ui_anchors import KNOWN_UI_ANCHOR_IDS, UI_ANCHORS

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
MC_JS = JS_DIR / "method-card.js"
APP_JS = JS_DIR / "app.js"
GRAPH_REVIEW_JS = JS_DIR / "admin-graph-review.js"
INDEX_HTML = ROOT / "frontend" / "public" / "index.html"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"
STUDENT_MANUAL = ROOT / "docs" / "manual" / "student" / "02-student.md"
TEACHER_MANUAL = ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_block(src: str, name: str) -> str:
    start = src.index("function " + name + "(")
    depth = 0
    i = src.index("{", start)
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[start : j + 1]
    raise AssertionError(name)


class TestLearnerModeReadsLearningApiOnly:
    def test_card_path_learner_branch_uses_learning_api(self):
        src = _read(MC_JS)
        base = _function_block(src, "learnerCardBase")
        assert '"/learning/courses/"' in base
        assert '"/method-cards/"' in base
        path = _function_block(src, "cardPath")
        learner_branch = path[: path.index("isStrategyKey(cardKey)) return")]
        assert "isLearner()" in learner_branch
        assert "learnerCardBase(cardKey)" in learner_branch
        assert "/admin/" not in learner_branch

    def test_unclear_posts_to_learning_api(self):
        src = _read(MC_JS)
        block = _function_block(src, "unclearHtml")
        assert 'learnerCardBase(key) + "/unclear"' in block
        assert '"/learning/method-cards/unclear/"' in block
        assert '"/withdraw"' in block
        assert "/admin/" not in block

    def test_learner_open_requires_course(self):
        # 攻略の型のライブラリ Phase 3 以降、攻略の型のカードも学習者モードで開ける（学習 API から）。
        block = _function_block(_read(MC_JS), "open")
        assert 'context.mode === "learner"' in block
        assert "isStrategyKey(cardKey)" in block
        assert "str(context.course_id)" in block


class TestNoTeacherOperationsInLearnerMode:
    def test_render_card_skips_teacher_sections(self):
        block = _function_block(_read(MC_JS), "renderCard")
        # 攻略の型のライブラリ Phase 3: 「この手法が仕える攻略」は学習者にも出す（学習者 DTO は凍結版のある型だけ）。
        assert "servesHtml(card, dto.serves_strategies)" in block
        assert "if (!isLearner()) servesHtml(" not in block
        assert "!isLearner()) appearsInHtml(" in block
        assert "if (!isLearner()) requiresHtml(" in block
        assert "if (isLearner()) unclearHtml(" in block

    def test_back_to_catalog_hidden_for_learner(self):
        block = _function_block(_read(MC_JS), "backToCatalogHtml")
        assert "isLearner()" in block

    def test_catalog_and_attack_table_force_admin_mode(self):
        src = _read(MC_JS)
        for name in ("openCatalog", "openAttackTable"):
            block = _function_block(src, name)
            assert 'state.mode = "admin"' in block

    def test_unclear_block_has_no_decide_controls(self):
        block = _function_block(_read(MC_JS), "unclearHtml") + _function_block(_read(MC_JS), "unclearExits")
        for word in ("確定", "見送り", "decide", "/admin/"):
            assert word not in block


class TestAvailableFalse:
    def test_open_renders_fact_for_unavailable(self):
        block = _function_block(_read(MC_JS), "open")
        assert "dto.available === false" in block
        assert "renderFact(body" in block

    def test_descent_button_only_with_method_card_ref(self):
        src = _read(APP_JS)
        block = _function_block(src, "buildDescentRungNode")
        assert "item.method_card" in block
        assert "mcRef && mcRef.card_key" in block
        # 参照が無ければ従来の 1 行（ボタンにしない）
        assert 'addLine(row, "descent-reveal-op", item.operation_label)' in block
        # 自動で開かない: open はクリックのハンドラの中だけ
        assert block.count("window.MethodCard.open(") == 1
        assert 'addEventListener("click"' in block
        assert 'mode: "learner"' in block


class TestUnclearExits:
    def test_three_exits_same_part(self):
        block = _function_block(_read(MC_JS), "unclearExits")
        assert block.count("exitBox(") == 3
        assert "LABELS.exit_prereq" in block
        assert "LABELS.exit_example" in block
        assert "LABELS.exit_ask" in block
        # ② は区画があるときだけ
        assert "dto.context && ctxSec" in block

    def test_no_recommendation_words(self):
        src = _read(MC_JS)
        block = _function_block(src, "unclearExits") + _function_block(src, "unclearHtml")
        labels = re.search(r"unclear: \"まだ分からない\",(.*?)unclear_insights:", src, re.S).group(1)
        for word in ("おすすめ", "お勧め", "推奨", "まずは", "がおすすめ", "最適", "次は"):
            assert word not in block
            assert word not in labels

    def test_no_counts_or_badges(self):
        src = _read(MC_JS)
        block = _function_block(src, "unclearExits") + _function_block(src, "unclearHtml")
        for word in ("count", "length +", "badge", "回目", "件", "人数"):
            assert word not in block

    def test_withdraw_present(self):
        block = _function_block(_read(MC_JS), "unclearHtml")
        assert "LABELS.unclear_withdraw" in block
        assert "res.trace_id" in block

    def test_teacher_recorded_false_shows_fact_only(self):
        block = _function_block(_read(MC_JS), "unclearHtml")
        assert "res.recorded !== false" in block

    def test_ask_sets_one_turn_key_and_closes(self):
        block = _function_block(_read(MC_JS), "unclearExits")
        ask = block[block.index("LABELS.exit_ask, function"):]
        assert "close();" in ask
        assert "state.askKey = key" in ask
        assert "focusComposer()" in ask


class TestScreenContextReferenceOnly:
    def test_learning_screen_context_sends_key_only(self):
        block = _function_block(_read(APP_JS), "getScreenContext")
        assert "selection.method_card_key" in block
        assert "currentCardKey()" in block
        assert "takeAskCardKey()" in block
        mc_part = block[block.index("window.MethodCard"):block.index("selection.method_card_key")]
        for word in ("one_line", "keeps", "loses", "textContent", "innerHTML", ".dto"):
            assert word not in mc_part

    def test_graph_review_screen_context_sends_key_only(self):
        block = _function_block(_read(GRAPH_REVIEW_JS), "getScreenContext")
        assert "selection.method_card_key" in block
        assert "currentCardKey()" in block
        for word in ("one_line", "keeps", "loses", "innerHTML"):
            assert word not in block

    def test_take_ask_key_clears(self):
        src = _read(MC_JS)
        start = src.index("takeAskCardKey: function")
        part = src[start : start + 200]
        assert 'state.askKey = ""' in part


class TestTeacherInsights:
    def test_insights_section_reads_admin_api_and_mounts_indicator(self):
        block = _function_block(_read(MC_JS), "unclearInsightsHtml")
        assert '"/admin/method-cards/unclear-insights"' in block
        assert "AdminIndicators.mount" in block
        assert '"method-card-unclear"' in block
        assert "it.count_range" in block
        assert "it.fact" in block
        # 項目ゼロ・取得失敗は区画ごと出さない
        assert "removeChild(holder)" in block
        assert ".catch(" in block

    def test_insights_only_in_catalog(self):
        src = _read(MC_JS)
        assert "unclearInsightsHtml(root)" in _function_block(src, "renderCatalog")


class TestAnchorsAndAssets:
    def test_learner_anchors_registered(self):
        for anchor, ref in (
            ("material.method-card", "student/02-student.md#method-card"),
            ("material.method-card-unclear", "student/02-student.md#method-card-unclear"),
        ):
            assert anchor in KNOWN_UI_ANCHOR_IDS
            assert UI_ANCHORS[anchor] == ref

    def test_learner_anchor_carriers(self):
        assert "material.method-card" in _read(APP_JS)
        src = _read(MC_JS)
        assert 'card: "material.method-card"' in src
        assert 'unclear: "material.method-card-unclear"' in src

    def test_admin_anchor_registered(self):
        anchor = "graph-review.method-unclear-insights"
        assert anchor in KNOWN_ADMIN_UI_ANCHOR_IDS
        assert ADMIN_UI_ANCHORS[anchor] == "teacher/26-admin-graph-review.md#method-unclear-insights"
        assert anchor in _read(MC_JS)

    def test_manual_sections(self):
        student = _read(STUDENT_MANUAL)
        assert "{#method-card}" in student
        assert "{#method-card-unclear}" in student
        assert "{#method-unclear-insights}" in _read(TEACHER_MANUAL)

    def test_index_html_loads_card_assets(self):
        html = _read(INDEX_HTML)
        assert '/css/method-card.css?v=' in html
        assert '/js/method-card.js?v=' in html
        assert '/js/method-card-sketch.js?v=' in html
        assert '/js/theory-architecture.js?v=' in html

    def test_admin_html_version_bumped(self):
        html = _read(ADMIN_HTML)
        assert "method-card.js?v=" in html
        assert "learner-20261202-1" in html

    def test_method_card_js_is_es5(self):
        src = _read(MC_JS)
        assert not re.search(r"\b(const|let)\s", src)
        assert "=>" not in src
        assert "`" not in src
