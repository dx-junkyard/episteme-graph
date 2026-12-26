"""略語の点で割られた span を結び直す（IK-1422・LN5 の ``…unless $x_0 = x_1$, i.e.`` / ``if $\\gamma$ is a loop.``）。"""
from __future__ import annotations

from episteme_graph.agents.rhetorical_role.repair import _parse_block_annotation
from episteme_graph.agents.rhetorical_role.schema import RoleLLMInput

BLOCK = (
    "This should be discouraged since the group element depends on the trivialization we choose "
    r"unless $x_0 = x_1$, i.e. if $\gamma$ is a loop. Holonomies are gauge covariant."
)


def _input() -> RoleLLMInput:
    return RoleLLMInput(
        document_id="doc", cartridge_id=None, block_id="tex_b42", section_id="sec_6",
        section_title="Parallel transport", backbone_block_type=None, headline_claim=None,
        block_text=BLOCK, prev_text=None, next_text=None,
    )


def _span(text, labels=("definition",), claim=True):
    start = BLOCK.index(text)
    return {"text": text, "char_start": start, "char_end": start + len(text), "role_labels": list(labels),
            "is_claim_candidate": claim, "is_reject_candidate": False, "confidence": 0.8, "reason": "r"}


def test_split_after_ie_is_merged():
    first = r"This should be discouraged since the group element depends on the trivialization we choose unless $x_0 = x_1$, i.e."
    second = r"if $\gamma$ is a loop."
    third = "Holonomies are gauge covariant."
    ann = _parse_block_annotation(
        {"span_annotations": [_span(first), _span(second, ("assumption",), False), _span(third)]}, _input()
    )
    texts = [s.text for s in ann.span_annotations]
    assert texts == [first + " " + second, third]
    merged = ann.span_annotations[0]
    assert merged.role_labels == ["definition", "assumption"]
    assert merged.is_claim_candidate is True
    assert BLOCK[merged.char_start:merged.char_end] == merged.text


def test_real_sentence_end_is_not_merged():
    first = r"if $\gamma$ is a loop."
    third = "Holonomies are gauge covariant."
    ann = _parse_block_annotation({"span_annotations": [_span(first), _span(third)]}, _input())
    assert [s.text for s in ann.span_annotations] == [first, third]
