"""採否が「単独では文にならない」とした span の主張（IK-1484）。"""
from __future__ import annotations

from types import SimpleNamespace

from episteme_graph.agents.claim_object_builder.builder import ClaimObjectBuilder
from episteme_graph.agents.claim_object_builder.downstream_claims import match_span_record

HINT = r"The operator $\hat{H}[N]:=\hat{T}[N]-\hat{E}[N]$ is anomaly-free."


def _span(text="is anomaly-free.", hint=HINT, granularity="too_narrow",
          adequacy="sufficient", block_id="b2"):
    return SimpleNamespace(
        span_id="s1", block_id=block_id, section_id="sec_1", text=text,
        role_labels=["result"], confidence=0.7, reason="r", atomic_claims=[],
        qualification={
            "status": "accepted", "claim_tier": "paper_core",
            "claim_type_candidate": "result", "granularity": granularity,
            "evidence_adequacy": adequacy, "reviewability": "moderate",
        },
        edit_suggestions={"should_split": False, "should_merge_with_prev": True,
                          "should_merge_with_next": False, "normalized_text_hint": hint},
    )


def _registry():
    return SimpleNamespace(records=[SimpleNamespace(
        evidence_id="ev_1", evidence_role="source_quote",
        evidence_text="is anomaly-free. Proof follows.",
        source=SimpleNamespace(block_id="b2"),
    )])


def _build(span):
    return ClaimObjectBuilder(evidence_registry=_registry()).build("doc", [span])


def test_supplied_wording_becomes_the_claim_text():
    (claim,) = _build(_span()).claims
    assert claim.text == claim.normalized_text == HINT
    assert claim.is_atomic
    # 補った文は原文ではない: 支持は上げず、元の span を残し、根拠の参照は変えない。
    assert claim.support_status == "partially_source_backed"
    assert "'is anomaly-free.'" in claim.qualification_reason
    assert claim.source_evidence_ids == ["ev_1"]
    assert claim.source_span_ids == ["s1"]


def test_weaker_support_is_not_raised():
    (claim,) = _build(_span(adequacy="broken")).claims
    assert claim.support_status == "review_required"


def test_fragment_without_usable_wording_is_kept_for_review():
    for hint in ("", "is anomaly-free.", "It is anomaly-free.",
                 "The operator is defined above. The operator is anomaly-free."):
        result = _build(_span(hint=hint))
        (claim,) = result.claims
        assert claim.text == "is anomaly-free."
        assert not claim.is_atomic
        assert claim.support_status == "review_required"
        assert "claim_fragment_review_required" in {i.rule_id for i in result.validation_issues}


def test_standalone_span_keeps_its_own_text():
    text = "The Euclidean operator is non-anomalous."
    (claim,) = _build(_span(text=text, granularity="good")).claims
    assert claim.text == text
    assert claim.support_status == "source_backed"
    assert claim.qualification_reason is None


def test_supplied_wording_is_matched_back_to_its_span():
    span = _span()
    other = _span(text="Another sentence.", hint="", block_id="b9")
    (claim,) = _build(span).claims
    assert match_span_record(claim, [other, span]) is span
