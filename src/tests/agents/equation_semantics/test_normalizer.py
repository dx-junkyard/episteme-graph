"""Tests for EquationNormalizer."""
from episteme_graph.agents.document_structure.schema import TypedBlock
from episteme_graph.agents.equation_semantics.normalizer import EquationNormalizer


def test_extracts_trailing_numeric_label():
    block = TypedBlock("b1", 1, 0, "N = a + b (3.14)", "equation_block")
    eq = EquationNormalizer().normalize(block)
    assert eq.label == "3.14"
    assert eq.equation_id == "eq_3_14"


def test_eq_prefix_is_idempotent():
    """Labels already encoding "eq" must not get a doubled prefix (未解決の数式 fix)."""
    f = EquationNormalizer.equation_id_from_label
    assert f("eq:F2", "blk") == "eq_F2"            # was "eq_eq_F2"
    assert f("eq:functions1", "blk") == "eq_functions1"
    assert f("delta-fourier", "blk") == "eq_delta_fourier"  # non-eq label keeps single prefix
    assert f("eq_tex_b24", "blk") == "eq_tex_b24"  # already prefixed → unchanged
    assert f("F2", "blk") == "eq_F2"
    assert EquationNormalizer.ref_to_equation_id("eq:F2") == "eq_F2"
    # id_from_label and ref_to_equation_id must agree so references resolve.
    assert f("eq:F2", "blk") == EquationNormalizer.ref_to_equation_id("eq:F2")


def test_extracts_appendix_label():
    block = TypedBlock("b1", 1, 0, "F = ma (B.2)", "equation_block")
    eq = EquationNormalizer().normalize(block)
    assert eq.label == "B.2"
    assert eq.equation_id == "eq_B_2"


def test_prefers_existing_equation_label():
    block = TypedBlock("b1", 1, 0, "F = ma", "equation_block", equation_label="1.2")
    eq = EquationNormalizer().normalize(block)
    assert eq.label == "1.2"
    assert eq.equation_id == "eq_1_2"


def test_missing_label_uses_block_id():
    block = TypedBlock("blk_203", 1, 0, "F = ma", "equation_block")
    eq = EquationNormalizer().normalize(block)
    assert eq.label is None
    assert eq.equation_id == "eq_blk_203"


def test_plain_text_replaces_common_symbols():
    block = TypedBlock("b1", 1, 0, "RΛc = Γτ/Γν (1.1)", "equation_block")
    eq = EquationNormalizer().normalize(block)
    assert "Lambda" in eq.plain_text
    assert "Gamma" in eq.plain_text
    assert "tau" in eq.plain_text
    assert "nu" in eq.plain_text


# ------------------------------------------------------------------
# Issue #368: source-aware label validation
# ------------------------------------------------------------------

def test_invalid_pdf_label_is_rejected_and_id_falls_back_to_block():
    block = TypedBlock("blk_7", 1, 0, "F = ma", "equation_block", equation_label="(1) g , K (3)")
    eq = EquationNormalizer().normalize(block)
    assert eq.label is None
    assert eq.label_is_valid is False
    assert eq.rejected_label == "(1) g , K (3)"
    # Equation id must not be derived from the garbage label.
    assert eq.equation_id == "eq_blk_7"


def test_stray_paren_label_is_rejected():
    block = TypedBlock("blk_8", 1, 0, "F = ma", "equation_block", equation_label="(")
    eq = EquationNormalizer().normalize(block)
    assert eq.label is None
    assert eq.label_is_valid is False
    assert eq.equation_id == "eq_blk_8"


def test_numeric_label_with_parens_is_accepted():
    block = TypedBlock("blk_9", 1, 0, "F = ma", "equation_block", equation_label="(3.14)")
    eq = EquationNormalizer().normalize(block)
    assert eq.label == "3.14"
    assert eq.label_is_valid is True
    assert eq.equation_id == "eq_3_14"


def test_missing_label_is_valid_unnumbered_equation():
    block = TypedBlock("blk_10", 1, 0, "F = ma", "equation_block")
    eq = EquationNormalizer().normalize(block)
    assert eq.label is None
    assert eq.label_is_valid is True
    assert eq.rejected_label is None


def test_tex_semantic_label_is_preserved():
    raw = {"extraction_source": "tex_source"}
    block = TypedBlock("blk_11", 1, 0, "F = ma", "equation_block", equation_label="eq:dispersion", raw=raw)
    eq = EquationNormalizer().normalize(block)
    assert eq.label == "eq:dispersion"
    assert eq.label_is_valid is True
    # Idempotent prefix: "eq:dispersion" -> "eq_dispersion", NOT "eq_eq_dispersion"
    # (the old double-prefix produced the "未解決の数式" id breakage).
    assert eq.equation_id == "eq_dispersion"


def test_non_token_tex_key_is_source_metadata_not_a_display_label():
    normalizer = EquationNormalizer()
    # The display-label validator remains strict even for trusted TeX.
    assert normalizer.validate_label("kappa^3def", source_trusted=True)[1] is False
    block = TypedBlock(
        "b", 1, 0, "K=1", "equation_block", equation_label="kappa^3def",
        raw={"extraction_source": "tex_source", "labels": ["kappa^3def"],
             "source_labels": ["kappa^3 def"]},
    )
    equation = normalizer.normalize(block)
    assert equation.label is None
    assert equation.source_labels == ["kappa^3 def"]
    assert equation.equation_id == "eq_kappa_3def"
    assert equation.equation_id == normalizer.ref_to_equation_id("kappa^3def")
    assert equation.label_is_valid and equation.rejected_label is None


def test_pdf_or_unwitnessed_tex_text_cannot_promote_a_non_token_key():
    for raw in ({"labels": ["kappa^3def"]}, {"extraction_source": "tex_source"}):
        block = TypedBlock("b", 1, 0, "K=1", "equation_block", equation_label="kappa^3def", raw=raw)
        equation = EquationNormalizer().normalize(block)
        assert equation.label is None and not equation.label_is_valid
        assert equation.equation_id == "eq_b"


def test_cartridge_extra_pattern_accepts_custom_label():
    block = TypedBlock("blk_12", 1, 0, "F = ma", "equation_block", equation_label="EQ-X42")
    norm = EquationNormalizer(extra_label_patterns=[r"^EQ-[A-Z]\d+$"])
    eq = norm.normalize(block)
    assert eq.label == "EQ-X42"
    assert eq.label_is_valid is True
