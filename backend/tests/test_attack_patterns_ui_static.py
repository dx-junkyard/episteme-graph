"""攻略の型のライブラリ — 画面の静的ガードレール（attack_pattern_library_design.md §5.3 / §10）。

- カードの段 strategy は手法のカードの部品（method-card.js）に足す。新しいカード部品・新しいモーダルを作らない（AK4）。
- 区画の順: 妨げ → どう進むか → 何を払うか → 気づく手がかり → 実現する手法 → 同じ妨げへの別の攻略 →
  払ったものが効いてくる条件 → 現れる論文。
- 手法のカードに「この手法が仕える攻略」と、「失われるもの」の前の手放すものの型の名前。
- 手法の一覧の切り替え「攻略の表で見る」（2 軸の升にしない）。
- JS に妨げの型・手放すものの型の日本語名を持たない（DTO の文字列を描く）。数を描かない（AK7）。
  良し悪し・推奨の語を出さない（AK6）。文と式の混ざる文字列は既存の rich（EGMath）を通す。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CARD_JS = (ROOT / "frontend" / "public" / "js" / "method-card.js").read_text(encoding="utf-8")
CARD_CSS = (ROOT / "frontend" / "public" / "css" / "method-card.css").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
MANUAL = (ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md").read_text(encoding="utf-8")

NEW_ANCHORS = ("method-card.strategy-open", "method-card.attack-table")
FUNCS = ("isStrategyKey", "concessionChip", "loseBox", "strategyButton", "methodButton", "refList", "servesHtml",
         "textSec", "renderStrategyCard", "viewToggle", "attackRowStrategies", "renderAttackTable", "openAttackTable")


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


def _vocab():
    sys.path.insert(0, str(ROOT / "backend"))
    from core.attack_patterns import vocab

    return vocab


class TestEs5:
    def test_functions_are_es5(self):
        for name in FUNCS:
            code = _strip_comments(_fn(CARD_JS, name))
            assert "=>" not in code, name
            assert "`" not in code, name
            assert not re.search(r"\b(let|const)\s", code), name


class TestStrategyStage:
    def test_open_routes_strategy_keys_to_attack_patterns_api(self):
        assert '"/admin/attack-patterns/" + encodeURIComponent(cardKey)' in _fn(CARD_JS, "cardPath")
        block = _fn(CARD_JS, "open")
        assert "renderStrategyCard(body, dto)" in block
        assert "dto.available === false" in block

    def test_no_new_modal_or_component(self):
        assert CARD_JS.count('data-ui-anchor", "method-card.modal"') == 1
        assert CARD_JS.count("function ensureModal(") == 1
        assert "window.MethodCard = {" in CARD_JS
        assert "window.AttackCard" not in CARD_JS
        assert not (ROOT / "frontend" / "public" / "js" / "attack-card.js").exists()
        assert "attack-pattern" not in HTML.replace("attack-20261202", "")

    def test_section_order(self):
        block = _fn(CARD_JS, "renderStrategyCard")
        order = ("LABELS.ak_obstacles", "LABELS.ak_move", "LABELS.ak_pays", "LABELS.ak_tell", "LABELS.ak_methods",
                 "LABELS.ak_alternatives", "LABELS.ak_fails_when", "LABELS.ak_papers")
        positions = [block.index(k) for k in order]
        assert positions == sorted(positions)

    def test_fields_come_from_dto(self):
        block = _fn(CARD_JS, "renderStrategyCard")
        for key in ("dto.obstacles", ".tell", "dto.move_line", "dto.concession_name", "concessionChip(head2, dto)",
                    "dto.pays_line", "dto.tell_line", "dto.methods", "dto.methods_facts", "dto.alternatives",
                    "dto.alternatives_facts", "dto.fails_when", "dto.papers", "dto.papers_hidden",
                    "dto.status_label", "dto.facts"):
            assert key in block, key
        assert "ref.inherited" in _fn(CARD_JS, "methodButton")
        assert "LABELS.ak_inherited" in _fn(CARD_JS, "methodButton")

    def test_papers_hidden_when_empty(self):
        block = _fn(CARD_JS, "renderStrategyCard")
        assert "if (papers.length || dto.papers_hidden || paperFacts.length || candPapers.length)" in block

    def test_rich_text_goes_through_existing_entry(self):
        for name in ("renderStrategyCard", "textSec", "loseBox", "renderAttackTable"):
            code = _strip_comments(_fn(CARD_JS, name))
            assert "katex" not in code.lower(), name
            assert "innerHTML = " not in code.replace('body.innerHTML = ""', ""), name
        assert "rich(" in _fn(CARD_JS, "textSec")
        assert "rich(p, dto.loses)" in _fn(CARD_JS, "loseBox")


class TestMethodCardAdditions:
    def test_serves_and_concession(self):
        render = _fn(CARD_JS, "renderCard")
        assert "servesHtml(card, dto.serves_strategies)" in render
        assert "loseBox(dto)" in render
        lose = _fn(CARD_JS, "loseBox")
        assert lose.index("dto.concession_name") < lose.index("rich(p, dto.loses)")

    def test_serves_hidden_when_empty(self):
        block = _fn(CARD_JS, "servesHtml")
        assert "if (refList(" in block
        assert "root.appendChild(s)" in block


class TestAttackTable:
    def test_toggle_in_catalog(self):
        assert "viewToggle(LABELS.attack_table_toggle, openAttackTable)" in _fn(CARD_JS, "renderCatalog")
        assert '"攻略の表で見る"' in CARD_JS
        assert "openAttackTable: openAttackTable" in CARD_JS

    def test_reads_table_api(self):
        assert 'fetchJson("/admin/attack-patterns")' in _fn(CARD_JS, "openAttackTable")

    def test_rows_and_any_obstacle(self):
        block = _fn(CARD_JS, "renderAttackTable")
        for key in ("data.rows", "row.obstacle_name", "row.obstacle_tell", "row.strategies", "row.facts",
                    "data.any_obstacle", "anyRow.name", "anyRow.strategies"):
            assert key in block, key
        # 2 軸の升（表の要素）にしない。
        assert "<table" not in block and '"table"' not in block and '"td"' not in block

    def test_concession_names_beside_buttons(self):
        assert "strategyButton(r, true)" in _fn(CARD_JS, "attackRowStrategies")
        assert "concessionChip(wrap, ref)" in _fn(CARD_JS, "strategyButton")
        # ks_loop 第 2 周 Y2（§19.8）: 手放すものはサーバの 1 句（concession_text）を 1 つのチップで描く。
        chip = _fn(CARD_JS, "concessionChip")
        assert "ref.concession_text" in chip and "ref.concession_name" in chip


class TestNoVocabNoCountsNoRanking:
    def test_no_vocab_names_in_js(self):
        vocab = _vocab()
        names = [r["name"] for r in vocab.obstacle_vocab_dto()] + [r["name"] for r in vocab.concession_vocab_dto()]
        for name in names:
            if name:
                assert name not in CARD_JS, name
        assert vocab.ANY_OBSTACLE_NAME not in CARD_JS

    def test_no_counts_drawn(self):
        for name in FUNCS:
            code = _strip_comments(_fn(CARD_JS, name))
            assert not re.search(r"(el\([^)]*|createTextNode\()[^;]*\.length", code), name

    def test_no_ranking_words(self):
        for word in ("おすすめ", "推奨", "難易度", "優れ", "最適", "戦略", "手続き"):
            for name in FUNCS:
                assert word not in _fn(CARD_JS, name), (word, name)
        labels = CARD_JS[CARD_JS.index("var LABELS = {"): CARD_JS.index("var STRATEGY_PREFIX")]
        for word in ("おすすめ", "推奨", "難易度", "戦略"):
            assert word not in labels, word

    def test_no_brace_in_regex_literals(self):
        for name in FUNCS:
            code = _strip_comments(_fn(CARD_JS, name))
            assert "RegExp" not in code
            assert not re.search(r"/[^/\n]*\{[^/\n]*/[gimsuy]*[.;,)]", code), name


class TestCssAndAnchors:
    def test_css_does_not_use_shared_dot(self):
        ak = CARD_CSS[CARD_CSS.index("/* 攻略の型"):]
        assert ".dot" not in ak.split("*/", 1)[1]
        for name in FUNCS:
            assert '"dot"' not in _fn(CARD_JS, name), name

    def test_anchors_carried_and_mapped(self):
        sys.path.insert(0, str(ROOT / "backend"))
        from core.help_kb import admin_ui_anchors as mod

        for anchor in NEW_ANCHORS:
            assert anchor in mod.KNOWN_ADMIN_UI_ANCHOR_IDS
            assert '"' + anchor + '"' in CARD_JS
            target = mod.ADMIN_UI_ANCHORS[anchor]
            assert target.startswith("teacher/26-admin-graph-review.md#")
            assert "{#" + target.split("#", 1)[1] + "}" in MANUAL

    def test_cache_bust(self):
        assert "method-card.js?v=method-kinds-20261130-named-20261201-1-attack-20261202-1" in HTML
        assert "method-card.css?v=method-names-20261202-1-attack-20261202-1" in HTML
