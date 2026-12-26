"""IK-1459: 語の無い reject 候補と、不採択の補助軸の語彙違反に LLM を使わない。"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from episteme_graph.agents.claim_qualification.agent import ClaimQualificationAgent
from episteme_graph.agents.claim_qualification.schema import (
    NO_PROSE_REJECT_REASON,
    deterministic_reject_reason,
    has_no_words,
)
from episteme_graph.agents.rhetorical_role.schema import BlockRoleAnnotation
from tests.agents.claim_qualification.test_agent import _response, _skeleton, _structure
from tests.agents.claim_qualification.test_deterministic_reject import _roles, _span


@pytest.mark.parametrize("text,expected", [
    ("(54)", True), (". ( 16 )", True), ("= 24pt", True), ("(20,30)", True),
    ("respectively.", False), ("$x = 1$", False), (r"\(a\)", False), ("質量", False),
])
def test_has_no_words(text, expected):
    assert has_no_words(text) is expected


def test_wordless_unknown_reject_candidate_is_recorded_without_llm():
    agent = ClaimQualificationAgent()
    roles = _roles([BlockRoleAnnotation("b1", None, None, [
        _span("s1", "(54)", ["unknown"], claim=False, reject=True),
    ])])
    with patch.object(agent._llm_client, "generate") as generate:
        result = agent.run(_structure(), _skeleton(), roles)
    generate.assert_not_called()
    assert result.rejected_spans[0]["text"] == "(54)"
    assert result.rejected_spans[0]["reason"] == NO_PROSE_REJECT_REASON
    details = result.summary_stats["coverage"]["details"]
    assert details["skipped_reject_candidates"][0]["reason"] == NO_PROSE_REJECT_REASON


@pytest.mark.parametrize("span", [
    _span("s", "(54)", ["unknown"], claim=False, reject=False),
    _span("s", "(54)", ["unknown", "definition"], claim=False, reject=True),
    _span("s", "The curve bends down.", ["figure_narration"], claim=False, reject=True),
    _span("s", "The eigenvalues are given by:", ["result"], claim=True, reject=False),
    _span("s", "- spectral evolution during the burst.", ["uncertainty"], claim=True, reject=False),
])
def test_spans_that_may_carry_a_claim_still_go_to_the_llm(span):
    assert deterministic_reject_reason(span) is None


def _run_with_axis(status, tier, **axes):
    agent = ClaimQualificationAgent()
    roles = _roles([BlockRoleAnnotation("b3", "sec_1", None, [
        _span("s3", "Reference [6] employed the BGL approach.", ["prior_work"], claim=False, reject=False),
    ])])
    bad = _response("s3", "b3", "Reference [6] employed the BGL approach.", ["prior_work"],
                    status, tier, "prior_work")
    bad["qualification"].update(axes)
    good = _response("s3", "b3", "Reference [6] employed the BGL approach.", ["prior_work"],
                     status, tier, "prior_work")
    with patch.object(agent._llm_client, "generate", side_effect=[bad, good, good]) as generate:
        return agent.run(_structure(), _skeleton(), roles), generate.call_count


def test_rejected_span_with_out_of_vocab_axis_is_not_asked_again():
    result, calls = _run_with_axis("rejected", "prior_work", granularity="unclear")
    assert calls == 1
    q = result.rejected_spans[0]["qualification"]
    assert q["granularity"] == "too_narrow"
    assert q["claim_tier"] == "prior_work"
    assert q["llm_out_of_vocab"] == {"granularity": "unclear"}
    assert not [i for i in result.validation_issues if i.severity == "error"]


def test_accepted_span_with_out_of_vocab_axis_is_still_repaired():
    _result, calls = _run_with_axis("accepted", "prior_work", evidence_adequacy="partial")
    assert calls == 2
