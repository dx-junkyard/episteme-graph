"""論文の図解（PV層）— 音声解説つきの動画の画面・アンカー・マニュアルの静的ガードレール。

設計: ``docs/features/paper_visual_explainer_design.md`` §17（とくに §17.5）・PV1/PV8/PV9。

固定すること:

1. 教員の確認画面（``admin-visual-explainer.js``）
   - 動画の区画は応答 ``video`` の ``status_label`` / ``notice`` / ``stale_notice`` を素通しで描き、
     状態（rendering / ready / failed）の日本語表を JS に持たない。
   - POST は「動画を作る」のクリックからだけ（``generateVideo`` の呼び出しはクリックハンドラ 1 箇所）・
     押す前に事実文の confirm。
   - ポーリングしない（``setInterval`` / ``setTimeout`` なし）。読み直しは手動の「更新」。
   - 試写は fetch → blob → object URL。閉じる・作り直す・更新で ``revokeObjectURL``。
   - ``can_generate`` が偽なら無効 + 理由（``renderer_configured`` を読む）。
2. 学習者（``discuss.js``）
   - 「🎬 動画で見る」は ``visual_video.available === true`` のときだけ。
   - 取得先は学習者の動画 GET 2 本だけ（``/admin`` を呼ばない）。
   - ``<video>`` は自動再生しない・Esc と閉じるボタンで閉じ、object URL を解放する。
   - 視聴を記録しない・ポーリングしない。
3. アンカーの 3 点セット（教員 5・学習者 1）とマニュアルの節（無効の理由つき）。
4. ``?v=`` を上げた（キャッシュの取りこぼし防止）。
"""

from __future__ import annotations

import re
from pathlib import Path

from core.admin_assistant import capabilities as caps
from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS, KNOWN_ADMIN_UI_ANCHOR_IDS
from core.help_kb.ui_anchors import KNOWN_UI_ANCHOR_IDS, UI_ANCHORS

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
VE_JS = JS_DIR / "admin-visual-explainer.js"
DISCUSS_JS = JS_DIR / "discuss.js"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"
INDEX_HTML = ROOT / "frontend" / "public" / "index.html"
STYLES_CSS = ROOT / "frontend" / "public" / "css" / "styles.css"
TEACHER_MANUAL = ROOT / "docs" / "manual" / "teacher" / "28-admin-visual-explainer.md"
STUDENT_MANUAL = ROOT / "docs" / "manual" / "student" / "02-student.md"
OPS_DOC = ROOT / "docs" / "admin_operations" / "materials.md"

ADMIN_VIDEO_ANCHORS = {
    "visual-explainer.video": "visual-explainer-video",
    "visual-explainer.video-generate": "visual-explainer-video-generate",
    "visual-explainer.video-refresh": "visual-explainer-video-refresh",
    "visual-explainer.video-preview": "visual-explainer-video-preview",
    "visual-explainer.video-download": "visual-explainer-video-download",
}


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


# ---------------------------------------------------------------------------
# 1. 教員の確認画面
# ---------------------------------------------------------------------------


class TestAdminVideoSection:
    def test_es5_only(self):
        code = _strip_comments(_read(VE_JS))
        assert not re.search(r"\b(const|let)\s", code)
        assert "=>" not in code and "`" not in code

    def test_no_polling(self):
        code = _strip_comments(_read(VE_JS))
        assert "setInterval" not in code
        assert "setTimeout" not in code

    def test_status_text_comes_from_server(self):
        block = _function_block(_read(VE_JS), "renderVideoSection")
        assert "v.status_label" in block
        assert "v.notice" in block
        assert "v.stale_notice" in block

    def test_no_status_label_table_in_js(self):
        code = _strip_comments(_read(VE_JS))
        # 状態の値を日本語へ写す表（"rendering": "…" の形）を持たない。
        for status in ("rendering", "ready", "failed"):
            assert not re.search(r'"' + status + r'"\s*:\s*"', code), status

    def test_paths(self):
        src = _read(VE_JS)
        assert 'docPath("/video")' in src
        block = _function_block(src, "generateVideo")
        assert 'method: "POST"' in block
        # 取得（GET）は fetchVideoBlob だけ。
        assert "res.blob()" in _function_block(src, "fetchVideoBlob")

    def test_post_only_from_generate_click(self):
        code = _strip_comments(_read(VE_JS))
        calls = re.findall(r"\bgenerateVideo\(", code)
        assert len(calls) == 2  # 定義 1 + クリックハンドラ 1
        assert 'gen.addEventListener("click", function () { generateVideo(); });' in code
        # videoPath() に POST するのは generateVideo だけ。
        posts = [m.start() for m in re.finditer(r'deps\.apiFetch\(videoPath\(\), \{ method: "POST"', code)]
        assert len(posts) == 1

    def test_confirm_before_post(self):
        src = _read(VE_JS)
        block = _function_block(src, "generateVideo")
        assert block.index("window.confirm(VIDEO_CONFIRM)") < block.index('method: "POST"')
        assert "承認済みの図だけ" in src
        assert "数分かかります" in src
        assert "置き換わります" in src

    def test_can_generate_and_reasons(self):
        src = _read(VE_JS)
        block = _function_block(src, "renderVideoSection")
        assert "v.can_generate !== true" in block
        reason = _function_block(src, "videoGenerateReason")
        assert "renderer_configured === false" in reason
        assert '"rendering"' in reason
        assert "approvedCount()" in reason
        assert "canEdit()" in reason

    def test_blob_url_is_released(self):
        src = _read(VE_JS)
        release = _function_block(src, "releaseVideo")
        assert "URL.revokeObjectURL(state.videoUrl)" in release
        assert "releaseVideo();" in _function_block(src, "close")
        assert "releaseVideo();" in _function_block(src, "generateVideo")
        assert "releaseVideo();" in _function_block(src, "refreshVideo")
        assert "URL.createObjectURL(blob)" in _function_block(src, "ensureVideoUrl")

    def test_player_does_not_autoplay(self):
        block = _function_block(_read(VE_JS), "renderVideoSection")
        assert "player.controls = true" in block
        assert "player.autoplay = false" in block

    def test_download_uses_anchor_download(self):
        block = _function_block(_read(VE_JS), "downloadVideo")
        assert 'document.createElement("a")' in block
        assert "a.download = downloadName()" in block

    def test_anchors_on_controls(self):
        code = _strip_comments(_read(VE_JS))
        for anchor in ADMIN_VIDEO_ANCHORS:
            assert '"' + anchor + '"' in code, anchor


# ---------------------------------------------------------------------------
# 2. 学習者
# ---------------------------------------------------------------------------


class TestLearnerVideo:
    def test_button_only_when_available(self):
        block = _function_block(_read(DISCUSS_JS), "renderVisualVideoEntry")
        assert "video.available !== true" in block and 'return "";' in block
        assert 'data-ui-anchor="discuss.visual-video-play"' in block
        assert "🎬 動画で見る" in block

    def test_entry_sits_inside_plates_section(self):
        block = _function_block(_read(DISCUSS_JS), "renderVisualPlatesSection")
        assert "renderVisualVideoEntry(doc, docId)" in block
        assert block.index("discuss.visual-plates-play") < block.index("renderVisualVideoEntry(doc, docId)")

    def test_reviewed_only_note(self):
        assert "動画に入っているのは、教員が確認した図だけです。" in _read(DISCUSS_JS)

    def test_fetch_targets_are_the_two_learner_routes(self):
        src = _read(DISCUSS_JS)
        block = _function_block(src, "visualVideoPath")
        assert '"/learning/documents/" + encodeURIComponent(ctx.documentId) + "/visual-video"' in block
        assert '"/learning/courses/" + encodeURIComponent(ctx.courseId)' in block
        assert '"/documents/" + encodeURIComponent(docId) + "/visual-video"' in block
        assert "/admin" not in block
        assert src.count("/visual-video") == 2

    def test_fetch_happens_only_on_click(self):
        block = _function_block(_read(DISCUSS_JS), "bindVisualVideo")
        assert 'addEventListener("click"' in block
        assert "apiFetch(visualVideoPath(docId))" in block
        assert "res.blob()" in block
        assert "URL.createObjectURL(blob)" in block

    def test_failure_is_one_fact_line(self):
        src = _read(DISCUSS_JS)
        assert '"動画を取得できませんでした。"' in src
        assert "VIDEO_FETCH_FAILED" in _function_block(src, "bindVisualVideo")

    def test_no_autoplay_and_closable(self):
        src = _read(DISCUSS_JS)
        block = _function_block(src, "openVisualVideo")
        assert "video.controls = true" in block
        assert "video.autoplay = false" in block
        assert ".play()" not in block
        assert '"Escape"' in block
        assert "closeVisualVideo" in block
        close = _function_block(src, "closeVisualVideo")
        assert "URL.revokeObjectURL(ov.url)" in close
        assert 'removeEventListener("keydown"' in close

    def test_no_viewing_record_and_no_polling(self):
        src = _read(DISCUSS_JS)
        for fn in ("bindVisualVideo", "openVisualVideo", "closeVisualVideo", "renderVisualVideoEntry"):
            block = _function_block(src, fn)
            assert "sendDiscussMetric" not in block, fn
            assert "setInterval" not in block and "setTimeout" not in block, fn
            assert "localStorage" not in block, fn

    def test_bound_after_plates(self):
        src = _read(DISCUSS_JS)
        assert "bindVisualPlates(containerEl);\n    bindVisualVideo(containerEl);" in src


# ---------------------------------------------------------------------------
# 3. アンカー・マニュアル・capability
# ---------------------------------------------------------------------------


class TestAnchorsAndManuals:
    def test_admin_anchors_mapped_to_manual_28(self):
        manual = _read(TEACHER_MANUAL)
        for anchor, section in ADMIN_VIDEO_ANCHORS.items():
            assert anchor in KNOWN_ADMIN_UI_ANCHOR_IDS, anchor
            assert ADMIN_UI_ANCHORS[anchor] == "teacher/28-admin-visual-explainer.md#" + section
            assert "{#" + section + "}" in manual, section

    def test_teacher_manual_documents_disabled_reasons(self):
        manual = _read(TEACHER_MANUAL)
        start = manual.index("{#visual-explainer-video}")
        end = manual.index("{#visual-explainer-per-plate}")
        section = manual[start:end]
        assert section.count("**ボタンが無効になっている場合**") >= 4
        for reason in (
            "承認済みの図がありません。先に図を承認してください。",
            "動画を描く仕組みが設定されていません。システム管理者に確認してください。",
            "まだ動画がありません。",
        ):
            assert reason in section, reason
            assert reason in _read(VE_JS), reason

    def test_learner_anchor_mapped_to_student_manual(self):
        assert "discuss.visual-video-play" in KNOWN_UI_ANCHOR_IDS
        assert UI_ANCHORS["discuss.visual-video-play"] == "student/02-student.md#visual-video-play"
        assert "{#visual-video-play}" in _read(STUDENT_MANUAL)

    def test_student_section_names_no_internals(self):
        manual = _read(STUDENT_MANUAL)
        start = manual.index("{#visual-video-play}")
        end = manual.index("{#discuss-scope-toggle}")
        section = manual[start:end]
        for word in ("/api/", "visual_video", "blob", "MP4", "document_id"):
            assert word not in section, word

    def test_ops_doc_and_capability_mention_video(self):
        ops = _read(OPS_DOC)
        start = ops.index("{#visual-explainer}")
        assert "動画を作る" in ops[start : start + 4000]
        cap = caps.get_capability("materials.visual_explainer")
        assert cap is not None
        assert cap.kind == caps.KIND_GUIDANCE_ONLY
        assert "動画" in cap.description


# ---------------------------------------------------------------------------
# 4. ?v= と CSS
# ---------------------------------------------------------------------------


class TestCacheBustAndCss:
    def test_admin_html_versions(self):
        html = _read(ADMIN_HTML)
        assert "/js/admin-visual-explainer.js?v=pv8-library-20261123-1" in html
        assert "/js/admin-plates-gallery.js?v=pv8-library-20261123-1" in html
        assert "/js/paper-plates.js?v=pv8-library-20261123-1" in html
        assert "/js/paper-plates-chart.js?v=pv8-library-20261123-1" in html
        assert "/css/paper-plates.css?v=pv8-library-20261123-1" in html

    def test_index_html_versions(self):
        html = _read(INDEX_HTML)
        assert "/js/discuss.js?v=pv-video-20261118-1" in html
        assert "/css/styles.css?v=pv8-library-20261123" in html
        assert "/js/paper-plates.js?v=pv8-library-20261123-1" in html
        assert "/js/paper-plates-chart.js?v=pv8-library-20261123-1" in html
        assert "/css/paper-plates.css?v=pv8-library-20261123-1" in html

    def test_css_classes_exist(self):
        css = _read(STYLES_CSS)
        for cls in (".ve-video ", ".ve-video-player", ".pv-video-overlay", ".pv-video-player", ".pv-video-close"):
            assert cls in css, cls
