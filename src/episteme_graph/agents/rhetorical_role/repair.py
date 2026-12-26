"""Repair helpers for RhetoricalRoleAgent.

Offset ownership (2026-09-19)
-----------------------------
The validator requires ``block_text[char_start:char_end] == span.text`` — the
span must be a *verbatim* slice of the block, otherwise every downstream
consumer (claim_qualification / evidence_registry) would quote text the paper
does not contain. That rule stays.

What changed is **who computes the offsets**. Asking an LLM to count characters
inside a ~1,800 character block is a task it fails at systematically: on the
2026-09-15 corpus 65〜98 % of the spans ended as
``reason == "Repair failed after max attempts"`` (role ``unknown`` /
``confidence 0.0`` / ``is_claim_candidate False``), and only short fragments
survived. The LLM's *judgement* (which text is a span, what role it carries) was
usually fine; only the arithmetic was wrong.

So the offsets are now resolved deterministically on our side
(:func:`resolve_span_offsets`): the span text the LLM returned is located inside
the block (exact → whitespace-normalized → head/tail anchor) and
``char_start`` / ``char_end`` are rewritten to the located range. A span whose
text cannot be located at all keeps the LLM's numbers and still fails
validation. The correction is recorded on the span
(:attr:`SpanAnnotation.offset_correction`) so nothing is silently rewritten (P4).

span_id の持ち主（2026-11-07, IK-1178）
--------------------------------------
``span_id`` は LLM に出させない。以前は出力スキーマに ``"span_id": "span_001"`` を置き、
LLM が block ごとに ``span_001`` から振っていたため、``span_id`` も、それから作る
claim_object_builder の agent claim_id（``claim_span_007``）も**1論文の中でさえ一意でなかった**
（IK-0930 の ``ClaimRefResolvers``・course_content_builder の 3 段の宛先・``legacy_ids`` の
``{block_id}:{span_id}`` はすべてこの穴埋め）。利用者の規則（2026-11-07）「LLM で作るとき、
変わってはならない識別子は LLM に作り直させず、システムが別に振って持つ」に従い、
位置を確かめた後に :func:`system_span_id` が block_id と本文上の位置から振る。
LLM の答えに ``span_id`` が紛れていても読まない（:func:`assign_span_ids` が上書きする）。
"""
from __future__ import annotations

import logging
import re
from dataclasses import replace

from episteme_graph.agents.llm_step import MAX_REPAIR_ATTEMPTS, run_repair_loop
from episteme_graph.agents.sentence_split import (
    NON_TERMINAL_ABBREVIATIONS,
    math_regions,
    position_in_math,
)

from .llm_client import RhetoricalRoleLLMClient
from .prompt import RhetoricalRolePromptFactory
from .window import OUTCOME_REPAIRED, WINDOW_REPAIR_ATTEMPTS
from .schema import (
    PRIOR_WORK_NOT_REJECT_NOTE,
    BlockRoleAnnotation,
    CartridgeContext,
    RoleLLMInput,
    RhetoricalRoleResult,
    SpanAnnotation,
    ValidationIssue,
    normalize_reject_flag,
)

logger = logging.getLogger(__name__)

_MAX_REPAIR_ATTEMPTS = MAX_REPAIR_ATTEMPTS

#: Reason string stamped on the single fallback span of a block whose repair
#: attempts were exhausted. The agent counts these for ``summary_stats``.
REPAIR_FAILED_REASON = "Repair failed after max attempts"

# ``offset_correction`` markers (kept on the span, never dropped).
OFFSET_CORRECTION_EXACT = "exact_match"
OFFSET_CORRECTION_WHITESPACE = "whitespace_normalized"
OFFSET_CORRECTION_ANCHOR = "head_tail_anchor"
#: span の境界が数式（``$…$`` / ``\\(…\\)`` / ``\\[…\\]``）の内側に落ちていたので、
#: 数式の外へ出した（2026-10-16, S2 seq 2750: ``$\\hat{N}_{ijk.`` で span が途切れた）。
OFFSET_CORRECTION_MATH_BOUNDARY = "math_boundary"
#: span を脚注の境目で分け、脚注の印を外した（IK-1490）。
OFFSET_CORRECTION_FOOTNOTE = "footnote_boundary"
#: TeX の取り込みが脚注に付ける印（正本は backend の ``tex_archive.FOOTNOTE_OPEN`` / ``FOOTNOTE_CLOSE``。
#: agents は backend を import しないので写しを持ち、一致は backend のテストで固定する）。
FOOTNOTE_OPEN = "（脚注: "
FOOTNOTE_CLOSE = "）"
FOOTNOTE_SPAN_NOTE = "footnote_text"
_ELLIPSIS = "…"
_MATH_TRAILING_PUNCT = ".,;:!?"


def snap_span_out_of_math(
    block_text: str,
    char_start: int,
    char_end: int,
    regions: list[tuple[int, int]],
    *,
    covered_until: int = 0,
) -> tuple[int, int, bool]:
    """span の境界を数式の外へ出す（数式は 1 トークン — 内側では切らない）。

    * 終わりが数式の内側 → 数式の終わりまで延ばし、直後の句読点 1 字も含める。
    * 始まりが数式の内側 → 直前の span がその数式を覆っていれば（``covered_until`` が
      数式の終わり以降）数式と句読点・空白の後ろへ進め、覆っていなければ数式の始まりへ戻す。
    戻り値の 3 つ目は動かしたかどうか。
    """
    moved = False
    if not (0 <= char_start < char_end <= len(block_text)):
        return char_start, char_end, False
    region = position_in_math(regions, char_end)
    if region is not None:
        char_end = region[1]
        if char_end < len(block_text) and block_text[char_end] in _MATH_TRAILING_PUNCT:
            char_end += 1
        moved = True
    region = position_in_math(regions, char_start)
    if region is not None:
        if covered_until >= region[1]:
            new_start = region[1]
            while new_start < len(block_text) and (
                block_text[new_start] in _MATH_TRAILING_PUNCT or block_text[new_start].isspace()
            ):
                new_start += 1
            char_start = min(new_start, char_end)
        else:
            char_start = region[0]
        moved = True
    return char_start, char_end, moved

#: Head / tail length used by the anchor fallback.
ANCHOR_LENGTH = 40

#: 位置の桁（ゼロ詰め）。``span_[0-9]{3,}`` / ``claim_span_[0-9]`` で内部 ID を捕まえる
#: 表示側・生成文側の網（display_projection / internal_id_text / uxsim）にそのまま掛かる形にする。
_SPAN_POS_WIDTH = 5
_UNSAFE_ID_CHARS = re.compile(r"[^A-Za-z0-9_]+")


def system_span_id(block_id: object, char_start: int, char_end: int) -> str:
    """span_id をシステムが振る（IK-1178）: ``span_{start:05d}_{end:05d}_{block_id}``。

    * 位置（``char_start`` / ``char_end``）は validator が逐語一致を確かめる本文上の範囲で、
      LLM の数え違いは :func:`resolve_span_offsets` が本文から引き直したもの。同じ本文・同じ
      範囲なら再実行しても同じ ID になり、block_id を含むので論文の中で一意になる。
    * 位置を先頭に置くのは、``span_<数字>`` / ``claim_span_<数字>`` を内部 ID として捕まえる
      既存の網（表示側の遮断・生成文からの除去）をそのまま効かせるため。
    * 文字は ``[A-Za-z0-9_]`` だけ（block_id の他の文字は ``_`` に）。claim_object_builder の
      ``claim_{safe(span_id)}`` が ``claim_`` + span_id そのものになり、``{block_id}:{span_id}``
      の ``:`` 区切り（persistence.claim_span_key / element_context）とも衝突しない。
    """
    block = _UNSAFE_ID_CHARS.sub("_", str(block_id or "")).strip("_") or "block"
    start = max(0, int(char_start))
    end = max(start, int(char_end))
    return f"span_{start:0{_SPAN_POS_WIDTH}d}_{end:0{_SPAN_POS_WIDTH}d}_{block}"


def assign_span_ids(
    annotations: list[BlockRoleAnnotation],
    *,
    taken: set[str] | None = None,
) -> list[BlockRoleAnnotation]:
    """各 span の ``span_id`` を位置から振り直す（LLM・旧 checkpoint の値は使わない）。

    同じ範囲の span が重なって出たとき（同じ block_id が文書に 2 度ある場合も）は、
    文書順に ``_d2`` / ``_d3`` … を付けて一意にする（落とさない — P4）。冪等。
    """
    seen: set[str] = taken if taken is not None else set()
    for annotation in annotations:
        for span in annotation.span_annotations:
            base = system_span_id(annotation.block_id, span.char_start, span.char_end)
            span_id = base
            n = 1
            while span_id in seen:
                n += 1
                span_id = f"{base}_d{n}"
            seen.add(span_id)
            span.span_id = span_id
    return annotations


class RhetoricalRoleRepairer:
    def repair(
        self,
        llm_input: RoleLLMInput,
        raw_output: dict,
        validation_issues: list[ValidationIssue],
        cartridge: CartridgeContext | None,
        llm_client: RhetoricalRoleLLMClient,
        prompt_factory: RhetoricalRolePromptFactory,
        validator: object,
    ) -> BlockRoleAnnotation:
        def _validate(annotation: BlockRoleAnnotation) -> list[ValidationIssue]:
            # The validator works on a whole result, so wrap the single block.
            partial = _single_result(llm_input, annotation)
            return validator.validate(  # type: ignore[attr-defined]
                partial, {llm_input.block_id: llm_input.block_text}, cartridge
            )

        return run_repair_loop(
            build_messages=lambda raw, issues: prompt_factory.build_repair_messages(
                llm_input, raw, issues, cartridge
            ),
            generate=lambda messages: llm_client.generate(messages),
            parse=lambda raw: _parse_block_annotation(raw, llm_input),
            validate=_validate,
            # Success yields the bare annotation (no validation_issues field).
            on_success=lambda annotation, _remaining: annotation,
            on_exhausted=lambda _issues: _fallback_annotation(
                llm_input, REPAIR_FAILED_REASON
            ),
            raw_output=raw_output,
            validation_issues=validation_issues,
            log_label="Rhetorical role",
        )


    def repair_window(
        self,
        unresolved: list[RoleLLMInput],
        raw_output: dict,
        validation_issues: list[ValidationIssue],
        cartridge: CartridgeContext | None,
        llm_client: RhetoricalRoleLLMClient,
        prompt_factory: RhetoricalRolePromptFactory,
        validate_block,
    ) -> dict[str, tuple[BlockRoleAnnotation, str]]:
        """Re-ask a window for its still-unresolved blocks (IK-0699).

        Each repair asks only the blocks that are still missing or invalid, and
        accumulates the blocks it answers validly. Returns those accepted blocks;
        whatever stays unresolved after :data:`WINDOW_REPAIR_ATTEMPTS` (or after
        an LLM exception) is absent, and the agent re-asks it through the
        single-block path — a window never drops a block.
        """
        state: dict = {"unresolved": list(unresolved), "accepted": {}, "issues": []}

        def _parse(raw: dict) -> dict:
            accepted, still, issues = parse_window_answer(
                raw, state["unresolved"], validate_block, outcome=OUTCOME_REPAIRED
            )
            state["accepted"].update(accepted)
            state["unresolved"] = still
            state["issues"] = issues
            return state

        return run_repair_loop(
            build_messages=lambda raw, issues: prompt_factory.build_window_repair_messages(
                state["unresolved"], raw if isinstance(raw, dict) else {}, issues, cartridge
            ),
            generate=lambda messages: llm_client.generate(messages),
            parse=_parse,
            validate=lambda st: st["issues"],
            on_success=lambda st, _remaining: st["accepted"],
            on_exhausted=lambda _issues: state["accepted"],
            raw_output=raw_output,
            validation_issues=validation_issues,
            log_label="Rhetorical role window",
            max_attempts=WINDOW_REPAIR_ATTEMPTS,
        )


def window_entries(raw_output) -> dict[str, dict]:
    """``{block_id: entry}`` from a window answer (first entry wins on duplicates)."""
    if isinstance(raw_output, dict):
        items = raw_output.get("block_annotations")
    elif isinstance(raw_output, list):
        items = raw_output
    else:
        items = None
    out: dict[str, dict] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        block_id = item.get("block_id")
        if block_id is None:
            continue
        out.setdefault(str(block_id), item)
    return out


def parse_window_answer(
    raw_output,
    window: list[RoleLLMInput],
    validate_block,
    *,
    outcome: str,
) -> tuple[dict[str, tuple[BlockRoleAnnotation, str]], list[RoleLLMInput], list[ValidationIssue]]:
    """Split a window answer into accepted blocks, unresolved blocks and their errors.

    Every entry is parsed with **its own** ``RoleLLMInput`` so that the span
    offsets are resolved server-side against that block's text only (IK-0331).
    A block with no entry or with a validation error stays unresolved.
    """
    entries_by_id = window_entries(raw_output)
    accepted: dict[str, tuple[BlockRoleAnnotation, str]] = {}
    unresolved: list[RoleLLMInput] = []
    issues: list[ValidationIssue] = []
    for llm_input in window:
        entry = entries_by_id.get(str(llm_input.block_id))
        if entry is None:
            unresolved.append(llm_input)
            issues.append(ValidationIssue(
                rule_id="window_block_missing",
                severity="error",
                message=f"block {llm_input.block_id} has no entry in block_annotations",
                field=f"block_annotations[{llm_input.block_id}]",
            ))
            continue
        annotation = _parse_block_annotation(entry, llm_input)
        annotation.block_id = llm_input.block_id
        block_errors = [
            i for i in validate_block(llm_input, annotation) if i.severity == "error"
        ]
        if block_errors:
            unresolved.append(llm_input)
            issues.extend(block_errors)
            continue
        accepted[str(llm_input.block_id)] = (annotation, outcome)
    return accepted, unresolved, issues


def _normalized_with_index(text: str) -> tuple[str, list[int]]:
    """Whitespace-collapsed text plus, per character, its original index."""
    chars: list[str] = []
    index: list[int] = []
    prev_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if prev_space:
                continue
            chars.append(" ")
            index.append(i)
            prev_space = True
        else:
            chars.append(ch)
            index.append(i)
            prev_space = False
    return "".join(chars), index


def _closest_occurrence(haystack: str, needle: str, hint: int) -> int:
    """Start index of the occurrence nearest ``hint`` (``-1`` when absent).

    Deterministic: ties go to the earlier occurrence.
    """
    if not needle:
        return -1
    positions: list[int] = []
    cursor = 0
    while True:
        found = haystack.find(needle, cursor)
        if found < 0:
            break
        positions.append(found)
        cursor = found + 1
    if not positions:
        return -1
    return min(positions, key=lambda pos: (abs(pos - hint), pos))


def resolve_span_offsets(
    block_text: str,
    span_text: str,
    char_start: int,
    char_end: int,
) -> tuple[int, int, str | None]:
    """Locate ``span_text`` inside ``block_text`` and return its real offsets.

    Returns ``(char_start, char_end, correction)``. ``correction`` is ``None``
    when the LLM's own offsets already quote the span verbatim **or** when the
    span text cannot be located (the caller keeps the LLM's numbers and the
    validator reports the mismatch as before — the "must be a verbatim slice"
    rule is not relaxed).

    Three deterministic strategies, in order:

    1. exact substring;
    2. whitespace-normalized substring (line wraps / double spaces in the block);
    3. head/tail anchor — the first and last :data:`ANCHOR_LENGTH` characters of
       the span are located and everything between them is taken, which recovers
       long spans the LLM copied with a typo in the middle.
    """
    text = str(span_text or "")
    block = str(block_text or "")
    if not block or not text:
        return char_start, char_end, None
    if 0 <= char_start < char_end <= len(block) and block[char_start:char_end] == text:
        return char_start, char_end, None

    hint = char_start if char_start > 0 else 0

    found = _closest_occurrence(block, text, hint)
    if found >= 0:
        return found, found + len(text), OFFSET_CORRECTION_EXACT

    norm_block, origin = _normalized_with_index(block)
    norm_span = " ".join(text.split())
    if not norm_span:
        return char_start, char_end, None

    found = _closest_occurrence(norm_block, norm_span, hint)
    if found >= 0:
        end = origin[found + len(norm_span) - 1] + 1
        return origin[found], end, OFFSET_CORRECTION_WHITESPACE

    if len(norm_span) >= 2 * ANCHOR_LENGTH:
        head = norm_span[:ANCHOR_LENGTH]
        tail = norm_span[-ANCHOR_LENGTH:]
        head_at = _closest_occurrence(norm_block, head, hint)
        if head_at >= 0:
            tail_at = norm_block.find(tail, head_at + len(head))
            if tail_at >= 0:
                end_norm = tail_at + len(tail)
                # Guard against an anchor pair that spans half the block.
                if end_norm - head_at <= 3 * len(norm_span) + 80:
                    return (
                        origin[head_at],
                        origin[end_norm - 1] + 1,
                        OFFSET_CORRECTION_ANCHOR,
                    )

    return char_start, char_end, None


def _coerce_offset(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _parse_block_annotation(raw: dict, llm_input: RoleLLMInput) -> BlockRoleAnnotation:
    if not isinstance(raw, dict):
        raw = {}
    raw_spans = raw.get("span_annotations", [])
    block_text = llm_input.block_text or ""
    spans: list[SpanAnnotation] = []
    regions = math_regions(block_text)
    covered_until = 0
    for span in raw_spans if isinstance(raw_spans, list) else []:
        if not isinstance(span, dict):
            continue
        confidence = span.get("confidence", 0.5)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.5
        text = str(span.get("text", ""))
        if llm_input.block_text_truncated and text.endswith(_ELLIPSIS):
            # 上限で切った印は本文の字ではない（原文と一致しない span になる — IK-1491）。
            text = text[: -len(_ELLIPSIS)].rstrip()
            if not text:
                continue
        char_start, char_end, correction = resolve_span_offsets(
            block_text,
            text,
            _coerce_offset(span.get("char_start", 0)),
            _coerce_offset(span.get("char_end", 0)),
        )
        if correction is not None:
            # 訂正したオフセットが指す本文を span.text にする。whitespace 正規化・
            # 頭尾アンカーの 2 戦略は「LLM が写した文字列」と「本文のスライス」が
            # 一致しない（改行・二重空白・中間の脱字）ので、そのままでは validator の
            # 逐語比較（``block_text[start:end] == span.text``）を通らず、せっかく
            # 位置を当てても修復失敗に数えられていた（2026-09-19 レビュー R-2）。
            # 検証基準は不変で、LLM の写しの方を本文に揃える（本文が正本）。
            text = block_text[char_start:char_end]
        if regions and block_text[char_start:char_end] == text:
            char_start, char_end, moved = snap_span_out_of_math(
                block_text, char_start, char_end, regions, covered_until=covered_until
            )
            if moved:
                text = block_text[char_start:char_end]
                correction = OFFSET_CORRECTION_MATH_BOUNDARY
        if block_text[char_start:char_end] == text:
            covered_until = max(covered_until, char_end)
        role_labels = list(span.get("role_labels", ["unknown"]))
        is_reject, reject_changed = normalize_reject_flag(
            role_labels, bool(span.get("is_reject_candidate", False))
        )
        span_reason = str(span.get("reason", ""))
        if reject_changed:
            span_reason = (
                f"{span_reason}; {PRIOR_WORK_NOT_REJECT_NOTE}"
                if span_reason else PRIOR_WORK_NOT_REJECT_NOTE
            )
        spans.append(SpanAnnotation(
            # 仮の値。下の assign_span_ids が位置から振る（LLM の span_id は読まない — IK-1178）。
            span_id="",
            text=text,
            char_start=char_start,
            char_end=char_end,
            role_labels=role_labels,
            is_claim_candidate=bool(span.get("is_claim_candidate", False)),
            is_reject_candidate=is_reject,
            confidence=max(0.0, min(1.0, confidence)),
            reason=span_reason,
            offset_correction=correction,
        ))

    spans = merge_abbreviation_splits(spans, block_text)
    spans = split_spans_at_footnotes(spans, block_text)
    # block_id / section_id も入力の正本を使う（LLM の写しは読まない — IK-1178）。
    annotation = BlockRoleAnnotation(
        block_id=llm_input.block_id,
        section_id=llm_input.section_id,
        backbone_block_type=llm_input.backbone_block_type,
        span_annotations=spans,
    )
    assign_span_ids([annotation])
    return annotation


def _ends_with_non_terminal_abbreviation(text: str) -> bool:
    stripped = (text or "").rstrip()
    if not stripped.endswith("."):
        return False
    parts = stripped.split()
    if not parts:
        return False
    token = parts[-1].lstrip("([{\"'“‘«").lower().rstrip(".")
    if len(parts) >= 2 and token == "al" and parts[-2].lower() == "et":
        token = "et al"
    return token in NON_TERMINAL_ABBREVIATIONS


def merge_abbreviation_splits(spans: list[SpanAnnotation], block_text: str) -> list[SpanAnnotation]:
    """略語の点（``i.e.`` / ``e.g.`` / ``cf.`` / ``et al.`` / ``Fig.``）で切られた隣どうしの span を 1 つに戻す。

    LLM が略語の点を文の終わりと読んで ``…unless $x_0 = x_1$, i.e.`` と ``if $\\gamma$ is a loop.`` に
    割ると、後の span は主語の無い断片になる（IK-1422）。文分割の正本
    （``sentence_split.NON_TERMINAL_ABBREVIATIONS``）と同じ略語の表で判定し、本文で隣接する
    （間が空白だけの）逐語の span だけを結ぶ。役割は両方を残し、主張の候補はどちらかが候補なら候補。
    """
    if len(spans) < 2 or not block_text:
        return spans
    out: list[SpanAnnotation] = []
    for span in spans:
        prev = out[-1] if out else None
        if (
            prev is not None
            and block_text[prev.char_start:prev.char_end] == prev.text
            and block_text[span.char_start:span.char_end] == span.text
            and prev.char_end <= span.char_start
            and not block_text[prev.char_end:span.char_start].strip()
            and _ends_with_non_terminal_abbreviation(prev.text)
        ):
            labels = list(prev.role_labels)
            for label in span.role_labels:
                if label not in labels:
                    labels.append(label)
            if len(labels) > 1 and "unknown" in labels:
                labels.remove("unknown")
            reasons = [r for r in (prev.reason, span.reason) if r]
            out[-1] = SpanAnnotation(
                span_id="",
                text=block_text[prev.char_start:span.char_end],
                char_start=prev.char_start,
                char_end=span.char_end,
                role_labels=labels,
                is_claim_candidate=prev.is_claim_candidate or span.is_claim_candidate,
                is_reject_candidate=prev.is_reject_candidate and span.is_reject_candidate,
                confidence=min(prev.confidence, span.confidence),
                reason="; ".join(reasons),
                offset_correction=prev.offset_correction or span.offset_correction,
            )
            continue
        out.append(span)
    return out


def footnote_regions(text: str) -> list[tuple[int, int, int, int]]:
    """本文中の「（脚注: …）」の範囲。(印の始まり, 中身の始まり, 中身の終わり, 印の終わり) の並び。

    入れ子の脚注と、脚注の中の全角括弧は外側の 1 つに含める。閉じが無ければ（上限で切れた本文）末尾まで。
    """
    regions: list[tuple[int, int, int, int]] = []
    pos = 0
    while (start := (text or "").find(FOOTNOTE_OPEN, pos)) >= 0:
        inner = start + len(FOOTNOTE_OPEN)
        depth, index = 1, inner
        while index < len(text) and depth:
            depth += {"（": 1, FOOTNOTE_CLOSE: -1}.get(text[index], 0)
            index += 1
        regions.append((start, inner, index if depth else index - 1, index))
        pos = index
    return regions


def split_spans_at_footnotes(spans: list[SpanAnnotation], block_text: str) -> list[SpanAnnotation]:
    """span を脚注の境目で分け、脚注の印（「（脚注: 」「）」）を span の本文から外す（IK-1490）。

    印は取り込みが付けた目印で、論文の字ではない。本文の文と脚注は別の文なので、1 つの span に混ざって
    いれば分ける（役割は両方に引き継ぐ — 落とさない）。脚注の部分には理由に印を残す。逐語の span だけを扱う。
    """
    regions = footnote_regions(block_text)
    if not regions:
        return spans
    out: list[SpanAnnotation] = []
    for span in spans:
        touched = [r for r in regions if r[0] < span.char_end and span.char_start < r[3]]
        if not touched or block_text[span.char_start:span.char_end] != span.text:
            out.append(span)
            continue
        pieces: list[tuple[int, int, bool]] = []
        cursor = span.char_start
        for start, inner, inner_end, end in touched:
            pieces.append((cursor, min(start, span.char_end), False))
            pieces.append((max(inner, span.char_start), min(inner_end, span.char_end), True))
            cursor = max(cursor, end)
        pieces.append((cursor, span.char_end, False))
        kept: list[SpanAnnotation] = []
        for start, end, in_footnote in pieces:
            while start < end and block_text[start].isspace():
                start += 1
            while end > start and block_text[end - 1].isspace():
                end -= 1
            if start >= end or not re.search(r"\w", block_text[start:end]):
                continue
            reasons = [r for r in (span.reason, FOOTNOTE_SPAN_NOTE if in_footnote else "") if r]
            kept.append(replace(
                span,
                text=block_text[start:end],
                char_start=start,
                char_end=end,
                role_labels=list(span.role_labels),
                reason="; ".join(reasons),
                offset_correction=OFFSET_CORRECTION_FOOTNOTE,
            ))
        out.extend(kept or [span])
    return out


def _fallback_annotation(llm_input: RoleLLMInput, reason: str) -> BlockRoleAnnotation:
    text = llm_input.block_text
    if llm_input.block_text_truncated and text.endswith(_ELLIPSIS):
        text = text[: -len(_ELLIPSIS)]
    annotation = BlockRoleAnnotation(
        block_id=llm_input.block_id,
        section_id=llm_input.section_id,
        backbone_block_type=llm_input.backbone_block_type,
        span_annotations=[SpanAnnotation(
            span_id="",
            text=text,
            char_start=0,
            char_end=len(text),
            role_labels=["unknown"],
            is_claim_candidate=False,
            is_reject_candidate=False,
            confidence=0.0,
            reason=reason,
        )],
    )
    assign_span_ids([annotation])
    return annotation


def is_repair_failed_annotation(annotation: BlockRoleAnnotation) -> bool:
    """True for the whole-block fallback produced when repair was exhausted."""
    spans = annotation.span_annotations or []
    return len(spans) == 1 and spans[0].reason == REPAIR_FAILED_REASON


def _single_result(
    llm_input: RoleLLMInput,
    annotation: BlockRoleAnnotation,
) -> RhetoricalRoleResult:
    claim_count = sum(1 for s in annotation.span_annotations if s.is_claim_candidate)
    reject_count = sum(1 for s in annotation.span_annotations if s.is_reject_candidate)
    return RhetoricalRoleResult(
        document_id=llm_input.document_id,
        cartridge_id=llm_input.cartridge_id,
        role_annotations=[annotation],
        summary_stats={
            "claim_candidate_spans": claim_count,
            "reject_candidate_spans": reject_count,
        },
    )
