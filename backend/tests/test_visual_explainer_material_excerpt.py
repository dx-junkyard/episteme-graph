"""図解の素材の節抜粋・作り直しの指示・概念の題（IK-1465 / IK-1466）。"""
from __future__ import annotations

import pytest

from core.visual_explainer import concepts, material, prompt, schema


def _structure(sections: dict[str, list]) -> dict:
    out = {"sections": [], "blocks": []}
    for i, (title, blocks) in enumerate(sections.items()):
        sid = f"sec_{i + 1}"
        out["sections"].append({"section_id": sid, "title": title, "order": i})
        for block in blocks:
            text, raw = block if isinstance(block, tuple) else (block, {})
            n = len(out["blocks"])
            out["blocks"].append({"block_id": f"tex_b{n + 1}", "order": n, "section_id": sid, "text": text, "raw": raw})
    return out


def _table(sections):
    built = material.build_material_from_parts(
        document_id="d",
        artifacts={"document_structure": _structure(sections), "paper_skeleton": {"paper_goal": {"text": "goal"}}},
    )
    return built, built["table"]["S"]


FILLER = [f"This is plain sentence number {chr(97 + i % 26)} of the running text about the general setup." for i in range(600)]


class TestSectionExcerpt:
    def test_headingless_paper_uses_the_whole_budget_and_keeps_late_numbers(self):
        blocks = FILLER[:]
        blocks[450] = "The best fit is 0.34 and the ratio is $\\chi = 1.072$ at a distance of $10^{10}$ units."
        blocks[-1] = "We conclude that the effect is visible."
        built, items = _table({"Body": blocks})
        text = items[0]["excerpt"]
        assert 12_000 < len(text) <= material.SECTION_EXCERPT_TOTAL_MAX_CHARS
        assert text.startswith(FILLER[0])
        assert blocks[450] in text and text.endswith("We conclude that the effect is visible.")
        assert material.EXCERPT_GAP in text and items[0]["excerpt_truncated"] is True
        # 抜粋の各片は原文の逐語（引用として照合に通る）。
        original = material.normalize_ws(built["original_text"])
        for piece in text.split(f" {material.EXCERPT_GAP}"):
            assert material.normalize_ws(piece) in original

    def test_never_cut_inside_a_sentence_or_math(self):
        blocks = [f"Case {i} gives $a_{{{i}}} = 1.5; b = 2.25. c$ in all runs of the test." for i in range(1000)]
        _, items = _table({"Body": blocks})
        for piece in items[0]["excerpt"].split(f" {material.EXCERPT_GAP}"):
            assert piece.strip().endswith("of the test.")
            assert piece.count("$") % 2 == 0

    def test_many_sections_keep_the_same_total(self):
        _, items = _table({f"S{i}": FILLER[:100] for i in range(20)})
        assert len(items) == material.MAX_SECTIONS
        assert all(len(i["excerpt"]) <= material.SECTION_EXCERPT_MAX_CHARS for i in items)

    def test_short_section_is_whole_and_cover_is_left_out(self):
        built, items = _table({"Body": [("ACT-18/97 University", {"front_matter": True}), "Only one sentence."]})
        assert items[0]["excerpt"] == "Only one sentence." and items[0]["excerpt_truncated"] is False
        assert "ACT-18/97" in built["original_text"]

    def test_text_without_sentence_ends_is_cut_at_a_word(self):
        _, items = _table({"Body": ["word " * 10_000]})
        assert items[0]["excerpt"].endswith("word…")
        assert len(items[0]["excerpt"]) <= material.SECTION_EXCERPT_TOTAL_MAX_CHARS

    def test_years_are_not_numeric_results(self):
        assert not material._NUMERIC_SENTENCE_RE.search("It was measured in 2006 and 1997.")
        for text in ("It is 0.34.", "about $10^{10}$ years", "at 95% level", "of 6771 units", "95\\% level"):
            assert material._NUMERIC_SENTENCE_RE.search(text), text


class TestPreambleSection:
    """最初の見出しより前の本文（Nature 形式の導入・要旨）を素材に載せる（IK-1473）。"""

    @staticmethod
    def _build(extra=()):
        structure = _structure({"Methods": ["The method uses 12.5 units."]})
        head = [
            {"block_id": "h1", "block_type": "body_paragraph", "text": "Some University", "raw": {"front_matter": True}},
            {"block_id": "h2", "block_type": "body_paragraph", "text": "We find a limit of 0.034 here."},
            {"block_id": "h3", "block_type": "equation_block", "text": "E = 7.5 p"},
            {"block_id": "h4", "block_type": "reference_entry", "text": "A. Author, 1999."},
        ]
        tail = [{"block_id": "t1", "block_type": "body_paragraph", "text": "Stray text after the sections."}]
        blocks = [{"section_id": None, "raw": {}, **b} for b in head] + structure["blocks"]
        blocks += [{"section_id": None, "raw": {}, **b} for b in tail]
        structure["blocks"] = [{**b, "order": i} for i, b in enumerate(blocks)]
        equation = {
            "equation_id": "eq_1",
            "source_extraction": {"source_location": {"section_id": None, "block_id": "h3"}, "latex": "E = 7.5 p"},
        }
        return material.build_material_from_parts(
            document_id="d",
            artifacts={
                "document_structure": structure,
                "paper_skeleton": {"paper_goal": {"text": "goal"}},
                "equation_semantics": {"equations": [equation]},
            },
            claims=[{"text": "A limit is found.", "block_id": "h2", "claim_type": "result"}],
        )

    def test_body_before_the_first_heading_is_the_first_section(self):
        built = self._build()
        first, second = built["table"]["S"]
        assert first["title"] == material.PREAMBLE_SECTION_TITLE and second["title"] == "Methods"
        assert "We find a limit of 0.034 here." in first["excerpt"] and "7.5" in first["excerpt"]
        for other in ("Some University", "A. Author", "Stray text"):
            assert other not in built["original_text"]
        assert "0.034" in built["original_text"]

    def test_claims_and_equations_resolve_to_it(self):
        built = self._build()
        assert built["table"]["C"][0]["section"] == material.PREAMBLE_SECTION_TITLE
        assert built["table"]["E"][0]["section"] == material.PREAMBLE_SECTION_TITLE
        assert built["handles"]["C1"]["section_ids"] == [material.PREAMBLE_SECTION_ID]
        assert material.PREAMBLE_SECTION_ID not in str(material.prompt_table(built))

    def test_no_preamble_no_extra_section(self):
        built, items = _table({"Body": ["Only one sentence."]})
        assert [i["title"] for i in items] == ["Body"]


class TestRepairCarriesPreviousOutput:
    PLATE = {"title": "前の図", "plate_type": "peaks", "source_handles": ["S1"], "evidence_quotes": ["q"]}

    def test_partial_repair(self):
        text = prompt.build_too_few_pictures_prompt(
            2, too_few=True, previous=[self.PLATE], dropped=[{"title": "落ちた図", "reason": "数値が無い"}]
        )
        assert prompt.REPAIR_KEEP_THE_REST in text
        assert '"source_handles"' in text and "前の図" in text
        assert "「落ちた図」: 数値が無い" in text

    def test_full_repair(self):
        text = prompt.build_repair_prompt([{"title": "落ちた図", "reason": "r"}], previous=[self.PLATE])
        assert "「落ちた図」: r" in text and "前の図" in text

    def test_without_previous_nothing_is_added(self):
        assert prompt.REPAIR_KEEP_THE_REST not in prompt.build_repair_prompt([])
        assert prompt.REPAIR_KEEP_THE_REST not in prompt.build_too_few_pictures_prompt(2)


class TestConceptTitle:
    LONG = "LQC の primordial power spectrum の specific power suppression（特有の抑制）"

    def test_long_name_is_kept(self):
        assert schema.TITLE_MAX_CHARS < len(self.LONG) <= schema.CONCEPT_TITLE_MAX_CHARS
        assert concepts.concept_title(self.LONG) == self.LONG

    def test_over_the_limit_is_cut_outside_math(self):
        name = "a very long concept name that keeps going and going for a while with $\\tilde{g}_{ab} + \\mathcal{B}$ inside"
        title = concepts.concept_title(name)
        assert len(title) <= schema.CONCEPT_TITLE_MAX_CHARS
        assert title.count("$") % 2 == 0 and title.endswith("…")

    def test_only_freeform_plates_may_have_long_titles(self):
        long = "あ" * (schema.TITLE_MAX_CHARS + 1)
        assert schema.PlateDraft(plate_type=schema.PLATE_TYPE_FREEFORM, title=long, spec={}).title == long
        with pytest.raises(ValueError):
            schema.PlateDraft(plate_type="peaks", title=long, spec={})


def test_equation_summary_and_claim_are_cut_at_word_boundary():
    """式の要約と主張の本文も、上限を超えたら文・語・数式の途中で切らない（IK-1465 の追補）。"""
    words = " ".join(f"eigenvalue{chr(97 + i % 26)}" for i in range(60))
    long_text = f"The state $s_n = s_0 \\delta_{{n0}}$ is degenerate and {words}"
    built = material.build_material_from_parts(
        document_id="d",
        artifacts={
            "document_structure": _structure({"Intro": ["Body."]}),
            "paper_skeleton": {"paper_goal": {"text": "goal"}},
            "equation_semantics": {"equations": [{
                "equation_id": "eq_1", "source_extraction": {"latex": "a=b"},
                "semantics": {"summary": long_text},
            }]},
        },
        claims=[{"id": "c1", "text": long_text, "claim_type": "result", "block_id": "tex_b1"}],
    )
    texts = [built["table"]["E"][0]["summary"], built["table"]["C"][0]["text"]]
    for text in texts:
        assert len(text) <= material.CLAIM_TEXT_MAX_CHARS
        assert text.endswith("…")
        assert long_text[len(text) - 1] == " " and long_text.startswith(text[:-1])


def test_clean_keeps_short_text_and_never_empties_long_math():
    assert material._clean("short text.", 300) == "short text."
    math = "$" + " + ".join(["a_{ij}"] * 80) + "$ is small"
    assert 0 < len(material._clean(math, 100)) <= 100
    assert material._clean("We use " * 8 + math, 100).count("$") % 2 == 0
