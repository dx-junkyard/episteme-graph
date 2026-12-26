"""PDF の文字層で抜けた合字の復元（IK-1454）と、TeX の題・著者の入れ子の引数（IK-1453）。"""

from __future__ import annotations

import re
from pathlib import Path

from core.document_pipeline import pdf_ligatures as pl
from core.document_pipeline import tex_archive

FI, FF, FL, FFI = "\x0c", "\x0b", "\x0d", "\x0e"

RAW = "\n".join(
    [
        f"The states are well de{FI}ned in both representations and e{FF}ective",
        f"in quantum {FI}eld theory. The di{FF}eomorphism group is {FI}xed and su{FFI}cient.",
        f"We de{FI}ne the {FI}rst basis; a re{FL}ection is a {FL}at map at x.",
        f"The bra h{FF}j is not a word, and neither is {FF} = 2.",
        "The words at and x and ow stay as they are.",
    ]
)


def _repair() -> pl.LigatureRepair:
    return pl.build_repair_from_raw_text(RAW)


class TestRestoreWord:
    def test_text_ligatures_are_restored(self):
        assert pl._restore_word(f"de{FI}ned") == ("defined", ("de", "ned"))
        assert pl._restore_word(f"{FI}eld") == ("field", ("eld",))
        assert pl._restore_word(f"su{FFI}cient") == ("sufficient", ("su", "cient"))

    def test_math_glyphs_are_not_ligatures(self):
        # 数式フォントでは同じ位置が α β …。語の形をしていないものは戻さない。
        assert pl._restore_word(f"h{FF}j") is None
        assert pl._restore_word(f"hAj{FF}i") is None
        assert pl._restore_word(FF) is None


class TestRepairTable:
    def test_split_words_are_joined(self):
        repair = _repair()
        text = "well de ned and e ective; the di eomorphism group is su cient. A re ection."
        assert repair.repair_text(text) == (
            "well defined and effective; the diffeomorphism group is sufficient. A reflection."
        )

    def test_lone_fragment_only_when_not_a_real_word(self):
        repair = _repair()
        # "eld" / "rst" / "xed" は文字層に単独の語として現れない → 戻す。
        assert repair.repair_text("quantum eld theory, the rst and the xed one") == (
            "quantum field theory, the first and the fixed one"
        )
        # "at"（← flat）は実在の語として文字層に現れる → 書き換えない。
        assert "at" not in repair.lone_fragments
        assert repair.repair_text("a at map at x") == "a at map at x"

    def test_short_lone_fragments_are_left_alone(self):
        raw = "\n".join([RAW, f"We {FI}nd {FI}ve of them."])
        repair = pl.build_repair_from_raw_text(raw)
        assert "ve" not in repair.lone_fragments
        assert "nd" not in repair.lone_fragments

    def test_real_adjacent_tokens_are_not_joined(self):
        # 割れた形と同じ並びが文字層にそのまま現れるなら、それは本物の並び。
        raw = RAW + "\nde ned is printed here as two real tokens."
        repair = pl.build_repair_from_raw_text(raw)
        assert ("de", "ned") not in repair.split_words

    def test_few_broken_words_build_nothing(self):
        repair = pl.build_repair_from_raw_text(f"one de{FI}ned only")
        assert not repair.available
        assert repair.repair_text("de ned") == "de ned"

    def test_markup_tags_are_untouched(self):
        repair = _repair()
        tei = '<p xml:id="de ned">well de ned <ref type="eld">eld</ref></p>'
        assert repair.repair_markup(tei) == '<p xml:id="de ned">well defined <ref type="eld">field</ref></p>'
        assert repair.summary()["applied"] is True
        assert repair.summary()["replaced"] == 2


class TestCitationBrackets:
    BODY = " ".join(f"as shown in {n}, {n + 1}] and" for n in range(1, 8))

    def test_orphan_closers_get_their_opener(self):
        out, count = pl.restore_citation_brackets(f"<p>The loop representation 1, 2] is used. {self.BODY}</p>")
        assert "representation [1, 2] is" in out and count == 8

    def test_balanced_document_is_untouched(self):
        text = "<p>" + " ".join(f"see [{n}] and" for n in range(1, 30)) + " the interval (1, 2] here 3] x</p>"
        assert pl.restore_citation_brackets(text) == (text, 0)

    def test_intervals_and_existing_openers_are_kept(self):
        out, _count = pl.restore_citation_brackets(f"<p>on (0, 1] and [3, 4] ok. {self.BODY}</p>")
        assert "(0, 1]" in out and "[3, 4]" in out and "[[" not in out

    def test_attributes_are_untouched(self):
        out, _count = pl.restore_citation_brackets(f'<ref target="a 1, 2]">x</ref> {self.BODY}')
        assert 'target="a 1, 2]"' in out


class TestRepairTei:
    def test_no_pdf_or_tei_returns_input(self):
        assert pl.repair_tei_ligatures(None, b"x")[0] is None
        tei, summary = pl.repair_tei_ligatures("<p>de ned</p>", None)
        assert tei == "<p>de ned</p>" and summary["applied"] is False

    def test_unreadable_pdf_does_not_raise(self):
        tei, summary = pl.repair_tei_ligatures("<p>de ned</p>", b"not a pdf")
        assert tei == "<p>de ned</p>" and summary["applied"] is False

    def test_module_is_pure(self):
        source = Path(pl.__file__).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(?:from|import)\s+(?:fastapi|openai|core\.llm)", source, re.MULTILINE)


class TestTexTitleNestedArgument:
    def test_title_with_cite_inside_footnote(self):
        tex = (
            "\\documentstyle{revtex}\\begin{document}\n"
            "\\title{Quantum Theory of Geometry I: Area Operators\\footnote{It is a pleasure to "
            "dedicate this to a colleague \\cite{TR1,TR2} at the heart of this.}}\n"
            "\\author{Abhay Ashtekar${}^{1}$\\thanks{Electronic address: a@example.org} and "
            "Jerzy Lewandowski${}^{2,3}$\\thanks{Electronic address: {\\tt j@example.org}}}\n"
            "\\maketitle\n\\section{Introduction}Text.\\end{document}"
        )
        assert tex_archive._first_command_argument(tex, "title").startswith("Quantum Theory of Geometry I")
        assert tex_archive._clean_title(tex_archive._first_command_argument(tex, "title")) == (
            "Quantum Theory of Geometry I: Area Operators"
        )
        authors = tex_archive._split_authors(
            tex_archive._clean_text(tex_archive._strip_author_notes(tex_archive._first_command_argument(tex, "author")))
        )
        assert authors == ["Abhay Ashtekar", "Jerzy Lewandowski"]

    def test_unclosed_title_returns_empty(self):
        assert tex_archive._first_command_argument("\\title{never closed", "title") == ""

    def test_titlepage_command_is_not_the_title(self):
        assert tex_archive._first_command_argument("\\titlepage \\title{Real}", "title") == "Real"


class TestSectionEnvironments:
    """``\\begin{section}{Title}`` の形の節（IK-1456）。"""

    def test_environment_form_becomes_command_form(self):
        tex = (
            "\\begin{section} {Introduction}\nText.\n\\end{section}\n"
            "\\begin{subsection}{Quantum configuration space}\nMore.\\end{subsection}\n"
            "\\begin{section*}{Acknowledgments}Thanks.\\end{section*}"
        )
        out = tex_archive._normalize_section_environments(tex)
        assert "\\section{Introduction}" in out
        assert "\\subsection{Quantum configuration space}" in out
        assert "\\section*{Acknowledgments}" in out
        assert "\\end{section" not in out and "\\end{subsection" not in out

    def test_other_environments_are_untouched(self):
        tex = "\\begin{equation}a=b\\end{equation} \\section{Plain} \\begin{sectionbox}x\\end{sectionbox}"
        assert tex_archive._normalize_section_environments(tex) == tex
