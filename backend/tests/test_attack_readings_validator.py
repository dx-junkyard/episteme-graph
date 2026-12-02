"""攻略の型のライブラリ Phase 2 — 攻略の読み取りの機械検査（§7.4・純関数）。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import readings_store, validator  # noqa: E402
from tests.test_attack_readings_material import DOC, ENTRY, sample_material  # noqa: E402


def _validate(items):
    return validator.validate_readings(items, sample_material(), document_id=DOC)


def test_good_item_resolves_handles_to_stable_keys():
    ok, dropped, handles = _validate([
        {"obstacle_kind": "unknown_part", "obstacle": ["P1"], "strategy": "K1", "steps": ["S1"],
         "concessions": ["L1"], "concession_kind": "determination"},
    ])
    assert not dropped and not handles
    item = ok[0]
    assert item["obstacle_kind"] == "unknown_part" and item["obstacle_kind_coerced"] is False
    assert item["obstacle_claim_keys"] == ["k1:claim1"]
    assert item["concession_claim_keys"] == ["k1:claim2"]
    assert item["step_keys"] == ["k1:step1"]
    assert item["strategy_key"].startswith("strategy:") and item["strategy_entry_id"]
    assert item["concession_kind"] == "determination"
    assert item["about_entry_ids"] == [ENTRY]
    assert item["reading_key"] == readings_store.reading_key(DOC, "unknown_part", ["k1:claim1"], item["strategy_key"])


def test_out_of_vocab_obstacle_falls_to_other_and_is_kept():
    ok, dropped, _ = _validate([{"obstacle_kind": "made_up", "steps": ["S1"]}])
    assert not dropped and ok[0]["obstacle_kind"] == "other" and ok[0]["obstacle_kind_coerced"] is True


def test_unknown_or_wrong_kind_handles_are_dropped_one_by_one():
    ok, dropped, handles = _validate([
        {"obstacle_kind": "small_ratio", "obstacle": ["P1", "P9", "L1"], "strategy": "K99", "steps": ["S7"]},
    ])
    assert not dropped
    assert ok[0]["obstacle_claim_keys"] == ["k1:claim1"] and ok[0]["strategy_key"] == ""
    reasons = {(h["handle"], h["reason"]) for h in handles}
    assert ("P9", validator.DROPPED_HANDLE_UNKNOWN) in reasons
    assert ("L1", validator.DROPPED_HANDLE_WRONG_KIND) in reasons
    assert ("K99", validator.DROPPED_HANDLE_UNKNOWN) in reasons


def test_item_without_any_grounds_is_dropped():
    ok, dropped, _ = _validate([{"obstacle_kind": "small_ratio", "strategy": "K1", "obstacle": ["P5"]}])
    assert ok == [] and dropped[0]["reason"] == validator.REASON_NO_GROUNDS


def test_strategy_mismatch_with_card_obstacles_is_not_dropped():
    ok, dropped, _ = _validate([{"obstacle_kind": "finite_data", "strategy": "K1", "steps": ["S1"]}])
    assert ok and not dropped


def test_duplicate_reading_key_is_dropped_and_one_bad_item_does_not_sink_others():
    ok, dropped, _ = _validate([
        {"obstacle_kind": "small_ratio", "obstacle": ["P1"], "strategy": "K1"},
        {"obstacle_kind": "small_ratio", "obstacle": ["P1"], "strategy": "K1", "steps": ["S1"]},
        "not an object",
        {"obstacle_kind": "too_costly", "steps": ["S1"]},
    ])
    assert len(ok) == 2
    assert {d["reason"] for d in dropped} == {validator.REASON_DUPLICATE, validator.REASON_NOT_AN_OBJECT}


def test_bad_concession_kind_becomes_empty():
    ok, _, _ = _validate([{"obstacle_kind": "small_ratio", "steps": ["S1"], "concession_kind": "huge"}])
    assert ok[0]["concession_kind"] == ""


def test_limits_on_claim_counts():
    m = sample_material(obstacle_rows=[{"id": f"c{i}", "stable_key": f"k1:c{i}", "text": f"t{i}"} for i in range(5)])
    ok, _, handles = validator.validate_readings(
        [{"obstacle_kind": "small_ratio", "obstacle": ["P1", "P2", "P3"]}], m, document_id=DOC,
    )
    assert len(ok[0]["obstacle_claim_keys"]) == 2
    assert any(h["reason"] == validator.DROPPED_OVER_LIMIT for h in handles)
