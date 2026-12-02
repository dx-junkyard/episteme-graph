"""攻略の型のライブラリ Phase 2 — 攻略の読み取りの唯一の入口（§7.4・実 DB・LLM 不使用）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import builder, readings_store, schema  # noqa: E402
from core.attack_patterns import material as material_mod  # noqa: E402
from tests.test_attack_readings_material import DOC, sample_material  # noqa: E402

GOOD = {"readings": [{"obstacle_kind": "unknown_part", "obstacle": ["P1"], "strategy": "K1", "steps": ["S1"],
                      "concessions": ["L1"]}]}


@pytest.fixture
def env(monkeypatch):
    saved: list = []
    monkeypatch.setattr(material_mod, "load_material", lambda s, d, **k: sample_material())

    def _insert(session, *, document_id, items, created_by=None, basis=None, supersede_unproduced=True):
        items = list(items)
        saved.append(items)
        return {"created": [{"id": f"r{i}", **it} for i, it in enumerate(items)], "skipped": [], "superseded": []}

    monkeypatch.setattr(readings_store, "insert_candidates", _insert)
    return {"saved": saved}


def test_build_prompt_for_document_does_not_call_the_llm(env, monkeypatch):
    monkeypatch.setattr(builder, "generate_text_with_structured_output",
                        lambda **k: pytest.fail("LLM must not be called"))
    prepared = builder.build_prompt_for_document(object(), DOC)
    assert prepared["status"] == "ready" and "P1" in prepared["prompt"]
    assert prepared["material"]["handles"]["P1"]["stable_key"] == "k1:claim1"


def test_happy_path_one_call_and_quota_consumed_once(env):
    calls, quota = [], []
    result = builder.build_and_store_readings(
        object(), DOC, before_llm=lambda: quota.append(1),
        generate_fn=lambda prompt, model: calls.append(prompt) or GOOD,
    )
    assert result["status"] == builder.STATUS_SAVED and len(calls) == 1 and quota == [1]
    assert result["llm_calls"] == 1
    assert env["saved"][0][0]["obstacle_claim_keys"] == ["k1:claim1"]
    assert schema.FACT_READINGS_SAVED in result["facts"]


def test_repair_once_when_unparseable(env):
    responses = iter(["not json at all", json.dumps(GOOD)])
    calls = []
    result = builder.build_and_store_readings(
        object(), DOC, generate_fn=lambda prompt, model: calls.append(prompt) or next(responses),
    )
    assert len(calls) == 2 and result["status"] == builder.STATUS_SAVED
    assert "修正の指示" in calls[1]


def test_repair_once_when_every_item_lacks_grounds_then_give_up(env):
    bad = {"readings": [{"obstacle_kind": "small_ratio", "obstacle": ["P9"]}]}
    calls = []
    result = builder.build_and_store_readings(object(), DOC, generate_fn=lambda p, m: calls.append(p) or bad)
    assert len(calls) == builder.MAX_CALLS_PER_OPERATION
    assert result["status"] == builder.STATUS_FAILED and schema.FACT_READINGS_ALL_DROPPED in result["facts"]
    assert env["saved"] == []


def test_no_material_skips_without_llm_or_quota(env, monkeypatch):
    monkeypatch.setattr(material_mod, "load_material",
                        lambda s, d, **k: sample_material(obstacle_rows=[], concession_rows=[], step_rows=[]))
    quota = []
    result = builder.build_and_store_readings(
        object(), DOC, before_llm=lambda: quota.append(1), generate_fn=lambda p, m: pytest.fail("no llm"),
    )
    assert result["status"] == builder.STATUS_SKIPPED and quota == []
    assert result["facts"] == [schema.FACT_READINGS_NO_MATERIAL]


def test_llm_exception_is_contained_and_nothing_saved(env):
    def _boom(p, m):
        raise RuntimeError("provider down")

    result = builder.build_and_store_readings(object(), DOC, generate_fn=_boom)
    assert result["status"] == builder.STATUS_FAILED and env["saved"] == []
    assert result["facts"] == [schema.FACT_READINGS_LLM_FAILED]


def test_quota_exception_propagates(env):
    class Quota(Exception):
        pass

    def _q():
        raise Quota()

    with pytest.raises(Quota):
        builder.build_and_store_readings(object(), DOC, before_llm=_q, generate_fn=lambda p, m: GOOD)


def test_default_generate_uses_structured_call(env, monkeypatch):
    seen = {}

    def _fake(**kwargs):
        seen.update(kwargs)
        return builder.prompt_mod.AttackReadingsWire.model_validate(GOOD)

    monkeypatch.setattr(builder, "generate_text_with_structured_output", _fake)
    result = builder.build_and_store_readings(object(), DOC)
    assert result["status"] == builder.STATUS_SAVED
    assert seen["response_format"] is builder.prompt_mod.AttackReadingsWire


def test_store_readings_from_response_accepts_proxy_text(env):
    material = sample_material()
    text = "```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```"
    result = builder.store_readings_from_response(object(), DOC, text, material, user_id="u1")
    assert result["status"] == builder.STATUS_SAVED and env["saved"]
    assert builder.store_readings_from_response(object(), DOC, "garbage", material)["status"] == builder.STATUS_FAILED


def test_out_of_vocab_obstacle_is_saved_as_other_with_fact(env):
    resp = {"readings": [{"obstacle_kind": "weird", "steps": ["S1"]}]}
    result = builder.build_and_store_readings(object(), DOC, generate_fn=lambda p, m: resp)
    assert env["saved"][0][0]["obstacle_kind"] == "other"
    assert schema.FACT_READINGS_COERCED in result["facts"]
