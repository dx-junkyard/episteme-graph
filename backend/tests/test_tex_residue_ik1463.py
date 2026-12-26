"""TeX 取り込みの残骸が本文ブロックにならないこと（IK-1463 / IK-1464）。

合成の最小の原稿で、実物の運転（2026-12-24 の 10 本）の要求に現れた残骸の形を再現する。
"""
from __future__ import annotations

import gzip

import pytest

from core.document_pipeline import tex_archive as ta


def _build(tex: str):
    return ta.build_structure_from_tex_archive(
        gzip.compress(tex.encode("utf-8")), document_id="d", source_file="x.tar.gz"
    )


def _doc(body: str, preamble: str = "") -> str:
    return "\\documentclass{article}\n" + preamble + "\n\\begin{document}\n" + body + "\n\\end{document}\n"


def _body(result) -> list[str]:
    return [b.text for b in result.blocks if b.block_type == "body_paragraph"]


PROSE = (
    "The second run used the same sample as the first one, and the two readings agree within the width of the "
    "scale, so the later sections treat them as a single measurement of the quantity under study."
)


class TestDimensionResidue:
    @pytest.mark.parametrize(
        "command",
        [
            "\\baselineskip = 24pt",
            "\\baselineskip=24pt",
            "\\parskip 12pt plus .5pt minus .5pt",
            "\\vskip 0.1cm",
            "\\vskip-.5cm",
            "\\hskip 1.5 true cm",
            "\\mylength=3.2em",
            "\\baselineskip=1.5\\baselineskip",
            "\\tolerance=1000",
        ],
    )
    def test_dimension_command_leaves_nothing(self, command):
        assert _body(_build(_doc(f"{PROSE}\n\n{command}\n\n{PROSE} Again."))) == [PROSE, f"{PROSE} Again."]
        assert _body(_build(_doc(f"{PROSE} {command}\n\nNext one."))) == [PROSE, "Next one."]

    def test_lengths_written_as_prose_are_kept(self):
        text = "The wire is 12 pt wide and 0.1 cm long, and the 21 cm line has $x = 3$ in the first case."
        assert _body(_build(_doc(text))) == [text]


class TestDefinitionsInBody:
    TEX = _doc(
        "\\def\\be{\\begin{equation}}\n\\def\\ee{\\end{equation}}\n"
        "\\newcommand{\\eqr}[1]{Eq.~(\\ref{#1})}\n\\newcommand{\\half}{{1\\over2}}\n"
        "\\newcommand{\\opt}[2][x]{#1_{#2}}\n\\let\\eps=\\epsilon\n\\DeclareMathOperator{\\tr}{tr}\n\n"
        "The value is $\\half$ here.\n\\def\\late{\\alpha}\nSame paragraph.\n\n"
        "\\be a = b \\label{e1} \\ee\n\nBy \\eqr{e1} we are done."
    )

    def test_definitions_do_not_become_text(self):
        result = _build(self.TEX)
        texts = _body(result)
        assert texts[0] == "The value is ${1\\over2}$ here. Same paragraph."
        assert texts[-1] == "By Eq. (1) we are done."
        assert not any("#" in t or t.startswith("[") for t in texts)
        assert [b.text for b in result.blocks if b.block_type == "equation_block"] == ["a = b"]

    def test_numbering_declared_in_body_still_counts(self):
        tex = _doc(
            "\\renewcommand{\\theequation}{\\Alph{equation}}\n"
            "\\begin{equation} a=b \\label{e1}\\end{equation}\n\nSee (\\ref{e1}) for it."
        )
        assert "(1)" not in " ".join(_body(_build(tex)))

    def test_unreadable_definition_is_left_alone(self):
        body, dropped = ta._drop_macro_definitions("text \\def\\x{never closed")
        assert (body, dropped) == ("text \\def\\x{never closed", "")


class TestBoxBuiltSymbols:
    MATHCHOICE = "{\\mathchoice " + " ".join(
        "{\\setbox0=\\hbox{$\\%s\\rm C$}\\hbox{\\hbox to0pt{\\kern0.4\\wd0\\vrule height0.9\\ht0\\hss}\\box0}}" % size
        for size in ("displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle")
    ) + "}"

    def test_barred_letter_is_blackboard_bold(self):
        tex = _doc("The group $SL(2,\\Cl)$ is not compact.", "\\def\\Cl{" + self.MATHCHOICE + "}")
        assert _body(_build(tex)) == ["The group $SL(2,\\mathbb{C})$ is not compact."]

    @pytest.mark.parametrize(
        "definition,symbol",
        [
            ("\\mathrel{\\rlap{\\raise.5ex\\hbox{$<$}}{\\lower.5ex\\hbox{$\\sim$}}}", "\\lesssim"),
            ("\\mathrel{\\raise.3ex\\hbox{$>$\\kern-.75em\\lower1ex\\hbox{$\\sim$}}}", "\\gtrsim"),
            ("\\raisebox{-.8ex}{$\\stackrel{\\textstyle >}{\\sim}$}", "\\gtrsim"),
            ("\\lower.5ex\\hbox{$\\; \\buildrel < \\over \\sim \\;$}", "\\lesssim"),
        ],
    )
    def test_stacked_relation(self, definition, symbol):
        tex = _doc("A limit $t \\rel 10^{-2}$ holds.", "\\def\\rel{" + definition + "}")
        assert _body(_build(tex)) == [f"A limit $t {symbol} 10^{{-2}}$ holds."]

    def test_other_macros_are_untouched(self):
        for text in ("\\stackrel{<}{\\sim}", "{\\rm I\\kern-.18em R}", "\\raise2pt\\hbox{$a$}", "\\mathbf{C}"):
            assert ta._simplify_box_symbol(text) == text

    def test_other_mathchoice_keeps_first_alternative(self):
        assert ta._simplify_box_symbol("\\mathchoice{a+b}{a}{b}{c}") == "{a+b}"


class TestFigureAliases:
    def test_figure_built_from_aliases_is_a_figure(self):
        tex = _doc(
            f"{PROSE}\n\\bfig\n\\vskip-.5cm\n\\ig[width=3.2in]{{spectrum.eps}}\n\\caption{{Ratio of the two spectra.}}\n\\efig\n"
            "Results follow.",
            "\\def\\bfig{\\begin{figure}[h]}\n\\def\\efig{\\end{figure}}\n\\newcommand{\\ig}{\\includegraphics}\n",
        )
        result = _build(tex)
        assert _body(result) == [PROSE, "Results follow."]
        assert any("Ratio of the two spectra." in b.text for b in result.blocks if b.block_type != "body_paragraph")

    def test_loose_graphics_leave_no_file_name(self):
        tex = _doc(f"{PROSE} \\includegraphics[width=3in]{{a.eps}}\n\n\\epsfxsize=3in \\epsfbox{{b.eps}}")
        assert _body(_build(tex)) == [PROSE]


class TestWrappedDisplayMath:
    def test_wrapper_with_line_breaks_is_an_equation(self):
        tex = _doc(
            "The function is: \\EQ{L=\\prod_{i=1}^{N} P_i} where $P$ is a density.",
            "\\newcommand{\\EQ}[1]{\\begin{eqnarray}\\\\#1\\\\ \\end{eqnarray}}",
        )
        result = _build(tex)
        assert [b.text for b in result.blocks if b.block_type != "equation_block"] == [
            "The function is:", "where $P$ is a density.",
        ]
        equations = [b.text for b in result.blocks if b.block_type == "equation_block"]
        assert equations == ["\\begin{aligned} L=\\prod_{i=1}^{N} P_i \\end{aligned}"]


    @pytest.mark.parametrize("body", ["\\ensuremath{\\displaystyle #1}", "$\\displaystyle #1$"])
    def test_inline_math_macro_with_argument(self, body):
        tex = _doc("Here \\IM{L=\\prod_{i=1}^{\\Nf} P_i} holds.",
                   "\\newcommand{\\IM}[1]{" + body + "}\n\\newcommand{\\Nf}{\\ensuremath{N_{fit}}}")
        assert _body(_build(tex)) == ["Here $\\displaystyle L=\\prod_{i=1}^{N_{fit}} P_i$ holds."]

    def test_bare_ensuremath_in_text(self):
        assert _body(_build(_doc("The \\ensuremath{\\alpha_{s}} value."))) == ["The $\\alpha_{s}$ value."]

    def test_text_macro_with_argument_is_still_text(self):
        tex = _doc("A \\key{word} here.", "\\newcommand{\\key}[1]{\\textbf{#1}}")
        assert _body(_build(tex)) == ["A word here."]


class TestCitationAfterAbbreviation:
    @pytest.mark.parametrize("cite", ["\\cite{a}", "~\\cite{a}", "\\citet{a}", "\\citep{a}"])
    def test_et_al_is_not_a_sentence_end(self, cite):
        text = f"The fit was applied by Abramowski et al. {cite} to the data. Specifically, Chang et al. {cite} tried it."
        assert _body(_build(_doc(text))) == [
            "The fit was applied by Abramowski et al. [ref] to the data. Specifically, Chang et al. [ref] tried it."
        ]

    def test_real_sentence_start_keeps_its_subject(self):
        assert _body(_build(_doc("This was open. \\cite{a} solved it."))) == [
            "This was open. The authors of [ref] solved it."
        ]


class TestHandMadeCover:
    TITLE = "Potential Sensitivity of Burst Observations"

    def _tex(self, abstract: str) -> str:
        return _doc(
            "ACT-18/97\n\nCTP-TAMU-49/97 \\\\ accepted for publication\n\n"
            f"{{\\Large\\bf {self.TITLE}}}\n\nA. Author$^{{a,b}}$ and B. Writer$^c$\n\n"
            "$^a$ Theoretical Physics, University of Oxford, 1 Keble Road, UK\n\n$^c$ Theory Division, Geneva\n\n"
            f"September 24, 1999\n\n\\baselineskip = 24pt\n\n{abstract}\n\nA second paragraph."
        )

    @pytest.mark.parametrize("abstract", [PROSE, "\\begin{abstract}" + PROSE + "\\end{abstract}"])
    def test_cover_is_not_body(self, abstract):
        result = _build(self._tex(abstract))
        assert result.metadata.title == self.TITLE
        assert _body(result) == [PROSE, "A second paragraph."]
        cover = [b.text for b in result.blocks if b.raw.get("front_matter")]
        assert any("ACT-18/97" in t for t in cover) and any("Oxford" in t for t in cover)

    def test_prose_first_paper_is_untouched(self):
        body = f"{PROSE}\n\nWork at the University of Oxford followed.\n\nCTP-TAMU-49/97 is a report."
        assert _body(_build(_doc(body))) == [
            PROSE, "Work at the University of Oxford followed.", "CTP-TAMU-49/97 is a report.",
        ]

    def test_short_opening_without_evidence_stays_body(self):
        assert _body(_build(_doc(f"A short remark.\n\n{PROSE}"))) == ["A short remark.", PROSE]
