"""論文の図解（PV層）— schema の正本・見本 fixture・表示投影の素通しを固定する。

設計: ``docs/features/paper_visual_explainer_design.md`` §4・§8・§9.3。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import display_projection  # noqa: E402
from core.visual_explainer import schema  # noqa: E402

FIXTURE = BACKEND / "tests" / "fixtures" / "visual_explainer" / "arxiv_2407_01221_plates.json"
SAMPLE_HTML = ROOT / "docs" / "features" / "samples" / "paper_visual_explainer_2407_01221.html"
SAMPLE_NARRATION = ROOT / "docs" / "features" / "samples" / "paper_visual_explainer_2407_01221_narration.json"


def _fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 語彙・上限
# ---------------------------------------------------------------------------


class TestVocabulary:
    def test_plate_types(self):
        assert schema.TEXT_PLATE_TYPES == ("glance", "chain", "lanes", "comparison", "range", "premises")
        assert schema.PICTURE_PLATE_TYPES == (
            "scene", "peaks", "plane_regions", "elimination", "scatter_pair", "dist_shape",
            "curve_window", "fraction_bars", "inflow", "rescaled_ruler", "mix_separate", "scale_layers",
            "curved_space", "expanding_grid", "structure_web", "sightline_distortion", "point_tuples",
            "nested_zoom", "sky_shells", "clump_anatomy", "worldlines", "mesh_scales", "fluid_response",
            "structure_growth", "field_map", "question_fork",
            "particle_decay", "collision_event", "apparatus", "landscape_surface", "projection_shadow",
            "model_knobs",
        )
        assert schema.OBJECT_IMAGE_PLATE_TYPES == schema.SPACE_PLATE_TYPES + schema.MATTER_PLATE_TYPES
        assert len(schema.OBJECT_IMAGE_PLATE_TYPES) == 20
        assert set(schema.STAGE_ALTERNATIVE_PLATE_TYPES) <= set(schema.OBJECT_IMAGE_PLATE_TYPES)
        assert schema.PLATE_TYPES == schema.TEXT_PLATE_TYPES + schema.PICTURE_PLATE_TYPES
        assert set(schema.SPEC_MODELS) == set(schema.PLATE_TYPES)
        import typing

        assert set(typing.get_args(schema.PlateType)) == set(schema.PLATE_TYPES)

    def test_sections(self):
        assert schema.PLATE_SECTIONS == ("stage", "term", "question", "mechanism", "result", "limits", "summary")
        import typing

        assert typing.get_args(schema.PlateSection) == schema.PLATE_SECTIONS
        assert schema.default_section("glance") == "summary"
        assert schema.default_section("premises") == "limits"
        assert schema.default_section("scene") == "stage"
        assert schema.default_section("peaks") == "mechanism"
        assert schema.default_section("chain") == "mechanism"

    def test_roles_and_finding_kinds(self):
        assert schema.PLATE_ROLES == ("target", "nuisance", "observable", "neutral")
        assert schema.FINDING_KINDS == (
            "error", "overstatement", "unsupported", "omission", "general_error", "clarity"
        )

    def test_labels_cover_the_vocabularies(self):
        from core import label_vocab

        assert tuple(label_vocab.PLATE_ROLE_LABELS) == schema.PLATE_ROLES
        assert label_vocab.PLATE_ROLE_LABELS["neutral"] == ""
        assert tuple(label_vocab.PLATE_FINDING_KIND_LABELS) == schema.FINDING_KINDS

    def test_role_matches_element_explanations(self):
        from core.element_explanations import ROLE_VISUAL_PLATE, ROLES

        assert schema.ROLE == ROLE_VISUAL_PLATE
        assert ROLE_VISUAL_PLATE in ROLES

    def test_limits(self):
        assert schema.TITLE_MAX_CHARS == 40
        assert schema.GLANCE_FIELD_MAX_CHARS == 120
        assert schema.CAPTION_MAX_CHARS == 400
        assert schema.NARRATION_MAX_CHARS == 600
        assert (schema.CHAIN_NODES_MIN, schema.CHAIN_NODES_MAX) == (3, 6)
        assert (schema.LANES_MIN, schema.LANES_MAX) == (1, 3)
        assert (schema.PREMISES_MIN, schema.PREMISES_MAX) == (2, 6)
        assert schema.SOURCES_MAX_PER_PLATE == 4
        assert schema.SPEC_KEY == "plate_spec"

    def test_default_max_plates_matches_config(self):
        from core.config import Settings

        assert Settings.model_fields["visual_explainer_max_plates"].default == schema.DEFAULT_MAX_PLATES

    def test_schema_is_framework_free(self):
        src = (BACKEND / "core" / "visual_explainer" / "schema.py").read_text(encoding="utf-8")
        for banned in ("fastapi", "sqlalchemy", "core.llm"):
            assert not re.search(rf"^\s*(from|import)\s+{re.escape(banned)}\b", src, re.M), banned


class TestCoreDoesNotImportFastAPI:
    def test_package_is_fastapi_free(self):
        for path in (BACKEND / "core" / "visual_explainer").glob("*.py"):
            src = path.read_text(encoding="utf-8")
            assert not re.search(r"^\s*(from|import)\s+fastapi\b", src, re.M), path.name


# ---------------------------------------------------------------------------
# 禁止キー（表示投影）とフィールド名
# ---------------------------------------------------------------------------


class TestForbiddenKeyNames:
    def test_forbidden_set_comes_from_display_projection(self):
        assert display_projection.FORBIDDEN_KEYS_LEARNER <= schema.SPEC_FORBIDDEN_KEY_NAMES
        assert display_projection.FORBIDDEN_KEYS_TEACHER <= schema.SPEC_FORBIDDEN_KEY_NAMES

    def test_no_model_field_uses_a_forbidden_key(self):
        names = schema.iter_field_names()
        assert {"nodes", "lanes", "columns", "axes", "items", "question"} <= names
        clash = names & schema.SPEC_FORBIDDEN_KEY_NAMES
        assert not clash, f"仕様のフィールド名が表示投影の禁止キーに当たる: {sorted(clash)}"

    def test_evidence_keys_avoid_forbidden_keys(self):
        clash = (set(schema.EVIDENCE_KEYS) | set(schema.FLAG_KEYS)) & schema.SPEC_FORBIDDEN_KEY_NAMES
        assert not clash


# ---------------------------------------------------------------------------
# validate_spec
# ---------------------------------------------------------------------------


class TestValidateSpec:
    def test_unknown_type_is_value_error(self):
        with pytest.raises(ValueError):
            schema.validate_spec("paper_figure", {})

    def test_unknown_key_is_rejected(self):
        with pytest.raises(ValueError):
            schema.validate_spec("glance", {"question": "q", "approach": "a", "finding": "f", "extra": 1})

    def test_glance_field_limit(self):
        with pytest.raises(ValueError):
            schema.validate_spec("glance", {"question": "あ" * 121, "approach": "a", "finding": "f"})

    def test_chain_node_count(self):
        node = {"role": "neutral", "tag": "", "name": "x", "line": ""}
        with pytest.raises(ValueError):
            schema.validate_spec("chain", {"nodes": [node, node]})
        with pytest.raises(ValueError):
            schema.validate_spec("chain", {"nodes": [node] * 7})
        schema.validate_spec("chain", {"nodes": [node] * 3})

    def test_role_vocabulary_is_closed(self):
        with pytest.raises(ValueError):
            schema.validate_spec(
                "chain", {"nodes": [{"role": "bias", "tag": "", "name": "x", "line": ""}] * 3}
            )

    def test_lane_steps_must_sit_between_cells(self):
        lane = {
            "name": "L",
            "cells": [
                {"label": "a", "tiles": [{"text": "x", "role": "neutral"}]},
                {"label": "b", "tiles": [{"text": "y", "role": "neutral"}]},
            ],
            "steps": [],
            "result": {"text": "r"},
        }
        with pytest.raises(ValueError):
            schema.validate_spec("lanes", {"lanes": [lane]})
        lane["steps"] = ["解く"]
        schema.validate_spec("lanes", {"lanes": [lane]})

    def test_lanes_formula_requires_conditions(self):
        lane = {
            "name": "L",
            "cells": [{"label": "a", "tiles": [{"text": "x", "role": "neutral"}]}],
            "steps": [],
            "result": {"text": "r"},
        }
        with pytest.raises(ValueError):
            schema.validate_spec(
                "lanes", {"lanes": [lane], "formula": {"label": "", "latex": "a=b", "conditions": ""}}
            )

    def test_comparison_row_width(self):
        spec = {
            "columns": [{"latex": "a"}, {"latex": "b"}],
            "rows": [{"name": "r", "cells": [{"kind": "fixed", "text": "1"}]}],
            "free_label": "ずれうる",
        }
        with pytest.raises(ValueError):
            schema.validate_spec("comparison", spec)

    def test_range_requires_conditions(self):
        spec = {
            "axes": [{"symbol": "x", "low": 0, "high": 1}],
            "box": {"x": [0.2, 0.4]},
            "conditions": [],
        }
        with pytest.raises(ValueError):
            schema.validate_spec("range", spec)
        spec["conditions"] = [{"term": "条件", "text": "t"}]
        schema.validate_spec("range", spec)

    def test_premises_item_count(self):
        with pytest.raises(ValueError):
            schema.validate_spec("premises", {"items": [{"title": "a", "line": "b"}]})

    def test_llm_draft_uses_handles(self):
        draft = schema.PlateDraftLLM.model_validate(
            {"plate_type": "glance", "title": "t", "spec": {}, "source_handles": ["S1"], "evidence_quotes": []}
        )
        assert draft.source_handles == ["S1"]
        with pytest.raises(ValueError):
            schema.PlateDraftLLM.model_validate(
                {"plate_type": "glance", "title": "t", "spec": {}, "sources": []}
            )

    def test_review_finding_kind_is_closed(self):
        schema.ReviewFinding.model_validate({"kind": "overstatement", "plate_order": 2})
        with pytest.raises(ValueError):
            schema.ReviewFinding.model_validate({"kind": "typo"})


# ---------------------------------------------------------------------------
# 見本の fixture（arXiv:2407.01221）
# ---------------------------------------------------------------------------


class TestSampleFixture:
    def test_six_plates_in_sample_order(self):
        plates = _fixture()["plates"]
        assert [p["plate_type"] for p in plates] == list(schema.TEXT_PLATE_TYPES)
        assert [p["order"] for p in plates] == list(range(6))

    def test_every_plate_validates(self):
        for plate in _fixture()["plates"]:
            schema.validate_spec(plate["plate_type"], plate["spec"])
            schema.PlateDraft.model_validate(
                {k: plate[k] for k in ("plate_type", "title", "spec", "caption", "narration", "sources", "notes")}
            )

    def test_narration_is_copied_verbatim(self):
        narration = json.loads(SAMPLE_NARRATION.read_text(encoding="utf-8"))
        plates = _fixture()["plates"]
        assert [p["narration"] for p in plates] == [n["text"] for n in narration]

    def test_titles_are_the_sample_headings(self):
        html = SAMPLE_HTML.read_text(encoding="utf-8")
        for plate in _fixture()["plates"]:
            assert plate["title"] in html

    def test_paper_numbers_are_unchanged(self):
        blob = json.dumps(_fixture(), ensure_ascii=False)
        html = SAMPLE_HTML.read_text(encoding="utf-8")
        for number in ("0.92", "1.08", "0.62", "1.41", "17.26", "18.93", "3.542"):
            assert number in blob and number in html, number
        rng = _fixture()["plates"][4]["spec"]
        assert rng["box"] == {"x": [0.92, 1.08], "y": [0.62, 1.41]}
        assert (rng["axes"][0]["low"], rng["axes"][0]["high"]) == (0.8, 1.2)
        assert (rng["axes"][1]["low"], rng["axes"][1]["high"]) == (0, 2)
        table = _fixture()["plates"][3]["spec"]
        gr = [c["text"] for c in table["rows"][0]["cells"]]
        assert gr == ["1", "1", "1", "1", "1", "1", "0", "0", "0"]
        formula = _fixture()["plates"][2]["spec"]["formula"]
        for number in ("17.26", "18.93", "3.542"):
            assert number in formula["latex"]
        assert formula["conditions"]

    def test_sources_carry_section_titles(self):
        plates = _fixture()["plates"]
        assert [s["section_title"] for s in plates[1]["sources"]] == [
            "Evolution of the matter density fluctuation",
            "Bias model",
            "Skewness and kurtosis parameters",
        ]
        assert [s["section_title"] for s in plates[4]["sources"]] == ["Consistency relations", "Conclusion"]


# ---------------------------------------------------------------------------
# 表示投影は plate_spec を素通しにする（§9.3）
# ---------------------------------------------------------------------------


class TestProjectionLeavesSpecVerbatim:
    def test_plate_spec_is_a_verbatim_key(self):
        assert schema.SPEC_KEY in display_projection.VERBATIM_KEYS

    def test_latex_and_numbers_survive_learner_projection(self):
        spec = {
            "nodes": [
                {"role": "neutral", "tag": "段", "name": "$x_{step_1}$", "line": "$\\kappa$ と node_2 と eq_blk_3"},
                {"role": "target", "tag": "", "name": "$\\beta_{K^2}$", "line": "0.92 ≲ κ ≲ 1.08"},
                {"role": "observable", "tag": "", "name": "$S^{(0)}$", "line": "-17.26 と 3.542"},
            ]
        }
        payload = {"plates": [{"title": "t", schema.SPEC_KEY: spec}]}
        projected = display_projection.project_for_learner(payload)
        assert projected["plates"][0][schema.SPEC_KEY] == spec

    def test_fixture_specs_survive_learner_projection(self):
        for plate in _fixture()["plates"]:
            payload = {schema.SPEC_KEY: plate["spec"]}
            assert display_projection.project_for_learner(payload)[schema.SPEC_KEY] == plate["spec"]

    def test_forbidden_keys_are_still_dropped_inside_spec(self):
        payload = {schema.SPEC_KEY: {"name": "$x_{step_1}$", "confidence": 0.9, "nested": [{"score": 1, "t": "eq_blk_1"}]}}
        projected = display_projection.project_for_learner(payload)[schema.SPEC_KEY]
        assert projected == {"name": "$x_{step_1}$", "nested": [{"t": "eq_blk_1"}]}

    def test_strings_outside_the_spec_are_still_projected(self):
        payload = {"title": "eq_blk_12 の説明", schema.SPEC_KEY: {"name": "eq_blk_12"}}
        projected = display_projection.project_for_learner(payload)
        assert "eq_blk_12" not in projected["title"]
        assert projected[schema.SPEC_KEY]["name"] == "eq_blk_12"


class TestWireSchema:
    """LLM に渡す出力スキーマは閉じている（strict な構造化出力が自由な dict を拒否するため）。"""

    @staticmethod
    def _walk(node):
        if isinstance(node, dict):
            yield node
            for value in node.values():
                yield from TestWireSchema._walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from TestWireSchema._walk(value)

    def test_every_object_is_closed_and_unconstrained(self):
        for model in (schema.PlatesLLMWire, schema.ReviewLLMWire):
            js = model.model_json_schema()
            for node in self._walk(js):
                if node.get("type") == "object":
                    assert node.get("additionalProperties") is False, node.get("title")
                    assert "properties" in node, node.get("title")
                for key in ("minLength", "maxLength", "minItems", "maxItems"):
                    assert key not in node

    def test_wire_spec_covers_every_plate_type(self):
        spec_field = schema.PlateDraftLLMWire.model_fields["spec"].annotation
        names = {m.__name__ for m in spec_field.__args__}
        assert names == {m.__name__ + "Wire" for m in schema.SPEC_MODELS.values()}

    def test_wire_output_round_trips_to_the_strict_spec(self):
        wire = schema.PlateDraftLLMWire.model_validate(
            {
                "plate_type": "glance",
                "title": "t",
                "section": "summary",
                "spec": {"question": "q", "approach": "a", "finding": "f"},
            }
        )
        dumped = wire.model_dump()
        assert schema.validate_spec("glance", dumped["spec"]).question == "q"

    def test_builder_and_verify_send_the_wire_models(self):
        import inspect

        from core.visual_explainer import builder, verify

        assert "schema.PlatesLLMWire" in inspect.getsource(builder)
        assert "schema.ReviewLLMWire" in inspect.getsource(verify)
