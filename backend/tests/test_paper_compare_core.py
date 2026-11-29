"""2 本の論文を並べて比べる — core の純関数（paper_pair_compare_design.md §5）。DB に触れない。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.display_projection import FORBIDDEN_KEYS_TEACHER  # noqa: E402
from core.library import equation_skeleton as es  # noqa: E402
from core.paper_compare import compare, schema  # noqa: E402
from core.paper_compare.compare import Side, case_signature, compare_sides, symbol_entry  # noqa: E402


def _eq(doc, eq_id, latex, defined=(), used=()):
    tiers = es.tiered_skeletons(latex)
    return {
        "document_id": doc, "equation_id": eq_id, "latex": latex, "plain_text": "", "label": "",
        "defined_symbol": "", "skeleton": tiers["skeleton"], "tiers": tiers,
        "substantial": es.is_substantial(tiers["skeleton"]),
        "generic_whole": es.is_generic_equation(latex),
        "display_label": f"番号なし: ${latex[:10]}$", "section_title": "2 節",
        "defined_all": list(defined), "used_all": list(used), "reconstructed": False,
    }


A_LAT = r"G_{2}(\phi, X) = \frac{W(\phi)}{\phi} \nabla^{\alpha} \phi \nabla_{\alpha} \phi - V(\phi)"
B_LAT = r"K(\psi, Y) = \frac{U(\psi)}{\psi} \nabla^{\beta} \psi \nabla_{\beta} \psi - Q(\psi)"


def _sides():
    a = Side("A", "論文 A", equations=[
        _eq("A", "eq_a1", A_LAT, defined=["G_2"]),
        _eq("A", "eq_a2", r"\rho' + 3 \mathcal{H} \rho = 0"),
    ])
    b = Side("B", "論文 B", equations=[_eq("B", "eq_b1", B_LAT, defined=["K"])])
    a.symbols = [s for s in (
        symbol_entry(r"\Pi^{[n]}_{ij}", definitions=["recursive tensor"]),
        symbol_entry("k"),
        symbol_entry(r"\mathcal{S}", definitions=["action"]),
    ) if s]
    b.symbols = [s for s in (
        symbol_entry(r"\Pi^{[n]}_{ij}", definitions=["operator basis"]),
        symbol_entry("k"),
        symbol_entry("s", definitions=["shorthand"]),
    ) if s]
    a.modules = [
        {"module_key": "ma", "theory_object": "$G_2$", "process_verbs": ["定義"],
         "member_equations": [{"equation_id": "eq_a1"}], "output_symbols": ["G_2"], "outputs": [], "foundation": []},
        {"module_key": "ma2", "theory_object": r"$\theta$", "process_verbs": ["定義"],
         "member_equations": [{"equation_id": "eq_a2"}], "output_symbols": [r"\theta"], "outputs": [], "foundation": []},
    ]
    b.modules = [
        {"module_key": "mb", "theory_object": "$K$", "process_verbs": ["定義"],
         "member_equations": [{"equation_id": "eq_b1"}], "output_symbols": [r"\theta"], "outputs": [], "foundation": []},
    ]
    return a, b


def _walk_keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk_keys(v)


def test_equation_shape_match_with_symbol_map():
    a, b = _sides()
    dto = compare_sides(a, b)
    both = dto["equations"]["both"]
    assert len(both) == 1 and both[0]["a"]["equation_id"] == "eq_a1"
    assert both[0]["b"][0]["equation_id"] == "eq_b1"
    rows = both[0]["b"][0]["symbol_map"]
    assert {"a": "G", "b": "K", "same": False} in rows or any(r["a"] != r["b"] for r in rows)
    assert [e["equation_id"] for e in dto["equations"]["a_only"]] == ["eq_a2"]
    assert dto["equations"]["b_only"] == []


def test_symbols_case_sensitive_and_generic_folded():
    a, b = _sides()
    sym = compare_sides(a, b)["symbols"]
    names = [it["a"]["symbol"] for it in sym["both"]]
    assert any("Pi" in n for n in names)
    assert all(it["relation"] != schema.SYMBOL_SAME_DEFINITION_FORM for it in sym["both"])
    # \mathcal{S} と s は照合キーが同じでも別の記号（大文字小文字）
    assert not any(n in ("s", r"\mathcal{S}") for n in names)
    assert [g["symbol"] for g in sym["generic"]] == ["k"]
    assert case_signature(r"\mathcal{S}") != case_signature("s")
    assert case_signature(r"\alpha_{\rm B}") == case_signature(r"\alpha_B")


def test_procedure_needs_equation_or_specific_symbol():
    a, b = _sides()
    proc = compare_sides(a, b)["procedures"]
    pairs = [(it["a"]["module_key"], it["b"]["module_key"]) for it in proc["both"]]
    assert pairs == [("ma", "mb")]  # 式の一致あり
    assert proc["both"][0]["basis"][0]["kind"] == schema.BASIS_EQUATION
    # θ だけを共有するモジュールは組にならない（裸のギリシャ文字 1 字・PC6）
    assert [m["module_key"] for m in proc["a_only"]] == ["ma2"]


def test_no_modules_fact_and_no_numbers():
    a, b = _sides()
    b.modules = None
    dto = compare_sides(a, b)
    assert any("理論モジュール" in f for f in dto["procedures"]["facts"])
    assert not (set(_walk_keys(dto)) & set(FORBIDDEN_KEYS_TEACHER))
    assert schema.FACT_CLOSED_WORLD in dto["facts"]


def test_library_confirmed_vs_candidate_and_proximity_hidden():
    a, b = _sides()
    rows = [
        {"entry_id": "e1", "document_id": "A", "element_type": "equation", "element_id": "eq_a1",
         "link_status": "confirmed", "name": "作用", "entry_type": "equation", "review_status": "confirmed",
         "mapping_justification": "skeleton_match", "link_justification": "skeleton_match"},
        {"entry_id": "e1", "document_id": "B", "element_type": "equation", "element_id": "eq_b1",
         "link_status": "confirmed", "name": "作用", "entry_type": "equation", "review_status": "confirmed",
         "mapping_justification": "skeleton_match", "link_justification": "skeleton_match"},
        {"entry_id": "e2", "document_id": "A", "element_type": "theory_component", "element_id": "c1",
         "link_status": "candidate", "name": "近いだけ", "entry_type": "theory", "review_status": "candidate",
         "mapping_justification": "vector_similarity", "link_justification": "vector_similarity"},
        {"entry_id": "e2", "document_id": "B", "element_type": "theory_component", "element_id": "c2",
         "link_status": "candidate", "name": "近いだけ", "entry_type": "theory", "review_status": "candidate",
         "mapping_justification": "vector_similarity", "link_justification": "vector_similarity"},
    ]
    labels = {("equation", "A", "eq_a1"): "式 (1)", ("equation", "B", "eq_b1"): "式 (3)"}
    dto = compare_sides(a, b, link_rows=rows, element_labels=labels)
    lib = dto["library"]
    assert [x["name"] for x in lib["confirmed"]] == ["作用"]
    assert lib["candidate"] == [] and lib["facts"]
    assert dto["equations"]["both"][0]["b"][0]["library_entry"]["name"] == "作用"


def test_same_document_unavailable():
    from core.paper_compare import build_paper_comparison

    assert build_paper_comparison("x", "x")["available"] is False


def test_helpers_are_deterministic():
    assert compare.is_specific_symbol_key(r"pi[n]ij")
    assert not compare.is_specific_symbol_key("theta")
    assert not compare.is_specific_symbol_key("k")


def test_definition_judgment_worded_differently_vs_conflict():
    from core.paper_compare.compare import definitions_conflict, display_symbol, informative_definition

    # 断片は定義の文として数えない
    assert informative_definition("while the rest are:") == ""
    assert informative_definition("where, to very good approximation,") == ""
    assert informative_definition(r"$f\equiv d\log D/d\log a$")
    # 式を含む側があるなら食い違いとは言わない（実物: f の成長率）
    assert not definitions_conflict(r"$f\equiv d\log D/d\log a$", "where $f$ is the linear growth rate")
    a = symbol_entry(r"\Pi^{[n]}_{ij}", definitions=["The equation recursively defines the tensor building blocks of the Eulerian bias basis."])
    b = symbol_entry(r"\Pi^{[n]}_{ij}", definitions=["Each order together constitute the full set of local operators long-wavelength responses depend on."])
    sa, sb = Side("A", "A", symbols=[a]), Side("B", "B", symbols=[b])
    rel = compare.compare_symbols(sa, sb)["both"][0]["relation"]
    assert rel == schema.SYMBOL_DEFINITIONS_WORDED_DIFFERENTLY  # 具体的な記号は語が重ならないだけで別物と言わない
    assert display_symbol("Π^[n]_ij") == "Π^{[n]}_{ij}"
    assert display_symbol("Π^[n]_ij", [r"\Pi^{[n]}_{ij}"]) == r"\Pi^{[n]}_{ij}"


def test_items_carry_paper_addresses():
    a, b = _sides()
    dto = compare_sides(a, b)
    assert "section_id" in dto["equations"]["both"][0]["a"]
    assert "equation_id" in dto["procedures"]["both"][0]["a"]
    assert all("equation_id" in it["a"] for it in dto["symbols"]["both"])
