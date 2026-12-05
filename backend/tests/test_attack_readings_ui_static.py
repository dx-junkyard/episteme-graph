"""攻略の読み取り — 画面の静的ガードレール（attack_pattern_library_design.md §7.5 / §8 / §10・Phase 2）。

- グラフレビュー「この論文の攻略」の区画: 既定は折りたたみ・開いたときに GET を遅延取得・ポーリングしない。
- 筋（確定）・候補（AI の読み取り・未確認）・手法からの逆引き（出所ラベル必須）を別の区画に分ける。
- 見送りは理由必須（空なら送信しない）。付け替えの選択肢は material.strategies。
- 「攻略を読み取る」は押す前に事実文 confirm。編集権限が無いと分かったら無効 + 理由。
- 文と式が混ざる文字列は既存の描画の入口（richText / rich / EGMath）だけ。数を描かない。語彙表を JS に持たない。
- 攻略の型のカード・攻略の表に Phase 2 の欄（papers_facts / used_strategies / papers / compare への導線）。
  学習者モードでは出さない。
- 2 本の論文の比較に「攻略」の区画（attacks が無ければ出さない）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
GR_JS = (JS_DIR / "admin-graph-review.js").read_text(encoding="utf-8")
CARD_JS = (JS_DIR / "method-card.js").read_text(encoding="utf-8")
PC_JS = (JS_DIR / "admin-paper-compare.js").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
MANUAL_GR = (ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md").read_text(encoding="utf-8")
MANUAL_PC = (ROOT / "docs" / "manual" / "teacher" / "29-admin-paper-compare.md").read_text(encoding="utf-8")

GR_FUNCS = (
    "resetAttackSection", "loadAttackReadings", "renderAttackProposeButton", "attackFactsHtml",
    "attackStrategyButtonHtml", "attackMethodButtonHtml", "attackQuotesHtml", "attackPart", "attackReadingBodyHtml",
    "attackReadingById", "attackStorylineHtml", "attackStrategyOptionsHtml", "attackCandidatesHtml", "attackReverseHtml",
    "attackCheckboxesHtml", "attackManualHtml", "renderAttackSection", "wireAttackControls", "attackWriteFailure",
    "patchAttackReading", "createAttackReading", "proposeAttackReadings", "highlightAttackReading",
)
CARD_FUNCS = ("paperTitleList", "attackRowUsage", "compareButton", "renderAttackCompare", "openAttackCompare")
PC_FUNCS = ("renderAttacks", "attackStrategyHtml", "attackEntryHtml", "attackSidesHtml", "renderAttackSameStrategy",
            "renderAttackSameObstacle", "renderAttackOne")

NEW_ANCHORS = {
    "graph-review.attack-section": GR_JS,
    "graph-review.attack-propose": GR_JS,
    "graph-review.attack-row": GR_JS,
    "graph-review.attack-decide": GR_JS,
    "graph-review.attack-reassign": GR_JS,
    "graph-review.attack-reverse": GR_JS,
    "graph-review.attack-manual": GR_JS,
    "graph-review.attack-manual-submit": GR_JS,
    "method-card.attack-compare": CARD_JS,
    "paper-compare.attacks": PC_JS,
}


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", src)


def _fn(src: str, name: str) -> str:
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


def _all_funcs():
    for name in GR_FUNCS:
        yield GR_JS, name
    for name in CARD_FUNCS:
        yield CARD_JS, name
    for name in PC_FUNCS:
        yield PC_JS, name


class TestEs5:
    def test_functions_are_es5(self):
        for src, name in _all_funcs():
            code = _strip_comments(_fn(src, name))
            assert "=>" not in code, name
            assert "`" not in code, name
            assert not re.search(r"\b(let|const)\s", code), name

    def test_no_brace_in_regex_literals(self):
        for src, name in _all_funcs():
            code = _strip_comments(_fn(src, name))
            assert "RegExp" not in code, name
            assert not re.search(r"/[^/\n]*\{[^/\n]*/[gimsuy]*[.;,)]", code), name


class TestGraphReviewSection:
    def test_section_is_collapsed_details_below_summary(self):
        summary = GR_JS.index('id="graph-review-paper-summary"')
        section = GR_JS.index('id="graph-review-attack"')
        network = GR_JS.index('id="graph-review-network-wrap"')
        assert summary < section < network
        tag = GR_JS[section - 20: section + 80]
        assert "<details" in tag and " open" not in tag

    def test_lazy_fetch_on_toggle_no_polling(self):
        assert 'addEventListener("toggle"' in GR_JS
        assert "loadAttackReadings(false)" in GR_JS
        block = _fn(GR_JS, "loadAttackReadings")
        assert 'attackPath("")' in block
        assert '"/attack-readings"' in _fn(GR_JS, "attackPath")
        for name in GR_FUNCS:
            code = _fn(GR_JS, name)
            assert "setInterval" not in code, name

    def test_state_reset_per_document(self):
        block = _fn(GR_JS, "open")
        for key in ("state.attack = null", "state.attackRequested = false", "state.attackForbidden = false",
                    "resetAttackSection()"):
            assert key in block, key

    def test_storyline_candidates_reverse_are_separate(self):
        render = _fn(GR_JS, "renderAttackSection")
        order = ("attackStorylineHtml(data)", "attackCandidatesHtml(data)", "attackReverseHtml(data)",
                 "attackManualHtml(data)")
        positions = [render.index(k) for k in order]
        assert positions == sorted(positions)
        assert "data.storyline" in _fn(GR_JS, "attackStorylineHtml")
        assert "data.storyline_facts" in _fn(GR_JS, "attackStorylineHtml")
        assert "data.candidates" in _fn(GR_JS, "attackCandidatesHtml")
        assert "data.candidates" not in _fn(GR_JS, "attackStorylineHtml")
        rev = _fn(GR_JS, "attackReverseHtml")
        assert "data.reverse_lookup" in rev
        assert "data.reverse_lookup_label" in rev
        assert "attackReadingBodyHtml" not in rev  # 逆引きを読み取りの行の形で描かない

    def test_unordered_rows_go_last_with_dto_facts(self):
        block = _fn(GR_JS, "attackStorylineHtml")
        assert "ordered.concat(unordered)" in block
        assert "item.facts" in block and "reading.facts" in block

    def test_reading_body_from_dto(self):
        block = _fn(GR_JS, "attackReadingBodyHtml")
        for key in ("r.obstacle_name", "r.obstacle_claims", "r.strategy", "r.steps", "r.concession_name",
                    "r.concession_claims", "s.step_ref", "s.operation_label"):
            assert key in block, key
        order = ("ATTACK_PART_LABELS.obstacle", "ATTACK_PART_LABELS.strategy", "ATTACK_PART_LABELS.methods",
                 "ATTACK_PART_LABELS.concession")
        positions = [block.index(k) for k in order]
        assert positions == sorted(positions)

    def test_candidates_show_status_label_and_controls(self):
        block = _fn(GR_JS, "attackCandidatesHtml")
        assert "r.status_label" in block and "r.origin_label" in block
        assert "data-graph-review-attack-approve" in block
        assert "data-graph-review-attack-dismiss" in block
        assert "data-graph-review-attack-reassign" in block
        assert "attackStrategyOptionsHtml(data" in block
        assert "material.strategies" in _fn(GR_JS, "attackStrategyOptionsHtml")

    def test_dismiss_requires_reason(self):
        wire = _fn(GR_JS, "wireAttackControls")
        assert "if (!reason) { attackRowStatus(row, ATTACK_DISMISS_EMPTY_TEXT" in wire
        assert '{ action: "dismiss", reason: reason }' in wire
        assert '{ action: "approve" }' in wire
        assert 'action: "reassign", strategy_key: this.value' in wire

    def test_patch_and_errors(self):
        block = _fn(GR_JS, "patchAttackReading")
        assert '"/admin/attack-readings/" + encodeURIComponent(readingId)' in block
        assert 'method: "PATCH"' in block
        fail = _fn(GR_JS, "attackWriteFailure")
        assert "res.status === 403 || res.status === 404" in fail
        assert "state.attackForbidden = true" in fail
        assert "errorDetailText(res, fallback)" in fail  # 409・422 は detail の事実文を素通し

    def test_propose_confirms_and_shows_facts(self):
        block = _fn(GR_JS, "proposeAttackReadings")
        assert "window.confirm(ATTACK_PROPOSE_CONFIRM)" in block
        assert block.index("window.confirm") < block.index("deps.apiFetch")
        assert 'attackPath("/propose")' in block
        assert "data.facts" in block
        assert "coverage" not in block  # 取りこぼしは facts の事実文で示される（数値を描かない）
        assert "AI を 1 回呼びます" in GR_JS

    def test_propose_button_disabled_with_reason_when_forbidden(self):
        block = _fn(GR_JS, "renderAttackProposeButton")
        assert "state.attackForbidden" in block
        assert "ATTACK_FORBIDDEN_TEXT" in block
        assert "ATTACK_FORBIDDEN_TEXT" in _fn(GR_JS, "renderAttackSection")

    def test_can_edit_from_dto_disables_up_front(self):
        # 申し送り b: DTO の can_edit が false なら、押す前に無効にして理由を出す。
        block = _fn(GR_JS, "loadAttackReadings")
        assert "can_edit === false" in block
        assert "state.attackForbidden = true" in block

    def test_manual_form_posts_stable_keys(self):
        form = _fn(GR_JS, "attackManualHtml")
        for key in ("material.obstacle_kinds", "material.obstacle_claims", "material.steps",
                    "material.concession_claims", "material.facts"):
            assert key in form, key
        # 切り詰めの文はサーバの文（material.facts）を描く。JS に文を持たない（申し送り c）。
        assert "材料が多いため" not in GR_JS
        assert "<details" in form  # 新しいモーダルを作らない
        create = _fn(GR_JS, "createAttackReading")
        for key in ("obstacle_kind", "obstacle_claim_keys", "strategy_key", "step_keys", "concession_claim_keys"):
            assert key in create, key
        assert 'method: "POST"' in create

    def test_highlight_uses_existing_selection_paths(self):
        block = _fn(GR_JS, "highlightAttackReading")
        assert "step_refs" in block and "outerModules()" in block
        assert "selectModule(keys[0])" in block
        assert "state.network.selectNodes(keys)" in block
        assert "enterModuleView()" in block

    def test_cards_open_through_method_card(self):
        assert "wireMethodCardButtons(body)" in _fn(GR_JS, "renderAttackSection")
        assert "data-method-card-key" in _fn(GR_JS, "attackStrategyButtonHtml")
        assert "data-method-card-step" in _fn(GR_JS, "attackMethodButtonHtml")


class TestRenderingAndNoCounts:
    def test_rich_text_through_existing_entry(self):
        assert "richText(c.text)" in _fn(GR_JS, "attackQuotesHtml")
        for src, name in _all_funcs():
            code = _strip_comments(_fn(src, name)).lower()
            assert "katex" not in code, name
        assert "rich(" in _fn(CARD_JS, "renderAttackCompare")

    def test_no_counts_drawn(self):
        for src, name in _all_funcs():
            code = _strip_comments(_fn(src, name))
            assert not re.search(r"esc\([^;]*\.length", code), name
            assert not re.search(r"(el\([^)]*|createTextNode\()[^;]*\.length", code), name
            assert "confidence" not in code, name

    def test_no_vocab_names_in_js(self):
        sys.path.insert(0, str(ROOT / "backend"))
        from core.attack_patterns import schema, vocab

        names = [r["name"] for r in vocab.obstacle_vocab_dto()] + [r["name"] for r in vocab.concession_vocab_dto()]
        names += [vocab.ANY_OBSTACLE_NAME, schema.REVERSE_LOOKUP_LABEL,
                  schema.reading_status_label("candidate"), schema.reading_status_label("confirmed")]
        for src in (GR_JS, CARD_JS, PC_JS):
            for name in names:
                if name:
                    assert name not in src, name

    def test_no_ranking_words(self):
        for src, name in _all_funcs():
            block = _fn(src, name)
            for word in ("おすすめ", "推奨", "難易度", "優れ", "最適", "戦略", "良い攻略"):
                assert word not in block, (word, name)
        consts = GR_JS[GR_JS.index('var ATTACK_SECTION_TITLE'): GR_JS.index('var ATTACK_HIGHLIGHT_DONE_TEXT')]
        for word in ("おすすめ", "推奨", "難易度", "戦略"):
            assert word not in consts, word


class TestMethodCardPhase2:
    def test_card_papers_facts_and_compare_link(self):
        block = _fn(CARD_JS, "renderStrategyCard")
        assert "dto.papers_facts" in block
        assert "paperTitleList(papers)" in block
        assert "!isLearner() && obs.length" in block
        assert "compareButton({ obstacle: obs[c].key }" in block

    def test_table_rows_usage(self):
        assert "attackRowUsage(rs, row, data && data.candidate_label)" in _fn(CARD_JS, "renderAttackTable")
        usage = _fn(CARD_JS, "attackRowUsage")
        assert "row.used_strategies" in usage and "row.papers" in usage
        assert "LABELS.ak_used" in usage

    def test_compare_view(self):
        opener = _fn(CARD_JS, "openAttackCompare")
        assert '"/admin/attack-patterns/compare?" + param' in opener
        assert '"obstacle="' in opener and '"about="' in opener
        view = _fn(CARD_JS, "renderAttackCompare") + _fn(CARD_JS, "renderCompareGroups")
        for key in ("data.groups", "data.candidate_groups", "g.strategy", "g.strategy_facts", "g.papers", "data.facts"):
            assert key in view, key
        assert "openAttackCompare: openAttackCompare" in CARD_JS

    def test_learner_cannot_open_strategy(self):
        block = _fn(CARD_JS, "open")
        assert "isStrategyKey(cardKey)" in block


class TestPaperCompare:
    def test_attacks_section(self):
        render = _fn(PC_JS, "render")
        assert "renderAttacks(data.attacks)" in render
        block = _fn(PC_JS, "renderAttacks")
        assert 'if (!attacks) return ""' in block
        # ks_loop 第 2 周 Y1・Y5: 確定と候補を段で切らない（候補の段 attacks.candidates を持たない）。
        for key in ("attacks.label", "attacks.facts", "attacks.same_strategy", "attacks.same_obstacle",
                    "attacks.a_only", "attacks.b_only", "attacks.group_labels"):
            assert key in block, key
        assert "attacks.candidates" not in block
        entry = _fn(PC_JS, "attackEntryHtml")
        for key in ("entry.status_label", "entry.concession_text"):
            assert key in entry, key
        assert "item.sure_label" in _fn(PC_JS, "sureHtml")

    def test_strategy_opens_card(self):
        assert 'data-pc-action="open-strategy"' in _fn(PC_JS, "attackStrategyHtml")
        assert 'action === "open-strategy"' in _fn(PC_JS, "onBodyClick")


class TestAnchorsAndCacheBust:
    def test_anchors_carried_and_mapped(self):
        sys.path.insert(0, str(ROOT / "backend"))
        from core.help_kb import admin_ui_anchors as mod

        for anchor, src in NEW_ANCHORS.items():
            assert anchor in mod.KNOWN_ADMIN_UI_ANCHOR_IDS, anchor
            assert anchor in src, anchor
            target = mod.ADMIN_UI_ANCHORS[anchor]
            manual = MANUAL_PC if target.startswith("teacher/29-") else MANUAL_GR
            assert "{#" + target.split("#", 1)[1] + "}" in manual, anchor

    def test_cache_bust(self):
        for name in ("admin-graph-review.js", "method-card.js", "admin-paper-compare.js", "styles.css",
                     "method-card.css"):
            m = re.search(re.escape(name) + r"\?v=([^\"]+)\"", HTML)
            assert m and "attack2-20261203" in m.group(1), name


class TestWalkFindings:
    """実機で歩いて見つけた不具合の固定（2026-12-03）。"""

    STYLES = (ROOT / "frontend" / "public" / "css" / "styles.css").read_text(encoding="utf-8")
    CARD_CSS = (ROOT / "frontend" / "public" / "css" / "method-card.css").read_text(encoding="utf-8")

    def test_open_section_leaves_room_for_the_diagram(self):
        # 区画を開いても構成図の枠が潰れない: 区画と要点の帯が縮み、構成図の枠は高さを保つ。
        m = re.search(r"\.graph-review-attack \{([^}]*)\}", self.STYLES)
        assert m and "flex: 0 1 auto" in m.group(1)
        assert re.search(r"\.graph-review-attack\[open\] ~ \.graph-review-network-wrap \{[^}]*min-height: \d+px", self.STYLES)
        assert re.search(r":has\(\.graph-review-attack\[open\]\) \.graph-review-paper-summary \{[^}]*flex-shrink: 1",
                         self.STYLES)

    def test_notice_survives_reload_render(self):
        # 取り直しの途中と後で 2 回描くので、描き直しで事実文を消さない。次の操作の始めに消す。
        render = _fn(GR_JS, "renderAttackSection")
        assert "state.attackNotice = null" not in render
        for name in ("patchAttackReading", "createAttackReading", "proposeAttackReadings"):
            assert "state.attackNotice = null" in _fn(GR_JS, name), name

    def test_compare_links_are_spaced(self):
        m = re.search(r"\.mc-ak-compare-link \{([^}]*)\}", self.CARD_CSS)
        assert m and re.search(r"margin: [^;]*\d+px 0 0;", m.group(1))

    def test_discuss_attack_kind_has_own_size(self):
        m = re.search(r"\.discuss-attack-kind \{([^}]*)\}", self.STYLES)
        assert m and "font-size" in m.group(1)
