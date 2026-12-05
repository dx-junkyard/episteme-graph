"""TeX source → structure → equation-candidate fidelity, without LLM or DB.

Regressions found in the processed-paper audit: multi-equation align blocks,
whitespace in symbolic labels, and nested hand-set front-matter titles.
"""
from __future__ import annotations

import gzip

import pytest

from core.document_pipeline.completeness import analyze_document_completeness
from core.document_pipeline.tex_archive import build_structure_from_tex_archive
from episteme_graph.agents.equation_semantics.input_builder import EquationSemanticsInputBuilder
from episteme_graph.agents.equation_semantics.repair import _parse_record, _fallback_record
from episteme_graph.agents.equation_semantics.schema import EquationSemanticsResult


def _structure(body: str):
    source = r"\documentclass{article}\begin{document}" + body + r"\end{document}"
    return build_structure_from_tex_archive(
        gzip.compress(source.encode()), document_id="doc", source_file="paper.tex.gz",
    )


def test_multiline_labeled_align_equations_each_reach_semantics_candidates():
    structure = _structure(r"""\section{Results}
\begin{align}
  0 &= S_1-S_2 \label{skewness-consistency} \\
  0 &= K_1+K_2 \nonumber \\
    &\quad - S_1^2 \label{kurtosis-consistency-1} \\
  0 &= K_3+\begin{aligned}a&=b\\c&=d\end{aligned} \nonumber \\
    &\quad - S_2^2 \label{kurtosis-consistency-2}
\end{align}
""")
    blocks = [b for b in structure.blocks if b.block_type == "equation_block"]
    assert [b.equation_label for b in blocks] == [
        "skewness-consistency", "kurtosis-consistency-1", "kurtosis-consistency-2",
    ]
    assert "K_1+K_2" in blocks[1].text and "S_1^2" in blocks[1].text
    assert "K_3" not in blocks[1].text
    assert r"\begin{aligned}a&=b\\c&=d\end{aligned}" in blocks[2].text
    candidates = EquationSemanticsInputBuilder().build_candidates(structure)
    assert {c.matched_label for c in candidates} >= {b.equation_label for b in blocks}
    assert len({c.candidate_id for c in candidates}) == len(candidates)


def test_single_numbered_multiline_equation_stays_together():
    structure = _structure(r"""
\begin{align} A &= B \nonumber \\ &\quad + C \label{eq:one} \end{align}
""")
    equations = [b for b in structure.blocks if b.block_type == "equation_block"]
    assert len(equations) == 1
    assert "B" in equations[0].text and "C" in equations[0].text


def test_labels_before_first_rows_keep_their_following_continuations():
    structure = _structure(r"""
\begin{align}
\label{eq:first} A &= B \\
&\quad + C \nonumber \\
\label{eq:second} D &= E \\
&\quad + F \nonumber
\end{align}
""")
    equations = [b for b in structure.blocks if b.block_type == "equation_block"]
    assert [b.equation_label for b in equations] == ["eq:first", "eq:second"]
    assert "C" in equations[0].text and "D" not in equations[0].text
    assert "F" in equations[1].text and "C" not in equations[1].text


def test_labeled_footnote_equation_reaches_registry_candidates_without_breaking_prose():
    structure = _structure(r"""
\section{Results}
Main text.\footnote{The dictionary is
\begin{eqnarray}\label{eq: dictionary}
 a &=& b \\\nonumber c &=& d
\end{eqnarray}
and the dictionary applies only here.} Following main text.
""")
    blocks = [b for b in structure.blocks if b.block_type == "equation_block"]
    assert len(blocks) == 1 and blocks[0].equation_label == "eq:dictionary"
    assert "a" in blocks[0].text and "c" in blocks[0].text
    prose = " ".join(b.text for b in structure.blocks if b.block_type == "body_paragraph")
    assert "The dictionary is" in prose and "dictionary applies only here" in prose
    assert "Following main text" in prose and "footnote" not in prose
    candidates = EquationSemanticsInputBuilder().build_candidates(structure)
    assert any(c.matched_label == "eq:dictionary" for c in candidates)


def test_whitespace_label_comparison_matches_ingest_without_hiding_missing_label():
    structure = _structure(r"""
\begin{equation} x=1 \label{eq: spaced-key} \end{equation}
\begin{equation} y=2 \label{eq:other} \end{equation}
""")
    assert structure.metadata.tex_equation_inventory["labels"] == ["eq: spaced-key", "eq:other"]
    report = analyze_document_completeness(
        structure.to_dict(), None, document_id="doc", equations={"equations": [
            {"equation_id": "eq_spaced_key", "label": "eq:spaced-key"},
        ]},
    )
    assert report["equation_artifact_coverage"]["tex_labels_missing_from_registry"] == ["eq:other"]


@pytest.mark.parametrize("front_matter, expected", [
    (r"\begin{center}{ \Large {\bf Post-Newtonian theory in de Sitter and anti-de Sitter spacetimes}}\end{center}",
     "Post-Newtonian theory in de Sitter and anti-de Sitter spacetimes"),
    (r"\begin{titlepage}\begin{center}{\Large{\bf $b \to c$ semileptonic sum rule: \\ Current status and prospects}}\end{center}\end{titlepage}",
     "b → c semileptonic sum rule: Current status and prospects"),
])
def test_nested_hand_set_titles_preserve_full_text_and_math(front_matter, expected):
    structure = _structure(front_matter + r"\begin{abstract}Summary.\end{abstract}\section{Body}")
    assert structure.metadata.title == expected


def test_large_bold_body_text_is_not_inferred_as_title():
    structure = _structure(r"\begin{abstract}Summary.\end{abstract}\section{Body}{\Large\bf Not a title}")
    assert structure.metadata.title is None


@pytest.mark.parametrize("fallback", [False, True])
def test_literal_tex_key_survives_candidate_record_export_and_completeness(fallback):
    structure = _structure(r"\begin{equation}\label{kappa^3 def}K=\kappa^3\end{equation}")
    builder = EquationSemanticsInputBuilder()
    candidates = builder.build_candidates(structure)
    candidate = next(c for c in candidates if c.source_location.get("symbolic_labels"))
    candidate.acceptance_status = "accepted"
    candidate.extraction_status = "complete"
    llm_input = builder.build_llm_inputs(structure, [candidate])[0]
    assert llm_input.label is None and llm_input.equation_id == "eq_kappa_3def"
    assert "invalid_equation_label" not in candidate.review_reason
    record = (
        _fallback_record(llm_input, candidate, "offline test") if fallback
        else _parse_record({"label": "invented", "equation_id": "invented"}, llm_input, candidate)
    )
    result = EquationSemanticsResult("doc", None, [candidate], [record])
    exported = {"equations": result.to_equations_export()}
    assert exported["equations"][0]["source_location"]["symbolic_labels"] == ["kappa^3 def"]
    assert exported["equations"][0]["equation_id"] == "eq_kappa_3def"
    assert exported["equations"][0]["label"] is None
    # Test both persisted dataclass and flattened export shapes.
    for payload in (result.to_dict(), exported):
        report = analyze_document_completeness(structure.to_dict(), None, document_id="doc", equations=payload)
        assert report["equation_artifact_coverage"]["tex_labels_missing_from_registry"] == []


def test_non_tex_symbolic_metadata_does_not_satisfy_tex_source_coverage():
    structure = _structure(r"\begin{equation}\label{kappa^3 def}K=1\end{equation}")
    report = analyze_document_completeness(structure.to_dict(), None, document_id="doc", equations={
        "equations": [{"equation_id": "eq_fake", "extraction_source": "pdf_text_layer",
                       "source_location": {"symbolic_labels": ["kappa^3 def"]}}],
    })
    assert report["equation_artifact_coverage"]["tex_labels_missing_from_registry"] == ["kappa^3 def"]
