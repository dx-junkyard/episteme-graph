"""IK-1467: claim_qualification / equation_semantics の途中経過の配線（orchestrator 側）。

agent 側（指紋の照合・問い直し）は ``src/tests/agents/test_item_checkpoint_resume.py``。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.document_pipeline import orchestrator as o
from tests.test_rhetorical_role_stage_checkpoint import _checkpoint_writes, _ctx

STATE = {"version": 1, "items": {"fp1": {"a": 1}}}
NEXT = {"version": 1, "items": {"fp1": {"a": 1}, "fp2": {"a": 2}}}


class _Agent:
    resumed_equations = 1

    def __init__(self):
        self.received = "unset"

    def run(self, structure, skeleton, roles, cartridge_id=None, config=None,
            progress_callback=None, checkpoint=None, checkpoint_callback=None):
        self.received = checkpoint
        checkpoint_callback(NEXT)
        return _result()


class _LegacyAgent:
    def run(self, **kwargs):
        assert "checkpoint" not in kwargs and "checkpoint_callback" not in kwargs
        return _result()


def _result():
    return SimpleNamespace(
        qualified_spans=[], rejected_spans=[], deferred_spans=[],
        equations=[], equation_candidates=[], summary_stats={"resumed_spans": 1},
    )


CASES = [
    ("claim_qualification", "ClaimQualificationAgent", o._stage_claim_qualification, "resumed_spans"),
    ("equation_semantics", "EquationSemanticsAgent", o._stage_equation_semantics, "resumed_equations"),
]


def _stage_ctx(key, agent, checkpoints=None):
    ctx = _ctx(agent, checkpoints)
    ctx.agent_classes = {key: agent}
    ctx.structure = ctx.skeleton = ctx.roles = None
    ctx.done = {}
    ctx.report_done = lambda stage, payload=None, **k: ctx.done.update({stage: payload})
    return ctx


@pytest.fixture
def writes(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(o, "upsert_analysis_run", lambda **kw: calls.append(kw) or kw.get("run_id"))
    monkeypatch.setattr(o, "persist_equation_previews_to_chunks", lambda *a, **k: None)
    monkeypatch.setattr(o, "_agent_input_count", lambda *a, **k: 0)
    return calls


@pytest.mark.parametrize("stage,key,run,count_key", CASES)
def test_resume_passes_state_saves_progress_and_drops_it_on_completion(stage, key, run, count_key, writes):
    agent = _Agent()
    ctx = _stage_ctx(key, agent, {stage: STATE, "other": {"keep": 1}})
    run(ctx)
    assert agent.received == STATE
    states = _checkpoint_writes(writes)
    assert states[0][stage] == NEXT
    assert states[-1] == {"other": {"keep": 1}}  # 他の段の途中経過は消さない
    assert stage in ctx._saved
    assert ctx.done[stage][count_key] == 1
    assert all(stage not in (c.get("stage_outputs") or {}) for c in writes)


@pytest.mark.parametrize("stage,key,run,count_key", CASES)
def test_run_without_state_clears_leftover_first(stage, key, run, count_key, writes):
    agent = _Agent()
    run(_stage_ctx(key, agent))
    assert agent.received is None
    assert _checkpoint_writes(writes)[0] == {}


@pytest.mark.parametrize("stage,key,run,count_key", CASES)
def test_agent_without_the_parameters_is_called_as_before(stage, key, run, count_key, writes):
    run(_stage_ctx(key, _LegacyAgent()))


@pytest.mark.parametrize("stage,key,run,count_key", CASES)
def test_write_failure_does_not_stop_the_stage(stage, key, run, count_key, writes, monkeypatch):
    def boom(**kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(o, "upsert_analysis_run", boom)
    ctx = _stage_ctx(key, _Agent())
    run(ctx)
    assert stage in ctx._saved
