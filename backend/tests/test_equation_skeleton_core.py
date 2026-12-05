"""式の骨格（``core/library/equation_skeleton.py``・shared_library_vision_design.md §4.3）の純関数。

固定するもの:

- 決定性（同じ入力 → 同じ骨格・同じハッシュ）
- 表示だけの命令（太字・``\\left``・空白命令・環境・``\\label``・末尾の句読点）を吸収する
- 記号名の違い（``t``/``\\tau``・``\\rho``/``n``・添字 ``i``/``j``）を吸収し、対応表を返す
- 定義の等号（``:=`` / ``\\equiv``）を ``=`` に揃える
- 数値は ``N`` に畳み、違いは ``numbers_match`` で言う
- 自明な骨格（``x = y`` / ``a = 3`` / 比の定義）を ``is_substantial`` で落とす
- 和の項の並び替えには対応しない（限界として固定）
- 仮の名前は形から付け、仮であることが分かる
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.library import equation_skeleton as es  # noqa: E402

DENSITY_A = r"\begin{aligned} \delta(t, {\bm{x}}) {} \overset{\mathrm{}}{{}:={}}{} \frac{\rho(t,{\bm{x}})-\bar\rho(t)}{\bar\rho(t)}. \end{aligned}"
DENSITY_B = r"\delta(\tau,\mathbf{r}) \equiv \frac{n(\tau,\mathbf r)-\bar n(\tau)}{\bar n(\tau)}"
CPL_A = r"w(a) = w_0 + w_a(1-a)"
CPL_B = r"w(a) = w_0 + w_a (1-a)."


class TestDeterminism:
    def test_same_input_same_result(self):
        assert es.skeleton(DENSITY_A) == es.skeleton(DENSITY_A)

    def test_digest_is_fixed_length_hex(self):
        result = es.skeleton(DENSITY_A)
        assert len(result.digest) == es.SKELETON_DIGEST_CHARS
        int(result.digest, 16)

    def test_empty_input_gives_empty_result(self):
        result = es.skeleton("", "")
        assert result.skeleton == "" and result.digest == ""
        assert not es.is_substantial(result)

    def test_plain_text_is_used_when_latex_is_empty(self):
        assert es.skeleton("", CPL_A).digest == es.skeleton(CPL_A).digest

    def test_broken_latex_does_not_raise(self):
        for text in (r"\frac{a", "}}}{", r"\left(", r"x^", r"\sqrt[3"):
            es.skeleton(text)  # 例外を外に出さない


class TestDisplayIsAbsorbed:
    def test_bold_whitespace_environment_and_trailing_period(self):
        assert es.skeleton(DENSITY_A).digest == es.skeleton(DENSITY_B).digest

    def test_left_right_and_spacing(self):
        a = es.skeleton(r"\left( a + b \right)^2 \, ,")
        b = es.skeleton(r"(a+b)^{2}")
        assert a.skeleton == b.skeleton

    def test_label_and_tag_are_dropped(self):
        a = es.skeleton(r"E = m c^2 \label{eq:emc} \tag{3}")
        b = es.skeleton(r"E=mc^2")
        assert a.skeleton == b.skeleton

    def test_redundant_braces_are_flattened(self):
        assert es.skeleton(r"{x} + {{y}}").skeleton == es.skeleton("x+y").skeleton

    def test_cdot_is_juxtaposition(self):
        assert es.skeleton(r"F = m \cdot a").skeleton == es.skeleton("F = m a").skeleton

    def test_definition_equals_is_unified(self):
        for eq in (r"a := b c d", r"a \equiv b c d", r"a \coloneqq b c d"):
            assert es.skeleton(eq).skeleton == es.skeleton("a = b c d").skeleton

    def test_math_wrappers_are_dropped(self):
        assert es.skeleton(r"$x+y$").skeleton == es.skeleton(r"\[x+y\]").skeleton


class TestSymbolsAndIndices:
    def test_symbol_names_are_placeholders(self):
        result = es.skeleton(DENSITY_A)
        assert "V1" in result.skeleton and "\\rho" not in result.skeleton
        assert dict(result.symbols)["\\delta"] == "V1"

    def test_same_symbol_same_placeholder(self):
        result = es.skeleton("x + x = y")
        assert result.skeleton.split().count("V1") == 2

    def test_accent_is_part_of_the_symbol(self):
        mapping = dict(es.skeleton(DENSITY_A).symbols)
        assert mapping["\\bar{\\rho}"] != mapping["\\rho"]

    def test_symbol_font_changes_the_symbol(self):
        mapping = dict(es.skeleton(r"\mathcal{L} = L + l").symbols)
        assert mapping["\\mathcal{L}"] != mapping["L"]

    def test_index_convention_is_absorbed(self):
        a = es.skeleton(r"\sum_{i=1}^{N} a_i b_i")
        b = es.skeleton(r"\sum_{j=1}^{M} c_j d_j")
        assert a.skeleton == b.skeleton
        assert dict(a.indices) == {"i": "I1"}

    def test_text_subscript_is_one_index(self):
        a = es.skeleton(r"P_{\rm lin}(k)")
        b = es.skeleton(r"P_{\mathrm{lin}}(k)")
        assert a.skeleton == b.skeleton

    def test_operators_are_kept(self):
        result = es.skeleton(r"\int d^3 k \, \partial_t \phi = \sum_n \exp(x)")
        for token in ("\\int", "\\partial", "\\sum", "\\exp"):
            assert token in result.skeleton.split()


class TestNumbers:
    def test_numbers_are_folded(self):
        a = es.skeleton(r"\omega_b = \Omega_b h^2 = 0.0223")
        b = es.skeleton(r"\omega_b = \Omega_b h^2 = 0.02237")
        assert a.skeleton == b.skeleton
        assert es.symbol_correspondence(a, b)["numbers_match"] is False

    def test_same_numbers_match(self):
        corr = es.symbol_correspondence(es.skeleton(CPL_A), es.skeleton(CPL_B))
        assert corr["matched"] and corr["numbers_match"]


class TestSubstantial:
    def test_trivial_equations_are_not_substantial(self):
        for eq in ("x = y", "a = 3", r"r_{\rm s} = R_{\rm vir}/c_{\rm vir}", r"k_1 = k_2",
                   r"\alpha_{\rm iso}=0.9956^{+0.0071}_{-0.0073}", r"\mu=\Sigma=1"):
            assert not es.is_substantial(es.skeleton(eq)), eq

    def test_real_shared_forms_are_substantial(self):
        for eq in (CPL_A, DENSITY_A):
            assert es.is_substantial(es.skeleton(eq)), eq

    def test_subscripts_do_not_inflate_the_size(self):
        result = es.skeleton(r"r_{\rm s} = R_{\rm vir}/c_{\rm vir}")
        assert result.token_count > result.core_token_count


class TestCorrespondence:
    def test_table_pairs_symbols_by_placeholder(self):
        corr = es.symbol_correspondence(es.skeleton(DENSITY_A), es.skeleton(DENSITY_B))
        assert corr["matched"] and corr["renamed"]
        rows = {row["placeholder"]: (row["a"], row["b"]) for row in corr["symbols"]}
        assert rows["V2"] == ("t", "\\tau")
        assert rows["V4"] == ("\\rho", "n")

    def test_different_skeletons_give_no_table(self):
        corr = es.symbol_correspondence(es.skeleton(CPL_A), es.skeleton(DENSITY_A))
        assert corr == {
            "matched": False, "symbols": [], "indices": [], "numbers_match": False, "renamed": False
        }

    def test_identical_writing_is_not_renamed(self):
        corr = es.symbol_correspondence(es.skeleton(CPL_A), es.skeleton(CPL_B))
        assert corr["renamed"] is False


class TestLimits:
    def test_reordered_sum_is_a_different_skeleton(self):
        # 限界（docstring と設計書 §12）: 項の並び替えには対応しない（形の違う項を入れ替えると
        # 別の骨格。``a+b`` と ``b+a`` は初出順のプレースホルダで偶然同じになる）。
        assert es.skeleton(r"y = \frac{a}{b} + c").digest != es.skeleton(r"y = c + \frac{a}{b}").digest


class TestProvisionalName:
    def test_name_is_marked_provisional_and_uses_the_form(self):
        name = es.provisional_entry_name(es.skeleton(DENSITY_A), "\\delta")
        assert name.startswith(es.PROVISIONAL_NAME_PREFIX)
        assert "\\delta" in name and "分数" in name

    def test_name_without_defined_symbol_uses_the_first_symbol(self):
        name = es.provisional_entry_name(es.skeleton(CPL_A))
        assert name.startswith(es.PROVISIONAL_NAME_PREFIX) and "w" in name

    def test_name_has_no_numbers_from_the_skeleton(self):
        name = es.provisional_entry_name(es.skeleton(DENSITY_A), "\\delta")
        assert "V1" not in name and "I1" not in name


class TestCommutativeReorderTrial:
    """§12.3: 可換な並びの正準化は試したが既定では採らない（実データで一致が増えなかった）。"""

    def test_default_is_off(self):
        assert es.REORDER_COMMUTATIVE is False
        assert es.skeleton("y = a b + c").skeleton != es.skeleton("y = c + b a").skeleton

    def test_trial_reorders_terms_and_factors_by_shape(self):
        a = es.skeleton("y = a b + c", reorder=True)
        b = es.skeleton("y = c + b a", reorder=True)
        assert a.skeleton == b.skeleton

    def test_trial_never_moves_terms_across_equals(self):
        a = es.skeleton("a + b c = d", reorder=True)
        b = es.skeleton("d = a + b c", reorder=True)
        assert a.skeleton != b.skeleton

    def test_trial_leaves_binding_operators_alone(self):
        a = es.skeleton(r"f = \sum_i a_i + b", reorder=True)
        b = es.skeleton(r"f = b + \sum_i a_i", reorder=True)
        assert a.skeleton != b.skeleton


CPL_PHI = r"w_\phi(a) = w_0+w_a(1-a)\,."
HU_SAWICKI_A = r"f(R) = -m^2\frac{c_1(R/m^2)^n}{1+c_2(R/m^2)^n},"
HU_SAWICKI_B = r"f(R) = -m^2 \frac{c_1\left(-R/m^2\right)^n} {c_2\left(-R/m^2\right)^n + 1},"
PS_A = r"\langle \delta_g(\mathbf k)\delta_g(\mathbf k')\rangle = (2\pi)^3 \delta_D(\mathbf k+\mathbf k') P_g(\mathbf k)"
PS_B = r"\Braket{\tilde\delta_L(\bm k)\tilde\delta_L(\bm k')}_c = (2\pi)^3 \delta_D(\bm k + \bm k') P_L(\bm k) + Q"


class TestAliasUnification:
    """§12.4 段 1: 実データの頻度から作った別名の表。"""

    def test_vec_and_bold_are_the_same(self):
        assert es.skeleton(r"\vec{x} = \bm{y} + z").skeleton == es.skeleton(r"\mathbf{x} = y + \boldsymbol{z}").skeleton

    def test_braket_is_an_expectation(self):
        assert es.skeleton(r"\Braket{a b}").skeleton == es.skeleton(r"\langle a b \rangle").skeleton

    def test_local_tilde_macro_and_differential(self):
        assert es.skeleton(r"\td O = \int \dd x f").skeleton == es.skeleton(r"\tilde{O} = \int d x f").skeleton

    def test_cal_switch(self):
        assert dict(es.skeleton(r"{\cal L} = a").symbols).get("\\mathcal{L}") == "V1"

    def test_typesetting_counters_are_dropped(self):
        assert es.skeleton(r"\addtocounter{equation}{1} x = y + z").skeleton == es.skeleton("x = y + z").skeleton

    def test_aliases_can_be_switched_off_for_comparison(self):
        off = dict(es.skeleton(r"\vec x = x + y", aliases=False).symbols)
        on = dict(es.skeleton(r"\vec x = x + y").symbols)
        assert "\\vec{x}" in off and "\\vec{x}" not in on

    def test_commas_are_not_operators(self):
        assert not es.is_substantial(es.skeleton(r"(n_p, m_p, q_p) = (1, 0, 2)"))


class TestTiers:
    def test_symbol_unit_absorbs_a_label_subscript_on_the_defined_quantity(self):
        a = es.tiered_skeletons(CPL_A)
        b = es.tiered_skeletons(CPL_PHI)
        assert a["skeleton"].digest != b["skeleton"].digest
        assert a["symbol_unit"].digest == b["symbol_unit"].digest
        assert es.is_substantial(a["symbol_unit"])
        assert dict(b["symbol_unit"].symbols)["w_{\\phi}"] == "V1"

    def test_power_superscript_is_not_part_of_the_unit(self):
        units = es.tiered_skeletons(r"y = x^2 + x^{(1)}")["symbol_unit"]
        assert "^ { N }" in units.skeleton
        assert any(key.startswith("x^{") for key, _ in units.symbols)

    def test_sign_insensitive_matches_hu_sawicki(self):
        a = es.tiered_skeletons(HU_SAWICKI_A)
        b = es.tiered_skeletons(HU_SAWICKI_B)
        assert a["symbol_unit"].digest != b["symbol_unit"].digest
        assert a["sign_insensitive"].digest == b["sign_insensitive"].digest

    def test_tiers_never_raise(self):
        for text in ("", r"\frac{", "}}{{"):
            out = es.tiered_skeletons(text)
            assert set(out) == {"skeleton", "symbol_unit", "sign_insensitive"}


class TestSubexpressions:
    def test_power_spectrum_definition_is_shared(self):
        a = {s.result.digest for s in es.subexpressions(PS_A)}
        b = {s.result.digest for s in es.subexpressions(PS_B)}
        assert a & b

    def test_text_is_on_the_own_side(self):
        subs = es.subexpressions(PS_B)
        assert subs and all("\\delta" in s.text or "P" in s.text for s in subs)

    def test_whole_equation_and_short_parts_are_not_subexpressions(self):
        subs = es.subexpressions(CPL_A)
        assert all(s.result.digest != es.tiered_skeletons(CPL_A)["symbol_unit"].digest for s in subs)
        assert all(es.is_substantial_subexpression(s.result) for s in subs)

    def test_comma_lists_are_excluded(self):
        subs = es.subexpressions(r"X_{ab} = F_{cd}(k, p, -p, q, -q, r, -r) + G_{e} H_{f}")
        assert all(not sub.text.startswith("k ,") for sub in subs)

    def test_largest_first(self):
        subs = es.subexpressions(PS_A)
        sizes = [s.result.core_token_count for s in subs]
        assert sizes == sorted(sizes, reverse=True)
