"""LLM に渡す材料の不備（TeX の読み取り・要約の母集合）— IK-1380〜1387。

fixture は実物の論文（arXiv の TeX ソース）から型ごとに切り出した小さな TeX 片。
分野の語は判定に使っていない（マクロ名・環境名・TeX の文法だけを見る）。
"""
from __future__ import annotations

import io
import tarfile

from core.document_pipeline import chunk_summary
from core.document_pipeline.chunker import build_source_chunks
from core.document_pipeline.tex_archive import (
    DRAWING_MATH_MARKER,
    _strip_comments,
    build_structure_from_tex_archive,
)
from core.text_hygiene import resolve_formula_placeholders


def _archive(tex: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = tex.encode("utf-8")
        info = tarfile.TarInfo("main.tex")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _build(tex: str):
    return build_structure_from_tex_archive(_archive(tex), document_id="doc", source_file="p.tar.gz")


_PREAMBLE = r"""\documentclass{article}
\newcommand{\be}{\nopagebreak[3]\begin{equation}}
\newcommand{\ee}{\end{equation}}
\newcommand{\eq}[1]{(\ref{#1})}
\newcommand{\bk}[2]{{\langle#1\,|\,#2\rangle}}
\def\SU(2){\rm SU(2)}
\title{T}
\begin{document}
\maketitle
\section{S}
"""


def _doc(body: str) -> str:
    return _PREAMBLE + body + "\n\\end{document}\n"


class TestStructuralAliasWithLayoutPrefix:
    """IK-1380: ``\\be`` = ``\\nopagebreak[3]\\begin{equation}`` も式として切り出す。"""

    def test_alias_with_nopagebreak_becomes_equation_block(self):
        s = _build(_doc(r"""They are defined by
\be
\Psi(h) = \int_{SU(2)^N} dg_n \prod_l K_t(g)
\label{coh}
\ee
Here $t$ is a positive real number.
"""))
        eqs = [b for b in s.blocks if b.block_type == "equation_block"]
        assert len(eqs) == 1
        assert r"\int_{SU(2)^N}" in eqs[0].text and r"\prod_l" in eqs[0].text
        prose = " ".join(b.text for b in s.blocks if b.block_type == "body_paragraph")
        assert "nopagebreak" not in prose and "begin{equation}" not in prose


class TestMacros:
    """IK-1382: 引数 2 つの定義・``\\def\\X(2){…}`` の定義・波括弧の無い引数も展開する。"""

    def test_two_argument_macro_with_unbraced_second_argument(self):
        s = _build(_doc(r"The amplitude $\bk{W}\psi$ is a number."))
        text = next(b.text for b in s.blocks if "amplitude" in b.text)
        assert r"\langle W\,|\,\psi\rangle" in text

    def test_delimited_def_requires_its_literal(self):
        s = _build(_doc(r"take values in $\SU(2)$ which is compact."))
        text = next(b.text for b in s.blocks if "compact" in b.text)
        assert r"\rm SU(2)" in text and r"\SU" not in text

    def test_reference_alias_in_prose_prints_number(self):
        s = _build(_doc(r"""\be
x=1
\label{gauge}
\ee
which gives rise to \eq{gauge}.
"""))
        text = next(b.text for b in s.blocks if "gives rise" in b.text)
        assert "gives rise to (1)" in text


class TestDrawings:
    """IK-1381: ``picture`` の座標は式・本文に入れない。式の中は印に置き換える。"""

    def test_picture_in_prose_and_equation(self):
        s = _build(_doc(r"""The dual graph is shown.
\begin{center}
\begin{picture}(20,40)
\put(04,30) {\circle*{3}}
\qbezier(4,30)(20,53)(36,30)
\end{picture}
\end{center}
We take two graphs.
\be
\Gamma_5 = \setlength{\unitlength}{0.0004in}\begin{picture}(5198,1100)(5000,-4330)
\put(8101,-5161){\circle*{68}}
\begin{picture}(2,2)\put(1,1){x}\end{picture}
\end{picture}
\ee
"""))
        alltext = " ".join(b.text for b in s.blocks)
        assert "(4,30)" not in alltext and "put" not in alltext and "unitlength" not in alltext
        # 描画だけの辺を持つ「式」は式として数えず、図の注記として残す（IK-1421）。
        assert not [b for b in s.blocks if b.block_type == "equation_block"]
        note = next(b for b in s.blocks if (b.raw or {}).get("drawing_equation"))
        assert note.block_type == "unknown"
        assert (note.raw or {}).get("latex", "").strip() == r"\Gamma_5 = " + DRAWING_MATH_MARKER


class TestDuplicateLabels:
    """IK-1383: 原本が同じ ``\\label`` を 2 つの式に付けても、式 ID を共有させない。"""

    def test_second_occurrence_keeps_label_in_raw_only(self):
        s = _build(_doc(r"""\be
a=1
\label{same}
\ee
text
\be
b=2
\label{same}
\ee
"""))
        eqs = [b for b in s.blocks if b.block_type == "equation_block"]
        assert [e.equation_label for e in eqs] == ["same", None]
        assert eqs[1].raw["duplicate_label"] == "same"


class TestOldStyleTitle:
    """IK-1384: ``\\documentstyle`` + ``\\centerline{\\LARGE …}`` の 2 行の題。"""

    def test_centerline_title_lines_are_joined(self):
        tex = r"""\documentstyle[11pt]{article}
\begin{document}
\centerline{\LARGE Discreteness of Area and  Volume}
\centerline{\LARGE in Quantum Gravity}
\vskip1cm
\centerline{A. Author and B. Author}
\centerline{\it Some Department}
\section{Introduction}
Body.
\end{document}
"""
        s = _build(tex)
        assert s.metadata.title == "Discreteness of Area and Volume in Quantum Gravity"


class TestComments:
    """IK-1385: コメントの行末の改行も外す（コメントだけの行で段落を割らない）。"""

    def test_comment_lines_do_not_split_a_sentence(self):
        assert _strip_comments("The sum%\n%\n\\footnote{x}\n%\n is over") == "The sum\\footnote{x}\nis over"

    def test_blank_line_after_comment_still_separates_paragraphs(self):
        assert _strip_comments("a}% c\n\nNext") == "a}\n\nNext"

    def test_escaped_percent_is_kept(self):
        assert _strip_comments("50\\% off\nx") == "50\\% off\nx"


class TestSummaryTargets:
    """IK-1386 / IK-1387: 要約の母集合と材料。"""

    def test_block_kinds_mark_reference_only_chunks(self):
        s = _build(_doc(r"""Body text with enough words to be a real paragraph of content here.
\begin{thebibliography}{9}
\bibitem{a} A. Author, J. Phys. 1 (1990) 1--2.
\bibitem{b} B. Author, J. Phys. 2 (1991) 3--4.
\end{thebibliography}
"""))
        chunks = build_source_chunks(s)
        reasons = [chunk_summary.summary_skip_reason(c.text, c.metadata) for c in chunks]
        assert None in reasons
        assert all(r in (None, "non_content_blocks") for r in reasons)
        assert any(c.metadata.get("block_kinds") for c in chunks)

    def test_legacy_chunks_without_kinds_are_judged_by_shape(self):
        refs = ("Singh, P 2009 Are they singular? Class. Quant. Grav. 26 125005\n\n"
                "Ashtekar, A 1989 New variables, Phys. Rev. D 40 2572-2587\n\n"
                "Rovelli C 1990 Loop representation Nucl. Phys. B331 80–152")
        assert chunk_summary.summary_skip_reason(refs, {"section_title": "Discussion"}) == "reference_list"
        assert chunk_summary.summary_skip_reason("Acknowledgments: We thank X.", {}) == "acknowledgments"
        assert chunk_summary.summary_skip_reason("States and operators", {"section_title": "States and operators"}) == "heading_only"
        assert chunk_summary.summary_skip_reason(
            "33(a_f^3-a_i^3) , which is the sum of an initial and final term.",
            {"split_long_block": True},
        ) == "split_fragment"
        body = "The subspaces can be further decomposed into spin network subspaces by associating a representation."
        assert chunk_summary.summary_skip_reason(body, {}) is None

    def test_skipped_rows_do_not_call_llm(self, monkeypatch):
        rows = [
            {"id": "1", "text": "Cosmology", "section_title": "Cosmology", "document_title": "T",
             "formulas": [], "source_metadata": {"section_title": "Cosmology"}},
            {"id": "2", "text": "Real content is described in this paragraph about the model.",
             "section_title": "S", "document_title": "T", "formulas": [], "source_metadata": {}},
        ]

        class _Session:
            def commit(self):
                pass

            def close(self):
                pass

        monkeypatch.setattr(chunk_summary, "select_summary_targets", lambda *a, **k: list(rows))
        monkeypatch.setattr(chunk_summary, "_resolve_model", lambda: ("m", None))
        monkeypatch.setattr(chunk_summary, "persist_summaries", lambda s, u: len(u))
        calls: list = []

        def gen(messages, **_k):
            calls.append(messages)
            return "要約"

        stats = chunk_summary.summarize_document_chunks(
            "doc", session_factory=_Session, generate=gen, embed=lambda xs: [[0.0] for _ in xs], max_workers=1,
        )
        assert len(calls) == 1
        assert stats.skipped_no_content == 1 and stats.summarized == 1

    def test_formula_placeholders_are_expanded_even_when_ids_were_rewritten(self):
        formulas = [{"id": "eq_decomposition", "latex": r"\mathcal{H} = \bigoplus_\Gamma \mathcal{H}_\Gamma"}]
        msgs = chunk_summary.build_summary_messages("decomposed as\n\n[[FORMULA_0]]", formulas=formulas)
        user = msgs[-1]["content"]
        assert "[[FORMULA_0]]" not in user and r"\bigoplus_\Gamma" in user
        assert resolve_formula_placeholders("[[FORMULA_0]]", formulas) == r"$\mathcal{H} = \bigoplus_\Gamma \mathcal{H}_\Gamma$"
