"""読む順の注記を、その論文の議論の面に出す（reading_path_design.md §13）。"""

from __future__ import annotations

import inspect
from pathlib import Path

from core.reading_paths import notes

ROOT = Path(__file__).resolve().parents[2]
DOC = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"


def _path(title, owner, items):
    return {"title": title, "owner_id": owner, "items": items}


def _paper(doc, **kw):
    return {"kind": "paper", "document_id": doc, **kw}


class TestNotesForDocument:
    def test_only_items_for_the_document_with_some_note(self):
        paths = [
            _path("入門の読む順", "u1", [
                {"kind": "heading", "text": "段 1"},
                _paper(OTHER, why="別の論文"),
                _paper(DOC, why="値は後の論文で数え直された。", questions=["何を数えるか"], direction="原典を読む"),
            ]),
            _path("空の注記", "u2", [_paper(DOC)]),
        ]
        got = notes.notes_for_document(paths, DOC, author_labels={"u1": "指導者 A"})
        assert got == [{
            "path_title": "入門の読む順", "author_label": "指導者 A",
            "why": "値は後の論文で数え直された。", "questions": ["何を数えるか"], "direction": "原典を読む",
        }]

    def test_limit_and_one_per_path(self):
        paths = [_path(f"p{i}", "u", [_paper(DOC, why=f"w{i}"), _paper(DOC, why="2 度目")]) for i in range(5)]
        got = notes.notes_for_document(paths, DOC)
        assert [n["why"] for n in got] == ["w0", "w1", "w2"]

    def test_long_text_is_clipped(self):
        got = notes.notes_for_document([_path("p", "u", [_paper(DOC, why="あ" * 2000)])], DOC)
        assert len(got[0]["why"]) == notes.NOTE_TEXT_MAX

    def test_empty_document_id(self):
        assert notes.notes_for_document([_path("p", "u", [_paper("", why="x")])], "") == []


class TestSurfaces:
    def test_opening_section_is_absent_without_notes(self):
        assert notes.opening_section([]) is None
        section = notes.opening_section([{"why": "w"}])
        assert section["heading"] == notes.NOTES_HEADING and section["sub"] == notes.NOTES_SUB

    def test_prompt_block_names_the_source_and_omits_questions(self):
        block = notes.prompt_block([{"why": "後の論文で訂正された。", "direction": "", "questions": ["問い"]}])
        assert block.startswith(notes.NOTES_PROMPT_HEADER)
        assert "後の論文で訂正された。" in block and "問い" not in block.replace(notes.NOTES_PROMPT_INSTRUCTION, "")
        assert "指導者の注記によると" in block
        assert notes.prompt_block([{"why": "", "direction": "", "questions": ["q"]}]) == ""


class TestGuardrails:
    def test_core_is_read_only_and_does_not_call_llm(self):
        src = inspect.getsource(notes)
        for word in ("INSERT ", "UPDATE ", "DELETE ", "core.llm", "fastapi"):
            assert word not in src
        assert "store.list_readable(" in src  # 本人に宛てられた読む順だけ（RP-N1）

    def test_route_wiring(self):
        src = (ROOT / "backend/api/routes/learning.py").read_text(encoding="utf-8")
        assert 'result["reading_path_notes"] = _notes_section' in src
        assert "if _is_discuss and scope_document_ids is not None and len(scope_document_ids) == 1:" in src
        # コース配下の議論は、焦点の論文が 1 本のときだけ。
        assert "elif _is_discuss and len(tuple(_focus.document_ids)) == 1:" in src

    def test_ui_draws_server_text(self):
        js = (ROOT / "frontend/public/js/discuss.js").read_text(encoding="utf-8")
        assert "renderReadingPathNotesSection(data && data.reading_path_notes)" in js
        assert notes.NOTES_HEADING not in js and notes.NOTES_SUB not in js
