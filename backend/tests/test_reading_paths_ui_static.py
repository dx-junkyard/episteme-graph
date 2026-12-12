"""紹介の枠の画面の静的契約（``docs/features/reading_path_design.md`` §6・RP5 / RP6）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

PUBLIC = ROOT / "frontend" / "public"
VIEW = (PUBLIC / "js" / "reading-path-view.js").read_text(encoding="utf-8")
EDITOR = (PUBLIC / "js" / "reading-path-editor.js").read_text(encoding="utf-8")
APP = (PUBLIC / "js" / "app.js").read_text(encoding="utf-8")
SEA = (PUBLIC / "js" / "corpus-sea.js").read_text(encoding="utf-8")
INDEX = (PUBLIC / "index.html").read_text(encoding="utf-8")
EDITOR_HTML = (PUBLIC / "reading-paths.html").read_text(encoding="utf-8")
WORKBENCH_HTML = (PUBLIC / "workbench.html").read_text(encoding="utf-8")


def test_sidebar_entry_has_anchor_and_opens_only_on_click():
    assert 'data-ui-anchor="sidebar.reading-paths"' in APP
    assert "window.ReadingPaths.open()" in APP
    # 自動で開かない（RP5）: open() を呼ぶのはクリックの中だけ。
    calls = [m.start() for m in re.finditer(r"ReadingPaths\.open\(\)", APP)]
    assert len(calls) == 1
    window = APP[max(0, calls[0] - 200):calls[0]]
    assert "addEventListener(\"click\"" in window


def test_anchor_is_registered_and_mapped_to_manual():
    from core.help_kb.ui_anchors import KNOWN_UI_ANCHOR_IDS, UI_ANCHORS

    assert "sidebar.reading-paths" in KNOWN_UI_ANCHOR_IDS
    target = UI_ANCHORS["sidebar.reading-paths"]
    file, anchor = target.split("#")
    assert "{#" + anchor + "}" in (ROOT / "docs" / "manual" / file).read_text(encoding="utf-8")


def test_title_opens_document_discuss_and_question_only_prefills():
    assert "CorpusSea.openDocument(item.document_id" in VIEW
    assert "openDocument: openDocument" in SEA
    # 入力欄に入れるだけで送信しない（送信は本人）。
    body = SEA[SEA.index("async function openDocument"):SEA.index("function close()")]
    assert "input.value" in body and "sendDiscussMessage" not in body


def _code_only(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"^\s*//.*$", "", src, flags=re.M)


def test_no_counts_badges_or_read_marks():
    for src in (_code_only(VIEW), _code_only(EDITOR)):
        assert ".length +" not in src and "件" not in src
        for word in ("未読", "既読", "バッジ", "localStorage.setItem", "progress"):
            assert word not in src, word
    assert "innerHTML" not in VIEW and "innerHTML" not in EDITOR


def test_scripts_loaded_after_corpus_sea_and_versions_bumped():
    assert INDEX.index("/js/corpus-sea.js") < INDEX.index("/js/reading-path-view.js")
    assert "reading-paths.css" in INDEX
    assert "/js/reading-path-view.js" in EDITOR_HTML and "/js/reading-path-editor.js" in EDITOR_HTML
    assert 'href="/reading-paths.html"' in WORKBENCH_HTML


def test_editor_sends_look_ids_not_free_labels_and_gates_public():
    assert "look-choices" in EDITOR
    payload = EDITOR[EDITOR.index("function payload()"):EDITOR.index("function save()")]
    assert "label" not in payload  # 見る所のラベルは送らない（RP4）
    assert 'hasCap("teach")' in EDITOR and 'hasCap("research.work")' in EDITOR
    assert "DELETE" not in EDITOR


def test_discuss_returns_to_the_reading_path_on_close():
    """題・問いから開いた議論を閉じたら、読む順に戻る（後ろの無関係なコースに出ない・IK-1441）。"""
    from pathlib import Path

    js = Path(__file__).resolve().parents[2] / "frontend" / "public" / "js"
    view = (js / "reading-path-view.js").read_text(encoding="utf-8")
    sea = (js / "corpus-sea.js").read_text(encoding="utf-8")
    assert "onClose: function ()" in view
    assert "state.onCloseOnce = opts && typeof opts.onClose === \"function\" ? opts.onClose : null;" in sea
    # 1 回だけ呼んで忘れる（論文の海から普通に開いたときに古い戻り先へ飛ばない）
    assert "state.onCloseOnce = null;" in sea
