"""span の境目: 脚注の印（IK-1490）と、上限で切った印「…」（IK-1491）。"""
from __future__ import annotations

from episteme_graph.agents.rhetorical_role.repair import (
    FOOTNOTE_SPAN_NOTE,
    OFFSET_CORRECTION_FOOTNOTE,
    _fallback_annotation,
    _parse_block_annotation,
)
from episteme_graph.agents.rhetorical_role.schema import RoleLLMInput


def _input(block_text: str, truncated: bool = False) -> RoleLLMInput:
    return RoleLLMInput(
        document_id="d", cartridge_id=None, block_id="b1", section_id="s1", section_title=None,
        backbone_block_type=None, headline_claim=None, block_text=block_text, prev_text=None, next_text=None,
        block_text_truncated=truncated,
    )


def _spans(block_text: str, *texts: str, truncated: bool = False):
    raw = {"span_annotations": [
        {"text": t, "char_start": 0, "char_end": 0, "role_labels": ["result"], "is_claim_candidate": True,
         "confidence": 0.8, "reason": "r"} for t in texts
    ]}
    spans = _parse_block_annotation(raw, _input(block_text, truncated)).span_annotations
    for span in spans:
        assert block_text[span.char_start:span.char_end] == span.text
    assert len({s.span_id for s in spans}) == len(spans)
    return spans


NOTE = "（脚注: The area also varies（see text）. We average it.）"
BLOCK = f"The flux is constant.{NOTE} The slope is small."


def test_footnote_only_span_loses_its_markers():
    [span] = _spans(BLOCK, NOTE)
    assert span.text == "The area also varies（see text）. We average it."
    assert span.offset_correction == OFFSET_CORRECTION_FOOTNOTE
    assert FOOTNOTE_SPAN_NOTE in span.reason


def test_span_mixing_body_and_footnote_is_split():
    spans = _spans(BLOCK, BLOCK)
    assert [s.text for s in spans] == [
        "The flux is constant.", "The area also varies（see text）. We average it.", "The slope is small.",
    ]
    assert all(s.role_labels == ["result"] and s.is_claim_candidate for s in spans)
    assert [FOOTNOTE_SPAN_NOTE in s.reason for s in spans] == [False, True, False]


def test_spans_cut_inside_a_footnote():
    spans = _spans(BLOCK, "（脚注: The area also varies（see text）.", "We average it.）")
    assert [s.text for s in spans] == ["The area also varies（see text）.", "We average it."]


def test_unclosed_footnote_runs_to_the_end():
    [span] = _spans("The flux is constant.（脚注: The area varies.", "（脚注: The area varies.")
    assert span.text == "The area varies."


def test_block_without_footnote_is_unchanged():
    [span] = _spans("The flux（total）is constant.", "The flux（total）is constant.")
    assert span.offset_correction is not None and span.reason == "r"


def test_truncation_mark_is_not_part_of_a_span():
    block = "The flux is constant. The slope is small.…"
    spans = _spans(block, "The flux is constant.", "The slope is small.…", "…", truncated=True)
    assert [s.text for s in spans] == ["The flux is constant.", "The slope is small."]
    assert _fallback_annotation(_input(block, True), "x").span_annotations[0].text == block[:-1]


def test_authors_own_ellipsis_is_kept():
    [span] = _spans("The series is one, two, three…", "The series is one, two, three…")
    assert span.text.endswith("…")
