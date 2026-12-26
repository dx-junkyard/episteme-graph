"""TeX 読み取りの残り（F10）— 引数で式を包む別名・図だけの式・式の中の画像（IK-1421）。

fixture は実物の論文（arXiv の TeX ソース）から型ごとに切り出した小さな TeX 片。分野の語は判定に使わない。
"""
from __future__ import annotations

import io
import tarfile

from core.document_pipeline.tex_archive import (
    DRAWING_MATH_MARKER,
    build_structure_from_tex_archive,
    is_drawing_only_equation,
)


def _build(tex: str):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = tex.encode("utf-8")
        info = tarfile.TarInfo("main.tex")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return build_structure_from_tex_archive(buf.getvalue(), document_id="doc", source_file="p.tar.gz")


def _doc(preamble: str, body: str) -> str:
    return "\\documentclass{article}\n" + preamble + "\n\\begin{document}\n\\section{Intro}\n" + body + "\n\\end{document}\n"


_WRAPPERS = r"""
\def\eq#1{\begin{equation}#1\end{equation}}
\def\eqLabel#1#2{\begin{equation}#1\label{#2}\end{equation}}
\def\Align#1{\begin{aligned}#1\end{aligned}}
\def\eqs#1{\eq{\Align{#1}}}
\long\def\Note#1{\blockquote{\footnotesize #1}}
\def\ga{\gamma}
"""


class TestEnvironmentWrapperMacros:
    def test_argument_wrapped_equations_become_equation_blocks(self):
        s = _build(_doc(_WRAPPERS, r"""we compute the parallel transport, namely
\eqs{
P(A, \ga):& (x_0, e) \mapsto (x_1, h_1) \cr
&\mapsto (x_k, h_k)
}
and the action is
\eqLabel{h'_{\ga} = \bar \varphi_{o(\ga)} \cdot h_\ga}{act}
which ends the paragraph."""))
        eqs = [b for b in s.blocks if b.block_type == "equation_block"]
        assert len(eqs) == 2
        assert "\\mapsto" in eqs[0].text and "aligned" in eqs[0].text
        assert eqs[1].equation_label
        prose = " ".join(b.text for b in s.blocks if b.block_type == "body_paragraph")
        assert "x_0, e" not in prose

    def test_non_wrapper_macros_are_not_opened(self):
        # 箱・書体を足すマクロ（\Note）は式の別名ではない。本文はそのまま本文。
        s = _build(_doc(_WRAPPERS, r"\Note{This is a remark about $x$.}"))
        assert not [b for b in s.blocks if b.block_type == "equation_block"]


class TestDrawingOnlyEquations:
    def test_predicate(self):
        assert is_drawing_only_equation(r"\Gamma_5 = " + DRAWING_MATH_MARKER + " .")
        assert is_drawing_only_equation(DRAWING_MATH_MARKER + r" \longmapsto\ \int dg_{e}")
        assert not is_drawing_only_equation(r"Z=\sum_{j_f}\prod_f (2j_f+1)\prod_v " + DRAWING_MATH_MARKER)
        assert not is_drawing_only_equation("a=b")

    def test_includegraphics_in_equation_is_marked_and_kept_as_equation_when_other_factors_exist(self):
        s = _build(_doc("\\usepackage{graphicx}", r"""The amplitude reads
\begin{equation}
Z_{\cal C}=\sum_{j_f v_e} \ \prod_f (2j_f+1) \ \prod_v \raisebox{-1.6cm}{\includegraphics[scale=0.6]{Euclidean.pdf}}
\end{equation}
and the vertex is
\begin{equation}
\raisebox{-1cm}{\includegraphics[scale=0.4]{vertex.pdf}} \longmapsto \int dg_{e}
\end{equation}
done."""))
        eqs = [b for b in s.blocks if b.block_type == "equation_block"]
        assert len(eqs) == 1
        assert "includegraphics" not in eqs[0].text and "Euclidean" not in eqs[0].text
        assert DRAWING_MATH_MARKER in eqs[0].text
        notes = [b for b in s.blocks if (b.raw or {}).get("drawing_equation")]
        assert len(notes) == 1 and notes[0].block_type == "unknown"
        assert "vertex.pdf" not in notes[0].text


def test_diagram_between_two_math_sides_stays_an_equation():
    latex = (r"\begin{aligned} \langle A| \psi(p_1) \rangle &=& " + DRAWING_MATH_MARKER
             + r"\\ &=& e\ \gamma_\mu \delta (p_{1}+k) \end{aligned}")
    assert not is_drawing_only_equation(latex)
