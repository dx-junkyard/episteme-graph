"""論文の図解（PV層）— 教員の確認画面・説明レビューキュー・3 点セットの静的ガードレール。

設計: ``docs/features/paper_visual_explainer_design.md``（§7.3〜7.4・§8・§9・§10.1・§11、PV1/PV5/PV7/PV9）。

固定すること:

1. ``admin-visual-explainer.js`` は ES5（``const`` / ``let`` / アロー関数 / テンプレートリテラルが無い）。
2. 呼び出す API のパスが設計どおり（GET・propose・PATCH・音声の POST/GET・既存の approve/dismiss）。
3. 生成の前の confirm に事実文が在る。
4. DTO の事実文（前の解析結果・数え上げ・照合なし・音声なし・復元由来）を JS に焼き込まない。
5. ``innerHTML`` を使わない（DTO の文字列は textContent。図の中身はレンダラに任せる）。
6. ポーリング（``setInterval``）が無い。
7. 承認 API は「承認」ボタンのクリックハンドラからだけ呼ぶ（AI の応答から承認する経路が無い — PV1）。
8. 図の型の日本語が ``core/label_vocab.py::PLATE_TYPE_LABELS`` の逐語ミラー（JS 2 箇所）。
9. ``deliberation.js`` が ``visual_plate`` を独立のグループ「この論文の図解」にし、議論のきっかけに混ぜない。
10. ``admin.html`` の読み込み順（paper-plates.js → admin-visual-explainer.js → admin.js）と CSS。
11. capability ``materials.visual_explainer`` とマニュアル 28 の節。
"""

from __future__ import annotations

import re
from pathlib import Path

from core import label_vocab
from core.admin_assistant import capabilities as caps
from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS, KNOWN_ADMIN_UI_ANCHOR_IDS
from core.visual_explainer import projection
from core.visual_explainer import schema as pv_schema

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
VE_JS = JS_DIR / "admin-visual-explainer.js"
DELIBERATION_JS = JS_DIR / "deliberation.js"
ADMIN_JS = JS_DIR / "admin.js"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"
MANUAL = ROOT / "docs" / "manual" / "teacher" / "28-admin-visual-explainer.md"
OPS_DOC = ROOT / "docs" / "admin_operations" / "materials.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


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


def _js_table(src: str, var_name: str) -> dict:
    m = re.search(var_name + r"\s*=\s*\{(.*?)\};", src, flags=re.S)
    assert m, var_name
    return dict(re.findall(r'"([a-z_]+)"\s*:\s*"([^"]*)"', m.group(1)))


class TestEs5AndSafety:
    def test_es5_only(self):
        code = _strip_comments(_read(VE_JS))
        assert not re.search(r"\b(const|let)\s", code)
        assert "=>" not in code
        assert "`" not in code
        assert "async " not in code and "await " not in code

    def test_no_inner_html(self):
        assert "innerHTML" not in _strip_comments(_read(VE_JS))

    def test_no_polling(self):
        code = _strip_comments(_read(VE_JS))
        assert "setInterval" not in code
        assert "setTimeout" not in code

    def test_public_api(self):
        src = _read(VE_JS)
        assert "window.VisualExplainer = {" in src
        assert "init: init" in src and "open: open" in src


class TestApiPaths:
    def test_paths(self):
        src = _read(VE_JS)
        assert '"/admin/documents/" + encodeURIComponent(state.documentId) + "/visual-explainer"' in src
        assert 'docPath("/propose")' in src
        assert '"/admin/visual-plates/" + encodeURIComponent(plateId)' in src
        assert 'platePath(plateId, "/audio")' in src
        assert '"/admin/element-explanations/" + encodeURIComponent(plateId) + "/" + action' in src
        assert 'explanationPath(plateId, "approve")' in src
        assert 'explanationPath(plateId, "dismiss")' in src
        assert 'method: "PATCH"' in src
        assert "use_findings" in src

    def test_patch_sends_body_or_narration(self):
        block = _function_block(_read(VE_JS), "saveEdit")
        assert "payload.body = text" in block
        assert "payload.narration = text" in block
        # 保存すると行の ID が変わるので全体を読み直す。
        assert "return load();" in block


class TestConfirmAndFacts:
    def test_propose_confirm_text(self):
        src = _read(VE_JS)
        assert (
            "AI を呼び出して図の候補を作ります。いまの候補は置き換わります。承認済みの図と見送った図は変わりません。"
            in src
        )
        block = _function_block(src, "propose")
        assert "window.confirm(" in block

    def test_edit_notes_match_backend_behavior(self):
        """承認済みの図の編集は承認済みのまま（store.update_plate_text）・音声は作り直し。"""
        src = _read(VE_JS)
        assert "新しい版も承認済みのまま残り" in src
        assert "音声は作り直しになります" in src

    def test_dto_fact_sentences_not_baked_into_js(self):
        src = _read(VE_JS)
        for sentence in (
            projection.STALE_NOTICE,
            projection.COUNTS_NOTICE,
            projection.VERIFICATION_NOTICE,
            projection.RECONSTRUCTED_NOTICE,
        ):
            assert sentence not in src, sentence
        # 事実文は DTO のキーから描く。
        for key in ("stale_notice", "counts_notice", "verification_notice", "reconstructed_notice", "audio_notice"):
            assert '"' + key + '"' in src

    def test_no_quote_and_no_finding_texts(self):
        src = _read(VE_JS)
        assert "引用が残っていません" in src
        assert "指摘はありません" in src
        block = _function_block(src, "renderFindingsSection")
        # 照合が行われていない図では「指摘はありません」と書かない。
        assert "plate.verification_notice" in block

    def test_no_numeric_badges(self):
        code = _strip_comments(_read(VE_JS))
        assert "confidence" not in code
        assert ".length + \"件" not in code


class TestEditPermission:
    """閲覧だけの教員（``can_edit`` が false）には書き込みの操作を押せない形で出す。"""

    WRITE_ANCHORS = (
        "visual-explainer.create",
        "visual-explainer.regenerate",
        "visual-explainer.regenerate-with-findings",
        "visual-explainer.audio-generate-all",
        "visual-explainer.approve",
        "visual-explainer.dismiss",
        "visual-explainer.edit-caption",
        "visual-explainer.edit-narration",
        "visual-explainer.audio-generate",
    )

    def test_reason_text(self):
        src = _read(VE_JS)
        assert '"この教材の編集権限が無いため、確かめることだけができます"' in src

    def test_can_edit_is_read_and_missing_means_enabled(self):
        block = _function_block(_read(VE_JS), "canEdit")
        assert "can_edit === false" in block

    def test_write_buttons_are_disabled_when_not_editable(self):
        code = _strip_comments(_read(VE_JS))
        for anchor in self.WRITE_ANCHORS:
            m = re.search(r'var (\w+) = button\("[^"]*", "' + re.escape(anchor) + '"', code)
            assert m, anchor
            assert ("disableWithReason(" + m.group(1) + ", REASON_NO_EDIT") in code, anchor

    def test_read_only_buttons_are_not_gated(self):
        code = _strip_comments(_read(VE_JS))
        for var in ("preview", "slides"):
            assert ("disableWithReason(" + var + ", REASON_NO_EDIT") not in code, var

    def test_editor_not_opened_when_not_editable(self):
        code = _strip_comments(_read(VE_JS))
        assert "canEdit() && state.editing" in code

    def test_manual_documents_the_reason(self):
        assert "この教材の編集権限が無いため、確かめることだけができます" in _read(MANUAL)


class TestFailedProposeShowsDropped:
    def test_dropped_is_taken_regardless_of_status(self):
        block = _function_block(_read(VE_JS), "propose")
        i_dropped = block.index("state.dropped = arr(data.dropped)")
        i_saved = block.index('if (data.status === "saved")')
        assert i_dropped < i_saved  # 失敗の応答でも dropped を受け取る

    def test_notice_box_draws_dropped_with_error_notice(self):
        block = _function_block(_read(VE_JS), "renderNotice")
        assert "state.dropped" in block and "ve-dropped-reason" in block


class TestApproveOnlyFromClick:
    def test_approve_called_only_from_click_handler(self):
        code = _strip_comments(_read(VE_JS))
        calls = [m.start() for m in re.finditer(r"\bapprovePlate\(", code)]
        # 定義 1 + 呼び出し 1。
        assert len(calls) == 2
        assert re.search(
            r'approve\.addEventListener\("click", function \(\) \{ approvePlate\(plate, approve\); \}\);', code
        )

    def test_approve_api_only_in_approve_function(self):
        src = _read(VE_JS)
        assert src.count('"approve")') == 1
        assert '"approve")' in _function_block(src, "approvePlate")

    def test_propose_result_never_triggers_approval(self):
        block = _function_block(_read(VE_JS), "propose")
        assert "approve" not in block


class TestTypeLabelMirror:
    def test_label_vocab_covers_schema(self):
        assert tuple(label_vocab.PLATE_TYPE_LABELS) == pv_schema.STORED_PLATE_TYPES

    def test_admin_visual_explainer_mirror(self):
        assert _js_table(_read(VE_JS), "PLATE_TYPE_LABELS") == dict(label_vocab.PLATE_TYPE_LABELS)

    def test_deliberation_mirror(self):
        assert _js_table(_read(DELIBERATION_JS), "VISUAL_PLATE_TYPE_LABELS") == dict(
            label_vocab.PLATE_TYPE_LABELS
        )


class TestReviewQueue:
    def test_visual_plate_predicate(self):
        block = _function_block(_read(DELIBERATION_JS), "_isVisualPlateExplanation")
        assert 'exp.role === "visual_plate"' in block
        assert "_isDocumentScopeExplanation(exp)" in block

    def test_grouping_separates_visual_plates(self):
        src = _read(DELIBERATION_JS)
        assert 'EXPLANATION_VISUAL_PLATE_GROUP_LABEL = "この論文の図解"' in src
        block = _function_block(src, "_groupExplanationsByElement")
        assert "visualPlateItems" in block
        # 図の判定が議論のきっかけ（document スコープ）の判定より先。
        assert block.index("_isVisualPlateExplanation(exp)") < block.index("_isDocumentScopeExplanation(exp)")
        assert "EXPLANATION_VISUAL_PLATE_GROUP_LABEL" in block

    def test_plate_card_has_open_button_not_editor(self):
        src = _read(DELIBERATION_JS)
        card = _function_block(src, "_visualPlateReviewCardHtml")
        assert "data-visual-plate-open" in card
        assert "図解の画面で確かめる" in card
        assert "data-explanation-edit-input" not in card
        assert 'data-explanation-review-action="approve"' in card
        dispatch = _function_block(src, "_explanationReviewCardHtml")
        assert "if (_isVisualPlateExplanation(exp)) return _visualPlateReviewCardHtml(exp);" in dispatch

    def test_open_button_calls_visual_explainer(self):
        block = _function_block(_read(DELIBERATION_JS), "_bindExplanationReviewCardEvents")
        assert "window.VisualExplainer.open(" in block
        assert "onChanged" in block

    def test_group_anchor(self):
        block = _function_block(_read(DELIBERATION_JS), "_explanationReviewGroupHtml")
        assert 'data-ui-anchor="deliberation.visual-plate-group"' in block
        assert 'data-ui-anchor="deliberation.discussion-seed-group"' in block


class TestAdminWiring:
    def test_script_order(self):
        html = _read(ADMIN_HTML)
        i_plates = html.index('src="/js/paper-plates.js')
        i_ve = html.index('src="/js/admin-visual-explainer.js')
        i_admin = html.index('src="/js/admin.js')
        i_disclosure = html.index('src="/js/disclosure-note.js')
        i_models = html.index('src="/js/admin-llm-models.js')
        assert i_plates < i_ve < i_admin
        assert i_disclosure < i_ve and i_models < i_ve
        assert 'href="/css/paper-plates.css' in html

    def test_row_menu_and_init(self):
        src = _read(ADMIN_JS)
        assert 'data-ui-anchor="materials.row-visual-explainer"' in src
        assert ">図解…</button>" in src
        assert "window.VisualExplainer.init({ apiFetch: apiFetch })" in src
        assert "window.VisualExplainer.open(" in src
        assert "visual_explainer_button: function (id)" in src

    def test_disclosure_and_model_chip(self):
        src = _read(VE_JS)
        assert 'window.DisclosureNote.mount(container, "course_materials")' in src
        assert 'sceneKey: "visual_explainer"' in src
        assert "body.model = state.model" in src


class TestThreePointSet:
    ANCHORS = (
        "materials.row-visual-explainer",
        "visual-explainer.modal",
        "visual-explainer.create",
        "visual-explainer.regenerate",
        "visual-explainer.regenerate-with-findings",
        "visual-explainer.approve",
        "visual-explainer.dismiss",
        "visual-explainer.edit-caption",
        "visual-explainer.edit-narration",
        "visual-explainer.audio-generate",
        "visual-explainer.audio-generate-all",
        "visual-explainer.audio-preview",
        "visual-explainer.slideshow",
        "visual-explainer.findings",
        "visual-explainer.sources",
        "visual-explainer.dismissed",
        "deliberation.visual-plate-group",
        "deliberation.visual-plate-open",
    )

    def test_anchors_registered_and_mapped_to_manual_28(self):
        manual = _read(MANUAL)
        for anchor in self.ANCHORS:
            assert anchor in KNOWN_ADMIN_UI_ANCHOR_IDS, anchor
            ref = ADMIN_UI_ANCHORS[anchor]
            assert ref.startswith("teacher/28-admin-visual-explainer.md#"), ref
            assert "{#" + ref.split("#", 1)[1] + "}" in manual, ref

    def test_manual_front_matter(self):
        head = _read(MANUAL).split("---")[1]
        assert "audience: teacher" in head
        assert "screen: materials" in head

    def test_disabled_reasons_documented(self):
        manual = _read(MANUAL)
        assert manual.count("**ボタンが無効になっている場合**") >= 8

    def test_capability(self):
        cap = caps.get_capability("materials.visual_explainer")
        assert cap is not None
        assert cap.kind == caps.KIND_GUIDANCE_ONLY
        assert cap.howto_doc == "admin_operations/materials.md#visual-explainer"
        anchors = [st.anchor_id for st in cap.locate_steps]
        assert anchors[-2:] == ["material_row_menu", "visual_explainer_button"]
        assert "{#visual-explainer}" in _read(OPS_DOC)
