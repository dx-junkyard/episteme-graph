"""作業台（Workbench）画面の静的ガードレール。

設計正本: docs/features/workbench_design.md §8（画面）/ WB4（対立する枠を写さない）/ WB6（数は本人に見せる）/
§11.2（画面の実装記録）。実ブラウザ・実 API には依存しない（Path 読み + assert + re）。

固定すること:
1. workbench.html が 3 つの面（枠・部品・論文）と、それを切り替えるタブを持つ。
2. workbench.js は innerHTML / outerHTML / insertAdjacentHTML / document.write を使わない
   （論文の題・AI の文・本人の文を HTML として解釈させない）。
3. ポーリングしない（setInterval / setTimeout の再取得ループが無い）。
4. 対立する枠（origin === "ai_rival"）は読み取り専用で、本人の枠へ写す操作が無い。
5. サーバのラベル（kind_label / source_label / nearness_label / layer_label / status_label）を素通しし、
   JS に同じ語の訳語表（「かなり近い」「ベクトルによる自動」等）を持たない。
6. 作業台 API の全経路（§5）と、未実装時（404 / 405）の縮退がある。
7. 入口 2 つ（学習画面のトップバー・管理画面のヘッダー）とアンカー表・マニュアル節の 3 点セット。
8. 外部 AI に渡る操作のそばに可視性の事実文（DisclosureNote.mount(..., "workbench")）。
9. 作業台のページ内には data-ui-anchor を付けない（網羅テストの対象外のページなので）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS, KNOWN_ADMIN_UI_ANCHOR_IDS  # noqa: E402
from core.help_kb.ui_anchors import KNOWN_UI_ANCHOR_IDS, UI_ANCHORS  # noqa: E402

PUBLIC = ROOT / "frontend" / "public"
WB_HTML = PUBLIC / "workbench.html"
WB_JS = PUBLIC / "js" / "workbench.js"
WB_CSS = PUBLIC / "css" / "workbench.css"
INDEX_HTML = PUBLIC / "index.html"
ADMIN_HTML = PUBLIC / "admin.html"
STUDENT_MANUAL = ROOT / "docs" / "manual" / "student" / "02-student.md"
TEACHER_COMMON = ROOT / "docs" / "manual" / "teacher" / "10-admin-common.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _js_code() -> str:
    """コメントを除いた JS（コメント中の語でテストが通ったり落ちたりしないように）。"""
    src = _read(WB_JS)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


class TestFiles:
    def test_files_exist(self):
        for path in (WB_HTML, WB_JS, WB_CSS):
            assert path.exists(), path

    def test_html_loads_js_and_css_with_version(self):
        html = _read(WB_HTML)
        assert re.search(r'<script src="/js/workbench\.js\?v=[^"]+"', html)
        assert re.search(r'href="/css/workbench\.css\?v=[^"]+"', html)
        assert "/js/disclosure-note.js" in html

    def test_html_does_not_use_learn_page_layout(self):
        # 作業台はページスクロールが正。学習画面の 1 画面レイアウトを持ち込まない。
        assert 'class="learn-page"' not in _read(WB_HTML)


class TestThreeFaces:
    def test_three_tabs_and_faces(self):
        html = _read(WB_HTML)
        for face in ("frames", "parts", "papers"):
            assert f'data-wb-tab="{face}"' in html
            assert f'data-wb-face="{face}"' in html
        for label in (">枠<", ">部品<", ">論文<"):
            assert label in html

    def test_create_forms(self):
        html = _read(WB_HTML)
        assert 'id="wb-frame-create"' in html
        assert 'name="question"' in html
        assert 'value="all_visible"' in html and 'value="selected"' in html
        assert 'id="wb-part-create"' in html
        for layer in ("term", "equation", "procedure", "assumption", "verification"):
            assert f'value="{layer}"' in html
        for field in ("inputs", "assumptions", "outputs", "not_applicable"):
            assert f'name="{field}"' in html
        assert 'id="wb-paper-upload"' in html and 'type="file"' in html

    def test_empty_states_and_first_step(self):
        code = _js_code()
        assert "問いを 1 つ書いて枠を作る" in code
        assert "まだ部品がありません" in code
        assert "読める論文はまだありません" in code


class TestSafeText:
    def test_no_html_injection_sinks(self):
        code = _js_code()
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert sink not in code, sink

    def test_text_goes_through_textcontent(self):
        code = _js_code()
        assert "node.textContent = String(value)" in code
        assert "createTextNode" in code
        assert "replaceChildren" in code


class TestNoPolling:
    def test_no_timers(self):
        code = _js_code()
        assert "setInterval" not in code
        assert "setTimeout" not in code

    def test_manual_refresh_buttons(self):
        html = _read(WB_HTML)
        for rid in ("wb-frames-refresh", "wb-parts-refresh", "wb-papers-refresh"):
            assert f'id="{rid}"' in html


class TestRivalIsReadOnly:
    def test_read_only_branch(self):
        code = _js_code()
        assert 'const ORIGIN_AI_RIVAL = "ai_rival"' in code
        assert "frame.origin === ORIGIN_AI_RIVAL" in code
        assert "読み取り専用" in code
        assert "あなたの枠へ写す操作はありません" in code

    def test_no_copy_operation(self):
        code = _js_code()
        assert "コピー" not in code and "複製" not in code
        for m in re.finditer(r'"([^"]*写す[^"]*)"', code):
            # 「写す操作はありません」の説明文だけを許す（写すボタンは作らない — WB4）。
            assert "写す操作はありません" in m.group(1), m.group(1)
        # 対立する枠の描画にノード・置き方を書き込む API 呼び出しが無い。
        rival = _read(WB_JS).split("function renderRivalArea", 1)[1].split("\n  // ----", 1)[0]
        assert "api(" not in rival
        assert "method:" not in rival

    def test_rival_frame_hides_editing(self):
        code = _js_code()
        # 読み取り専用のときはノードの追加・置き方の操作・計算を出さない。
        assert "if (!readOnly) out.push(renderNodeCreateForm(detail));" in code
        assert "if (readOnly) return null;" in code
        assert "if (!readOnly) {" in code


class TestServerLabelsPassThrough:
    def test_uses_server_labels(self):
        code = _js_code()
        for key in ("kind_label", "source_label", "nearness_label", "layer_label", "status_label"):
            assert key in code, key

    def test_no_mirrored_label_tables(self):
        code = _js_code()
        for word in ("かなり近い", "近い可能性", "ベクトルによる自動", "あなたが置いた", '"未対応"', '"見送った"'):
            assert word not in code, word

    def test_disclosure_note_mounted(self):
        code = _js_code()
        assert 'const DISCLOSURE_KIND = "workbench"' in code
        assert "DisclosureNote.mount(disclosure, DISCLOSURE_KIND)" in code


class TestApiContract:
    def test_all_routes_called(self):
        code = _js_code()
        assert 'const BASE = "/api/me/workbench"' in code
        for fragment in (
            '"/frames"',
            '"/fit"',
            '"/nodes"',
            '"/placements/"',
            '"/compare?other="',
            '"/challenges"',
            '"/rival"',
            '"/challenges/"',
            '"/parts"',
            '"/instances"',
            '"/share"',
            '"/papers"',
            '"/papers/upload"',
        ):
            assert fragment in code, fragment
        for action in ('"place"', '"confirm"', '"overflow"', '"reject"', '"release"'):
            assert action in code, action

    def test_missing_ai_routes_degrade(self):
        code = _js_code()
        assert "function isMissingRoute" in code
        assert "result.status === 405" in code
        assert 'detail === "Not Found"' in code
        assert "まだ使えません" in code

    def test_stale_and_unavailable_shown(self):
        code = _js_code()
        assert "detail.fit_is_stale && detail.stale_fact" in code
        assert "available === false" in code
        assert "factList(" in code

    def test_challenge_response_requires_note(self):
        code = _js_code()
        assert "response_note: text" in code
        assert "退ける理由を書いてください" in code

    def test_share_is_confirmed(self):
        code = _js_code()
        assert "共通ライブラリの候補に出します" in code
        assert "window.confirm(" in code

    def test_login_redirect_uses_shared_token(self):
        code = _js_code()
        assert 'const TOKEN_KEY = "eg_token"' in code
        assert 'window.location.href = "/"' in code

    def test_upload_does_not_show_remaining_quota(self):
        code = _js_code()
        assert not re.search(r"残り(の|回|\s*\d)", code)


class TestNoAnchorsInsideWorkbench:
    def test_no_data_ui_anchor(self):
        assert "data-ui-anchor" not in re.sub(r"<!--.*?-->", "", _read(WB_HTML), flags=re.S)
        assert "data-ui-anchor" not in _js_code()


class TestEntrances:
    def test_learning_topbar_link(self):
        html = _read(INDEX_HTML)
        m = re.search(r"<a [^>]*id=\"workbench-link\"[^>]*>", html)
        assert m, "学習画面のトップバーに作業台の入口が無い"
        tag = m.group(0)
        assert 'href="/workbench.html"' in tag
        assert 'data-ui-anchor="topbar.workbench"' in tag
        assert 'class="topbar-btn"' in tag
        topbar = html.split('<div class="topbar-r">', 1)[1].split("</div>", 1)[0]
        assert 'id="workbench-link"' in topbar

    def test_admin_header_link(self):
        html = _read(ADMIN_HTML)
        m = re.search(r"<a [^>]*id=\"admin-workbench-link\"[^>]*>", html)
        assert m, "管理画面のヘッダーに作業台の入口が無い"
        tag = m.group(0)
        assert 'href="/workbench.html"' in tag
        assert 'data-ui-anchor="header.workbench"' in tag

    def test_back_links(self):
        html = _read(WB_HTML)
        assert 'id="wb-back-learning"' in html and 'href="/"' in html
        assert 'id="wb-back-admin"' in html and 'href="/admin.html"' in html
        code = _js_code()
        assert 'state.role === "TEACHER" || state.role === "SYSTEM_ADMIN"' in code


class TestAnchorSets:
    def test_learning_anchor(self):
        assert "topbar.workbench" in KNOWN_UI_ANCHOR_IDS
        assert UI_ANCHORS["topbar.workbench"] == "student/02-student.md#workbench"
        assert "{#workbench}" in _read(STUDENT_MANUAL)

    def test_admin_anchor(self):
        assert "header.workbench" in KNOWN_ADMIN_UI_ANCHOR_IDS
        assert ADMIN_UI_ANCHORS["header.workbench"] == "teacher/10-admin-common.md#workbench"
        assert "{#workbench}" in _read(TEACHER_COMMON)

    def test_student_manual_section_order(self):
        text = _read(STUDENT_MANUAL)
        section = text.split("{#workbench}", 1)[1]
        steps = [f"**{s}**" for s in ("枠を作る", "ノードを足す", "当てはまりを計算する", "はみ出しを見る", "直す", "差を見る")]
        positions = [section.find(s) for s in steps]
        assert all(p >= 0 for p in positions), positions
        assert positions == sorted(positions)
        for anchor in ("workbench-ai", "workbench-parts", "workbench-papers"):
            assert "{#" + anchor + "}" in section
        assert "(#workbench)" in text  # 目次
