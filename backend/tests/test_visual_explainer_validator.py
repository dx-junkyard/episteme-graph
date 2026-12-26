"""論文の図解（PV層）— 機械検査 V1〜V9。

設計: ``docs/features/paper_visual_explainer_design.md`` §2.3（見本の照合で見つかった型）・§7.1。
見本の 6 図（人が原本と照合済み）は全部通り、§2.3 の型の反例は落ちる／直ることを固定する。
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.visual_explainer_testkit import handle_of, sample_drafts, sample_material, tiny_material

from core.visual_explainer import schema  # noqa: E402
from core.visual_explainer.validator import (  # noqa: E402
    REASON_V3,
    REASON_V4,
    narration_ok,
    number_tokens,
    validate_plates,
)


@pytest.fixture(scope="module")
def sample():
    return sample_material()


def _checks(dropped):
    return [d["check"] for d in dropped]


# ---------------------------------------------------------------------------
# 見本の 6 図
# ---------------------------------------------------------------------------


class TestSamplePlatesPass:
    def test_all_six_pass(self, sample):
        passed, dropped = validate_plates(sample_drafts(sample), sample)
        assert dropped == []
        # section の既定（glance → summary・premises → limits・ほか → mechanism）で並べ直す。
        assert [p["plate_type"] for p in passed] == ["chain", "lanes", "comparison", "range", "premises", "glance"]
        assert [p["section"] for p in passed] == ["mechanism"] * 4 + ["limits", "summary"]
        assert [p["order"] for p in passed] == list(range(6))

    def test_saved_shape(self, sample):
        passed, _ = validate_plates(sample_drafts(sample), sample)
        for plate in passed:
            assert set(plate) == set(schema.PlateDraft.model_fields) | {"order", "flags"}
            schema.PlateDraft.model_validate({k: v for k, v in plate.items() if k not in ("order", "flags")})
            assert set(plate["flags"]) == set(schema.FLAG_KEYS)
            assert plate["flags"]["verification_ran"] is False

    def test_sources_resolved_to_section_titles(self, sample):
        passed, _ = validate_plates(sample_drafts(sample), sample)
        lanes = next(p for p in passed if p["plate_type"] == "lanes")
        assert lanes["sources"] == [
            {"section_title": "Consistency relations", "equation_labels": [], "evidence_quote": ""}
        ]
        glance = next(p for p in passed if p["plate_type"] == "glance")
        assert glance["sources"] == []
        # 内部 ID は出所に入らない
        assert "sec_" not in json.dumps([p["sources"] for p in passed])

    def test_quotes_not_in_paper_lose_brackets(self, sample):
        # §2.3 の 1 つ目の型: 原文に無い語をかぎ括弧で引かない（文は残す）。
        passed, _ = validate_plates(sample_drafts(sample), sample)
        glance = next(p for p in passed if p["plate_type"] == "glance")
        assert glance["title"] == "銀河の分布の歪みと尖りから、重力理論を確かめる"

    def test_formula_numbers_from_section_text_survive(self, sample):
        passed, _ = validate_plates(sample_drafts(sample), sample)
        lanes = next(p for p in passed if p["plate_type"] == "lanes")
        assert lanes["spec"]["formula"]["latex"].startswith("0 = -17.26")
        range_plate = next(p for p in passed if p["plate_type"] == "range")
        assert range_plate["spec"]["box"]["x"] == [0.92, 1.08]

    def test_counts_flag(self, sample):
        passed, _ = validate_plates(sample_drafts(sample), sample)
        lanes = next(p for p in passed if p["plate_type"] == "lanes")
        assert lanes["flags"]["counts_need_check"] is True

    def test_does_not_mutate_input(self, sample):
        drafts = sample_drafts(sample)
        before = copy.deepcopy(drafts)
        validate_plates(drafts, sample)
        assert drafts == before


# ---------------------------------------------------------------------------
# §2.3 の型の反例
# ---------------------------------------------------------------------------


def _chain(material, **overrides):
    s1 = handle_of(material, "S", title="Setup")
    draft = {
        "plate_type": "chain",
        "title": "A から B を経て C へ進む",
        "spec": {
            "nodes": [
                {"role": "target", "tag": "知りたい", "name": "量 A", "line": "入口の量。"},
                {"role": "neutral", "tag": "", "name": "量 B", "line": "傾きでつながる。"},
                {"role": "observable", "tag": "測れる", "name": "量 C", "line": "出口の量。"},
            ]
        },
        "caption": "A が決まると B が決まる。",
        "narration": "量 A から量 B を経て量 C に進みます。",
        "notes": [],
        "source_handles": [s1],
        "evidence_quotes": [],
    }
    draft.update(overrides)
    return draft


class TestNumbers:
    def test_number_in_section_text_passes(self):
        m = tiny_material()
        passed, dropped = validate_plates([_chain(m, caption="傾きは 2.75 です。")], m)
        assert dropped == [] and len(passed) == 1

    def test_number_not_in_material_drops(self):
        m = tiny_material()
        passed, dropped = validate_plates([_chain(m, caption="傾きは 3.14 です。")], m)
        assert passed == []
        assert dropped == [{"title": "A から B を経て C へ進む", "check": "V3", "reason": REASON_V3}]

    def test_three_digit_number_checked_small_integers_not(self):
        m = tiny_material()
        passed, _ = validate_plates([_chain(m, caption="3 本の式と 12 個の量。")], m)
        assert passed and passed[0]["flags"]["counts_need_check"] is True
        _, dropped = validate_plates([_chain(m, caption="試行は 999 回。")], m)
        assert _checks(dropped) == ["V3"]

    def test_number_only_in_reconstructed_equation_drops(self):
        # 節 s2 の式は復元由来。式の LaTeX にしか無い数値は根拠にならない（§2.4）。
        m = tiny_material()
        e2 = handle_of(m, "E", label="式 (2)")
        draft = _chain(m, source_handles=[e2], caption="係数は 0.310 です。")
        passed, _ = validate_plates([draft], m)
        assert passed  # 0.31 は節の本文にも在る（桁の書き方の違いは正規化する）
        draft = _chain(m, source_handles=[e2], caption="ここで 125 を足す。")
        _, dropped = validate_plates([draft], m)
        assert _checks(dropped) == ["V3"]  # 125 は別の節の式にしか無い

    def test_number_only_in_reconstructed_latex_is_not_evidence(self):
        caption = "ここで 125 を足す。"
        source = tiny_material(reconstructed=False)
        e1 = handle_of(source, "E", label="式 (1)")
        assert validate_plates([_chain(source, source_handles=[e1], caption=caption)], source)[0]
        recon = tiny_material(reconstructed=True)
        _, dropped = validate_plates([_chain(recon, source_handles=[e1], caption=caption)], recon)
        assert _checks(dropped) == ["V3"]

    def test_number_normalization(self):
        assert number_tokens("1,703.50 と −0.920") == ["1703.5", "0.92"]
        assert number_tokens("1703.") == ["1703"]


class TestReconstructed:
    def _range(self, material, handles):
        return {
            "plate_type": "range",
            "title": "C の範囲",
            "spec": {
                "axes": [{"symbol": "C", "low": 0, "high": 1}],
                "box": {"x": [0.31, 0.31]},
                "conditions": [{"term": "条件", "text": "線形の範囲"}],
            },
            "caption": "",
            "narration": "",
            "notes": [],
            "source_handles": handles,
            "evidence_quotes": [],
        }

    def test_range_on_reconstructed_only_is_dropped(self):
        m = tiny_material()
        e2 = handle_of(m, "E", label="式 (2)")
        passed, dropped = validate_plates([self._range(m, [e2])], m)
        assert passed == []
        assert dropped[0]["check"] == "V4" and dropped[0]["reason"] == REASON_V4

    def test_lanes_formula_removed_and_flagged(self):
        m = tiny_material()
        e2 = handle_of(m, "E", label="式 (2)")
        draft = {
            "plate_type": "lanes",
            "title": "B を使って C を決める",
            "spec": {
                "lanes": [
                    {
                        "name": "段取り",
                        "cells": [
                            {"label": "使う", "tiles": [{"text": "B", "role": "observable"}]},
                            {"label": "決まる", "tiles": [{"text": "C", "role": "target"}]},
                        ],
                        "steps": ["解く"],
                        "result": {"text": "C の関係"},
                    }
                ],
                "formula": {"label": "式", "latex": "C = \\beta B", "conditions": "線形の範囲"},
            },
            "caption": "",
            "narration": "",
            "notes": [],
            "source_handles": [e2],
            "evidence_quotes": [],
        }
        passed, dropped = validate_plates([draft], m)
        assert dropped == []
        assert passed[0]["spec"]["formula"] is None
        assert passed[0]["flags"]["reconstructed"] is True
        assert passed[0]["sources"][0]["equation_labels"] == ["2"]


class TestSources:
    def test_unknown_handles_removed(self):
        m = tiny_material()
        draft = _chain(m, source_handles=["S1", "Z9", "E99", "s2"])
        passed, _ = validate_plates([draft], m)
        titles = [s["section_title"] for s in passed[0]["sources"]]
        assert titles == ["Setup", "Results"]

    def test_no_valid_source_drops_but_glance_is_exempt(self):
        m = tiny_material()
        _, dropped = validate_plates([_chain(m, source_handles=["Q1"])], m)
        assert _checks(dropped) == ["V2"]
        glance = {
            "plate_type": "glance",
            "title": "B は A から求まる",
            "spec": {"question": "B は求まるか。", "approach": "式を並べる。", "finding": "求まる。"},
            "source_handles": [],
            "evidence_quotes": [],
        }
        passed, dropped = validate_plates([glance], m)
        assert dropped == [] and passed[0]["sources"] == []

    def test_quotes_verbatim_kept_others_removed(self):
        m = tiny_material()
        draft = _chain(
            m,
            source_handles=[],
            evidence_quotes=["B depends   linearly on A", "B is a made-up sentence"],
        )
        passed, _ = validate_plates([draft], m)
        assert passed[0]["sources"] == [
            {"section_title": "Setup", "equation_labels": [], "evidence_quote": "B depends   linearly on A"}
        ]

    def test_only_fake_quotes_drop(self):
        m = tiny_material()
        draft = _chain(m, source_handles=[], evidence_quotes=["nothing like this"])
        _, dropped = validate_plates([draft], m)
        assert _checks(dropped) == ["V2"]


class TestBracketsAndMath:
    def test_bracket_kept_when_verbatim(self):
        m = tiny_material()
        passed, _ = validate_plates([_chain(m, caption="本文は「linear regime」と書く。")], m)
        assert passed[0]["caption"] == "本文は「linear regime」と書く。"

    def test_bracket_removed_when_not_verbatim(self):
        m = tiny_material()
        passed, _ = validate_plates([_chain(m, caption="これは「診断」になる。")], m)
        assert passed[0]["caption"] == "これは診断になる。"

    def test_unknown_control_word_drops(self):
        m = tiny_material()
        _, dropped = validate_plates([_chain(m, caption="係数 $\\Omega$ が効く。")], m)
        assert _checks(dropped) == ["V7"]

    def test_known_control_word_and_typography_pass(self):
        m = tiny_material()
        passed, _ = validate_plates([_chain(m, caption="係数 $\\alpha \\lesssim \\frac{1}{2}$ が効く。")], m)
        assert passed


class TestForbidden:
    @pytest.mark.parametrize(
        "caption",
        [
            "式 eq_one から求める。",
            "節 tex_b2 による。",
            "主張 claim_span_001_25 を使う。",
        ],
    )
    def test_internal_ids_drop(self, caption):
        m = tiny_material()
        _, dropped = validate_plates([_chain(m, caption=caption)], m)
        assert _checks(dropped) == ["V8"]

    @pytest.mark.parametrize("word", ["未検証", "確かめられた", "疑え", "世界初"])
    def test_forbidden_terms_drop(self, word):
        m = tiny_material()
        _, dropped = validate_plates([_chain(m, narration=f"この結果は{word}です。")], m)
        assert _checks(dropped) == ["V8"]

    def test_method_words_are_allowed(self):
        m = tiny_material()
        passed, _ = validate_plates([_chain(m, caption="理論を確かめる方法を検証に使う。")], m)
        assert passed


class TestNarration:
    def test_latex_in_narration_empties_only_narration(self):
        m = tiny_material()
        passed, dropped = validate_plates([_chain(m, narration="係数 $\\alpha$ が効きます。")], m)
        assert dropped == [] and passed[0]["narration"] == ""

    def test_markdown_and_length(self):
        assert not narration_ok("**強調**です。")
        assert not narration_ok("- 箇条書き")
        assert not narration_ok("あ" * (schema.NARRATION_MAX_CHARS + 1))
        assert narration_ok("結論を先に言います。カッパは一に近い。")
        m = tiny_material()
        passed, _ = validate_plates([_chain(m, narration="あ" * (schema.NARRATION_MAX_CHARS + 5))], m)
        assert passed and passed[0]["narration"] == ""


class TestShapeAndLimits:
    def test_bad_spec_drops_only_that_plate(self):
        m = tiny_material()
        bad = _chain(m, spec={"nodes": []})
        good = _chain(m, title="別の主張")
        passed, dropped = validate_plates([bad, good], m)
        assert [p["title"] for p in passed] == ["別の主張"]
        assert _checks(dropped) == ["V1"]

    def test_unknown_plate_type_and_extra_keys(self):
        m = tiny_material()
        _, dropped = validate_plates([_chain(m, plate_type="paper_figure"), {**_chain(m), "svg": "<svg/>"}], m)
        assert _checks(dropped) == ["V1", "V1"]

    def test_plate_limit_and_glance_last(self):
        m = tiny_material()
        glance = {
            "plate_type": "glance",
            "title": "一望",
            "spec": {"question": "問い", "approach": "やり方", "finding": "分かったこと"},
        }
        drafts = [_chain(m, title=f"主張 {i}") for i in range(3)] + [glance, dict(glance, title="二つ目")]
        passed, dropped = validate_plates(drafts, m, max_plates=3)
        # glance は summary（最後）。上限を超えた分は間の節（mechanism）の後ろから外す。
        assert [p["plate_type"] for p in passed] == ["chain", "chain", "glance"]
        assert [p["order"] for p in passed] == [0, 1, 2]
        assert sorted(_checks(dropped)) == ["limit", "limit"]
        assert all("数" not in d["reason"] or "枚数" in d["reason"] for d in dropped)

    def test_reasons_have_no_digits(self):
        m = tiny_material()
        _, dropped = validate_plates(
            [_chain(m, caption="3.14"), _chain(m, source_handles=["Q1"]), _chain(m, spec={})], m
        )
        for d in dropped:
            assert not any(ch.isdigit() for ch in d["reason"])


class TestOverlayWordInsideKatakana:
    """「ピン」はカタカナの語の一部（スピン）には当てない（LQG の周回・図解の作り直しの誤検出）。"""

    def test_spin_is_not_a_pin(self):
        from core.visual_explainer import validator

        assert validator.overlay_word_count("スピンネットワークの線はスピン j を運ぶ。") == 0
        assert validator.overlay_word_count("ピントを合わせる。タイピングする。") == 0

    def test_plain_pin_and_fuda_still_count(self):
        from core.visual_explainer import validator

        assert validator.overlay_word_count("絵に刺したピンと札を見てください。") == 2
        assert validator.overlay_word_count("ピンの先を見る。") == 1

    def test_fuda_inside_a_kanji_word_is_not_counted(self):
        from core.visual_explainer import validator

        assert validator.overlay_word_count("線の網で名札を付ける。値札と入札、札束の話。") == 0
        assert validator.overlay_word_count("問いの札が指す。札付きの絵。札は 3 枚。") == 3


class TestOverlayContrastIsKept:
    """扱った範囲と扱っていない範囲の対句は、1 字違いでも別の札（IK-1507）。"""

    @staticmethod
    def _labels(covered, outside):
        from core.visual_explainer import validator

        spec = {
            "levels": [{"image": "generic", "label": c} for c in "一二三"], "focus": 0,
        }
        items = [
            {"target": "levels/1", "tag": "covered", "label": "扱った範囲", "line": covered},
            {"target": "", "tag": "outside", "label": "残した話題", "line": outside},
        ]
        out = validator.normalize_overlay("nested_zoom", spec, {"kind": "scope", "items": items})
        return [i["label"] for i in out["items"]]

    def test_one_character_contrast(self):
        assert self._labels("量の 1 乗で効く型", "量の 2 乗で効く型") == ["扱った範囲", "残した話題"]
        assert self._labels("大きな波で効く補正の形", "小さな波で効く補正の形") == ["扱った範囲", "残した話題"]

    def test_wording_only_difference_is_still_merged(self):
        assert self._labels("量の変化について調べる", "量の変化について調べた") == ["扱った範囲"]
