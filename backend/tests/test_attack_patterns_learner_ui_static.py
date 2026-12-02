"""攻略の型のライブラリ Phase 3（学習者側・作業台）の UI 静的ガードレール。

設計: ``docs/features/attack_pattern_library_design.md`` §2（AK5〜AK7・AK11）/ §11 / §14（AK-O1）。

1. discuss の開幕「この論文の攻め方」は印（``attack_storyline_available``）のある論文だけ・既定は閉じた details・
   開いたときに筋の学習 API を 1 回だけ取る。
2. ``strategy`` の無い行では攻略の型の名前もボタンも出さない。
3. 予想は精読モードのときだけ・選んだ値を保存も送信もしない・正誤の語が無い・「予想せずに見る」がある。
4. ``method-card.js`` の学習者モードは攻略の型のカードを学習 API から開き、教員向けの欄を出さない。
5. 作業台の層「攻略の読み」で共有のボタンを出さない・並置の API を読む・ページにアンカーを付けない。
6. アンカー（学習画面 2 件）とマニュアルの節・``?v=``。
"""

from __future__ import annotations

import re
from pathlib import Path

from core.help_kb.ui_anchors import KNOWN_UI_ANCHOR_IDS, UI_ANCHORS

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
DISCUSS_JS = (JS_DIR / "discuss.js").read_text(encoding="utf-8")
MC_JS = (JS_DIR / "method-card.js").read_text(encoding="utf-8")
WB_JS = (JS_DIR / "workbench.js").read_text(encoding="utf-8")
APP_JS = (JS_DIR / "app.js").read_text(encoding="utf-8")
WB_HTML = (ROOT / "frontend" / "public" / "workbench.html").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "frontend" / "public" / "index.html").read_text(encoding="utf-8")
ADMIN_HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
STUDENT_MANUAL = (ROOT / "docs" / "manual" / "student" / "02-student.md").read_text(encoding="utf-8")


def _fn(src: str, name: str) -> str:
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


def _attack_part_of_discuss() -> str:
    start = DISCUSS_JS.index("この論文の攻め方（攻略の型のライブラリ Phase 3")
    end = DISCUSS_JS.index("function bindAttackStoryline(")
    return DISCUSS_JS[start:end] + _fn(DISCUSS_JS, "bindAttackStoryline")


class TestStorylineSection:
    def test_only_when_flagged_and_closed_by_default(self):
        block = _fn(DISCUSS_JS, "renderAttackStorylineSection")
        assert "doc.attack_storyline_available !== true" in block
        assert "<details" in block and " open" not in block
        assert 'data-ui-anchor="discuss.attack-storyline"' in block
        assert "renderAttackStorylineSection(doc)" in _fn(DISCUSS_JS, "buildOpeningHtml")
        assert "bindAttackStoryline(containerEl)" in _fn(DISCUSS_JS, "bindOpeningEvents")

    def test_fetch_once_on_open_from_learning_api(self):
        path = _fn(DISCUSS_JS, "attackStorylinePath")
        assert '"/learning/courses/"' in path and '"/attack-storyline"' in path
        assert '"/learning/documents/"' in path
        assert "/admin/" not in path
        bind = _fn(DISCUSS_JS, "bindAttackStoryline")
        assert 'det.addEventListener("toggle"' in bind
        assert "attackStoryCache" in bind  # 2 回目からはメモリの写しで描き直す
        # 自動で開かない: open を立てるのは本人が開いた記録があるときだけ
        assert "if (attackOpenKeys[key]) { det.open = true" in bind

    def test_strategy_row_without_strategy_shows_nothing(self):
        block = _fn(DISCUSS_JS, "attackStrategyHtml")
        assert "if (!s || " in block and 'return "";' in block

    def test_labels_and_facts_pass_through(self):
        draw = _fn(DISCUSS_JS, "drawAttackStoryline")
        assert "dto.label" in draw and "dto.facts" in draw
        assert "typesetOpening(host)" in draw  # 数式は既存の描画の入口だけ
        assert "item.facts" in _fn(DISCUSS_JS, "attackRowRestHtml")

    def test_no_counts_or_judgement_words(self):
        part = _attack_part_of_discuss()
        for word in ("正解", "不正解", "正しい", "間違", "当たり", "外れ", "一致", "おすすめ", "推奨", "件", ".length + "):
            assert word not in part, word

    def test_cards_open_only_in_course_context(self):
        block = _fn(DISCUSS_JS, "attackCardsOpenable")
        assert 'ctx.kind === "course"' in block
        bind = _fn(DISCUSS_JS, "bindAttackRow")
        assert bind.count('mode: "learner"') == 2


class TestPredictBeforeReveal:
    def test_only_in_precision_mode_in_course(self):
        block = _fn(DISCUSS_JS, "attackPredictOn")
        assert 'ctx.kind === "course"' in block and "isPrecisionReadingOn()" in block
        row = _fn(DISCUSS_JS, "attackRowHtml")
        assert "predictOn && options.length" in row
        assert "item.predict_options" in row

    def test_skip_button_same_weight(self):
        block = _fn(DISCUSS_JS, "attackPredictHtml")
        assert "ATTACK_LABELS.predict_skip" in block
        assert block.count('class="discuss-attack-predict-btn"') == 2
        assert 'data-ui-anchor="discuss.attack-predict"' in block

    def test_prediction_not_saved_or_sent(self):
        part = _attack_part_of_discuss()
        assert "localStorage" not in part and "sessionStorage" not in part
        assert 'method: "POST"' not in part and "sendDiscussMetric" not in part
        assert "attackPredictions[" in _fn(DISCUSS_JS, "bindAttackRow")

    def test_side_by_side(self):
        block = _fn(DISCUSS_JS, "attackSideBySideHtml")
        assert "ATTACK_LABELS.predict_mine" in block and "ATTACK_LABELS.predict_paper" in block


class TestLearnerStrategyCard:
    def test_learner_strategy_card_reads_learning_api(self):
        base = _fn(MC_JS, "learnerStrategyBase")
        assert '"/learning/courses/"' in base and '"/attack-patterns/"' in base
        path = _fn(MC_JS, "cardPath")
        learner = path[: path.index('"/admin/attack-patterns/"')]
        assert "learnerStrategyBase(cardKey)" in learner

    def test_teacher_sections_hidden_for_learner(self):
        block = _fn(MC_JS, "renderStrategyCard")
        assert "!isLearner() && obs.length" in block  # 比較の導線
        assert "backToCatalogHtml(card)" in block      # 攻略の表への戻り（学習者では出ない）
        assert "isLearner()" in _fn(MC_JS, "backToCatalogHtml")

    def test_any_obstacle_name_rendered(self):
        assert "dto.any_obstacle_name" in _fn(MC_JS, "renderStrategyCard")

    def test_serves_for_learner(self):
        assert "servesHtml(card, dto.serves_strategies)" in _fn(MC_JS, "renderCard")

    def test_es5(self):
        assert not re.search(r"\b(const|let)\s", MC_JS)
        assert "=>" not in MC_JS


class TestDescentStepContext:
    def test_app_passes_document_and_step(self):
        block = _fn(APP_JS, "buildDescentRungNode")
        assert "mcRef.document_id && mcRef.step_ref" in block
        assert "mcCtx.step = String(mcRef.step_ref)" in block


class TestWorkbenchAttackReading:
    def test_layer_option_and_vocab(self):
        assert '<option value="attack_reading">攻略の読み</option>' in WB_HTML
        assert 'api("/attack-vocab")' in _fn(WB_JS, "ensureAttackVocab")

    def test_compare_reads_api_and_does_not_score(self):
        block = _fn(WB_JS, "showAttackCompare")
        assert '"/attack-compare"' in block
        assert "data.label" in block and "data.facts" in block
        for word in ("点", "正解", "一致", "%"):
            assert word not in block, word

    def test_no_share_button_for_attack_layer(self):
        card = _fn(WB_JS, "attackPartCard")
        assert "sharePart" not in card and "共通ライブラリの候補に出す" not in card
        assert "if (part.layer === LAYER_ATTACK_READING) return attackPartCard(part);" in _fn(WB_JS, "partCard")

    def test_no_anchors_in_workbench_page(self):
        assert 'data-ui-anchor="' not in WB_HTML
        assert '"data-ui-anchor"' not in WB_JS and 'data-ui-anchor="' not in WB_JS


class TestAnchorsAndManual:
    def test_anchors_registered(self):
        for anchor, ref in (
            ("discuss.attack-storyline", "student/02-student.md#attack-storyline"),
            ("discuss.attack-predict", "student/02-student.md#attack-storyline-predict"),
        ):
            assert anchor in KNOWN_UI_ANCHOR_IDS
            assert UI_ANCHORS[anchor] == ref
            assert anchor in DISCUSS_JS

    def test_manual_sections(self):
        for anchor in ("{#attack-storyline}", "{#attack-storyline-predict}", "{#workbench-attack-reading}"):
            assert anchor in STUDENT_MANUAL
        assert "/api/" not in STUDENT_MANUAL[STUDENT_MANUAL.index("{#attack-storyline}"):][:3000]

    def test_versions_bumped(self):
        for html in (INDEX_HTML, ADMIN_HTML, WB_HTML):
            assert "ak3-20261203" in html
        assert re.search(r"discuss\.js\?v=[^\"]*ak3-20261203-1", INDEX_HTML)
        assert re.search(r"method-card\.js\?v=[^\"]*ak3-20261203-1", INDEX_HTML)
        assert re.search(r"method-card\.css\?v=[^\"]*ak3-20261203-1", INDEX_HTML)
        assert re.search(r"workbench\.js\?v=[^\"]*attack-20261203-1", WB_HTML)
