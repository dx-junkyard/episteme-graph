"""論文の海・コース外の論文議論の描画と地図（IK-1255 / IK-1256 / IK-1258）。静的検査。

- IK-1255: 議論の応答・開幕・着地は学習チャットと同じ 1 つのレンダラ（app.js の
  ``window.LearnRender``）を通す。画面ごとに数式・強調の描き方を書き写さない。
- IK-1256: 地図のラベルを重ねない（領域の中を格子に組み直す）・開いた直後に一文・
  取得の失敗と空を分ける。
- IK-1258: 「この先を知りたい」がどこに出るか・押した後に何が起きるかをサーバの文で言う。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "frontend" / "public" / "js"
APP = JS / "app.js"
DISCUSS = JS / "discuss.js"
SEA = JS / "corpus-sea.js"
INDEX = ROOT / "frontend" / "public" / "index.html"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _block(src: str, signature: str) -> str:
    start = src.index(signature)
    depth = 0
    for i in range(src.index("{", start), len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
    raise AssertionError(signature)


class TestOneRenderer:
    def test_app_exposes_the_learning_renderer(self):
        src = _read(APP)
        assert "window.LearnRender = {" in src
        expose = _block(src, "window.LearnRender = {")
        for name in ("renderAiContent", "renderInline:", "typeset:"):
            assert name in expose

    def test_chat_renderer_uses_the_shared_math_helpers(self):
        src = _read(APP)
        body = _block(src, "function renderAiContent(text, msg) {")
        assert "preserveLatexBlocks(text)" in body
        assert "restoreLatexBlocks(html, latexBlocks)" in body
        # 置換の正本は 1 箇所（renderAiContent に正規表現を書き戻さない）。
        assert "LATEX_BLOCK_" not in body
        inline = _block(src, "function renderInlineRich(text) {")
        assert "preserveLatexBlocks" in inline and "restoreLatexBlocks" in inline

    def test_document_surface_does_not_get_course_branch_chips(self):
        body = _block(_read(APP), "function renderAiContent(text, msg) {")
        assert 'msg.surface === "document"' in body

    def test_corpus_sea_answers_go_through_the_renderer(self):
        src = _read(SEA)
        answer = _block(src, "function answerHtml(msg) {")
        assert "R.renderAiContent(" in answer
        assert 'surface: "document"' in answer
        chat = _block(src, "function renderChat() {")
        assert "answerHtml(msg)" in chat
        # アシスタント応答を素通しの bodyHtml で描かない（生 LaTeX が残った原因）。
        assert '">" + bodyHtml(msg.content);' not in chat

    def test_opening_and_landing_are_typeset(self):
        src = _read(DISCUSS)
        assert "window.LearnRender.typeset(containerEl)" in _block(src, "function typesetOpening(containerEl) {")
        render = _block(src, "async function renderOpening(containerEl, courseId) {")
        assert render.count("typesetOpening(containerEl);") == 2
        assert "typesetOpening(contentEl);" in src

    def test_document_discussion_passes_equation_anchor(self):
        src = _read(DISCUSS)
        assert "ctx.onAsk(text, docExtra)" in src
        assert 'anchorExtra.element_type === "formula"' in src
        sea = _read(SEA)
        assert "function sendDiscussMessage(text, anchor) {" in sea


class TestSeaMap:
    def test_map_is_relaid_without_overlapping_labels(self):
        src = _read(SEA)
        body = _block(src, "function renderMap() {")
        assert "layoutLevel(lvl, density)" in body
        assert "<tspan" in body  # 折り返したラベル
        assert "<title>" in body  # 円のホバー名
        assert "function wrapLabel(text, maxW) {" in src
        layout = _block(src, "function layoutLevel(lvl, density) {")
        assert "MAX_LABEL_LINES" in layout and "bandGrowth" in layout

    def test_opening_hint_and_failure_are_not_the_empty_state(self):
        src = _read(SEA)
        assert "DOMAIN_HINT_TEXT" in _block(src, "async function loadDomains() {")
        assert "DOMAINS_FAILED_TEXT" in _block(src, "async function loadDomains() {")
        papers = _block(src, "function renderPapers() {")
        assert papers.index("state.loadFailed.documents") < papers.index("この分野で閲覧できる論文はまだありません")
        sel = _block(src, "async function selectDomain(domainKey) {")
        assert 'documentsResult.status !== "ok"' in sel

    def test_frontier_facts_come_from_the_server(self):
        src = _read(SEA)
        edges = _block(src, "function renderEdges() {")
        assert "esc(l.frontier_note)" in edges
        toggle = _block(src, "async function toggleFrontierInterest(ring, regionId, btn) {")
        assert "state.interestFact[key] = data.fact" in toggle
        # クライアントで記録後の文言を組み立てない（CR4: 正本は corpus_view）。
        assert "教員に届きます" not in src


class TestCacheBusters:
    def test_learning_page_versions_bumped(self):
        html = _read(INDEX)
        for name in ("app.js", "discuss.js", "corpus-sea.js"):
            assert re.search(r"/js/%s\?v=[^\"]*learn1255" % re.escape(name), html), name
        assert re.search(r"/css/styles\.css\?v=[^\"]*learn1255", html)
