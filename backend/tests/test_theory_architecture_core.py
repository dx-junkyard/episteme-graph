"""理論の構成図（アイコン族の語彙と DTO 追加）のコアテスト。

設計: ``docs/features/theory_architecture_diagram_design.md`` §3 / §4。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import element_vocab  # noqa: E402
from core.theory_modules import build_theory_modules  # noqa: E402
from core.theory_modules import schema as tm_schema  # noqa: E402
from core.theory_modules.schema import (  # noqa: E402
    ICON_FAMILIES,
    ICON_FAMILY_OTHER,
    ICON_FAMILY_OTHER_LABEL,
    icon_family_catalog,
    icon_family_for_edge_type,
    icon_family_label,
)
from tests.guardrail_helpers import assert_source_does_not_import  # noqa: E402

FIXTURES = BACKEND / "tests" / "fixtures" / "theory_modules"
FAMILY_KEYS = {fam for fam, _verb in ICON_FAMILIES}
GENERIC_EDGE_TYPES = {"requires_review", "transforms"}


def _build(name: str) -> dict:
    fx = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return build_theory_modules(
        document_id=fx["document_id"], artifacts=fx["artifacts"], graph_json=fx["graph_json"],
    )


def _walk_display(value, path=""):
    """表示用の値（label / display_label で終わるキー）を列挙する。"""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and (key.endswith("label") or key == "visual_theory_object"):
                yield path + "." + key, item
            else:
                yield from _walk_display(item, path + "." + key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_display(item, f"{path}[{index}]")


def test_a_layer_edge_types_fall_into_families_or_other():
    from episteme_graph.agents.component_graph import schema as cg

    edge_types = {v[1] for v in cg.OPERATION_FULL_NAMES.values()}
    edge_types |= {v[1] for v in cg.OPERATION_PREFIX_FAMILIES.values()}
    unknown = {e for e in edge_types if e not in FAMILY_KEYS and e not in GENERIC_EDGE_TYPES}
    assert unknown == set(), f"A層に新しい族がある: {unknown}"
    for edge_type in edge_types:
        expected = edge_type if edge_type in FAMILY_KEYS else ICON_FAMILY_OTHER
        assert icon_family_for_edge_type(edge_type) == expected


def test_generic_and_unknown_edge_types_are_other():
    for value in ("requires_review", "transforms", "", None, "no_such_family"):
        assert icon_family_for_edge_type(value) == ICON_FAMILY_OTHER


def test_family_labels_come_from_element_vocab():
    for fam, verb in ICON_FAMILIES:
        label = icon_family_label(fam)
        assert label
        assert label == element_vocab.OPERATION_LABELS[verb]
    assert icon_family_label(ICON_FAMILY_OTHER) == ICON_FAMILY_OTHER_LABEL
    catalog = icon_family_catalog()
    assert [row["family"] for row in catalog] == [f for f, _ in ICON_FAMILIES] + [ICON_FAMILY_OTHER]
    assert all(row["label"] for row in catalog)


def test_dto_additions_on_tex_fixture():
    result = _build("arxiv_2407_01221v2_tex.json")
    assert result["available"] is True
    assert result["icon_families"] == icon_family_catalog()
    assert result["modules"]
    for module in result["modules"]:
        icons = module["process_icons"]
        assert icons
        families = [row["family"] for row in icons]
        assert len(families) == len(set(families))
        assert set(families) <= FAMILY_KEYS | {ICON_FAMILY_OTHER}
        assert all(row["label"] for row in icons)
        assert isinstance(module["visual_theory_object"], str)
        for member in module["members"]:
            assert member["family"] in FAMILY_KEYS | {ICON_FAMILY_OTHER}
    for sink in result["sinks"]:
        assert sink["family"] in FAMILY_KEYS | {ICON_FAMILY_OTHER}
        assert isinstance(sink["output_equations"], list)
        for item in sink["output_equations"]:
            assert set(item) == {"equation_id", "display_label"}
    for foundation in result["foundations"]:
        assert isinstance(foundation["latex_snippet"], str)
        assert isinstance(foundation["defined_symbols"], list)


def test_no_internal_ids_in_added_display_values():
    result = _build("arxiv_2407_01221v2_tex.json")
    for path, text in _walk_display(result):
        for token in ("eq_tex_", "eq_op_", "m2:"):
            assert token not in text, f"{path}: {text!r}"


def test_icon_families_returned_when_unavailable():
    result = _build("arxiv_2609_15375v1_pdf.json")
    assert result["available"] is False
    assert result["icon_families"] == icon_family_catalog()


def test_schema_is_pure():
    src = Path(tm_schema.__file__).read_text(encoding="utf-8")
    assert_source_does_not_import(src, ["fastapi", "sqlalchemy"], context="theory_modules/schema.py")


class TestPlainMathForCardLabels:
    """札のラベル（``visual_theory_object``）に出る崩れの回帰（設計書 §10 実装記録）。"""

    def test_fraction_is_opened_with_nested_braces(self):
        from core.theory_modules.schema import plain_math

        assert plain_math(r"$\frac{Z_2({\bm{k}}_1,{\bm{k}}_2)}{2!b_1}$") == "Z_2(k_1,k_2)/2!b_1"
        assert plain_math(r"$\frac{\frac{a}{b}}{c+d}$") == "(a/b)/(c+d)"

    def test_unbalanced_fraction_does_not_raise(self):
        from core.theory_modules.schema import plain_math

        assert "a" in plain_math(r"$\frac{a}{b$")

    def test_rightarrow_is_not_eaten_by_right_removal(self):
        from core.theory_modules.schema import plain_math

        text = plain_math(r"${\bm{k}}_1\rightarrow {\bm{p}}/R$")
        assert "→" in text and "arrow" not in text
        assert plain_math(r"$\left( a+b \right)$").replace(" ", "") == "(a+b)"

    def test_function_names_are_spaced(self):
        from core.theory_modules.schema import plain_math

        assert plain_math(r"$p\sin\theta\cos\phi$") == "p sin θ cos φ"


class TestPlainLabelsForCanvas:
    """キャンバス（プレーンテキスト）に出すラベルは ``$`` と LaTeX の命令名を含まない（設計書 §4）。"""

    def test_foundations_and_edges_carry_plain_labels(self):
        import json
        from pathlib import Path

        from core.theory_modules.builder import build_theory_modules

        fixture = json.loads(
            (Path(__file__).parent / "fixtures" / "theory_modules" / "arxiv_2407_01221v2_tex.json").read_text()
        )
        dto = build_theory_modules(
            document_id=fixture["document_id"], artifacts=fixture["artifacts"], graph_json=fixture["graph_json"]
        )
        assert dto["foundations"], "fixture は共通に使う式を持つ"
        for foundation in dto["foundations"]:
            assert "$" not in foundation["visual_label"]
            assert "\\" not in foundation["visual_label"]
        assert dto["edges"], "fixture は受け渡しを持つ"
        for edge in dto["edges"]:
            assert len(edge["visual_equation_labels"]) == len(edge["equation_labels"])
            for label in edge["visual_equation_labels"]:
                assert "$" not in label and "\\" not in label


# ---------------------------------------------------------------------------
# 構成図の改善ループ 第 1 周（headline / member_equations[].summary / stage_hints / sinks[].heading）
# ---------------------------------------------------------------------------


def test_stage_hints_keys_equal_a_layer_stages():
    from episteme_graph.agents.component_graph.schema import THEORY_STAGES

    assert {key for key, _ in tm_schema.STAGE_HINTS} == set(THEORY_STAGES)
    result = _build("arxiv_2407_01221v2_tex.json")
    assert result["stage_hints"] == dict(tm_schema.STAGE_HINTS)
    assert all(text.strip() for text in result["stage_hints"].values())
    assert set(result["stage_hints"]) <= set(element_vocab.THEORY_STAGE_LABELS)


def test_unavailable_payload_also_carries_stage_hints():
    result = build_theory_modules(document_id="x", artifacts={}, graph_json={})
    assert result["available"] is False
    assert set(result["stage_hints"]) == {key for key, _ in tm_schema.STAGE_HINTS}


def test_headline_and_summary_are_plain_and_free_of_internal_ids():
    from core.display_projection import INTERNAL_ID_TOKEN_RE

    result = _build("arxiv_2407_01221v2_tex.json")
    for module in result["modules"]:
        assert isinstance(module["headline"], str)
        assert "$" not in module["headline"]
        assert not INTERNAL_ID_TOKEN_RE.search(module["headline"])
        for item in module["member_equations"]:
            assert isinstance(item["summary"], str)
            assert "$" not in item["summary"]
            assert not INTERNAL_ID_TOKEN_RE.search(item["summary"])


def test_sinks_carry_a_fixed_heading():
    result = _build("arxiv_2407_01221v2_tex.json")
    for sink in result["sinks"]:
        assert sink["heading"] == tm_schema.SINK_HEADING


def test_unnumbered_prefix_is_not_in_module_dto_labels():
    result = _build("arxiv_2407_01221v2_tex.json")
    for path, text in _walk_display(result):
        if path.endswith("subtitle"):
            continue
        assert not text.startswith("番号なし: "), (path, text)
    from core.theory_modules.builder import _strip_unnumbered_prefix

    assert _strip_unnumbered_prefix("番号なし: $X$") == "$X$"
    assert _strip_unnumbered_prefix("番号なし") == "番号なし"
    assert _strip_unnumbered_prefix("式 (3)") == "式 (3)"


# ---------------------------------------------------------------------------
# 改善ループ 第 2 周（equation_explanations / headline_source / summary_source / canvas_math）
# ---------------------------------------------------------------------------


def _build_with(name: str, explanations=None) -> dict:
    fx = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return build_theory_modules(
        document_id=fx["document_id"], artifacts=fx["artifacts"], graph_json=fx["graph_json"],
        equation_explanations=explanations,
    )


def _representative_ids(result: dict) -> set[str]:
    ids: set[str] = set()
    for module in result["modules"]:
        for item in module["outputs"] + module["to_sink"] + module["member_equations"]:
            ids.add(item["equation_id"])
    return ids


def test_canvas_math_replaces_scripts_only_when_all_convertible():
    from core.theory_modules.schema import canvas_math

    assert canvas_math("Z_2(k_1,k_2)") == "Z₂(k₁,k₂)"
    assert canvas_math("σ_0^2(R)") == "σ₀²(R)"
    assert canvas_math("S^(a)_g") == "S^(a)_g"  # 置き換え不能（_g）なので崩さない
    assert canvas_math("x_12") == "x_12"  # 複数桁は曖昧なので置き換えない
    assert canvas_math("[b] X_{1}") == "X₁"  # 配置指定の残骸は落とす
    from core.theory_modules.schema import plain_math

    assert plain_math("Z_2") == "Z_2"  # plain_math は変えない


def test_visual_fields_use_canvas_math_without_raw_scripts():
    result = _build("arxiv_2407_01221v2_tex.json")
    for module in result["modules"]:
        assert module["visual_theory_object"] == tm_schema.canvas_math(module["theory_object"])
    for sink in result["sinks"]:
        assert sink["visual_label"] == tm_schema.canvas_math(sink["visual_label"])
        assert "visual_outputs" in sink


def test_explanation_first_sentence_becomes_headline_and_lead_is_dropped():
    base = _build("arxiv_2407_01221v2_tex.json")
    ids = sorted(_representative_ids(base))
    explanations = {
        eq: {
            "body": "この式は、物質密度コントラストを線形密度モードの積で展開する出発点です。二文目は出さない。",
            "status": "candidate",
        }
        for eq in ids
    }
    result = _build_with("arxiv_2407_01221v2_tex.json", explanations)
    with_headline = [m for m in result["modules"] if m["headline"]]
    assert with_headline
    for module in with_headline:
        assert module["headline_source"] == "explanation"
        assert module["headline"] == "物質密度コントラストを線形密度モードの積で展開する出発点です。"
        assert "二文目" not in module["headline"]
    for module in result["modules"]:
        for item in module["member_equations"]:
            assert item["summary_source"] == "explanation"
            assert not item["summary"].startswith("この式は、")


def test_other_lead_phrases_are_dropped():
    from core.theory_modules.builder import _first_sentence

    for lead in ("この式は、", "この式群は、", "この式では、", "ここでは、"):
        assert _first_sentence(lead + "Aを定める。続き") == "Aを定める。"
    assert _first_sentence("Bを求める") == "Bを求める"


def test_without_explanations_headline_falls_back_to_english_summary_or_empty():
    result = _build("arxiv_2407_01221v2_tex.json")
    for module in result["modules"]:
        assert module["headline_source"] in ("summary", "")
        assert bool(module["headline"]) == bool(module["headline_source"])
        for item in module["member_equations"]:
            assert item["summary_source"] in ("summary", "")


def test_explanation_with_internal_id_is_not_used():
    base = _build("arxiv_2407_01221v2_tex.json")
    ids = sorted(_representative_ids(base))
    bad = {eq: {"body": "この式は、eq_tex_b16 を使う。", "status": "candidate"} for eq in ids}
    result = _build_with("arxiv_2407_01221v2_tex.json", bad)
    for module in result["modules"]:
        assert module["headline_source"] != "explanation"


def test_bus_and_sink_headlines_are_japanese_explanations_only():
    base = _build("arxiv_2407_01221v2_tex.json")
    eq_ids = set()
    for foundation in base["foundations"]:
        eq_ids.add(foundation["equation_id"])
    for sink in base["sinks"]:
        eq_ids.update(item["equation_id"] for item in sink["output_equations"])
    # 説明が無ければ空（英語要約へ落とさない）
    for row in base["foundations"] + base["sinks"]:
        assert row["headline"] == "" and row["headline_source"] == ""
    explanations = {eq: {"body": "ここでは、Aを定める。続き。", "status": "candidate"} for eq in eq_ids}
    result = _build_with("arxiv_2407_01221v2_tex.json", explanations)
    for row in result["foundations"] + result["sinks"]:
        assert row["headline"] == "Aを定める。"
        assert row["headline_source"] == "explanation"


# ---------------------------------------------------------------------------
# §13 IC1 / IC3 のサーバ側: primary_family と icon_groups
# ---------------------------------------------------------------------------


def test_every_family_is_in_exactly_one_group_or_other():
    seen: dict[str, str] = {}
    for group, label, families in tm_schema.ICON_GROUPS:
        assert label
        for family in families:
            assert family not in seen, f"{family} が 2 つの系統に入っている"
            seen[family] = group
    assert set(seen) == FAMILY_KEYS, "全族がちょうど 1 つの系統に入る（other は入れない）"
    for family in FAMILY_KEYS:
        assert tm_schema.icon_group_for_family(family) == seen[family]
    assert tm_schema.icon_group_for_family(ICON_FAMILY_OTHER) is None
    assert tm_schema.icon_group_for_family("no_such_family") is None


def test_icon_group_catalog_shape_and_order():
    catalog = tm_schema.icon_group_catalog()
    assert [row["group"] for row in catalog] == ["place", "transform", "reduce", "check"]
    assert catalog[0]["families"] == ["defines", "constructs"]
    assert catalog[3]["families"] == ["constrains", "diagnoses", "compares"]
    assert all(set(row) == {"group", "label", "families"} for row in catalog)


def test_primary_family_most_common_then_first_seen():
    pf = tm_schema.primary_family_of
    assert pf(["derives", "solves", "derives"]) == "derives"
    assert pf(["solves", "derives"]) == "solves"  # 同数は成員の順で早い方
    assert pf(["other", "other", "solves"]) == "solves"  # other は数えない
    assert pf(["other", "other"]) == ICON_FAMILY_OTHER
    assert pf([]) == ICON_FAMILY_OTHER


def test_dto_carries_primary_family_and_icon_groups():
    result = _build("arxiv_2407_01221v2_tex.json")
    assert result["icon_groups"] == tm_schema.icon_group_catalog()
    for module in result["modules"]:
        families = [m["family"] for m in module["members"]]
        assert module["primary_family"] == tm_schema.primary_family_of(families)
        assert module["primary_family"] in FAMILY_KEYS | {ICON_FAMILY_OTHER}
    for sink in result["sinks"]:
        assert sink["primary_family"] == sink["family"]


def test_icon_groups_returned_when_unavailable():
    result = _build("arxiv_2609_15375v1_pdf.json")
    assert result["icon_groups"] == tm_schema.icon_group_catalog()
