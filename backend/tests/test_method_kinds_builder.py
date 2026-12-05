"""手法のカード Phase 2 — 型の読み取りの唯一の入口（``kind_builder.build_and_store_readings``・LLM は patch）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import kind_builder, kind_material, readings, schema  # noqa: E402

QUOTE = "We keep only the first-order term in the expansion."


def _material(n: int, op="approximate"):
    rows = []
    for i in range(n):
        rows.append({
            "id": f"step-{i}", "operation": op, "chain_type": "equation_chain",
            "input_equation_ids": [f"in{i}"], "output_equation_ids": [f"out{i}"],
            "source_evidence_ids": ["ev"], "agent_payload": {"reason": "", "assumption_refs": []},
        })
    return kind_material.build_material(rows, {}, {"ev": QUOTE})


@pytest.fixture
def env(monkeypatch):
    state = {"material": _material(2), "saved": [], "calls": [], "quota": 0}
    monkeypatch.setattr(kind_material, "load_material", lambda session, doc: state["material"])

    def fake_insert(session, *, document_id, items, created_by=None, basis=None):
        items = list(items)
        state["saved"].extend(items)
        return {"created": [{"id": f"r{i}", **it, "status": "candidate", "origin": "ai"} for i, it in enumerate(items)],
                "skipped": []}

    monkeypatch.setattr(readings, "insert_candidates", fake_insert)
    return state


def _llm(monkeypatch, state, responder):
    def fake(messages=None, response_format=None, model=None, **kw):
        state["calls"].append(messages)
        return responder(len(state["calls"]), messages)

    monkeypatch.setattr(kind_builder, "generate_text_with_structured_output", fake)


def _consume(state):
    def _inner():
        state["quota"] += 1
    return _inner


def _reading(handle, family="approximates", kind="truncate_order", quote=QUOTE):
    return {"handle": handle, "family": family, "kind": kind, "evidence_quote": quote}


def test_saves_candidates_for_every_step_of_a_handle(env, monkeypatch):
    env["material"] = kind_material.build_material(
        [{"id": "a", "operation": "approximate", "chain_type": "equation_chain", "input_equation_ids": ["x"],
          "output_equation_ids": ["y"], "source_evidence_ids": ["ev"], "agent_payload": {}},
         {"id": "b", "operation": "approximate", "chain_type": "mixed_chain", "input_equation_ids": ["x"],
          "output_equation_ids": ["y"], "source_evidence_ids": ["ev"], "agent_payload": {}}],
        {}, {"ev": QUOTE},
    )
    _llm(monkeypatch, env, lambda n, m: {"readings": [_reading("S1")]})
    out = kind_builder.build_and_store_readings(object(), "doc", user_id="u", before_llm=_consume(env))
    assert out["status"] == "saved" and env["quota"] == 1
    assert [s["step_id"] for s in env["saved"]] == ["a", "b"]
    assert all(s["kind_key"] == "approximates.truncate_order" for s in env["saved"])
    assert out["coverage"]["population"] == 2 and out["coverage"]["processed"] == 2
    assert out["facts"][0] == schema.FACT_KINDS_SAVED


def test_no_target_skips_ai_and_quota(env, monkeypatch):
    env["material"] = _material(0)
    _llm(monkeypatch, env, lambda n, m: pytest.fail("対象が無いのに AI を呼んだ"))
    out = kind_builder.build_and_store_readings(object(), "doc", before_llm=lambda: pytest.fail("消費した"))
    assert out["status"] == "skipped" and out["facts"] == [schema.FACT_KINDS_NO_TARGET]


def test_llm_failure_saves_nothing(env, monkeypatch):
    env["material"] = _material(25)
    _llm(monkeypatch, env, lambda n, m: {"readings": [_reading("S1")]} if n == 1 else None)
    out = kind_builder.build_and_store_readings(object(), "doc", before_llm=_consume(env))
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_KINDS_LLM_FAILED]
    assert env["saved"] == []


def test_llm_exception_saves_nothing(env, monkeypatch):
    def boom(n, m):
        raise RuntimeError("provider down")

    _llm(monkeypatch, env, boom)
    out = kind_builder.build_and_store_readings(object(), "doc", before_llm=_consume(env))
    assert out["status"] == "failed" and env["saved"] == []


def test_unspecified_with_same_family_is_not_saved(env, monkeypatch):
    _llm(monkeypatch, env, lambda n, m: {"readings": [
        _reading("S1", kind="unspecified"),
        _reading("S2", family="defines", kind="unspecified"),  # 族の読み直しだけ — 保存する
    ]})
    out = kind_builder.build_and_store_readings(object(), "doc", before_llm=_consume(env))
    assert [(s["family"], s["kind_key"]) for s in env["saved"]] == [("defines", "")]
    assert schema.FACT_KINDS_UNSPECIFIED in out["facts"]
    assert schema.KIND_REASON_UNSPECIFIED in out["coverage"]["reasons"]


def test_bundles_beyond_the_call_limit_are_reported_in_coverage(env, monkeypatch):
    size, limit = schema.KIND_BUNDLE_SIZE, schema.KIND_MAX_CALLS_PER_OPERATION
    env["material"] = _material(size * limit + 5)

    def respond(n, messages):
        start = (n - 1) * size
        return {"readings": [_reading(f"S{start + i + 1}") for i in range(size)]}

    _llm(monkeypatch, env, respond)
    out = kind_builder.build_and_store_readings(object(), "doc", before_llm=_consume(env))
    assert len(env["calls"]) == limit and env["quota"] == 1
    cov = out["coverage"]
    assert cov["population"] == size * limit + 5 and cov["processed"] == size * limit
    assert cov["truncated"] == 5 and schema.KIND_REASON_CALL_LIMIT in cov["reasons"]
    assert schema.FACT_KINDS_TRUNCATED in out["facts"]


def test_all_dropped_saves_nothing(env, monkeypatch):
    _llm(monkeypatch, env, lambda n, m: {"readings": [_reading("S1", quote="not in the material at all")]})
    out = kind_builder.build_and_store_readings(object(), "doc", before_llm=_consume(env))
    assert out["status"] == "failed" and out["facts"][0] == schema.FACT_KINDS_ALL_DROPPED
    assert env["saved"] == [] and out["dropped"]


def test_quota_error_propagates_before_the_llm(env, monkeypatch):
    _llm(monkeypatch, env, lambda n, m: pytest.fail("上限超過のあとに AI を呼んだ"))

    class QuotaError(Exception):
        pass

    def deny():
        raise QuotaError()

    with pytest.raises(QuotaError):
        kind_builder.build_and_store_readings(object(), "doc", before_llm=deny)


def test_usage_context_feature(env, monkeypatch):
    from core.llm_usage.context import current_usage_context

    seen = []

    def respond(n, m):
        seen.append(current_usage_context().feature)
        return {"readings": [_reading("S1")]}

    _llm(monkeypatch, env, respond)
    kind_builder.build_and_store_readings(object(), "doc", before_llm=_consume(env))
    assert seen == ["admin:method_kinds"] == [kind_builder.FEATURE_READ_KINDS]
