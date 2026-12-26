"""Tests for SkeletonInputBuilder."""
import pytest

from episteme_graph.agents.document_structure.schema import (
    DocumentMetadata,
    DocumentStructureResult,
    Section,
    TypedBlock,
)
from episteme_graph.agents.paper_skeleton.input_builder import SkeletonInputBuilder
from episteme_graph.agents.paper_skeleton.schema import CartridgeContext, SkeletonLLMInput

BUILDER = SkeletonInputBuilder()


def _typed(block_id, text, block_type, page=1, order=0, section_id=None):
    b = TypedBlock(
        block_id=block_id, page=page, order=order,
        text=text, block_type=block_type,
    )
    b.section_id = section_id
    return b


def _section(section_id, title, level=1, page_start=1, parent=None):
    return Section(
        section_id=section_id,
        title=title,
        level=level,
        order=1,
        page_start=page_start,
        parent_section_id=parent,
    )


def _result(blocks, sections, title=None):
    return DocumentStructureResult(
        document_id="doc_test",
        source_file="/tmp/test.pdf",
        cartridge_id=None,
        metadata=DocumentMetadata(title=title, pages=10),
        blocks=blocks,
        sections=sections,
    )


# ── abstract extraction ───────────────────────────────────────────────────────

def test_abstract_from_named_section():
    sec = _section("sec_abs", "Abstract")
    blocks = [
        _typed("b0", "Introduction", "section_heading", section_id="sec_intro"),
        _typed("b1", "Abstract text here.", "body_paragraph", section_id="sec_abs"),
    ]
    result = _result(blocks, [sec])
    llm_input = BUILDER.build(result)
    assert len(llm_input.abstract_blocks) == 1
    assert llm_input.abstract_blocks[0]["block_id"] == "b1"


def test_abstract_from_pre_heading_blocks():
    sec = _section("sec_1", "Introduction", page_start=2)
    blocks = [
        _typed("b0", "Pre-heading paragraph.", "body_paragraph", order=0, section_id=None),
        _typed("b1", "Introduction", "section_heading", order=1, section_id="sec_1"),
        _typed("b2", "Body text.", "body_paragraph", order=2, section_id="sec_1"),
    ]
    result = _result(blocks, [sec])
    llm_input = BUILDER.build(result)
    assert any(b["block_id"] == "b0" for b in llm_input.abstract_blocks)


# ── section headers ───────────────────────────────────────────────────────────

def test_section_headers_only_level1():
    sections = [
        _section("sec_1", "Introduction", level=1),
        _section("sec_1_1", "Background", level=2, parent="sec_1"),
        _section("sec_2", "Methods", level=1),
    ]
    result = _result([], sections)
    llm_input = BUILDER.build(result)
    titles = [s["title"] for s in llm_input.section_headers]
    assert "Introduction" in titles
    assert "Methods" in titles
    assert "Background" not in titles  # subsection excluded


def test_appendix_excluded_from_section_headers():
    sections = [
        _section("sec_1", "Methods", level=1),
        _section("sec_app", "Appendix A", level=1),
    ]
    result = _result([], sections)
    llm_input = BUILDER.build(result)
    titles = [s["title"] for s in llm_input.section_headers]
    assert "Methods" in titles
    assert "Appendix A" not in titles


# ── representative blocks ─────────────────────────────────────────────────────

def test_representative_blocks_first_and_last():
    # 節が十分にある論文（代表が 8 以上）では、節ごとに先頭と末尾だけを取る。
    sections, blocks = [], []
    for s in range(4):
        sid = f"sec_{s}"
        sections.append(_section(sid, f"Section {s}", level=1))
        blocks.append(_typed(f"h{s}", f"Section {s}", "section_heading", order=s * 10, section_id=sid))
        for k, name in enumerate(("first", "middle", "last")):
            blocks.append(_typed(f"{name}{s}", f"{name} body.", "body_paragraph", order=s * 10 + k + 1, section_id=sid))
    llm_input = BUILDER.build(_result(blocks, sections))
    rep_ids = [b["block_id"] for b in llm_input.representative_blocks]
    assert "first1" in rep_ids
    assert "last1" in rep_ids
    assert "middle1" not in rep_ids  # middle excluded


def test_conclusion_blocks_extracted():
    sec = _section("sec_conc", "Conclusion", level=1)
    blocks = [
        _typed("b0", "Conclusion text.", "body_paragraph", section_id="sec_conc"),
    ]
    result = _result(blocks, [sec])
    llm_input = BUILDER.build(result)
    assert len(llm_input.conclusion_blocks) == 1
    assert llm_input.conclusion_blocks[0]["block_id"] == "b0"


# ── cartridge normalized terms ────────────────────────────────────────────────

def test_normalized_terms_from_cartridge_aliases():
    cartridge = CartridgeContext(
        cartridge_id="test",
        ontology={},
        validation_rules={},
        aliases={"Hamiltonian": ["H", "H-operator"]},
    )
    result = _result([], [])
    llm_input = BUILDER.build(result, cartridge=cartridge)
    assert llm_input.normalized_terms is not None
    canonicals = [t["canonical"] for t in llm_input.normalized_terms]
    assert "Hamiltonian" in canonicals


def test_no_cartridge_normalized_terms_is_none():
    result = _result([], [])
    llm_input = BUILDER.build(result)
    assert llm_input.normalized_terms is None


# ── document_id / cartridge_id propagation ────────────────────────────────────

def test_document_id_propagated():
    result = _result([], [])
    llm_input = BUILDER.build(result)
    assert llm_input.document_id == "doc_test"


def test_cartridge_id_propagated_when_present():
    cartridge = CartridgeContext("phys", {}, {})
    result = _result([], [])
    llm_input = BUILDER.build(result, cartridge=cartridge)
    assert llm_input.cartridge_id == "phys"


def test_cartridge_id_none_without_cartridge():
    result = _result([], [])
    llm_input = BUILDER.build(result)
    assert llm_input.cartridge_id is None


# ── title propagation ─────────────────────────────────────────────────────────

def test_title_propagated():
    result = _result([], [], title="My Paper")
    llm_input = BUILDER.build(result)
    assert llm_input.title == "My Paper"


class TestSparseRepresentatives:
    """節が少ない論文（見出しの無い短報）では、本文全体から代表を足す（IK-1455）。"""

    def _headingless(self, n=20):
        blocks = [_typed("b0", "REPORT-97-1 preprint numbers accepted for publication", "body_paragraph", order=0, section_id="s1")]
        blocks += [
            _typed(f"b{i}", f"Paragraph {i} states a finding. " + "x" * 900, "body_paragraph", order=i, section_id="s1")
            for i in range(1, n - 1)
        ]
        blocks.append(_typed(f"b{n - 1}", "We thank our colleagues for discussions.", "body_paragraph", order=n - 1, section_id="s1"))
        return _result(blocks, [_section("s1", "")], title="A short letter")

    def test_single_section_paper_gets_body_blocks(self):
        llm_input = SkeletonInputBuilder().build(self._headingless())
        reps = llm_input.representative_blocks
        ids = [r["block_id"] for r in reps]
        assert len(reps) >= 8
        # 先頭と末尾（表紙・謝辞）だけにならず、本文の中ほどが入る。
        assert any(i not in ("b0", "b19") for i in ids)
        assert sum(1 for i in ids if i not in ("b0", "b19")) >= 6
        # 文書の順を保つ。
        assert ids == sorted(ids, key=lambda x: int(x[1:]))
        # 足りない論文では本文を長めに渡す。
        assert max(len(r["text"]) for r in reps) > 500

    def test_many_sections_are_unchanged(self):
        blocks, sections = [], []
        for s in range(6):
            sections.append(_section(f"s{s}", f"Section {s}"))
            for k in range(3):
                blocks.append(_typed(f"b{s * 3 + k}", "t" * 800, "body_paragraph", order=s * 3 + k, section_id=f"s{s}"))
        reps = SkeletonInputBuilder().build(_result(blocks, sections)).representative_blocks
        assert len(reps) == 12
        assert all(len(r["text"]) <= 500 for r in reps)
