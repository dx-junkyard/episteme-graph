"""TeX / PDF の文書構造の読み取り（IK-1486〜1488・1490・1492・1493）。最小の合成断片で再現する。"""
from __future__ import annotations

import gzip

import pytest

from core.document_pipeline import pdf_ligatures as pl
from core.document_pipeline import tex_archive as ta
from episteme_graph.agents.rhetorical_role import repair as role_repair


def _blocks(body: str, preamble: str = ""):
    tex = "\\documentclass{article}\n" + preamble + "\n\\begin{document}\n" + body + "\n\\end{document}\n"
    return ta.build_structure_from_tex_archive(
        gzip.compress(tex.encode("utf-8")), document_id="d", source_file="x.tar.gz"
    ).blocks


def _body(blocks) -> list[str]:
    return [b.text for b in blocks if b.block_type == "body_paragraph"]


EQ_A = "\\begin{equation}\\label{a}x=1\\end{equation}"
EQ_B = "\\begin{equation}\\label{b}x=2\\end{equation}"


class TestEqnarrayLabelOnUnnumberedRow:
    BODY = (
        "\\section{One}\nFirst text here.\n" + EQ_A
        + "\n\\section{Two}\nWe replace (\\ref{a}) by\n"
        "\\begin{eqnarray}\\label{15} && a=b,\\nonumber\\\\ && c=d \\end{eqnarray}\n"
        "Each term in (\\ref{15}) is symmetric."
    )

    def test_label_points_to_the_next_number_not_the_section(self):
        assert _body(_blocks(self.BODY))[-1] == "Each term in (2) is symmetric."

    def test_section_wise_numbers(self):
        pre = (
            "\\makeatletter\\@addtoreset{equation}{section}\\makeatother"
            "\\renewcommand{\\theequation}{\\thesection.\\arabic{equation}}"
        )
        assert _body(_blocks(self.BODY, pre))[-1] == "Each term in (2.1) is symmetric."

    def test_no_numbered_row_keeps_the_label_as_an_equation(self):
        body = "\\section{One}\nText.\n\\begin{eqnarray}\\label{k} a=b\\nonumber \\end{eqnarray}\nSee (\\ref{k}) again."
        assert _body(_blocks(body))[-1] == "See (k) again."

    def test_align_still_follows_the_previous_target(self):
        body = (
            "\\section{One}\nText.\n\\begin{align}\\label{k} a&=b\\nonumber\\\\ c&=d \\end{align}\n"
            "See Section~\\ref{k} again."
        )
        assert _body(_blocks(body))[-1] == "See Section 1 again."


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("(\\ref{a},\\ref{b})", "(1, 2)"),
        ("(\\ref{a} and \\ref{b})", "(1 and 2)"),
        ("(\\ref{a}--\\ref{b})", "(1–2)"),
        ("(\\ref{a}),(\\ref{b})", "(1),(2)"),
        ("Eqs.~\\ref{a} and \\ref{b}", "Eqs. (1) and (2)"),
    ],
)
def test_references_inside_the_authors_parentheses(written, read):
    text = _body(_blocks(f"\\section{{One}}\nText.\n{EQ_A}\nand\n{EQ_B}\nWe use {written} here."))[-1]
    assert text.replace("(1,2)", "(1, 2)") == f"We use {read} here."


class TestPunctuationAfterEquation:
    def test_period_belongs_to_the_equation(self):
        blocks = _blocks(f"\\section{{One}}\nWe obtain:\n{EQ_A}. Thus, the estimator satisfies this.")
        assert blocks[-1].text == "Thus, the estimator satisfies this."
        assert blocks[-1].raw["detached_equation_punctuation"] == "."

    @pytest.mark.parametrize("tail", [".5 is the value of the slope.", "... and so on it goes."])
    def test_numbers_and_ellipses_are_kept(self, tail):
        assert _blocks(f"\\section{{One}}\nWe obtain:\n{EQ_A}{tail}")[-1].text == tail


class TestRunInHeading:
    def test_heading_is_its_own_block(self):
        blocks = _blocks("{\\it Summary and discussion.---}In this model the curvature is bounded.")
        assert [(b.block_type, b.text) for b in blocks] == [
            ("subsection_heading", "Summary and discussion"),
            ("body_paragraph", "In this model the curvature is bounded."),
        ]
        assert blocks[0].raw["run_in"] is True

    def test_acknowledgments_go_to_back_matter_until_the_next_heading(self):
        blocks = _blocks(
            "{\\it Results.---}The slope is small.\n\n{\\it Acknowledgments.---}We thank our colleagues.\n\n"
            "This work was supported by a grant.\n\n{\\it Appendix note.---}The slope is computed here."
        )
        assert _body(blocks) == ["The slope is small.", "The slope is computed here."]
        assert [b.text for b in blocks if b.raw.get("back_matter") and b.block_type == "unknown"] == [
            "We thank our colleagues.", "This work was supported by a grant.",
        ]

    @pytest.mark.parametrize(
        "text",
        [
            "The slope is small---much smaller than expected.",
            "The slope of the curve that we measured in this long run is small.---It is stable.",
        ],
    )
    def test_ordinary_sentences_are_not_headings(self, text):
        blocks = _blocks(text)
        assert [b.block_type for b in blocks] == ["body_paragraph"]


def test_footnote_markers_match_the_agents_copy():
    assert (role_repair.FOOTNOTE_OPEN, role_repair.FOOTNOTE_CLOSE) == (ta.FOOTNOTE_OPEN, ta.FOOTNOTE_CLOSE)


class TestHyphenatedHalfIsNotAWord:
    FI = "\x0c"
    BASE = [
        "a \x0cnite set of \x0crst order", "well de\x0cned \x0celds are \x0cxed", "the e\x0bect is small",
    ]

    def test_fragment_is_restored_when_it_only_appears_after_a_hyphen(self):
        # raw_text_layer は「defi-」「definite」「nite linear map」の 3 行を出す。
        raw = "\n".join([*self.BASE, "this is a de\x0c-", "de\x0cnite", "nite linear map"])
        assert pl.build_repair_from_raw_text(raw).repair_text("a nite set") == "a finite set"

    def test_fragment_that_is_a_real_word_elsewhere_is_left_alone(self):
        raw = "\n".join([*self.BASE, "this is a de\x0c-", "de\x0cnite", "nite linear map", "the nite stands alone"])
        assert pl.build_repair_from_raw_text(raw).repair_text("a nite set") == "a nite set"
