"""節の見出しが無い論文（レター形式）の本文を 1 つの節にまとめる（IK-1444）。"""
from core.document_pipeline import tex_archive as t

LETTER = r"""
\documentclass{article}
\begin{document}
\title{Quantum Geometry and Black Hole Entropy}
\maketitle
\begin{abstract}A black hole sector is introduced.\end{abstract}
The first paragraph of the letter states the result about horizon states and the entropy.

The entropy is proportional to the area,
\begin{equation} S = \frac{\gamma_0}{\gamma}\frac{A}{4\ell_P^2}. \label{S}\end{equation}
The second paragraph explains how the surface states are counted in Chern-Simons theory.
\begin{thebibliography}{9}\bibitem{a} A. Author, Journal 1 (1997).\end{thebibliography}
\end{document}
"""

WITH_SECTIONS = LETTER.replace("The first paragraph", r"\section{Introduction} The first paragraph")


def _parse(tex):
    result = t.build_structure_from_tex_source(tex, document_id="d1") if hasattr(t, "build_structure_from_tex_source") else None
    return result


def test_implicit_section_helper_groups_body_blocks():
    from episteme_graph.agents.document_structure.schema import TypedBlock

    def block(i, kind, raw=None):
        return TypedBlock(block_id=f"b{i}", block_type=kind, text=f"t{i}", page=1, order=i, section_id=None, raw=raw or {})

    blocks = [block(0, "body_paragraph"), block(1, "equation_block"), block(2, "reference_entry"),
              block(3, "unknown", {"back_matter": True})]
    sections = []
    assert t._attach_implicit_section(blocks, sections) is True
    assert [s.section_id for s in sections] == ["sec_1"] and sections[0].title == t.IMPLICIT_SECTION_TITLE
    assert [b.section_id for b in blocks] == ["sec_1", "sec_1", None, None]


def test_helper_does_nothing_when_sections_exist_or_no_body():
    from episteme_graph.agents.document_structure.schema import Section, TypedBlock

    blocks = [TypedBlock(block_id="b0", block_type="body_paragraph", text="x", page=1, order=0, section_id=None, raw={})]
    existing = [Section(section_id="sec_1", title="Intro", level=1, order=0, page_start=1)]
    assert t._attach_implicit_section(blocks, existing) is False and blocks[0].section_id is None
    refs = [TypedBlock(block_id="b0", block_type="reference_entry", text="x", page=1, order=0, section_id=None, raw={})]
    empty: list = []
    assert t._attach_implicit_section(refs, empty) is False and empty == []
