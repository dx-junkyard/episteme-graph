"""IK-1467: 主張の採否・式の意味づけの段の途中経過（中断 → 再開で判定済みを問い直さない）。"""
from __future__ import annotations

import copy
import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from episteme_graph.agents.claim_qualification.agent import ClaimQualificationAgent
from episteme_graph.agents.equation_semantics.agent import EquationSemanticsAgent
from episteme_graph.agents.item_checkpoint import ItemCheckpoint, item_fingerprint
from episteme_graph.agents.rhetorical_role.schema import (
    BlockRoleAnnotation,
    RhetoricalRoleResult,
)
from tests.agents.claim_qualification import test_agent as cq
from tests.agents.equation_semantics import test_agent as eq


class _Killed(BaseException):
    """プロセスの停止に当たる中断（agent の ``except Exception`` では捕まらない）。"""


class _Client:
    def __init__(self, answer, *, kill_after=None):
        self.answer, self.kill_after, self.calls, self.asked = answer, kill_after, 0, []

    def generate(self, messages, image=None, **_):
        if self.kill_after is not None and self.calls >= self.kill_after:
            raise _Killed
        self.calls += 1
        self.asked.append(messages[-1]["content"])
        return copy.deepcopy(self.answer(messages))


CLAIMS = ["We assume X.", "We find that Y grows.", "The mass is bounded by Z."]


def _roles(texts=CLAIMS):
    return RhetoricalRoleResult("doc_test", None, [
        BlockRoleAnnotation(f"b{i}", "sec_1", None, [cq._span(f"s{i}", t, ["result"])])
        for i, t in enumerate(texts, start=1)
    ], {})


def _claim_answer(_messages):
    raw = cq._response("x", "x", "t", ["result"], "accepted", "paper_core", "result")
    del raw["text"]
    return raw


def _run_claims(client, *, texts=CLAIMS, **kw):
    agent = ClaimQualificationAgent()
    agent._llm_client = client
    return agent.run(cq._structure(), cq._skeleton(), _roles(texts), **kw)


def _eq_answer(messages):
    # 入力に無い式を参照させ、再利用でも後処理の指摘が同じに出ることを見る
    return eq._response("x", "e1", None, "N = a + b", "relation", "A relation.",
                        from_equations=["eq_does_not_exist"])


def _run_equations(client, structure=None, **kw):
    agent = EquationSemanticsAgent()
    agent._llm_client = client
    result = agent.run(structure or eq._structure(), skeleton=eq._skeleton(), **kw)
    return agent, result


def _interrupt(run, answer, after):
    states = []
    with pytest.raises(_Killed):
        run(_Client(answer, kill_after=after), checkpoint_callback=states.append)
    # DB（JSONB）を往復した形で渡す
    return json.loads(json.dumps(states[-1]))


def test_claims_answered_before_interruption_are_not_asked_again():
    full = _run_claims(_Client(_claim_answer))
    state = _interrupt(_run_claims, _claim_answer, 2)
    client = _Client(_claim_answer)
    resumed = _run_claims(client, checkpoint=state)
    assert client.calls == 1
    assert "The mass is bounded by Z." in client.asked[0]
    assert resumed.summary_stats["resumed_spans"] == 2
    assert full.summary_stats["resumed_spans"] == 0
    assert [asdict(r) for r in resumed.qualified_spans] == [asdict(r) for r in full.qualified_spans]
    # 件数を coverage.details に入れない
    assert "resumed_spans" not in (resumed.summary_stats["coverage"].get("details") or {})


def test_changed_claim_text_is_asked_again():
    state = _interrupt(_run_claims, _claim_answer, 2)
    client = _Client(_claim_answer)
    result = _run_claims(client, texts=["We assume W.", *CLAIMS[1:]], checkpoint=state)
    assert any("We assume W." in content for content in client.asked)
    assert result.qualified_spans[0].text == "We assume W."


def test_changed_prompt_is_asked_again(monkeypatch):
    from episteme_graph.agents.claim_qualification import prompt

    state = _interrupt(_run_claims, _claim_answer, 2)
    monkeypatch.setattr(prompt, "_SYSTEM_CONTENT", prompt._SYSTEM_CONTENT + "\nNew rule.")
    client = _Client(_claim_answer)
    _run_claims(client, checkpoint=state)
    assert client.calls == 3


def _raise_provider(_messages):
    raise RuntimeError("provider down")


def _invalid_claim(_messages):
    raw = _claim_answer(None)
    raw["qualification"]["status"] = "not_a_status"
    return raw


@pytest.mark.parametrize("answer", [_raise_provider, _invalid_claim])
def test_claim_fallback_records_are_not_kept(answer):
    states = []
    _run_claims(_Client(answer), checkpoint_callback=states.append)
    assert states == []


def test_equations_answered_before_interruption_are_not_asked_again():
    _, full = _run_equations(_Client(_eq_answer))
    state = _interrupt(_run_equations, _eq_answer, 2)
    client = _Client(_eq_answer)
    agent, resumed = _run_equations(client, checkpoint=state)
    assert client.calls == 1
    assert agent.resumed_equations == 2

    def comparable(result):
        out = [asdict(r) for r in result.equations]
        for r in out:
            r.pop("candidate_trace_ids")  # 実行ごとに変わる乱数入りの ID
        return out

    assert comparable(resumed) == comparable(full)
    # 再利用した式も、今回の候補の ID を指す
    ids = {c.candidate_id for c in resumed.equation_candidates}
    assert all(r.candidate_trace_ids and set(r.candidate_trace_ids) <= ids for r in resumed.equations)
    assert sorted(i.rule_id for i in resumed.validation_issues) == sorted(
        i.rule_id for i in full.validation_issues
    )


def test_inline_equation_whose_id_carries_the_run_local_candidate_id_is_reused():
    # 本文中の式の equation_id は乱数入りの candidate_id から作られ、プロンプトにも載る
    structure = eq._structure()
    structure.blocks[0].text = "We assume $H = T + V$ holds for the prefactor."
    states = []
    first = _Client(_eq_answer)
    _run_equations(first, structure, checkpoint_callback=states.append)
    assert any("H = T + V" in content for content in first.asked)
    client = _Client(_eq_answer)
    agent, resumed = _run_equations(client, structure, checkpoint=json.loads(json.dumps(states[-1])))
    assert client.calls == 0
    assert agent.resumed_equations == first.calls
    record_ids = {r.equation_id for r in resumed.equations}
    assert {c.accepted_equation_id for c in resumed.equation_candidates if c.accepted_equation_id} == record_ids
    inline = [c for c in resumed.equation_candidates if "inline" in c.candidate_id]
    assert inline and any(inline[0].candidate_id in i for i in record_ids)


def test_changed_equation_is_asked_again():
    state = _interrupt(_run_equations, _eq_answer, 2)
    structure = eq._structure()
    structure.blocks[1].text = "N = a - b (1.1)"
    client = _Client(_eq_answer)
    _run_equations(client, structure, checkpoint=state)
    assert any("N = a - b" in content for content in client.asked)


def test_equation_fallback_records_are_not_kept():
    states = []
    _run_equations(_Client(_raise_provider), checkpoint_callback=states.append)
    _run_equations(
        _Client(lambda m: {**_eq_answer(m), "equation_type": "not_a_type"}),
        checkpoint_callback=states.append,
    )
    assert states == []


def test_equation_image_is_part_of_the_key_but_not_stored():
    image = SimpleNamespace(mime_type="image/png", data_base64="QUJD", page=1, bbox=[0, 0, 1, 1])

    def run(client, picture, **kw):
        agent = EquationSemanticsAgent()
        agent._llm_client = client
        agent._image_extractor = SimpleNamespace(crop_candidate=lambda *_: picture)
        return agent.run(eq._structure(), skeleton=eq._skeleton(), **kw)

    states = []
    run(_Client(_eq_answer), image, checkpoint_callback=states.append)
    assert "QUJD" not in json.dumps(states[-1])
    same = _Client(_eq_answer)
    result = run(same, image, checkpoint=states[-1])
    assert same.calls == 0
    assert all(r.source_extraction.source_image["data_base64"] == "QUJD" for r in result.equations)
    other = _Client(_eq_answer)
    run(other, SimpleNamespace(**{**image.__dict__, "data_base64": "REVG"}), checkpoint=states[-1])
    assert other.calls == 3


@pytest.mark.parametrize("state", [
    None, "broken", {"version": 0, "items": {}}, {"version": 1, "items": ["x"]},
])
def test_unreadable_state_means_every_item_is_asked(state):
    client = _Client(_claim_answer)
    _run_claims(client, checkpoint=state)
    assert client.calls == 3


def test_unreadable_record_is_asked_again():
    state = _interrupt(_run_claims, _claim_answer, 2)
    broken, _kept = state["items"]
    state["items"][broken] = {"unexpected": 1}
    client = _Client(_claim_answer)
    assert _run_claims(client, checkpoint=state).summary_stats["resumed_spans"] == 1
    assert client.calls == 2


def test_failing_callback_does_not_stop_the_stage():
    def boom(_state):
        raise RuntimeError("db down")

    assert len(_run_claims(_Client(_claim_answer), checkpoint_callback=boom).qualified_spans) == 3
    assert len(_run_equations(_Client(_eq_answer), checkpoint_callback=boom)[1].equations) == 3


def test_unserializable_input_is_never_reused():
    assert item_fingerprint({"x": object()}) is None
    done = ItemCheckpoint(None, lambda _s: pytest.fail("must not save"))
    done.record(None, {"a": 1})
    assert done.restore(None, dict) is None
