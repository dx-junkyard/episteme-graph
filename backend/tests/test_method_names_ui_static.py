"""名前のある手法 — 画面の静的ガードレール（method_cards_design.md §22.6）。

- 手順の行: 結び付けの表示（DTO の method_link の文字列）・候補の [確定] [見送り]（見送りは理由必須）・
  「名前のある手法を結ぶ」「名前の原案を作る」とアンカー。
- 送信先: 判断は既存の同一性リンクの API、手で結ぶ・原案は /method-names。
- カード: 名前のある手法の段（親のリンク・別名・この手法が現れる論文。件数なし）。一望「手法の一覧」。
- JS に族・型の日本語名を書かない。件数を描かない。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
GRAPH_JS = (JS_DIR / "admin-graph-review.js").read_text(encoding="utf-8")
CARD_JS = (JS_DIR / "method-card.js").read_text(encoding="utf-8")
CARD_CSS = (ROOT / "frontend" / "public" / "css" / "method-card.css").read_text(encoding="utf-8")
STYLES = (ROOT / "frontend" / "public" / "css" / "styles.css").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
INDEX = (ROOT / "frontend" / "public" / "index.html").read_text(encoding="utf-8")
MANUAL = (ROOT / "docs" / "manual" / "teacher" / "26-admin-graph-review.md").read_text(encoding="utf-8")

NEW_ANCHORS = (
    "graph-review.method-name-pick",
    "graph-review.method-name-draft",
    "graph-review.method-name-decide",
    "graph-review.method-catalog",
)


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


GRAPH_FUNCS = ("methodNameLinkHtml", "nameStatus", "submitMethodName", "decideMethodName", "pickMethodName",
               "draftMethodName", "methodNameSelect", "wireMethodNameControls", "renderMethodCatalogButton",
               "openMethodCatalog")
CARD_FUNCS = ("parentLinkHtml", "aliasesHtml", "appearsInHtml", "backToCatalogHtml", "showModal", "catalogButton",
              "catalogNamedList", "renderCatalog", "openCatalog")


class TestEs5:
    def test_functions_are_es5(self):
        for src, names in ((GRAPH_JS, GRAPH_FUNCS), (CARD_JS, CARD_FUNCS)):
            for name in names:
                code = _strip_comments(_fn(src, name))
                assert "=>" not in code, name
                assert "`" not in code, name
                assert not re.search(r"\b(let|const)\s", code), name


class TestStepRow:
    def test_wired_into_members_and_detail(self):
        assert "methodNameLinkHtml(member, validStep)" in _fn(GRAPH_JS, "moduleMembersHtml")
        assert "wireMethodNameControls(container)" in _fn(GRAPH_JS, "renderModuleDetail")

    def test_link_line_from_dto(self):
        block = _fn(GRAPH_JS, "methodNameLinkHtml")
        for key in ("member.method_link", "link.name", "link.status_label", "link.origin_label", "link.quote"):
            assert key in block, key

    def test_decide_buttons_only_for_candidate(self):
        block = _fn(GRAPH_JS, "methodNameLinkHtml")
        assert 'data-graph-review-name-decide="confirm"' in block
        assert 'data-graph-review-name-decide="reject"' in block
        assert 'data-ui-anchor="graph-review.method-name-decide"' in block
        at = block.index('data-graph-review-name-decide="confirm"')
        assert '=== "candidate"' in block[:at]

    def test_pick_and_draft_when_no_link(self):
        block = _fn(GRAPH_JS, "methodNameLinkHtml")
        assert 'data-ui-anchor="graph-review.method-name-pick"' in block
        assert 'data-ui-anchor="graph-review.method-name-draft"' in block
        assert "data-graph-review-name-pick" in block and "data-graph-review-name-draft" in block
        assert "data-graph-review-name-family" in block

    def test_reject_requires_reason(self):
        block = _fn(GRAPH_JS, "decideMethodName")
        assert "window.prompt" in block
        assert "if (!reason)" in block
        assert "payload.reason = reason" in block
        # 理由が空なら送らない（apiFetch より前に return）。
        assert block.index("if (!reason)") < block.index("deps.apiFetch")

    def test_decide_uses_identity_link_api(self):
        block = _fn(GRAPH_JS, "decideMethodName")
        assert '"/admin/deliberation/identity-links/"' in block
        assert 'method: "POST"' in block
        assert 'action !== "confirm" && action !== "reject"' in block

    def test_pick_posts_method_names(self):
        block = _fn(GRAPH_JS, "pickMethodName")
        assert '"/method-names"' in block and 'method: "POST"' in block
        assert "step: stepRef" in block and "card_key: cardKey" in block

    def test_draft_confirms_and_posts(self):
        block = _fn(GRAPH_JS, "draftMethodName")
        assert "window.confirm(METHOD_NAME_DRAFT_CONFIRM)" in block
        assert '"/method-names/draft"' in block
        assert "body.facts" in block
        assert "AI を 1 回呼びます" in GRAPH_JS

    def test_reload_and_detail_errors(self):
        block = _fn(GRAPH_JS, "submitMethodName")
        assert "reloadTheoryModulesKeepingView()" in block
        assert "errorDetailText(res" in block
        assert "state.methodNameNotice" in block

    def test_select_groups_by_kind(self):
        block = _fn(GRAPH_JS, "methodNameSelect")
        assert "textContent" in block and "innerHTML" not in block
        assert "famRow.kinds" in block and "kind.named" in block and "famRow.named" in block
        assert "kind.mark" in block and "item.status_label" in block

    def test_no_count_drawn(self):
        for name in ("methodNameLinkHtml", "draftMethodName", "methodNameSelect"):
            block = _fn(GRAPH_JS, name)
            for forbidden in ("coverage", ".length +", "confidence"):
                assert forbidden not in block, (name, forbidden)


class TestCatalogEntry:
    def test_toolbar_button(self):
        assert 'id="graph-review-method-catalog"' in GRAPH_JS
        assert 'data-ui-anchor="graph-review.method-catalog"' in GRAPH_JS
        assert 'addEventListener("click", openMethodCatalog)' in GRAPH_JS
        block = _fn(GRAPH_JS, "renderMethodCatalogButton")
        assert "state.moduleView" in block and "moduleMapAvailable()" in block
        assert "renderMethodCatalogButton()" in _fn(GRAPH_JS, "renderMethodKindsButton")
        assert "window.MethodCard.openCatalog()" in _fn(GRAPH_JS, "openMethodCatalog")


class TestCard:
    def test_public_api(self):
        assert "openCatalog: openCatalog" in CARD_JS

    def test_named_sections(self):
        render = _fn(CARD_JS, "renderCard")
        assert '=== "named"' in render
        assert "parentLinkHtml(title, dto)" in render
        assert "aliasesHtml(title, dto.aliases)" in render
        assert "appearsInHtml(card, dto.appears_in)" in render
        assert "dto.parent_ref" in _fn(CARD_JS, "parentLinkHtml")

    def test_appears_in_titles_only(self):
        block = _fn(CARD_JS, "appearsInHtml")
        assert "info.documents" in block and ".title" in block
        assert "info.hidden" in block and "info.facts" in block
        assert "LABELS.appears_hidden" in block
        assert "閲覧できない教材にも現れます。" in CARD_JS
        # 件数を文字にしない（length は分岐と繰り返しにだけ使う）。
        assert ".length +" not in block and "+ docs.length" not in block and "件" not in block

    def test_siblings_for_named(self):
        assert 'str(dto.level) === "named" ? 1 : 2' in _fn(CARD_JS, "siblingsHtml")

    def test_catalog_nested(self):
        block = _fn(CARD_JS, "renderCatalog")
        for key in ("data.groups", "group.families", "fam.card_ref", "fam.kinds", "kinds[k].named", "fam.named"):
            assert key in block, key
        assert '"/admin/method-cards"' in _fn(CARD_JS, "openCatalog")
        btn = _fn(CARD_JS, "catalogButton")
        assert "ref.available === false" in btn and "b.disabled = true" in btn
        assert "data-mc-catalog-key" in btn
        assert "fromCatalog: true" in btn

    def test_css(self):
        for cls in (".mc-catalog", ".mc-cat-btn", ".mc-parent-link", ".mc-appears-list", ".mc-back-catalog"):
            assert cls in CARD_CSS, cls
        assert ".graph-review-name-link" in STYLES and ".graph-review-name-status" in STYLES


class TestNoLabelTables:
    def test_no_family_or_kind_names_in_js(self):
        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from core.method_cards import vocab
        from core.theory_modules.schema import ICON_FAMILIES, icon_family_label

        family_labels = {icon_family_label(fam) for fam, _ in ICON_FAMILIES if icon_family_label(fam)}
        kind_labels = {row[2] for row in vocab.METHOD_KINDS}
        new_graph_code = "\n".join(_fn(GRAPH_JS, name) for name in GRAPH_FUNCS)
        for src_name, src in (("admin-graph-review.js（追加した関数）", new_graph_code), ("method-card.js", CARD_JS)):
            for label in family_labels | kind_labels:
                assert f'"{label}"' not in src, (src_name, label)
        # 状態・出所の文言もサーバのラベルを素通し（JS に書かない）。
        for src in (GRAPH_JS, CARD_JS):
            assert "AI の原案（未確認）" not in src
            assert "同梱予定の原案" not in src


class TestAnchorsAndManual:
    def test_anchors_registered(self):
        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from core.help_kb import admin_ui_anchors as mod

        for anchor in NEW_ANCHORS:
            assert anchor in mod.KNOWN_ADMIN_UI_ANCHOR_IDS, anchor
            target = mod.ADMIN_UI_ANCHORS[anchor].split("#", 1)[1]
            assert "{#" + target + "}" in MANUAL, target
            assert 'data-ui-anchor="' + anchor + '"' in GRAPH_JS or anchor in CARD_JS, anchor

    def test_manual_explains_disabled_states(self):
        for start, end in (("{#method-name-pick}", "{#method-name-draft}"),
                           ("{#method-name-draft}", "{#method-name-decide}"),
                           ("{#method-name-decide}", "{#method-catalog}")):
            section = MANUAL[MANUAL.index(start):MANUAL.index(end)]
            assert "ボタンが使えない" in section or "一覧が出ない" in section, start

    def test_cache_busted(self):
        assert "admin-graph-review.js?v=theory-modules-architecture-20261130-method-kinds-named-20261202-2" in HTML
        assert "method-card.js?v=method-kinds-20261130-named-20261201-1" in HTML
        assert "method-card.css?v=method-names-20261202-1" in HTML
        assert "styles.css?v=method-names-20261202-1" in HTML
        assert "element-vocab.js?v=method-names-20261201-1" in HTML
        assert "element-vocab.js?v=method-names-20261201-1" in INDEX


class TestQuoteRendering:
    """実機の確認（2026-12-02）で見つけた表示の不具合の再発防止。"""

    def test_equation_quote_is_drawn_as_math(self):
        # 根拠の引用が式そのもの（\begin で始まる）のとき、生の TeX のまま出さない。
        block = _fn(GRAPH_JS, "methodNameLinkHtml")
        assert 'quote.indexOf("\\\\begin") === 0' in block
        assert 'quote = "$" + quote + "$"' in block

    def test_mark_pill_overrides_global_dot_width(self):
        # 管理画面の共通の .dot（幅 7px 固定）が印のピルに効くと、2 文字の印が名前に重なる。
        css = (ROOT / "frontend/public/css/method-card.css").read_text(encoding="utf-8")
        for selector in (".mc-sib .dot {", ".mc-parent .dot, .mc-cat-btn .dot {"):
            rule = css[css.index(selector):]
            rule = rule[: rule.index("}")]
            assert "width: auto" in rule, selector
