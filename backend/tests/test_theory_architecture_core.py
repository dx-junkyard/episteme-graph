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
