"""論文の図解 v2/v3（初学者に伝わる絵・対象の像）— 絵の型 28 種・構成（section）・一般的な説明（general_note）。

正本は v2 の契約（backend と renderer の共通）と ``docs/features/paper_visual_explainer_design.md``。
schema・targets・validator・projection・prompt・direction の v2 の振る舞いを固定する。
"""

from __future__ import annotations

import copy

import pytest

from tests.visual_explainer_testkit import (
    load_picture_plates,
    picture_drafts,
    sample_drafts,
    sample_material,
    tiny_material,
)

from core import display_projection  # noqa: E402
from core.label_vocab import (  # noqa: E402
    PLATE_FINDING_KIND_LABELS,
    PLATE_GENERAL_NOTE_LABEL,
    PLATE_SCHEMATIC_NOTICE,
    PLATE_SECTION_LABELS,
    PLATE_TYPE_LABELS,
)
from core.visual_explainer import builder, direction, projection, prompt, schema, targets, verify  # noqa: E402
from core.visual_explainer.validator import (  # noqa: E402
    count_picture_plates,
    general_note_ok,
    validate_plates,
)


def _by_type() -> dict[str, dict]:
    return {p["plate_type"]: p for p in load_picture_plates()}


def _draft(plate_type: str, material: dict, **overrides) -> dict:
    draft = copy.deepcopy(picture_drafts(material, (plate_type,))[0])
    draft.update(overrides)
    return draft


def _ci(plates):
    """構成の検査（まとめが無い・分かれ道が無い、は図 1〜数枚の小さな例では常に立つので、それを見るテスト以外では除く）。"""
    from core.visual_explainer.validator import (
        COMPOSITION_QUESTION_FORK_MISSING,
        COMPOSITION_SUMMARY_MISSING,
        composition_issues,
    )

    skip = {COMPOSITION_SUMMARY_MISSING, COMPOSITION_QUESTION_FORK_MISSING}
    return [i for i in composition_issues(plates) if i not in skip]


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class TestSchema:
    def test_fixture_covers_every_picture_type_and_validates(self):
        plates = load_picture_plates()
        assert sorted(p["plate_type"] for p in plates) == sorted(schema.PICTURE_PLATE_TYPES)
        for plate in plates:
            assert set(plate) == {"plate_type", "section", "title", "spec", "narration", "general_note", "caption"}
            assert plate["section"] in schema.PLATE_SECTIONS
            schema.validate_spec(plate["plate_type"], plate["spec"])
            schema.PlateDraft.model_validate(plate)
            assert len(plate["narration"]) <= schema.NARRATION_MAX_CHARS
            assert general_note_ok(plate["general_note"])

    def test_picture_types_are_in_the_vocabulary_and_labels(self):
        assert set(schema.PICTURE_PLATE_TYPES) <= set(schema.PLATE_TYPES)
        # ラベル表は保存できる型・区画（閉じた部品の型 + 自由描画 / 本体の区画 + 特有の概念）を覆う。
        assert tuple(PLATE_TYPE_LABELS) == schema.STORED_PLATE_TYPES
        assert all(PLATE_TYPE_LABELS[t] for t in schema.STORED_PLATE_TYPES)
        assert tuple(PLATE_SECTION_LABELS) == schema.STORED_PLATE_SECTIONS
        # 本体の生成の語彙には自由描画と特有の概念を入れない（concepts.py だけが作る）。
        assert "freeform" not in schema.PLATE_TYPES and "concept" not in schema.PLATE_SECTIONS
        assert tuple(PLATE_FINDING_KIND_LABELS) == schema.FINDING_KINDS
        assert schema.is_picture_type("scene") and not schema.is_picture_type("glance")

    def test_each_picture_model_has_a_one_line_purpose(self):
        for plate_type in schema.PICTURE_PLATE_TYPES:
            doc = (schema.SPEC_MODELS[plate_type].__doc__ or "").strip()
            assert doc and len(doc.splitlines()[0]) > 8, plate_type

    def test_no_field_name_is_a_forbidden_projection_key(self):
        names = set()
        for plate_type in schema.PICTURE_PLATE_TYPES:
            names |= schema.iter_field_names(schema.SPEC_MODELS[plate_type])
        assert {"value", "value_text", "items", "peaks", "regions", "tokens"} <= names
        assert not (names & schema.SPEC_FORBIDDEN_KEY_NAMES)
        assert not ({"section", "general_note"} & schema.SPEC_FORBIDDEN_KEY_NAMES)

    def test_elimination_needs_a_kept_token(self):
        spec = copy.deepcopy(_by_type()["elimination"]["spec"])
        for token in spec["tokens"]:
            token["fate"] = "eliminated"
        with pytest.raises(ValueError):
            schema.validate_spec("elimination", spec)

    def test_fraction_bars_value_range_and_conditions(self):
        spec = copy.deepcopy(_by_type()["fraction_bars"]["spec"])
        bad = copy.deepcopy(spec)
        bad["bars"][0]["value"] = 120
        with pytest.raises(ValueError):
            schema.validate_spec("fraction_bars", bad)
        bad = copy.deepcopy(spec)
        bad["conditions"] = []
        with pytest.raises(ValueError):
            schema.validate_spec("fraction_bars", bad)
        bad = copy.deepcopy(spec)
        bad["conditions"] = ["  "]
        with pytest.raises(ValueError):
            schema.validate_spec("fraction_bars", bad)

    def test_counts_and_closed_vocabularies(self):
        scene = copy.deepcopy(_by_type()["scene"]["spec"])
        scene["items"] = scene["items"][:2]
        with pytest.raises(ValueError):
            schema.validate_spec("scene", scene)
        ruler = copy.deepcopy(_by_type()["rescaled_ruler"]["spec"])
        ruler["rulers"] = ruler["rulers"][:1]
        with pytest.raises(ValueError):
            schema.validate_spec("rescaled_ruler", ruler)
        peaks = copy.deepcopy(_by_type()["peaks"]["spec"])
        peaks["peaks"][0]["width"] = "huge"
        with pytest.raises(ValueError):
            schema.validate_spec("peaks", peaks)

    def test_wire_round_trips_every_picture_type(self):
        for plate in load_picture_plates():
            wire = schema.PlateDraftLLMWire.model_validate(
                {"plate_type": plate["plate_type"], "title": plate["title"], "section": plate["section"],
                 "spec": plate["spec"]}
            )
            dumped = wire.model_dump()
            assert dumped["spec"] == schema.validate_spec(plate["plate_type"], plate["spec"]).model_dump()

    def test_wire_section_is_required_and_closed(self):
        js = schema.PlateDraftLLMWire.model_json_schema()
        assert "section" in js["required"]
        section = js["properties"]["section"]
        assert set(section.get("enum") or []) == set(schema.PLATE_SECTIONS)


# ---------------------------------------------------------------------------
# targets（部品のキー — JS の data-pp-key と同じ）
# ---------------------------------------------------------------------------

EXPECTED_KEYS = {
    "scene": ["items/0", "items/1", "items/2", "items/3", "items/4"],
    "dist_shape": ["shapes/0", "reference"],
    "curve_window": ["curve", "features/0", "features/1", "variant", "readout"],
    "peaks": ["peaks/0", "peaks/1", "areas", "reference"],
    "plane_regions": ["regions/0", "regions/1", "marker", "overlap"],
    "elimination": ["tokens/0", "tokens/1", "tokens/2", "steps/0", "steps/1", "result"],
    "scatter_pair": ["left", "right", "link"],
    "inflow": ["panels/0", "panels/1"],
    "rescaled_ruler": ["rulers/0", "rulers/1", "link"],
    "mix_separate": ["sources/0", "sources/1", "mixed", "separator", "outputs/0", "outputs/1"],
    "fraction_bars": ["bars/0", "bars/1", "conditions/0", "conditions/1"],
    "scale_layers": ["large", "small", "window", "effect"],
    # v3 対象の像（契約 pv_v3。条件付きキーは見本ではすべて立てている）
    "curved_space": ["surface", "bodies/0", "bodies/1", "path", "flat"],
    "expanding_grid": ["stages/0", "stages/1", "objects", "wave"],
    "structure_web": ["nodes", "filaments", "voids", "observer", "box"],
    "sightline_distortion": ["observer", "real", "seen", "motion", "squashed", "stretched"],
    "point_tuples": ["points", "tuples/0", "tuples/1", "tuples/2"],
    "nested_zoom": ["levels/0", "levels/1", "levels/2", "levels/3"],
    "sky_shells": ["observer", "shells/0", "shells/1", "depth", "wedge"],
    "clump_anatomy": ["clump", "core", "members", "surround", "motion"],
    "worldlines": ["background", "bodies/0", "bodies/1", "exchange"],
    "particle_decay": ["channels/0/parent", "channels/0/products/0", "channels/0/products/1", "channels/0/via",
                       "channels/1/parent", "channels/1/products/0", "channels/1/products/1", "compare"],
    "collision_event": ["center", "layers/0", "layers/1", "tracks/0", "tracks/1", "tracks/2", "displaced"],
    "apparatus": ["callouts/0", "callouts/1", "callouts/2", "callouts/3", "caption"],
    "landscape_surface": ["surface", "ball", "height", "position"],
    "projection_shadow": ["region", "shadow", "true", "shift"],
    "mesh_scales": ["points", "coarse", "fine", "bars/0", "bars/1", "bars/2"],
    "fluid_response": ["panels/0", "panels/1", "panels/2", "medium"],
    # v4
    "model_knobs": ["machines/0", "machines/0/knobs/0", "machines/0/knobs/1", "machines/1", "machines/1/knobs/0",
                    "machines/1/knobs/1", "input", "output", "compare"],
    "structure_growth": ["stages/0", "stages/1", "stages/2", "variants/0", "variants/1", "box"],
    "field_map": ["field", "probe", "value"],
    "question_fork": ["fact", "candidates/0", "candidates/1", "probe"],
}


class TestTargets:
    def test_fixture_keys_match_the_contract(self):
        assert set(EXPECTED_KEYS) == set(schema.PICTURE_PLATE_TYPES)
        for plate in load_picture_plates():
            got = targets.enumerate_targets(plate["plate_type"], plate["spec"])
            assert [t["key"] for t in got] == EXPECTED_KEYS[plate["plate_type"]], plate["plate_type"]
            assert all(t["text"] for t in got), plate["plate_type"]

    def test_optional_parts_are_not_listed_when_absent(self):
        spec = copy.deepcopy(_by_type()["peaks"]["spec"])
        spec["area_bars"] = False
        spec["reference_label"] = ""
        assert targets.target_keys("peaks", spec) == ["peaks/0", "peaks/1"]
        spec = copy.deepcopy(_by_type()["plane_regions"]["spec"])
        spec["marker_label"] = ""
        spec["overlap_label"] = ""
        assert targets.target_keys("plane_regions", spec) == ["regions/0", "regions/1"]
        spec = copy.deepcopy(_by_type()["curve_window"]["spec"])
        spec["variant"] = "none"
        spec["readout_label"] = ""
        assert targets.target_keys("curve_window", spec) == ["curve", "features/0", "features/1"]
        spec = copy.deepcopy(_by_type()["scale_layers"]["spec"])
        spec["window"] = False
        spec["effect"] = "none"
        assert targets.target_keys("scale_layers", spec) == ["large", "small"]
        spec = copy.deepcopy(_by_type()["dist_shape"]["spec"])
        spec["reference"] = False
        assert targets.target_keys("dist_shape", spec) == ["shapes/0"]
        spec = copy.deepcopy(_by_type()["scatter_pair"]["spec"])
        spec["link_label"] = ""
        assert targets.target_keys("scatter_pair", spec) == ["left", "right"]

    def test_text_joins_labels(self):
        spec = _by_type()["inflow"]["spec"]
        first = targets.enumerate_targets("inflow", spec)[0]["text"]
        assert "偏りなし" in first and "集まり" in first


# ---------------------------------------------------------------------------
# validator
# ---------------------------------------------------------------------------


class TestValidator:
    def test_all_picture_plates_pass_and_count(self):
        m = tiny_material()
        passed, dropped = validate_plates(picture_drafts(m, schema.PICTURE_PLATE_TYPES), m, max_plates=40)
        assert dropped == []
        assert count_picture_plates(passed) == len(schema.PICTURE_PLATE_TYPES) == 32
        assert count_picture_plates(validate_plates(sample_drafts(sample_material()), sample_material())[0]) == 0

    def test_sorted_by_section_and_orders_renumbered(self):
        m = sample_material()
        drafts = sample_drafts(m) + picture_drafts(m, ("scale_layers", "fraction_bars", "scene", "dist_shape"))
        passed, _ = validate_plates(drafts, m, max_plates=20)
        ranks = [schema.PLATE_SECTIONS.index(p["section"]) for p in passed]
        assert ranks == sorted(ranks)
        assert passed[0]["plate_type"] == "scene"
        assert passed[-1]["plate_type"] == "glance"
        assert [p["order"] for p in passed] == list(range(len(passed)))

    @pytest.mark.parametrize(
        "section, plate_type, expected",
        [("", "glance", "summary"), ("bogus", "premises", "limits"), (None, "scene", "stage"),
         ("", "peaks", "mechanism"), ("result", "peaks", "result")],
    )
    def test_section_defaults(self, section, plate_type, expected):
        m = tiny_material()
        if plate_type == "glance":
            draft = {"plate_type": "glance", "title": "一望", "spec": {"question": "q", "approach": "a", "finding": "f"}}
        elif plate_type == "premises":
            draft = {"plate_type": "premises", "title": "前提",
                     "spec": {"items": [{"title": "a", "line": "b"}, {"title": "c", "line": "d"}]}}
        else:
            draft = _draft(plate_type, m)
        draft["section"] = section
        passed, _ = validate_plates([draft], m)
        assert passed[0]["section"] == expected

    def test_glance_and_premises_are_one_each(self):
        m = tiny_material()
        glance = {"plate_type": "glance", "title": "一望", "spec": {"question": "q", "approach": "a", "finding": "f"}}
        premises = {"plate_type": "premises", "title": "前提",
                    "spec": {"items": [{"title": "a", "line": "b"}, {"title": "c", "line": "d"}]}}
        drafts = [glance, dict(glance, title="二つ目"), premises, dict(premises, title="二つ目の前提")]
        passed, dropped = validate_plates(drafts, m)
        assert [p["plate_type"] for p in passed] == ["premises", "glance"]
        assert [d["check"] for d in dropped] == ["limit", "limit"]

    def test_limit_keeps_stage_limits_summary(self):
        m = tiny_material()
        glance = {"plate_type": "glance", "title": "一望", "spec": {"question": "q", "approach": "a", "finding": "f"}}
        drafts = [_draft("scene", m), _draft("peaks", m), _draft("inflow", m), _draft("scale_layers", m), glance]
        passed, dropped = validate_plates(drafts, m, max_plates=3)
        assert [p["plate_type"] for p in passed] == ["scene", "scale_layers", "glance"]
        assert len(dropped) == 2

    @pytest.mark.parametrize("note", ["一般に、量は 3 つある。", "一般に、量は３つある。", "一般に $x$ を使う。",
                                       "一般に \\alpha を使う。", "一般に" + "あ" * 300])
    def test_bad_general_note_is_blanked_not_dropped(self, note):
        m = tiny_material()
        passed, dropped = validate_plates([_draft("dist_shape", m, general_note=note)], m)
        assert dropped == []
        assert passed[0]["general_note"] == ""
        assert passed[0]["notes"] == []

    def test_good_general_note_is_kept(self):
        m = tiny_material()
        note = _by_type()["dist_shape"]["general_note"]
        passed, _ = validate_plates([_draft("dist_shape", m)], m)
        assert passed[0]["general_note"] == note

    def test_forbidden_term_in_general_note_drops_the_plate(self):
        m = tiny_material()
        passed, dropped = validate_plates([_draft("dist_shape", m, general_note="一般に、この関係は未検証です。")], m)
        assert passed == [] and dropped[0]["check"] == "V8"

    def test_internal_id_in_picture_label_drops_the_plate(self):
        m = tiny_material()
        draft = _draft("peaks", m)
        draft["spec"]["peaks"][0]["label"] = "eq_blk_3 の山"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V8"

    def test_fraction_value_must_be_in_the_material(self):
        m = tiny_material()
        draft = _draft("fraction_bars", m)
        draft["spec"]["bars"][0]["value"] = 12.5
        draft["spec"]["bars"][0]["value_text"] = "12.5%"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V3"
        draft["spec"]["bars"][0]["value"] = 2.75
        draft["spec"]["bars"][0]["value_text"] = "2.75%"
        passed, _ = validate_plates([draft], m)
        assert passed and passed[0]["spec"]["bars"][0]["value"] == 2.75

    def test_unknown_symbol_in_picture_label_drops_the_plate(self):
        m = tiny_material()
        draft = _draft("rescaled_ruler", m)
        draft["spec"]["rulers"][0]["label"] = "$\\kappa$ の物差し"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V7"
        draft["spec"]["rulers"][0]["label"] = "$\\alpha$ の物差し"
        passed, _ = validate_plates([draft], m)
        assert passed

    def test_picture_plate_needs_a_source(self):
        m = tiny_material()
        passed, dropped = validate_plates([_draft("scene", m, source_handles=[])], m)
        assert passed == [] and dropped[0]["check"] == "V2"


# ---------------------------------------------------------------------------
# projection（教員・学習者）
# ---------------------------------------------------------------------------


def _row(plate: dict, *, order: int, status: str = "approved") -> dict:
    return {
        "id": f"00000000-0000-0000-0000-00000000000{order}",
        "role": "visual_plate",
        "status": status,
        "body": plate.get("caption") or plate["title"],
        "created_at": "2026-11-19T00:00:00+00:00",
        "evidence": {
            "plate_type": plate["plate_type"],
            "order": order,
            "title": plate["title"],
            "spec": plate["spec"],
            "narration": plate["narration"],
            "section": plate.get("section", ""),
            "general_note": plate.get("general_note", ""),
            "sources": [],
            "notes": [],
            "flags": {"verification_ran": True},
            "review_findings": [],
            "source_fingerprint": "fp",
            "language": "ja",
        },
    }


class TestProjection:
    def _rows(self):
        by_type = _by_type()
        glance = {"plate_type": "glance", "title": "一望", "caption": "", "narration": "",
                  "spec": {"question": "q", "approach": "a", "finding": "f"}}
        return [_row(by_type["scene"], order=0), _row(by_type["dist_shape"], order=1), _row(glance, order=2)]

    def test_learner_keys(self):
        plates = projection.project_plates_for_learner(self._rows(), audio_flags={})
        scene, term, glance = plates
        assert scene["section"] == "stage" and scene["section_label"] == "何の話か"
        assert scene["schematic_notice"] == PLATE_SCHEMATIC_NOTICE == "模式図です（実際のデータではありません）"
        assert "general_note" not in scene and "general_note_label" not in scene
        assert term["section_label"] == "ことば"
        assert term["general_note"].startswith("一般に")
        assert term["general_note_label"] == PLATE_GENERAL_NOTE_LABEL == "一般的な説明（論文の記述ではありません）"
        assert glance["section"] == "" and glance["section_label"] == ""
        assert "schematic_notice" not in glance

    def test_teacher_keys(self):
        plates = projection.project_plates_for_teacher(self._rows(), audio_flags={}, stale_ids=set())
        assert plates[0]["schematic_notice"] == PLATE_SCHEMATIC_NOTICE
        assert plates[1]["general_note_label"] == PLATE_GENERAL_NOTE_LABEL
        assert plates[0]["section_label"] == "何の話か"

    def test_survives_display_projection(self):
        plates = projection.project_plates_for_learner(self._rows(), audio_flags={})
        learner = display_projection.project_for_learner({"visual_plates": plates})["visual_plates"]
        teacher = display_projection.project_for_teacher({"visual_plates": plates})["visual_plates"]
        for projected in (learner, teacher):
            for before, after in zip(plates, projected):
                for key in ("section", "section_label", "general_note", "general_note_label", "schematic_notice",
                            schema.SPEC_KEY):
                    assert after.get(key) == before.get(key), key

    def test_section_labels_cover_every_section(self):
        for section in schema.PLATE_SECTIONS:
            plate = dict(_by_type()["peaks"], section=section)
            got = projection.project_plates_for_learner([_row(plate, order=0)], audio_flags={})[0]
            assert got["section_label"] == PLATE_SECTION_LABELS[section]


# ---------------------------------------------------------------------------
# prompt
# ---------------------------------------------------------------------------


class TestPrompt:
    def test_picture_catalog_comes_from_docstrings(self):
        text = prompt.picture_type_catalog()
        for plate_type in schema.PICTURE_PLATE_TYPES:
            first = schema.SPEC_MODELS[plate_type].__doc__.strip().splitlines()[0].strip()
            assert f"- {plate_type}: {first}" in text

    def test_generation_prompt_has_the_v2_rules(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_AUDIENCE, prompt.RULE_TERM_PLATES, prompt.RULE_GENERAL_NOTE, prompt.RULE_SCHEMATIC,
                     prompt.RULE_NARRATION_ORDER, prompt.RULE_NARRATION_NUMBERS):
            assert rule in text
        assert "6〜9 枚" in text and "1 枚目（舞台・stage）は対象そのものの像" in text
        assert prompt.RULE_PICTURE_TYPES.format(
            min_pictures=schema.PROMPT_MIN_PICTURE_PLATES, max_text_boxes=schema.MAX_TEXT_BOX_PLATES
        ) in text
        assert prompt.picture_type_catalog() in text
        assert "section: stage / term" in text

    def test_verification_prompt_shows_general_note_and_picture_fields(self):
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("dist_shape", "peaks")), m)
        text = prompt.build_verification_prompt(passed, m)
        assert prompt.VERIFY_RULE_GENERAL in text and prompt.VERIFY_RULE_PICTURE in text
        assert "general_error" in text
        assert '"picture_fields"' in text and '"width": "narrow"' in text
        assert '"general_note": "一般に' in text

    def test_revision_prompt_carries_plates_and_findings(self):
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        text = prompt.build_revision_prompt(passed, [{"kind": "general_error", "plate_order": 0, "quoted_text": "q"}])
        assert prompt.REVISE_WITH_FINDINGS_HEADER in text
        assert "general_error" in text and '"plate_type": "peaks"' in text
        assert "source_handles" in text


class TestVerifyGeneralError:
    def test_general_error_may_have_no_quote(self):
        kept = verify.filter_findings(
            [{"kind": "general_error", "plate_order": 0, "quoted_text": "一般に", "source_quote": ""}],
            [{"order": 0}],
            tiny_material(),
        )
        assert [f["kind"] for f in kept] == ["general_error"]


# ---------------------------------------------------------------------------
# direction（演出）
# ---------------------------------------------------------------------------


class TestDirection:
    def test_rules_reach_the_prompt(self):
        plate = _by_type()["elimination"]
        row = {"id": "p1", "evidence": {"plate_type": "elimination", "title": plate["title"], "spec": plate["spec"],
                                        "narration": plate["narration"]}}
        seen = {}

        def fake(messages, response_format, model=None, **_kw):
            seen["content"] = messages[0]["content"] if isinstance(messages, list) else messages
            return {"beats": [{"plate": 0, "sentence": 0,
                               "focus": ["tokens/0", "tokens/1", "tokens/2"], "emphasis": True}]}

        out, degraded = direction.build_direction([row], user_id="u", document_id="d", structured_fn=fake)
        assert degraded is False
        for rule in direction.DIRECTION_RULES:
            assert rule in seen["content"]
        assert out["plates"][0]["beats"][0]["focus"] == ["tokens/0"]


def test_builder_documents_five_calls():
    assert builder.MAX_LLM_CALLS_PER_OPERATION == 5
    assert "最大 5 コール" in builder.__doc__


# ---------------------------------------------------------------------------
# 第 2 周の是正（学生役の再評価）
# ---------------------------------------------------------------------------

from core.visual_explainer.validator import count_text_box_plates, has_backstage_text  # noqa: E402


class TestRound2Schema:
    def test_scene_icons_have_meanings_in_the_prompt(self):
        assert {"cluster", "curve", "table", "balance"} <= set(schema.SCENE_ICON_MEANINGS)
        import typing

        icon = schema.SceneItem.model_fields["icon"]
        assert set(typing.get_args(icon.annotation)) == set(schema.SCENE_ICON_MEANINGS)
        text = prompt.spec_shapes_text()
        for word, meaning in schema.SCENE_ICON_MEANINGS.items():
            assert f"{word} = {meaning}" in text

    def test_peaks_reference_fields(self):
        spec = copy.deepcopy(_by_type()["peaks"]["spec"])
        assert spec["reference_label"] and spec["reference_position"] == "left"
        spec["reference_position"] = "top"
        with pytest.raises(ValueError):
            schema.validate_spec("peaks", spec)
        spec = {"axis_label": "量", "peaks": [{"label": "山", "role": "target", "width": "narrow",
                                              "height": "high", "position": "center"}]}
        model = schema.validate_spec("peaks", spec)
        assert model.reference_label == "" and model.reference_position == "center"
        assert targets.target_keys("peaks", spec) == ["peaks/0"]

    def test_text_box_limit_is_one(self):
        assert schema.MAX_TEXT_BOX_PLATES == 1
        plates = [{"plate_type": t} for t in ("glance", "premises", "chain", "range", "scene")]
        assert count_text_box_plates(plates) == 3  # range は数えない


class TestRound2Validator:
    def test_second_scene_is_dropped(self):
        m = tiny_material()
        drafts = [_draft("scene", m), _draft("scene", m, title="二つ目の舞台", section="mechanism")]
        passed, dropped = validate_plates(drafts, m)
        assert [p["title"] for p in passed] == [_by_type()["scene"]["title"]]
        assert dropped[0]["check"] == "limit" and "scene" in dropped[0]["reason"]

    def test_backstage_note_line_is_removed(self):
        m = tiny_material()
        draft = _draft("peaks", m, notes=["素材では符号が一致していない。", "幅は模式です。", "conditions を見る。"])
        passed, dropped = validate_plates([draft], m)
        assert dropped == []
        assert passed[0]["notes"] == ["幅は模式です。"]

    @pytest.mark.parametrize("field, value", [
        ("title", "conditions の意味"),
        ("narration", "ここで general_note を読みます。"),
    ])
    def test_backstage_text_elsewhere_drops_the_plate(self, field, value):
        m = tiny_material()
        passed, dropped = validate_plates([_draft("peaks", m, **{field: value})], m)
        assert passed == [] and dropped[0]["check"] == "V8"

    def test_material_as_a_subject_word_does_not_drop_the_plate(self):
        m = tiny_material()
        draft = _draft("peaks", m, title="素材の硬さを比べる", caption="素材ごとの山の幅。",
                       narration="素材によって山の幅が変わります。")
        passed, dropped = validate_plates([draft], m)
        assert dropped == [] and passed[0]["title"] == "素材の硬さを比べる"
        # notes でも、解析の事情の言い回しでなければ残す。
        assert not has_backstage_text("素材の硬さの順。", note=True)
        assert has_backstage_text("素材表の値を使った。", note=True)
        assert not has_backstage_text("素材表の値を使った。")

    def test_field_name_inside_a_label_drops_the_plate(self):
        m = tiny_material()
        draft = _draft("fraction_bars", m)
        draft["spec"]["conditions"][0] = "conditions: 広い範囲"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V8"

    def test_enum_values_math_and_proper_nouns_are_not_field_names(self):
        assert not has_backstage_text("Planck と WMAP の比較")
        assert not has_backstage_text("$x_{left}$ の値")
        assert not has_backstage_text("conditional な確率")
        assert has_backstage_text("value_text の欄")
        # 英語の図では英単語と重なる 1 語の欄名を見ない（普通の英文の誤検出を防ぐ）。
        assert not has_backstage_text("Under these conditions the value holds.", language="en")
        assert has_backstage_text("see value_text", language="en")
        # Literal の欄（left / right / center など）の値は描画の指定で、検査の対象外。
        m = tiny_material()
        passed, dropped = validate_plates(picture_drafts(m, schema.PICTURE_PLATE_TYPES), m, max_plates=40)
        assert dropped == []

    def test_comparison_with_english_headers_still_passes(self, ):
        m = sample_material()
        comparison = [d for d in sample_drafts(m) if d["plate_type"] == "comparison"]
        passed, dropped = validate_plates(comparison, m)
        assert passed and dropped == []


class TestRound2Prompt:
    def test_new_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_MOTIVATION, prompt.RULE_UNEXPLAINED_WORDS, prompt.RULE_SPOKEN_SYMBOLS,
                     prompt.RULE_ONE_SCENE, prompt.RULE_RESULT_COMPARISON, prompt.RULE_NOTES_FOR_LEARNERS):
            assert rule in text
        assert "結果（result）の図とまとめ（summary）の図に出る語を優先" in text
        assert "問い（question）は絵の型で描いてください" in text

    def test_revision_prompt_keeps_flagged_plates(self):
        text = prompt.build_revision_prompt([], [])
        assert prompt.REVISE_KEEP_FLAGGED in text

    def test_repair_reasons_merge(self):
        both = prompt.build_too_few_pictures_prompt(2, too_few=True, too_many_text_boxes=True)
        assert "絵の型の図が" in both and "文の箱の型" in both
        only_boxes = prompt.build_too_few_pictures_prompt(2, too_few=False, too_many_text_boxes=True)
        assert "絵の型の図が" not in only_boxes and "1 枚を超えて" in only_boxes


def test_direction_focus_is_one_key():
    assert direction.MAX_FOCUS_PER_BEAT == 1
    assert "1 つだけ" in direction.RULE_ONE_PART


# ---------------------------------------------------------------------------
# v3 対象の像 16 種（契約 pv_v3）
# ---------------------------------------------------------------------------


class TestObjectImageSchema:
    def test_sixteen_types_split_into_space_and_matter(self):
        assert len(schema.SPACE_PLATE_TYPES) == 14 and len(schema.MATTER_PLATE_TYPES) == 6
        assert set(schema.OBJECT_IMAGE_PLATE_TYPES) <= set(schema.PICTURE_PLATE_TYPES)
        assert schema.STAGE_ALTERNATIVE_PLATE_TYPES == (
            "question_fork", "nested_zoom", "structure_web", "apparatus", "curved_space")
        for plate_type in schema.OBJECT_IMAGE_PLATE_TYPES:
            assert schema.is_picture_type(plate_type)
            assert PLATE_TYPE_LABELS[plate_type]

    def test_labels_are_the_contract_words(self):
        assert {t: PLATE_TYPE_LABELS[t] for t in schema.OBJECT_IMAGE_PLATE_TYPES} == {
            "curved_space": "曲がった空間", "expanding_grid": "広がる空間", "structure_web": "網の目の構造",
            "sightline_distortion": "視線方向のずれ", "point_tuples": "点の組", "nested_zoom": "大きさの段階",
            "sky_shells": "距離ごとの殻", "clump_anatomy": "塊の内と外", "worldlines": "時間の中の軌跡",
            "particle_decay": "粒子の崩壊", "collision_event": "衝突と跡", "apparatus": "装置",
            "landscape_surface": "起伏の面", "projection_shadow": "押しつぶした影",
            "mesh_scales": "網目の粗さごとの強さ", "fluid_response": "流れるものの性質",
            "model_knobs": "模型のつまみ", "structure_growth": "構造の育ち方", "field_map": "場の地図",
            "question_fork": "大きな問いの分かれ道",
        }

    def test_mass_not_weight(self):
        names = schema.iter_field_names(schema.CurvedSpaceSpec)
        assert "mass" in names and "weight" not in names
        assert "weight" in schema.SPEC_FORBIDDEN_KEY_NAMES

    def test_nested_zoom_focus_out_of_range_becomes_zero(self):
        spec = copy.deepcopy(_by_type()["nested_zoom"]["spec"])
        for bad in (9, -1, True, "2", None):
            spec["focus"] = bad
            assert schema.normalize_spec("nested_zoom", spec)["focus"] == 0
        spec["focus"] = 3
        assert schema.normalize_spec("nested_zoom", spec)["focus"] == 3
        spec["focus"] = 7
        assert schema.validate_spec("nested_zoom", spec).focus == 0

    def test_validator_rounds_focus_in_the_saved_spec(self):
        m = tiny_material()
        draft = _draft("nested_zoom", m)
        draft["spec"]["focus"] = 8
        passed, dropped = validate_plates([draft], m)
        assert dropped == [] and passed[0]["spec"]["focus"] == 0

    def test_apparatus_duplicate_part_keeps_the_last(self):
        spec = copy.deepcopy(_by_type()["apparatus"]["spec"])
        spec["callouts"].append({"part": "collector", "label": "磁石の輪", "line": ""})
        with pytest.raises(ValueError):
            schema.validate_spec("apparatus", spec)
        fixed = schema.normalize_spec("apparatus", spec)
        assert [c["part"] for c in fixed["callouts"]] == ["source", "sensor", "output", "collector"]
        assert fixed["callouts"][-1]["label"] == "磁石の輪"
        schema.validate_spec("apparatus", fixed)
        m = tiny_material()
        draft = _draft("apparatus", m)
        draft["spec"] = spec
        passed, dropped = validate_plates([draft], m)
        assert dropped == [] and len(passed[0]["spec"]["callouts"]) == 4

    @pytest.mark.parametrize(
        "plate_type, field, value",
        [("curved_space", "bodies", []), ("expanding_grid", "stages", [{"label": "a"}]),
         ("point_tuples", "tuples", [{"size": 5, "label": "5 個組", "role": "target"}]),
         ("nested_zoom", "levels", [{"image": "web", "label": "a"}, {"image": "atom", "label": "b"}]),
         ("collision_event", "tracks", [{"label": "跡", "role": "observable", "kind": "straight"}]),
         ("apparatus", "form", "microscope"), ("landscape_surface", "shape", "cliff"),
         ("projection_shadow", "region", "square"), ("sightline_distortion", "effect", "rotated"),
         ("mesh_scales", "bars", [{"label": "a", "role": "target", "level": "low"}]),
         ("fluid_response", "panels", [{"kind": "melt", "label": "a", "line": "", "role": "target"}])],
    )
    def test_counts_and_closed_vocabularies(self, plate_type, field, value):
        spec = copy.deepcopy(_by_type()[plate_type]["spec"])
        spec[field] = value
        with pytest.raises(ValueError):
            schema.validate_spec(plate_type, spec)

    def test_decay_parts_and_products(self):
        spec = copy.deepcopy(_by_type()["particle_decay"]["spec"])
        spec["channels"][0]["parent"]["parts"] = ["a", "b", "c", "d"]
        with pytest.raises(ValueError):
            schema.validate_spec("particle_decay", spec)
        spec = copy.deepcopy(_by_type()["particle_decay"]["spec"])
        spec["channels"][0]["products"] = spec["channels"][0]["products"][:1]
        with pytest.raises(ValueError):
            schema.validate_spec("particle_decay", spec)


class TestObjectImageTargets:
    @pytest.mark.parametrize(
        "plate_type, changes, expected",
        [
            ("curved_space", {"path": "none", "compare_flat": False}, ["surface", "bodies/0", "bodies/1"]),
            ("expanding_grid", {"wave": False}, ["stages/0", "stages/1", "objects"]),
            ("structure_web", {"filament_label": "", "void_label": "", "observer": False, "box_label": ""}, ["nodes"]),
            ("sightline_distortion", {"effect": "squashed", "motion_label": ""}, ["observer", "real", "seen", "squashed"]),
            ("sightline_distortion", {"effect": "stretched"}, ["observer", "real", "seen", "motion", "stretched"]),
            ("sky_shells", {"wedge": False}, ["observer", "shells/0", "shells/1", "depth"]),
            ("clump_anatomy", {"core_label": "", "members_label": "", "surround_label": "", "motion": "none"}, ["clump"]),
            ("worldlines", {"exchange": "none"}, ["background", "bodies/0", "bodies/1"]),
            ("collision_event", {"layers": [], "displaced": False}, ["center", "tracks/0", "tracks/1", "tracks/2"]),
            ("apparatus", {"caption_label": ""}, ["callouts/0", "callouts/1", "callouts/2", "callouts/3"]),
            ("landscape_surface", {"height_label": "", "position_label": ""}, ["surface", "ball"]),
            ("projection_shadow", {"true_label": "", "shift": "none"}, ["region", "shadow"]),
            ("fluid_response", {"medium_label": ""}, ["panels/0", "panels/1", "panels/2"]),
        ],
    )
    def test_optional_parts_follow_the_conditions(self, plate_type, changes, expected):
        spec = copy.deepcopy(_by_type()[plate_type]["spec"])
        spec.update(changes)
        schema.validate_spec(plate_type, spec)
        assert targets.target_keys(plate_type, spec) == expected

    def test_decay_without_via_and_compare(self):
        spec = copy.deepcopy(_by_type()["particle_decay"]["spec"])
        spec["channels"] = spec["channels"][:1]
        spec["channels"][0]["via_label"] = ""
        spec["compare_label"] = ""
        assert targets.target_keys("particle_decay", spec) == [
            "channels/0/parent", "channels/0/products/0", "channels/0/products/1",
        ]

    def test_texts_join_labels(self):
        apparatus = targets.enumerate_targets("apparatus", _by_type()["apparatus"]["spec"])
        assert "空" in apparatus[0]["text"] and "広い範囲" in apparatus[0]["text"]
        parent = targets.enumerate_targets("particle_decay", _by_type()["particle_decay"]["spec"])[0]["text"]
        assert "親の粒子" in parent and "構成要素 1" in parent


class TestObjectImageValidator:
    def test_unknown_number_in_an_object_label_drops_the_plate(self):
        m = tiny_material()
        draft = _draft("collision_event", m)
        draft["spec"]["tracks"][0]["label"] = "エネルギー 123.4 の跡"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V3"

    def test_unknown_symbol_in_an_object_label_drops_the_plate(self):
        m = tiny_material()
        draft = _draft("apparatus", m)
        draft["spec"]["callouts"][0]["line"] = "$\\kappa$ を測る"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V7"

    def test_internal_id_in_a_nested_label_drops_the_plate(self):
        m = tiny_material()
        draft = _draft("particle_decay", m)
        draft["spec"]["channels"][0]["parent"]["parts"][0] = "eq_blk_3"
        passed, dropped = validate_plates([draft], m)
        assert passed == [] and dropped[0]["check"] == "V8"

    def test_stage_alternatives_are_not_counted_as_scene(self):
        m = tiny_material()
        drafts = [_draft("scene", m)] + [_draft(t, m, section="stage") for t in schema.STAGE_ALTERNATIVE_PLATE_TYPES]
        passed, dropped = validate_plates(drafts, m, max_plates=20)
        assert dropped == []
        assert {p["plate_type"] for p in passed} == {"scene", *schema.STAGE_ALTERNATIVE_PLATE_TYPES}
        assert count_picture_plates(passed) == len(schema.STAGE_ALTERNATIVE_PLATE_TYPES) + 1


class TestObjectImagePrompt:
    def test_new_rules_reach_the_generation_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_OBJECT_IMAGE_FIRST, prompt.RULE_STAGE_OBJECT_IMAGE, prompt.RULE_NO_TRIPLE_TYPE,
                     prompt.RULE_PICTURE_LIMITS_SUMMARY, prompt.RULE_OBJECT_IMAGE_GUIDE,
                     prompt.RULE_OBJECT_IMAGE_FIELDS):
            assert rule in text
        assert "山・帯・箱の模式図より先に" in text
        assert "1 本の中で同じ絵の型を 3 枚以上使わない" in text
        assert "scene の代わりに使います" in text
        for plate_type in schema.OBJECT_IMAGE_PLATE_TYPES:
            assert "→ " + plate_type in prompt.RULE_OBJECT_IMAGE_GUIDE, plate_type

    def test_catalog_lists_object_images_first(self):
        text = prompt.picture_type_catalog()
        assert text.index("- curved_space:") < text.index("- scene:") < text.index("- peaks:")

    def test_zoom_and_apparatus_meanings_reach_the_shapes(self):
        text = prompt.spec_shapes_text()
        for word, meaning in schema.ZOOM_IMAGE_MEANINGS.items():
            assert f"{word} = {meaning}" in text
        for word, meaning in schema.APPARATUS_PART_MEANINGS.items():
            assert f"{word} = {meaning}" in text

    def test_rules_name_no_field_or_paper(self):
        words = ("宇宙", "銀河", "素粒子", "ヒッグス", "LHC", "SDSS", "Euclid", "重力波", "ダークマター", "暗黒")
        for rule in (prompt.RULE_OBJECT_IMAGE_FIRST, prompt.RULE_STAGE_OBJECT_IMAGE, prompt.RULE_NO_TRIPLE_TYPE,
                     prompt.RULE_PICTURE_LIMITS_SUMMARY, prompt.RULE_OBJECT_IMAGE_GUIDE,
                     prompt.RULE_OBJECT_IMAGE_FIELDS, prompt.VERIFY_RULE_OBJECT_IMAGE):
            for word in words:
                assert word not in rule, (word, rule)
        # 「描かれるもの」の行は描画の事実（星空の窓に銀河の点を描く、など）で、正本は
        # schema.PICTURE_DRAWN_CONTENT。分野の語が入ってよいのはそこだけ（規則・目的の行には入れない）。
        catalog = "\n".join(
            line for line in prompt.picture_type_catalog().splitlines() if not line.strip().startswith("描かれるもの:")
        ) + prompt.spec_shapes_text()
        for word in words:
            assert word not in catalog, word

    def test_verification_rule_reaches_the_prompt(self):
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("sightline_distortion",)), m)
        text = prompt.build_verification_prompt(passed, m)
        assert prompt.VERIFY_RULE_OBJECT_IMAGE in text
        assert '"effect": "both"' in text


class TestStrictWireSchema:
    """生成と照合の出力モデルが OpenAI の strict な構造化出力で通る形か（IK-1195。外部 API を呼ばずに検査）。"""

    @staticmethod
    def _objects(node):
        if isinstance(node, dict):
            yield node
            for value in node.values():
                yield from TestStrictWireSchema._objects(value)
        elif isinstance(node, list):
            for value in node:
                yield from TestStrictWireSchema._objects(value)

    @pytest.mark.parametrize("model_name", ["PlatesLLMWire", "ReviewLLMWire"])
    def test_strict_schema_is_closed_typed_and_required(self, model_name):
        to_strict = pytest.importorskip("openai.lib._pydantic").to_strict_json_schema
        js = to_strict(getattr(schema, model_name))
        typed_keys = ("type", "anyOf", "$ref", "enum", "const", "allOf")
        for node in self._objects(js):
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False, node.get("title")
                props = node.get("properties")
                assert isinstance(props, dict) and props, node.get("title")
                assert set(node.get("required") or []) == set(props), node.get("title")
                for name, prop in props.items():
                    assert any(k in prop for k in typed_keys), (node.get("title"), name)

    def test_wire_spec_union_includes_the_object_image_types(self):
        js = schema.PlatesLLMWire.model_json_schema()
        defs = set(js.get("$defs") or {})
        for plate_type in schema.OBJECT_IMAGE_PLATE_TYPES:
            assert schema.SPEC_MODELS[plate_type].__name__ + "Wire" in defs, plate_type

    def test_strict_schema_stays_within_provider_limits(self):
        import json

        to_strict = pytest.importorskip("openai.lib._pydantic").to_strict_json_schema
        js = to_strict(schema.PlatesLLMWire)
        props = sum(len(n.get("properties") or {}) for n in self._objects(js) if n.get("type") == "object")
        enums = sum(len(n.get("enum") or []) for n in self._objects(js))
        assert props <= 5000 and enums <= 1000
        assert len(json.dumps(js, ensure_ascii=False)) < 120_000


class TestComposition:
    def _plates(self, *specs):
        return [{"plate_type": t, "section": sec} for t, sec in specs]

    def test_clean_composition_has_no_issues(self):
        from core.visual_explainer.validator import composition_issues

        plates = self._plates(("structure_web", "stage"), ("peaks", "mechanism"), ("dist_shape", "result"),
                              ("mix_separate", "mechanism"), ("glance", "summary"))
        assert _ci(plates) == []
        assert _ci(self._plates(("peaks", "mechanism"))) == []

    def test_each_rule(self):
        from core.visual_explainer import validator as v

        assert _ci(self._plates(*[("inflow", "mechanism")] * 3)) == [v.COMPOSITION_SAME_TYPE]
        assert _ci(self._plates(("mix_separate", "mechanism"), ("mix_separate", "term"))) == [
            v.COMPOSITION_MIX_SEPARATE
        ]
        assert _ci(self._plates(("chain", "mechanism"), ("glance", "summary"))) == [
            v.COMPOSITION_TEXT_BOXES
        ]
        assert _ci(self._plates(("scene", "stage"), ("peaks", "result"))) == [v.COMPOSITION_STAGE]
        assert _ci(self._plates(("chain", "stage"))) == [v.COMPOSITION_STAGE]
        assert _ci(self._plates(("scene", "stage"), ("apparatus", "stage"))) == []

    def test_violations_do_not_drop_plates(self):
        m = tiny_material()
        drafts = [_draft("peaks", m, title=f"山 {i}") for i in range(3)] + [_draft("scene", m)]
        passed, dropped = validate_plates(drafts, m, max_plates=9)
        assert dropped == [] and len(passed) == 4

    def test_repair_prompt_names_each_issue(self):
        from core.visual_explainer import validator as v

        text = prompt.build_too_few_pictures_prompt(
            2, too_few=False, composition=[v.COMPOSITION_SAME_TYPE, v.COMPOSITION_MIX_SEPARATE, v.COMPOSITION_STAGE]
        )
        assert "同じ絵の型が 1 本に 2 枚を超えて" in text
        assert "mix_separate が 1 本に 1 枚を超えて" in text
        assert prompt.REPAIR_STAGE_OBJECT_IMAGE in text
        assert "絵の型の図が" not in text

    def test_builder_repairs_and_keeps_a_still_violating_version(self, monkeypatch):
        from core.visual_explainer import validator as v

        m = tiny_material()
        first = [_draft("scene", m, section="stage")] + [_draft("peaks", m, title=f"山 {i}") for i in range(3)]
        calls = []

        def fake_generate(content, model):
            calls.append(content)
            return copy.deepcopy(first)

        monkeypatch.setattr(builder, "_generate", fake_generate)
        passed, _ = validate_plates(first, m)
        assert v.COMPOSITION_STAGE in _ci(passed)
        # 作り直しても同じ違反なら、同じ版のまま通す（図は落とさない）。
        rank = builder._shape_rank(passed)
        assert rank[2] == -len(v.composition_issues(passed))


class TestRound3Prompt:
    def test_d_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_GRAPH_AFTER_IMAGE, prompt.RULE_RESULT_NEWS, prompt.RULE_NARRATION_REPETITION,
                     prompt.RULE_SHAPE_TALK, prompt.RULE_STAGE_OBJECT_IMAGE, prompt.RULE_NO_TRIPLE_TYPE):
            assert rule in text
        assert "なぜそれを調べるのか" in prompt.RULE_STAGE_OBJECT_IMAGE
        assert "mix_separate・elimination・scale_layers は、それぞれ 1 本に 1 枚まで" in prompt.RULE_NO_TRIPLE_TYPE
        assert "舞台（stage）の図では、なぜそれを調べるのか" in prompt.RULE_GENERAL_NOTE


# ---------------------------------------------------------------------------
# v4（契約 pv_v4・教師役の講評 pv_eval6・初学者役の評価 pv_eval7）
# ---------------------------------------------------------------------------


class TestV4FieldsOnExistingTypes:
    def test_old_specs_still_validate_and_get_defaults(self):
        for plate_type in ("curved_space", "worldlines", "point_tuples"):
            spec = copy.deepcopy(_by_type()[plate_type]["spec"])
            schema.validate_spec(plate_type, spec)
            filled = schema.normalize_spec(plate_type, spec)
            assert filled is not spec
        assert schema.normalize_spec("curved_space", _by_type()["curved_space"]["spec"])["shape"] == "wells"
        assert schema.normalize_spec("worldlines", _by_type()["worldlines"]["spec"])["compare_flat"] is False
        tuples = schema.normalize_spec("point_tuples", _by_type()["point_tuples"]["spec"])
        assert tuples["sightline"] is False and all(t["style"] == "plain" for t in tuples["tuples"])

    def test_curved_space_shapes_and_mutual_orbit(self):
        spec = copy.deepcopy(_by_type()["curved_space"]["spec"])
        spec.update({"shape": "bowl", "bodies": [], "path": "none", "compare_flat": False})
        schema.validate_spec("curved_space", spec)
        spec.update({"shape": "wells", "bodies": []})
        with pytest.raises(ValueError):
            schema.validate_spec("curved_space", spec)
        spec = copy.deepcopy(_by_type()["curved_space"]["spec"])
        spec["path"] = "mutual_orbit"
        schema.validate_spec("curved_space", spec)  # bodies 2
        spec["bodies"] = spec["bodies"][:1]
        with pytest.raises(ValueError):
            schema.validate_spec("curved_space", spec)
        assert schema.normalize_spec("curved_space", spec)["path"] == "orbit"

    def test_point_tuples_style_only_for_four(self):
        spec = copy.deepcopy(_by_type()["point_tuples"]["spec"])
        spec["tuples"][0]["style"] = "diagonals"  # size 2
        spec["tuples"][2]["style"] = "split_pairs"  # size 4
        fixed = schema.normalize_spec("point_tuples", spec)
        assert [t["style"] for t in fixed["tuples"]] == ["plain", "plain", "split_pairs"]

    def test_new_keys(self):
        spec = copy.deepcopy(_by_type()["worldlines"]["spec"])
        spec.update({"compare_flat": True, "flat_label": "平らな背景"})
        assert targets.target_keys("worldlines", spec)[-1] == "flat"
        spec = copy.deepcopy(_by_type()["point_tuples"]["spec"])
        spec.update({"sightline": True, "sightline_label": "視線"})
        assert targets.target_keys("point_tuples", spec)[-1] == "sightline"

    def test_validator_saves_the_new_fields(self):
        m = tiny_material()
        draft = _draft("point_tuples", m)
        draft["spec"]["sightline"] = True
        draft["spec"]["sightline_label"] = "視線"
        passed, dropped = validate_plates([draft], m)
        assert dropped == [] and passed[0]["spec"]["sightline"] is True

    def test_projection_fills_defaults_for_old_rows(self):
        plate = _by_type()["curved_space"]
        got = projection.project_plates_for_learner([_row(plate, order=0)], audio_flags={})[0]
        assert got[schema.SPEC_KEY]["shape"] == "wells"


class TestV4NewTypes:
    def test_model_knobs_shapes(self):
        spec = copy.deepcopy(_by_type()["model_knobs"]["spec"])
        spec["machines"][0]["knobs"][0]["state"] = "spinning"
        with pytest.raises(ValueError):
            schema.validate_spec("model_knobs", spec)
        spec = copy.deepcopy(_by_type()["model_knobs"]["spec"])
        spec["compare_label"] = ""
        spec["machines"] = spec["machines"][:1]
        assert targets.target_keys("model_knobs", spec) == [
            "machines/0", "machines/0/knobs/0", "machines/0/knobs/1", "input", "output",
        ]

    def test_structure_growth_and_field_map_optional_keys(self):
        spec = copy.deepcopy(_by_type()["structure_growth"]["spec"])
        spec["box_label"] = ""
        assert "box" not in targets.target_keys("structure_growth", spec)
        spec = copy.deepcopy(_by_type()["field_map"]["spec"])
        spec.update({"probe": "none", "value_label": ""})
        assert targets.target_keys("field_map", spec) == ["field"]

    def test_new_types_are_object_images(self):
        assert "model_knobs" in schema.MATTER_PLATE_TYPES
        assert {"structure_growth", "field_map"} <= set(schema.SPACE_PLATE_TYPES)


def _overlay_draft(m, kind, items, plate_type="apparatus", **kw):
    draft = _draft(plate_type, m, **kw)
    draft["overlay"] = {"kind": kind, "items": items}
    return draft


class TestOverlay:
    def test_scope_keeps_known_targets_and_drops_unknown(self):
        m = tiny_material()
        draft = _overlay_draft(m, "scope", [
            {"target": "callouts/0", "tag": "covered", "label": "空", "line": ""},
            {"target": "callouts/9", "tag": "covered", "label": "無い部品", "line": ""},
            {"target": "", "tag": "outside", "label": "他の装置", "line": "比べていない"},
            {"target": "", "tag": "question", "label": "pins の語", "line": ""},
        ], section="limits")
        passed, dropped = validate_plates([draft], m)
        assert dropped == []
        overlay = passed[0]["overlay"]
        assert overlay["kind"] == "scope"
        assert [(i["target"], i["tag"]) for i in overlay["items"]] == [("callouts/0", "covered"), ("", "outside")]

    def test_unmatched_targets_keep_pins_and_outside_but_drop_covered(self):
        m = tiny_material()
        # scope は covered が 0 件でも outside が残れば scope のまま。
        draft = _overlay_draft(m, "scope", [
            {"target": "core_label", "tag": "covered", "label": "合わない", "line": ""},
            {"target": "", "tag": "covered", "label": "部品なし", "line": ""},
            {"target": "nope", "tag": "outside", "label": "他", "line": ""}])
        passed, _ = validate_plates([draft], m)
        assert passed[0]["overlay"] == {"kind": "scope", "items": [
            {"target": "", "tag": "outside", "label": "他", "line": ""}]}
        # pins は target が合わなくても札だけ残す（target を空に）。
        draft = _overlay_draft(m, "pins", [{"target": "nope", "tag": "finding", "label": "答え", "line": ""}])
        passed, _ = validate_plates([draft], m)
        assert passed[0]["overlay"] == {"kind": "pins", "items": [
            {"target": "", "tag": "finding", "label": "答え", "line": ""}]}
        # 項目が 0 件なら none。
        draft = _overlay_draft(m, "scope", [{"target": "nope", "tag": "covered", "label": "x", "line": ""}])
        passed, _ = validate_plates([draft], m)
        assert passed[0]["overlay"] == {"kind": "none", "items": []}

    def test_pins_one_per_tag(self):
        m = tiny_material()
        draft = _overlay_draft(m, "pins", [
            {"target": "callouts/0", "tag": "question", "label": "問い 一", "line": ""},
            {"target": "callouts/1", "tag": "question", "label": "問い 二", "line": ""},
            {"target": "callouts/2", "tag": "finding", "label": "答え", "line": ""},
        ], section="summary")
        passed, _ = validate_plates([draft], m)
        assert [i["label"] for i in passed[0]["overlay"]["items"]] == ["問い 一", "答え"]

    def test_text_plates_get_no_overlay(self):
        m = tiny_material()
        glance = {"plate_type": "glance", "title": "一望", "spec": {"question": "q", "approach": "a", "finding": "f"},
                  "overlay": {"kind": "pins", "items": [{"target": "", "tag": "finding", "label": "x", "line": ""}]}}
        passed, _ = validate_plates([glance], m)
        assert passed[0]["overlay"] == {"kind": "none", "items": []}

    def test_overlay_labels_are_checked(self):
        m = tiny_material()
        for label, check in (("eq_blk_3", "V8"), ("値 123.4", "V3"), ("$\\kappa$", "V7")):
            draft = _overlay_draft(m, "scope", [{"target": "callouts/0", "tag": "covered", "label": label, "line": ""}])
            passed, dropped = validate_plates([draft], m)
            assert passed == [] and dropped[0]["check"] == check, label

    def test_overlay_targets_and_direction_candidates(self):
        overlay = {"kind": "pins", "items": [{"target": "callouts/0", "tag": "question", "label": "何を見るか", "line": ""}]}
        spec = _by_type()["apparatus"]["spec"]
        got = targets.enumerate_targets("apparatus", spec, overlay)
        assert got[-1]["key"] == "overlay/0" and "問い" in got[-1]["text"]
        assert "overlay/0" not in targets.target_keys("apparatus", spec)
        assert targets.target_keys("glance", {"question": "q", "approach": "a", "finding": "f"}, overlay) == [
            "question", "approach", "finding"]

    def test_projection_and_display_projection(self):
        plate = dict(_by_type()["apparatus"])
        row = _row(plate, order=0)
        row["evidence"]["overlay"] = {"kind": "scope", "items": [
            {"target": "callouts/0", "tag": "covered", "label": "$x_{step_1}$ の範囲", "line": ""},
            {"target": "", "tag": "outside", "label": "他の装置", "line": "比べていない"}]}
        for got in (projection.project_plates_for_learner([row], audio_flags={})[0],
                    projection.project_plates_for_teacher([row], audio_flags={}, stale_ids=set())[0]):
            overlay = got[schema.OVERLAY_KEY]
            assert overlay["kind"] == "scope"
            assert [i["tag_label"] for i in overlay["items"]] == ["この論文が扱った範囲", "扱っていない範囲"]
            assert overlay["items"][0]["label"] == "$x_{step_1}$ の範囲"
        learner = projection.project_plates_for_learner([row], audio_flags={})
        shown = display_projection.project_for_learner({"visual_plates": learner})["visual_plates"][0]
        assert shown[schema.OVERLAY_KEY]["items"][0]["label"] == "$x_{step_1}$ の範囲"
        assert schema.OVERLAY_KEY in display_projection.VERBATIM_KEYS
        none_row = _row(plate, order=0)
        assert schema.OVERLAY_KEY not in projection.project_plates_for_learner([none_row], audio_flags={})[0]

    def test_tag_labels(self):
        from core.label_vocab import PLATE_OVERLAY_TAG_LABELS

        assert tuple(PLATE_OVERLAY_TAG_LABELS) == schema.OVERLAY_TAGS
        assert dict(PLATE_OVERLAY_TAG_LABELS) == {"covered": "この論文が扱った範囲", "outside": "扱っていない範囲",
                                                  "question": "問い", "method": "やり方", "finding": "分かったこと"}

    def test_overlay_plates_do_not_count_toward_same_type(self):
        from core.visual_explainer import validator as v

        pins = {"kind": "pins", "items": [{"target": "", "tag": t, "label": t, "line": ""}
                                          for t in ("question", "method", "finding")]}
        plates = [{"plate_type": "apparatus", "section": "stage"}, {"plate_type": "apparatus", "section": "mechanism"},
                  {"plate_type": "apparatus", "section": "summary", "overlay": pins}]
        assert _ci(plates) == []  # 札付きは「同じ型は 2 枚まで」に数えない（札付きも含めた 3 枚までは満たす）
        scope = {"kind": "scope", "items": [{"target": "", "tag": "outside", "label": "a", "line": ""}]}
        four = plates + [{"plate_type": "apparatus", "section": "limits", "overlay": scope}]
        assert _ci(four) == [v.COMPOSITION_SAME_TYPE_WITH_OVERLAY]
        assert _ci(plates + [{"plate_type": "glance", "section": "summary"}]) == [
            v.COMPOSITION_GLANCE_WITH_PINS]

    def test_store_and_revision_carry_overlay(self):
        import inspect

        from core.visual_explainer import store

        assert '"overlay": draft.overlay.model_dump()' in inspect.getsource(store)
        assert "overlay" in prompt._REVISION_PLATE_KEYS
        assert "overlay" in schema.EVIDENCE_KEYS


class TestV4Composition:
    def _p(self, plate_type, section="mechanism", **kw):
        return {"plate_type": plate_type, "section": section, **kw}

    def test_mix_separate_in_question_or_result(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_MIX_IN_QUESTION_RESULT in _ci([self._p("mix_separate", "result")])
        assert v.COMPOSITION_MIX_IN_QUESTION_RESULT in _ci([self._p("mix_separate", "question")])
        assert _ci([self._p("mix_separate")]) == []

    def test_peaks_indistinct(self):
        from core.visual_explainer import validator as v

        same = {"label": "山", "role": "target", "width": "narrow", "height": "high", "position": "center"}
        spec = {"axis_label": "量", "peaks": [same, dict(same, label="山 2")], "reference_label": ""}
        assert v.COMPOSITION_PEAKS_INDISTINCT in _ci([self._p("peaks", spec=spec)])
        assert _ci([self._p("peaks", spec=dict(spec, reference_label="基準"))]) == []

    def test_decay_empty_parts(self):
        from core.visual_explainer import validator as v

        spec = copy.deepcopy(_by_type()["particle_decay"]["spec"])
        assert _ci([self._p("particle_decay", spec=spec)]) == []
        for channel in spec["channels"]:
            channel["parent"]["parts"] = []
        assert v.COMPOSITION_DECAY_EMPTY_PARTS in _ci([self._p("particle_decay", spec=spec)])

    def test_elimination_and_scale_layers_one_each(self):
        from core.visual_explainer import validator as v

        assert _ci([self._p("elimination"), self._p("elimination")]) == [v.COMPOSITION_ELIMINATION]
        assert _ci([self._p("scale_layers"), self._p("scale_layers")]) == [v.COMPOSITION_SCALE_LAYERS]

    def test_peaks_agreement_words_with_apart_peaks(self):
        from core.visual_explainer import validator as v

        a = {"label": "山 A", "role": "target", "width": "narrow", "height": "high", "position": "left"}
        b = dict(a, label="山 B", position="right")
        spec = {"axis_label": "量", "peaks": [a, b], "reference_label": "基準"}
        plate = self._p("peaks", "result", spec=spec, narration="2 つの結果は誤差の範囲で両立します。")
        assert v.COMPOSITION_PEAKS_AGREEMENT in _ci([plate])
        assert v.COMPOSITION_PEAKS_AGREEMENT not in _ci([dict(plate, narration="2 つの山は離れています。")])
        overlapping = dict(plate, spec=dict(spec, peaks=[a, dict(b, position="left")]))
        assert v.COMPOSITION_PEAKS_AGREEMENT not in _ci([overlapping])

    def test_every_issue_has_a_repair_text(self):
        from core.visual_explainer import validator as v

        for issue in v.COMPOSITION_ISSUES:
            if issue == v.COMPOSITION_TEXT_BOXES:
                continue  # 文の箱は too_many_text_boxes の理由文で言う
            text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=[issue])
            assert text.strip().startswith("規則を守って") is False, issue


class TestV4Prompt:
    RULES = ("RULE_LABEL_NAMES", "RULE_ANALOGY_TYPES", "RULE_LABEL_COUNT", "RULE_STAGE_RESULT_DISTINCT", "RULE_OVERLAY",
             "RULE_PICTURE_MATCHES_NARRATION", "RULE_CORE_CONCEPTS", "RULE_NARRATION_POINTING")

    def test_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for name in self.RULES:
            assert getattr(prompt, name) in text, name
        assert "その先にある大きな問い" in text
        assert "網の目の構造（structure_web）は、論文が網の目そのもの" in text
        assert "parts に、素材に名前が出てくる構成要素" in text
        assert "「問いへの答えは、〜、です。」「はい、」の形にしないでください" in text
        assert "どこで・何を・どれだけ見たものか" in text
        assert "論文の導入節が述べる動機は、論文が扱っている動機です" in text
        assert "1 つ前に作った別の論文と同じになりやすい" in text
        assert "両立する・整合すると言うなら山や領域は重ね" in text
        assert "「良い知らせです」とだけ言わないでください" in text
        for t in ("model_knobs", "structure_growth", "field_map"):
            assert "→ " + t in prompt.RULE_OBJECT_IMAGE_GUIDE

    def test_old_contradictions_are_gone(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        assert "文の箱の型は 1 本に 2 枚まで" not in text
        assert "まとめ（summary・glance 1 枚）" not in text
        assert "使うのはまとめの glance と限界の premises です" not in text
        assert "mix_separate・curve_window など）を選んで" not in text
        assert "1 本に 1 枚までにしてください" in prompt.RULE_PICTURE_TYPES.format(min_pictures=4, max_text_boxes=1)

    def test_verify_rules(self):
        m = tiny_material()
        draft = _overlay_draft(m, "pins", [{"target": "callouts/0", "tag": "finding", "label": "答え", "line": ""}],
                               section="summary")
        passed, _ = validate_plates([draft], m)
        text = prompt.build_verification_prompt(passed, m)
        assert prompt.VERIFY_RULE_OVERLAY in text and prompt.VERIFY_RULE_PICTURE_NARRATION in text
        assert '"overlay"' in text

    def test_rules_name_no_field_or_paper(self):
        words = ("宇宙", "銀河", "素粒子", "ヒッグス", "LHC", "DESI", "Planck", "重力波", "暗黒", "中間子", "標準模型")
        for name in self.RULES + ("RULE_MOTIVATION", "RULE_STAGE_OBJECT_IMAGE", "RULE_RESULT_NEWS",
                                  "VERIFY_RULE_OVERLAY", "VERIFY_RULE_PICTURE_NARRATION"):
            for word in words:
                assert word not in getattr(prompt, name), (word, name)


class TestV4FieldNames:
    def test_new_one_word_fields_are_not_backstage_in_japanese(self):
        from core.visual_explainer.validator import has_backstage_text

        for word in ("knobs", "machines", "scope", "pins", "target", "probe", "field", "variants", "growth", "shape"):
            assert not has_backstage_text(f"{word} の図", language="ja"), word
        # tag は v2 以前からある欄名（chain の節点）なので従来どおり見る。
        assert has_backstage_text("tag の図", language="ja")
        assert has_backstage_text("input_label を見る")
        assert has_backstage_text("sightline_label を見る", language="en")


# ---------------------------------------------------------------------------
# 6 周目の是正（描かれる像の種類・札の落ちすぎ・model_knobs の使いすぎ・1 本 1 枚の型）
# ---------------------------------------------------------------------------


class TestRound6:
    def test_drawn_content_covers_every_picture_type_and_reaches_the_prompt(self):
        assert set(schema.PICTURE_DRAWN_CONTENT) == set(schema.PICTURE_PLATE_TYPES)
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for plate_type in schema.PICTURE_PLATE_TYPES:
            assert "描かれるもの: " + schema.PICTURE_DRAWN_CONTENT[plate_type] in text, plate_type
        for plate_type in schema.COSMIC_PLATE_TYPES:
            assert "天体の" in schema.PICTURE_DRAWN_CONTENT[plate_type], plate_type
        for plate_type in schema.PARTICLE_PLATE_TYPES:
            assert "粒子の" in schema.PICTURE_DRAWN_CONTENT[plate_type], plate_type
        assert "clump_anatomy" in schema.COSMIC_PLATE_TYPES
        assert not set(schema.COSMIC_PLATE_TYPES) & set(schema.PARTICLE_PLATE_TYPES)
        assert prompt.RULE_DRAWN_KIND in text and prompt.RULE_MODEL_KNOBS_USE in text
        assert "particle_decay の parent.parts か nested_zoom" in prompt.RULE_DRAWN_KIND

    def test_verify_rule_for_drawn_kind(self):
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        assert prompt.VERIFY_RULE_DRAWN_KIND in prompt.build_verification_prompt(passed, m)

    def test_key_shapes_match_the_enumeration(self):
        seen: dict[str, set] = {}
        for plate in load_picture_plates():
            for key in targets.target_keys(plate["plate_type"], plate["spec"]):
                shape = targets.key_shape(key)
                assert shape in targets.PICTURE_KEY_SHAPES[plate["plate_type"]], (plate["plate_type"], key)
                seen.setdefault(plate["plate_type"], set()).add(shape)
        assert set(targets.PICTURE_KEY_SHAPES) == set(schema.PICTURE_PLATE_TYPES)
        extra = {"worldlines": {"flat"}, "point_tuples": {"sightline"}, "field_map": {"markers"}}  # 見本では立てていない条件付きのキー
        for plate_type, shapes in targets.PICTURE_KEY_SHAPES.items():
            assert set(shapes) == seen[plate_type] | extra.get(plate_type, set()), plate_type

    def test_overlay_key_list_in_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        assert "- structure_web: nodes / filaments / voids / observer / box" in text
        assert "- particle_decay: channels/N/parent / channels/N/products/N / channels/N/via / compare" in text
        assert prompt.overlay_target_keys_text() in text

    def test_model_knobs_limits(self):
        from core.visual_explainer import validator as v

        scope = {"kind": "scope", "items": [{"target": "", "tag": "outside", "label": "a", "line": ""}]}
        one_plus_overlay = [{"plate_type": "model_knobs", "section": "mechanism"},
                            {"plate_type": "model_knobs", "section": "limits", "overlay": scope}]
        assert v.COMPOSITION_MODEL_KNOBS in _ci(one_plus_overlay)  # 札付きも数える・1 本 1 枚
        assert v.COMPOSITION_MODEL_KNOBS not in _ci(one_plus_overlay[:1])
        for section in ("question", "result"):
            assert v.COMPOSITION_MODEL_KNOBS_IN_QUESTION in _ci([{"plate_type": "model_knobs", "section": section}])

    def test_summary_and_limits_need_overlay_when_they_are_pictures(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_SUMMARY_WITHOUT_PINS in _ci([{"plate_type": "apparatus", "section": "summary"}])
        assert v.COMPOSITION_LIMITS_WITHOUT_SCOPE in _ci([{"plate_type": "apparatus", "section": "limits"}])
        # 文の箱で代えた区画は見ない。
        assert _ci([{"plate_type": "glance", "section": "summary"}]) == []
        assert _ci([{"plate_type": "premises", "section": "limits"}]) == []

    def test_every_issue_has_a_repair_text(self):
        from core.visual_explainer import validator as v

        for issue in v.COMPOSITION_ISSUES:
            if issue == v.COMPOSITION_TEXT_BOXES:
                continue
            text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=[issue])
            assert not text.startswith("\n"), issue

    def test_drop_excess_single_use(self):
        from core.visual_explainer.validator import drop_excess_single_use

        scope = {"kind": "scope", "items": [{"target": "", "tag": "outside", "label": "a", "line": ""}]}
        plates = [{"plate_type": t, "title": t + str(i)} for i, t in enumerate(
            ["scale_layers", "inflow", "scale_layers", "elimination", "elimination", "mix_separate", "mix_separate",
             "inflow"])]
        plates.append({"plate_type": "scale_layers", "title": "札付き", "overlay": scope})
        kept, dropped = drop_excess_single_use(plates)
        assert [p["title"] for p in kept] == ["scale_layers0", "inflow1", "elimination3", "mix_separate5", "inflow7", "札付き"]
        assert [p["order"] for p in kept] == list(range(6))
        assert len(dropped) == 3 and all(d["check"] == "limit" for d in dropped)


class TestRound8:
    """初学者役の評価 pv_eval8 からの是正。"""

    def test_position_words_in_narration(self):
        from core.visual_explainer import validator as v

        plate = {"plate_type": "peaks", "section": "result", "narration": "左の山が信号です。"}
        assert v.COMPOSITION_POSITION_WORDS in _ci([plate])
        assert v.COMPOSITION_POSITION_WORDS not in _ci([dict(plate, narration="信号の山が細くなります。")])
        assert "以上の" not in "".join(v.POSITION_WORDS)

    def test_overlay_words_without_overlay(self):
        from core.visual_explainer import validator as v

        pins = {"kind": "pins", "items": [{"target": "", "tag": "finding", "label": "a", "line": ""}]}
        plate = {"plate_type": "apparatus", "section": "summary", "narration": "札を見てください。"}
        assert v.COMPOSITION_MISSING_OVERLAY_WORDS in _ci([plate])
        assert v.COMPOSITION_MISSING_OVERLAY_WORDS not in _ci([dict(plate, overlay=pins)])
        assert v.COMPOSITION_MISSING_OVERLAY_WORDS in _ci([dict(plate, narration="ピンの位置を見ます。")])

    def test_summary_is_required(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_SUMMARY_MISSING in v.composition_issues([{"plate_type": "peaks", "section": "limits"}])
        assert v.COMPOSITION_SUMMARY_MISSING not in v.composition_issues([{"plate_type": "glance", "section": "summary"}])
        assert v.composition_issues([]) == []

    def test_model_knobs_second_is_dropped_even_with_overlay(self):
        from core.visual_explainer.validator import drop_excess_single_use

        scope = {"kind": "scope", "items": [{"target": "", "tag": "outside", "label": "a", "line": ""}]}
        plates = [{"plate_type": "model_knobs", "title": "一"}, {"plate_type": "model_knobs", "title": "二", "overlay": scope}]
        kept, dropped = drop_excess_single_use(plates)
        assert [p["title"] for p in kept] == ["一"] and len(dropped) == 1
        assert schema.MAX_MODEL_KNOBS_PLATES == 1

    def test_fraction_value_text_is_trimmed_not_dropped(self):
        m = tiny_material()
        draft = _draft("fraction_bars", m)
        original = draft["spec"]["bars"][0]["value_text"]
        draft["spec"]["bars"][0]["value_text"] = "約" + original + " 比較の基準となる全体"
        passed, dropped = validate_plates([draft], m)
        assert dropped == []
        assert passed[0]["spec"]["bars"][0]["value_text"] == "約" + original
        assert schema.normalize_spec("fraction_bars", {"bars": [{"value": 85, "value_text": "全体のうちのほとんどの部分"}]})[
            "bars"][0]["value_text"] == "85%"

    def test_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_NARRATION_NO_POSITION, prompt.RULE_NARRATION_OVERLAY_WORDS, prompt.RULE_SUMMARY_REQUIRED,
                     prompt.RULE_TITLE_AND_STAGE, prompt.RULE_MODEL_KNOBS_USE):
            assert rule in text
        assert "1 文に出す新しい用語は 1 つまで" in text
        assert "期待どおりで安心なのか、課題が残るのか" in text
        assert "結果そのものが見える絵（山・領域・棒・前後の比較）" in text
        assert "1 本に 1 枚まで" in prompt.RULE_MODEL_KNOBS_USE
        assert "左から右" not in prompt.RULE_NARRATION_ORDER
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        assert prompt.VERIFY_RULE_TITLE_STAGE in prompt.build_verification_prompt(passed, m)


class TestV5:
    def test_question_fork_schema_and_normalize(self):
        spec = copy.deepcopy(_by_type()["question_fork"]["spec"])
        schema.validate_spec("question_fork", spec)
        spec.update({"outcome": "supports_one", "supported": 1})
        assert schema.normalize_spec("question_fork", spec)["supported"] == 1
        spec["supported"] = 5
        assert schema.normalize_spec("question_fork", spec)["supported"] == 0
        spec.update({"outcome": "narrows", "supported": 1})
        assert schema.normalize_spec("question_fork", spec)["supported"] == 0
        spec["candidates"] = spec["candidates"][:1]
        with pytest.raises(ValueError):
            schema.validate_spec("question_fork", spec)
        assert "question_fork" in schema.SPACE_PLATE_TYPES
        assert schema.PICTURE_DRAWN_CONTENT["question_fork"].startswith("手前の観測事実から、答えの候補へ分かれる立体の道と道標")

    def test_question_fork_supported_is_rounded_by_the_validator(self):
        m = tiny_material()
        draft = _draft("question_fork", m)
        draft["spec"].update({"outcome": "supports_one", "supported": 9})
        passed, dropped = validate_plates([draft], m)
        assert dropped == [] and passed[0]["spec"]["supported"] == 0

    def test_field_map_markers(self):
        spec = copy.deepcopy(_by_type()["field_map"]["spec"])
        assert schema.normalize_spec("field_map", spec)["markers"] == "none"
        spec.update({"markers": "points", "markers_label": "天体の点"})
        assert targets.target_keys("field_map", spec)[-1] == "markers"

    def test_new_composition_checks(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_FIELD_MAP in _ci([{"plate_type": "field_map"}, {"plate_type": "field_map"}])
        pins = {"kind": "pins", "items": [{"target": "callouts/0", "tag": t, "label": t, "line": ""}
                                          for t in ("question", "finding")]}
        assert v.COMPOSITION_PINS_DUPLICATE_TARGET in _ci([{"plate_type": "apparatus", "section": "summary",
                                                             "overlay": pins}])
        mesh = copy.deepcopy(_by_type()["mesh_scales"]["spec"])
        assert v.COMPOSITION_MESH_FLAT not in _ci([{"plate_type": "mesh_scales", "spec": mesh}])
        for bar in mesh["bars"]:
            bar["level"] = "medium"
        assert v.COMPOSITION_MESH_FLAT in _ci([{"plate_type": "mesh_scales", "spec": mesh}])
        growth = copy.deepcopy(_by_type()["structure_growth"]["spec"])
        assert v.COMPOSITION_COMPARISON_INDISTINCT not in _ci([{"plate_type": "structure_growth", "spec": growth}])
        for row in growth["variants"]:
            row["growth"] = "fast"
        assert v.COMPOSITION_COMPARISON_INDISTINCT in _ci([{"plate_type": "structure_growth", "spec": growth}])
        knobs = copy.deepcopy(_by_type()["model_knobs"]["spec"])
        knobs["machines"][1]["knobs"] = copy.deepcopy(knobs["machines"][0]["knobs"])
        assert v.COMPOSITION_COMPARISON_INDISTINCT in _ci([{"plate_type": "model_knobs", "spec": knobs}])

    def test_repeated_abbreviations(self):
        from core.visual_explainer import validator as v

        plates = [{"narration": "DESI の標本です。"}, {"narration": "DESI では 2PN を使います。DESI の結果です。"}]
        assert v.repeated_abbreviations(plates) == ["DESI"]
        assert v.COMPOSITION_ABBREVIATION_REPEATED in _ci(plates)
        assert v.repeated_abbreviations([{"narration": "Mpc と Mpc と Mpc"}]) == []  # 大文字 1 字は数えない

    def test_drop_excess_same_type_keeps_the_frame(self):
        from core.visual_explainer.validator import drop_excess_same_type

        sections = ["stage", "mechanism", "result", "limits", "summary"]
        plates = [{"plate_type": "apparatus", "section": s, "title": s} for s in sections]
        kept, dropped = drop_excess_same_type(plates)
        assert [p["title"] for p in kept] == ["stage", "limits", "summary"]
        assert len(dropped) == 2 and all("4 枚目以降" in d["reason"] for d in dropped)
        assert [p["order"] for p in kept] == [0, 1, 2]

    def test_rules_and_repairs(self):
        from core.visual_explainer import validator as v

        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for name in ("RULE_QUESTION_FORK", "RULE_MOTIVATION_FORK", "RULE_FIELD_MAP_USE", "RULE_SAME_TYPE_TOTAL",
                     "RULE_PINS_TARGETS", "RULE_COMPARISON_DIFFERENCE", "RULE_ABBREVIATIONS", "RULE_TERM_BUDGET",
                     "RULE_TEXT_DIAGRAMS_LAST"):
            assert getattr(prompt, name) in text, name
        assert "結論が見える絵（結果（result）の図と同じ絵の型・同じ仕様（spec））" in text
        assert "まとめは舞台の絵 + 札 pins" not in text
        assert "- question_fork: fact / candidates/N / probe" in text
        assert "→ question_fork" in prompt.RULE_OBJECT_IMAGE_GUIDE
        for issue in (v.COMPOSITION_SAME_TYPE_WITH_OVERLAY, v.COMPOSITION_FIELD_MAP, v.COMPOSITION_PINS_DUPLICATE_TARGET,
                      v.COMPOSITION_MESH_FLAT, v.COMPOSITION_COMPARISON_INDISTINCT, v.COMPOSITION_ABBREVIATION_REPEATED):
            repair = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=[issue])
            assert repair.index("規則を守って") > 0, issue
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        assert prompt.VERIFY_RULE_PINS_MATCH in prompt.build_verification_prompt(passed, m)


class TestRound8b:
    """8 周目の評価（何を調べ・なぜ調べ・何が分かったかを 3 文で書けるか）からの是正。"""

    def _peaks_result(self, axis="集まりの強さ（パワースペクトル）"):
        return {"plate_type": "peaks", "section": "result", "title": "結果", "narration": "",
                "spec": {"axis_label": axis, "peaks": [], "reference_label": ""}}

    def test_result_label_must_be_defined_earlier(self):
        from core.visual_explainer import validator as v

        result = self._peaks_result()
        assert v.undefined_result_labels([result]) == ["集まりの強さ"]
        term = {"plate_type": "mesh_scales", "section": "term", "title": "ことば",
                "narration": "集まりの強さは、升目ごとに数えた点の数のばらつきです。", "spec": {}}
        assert v.undefined_result_labels([term, result]) == []
        # 後ろの図で定義しても足りない（前の図で定義する）。
        assert v.undefined_result_labels([result, term]) == ["集まりの強さ"]
        assert v.COMPOSITION_RESULT_LABEL_UNDEFINED in v.composition_issues([result])
        fractions = {"plate_type": "fraction_bars", "section": "result", "spec": {"bars": [{"label": "四点に固有の関係"}]}}
        assert v.undefined_result_labels([fractions]) == ["四点に固有の関係"]

    def test_repair_names_the_undefined_words(self):
        text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=["result_label_undefined"],
                                                    undefined_labels=["集まりの強さ"])
        assert "結果の図の「集まりの強さ」が前の図で定義されていません。" in text
        assert prompt.REPAIR_RESULT_LABEL_UNDEFINED in text

    def test_builder_passes_the_words(self):
        import inspect

        assert "undefined_labels=undefined_result_labels(passed)" in inspect.getsource(builder)

    def test_question_fork_missing_is_no_longer_a_repair_reason(self):
        # 10 周目: 分かれ道は 2 つ以上の説明が本当に対立するときだけ。無理に入れさせない。
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_QUESTION_FORK_MISSING not in v.composition_issues([{"plate_type": "peaks", "section": "result"}])
        assert v.COMPOSITION_QUESTION_FORK_MISSING not in v.COMPOSITION_ISSUES
        assert v.composition_issues([]) == []

    def test_scope_covering_every_part(self):
        from core.visual_explainer import validator as v

        spec = _by_type()["apparatus"]["spec"]
        keys = targets.target_keys("apparatus", spec)
        every = {"kind": "scope", "items": [{"target": k, "tag": "covered", "label": "a", "line": ""} for k in keys]}
        plate = {"plate_type": "apparatus", "section": "limits", "spec": spec, "overlay": every}
        assert v.COMPOSITION_SCOPE_COVERS_ALL in _ci([plate])
        some = {"kind": "scope", "items": [{"target": keys[0], "tag": "covered", "label": "a", "line": ""}]}
        assert v.COMPOSITION_SCOPE_COVERS_ALL not in _ci([dict(plate, overlay=some)])

    def test_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_DEFINE_CENTRAL_QUANTITY, prompt.RULE_ELIMINATION_USE, prompt.RULE_SCOPE_COVERED):
            assert rule in text
        assert "2 つ以上の説明が素材の中で本当に対立しているときだけ" in text
        assert "どちらの説明が正しいかを確かめる手がかりになります" in text
        assert "塊が主題でないのに clump_anatomy を舞台にしない" in text
        assert "英字の略語をカタカナの音に置き換えて読まないでください" in text
        assert "軸やラベルだけの部品には刺さないでください" in text
        assert "A = B + C" in prompt.RULE_ELIMINATION_USE
        for issue in ("scope_covers_all",):
            assert prompt.build_too_few_pictures_prompt(2, too_few=False, composition=[issue]).index("規則を守って") > 0


class TestRound9:
    """9 周目の評価（なぜ調べるのかの文が書けない）からの是正。"""

    def test_stage_motivation_words(self):
        from core.visual_explainer import validator as v

        stage = {"plate_type": "apparatus", "section": "stage", "narration": "観測の装置です。光を集めます。"}
        assert v.COMPOSITION_STAGE_MOTIVATION in _ci([stage])
        assert v.COMPOSITION_STAGE_MOTIVATION not in _ci([dict(stage, narration="分かれば膨張の原因を見分けられます。")])
        assert v.COMPOSITION_STAGE_MOTIVATION not in _ci([dict(stage, narration="")])
        assert "から" not in v.MOTIVATION_WORDS

    def test_question_fork_limit_and_drop(self):
        from core.visual_explainer import validator as v

        forks = [{"plate_type": "question_fork", "section": s, "title": s} for s in ("stage", "question", "result")]
        assert v.COMPOSITION_QUESTION_FORK_OVER in _ci(forks)
        assert v.COMPOSITION_QUESTION_FORK_OVER not in _ci(forks[:2])
        kept, dropped = v.drop_excess_same_type(forks)
        assert len(kept) == 2 and "2 枚まで" in dropped[0]["reason"]

    def test_overlay_narration_and_text_length(self):
        from core.visual_explainer import validator as v

        pins = {"kind": "pins", "items": [{"target": "", "tag": "finding", "label": "答え", "line": ""}]}
        plate = {"plate_type": "apparatus", "section": "summary", "overlay": pins,
                 "narration": "問いの札が指すのは空です。ピンは鏡を指します。"}
        assert v.COMPOSITION_OVERLAY_NARRATION_META in _ci([plate])
        assert v.COMPOSITION_OVERLAY_NARRATION_META not in _ci([dict(plate, narration="鏡で集めた光から答えが出た。")])
        long = {"kind": "pins", "items": [{"target": "", "tag": "finding", "label": "あ" * 17, "line": ""}]}
        assert v.COMPOSITION_OVERLAY_TEXT_LONG in _ci([dict(plate, overlay=long, narration="")])
        lines = [{"plate_type": "apparatus", "overlay": {"kind": "pins", "items": [
            {"target": "", "tag": "finding", "label": "答え", "line": "い" * 29},
            {"target": "", "tag": "method", "label": "やり方", "line": "短い"}]}}]
        v.trim_overlay_lines(lines)
        assert [i["line"] for i in lines[0]["overlay"]["items"]] == ["", "短い"]
        assert [i["label"] for i in lines[0]["overlay"]["items"]] == ["答え", "やり方"]

    def test_duplicate_overlay_label_is_dropped(self):
        m = tiny_material()
        draft = _overlay_draft(m, "scope", [
            {"target": "callouts/0", "tag": "covered", "label": "同じ札", "line": ""},
            {"target": "", "tag": "outside", "label": "同じ札", "line": "重複"},
            {"target": "", "tag": "outside", "label": "別の札", "line": ""}])
        passed, _ = validate_plates([draft], m)
        assert [i["label"] for i in passed[0]["overlay"]["items"]] == ["同じ札", "別の札"]

    def test_pins_on_siblings(self):
        from core.visual_explainer import validator as v

        pins = {"kind": "pins", "items": [{"target": f"peaks/{i}", "tag": t, "label": t, "line": ""}
                                          for i, t in enumerate(("question", "method", "finding"))]}
        assert v.COMPOSITION_PINS_ON_SIBLINGS in _ci([{"plate_type": "peaks", "section": "summary", "overlay": pins}])
        pins["items"][1]["target"] = "reference"
        assert v.COMPOSITION_PINS_ON_SIBLINGS not in _ci([{"plate_type": "peaks", "section": "summary", "overlay": pins}])

    def test_elimination_and_model_knobs_lengths(self):
        from core.visual_explainer import validator as v

        spec = copy.deepcopy(_by_type()["elimination"]["spec"])
        assert v.COMPOSITION_ELIMINATION_LABEL_LONG not in _ci([{"plate_type": "elimination", "spec": spec}])
        spec["tokens"][0]["label"] = "とても長い名前の消える量です"
        assert v.COMPOSITION_ELIMINATION_LABEL_LONG in _ci([{"plate_type": "elimination", "spec": spec}])
        knobs = copy.deepcopy(_by_type()["model_knobs"]["spec"])
        knobs["machines"][0]["knobs"] = knobs["machines"][0]["knobs"] * 3
        assert v.COMPOSITION_MODEL_KNOBS_TOO_MANY in _ci([{"plate_type": "model_knobs", "spec": knobs}])

    def test_learner_section_titles_drop_symbols(self):
        assert projection.learner_section_title("3.2 The $\\sigma_8$ tension") == "3.2 The sigma 8 tension"
        assert projection.learner_section_title("Results for b_1") == "Results for b 1"
        assert projection.learner_section_title("Introduction") == "Introduction"
        plate = dict(_by_type()["peaks"])
        row = _row(plate, order=0)
        row["evidence"]["sources"] = [{"section_title": "4 The $f\\sigma_8$ fit", "equation_labels": [],
                                       "evidence_quote": ""}]
        learner = projection.project_plates_for_learner([row], audio_flags={})[0]
        teacher = projection.project_plates_for_teacher([row], audio_flags={}, stale_ids=set())[0]
        assert learner["sources"][0]["section_title"] == "4 The fsigma 8 fit"
        assert teacher["sources"][0]["section_title"] == "4 The $f\\sigma_8$ fit"

    def test_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for name in ("RULE_MOTIVATION_STATEMENT", "RULE_OVERLAY_NARRATION", "RULE_OVERLAY_TEXT_LENGTH", "RULE_PINS_KINDS",
                     "RULE_SCOPE_BASE", "RULE_EXPLAIN_TERMS", "RULE_ELIMINATION_LABELS", "RULE_MODEL_KNOBS_NAMES"):
            assert getattr(prompt, name) in text, name
        assert "1 本に 2 枚まで（舞台か問いの 1 枚と、結果での再掲 1 枚）" in text
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        assert prompt.VERIFY_RULE_UNEXPLAINED_TERMS in prompt.build_verification_prompt(passed, m)
        from core.visual_explainer import validator as v

        for issue in (v.COMPOSITION_STAGE_MOTIVATION, v.COMPOSITION_QUESTION_FORK_OVER, v.COMPOSITION_OVERLAY_NARRATION_META,
                      v.COMPOSITION_OVERLAY_TEXT_LONG, v.COMPOSITION_PINS_ON_SIBLINGS, v.COMPOSITION_ELIMINATION_LABEL_LONG,
                      v.COMPOSITION_MODEL_KNOBS_TOO_MANY):
            assert prompt.build_too_few_pictures_prompt(2, too_few=False, composition=[issue]).index("規則を守って") > 0


class TestRound10:
    """10 周目（2 人の初学者役）: 1 本で伝える結論は 1 つ・鍵の用語は最大 3 つ。"""

    def test_output_has_core_message_and_key_terms(self):
        assert {"core_message", "key_terms", "plates"} == set(schema.PlatesLLMWire.model_fields)
        js = schema.PlatesLLMWire.model_json_schema()
        assert js["additionalProperties"] is False
        assert schema.KEY_TERMS_MAX == 3

    def test_key_terms_must_be_defined_in_term_plates(self):
        from core.visual_explainer import validator as v

        term = {"plate_type": "mesh_scales", "section": "term", "title": "集まりの強さ", "spec": {"bars": [{"label": "和則"}]}}
        result = {"plate_type": "peaks", "section": "result", "narration": "集まりの強さが分かりました。", "spec": {}}
        assert v.undefined_key_terms([term, result], ["集まりの強さ", "和則", "ループ"]) == ["ループ"]
        issues = v.composition_issues([term, result], key_terms=["ループ"])
        assert v.COMPOSITION_KEY_TERM_UNDEFINED in issues
        assert v.COMPOSITION_RESULT_LACKS_KEY_TERMS in issues
        assert v.COMPOSITION_RESULT_LACKS_KEY_TERMS not in v.composition_issues([term, result], key_terms=["集まりの強さ"])
        # 鍵の用語を渡さないときは見ない。
        assert v.COMPOSITION_KEY_TERM_UNDEFINED not in v.composition_issues([result])

    def test_repair_names_the_key_terms(self):
        text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=["key_term_undefined"],
                                                    undefined_key_terms=["和則"])
        assert "鍵の用語「和則」を定義することばの図がありません。" in text

    def test_stock_phrase(self):
        from core.visual_explainer import validator as v

        plates = [{"narration": "さっきの絵の山を横軸に取りました。"}, {"narration": "さっきの絵の棒です。"}]
        assert v.COMPOSITION_STOCK_PHRASE in _ci(plates)
        assert v.COMPOSITION_STOCK_PHRASE not in _ci(plates[:1])

    def test_duplicate_overlay_line_is_dropped(self):
        m = tiny_material()
        draft = _overlay_draft(m, "scope", [
            {"target": "callouts/0", "tag": "covered", "label": "一", "line": "同じ説明"},
            {"target": "", "tag": "outside", "label": "二", "line": "同じ説明"},
            {"target": "", "tag": "outside", "label": "三", "line": ""}])
        passed, _ = validate_plates([draft], m)
        assert [i["label"] for i in passed[0]["overlay"]["items"]] == ["一", "三"]

    def test_builder_keeps_core_note_on_the_first_plate(self):
        drafts = builder._plates_of({"core_message": "量 B は式 1 から求まる。", "key_terms": ["量 B", "式"],
                                     "plates": [{"title": "a"}]})
        assert drafts.core_message == "量 B は式 1 から求まる。" and drafts.key_terms == ["量 B", "式"]
        plates = [{"notes": []}, {"notes": []}]
        builder._attach_core_note(plates, *builder._core_of(drafts))
        assert plates[0]["notes"] == ["結論: 量 B は式 1 から求まる。／鍵の用語: 量 B・式"]
        bad = [{"notes": []}]
        builder._attach_core_note(bad, "eq_blk_3 が残る。", [])
        assert bad[0]["notes"] == []
        assert builder._core_of([]) == ("", [])

    def test_rules_reach_the_prompt(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_CORE_MESSAGE, prompt.RULE_PEAKS_REFERENCE_POSITION, prompt.RULE_MOTIVATION_FORK,
                     prompt.RULE_TERM_BUDGET, prompt.RULE_EXPLAIN_TERMS, prompt.RULE_SCOPE_BASE):
            assert rule in text
        assert "core_message" in text and "key_terms" in text
        assert "さっきの絵の○○を、横軸に取ったのがこの図です" not in text
        assert "灯台がこの論文の○○です」とは言わず" in text
        assert "3 つとも出してください" in text
        assert "限界の札で新しい専門語を初めて出さないでください" in text
        assert "「範囲内」と言うのに基準線が山の外にある" in prompt.VERIFY_RULE_PICTURE_NARRATION


class TestRound11:
    """11 周目（2 人の初学者役）: 結果の意味・語の絞り込み・使い回し・pins の 3 項目・札の重複。"""

    def test_result_last_sentence_needs_meaning(self):
        from core.visual_explainer import validator as v

        plate = {"plate_type": "peaks", "section": "result", "narration": "2 つの山を比べます。中心は重なりました。"}
        assert v.COMPOSITION_RESULT_MEANING_MISSING in _ci([plate])
        good = dict(plate, narration="2 つの山を比べます。だから今の測定でも予測を確かめられるようになりました。")
        assert v.COMPOSITION_RESULT_MEANING_MISSING not in _ci([good])
        still = dict(plate, narration="中心は動きませんでした。これは安心できる結果です。")
        assert v.COMPOSITION_RESULT_MEANING_MISSING not in _ci([still])
        assert v.COMPOSITION_RESULT_MEANING_MISSING not in _ci([dict(plate, narration="")])

    def test_plain_conclusions_count_as_meaning(self):
        """普通の言い切り（分かりました・〜ようになります・〜外せます）で作り直さない（IK-1472）。"""
        from core.visual_explainer import validator as v

        def missing(last):
            return v._result_meaning_missing({"section": "result", "narration": "2 つを比べます。" + last})

        for last in (
            "だから、計算は始まりの点で止まらず、その前まで続けてたどれることが分かりました。",
            "これで、始まりを調べる人は、もっと前の時代まで計算でたどれるようになります。",
            "これで、理論を作る人は、この形を前提にした案を候補から外せます。",
            "だから、この上限で理論を絞り込めます。",
        ):
            assert not missing(last), last
        for last in ("次に、山の幅を調べます。", "中心は重なりました。", "だから、中心は重なりました。"):
            assert missing(last), last
        assert "短い 1 文" in prompt.REPAIR_RESULT_MEANING_MISSING

    def test_question_fork_answered_in_result_is_not_a_duplicate(self):
        """プロンプトが認める再掲（問い → 結果で outcome を変える）を使い回しに数えない（IK-1472）。"""
        from core.visual_explainer import validator as v

        def fork(section, outcome):
            return {"plate_type": "question_fork", "section": section, "spec": {
                "fact_label": "始まりの点が避けられない", "probe_label": "この論文の計算", "outcome": outcome,
                "candidates": [{"label": "そこで終わる"}, {"label": "向こう側がある"}]}}

        assert "outcome だけ変えて再掲してかまいません" in prompt.RULE_QUESTION_FORK
        ask, answer = fork("question", "undecided"), fork("result", "supports_one")
        assert v.near_duplicate_pairs([ask, answer]) == []
        assert v.COMPOSITION_NEAR_DUPLICATE not in _ci([ask, answer])
        assert v.near_duplicate_pairs([ask, fork("result", "undecided")]) == [(0, 1)]
        assert v.near_duplicate_pairs([fork("stage", "undecided"), fork("question", "narrows")]) == [(0, 1)]

    def test_near_duplicate_pictures(self):
        from core.visual_explainer import validator as v

        a = {"plate_type": "structure_web", "spec": {"node_label": "銀河の節", "filament_label": "糸", "void_label": "空洞",
                                                     "highlight": "nodes"}}
        b = {"plate_type": "structure_web", "spec": {"node_label": "銀河の節", "filament_label": "糸", "void_label": "空洞",
                                                     "highlight": "voids"}}
        assert v.near_duplicate_pairs([a, b]) == [(0, 1)]
        assert v.COMPOSITION_NEAR_DUPLICATE in _ci([a, b])
        c = dict(b, spec={"node_label": "塊", "filament_label": "流れ", "void_label": "空洞", "highlight": "nodes"})
        assert v.near_duplicate_pairs([a, c]) == []
        scope = {"kind": "scope", "items": [{"target": "nodes", "tag": "covered", "label": "x", "line": ""}]}
        assert v.near_duplicate_pairs([a, dict(b, overlay=scope)]) == []

    def test_scatter_pair_and_sky_shells_once(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_SINGLE_PICTURE_OVER in _ci([{"plate_type": "sky_shells"}, {"plate_type": "sky_shells"}])
        assert v.COMPOSITION_SINGLE_PICTURE_OVER in _ci([{"plate_type": "scatter_pair"}, {"plate_type": "scatter_pair"}])
        assert {"scatter_pair", "sky_shells"} <= set(schema.SINGLE_USE_PLATE_TYPES)
        kept, dropped = v.drop_excess_single_use([{"plate_type": "sky_shells", "title": "一"},
                                                  {"plate_type": "sky_shells", "title": "二"}])
        assert [p["title"] for p in kept] == ["一"] and len(dropped) == 1

    def test_pins_need_all_three(self):
        from core.visual_explainer import validator as v

        pins = {"kind": "pins", "items": [{"target": "", "tag": "finding", "label": "答え", "line": ""}]}
        plate = {"plate_type": "apparatus", "section": "summary", "overlay": pins}
        assert v.missing_pin_tags([plate]) == ["問い", "やり方"]
        assert v.COMPOSITION_PINS_MISSING_TAG in _ci([plate])
        text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=["pins_missing_tag"],
                                                    missing_pins=["問い"])
        assert "まとめの札に「問い」がありません。" in text

    def test_similar_overlay_texts_are_merged(self):
        m = tiny_material()
        draft = _overlay_draft(m, "scope", [
            {"target": "callouts/0", "tag": "covered", "label": "空の範囲", "line": "タウを伴う変化について調べる"},
            {"target": "", "tag": "outside", "label": "別の範囲", "line": "タウを伴う変化について調べた"},
            {"target": "", "tag": "outside", "label": "将来の課題", "line": "細かい補正は扱わない"}])
        passed, _ = validate_plates([draft], m)
        assert [i["label"] for i in passed[0]["overlay"]["items"]] == ["空の範囲", "将来の課題"]

    def test_revision_keeps_the_frame_sections(self):
        assert builder.KEEP_SECTIONS_ON_REVISION == ("question", "limits", "summary")
        assert "限界の図は 1 枚必ず残す" in prompt.REVISE_KEEP_FLAGGED

    def test_rules_reach_the_prompts(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_NO_REUSE, prompt.RULE_TITLE_DRAWN, prompt.RULE_TERM_BUDGET):
            assert rule in text
        assert "中学生が知っている言葉だけ" in text
        assert "成功（安心）なのか課題なのか" in text
        assert "原稿でも必ず言ってください" in text
        assert "箱の角や枠ではなく" in text
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        verify_text = prompt.build_verification_prompt(passed, m)
        assert prompt.VERIFY_RULE_TITLE_DRAWN in verify_text and prompt.VERIFY_RULE_MOTIVATION_IN_NARRATION in verify_text



class TestRound12:
    """12 周目: 絵と言葉を同じ欄（relation）から作る。"""

    def _peaks(self, *relations, reference=""):
        peaks = [{"label": f"山 {i}", "role": "target", "width": "medium", "height": "high", "position": "center",
                  "relation": r} for i, r in enumerate(relations)]
        return {"axis_label": "量", "peaks": peaks, "reference_label": reference, "reference_position": "center"}

    def test_relation_defaults_and_old_specs(self):
        spec = copy.deepcopy(_by_type()["peaks"]["spec"])
        model = schema.validate_spec("peaks", spec)
        assert all(p.relation == "unrelated" for p in model.peaks)
        filled = schema.normalize_spec("peaks", spec)["peaks"]
        assert [{k: v for k, v in p.items() if k != "relation"} for p in filled] == spec["peaks"]
        assert all(p["relation"] == "unrelated" for p in filled)
        regions = copy.deepcopy(_by_type()["plane_regions"]["spec"])
        assert all(r.relation == "unrelated" for r in schema.validate_spec("plane_regions", regions).regions)

    def test_peaks_relation_fixes_position_and_width(self):
        out = schema.normalize_spec("peaks", self._peaks("baseline", "shifted_higher", "shifted_lower", "narrower"))
        p = out["peaks"]
        assert p[1]["position"] == "right" and p[2]["position"] == "left"
        assert p[3]["position"] == "center" and p[3]["width"] == "narrow"
        out = schema.normalize_spec("peaks", self._peaks("baseline", "slightly_narrower", "wider"))
        assert out["peaks"][1]["width"] == "narrow" and out["peaks"][2]["width"] == "wide"
        # 基準が端なら内側へ寄せてからずらす。
        spec = self._peaks("baseline", "shifted_higher")
        spec["peaks"][0]["position"] = "right"
        out = schema.normalize_spec("peaks", spec)["peaks"]
        assert out[0]["position"] == "center" and out[1]["position"] == "right"
        # 基準線（reference_label）があり baseline の山が無ければ線に対して。
        out = schema.normalize_spec("peaks", dict(self._peaks("agrees", "shifted_lower", reference="入れた値"),
                                                  reference_position="left"))
        assert out["reference_position"] == "center"
        assert out["peaks"][0]["position"] == "center" and out["peaks"][1]["position"] == "left"

    def test_region_relations(self):
        regions = [{"label": f"領域 {i}", "role": "target", "kind": "ellipse", "tilt": "flat", "place": "center",
                    "size": "medium", "style": "solid", "relation": r}
                   for i, r in enumerate(("baseline", "smaller", "shifted", "agrees"))]
        out = schema.normalize_spec("plane_regions", {"x_label": "x", "y_label": "y", "regions": regions})["regions"]
        assert out[1]["size"] == "small" and out[1]["place"] == "center"
        assert out[2]["place"] != "center"
        assert out[3]["place"] == "center" and out[3]["size"] == out[0]["size"]

    def test_relation_and_narration_conflicts(self):
        from core.visual_explainer import validator as v

        plate = {"plate_type": "peaks", "section": "result", "title": "幅が狭まる",
                 "spec": self._peaks("baseline", "narrower"), "narration": "幅は大きくは狭まらなかった。"}
        assert set(v.relation_conflicts([plate])) == {"狭まらな", "大きくは"}
        assert v.COMPOSITION_RELATION_CONFLICT in _ci([plate])
        higher = dict(plate, spec=self._peaks("baseline", "shifted_higher"), narration="小さい側へずれます。両立します。")
        assert set(v.relation_conflicts([higher])) == {"小さい側", "両立"}
        lower = dict(plate, spec=self._peaks("baseline", "shifted_lower"), narration="大きい値へずれました。")
        assert v.relation_conflicts([lower]) == ["大きい値へずれ"]
        agrees = dict(plate, spec=self._peaks("baseline", "agrees"), narration="2 つは食い違わない。ずれない。")
        assert v.relation_conflicts([agrees]) == []
        assert v.relation_conflicts([dict(agrees, narration="2 つは食い違う。")]) == ["食い違う"]
        text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=["relation_narration_conflict"],
                                                    relation_words=["両立"])
        assert "「両立」が絵（relation）と食い違っています。" in text

    def test_question_must_not_show_answer(self):
        from core.visual_explainer import validator as v

        plate = {"plate_type": "peaks", "section": "question", "spec": self._peaks("baseline", "shifted_higher")}
        assert v.COMPOSITION_QUESTION_SHOWS_ANSWER in _ci([plate])
        assert v.COMPOSITION_QUESTION_SHOWS_ANSWER not in _ci([dict(plate, spec=self._peaks("baseline", "unrelated"))])
        fork = {"plate_type": "question_fork", "section": "question", "spec": {"outcome": "supports_one"}}
        assert v.COMPOSITION_QUESTION_SHOWS_ANSWER in _ci([fork])
        assert v.COMPOSITION_QUESTION_SHOWS_ANSWER not in _ci([dict(fork, spec={"outcome": "undecided"})])

    def test_kanji_decimal(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_KANJI_DECIMAL in _ci([{"narration": "値は〇点六です。"}])
        assert v.COMPOSITION_KANJI_DECIMAL not in _ci([{"narration": "値は 0.6 です。要点は二つです。"}])

    def test_peaks_once_without_overlay(self):
        from core.visual_explainer import validator as v

        assert v.COMPOSITION_SINGLE_PICTURE_OVER in _ci([{"plate_type": "peaks"}, {"plate_type": "peaks"}])
        pins = {"kind": "pins", "items": [{"target": "", "tag": t, "label": t, "line": ""}
                                          for t in ("question", "method", "finding")]}
        assert v.COMPOSITION_SINGLE_PICTURE_OVER not in _ci([{"plate_type": "peaks"},
                                                              {"plate_type": "peaks", "overlay": pins}])

    def test_emphasis_limit_prefers_result_and_summary(self):
        plates = [{"beats": [{"emphasis": True}]} for _ in range(5)]
        sections = ["stage", "term", "result", "limits", "summary"]
        direction.limit_emphasis(plates, sections)
        marked = [i for i, p in enumerate(plates) if p["beats"][0]["emphasis"]]
        assert marked == [0, 2, 4]
        assert direction.MAX_EMPHASIS_PLATES == 3

    def test_rules_reach_the_prompts(self):
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9)
        for rule in (prompt.RULE_RELATION, prompt.RULE_RESULT_TYPE_BY_PREDICATE, prompt.RULE_QUESTION_NO_ANSWER,
                     prompt.RULE_NUMERALS):
            assert rule in text
        assert "その設定を選ぶ理由" in text
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        assert prompt.VERIFY_RULE_RELATION in prompt.build_verification_prompt(passed, m)


class TestRound12ProjectionShadow:
    def test_shift_direction_default_and_conflicts(self):
        from core.visual_explainer import validator as v

        spec = copy.deepcopy(_by_type()["projection_shadow"]["spec"])
        assert schema.validate_spec("projection_shadow", spec).shift_direction == "lower"
        assert schema.normalize_spec("projection_shadow", spec)["shift_direction"] == "lower"
        plate = {"plate_type": "projection_shadow", "section": "result", "spec": dict(spec, shift="shifted"),
                 "narration": "影の山は大きい側へずれます。"}
        assert v.relation_conflicts([plate]) == ["大きい側"]
        higher = dict(plate, spec=dict(spec, shift="shifted", shift_direction="higher"))
        assert v.relation_conflicts([higher]) == []
        assert v.relation_conflicts([dict(higher, narration="影の山は小さい方へずれます。")]) == ["小さい方へ"]
        assert v.relation_conflicts([dict(plate, spec=dict(spec, shift="none"))]) == []
        m = tiny_material()
        draft = _draft("projection_shadow", m)
        draft["spec"]["shift_direction"] = "higher"
        passed, dropped = validate_plates([draft], m)
        assert dropped == [] and passed[0]["spec"]["shift_direction"] == "higher"


class TestRound13Clarity:
    """13 周目: 伝わり方の指摘（clarity）は学習者への表示を止めない。"""

    def _candidate(self, kinds):
        plate = dict(_by_type()["peaks"])
        row = _row(plate, order=0, status="candidate")
        row["evidence"]["review_findings"] = [
            {"kind": k, "plate_order": 0, "quoted_text": "q", "source_quote": "", "suggestion": "s"} for k in kinds
        ]
        return row

    def test_vocabulary(self):
        assert "clarity" in schema.FINDING_KINDS
        assert "clarity" not in schema.DISPLAY_BLOCKING_FINDING_KINDS
        assert set(schema.DISPLAY_BLOCKING_FINDING_KINDS) == set(schema.FINDING_KINDS) - {"clarity"}
        assert PLATE_FINDING_KIND_LABELS["clarity"] == "伝わり方"

    def test_clarity_only_plates_are_shown_to_learners(self):
        assert len(projection.project_plates_for_learner([self._candidate(["clarity", "clarity"])], audio_flags={})) == 1
        assert len(projection.project_plates_for_learner([self._candidate([])], audio_flags={})) == 1

    @pytest.mark.parametrize("kind", ["error", "overstatement", "unsupported", "omission", "general_error"])
    def test_paper_mismatch_findings_block_learners(self, kind):
        assert projection.project_plates_for_learner([self._candidate(["clarity", kind])], audio_flags={}) == []

    def test_teacher_sees_clarity_findings(self):
        got = projection.project_plates_for_teacher([self._candidate(["clarity"])], audio_flags={}, stale_ids=set())[0]
        assert [f["kind_label"] for f in got["review_findings"]] == ["伝わり方"]

    def test_learner_selection_is_one_place(self):
        import inspect

        src = inspect.getsource(projection.project_plates_for_learner)
        assert "blocks_learner_display(_findings(evidence))" in src
        assert "PV-O1 の裁定時点の照合は論文との食い違いだけを見ていた" in projection.blocks_learner_display.__doc__

    def test_clarity_findings_need_no_quote(self):
        kept = verify.filter_findings(
            [{"kind": "clarity", "plate_order": 0, "quoted_text": "q", "source_quote": ""}], [{"order": 0}], tiny_material()
        )
        assert [f["kind"] for f in kept] == ["clarity"]

    def test_verify_prompt_has_two_parts_and_policy(self):
        m = tiny_material()
        passed, _ = validate_plates(picture_drafts(m, ("peaks",)), m)
        text = prompt.build_verification_prompt(passed, m)
        for rule in (prompt.VERIFY_RULE_GENERATION_POLICY, prompt.VERIFY_RULE_OMISSION_SCOPE, prompt.VERIFY_RULE_EMPTY_TARGET):
            assert rule in text
        assert "② 伝わり方（clarity）" in prompt.VERIFY_RULE_SCOPE
        assert "初学者向けの言い換え" in prompt.VERIFY_RULE_GENERATION_POLICY
        for name in ("VERIFY_RULE_TITLE_STAGE", "VERIFY_RULE_PINS_MATCH", "VERIFY_RULE_UNEXPLAINED_TERMS",
                     "VERIFY_RULE_MOTIVATION_IN_NARRATION", "VERIFY_RULE_TITLE_DRAWN"):
            assert "clarity として挙げて" in getattr(prompt, name), name
        # 誤った像を与えるものは error のまま。
        assert "error として挙げて" in prompt.VERIFY_RULE_PICTURE_NARRATION
        assert "error として挙げて" in prompt.VERIFY_RULE_DRAWN_KIND
        assert "逆のことを言っていれば error" in prompt.VERIFY_RULE_RELATION

    def test_revision_prompts_carry_the_precision_note(self):
        assert prompt.REVISE_PRECISION_NOTE in prompt.build_revision_prompt([], [])
        text = prompt.build_generation_prompt(tiny_material(), max_plates=9,
                                              previous_findings=[{"kind": "clarity", "plate_order": 0}])
        assert prompt.REVISE_PRECISION_NOTE in text and '"clarity"' in text
        assert "notes" in prompt.REVISE_PRECISION_NOTE

    def test_learner_displayable_count(self):
        plates = [{"order": i} for i in range(4)]
        findings = [{"kind": "clarity", "plate_order": 0}, {"kind": "error", "plate_order": 1},
                    {"kind": "omission", "plate_order": None}]
        assert builder.learner_displayable_count(plates, findings) == 2  # 1 と、全体の指摘が付く最初の図 0
        assert builder._shape_rank([], findings)[0] == 0


class TestRound13Relation:
    """13 周目のやり直し: 山ごとの文の突き合わせと、残った食い違いの機械の指摘。"""

    def _plate(self, narration, title="", relations=("baseline", "shifted_lower")):
        peaks = [
            {"label": "Mpc/hで決める場合", "role": "nuisance", "width": "narrow", "height": "high", "position": "right",
             "relation": relations[0]},
            {"label": "Mpcで決める場合", "role": "target", "width": "medium", "height": "medium", "position": "center",
             "relation": relations[1]},
        ]
        return {"plate_type": "peaks", "section": "result", "order": 5, "title": title, "caption": "",
                "narration": narration,
                "spec": {"axis_label": "速さ", "peaks": peaks, "reference_label": "作ったデータの値",
                         "reference_position": "center"}}

    def test_db_case_is_caught_per_item(self):
        from core.visual_explainer import validator as v

        plate = self._plate("速さに連動する場合の山が、大きい側にずれます。", title="Mpcで決めると速さのずれを大きく抑えられる")
        assert "「Mpcで決める場合」: 抑えられ" in v.per_item_relation_conflicts(plate)
        assert "大きい側" in v.relation_conflicts([plate])

    def test_label_containing_another_label_is_masked(self):
        from core.visual_explainer import validator as v

        # 「Mpc/h」の文は「Mpc」の山には当てない。
        plate = self._plate("Mpc/hで決める場合は大きい側にずれます。", relations=("shifted_higher", "baseline"))
        assert v.per_item_relation_conflicts(plate) == []
        wrong = self._plate("Mpc/hで決める場合は大きい側にずれます。", relations=("baseline", "shifted_lower"))
        assert "「Mpc/hで決める場合」: ずれ" in v.per_item_relation_conflicts(wrong)
        agree = self._plate("Mpcで決める場合の山は線と重なります。", relations=("shifted_higher", "agrees"))
        assert v.per_item_relation_conflicts(agree) == []
        assert v.per_item_relation_conflicts(self._plate("Mpcで決める場合はずれない。", relations=("baseline", "agrees"))) == []

    def test_remaining_conflicts_become_machine_findings(self):
        plate = self._plate("Mpcで決める場合の山は小さい側へずれます。", title="Mpcで決めると抑えられる")
        clean = dict(self._plate("比べます。", relations=("baseline", "shifted_lower")), order=6)
        findings = builder.with_machine_findings([plate, clean], [{"kind": "clarity", "plate_order": 5}])
        machine = [f for f in findings if str(f.get("quoted_text") or "").startswith(builder.MACHINE_FINDING_PREFIX)]
        assert len(machine) == 1 and machine[0]["kind"] == "clarity" and machine[0]["plate_order"] == 5
        assert machine[0]["source_quote"] == ""
        assert "「Mpcで決める場合」: 抑えられ" in machine[0]["quoted_text"]
        # 入れ替え（重ねない）。
        again = builder.with_machine_findings([plate, clean], findings)
        assert len([f for f in again if str(f.get("quoted_text") or "").startswith(builder.MACHINE_FINDING_PREFIX)]) == 1
        assert {"kind": "clarity", "plate_order": 5} in again
        # 機械の指摘は学習者への表示を止める。
        assert not projection.blocks_learner_display(machine)  # 機械の指摘は表示を止めない（誤検出があるため）
        # 保存の正規化（ReviewFinding）を通る。
        assert schema.ReviewFinding.model_validate(machine[0])

    def test_repair_instruction_and_generation_rule(self):
        assert "原稿を正とし、relation を原稿に合わせて付け直してください" in prompt.REPAIR_RELATION_CONFLICT
        assert "原稿で「ずれる」と言う山を baseline にしないでください" in prompt.RULE_RELATION
        text = prompt.build_too_few_pictures_prompt(2, too_few=False, composition=["relation_narration_conflict"],
                                                    relation_words=["「Mpcで決める場合」: 抑えられ", "大きい側"])
        assert "「Mpcで決める場合」: 抑えられ が、その山・領域の relation と食い違っています。" in text
        assert "「大きい側」が絵（relation）と食い違っています。" in text


class TestPromptMatchesTheContract:
    """指示文と、仕様の形・枚数の上限・ほかの規則が食い違わない（IK-1509 / IK-1510）。"""

    def test_curved_space_says_when_bodies_are_required(self):
        text = prompt.describe_model(schema.CurvedSpaceSpec)
        assert "wells では 1〜2 個を必ず入れる" in text
        base = {"surface_label": "面", "path": "none"}
        with pytest.raises(Exception):
            schema.validate_spec("curved_space", {**base, "shape": "wells", "bodies": []})
        schema.validate_spec("curved_space", {**base, "shape": "bowl", "bodies": []})

    def test_question_is_not_offered_a_text_flow(self):
        assert "絵の型か chain" not in prompt.RULE_PLATE_LIMIT
        assert "chain のうち、どれか 1 枚だけ" in prompt.RULE_PICTURE_TYPES

    def test_copied_pictures_stay_within_the_counted_limits(self):
        rule = prompt.RULE_PICTURE_LIMITS_SUMMARY
        assert "question_fork・model_knobs" in rule and "まとめはそちらを写す" in rule
        fork = {"plate_type": "question_fork", "spec": {}}
        plates = [dict(fork, section=s) for s in ("question", "result", "summary")]
        assert "question_fork_over" in _ci(plates)

    def test_limits_base_has_one_order_of_preference(self):
        assert "新しく選ぶのが第一候補" in prompt.RULE_PICTURE_LIMITS_SUMMARY
        assert "新しく選ぶのを第一候補" in prompt.RULE_SCOPE_BASE
        assert "無いときだけ舞台かしくみの図の写し" in prompt.REPAIR_LIMITS_WITHOUT_SCOPE

    def test_exceptions_are_written_where_rules_meet(self):
        assert "question_fork の再掲は別" in prompt.RULE_STAGE_RESULT_DISTINCT
        assert "「名前（短い正体）」の形で残して" in prompt.RULE_TERM_BUDGET
        assert "この 2 枚には当てはめません" in prompt.RULE_OVERLAY_NARRATION
        assert "空にできない欄なら" in prompt.RULE_LABEL_COUNT
