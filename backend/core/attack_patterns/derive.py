"""攻略の型のライブラリ — 攻略の読み取りからの読み時の導出（保存しない・§8）。

設計: ``docs/features/attack_pattern_library_design.md`` §7.2（参照の解決）/ §8（読み時に導くもの）。

- 参照（主張・手順の stable_key）を読むたびに live 行へ解決する。解決できない参照は落として事実文
  「元の文は解析のやり直しで置き換わりました」（参照の再係留の表には載せない）。
- **論文の筋**: 確定した読み取りを、使った手順の理論の段階（理論モジュールが段階に使うのと同じ導出 =
  操作の語 → A層の ``stage_for_edge_type``）の順に並べる。手順の無いもの・段階が引けないものは末尾に
  「順は決められません」。順そのものを型としては言わない（§18.5）。理論モジュールの builder は呼ばない
  （読み取りを渡さない = AK10）。
- **何についてか**: 読み取りの行の ``about_entry_ids``（妨げの文の主張に付いた概念の接地から決定論で引いた値）。
- **現れる論文**: 閲覧できる教材の題だけ。閲覧できない教材があるかは真偽の 1 文（題・数を出さない）。
- **攻略の表 / 同じ妨げ・別の攻略の組 / 2 本の論文の比較**: 確定した読み取りだけで作る（AK3）。
- 数（本数・割合・確信度）を出さない（AK7）。良し悪しを付けない（AK6）。

DB を読む関数（``load_*``）は SELECT のみ。それ以外は純関数。FastAPI / LLM を import しない。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.attack_patterns import readings_store, resolve, schema, vocab

logger = logging.getLogger(__name__)

_CLAIMS_BY_KEY_SQL = """
    SELECT id::text AS id, stable_key, text, concepts, source_scope
      FROM theory_claims_live
     WHERE document_id = CAST(:document_id AS uuid)
       AND stable_key = ANY(:keys)
"""

_STEPS_BY_KEY_SQL = """
    SELECT id::text AS id, stable_key, agent_derivation_id, agent_step_id, step_index, operation
      FROM knowledge_derivation_steps
     WHERE document_id = CAST(:document_id AS uuid)
       AND superseded_at IS NULL
       AND stable_key = ANY(:keys)
"""

_ENTRY_NAMES_SQL = """
    SELECT id::text AS id, name
      FROM library_entries
     WHERE id = ANY(CAST(:ids AS uuid[]))
       AND status = 'active'
       AND review_status <> 'dismissed'
"""

_EVIDENCE_BY_BLOCK_SQL = """
    SELECT block_id, section_id, span_start, span_end, evidence_text, evidence_role
      FROM knowledge_evidence
     WHERE document_id = CAST(:document_id AS uuid)
       AND superseded_at IS NULL
       AND block_id = ANY(:blocks)
       AND evidence_role IN ('sentence_quote', 'source_quote')
"""

CLAIM_TEXT_CHARS = 600

#: 原文の逐語の範囲（その文そのもの / その文を含む段落）。
QUOTE_SCOPE_SENTENCE = "sentence"
QUOTE_SCOPE_PARAGRAPH = "paragraph"

_SPAN_ID_RE = re.compile(r"^span_(\d+)_(\d+)_")


def _clean(text: Any, limit: int = CLAIM_TEXT_CHARS) -> str:
    from core.text_hygiene import strip_control_sequences

    return " ".join(strip_control_sequences(str(text or "")).split())[:limit]


# ---------------------------------------------------------------------------
# 読み出し（SELECT のみ）
# ---------------------------------------------------------------------------


def collect_keys(rows: Iterable[Mapping[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    claims: set[str] = set()
    steps: set[str] = set()
    entries: set[str] = set()
    for row in rows or []:
        claims.update(row.get("obstacle_claim_keys") or [])
        claims.update(row.get("concession_claim_keys") or [])
        steps.update(row.get("step_keys") or [])
        entries.update(row.get("about_entry_ids") or [])
    return sorted(claims), sorted(steps), sorted(entries)


def load_ref_index(session: Any, document_id: str, rows: Iterable[Mapping[str, Any]]) -> dict:
    """``{"claims": {stable_key: {claim_id, text, about_entry_ids}}, "steps": {stable_key: {step_id, step_ref, operation, step_index}}}``。"""
    from core.attack_patterns.material import concept_entry_ids, step_ref_of

    rows = list(rows or [])
    claim_keys, step_keys, _entries = collect_keys(rows)
    claims: dict[str, dict] = {}
    steps: dict[str, dict] = {}
    if claim_keys:
        for raw in session.execute(
            sa_text(_CLAIMS_BY_KEY_SQL), {"document_id": document_id, "keys": claim_keys}
        ).mappings().fetchall():
            scope = _scope_dict(raw.get("source_scope"))
            claims[str(raw.get("stable_key"))] = {
                "claim_id": str(raw.get("id") or ""),
                "text": _clean(raw.get("text")),
                "about_entry_ids": concept_entry_ids(raw.get("concepts")),
                "block_id": str(scope.get("block_id") or ""),
                "section_id": str(scope.get("section_id") or ""),
                "span": _span_of(scope.get("span_id")),
            }
        _attach_source_quotes(session, document_id, claims)
    if step_keys:
        for raw in session.execute(
            sa_text(_STEPS_BY_KEY_SQL), {"document_id": document_id, "keys": step_keys}
        ).mappings().fetchall():
            steps[str(raw.get("stable_key"))] = {
                "step_id": str(raw.get("id") or ""),
                "step_ref": step_ref_of(raw),
                "operation": str(raw.get("operation") or ""),
                "step_index": raw.get("step_index"),
            }
    return {"claims": claims, "steps": steps}


def _scope_dict(value: Any) -> dict:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            import json

            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _span_of(span_id: Any) -> tuple[int, int] | None:
    """``span_{start}_{end}_{block}`` の形なら ``(start, end)``。形が違えば ``None``（推測しない）。"""
    match = _SPAN_ID_RE.match(str(span_id or ""))
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


_QUOTE_KEY_TRAIL = " \t.。．!！?？,，、;；:：\"'“”‘’「」『』"


def sentence_key(text: Any) -> str:
    """同じ文かを見分けるキー（大文字小文字・空白・末尾の句点や引用符の違いを畳む）。純関数。

    手法のカードの「原文の根拠」・攻略の読み取りの「妨げ / 手放したもの」で、同じ文を 2 回出さないための正本
    （ks_loop 第 2 周 Y4・Y8 / IK-1343・IK-1344）。数式の中身（``$…$``）は変えない。
    """
    body = " ".join(str(text or "").split()).casefold()
    return body.strip(_QUOTE_KEY_TRAIL)


def _dollar_count(text: str, end: int) -> int:
    count = 0
    index = 0
    while index < end:
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "$":
            count += 1
        index += 1
    return count


def window_around(paragraph: str, start: int, end: int, limit: int = CLAIM_TEXT_CHARS) -> str:
    """段落 ``paragraph`` を、当の文 ``[start, end)`` を含む ``limit`` 字前後の窓で切る（Y6）。

    前後を切ったときは :data:`schema.QUOTE_ELLIPSIS` で省いたことを示す。語の途中・``$…$`` の途中では切らない。
    当の文そのものが ``limit`` より長いときは当の文の頭から切る。純関数。
    """
    text = paragraph
    if len(text) <= limit:
        return text
    start = max(0, min(start, len(text)))
    end = max(start, min(end, len(text)))
    length = end - start
    if length >= limit:
        lo, hi = start, start + limit
    else:
        extra = limit - length
        lo = max(0, start - extra // 2)
        hi = min(len(text), end + (extra - (start - lo)))
        if hi == len(text):
            lo = min(start, max(0, len(text) - limit))
    # 語の途中で切らない（左は次の空白の後ろへ、右は直前の空白へ）。
    if lo > 0 and not text[lo - 1].isspace():
        nxt = text.find(" ", lo)
        if 0 <= nxt < start:
            lo = nxt + 1
    if hi < len(text) and not text[hi].isspace():
        prv = text.rfind(" ", 0, hi)
        if prv > max(lo, end - 1):
            hi = prv
    # $…$ の途中で切らない。
    if _dollar_count(text, lo) % 2 == 1:
        close = text.find("$", lo)
        if 0 <= close < start:
            lo = close + 1
    if _dollar_count(text, hi) % 2 == 1:
        opening = text.rfind("$", 0, hi)
        if opening > lo and opening >= end:
            hi = opening
    head = schema.QUOTE_ELLIPSIS if lo > 0 else ""
    tail = schema.QUOTE_ELLIPSIS if hi < len(text) else ""
    return head + text[lo:hi].strip() + tail


def pick_source_quote(claim: Mapping[str, Any], evidence_rows: Iterable[Mapping[str, Any]]) -> dict | None:
    """主張の在りか（ブロックと文の範囲）に一致する論文の逐語を選ぶ（純関数・推測しない）。

    1. 同じブロックで範囲が完全に一致する文 → ``scope="sentence"``。
    2. 範囲が読めない（``span_006`` の形）とき、主張の文と同じ文（:func:`sentence_key` が一致）がブロックの
       文の中にあれば → ``scope="sentence"``（Y6: 段落の頭で切れて当の文に届かないのを防ぐ）。
    3. 範囲を含む段落（範囲が読めないときはそのブロックの段落）→ ``scope="paragraph"``。段落が長いときは、
       当の文（範囲、または段落の中に見つかる主張の文）を含む窓で切る（:func:`window_around`）。
    どれも無ければ ``None``（解析の書き換えを原文と言わない）。
    """
    block = str(claim.get("block_id") or "")
    if not block:
        return None
    rows = [r for r in evidence_rows or [] if str(r.get("block_id") or "") == block
            and str(r.get("evidence_text") or "").strip()]
    span = claim.get("span")
    sentences = [r for r in rows if r.get("evidence_role") == "sentence_quote"]
    if span:
        for r in sentences:
            if (r.get("span_start"), r.get("span_end")) == tuple(span):
                return {"text": _clean(r.get("evidence_text")), "scope": QUOTE_SCOPE_SENTENCE,
                        "section_id": str(r.get("section_id") or claim.get("section_id") or "")}
    claim_key = sentence_key(claim.get("text"))
    if not span and claim_key:
        for r in sentences:
            if sentence_key(r.get("evidence_text")) == claim_key:
                return {"text": _clean(r.get("evidence_text")), "scope": QUOTE_SCOPE_SENTENCE,
                        "section_id": str(r.get("section_id") or claim.get("section_id") or "")}
    paragraphs = [r for r in rows if r.get("evidence_role") == "source_quote"]
    if span:
        paragraphs = [r for r in paragraphs
                      if (r.get("span_start") or 0) <= span[0] and span[1] <= (r.get("span_end") or 0)]
    if not paragraphs:
        return None
    paragraphs.sort(key=lambda r: (r.get("span_start") or 0))
    r = paragraphs[0]
    full = _clean(r.get("evidence_text"), limit=1_000_000)
    target = ""
    if span:
        raw = str(r.get("evidence_text") or "")
        offset = int(r.get("span_start") or 0)
        target = " ".join(raw[span[0] - offset: span[1] - offset].split())
    elif claim.get("text"):
        target = " ".join(str(claim.get("text")).split())
    pos = full.casefold().find(target.casefold()) if target else -1
    if pos >= 0:
        text = window_around(full, pos, pos + len(target))
    else:
        text = full[:CLAIM_TEXT_CHARS]
    out = {"text": text, "scope": QUOTE_SCOPE_PARAGRAPH,
           "section_id": str(r.get("section_id") or claim.get("section_id") or "")}
    if pos >= 0:
        # 段落の中に見つかった当の文（段落からの逐語の切り出し）。短い欄に段落を出す面は、段落の頭で切らずに
        # この文を出す（知識の空間の行 — 第 3 周 B）。
        out["sentence"] = full[pos: pos + len(target)]
    return out


def _attach_source_quotes(session: Any, document_id: str, claims: dict[str, dict]) -> None:
    """主張ごとに論文の逐語（``source_quote``）を足す（SELECT 1 本・読めなければ足さない = fail-soft）。"""
    blocks = sorted({c["block_id"] for c in claims.values() if c.get("block_id")})
    if not blocks:
        return
    try:
        rows = session.execute(
            sa_text(_EVIDENCE_BY_BLOCK_SQL), {"document_id": document_id, "blocks": blocks}
        ).mappings().fetchall()
    except Exception:  # noqa: BLE001 — 原文が読めなくても読み取りは返す
        logger.warning("attack_patterns: evidence lookup failed", exc_info=True)
        return
    rows = [dict(r) for r in rows]
    for claim in claims.values():
        quote = pick_source_quote(claim, rows)
        if quote is not None:
            claim["source_quote"] = quote


def load_document_titles(session: Any, document_ids: Iterable[Any]) -> dict[str, str]:
    """``{document_id: 題名}``（SELECT のみ）。可視性の判定は呼び出し側（渡すのは閲覧できる教材だけ）。"""
    from core.method_cards.named_links import document_titles

    ids = [d for d in document_ids or [] if d]
    return document_titles(session, ids) if ids else {}


def load_entry_names(session: Any, entry_ids: Iterable[str]) -> dict[str, str]:
    ids = sorted({str(e) for e in entry_ids or [] if readings_store._uuid(e)})
    if not ids:
        return {}
    rows = session.execute(sa_text(_ENTRY_NAMES_SQL), {"ids": ids}).mappings().fetchall()
    return {str(r.get("id")): str(r.get("name") or "") for r in rows if str(r.get("name") or "").strip()}


# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


def strategy_index_by_entry(strategy_cards: Mapping[str, Mapping[str, Any]]) -> dict[str, dict]:
    return {str(row.get("entry_id") or ""): dict(row) for row in strategy_cards.values() if row.get("entry_id")}


def strategy_key_for_entry(strategy_cards: Mapping[str, Mapping[str, Any]], entry_id: Any) -> str:
    row = strategy_index_by_entry(strategy_cards).get(str(entry_id or ""))
    return str((row or {}).get("card_key") or "")


def _stage_of(operation: str) -> str:
    try:
        from episteme_graph.agents.component_graph import schema as cg
    except Exception:  # noqa: BLE001 — A層が読めない環境では段階を空にする
        return ""
    try:
        _verb, edge_type, _generic = cg.classify_operation(operation)
        return str(cg.stage_for_edge_type(edge_type) or "")
    except Exception:  # noqa: BLE001
        return ""


def _stage_order() -> list[str]:
    try:
        from episteme_graph.agents.component_graph import schema as cg

        return list(cg.THEORY_STAGES)
    except Exception:  # noqa: BLE001
        from core.element_vocab import THEORY_STAGE_LABELS

        return list(THEORY_STAGE_LABELS.keys())


def _stage_label(stage: str) -> str:
    from core.element_vocab import theory_stage_label

    return theory_stage_label(stage) if stage else ""


def reading_dto(
    row: Mapping[str, Any],
    ref_index: Mapping[str, Any],
    *,
    strategy_cards: Mapping[str, Mapping[str, Any]],
    entry_names: Mapping[str, str] | None = None,
    method_cards: Mapping[str, Mapping[str, Any]] | None = None,
    step_readings: Mapping[str, Mapping[str, Any]] | None = None,
    step_links: Mapping[str, Mapping[str, Any]] | None = None,
    concession_by_entry: Mapping[str, str] | None = None,
) -> dict:
    """読み取り 1 行の DTO（参照は live 行へ解決・解決できない参照は落として事実文）。

    ``concession_by_entry``（任意）: ``{entry_id: concession_kind}``。攻略の型の名前・参照は出さないが、
    手放すものの型（語彙のキー）だけはカードから引いてよい場面（学習者向けで、カードが未凍結）に渡す。
    ``strategy_cards`` に行が無いときだけ、ここから実効の手放すものの型を引く。
    """
    from core.element_vocab import operation_label
    from core.method_cards import resolve as mc_resolve
    from core.theory_modules.builder import analysis_family_for_operation

    claims = ref_index.get("claims") or {}
    steps = ref_index.get("steps") or {}
    names = entry_names or {}
    readings = step_readings or {}
    links = step_links or {}
    dropped = False

    def _claims(keys: Iterable[str]) -> list[dict]:
        nonlocal dropped
        out = []
        for key in keys or []:
            hit = claims.get(key)
            if hit is None:
                dropped = True
                continue
            item = {"stable_key": key, "claim_id": hit["claim_id"], "text": hit["text"]}
            quote = hit.get("source_quote")
            if quote and quote.get("text"):
                # 論文の逐語（主張の文は解析の書き換えのことがある）と在りか（章の ID・論文の順へ送る番地）。
                item["source_quote"] = quote["text"]
                item["source_quote_label"] = schema.source_quote_label(quote.get("scope"))
            section = str((quote or {}).get("section_id") or hit.get("section_id") or "")
            if section:
                item["section_id"] = section
            out.append(item)
        return out

    obstacle_claims = _dedupe_claims(_claims(row.get("obstacle_claim_keys") or []))
    concession_claims = _dedupe_claims(_claims(row.get("concession_claim_keys") or []))
    # 妨げと手放したものに同じ文が結ばれていれば 1 行にまとめ、役割の名前で示す（Y8・IK-1344）。
    obstacle_keys = {_claim_sentence_key(c) for c in obstacle_claims}
    shared_claims = [c for c in concession_claims if _claim_sentence_key(c) in obstacle_keys]
    if shared_claims:
        shared_keys = {_claim_sentence_key(c) for c in shared_claims}
        obstacle_claims = [c for c in obstacle_claims if _claim_sentence_key(c) not in shared_keys]
        concession_claims = [c for c in concession_claims if _claim_sentence_key(c) not in shared_keys]
    step_items: list[dict] = []
    stages: list[str] = []
    for key in row.get("step_keys") or []:
        hit = steps.get(key)
        if hit is None:
            dropped = True
            continue
        operation = hit["operation"]
        ref = mc_resolve.card_ref_for_step(
            operation, analysis_family_for_operation(operation),
            readings.get(hit["step_ref"]), links.get(hit["step_ref"]), include_candidate=True,
        )
        stage = _stage_of(operation)
        if stage:
            stages.append(stage)
        step_items.append({
            "stable_key": key,
            "step_ref": hit["step_ref"],
            "operation_label": operation_label(operation),
            "stage_key": stage,
            "stage_label": _stage_label(stage),
            "method": ({k: ref.get(k) for k in ("card_key", "level", "name", "mark", "reading", "link")}
                       if ref else None),
        })

    by_entry = strategy_index_by_entry(strategy_cards)
    strategy_row = by_entry.get(str(row.get("strategy_entry_id") or ""))
    strategy = resolve.strategy_ref(strategy_row) if strategy_row else None
    facts: list[str] = []
    if not obstacle_claims and not shared_claims:
        facts.append(schema.FACT_OBSTACLE_NOT_STATED)
    if strategy is None:
        facts.append(schema.FACT_STRATEGY_UNDECIDED if not row.get("strategy_entry_id")
                     else schema.FACT_CARD_UNAVAILABLE)
    if dropped:
        facts.append(schema.FACT_REFS_REPLACED)

    concession_kind = str(row.get("concession_kind") or "")
    concession_from_card = False
    if not concession_kind and strategy is not None:
        concession_kind = str(strategy.get("concession") or "")
        concession_from_card = bool(concession_kind)
    elif not concession_kind and concession_by_entry and row.get("strategy_entry_id"):
        hidden = str(concession_by_entry.get(str(row.get("strategy_entry_id") or "")) or "")
        concession_kind = hidden if vocab.concession_row(hidden) is not None else ""
        concession_from_card = bool(concession_kind)
    if concession_from_card:
        facts.append(schema.FACT_CONCESSION_FROM_CARD)
    varies = bool(concession_from_card and strategy is not None and strategy.get("concession_varies"))
    # 「手放すもの」の言い方は 1 つの関数（Y2）。カードの値で、論文によって変わる型なら「論文によって変わります（典型: 〜）」。
    concession_text = vocab.concession_phrase(concession_kind, varies)
    # 「何も手放さない」なのに文が結ばれている読み取りは、食い違いをそのまま事実で言う（Y8。文は消さない）。
    concession_conflict = bool(
        concession_kind == vocab.CONCESSION_NOTHING and not varies and (concession_claims or shared_claims)
    )
    obstacle_kind = str(row.get("obstacle_kind") or vocab.OTHER)
    obstacle_row = vocab.obstacle_row(obstacle_kind) or ("", "", "")
    about = [{"entry_id": e, "name": names[e]} for e in row.get("about_entry_ids") or [] if names.get(e)]
    order = _stage_order()
    stage = min(stages, key=lambda s: order.index(s) if s in order else len(order)) if stages else ""
    status = str(row.get("status") or "")
    return {
        "id": str(row.get("id") or ""),
        "status": status,
        "status_label": schema.reading_status_label(status),
        "origin_label": schema.reading_origin_label(row.get("origin")),
        "obstacle_kind": obstacle_kind,
        "obstacle_name": obstacle_row[1],
        "obstacle_tell": obstacle_row[2],
        "obstacle_claims": obstacle_claims,
        "strategy": strategy,
        "concession_kind": concession_kind,
        "concession_name": vocab.concession_name(concession_kind),
        "concession_from_card": concession_from_card,
        "concession_text": concession_text,
        "concession_conflict_fact": schema.FACT_NOTHING_WITH_CLAIMS if concession_conflict else "",
        "steps": step_items,
        "concession_claims": concession_claims,
        "shared_claims": shared_claims,
        "shared_claims_label": schema.SAME_SENTENCE_ROLE_LABEL if shared_claims else "",
        "about": about,
        "stage_key": stage,
        "stage_label": _stage_label(stage),
        "refs_replaced": dropped,
        "facts": facts,
        "_order": (order.index(stage) if stage in order else len(order),
                   min((steps[k].get("step_index") or 0) for k in row.get("step_keys") or [] if k in steps)
                   if any(k in steps for k in row.get("step_keys") or []) else 0),
    }


def _claim_sentence_key(claim: Mapping[str, Any]) -> str:
    """主張が同じ文かのキー（論文の逐語があれば逐語で、無ければ主張の文で）。"""
    return sentence_key(claim.get("source_quote") or claim.get("text"))


def _dedupe_claims(claims: list[dict]) -> list[dict]:
    """同じ文（大文字小文字・末尾の句点だけ違う）を 1 つに畳む（先に出たものを残す）。"""
    seen: set[str] = set()
    out: list[dict] = []
    for claim in claims:
        key = _claim_sentence_key(claim)
        if key and key in seen:
            continue
        seen.add(key)
        out.append(claim)
    return out


def storyline(confirmed: list[dict]) -> tuple[list[dict], list[str]]:
    """論文の筋（§8）。``(items, facts)``。段階が決まるものを段階の順に、決まらないものを末尾に。"""
    ordered = [r for r in confirmed if r.get("stage_key")]
    unordered = [r for r in confirmed if not r.get("stage_key")]
    ordered.sort(key=lambda r: (r.get("_order") or (0, 0)))
    items: list[dict] = []
    for r in ordered + unordered:
        items.append({
            "reading_id": r["id"],
            "ordered": bool(r.get("stage_key")),
            "stage_label": r.get("stage_label") or "",
            "obstacle_name": r.get("obstacle_name") or "",
            "strategy_name": (r.get("strategy") or {}).get("name") or "",
            "strategy_card_key": (r.get("strategy") or {}).get("card_key") or "",
            "concession_name": r.get("concession_name") or "",
            "concession_text": r.get("concession_text") or r.get("concession_name") or "",
            "facts": [] if r.get("stage_key") else [schema.FACT_ORDER_UNDECIDED],
        })
    facts: list[str] = []
    if not confirmed:
        facts.append(schema.FACT_NO_CONFIRMED_READINGS)
    elif unordered:
        facts.append(schema.FACT_ORDER_UNDECIDED)
    return items, facts


def strip_private(dto: dict) -> dict:
    return {k: v for k, v in dto.items() if not k.startswith("_")}


def material_choices(material: Mapping[str, Any]) -> dict:
    """教員が手で作るときの選択肢（stable_key で選ぶ。持ち手は出さない）。"""
    handles = material.get("handles") or {}
    items = material.get("items") or {}

    def _claims(part: str) -> list[dict]:
        out = []
        for item in items.get(part) or []:
            info = handles.get(item.get("handle")) or {}
            if info.get("stable_key"):
                out.append({"stable_key": info["stable_key"], "text": item.get("text") or ""})
        return out

    steps = []
    for item in items.get("steps") or []:
        info = handles.get(item.get("handle")) or {}
        if info.get("stable_key"):
            steps.append({
                "stable_key": info["stable_key"],
                "step_ref": info.get("step_ref") or "",
                "operation_label": item.get("operation_label") or "",
                "method_name": item.get("method") or "",
            })
    strategies = []
    for item in items.get("strategies") or []:
        info = handles.get(item.get("handle")) or {}
        if info.get("card_key"):
            strategies.append({
                "card_key": info["card_key"],
                "name": item.get("name") or "",
                "concession_name": vocab.concession_name(item.get("concession")),
            })
    truncated = any(bool((c or {}).get("truncated")) for c in (material.get("coverage") or {}).values())
    return {
        "obstacle_claims": _claims("obstacle_claims"),
        "concession_claims": _claims("concession_claims"),
        "steps": steps,
        "strategies": strategies,
        "obstacle_kinds": vocab.obstacle_vocab_dto(),
        "concession_kinds": vocab.concession_vocab_dto(),
        "truncated": truncated,
        "facts": [schema.FACT_MATERIAL_TRUNCATED] if truncated else [],
    }


def build_document_dto(
    rows: list[Mapping[str, Any]],
    ref_index: Mapping[str, Any],
    *,
    strategy_cards: Mapping[str, Mapping[str, Any]],
    entry_names: Mapping[str, str] | None,
    method_cards: Mapping[str, Mapping[str, Any]] | None,
    step_readings: Mapping[str, Mapping[str, Any]] | None,
    step_links: Mapping[str, Mapping[str, Any]] | None,
    reverse: list[dict],
    reverse_failed: bool,
    has_steps: bool,
    material: Mapping[str, Any] | None,
    confirm_reasons: Mapping[str, str] | None = None,
) -> dict:
    """``GET /documents/{id}/attack-readings`` の DTO（§9）。

    ``confirm_reasons``（教員の面だけ・監査の記録から）: 確定した行に ``confirm_reason`` と見出しを足す（Y7）。
    理由が無い行にはキーを足さない。
    """
    dtos = [
        reading_dto(r, ref_index, strategy_cards=strategy_cards, entry_names=entry_names,
                    method_cards=method_cards, step_readings=step_readings, step_links=step_links)
        for r in rows
    ]
    confirmed = [d for d in dtos if d["status"] == readings_store.STATUS_CONFIRMED]
    candidates = [d for d in dtos if d["status"] == readings_store.STATUS_CANDIDATE]
    for dto in confirmed:
        reason = str((confirm_reasons or {}).get(dto["id"]) or "").strip()
        if reason:
            dto["confirm_reason"] = reason
            dto["confirm_reason_label"] = schema.CONFIRM_REASON_LABEL
    story, story_facts = storyline(confirmed)
    facts: list[str] = []
    if reverse_failed:
        facts.append(schema.FACT_REVERSE_UNAVAILABLE)
    elif not has_steps:
        facts.append(schema.FACT_REVERSE_NO_STEPS)
    elif not reverse:
        facts.append(schema.FACT_REVERSE_EMPTY)
    if not dtos:
        facts.insert(0, schema.FACT_READINGS_NOT_YET)
    return {
        "storyline": story,
        "storyline_facts": story_facts,
        "readings": [strip_private(d) for d in confirmed],
        "candidates": [strip_private(d) for d in candidates],
        "reverse_lookup": list(reverse or []),
        "reverse_lookup_label": schema.REVERSE_LOOKUP_LABEL,
        "material": material_choices(material or {}),
        "facts": facts,
    }


def build_document_view(
    session_factory: Any,
    document_id: str,
    *,
    strategy_cards: Mapping[str, Mapping[str, Any]],
    method_cards: Mapping[str, Mapping[str, Any]],
) -> dict:
    """``GET /documents/{id}/attack-readings`` の組み立て（逆引き・読み取り・選択肢を読む。どれが失敗しても区画は返す）。

    閲覧権限の判定は呼び出し側（route）の責務。``session_factory`` は 1 回の読み出しごとに新しいセッションを作る関数。
    """
    from core.attack_patterns import material as material_mod
    from core.attack_patterns import store

    reverse: list = []
    reverse_failed = False
    has_steps = True
    reverse_material: dict = {}
    try:
        session = session_factory()
        try:
            reverse_material = store.load_reverse_material(session, document_id)
        finally:
            session.close()
        reverse = resolve.reverse_lookup(reverse_material, method_cards, strategy_cards)
        has_steps = bool(reverse_material.get("steps"))
    except Exception:  # noqa: BLE001 — 逆引きが読めなくても区画は事実文で返す（AK11）
        logger.warning("attack_patterns: failed to load reverse material", exc_info=True)
        reverse_failed = True

    rows: list = []
    ref_index: dict = {"claims": {}, "steps": {}}
    entry_names: dict = {}
    choices: dict = {}
    confirm_reasons: dict = {}
    try:
        session = session_factory()
        try:
            rows = readings_store.load_document_readings(session, document_id)
            ref_index = load_ref_index(session, document_id, rows)
            entry_names = load_entry_names(session, collect_keys(rows)[2])
            choices = material_mod.load_material(session, document_id, strategy_cards=strategy_cards)
            try:
                confirm_reasons = readings_store.load_confirm_reasons(
                    session, [r["id"] for r in rows if r.get("status") == readings_store.STATUS_CONFIRMED])
            except Exception:  # noqa: BLE001 — 理由が読めなくても読み取りは返す
                logger.warning("attack_patterns: confirm reasons unavailable", exc_info=True)
                session.rollback()
                confirm_reasons = {}
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("attack_patterns: failed to load readings", exc_info=True)
        rows, choices = [], {}

    return build_document_dto(
        rows, ref_index,
        strategy_cards=strategy_cards,
        entry_names=entry_names,
        method_cards=method_cards,
        step_readings=reverse_material.get("readings") or {},
        step_links=reverse_material.get("links") or {},
        reverse=reverse,
        reverse_failed=reverse_failed,
        has_steps=has_steps,
        material=choices,
        confirm_reasons=confirm_reasons,
    )


def _paper_entry(doc: str, title: str, details: Mapping[str, Any] | None) -> dict:
    entry: dict[str, Any] = {"document_id": doc, "title": title}
    info = (details or {}).get(doc) or {}
    if info.get("concessions"):
        entry["concessions"] = list(info["concessions"])
    if info.get("methods"):
        entry["methods"] = list(info["methods"])
    return entry


def _ordered_documents(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    seen: list[str] = []
    for row in rows or []:
        doc = str(row.get("document_id") or "")
        if doc and doc not in seen:
            seen.append(doc)
    return seen


def split_by_status(rows: Iterable[Mapping[str, Any]]) -> tuple[list[dict], list[dict]]:
    """``(confirmed, candidates)``。状態の無い行は確定として扱わない（候補でもない行は捨てる）。"""
    confirmed: list[dict] = []
    candidates: list[dict] = []
    for row in rows or []:
        status = str(row.get("status") or "")
        if status == readings_store.STATUS_CONFIRMED:
            confirmed.append(dict(row))
        elif status == readings_store.STATUS_CANDIDATE:
            candidates.append(dict(row))
    return confirmed, candidates


def papers_dto(
    rows: Iterable[Mapping[str, Any]],
    titles: Mapping[str, str],
    *,
    hidden: bool,
    candidate_rows: Iterable[Mapping[str, Any]] | None = None,
    details: Mapping[str, Any] | None = None,
) -> dict:
    """現れる論文（題の列挙・閲覧できない教材は真偽の 1 文）。

    ``candidate_rows``（教員・研究者の面だけ）を渡すと、確定の段と分けて ``candidate_papers``（確定の段に
    出ていない論文だけ）と見出し ``candidate_papers_label`` を足す。``details``（任意）は
    ``{document_id: {concessions, methods}}`` = その論文の読み取りで手放したもの・使った手法。
    """
    confirmed_docs = _ordered_documents(rows)
    documents = [_paper_entry(d, titles[d], details) for d in confirmed_docs if titles.get(d)]
    documents.sort(key=lambda p: p["title"])
    facts: list[str] = []
    if hidden:
        facts.append(schema.FACT_HIDDEN_PAPERS)
    out: dict[str, Any] = {"papers": documents, "papers_hidden": bool(hidden), "papers_facts": facts}
    if candidate_rows is not None:
        candidates = [
            _paper_entry(d, titles[d], details)
            for d in _ordered_documents(candidate_rows)
            if d not in confirmed_docs and titles.get(d)
        ]
        candidates.sort(key=lambda p: p["title"])
        out["candidate_papers"] = candidates
        out["candidate_papers_label"] = schema.CANDIDATE_SECTION_LABEL
    return out


def paper_details(
    session: Any,
    rows: Iterable[Mapping[str, Any]],
    *,
    strategy_cards: Mapping[str, Mapping[str, Any]],
    max_documents: int = 12,
) -> dict[str, dict]:
    """論文ごとの「この論文で手放したもの」「この論文で使った手法」（読み取りの行から・カードの値は混ぜない）。

    手放したものは読み取り自身の ``concession_kind`` だけ（空ならカードの値なので出さない）。手法は読み取りの手順を
    手法のカードの解決器で引いたもの（確定・候補の印つき）。``max_documents`` を超える論文は詳細を付けない（題だけ）。
    読めない論文は飛ばす（fail-soft）。
    """
    from core.attack_patterns import store

    by_doc: dict[str, list[dict]] = {}
    for row in rows or []:
        doc = str(row.get("document_id") or "")
        if doc:
            by_doc.setdefault(doc, []).append(dict(row))
    out: dict[str, dict] = {}
    for doc in list(by_doc)[: max(0, int(max_documents))]:
        doc_rows = by_doc[doc]
        concessions: list[str] = []
        for row in doc_rows:
            name = vocab.concession_name(row.get("concession_kind")) if row.get("concession_kind") else ""
            if name and name not in concessions:
                concessions.append(name)
        methods: list[dict] = []
        if any(row.get("step_keys") for row in doc_rows):
            try:
                ref_index = load_ref_index(session, doc, [{"step_keys": r.get("step_keys") or []} for r in doc_rows])
                reverse = store.load_reverse_material(session, doc)
                for row in doc_rows:
                    dto = reading_dto(
                        {**row, "obstacle_claim_keys": [], "concession_claim_keys": []}, ref_index,
                        strategy_cards=strategy_cards,
                        step_readings=reverse.get("readings") or {}, step_links=reverse.get("links") or {},
                    )
                    for step in dto["steps"]:
                        method = step.get("method") or {}
                        key = str(method.get("card_key") or "")
                        if key and str(method.get("name") or "").strip() and \
                                not any(m["card_key"] == key for m in methods):
                            methods.append({k: method.get(k) for k in ("card_key", "name", "mark", "level")})
            except Exception:  # noqa: BLE001 — 詳細が読めなくても題は出す
                logger.warning("attack_patterns: paper details unavailable for %s", doc, exc_info=True)
                try:
                    session.rollback()
                except Exception:  # noqa: BLE001
                    pass
        if concessions or methods:
            out[doc] = {"concessions": concessions, "methods": methods}
    return out


def table_usage(
    rows: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
    titles: Mapping[str, str],
    candidate_rows: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, dict]:
    """攻略の表の各行（妨げの型）に足す ``{used_strategies, papers}``（確定した読み取りだけ）。

    ``candidate_rows`` を渡すと（教員・研究者の面）、確定と分けて ``candidate_strategies`` /
    ``candidate_papers``（その妨げで確定の段に出ていないものだけ）も足す。
    """
    by_entry = strategy_index_by_entry(strategy_cards)

    def _collect(source: Iterable[Mapping[str, Any]] | None) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for row in source or []:
            key = str(row.get("obstacle_kind") or vocab.OTHER)
            bucket = out.setdefault(key, {"strategy_keys": [], "documents": []})
            card = by_entry.get(str(row.get("strategy_entry_id") or ""))
            if card is not None and card["card_key"] not in bucket["strategy_keys"]:
                bucket["strategy_keys"].append(card["card_key"])
            doc = str(row.get("document_id") or "")
            if doc and doc not in bucket["documents"]:
                bucket["documents"].append(doc)
        return out

    def _refs(keys: Iterable[str]) -> list[dict]:
        refs = [resolve.strategy_ref(strategy_cards[k]) for k in keys if k in strategy_cards]
        return sorted([r for r in refs if r], key=lambda r: resolve.strategy_sort_key(strategy_cards[r["card_key"]]))

    def _papers(docs: Iterable[str]) -> list[dict]:
        return sorted([{"document_id": d, "title": titles[d]} for d in docs if titles.get(d)],
                      key=lambda p: p["title"])

    confirmed = _collect(rows)
    candidates = _collect(candidate_rows) if candidate_rows is not None else {}
    result: dict[str, dict] = {}
    for key in list(confirmed) + [k for k in candidates if k not in confirmed]:
        bucket = confirmed.get(key) or {"strategy_keys": [], "documents": []}
        item: dict[str, Any] = {"used_strategies": _refs(bucket["strategy_keys"]),
                                "papers": _papers(bucket["documents"])}
        if candidate_rows is not None:
            cand = candidates.get(key) or {"strategy_keys": [], "documents": []}
            item["candidate_strategies"] = _refs(k for k in cand["strategy_keys"] if k not in bucket["strategy_keys"])
            item["candidate_papers"] = _papers(d for d in cand["documents"] if d not in bucket["documents"])
        result[key] = item
    return result


def compare_groups(
    rows: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
    titles: Mapping[str, str],
    *,
    by_about: bool,
) -> list[dict]:
    """同じ対象（または妨げ）についての読み取りを、攻略の型ごとに並べる（§8）。

    渡す行の状態は呼び出し側が分ける（確定の段と候補の段を別々に呼ぶ — 混ぜない）。
    """
    by_entry = strategy_index_by_entry(strategy_cards)
    groups: dict[str, dict] = {}
    for row in rows or []:
        card = by_entry.get(str(row.get("strategy_entry_id") or ""))
        gkey = card["card_key"] if card else ""
        group = groups.setdefault(gkey, {"card": card, "obstacles": [], "documents": []})
        ok = str(row.get("obstacle_kind") or vocab.OTHER)
        if ok not in group["obstacles"]:
            group["obstacles"].append(ok)
        doc = str(row.get("document_id") or "")
        if doc and doc not in group["documents"]:
            group["documents"].append(doc)
    out: list[dict] = []
    for gkey, group in groups.items():
        papers = sorted(
            [{"document_id": d, "title": titles[d]} for d in group["documents"] if titles.get(d)],
            key=lambda p: p["title"],
        )
        if not papers:
            continue
        ref = resolve.strategy_ref(group["card"]) if group["card"] else None
        out.append({
            "strategy": ref,
            "strategy_facts": [] if ref else [schema.FACT_STRATEGY_UNDECIDED],
            "obstacles": [{"key": k, "name": vocab.obstacle_name(k)} for k in group["obstacles"]] if by_about else [],
            "papers": papers,
        })
    out.sort(key=lambda g: resolve.strategy_sort_key(strategy_cards.get((g["strategy"] or {}).get("card_key"), {}))
             if g["strategy"] else (99, "", ""))
    return out


def _compare_entry(row: Mapping[str, Any], by_entry: Mapping[str, Mapping[str, Any]]) -> dict:
    """比較の 1 項目（1 つの読み取り）。手放すものは読み取り自身の値を優先し、無ければカードの言い方（Y2）。"""
    card = by_entry.get(str(row.get("strategy_entry_id") or ""))
    ref = resolve.strategy_ref(card) if card else None
    own = str(row.get("concession_kind") or "")
    if own and vocab.concession_row(own) is not None:
        concession_text = vocab.concession_phrase(own)
    else:
        concession_text = str((ref or {}).get("concession_text") or "")
    status = str(row.get("status") or readings_store.STATUS_CONFIRMED)
    obstacle_kind = str(row.get("obstacle_kind") or vocab.OTHER)
    return {
        "strategy": ({"card_key": ref["card_key"], "name": ref["name"]} if ref else None),
        "obstacle_kind": obstacle_kind,
        "obstacle_name": vocab.obstacle_name(obstacle_kind),
        "concession_text": concession_text,
        "status": status,
        "status_label": (
            schema.COMPARE_ENTRY_CONFIRMED_LABEL if status == "confirmed" else schema.COMPARE_ENTRY_CANDIDATE_LABEL
        ),
    }


def _entry_sort(entry: Mapping[str, Any]) -> tuple:
    order = vocab.obstacle_keys()
    kind = entry.get("obstacle_kind")
    return (0 if entry.get("status") == readings_store.STATUS_CONFIRMED else 1,
            order.index(kind) if kind in order else len(order),
            str((entry.get("strategy") or {}).get("name") or ""))


def _dedupe_entries(entries: Iterable[Mapping[str, Any]], *, drop: tuple[str, ...] = ()) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple] = set()
    for entry in sorted(entries, key=_entry_sort):
        item = {k: v for k, v in entry.items() if k not in drop}
        key = (item.get("obstacle_kind"), (item.get("strategy") or {}).get("card_key"),
               item.get("concession_text"), item.get("status"))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _sure(a: list[dict], b: list[dict]) -> dict:
    confirmed = readings_store.STATUS_CONFIRMED
    both = any(e.get("status") == confirmed for e in a) and any(e.get("status") == confirmed for e in b)
    key = "confirmed" if both else "includes_candidate"
    return {"sure": key, "sure_label": schema.COMPARE_SURE_LABELS[key]}


def compare_attacks(
    rows_a: Iterable[Mapping[str, Any]],
    rows_b: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
    *,
    title_a: str = "",
    title_b: str = "",
    include_candidates: bool = False,
) -> dict:
    """2 本の論文の比較の「攻略」の区画（ks_loop 第 2 周 Y1・Y5 / IK-1340）。

    確定と候補を**段で切らない**。行を「同じ攻略の型」（妨げの型が違っても並べる）→「同じ妨げに別の攻略」→
    「A だけ / B だけ」に分け、行の中で左右それぞれの読み取りの確かさ（確定 / 候補（未確認））を言う。
    行の ``sure`` は、両方に確定がある一致（``confirmed``）か候補を含む一致（``includes_candidate``）か。
    ``include_candidates`` が偽なら確定した読み取りだけで作る。教員・研究者の面（2 本の論文の比較）からだけ呼ぶ
    — 学習者向けの経路は呼ばない（AK-O1）。事実文の主語は論文の題（「この論文」と言わない）。数は出さない（AK7）。
    """
    allowed = {readings_store.STATUS_CONFIRMED}
    if include_candidates:
        allowed.add(readings_store.STATUS_CANDIDATE)
    by_entry = strategy_index_by_entry(strategy_cards)

    def _entries(rows: Iterable[Mapping[str, Any]]) -> list[dict]:
        out = []
        for row in rows or []:
            status = str(row.get("status") or readings_store.STATUS_CONFIRMED)
            if status in allowed:
                out.append(_compare_entry({**row, "status": status}, by_entry))
        return out

    ea, eb = _entries(rows_a), _entries(rows_b)
    name_a = str(title_a or "").strip() or schema.PAPER_FALLBACK_NAMES["a"]
    name_b = str(title_b or "").strip() or schema.PAPER_FALLBACK_NAMES["b"]

    def _skey(e: Mapping[str, Any]) -> str:
        return str((e.get("strategy") or {}).get("card_key") or "")

    shared = {_skey(e) for e in ea if _skey(e)} & {_skey(e) for e in eb if _skey(e)}
    same_strategy: list[dict] = []
    for key in shared:
        a = _dedupe_entries([e for e in ea if _skey(e) == key], drop=("strategy",))
        b = _dedupe_entries([e for e in eb if _skey(e) == key], drop=("strategy",))
        ref = resolve.strategy_ref(strategy_cards.get(key))
        same_strategy.append({
            "strategy": {"card_key": key, "name": (ref or {}).get("name") or "",
                         "concession_text": (ref or {}).get("concession_text") or ""},
            "a": a, "b": b, **_sure(a, b),
        })
    same_strategy.sort(key=lambda g: (0 if g["sure"] == "confirmed" else 1,
                                      resolve.strategy_sort_key(strategy_cards.get(g["strategy"]["card_key"], {}))))
    rest_a = [e for e in ea if _skey(e) not in shared]
    rest_b = [e for e in eb if _skey(e) not in shared]
    order = vocab.obstacle_keys()
    common_obstacles = [k for k in order if any(e["obstacle_kind"] == k for e in rest_a)
                        and any(e["obstacle_kind"] == k for e in rest_b)]
    same_obstacle: list[dict] = []
    for kind in common_obstacles:
        a = _dedupe_entries([e for e in rest_a if e["obstacle_kind"] == kind])
        b = _dedupe_entries([e for e in rest_b if e["obstacle_kind"] == kind])
        same_obstacle.append({"obstacle_kind": kind, "obstacle_name": vocab.obstacle_name(kind), "a": a, "b": b,
                              **_sure(a, b)})
    a_only = _dedupe_entries([e for e in rest_a if e["obstacle_kind"] not in common_obstacles])
    b_only = _dedupe_entries([e for e in rest_b if e["obstacle_kind"] not in common_obstacles])

    facts: list[str] = []
    template = (schema.FACT_NO_READINGS_FOR_TEMPLATE if include_candidates
                else schema.FACT_NO_CONFIRMED_READINGS_FOR_TEMPLATE)
    if not ea:
        facts.append(template.format(title=name_a))
    if not eb:
        facts.append(template.format(title=name_b))
    if ea and eb and not same_strategy and not same_obstacle:
        facts.append(schema.FACT_COMPARE_NOTHING_SHARED)
    if any(not _skey(e) for e in ea + eb):
        facts.append(schema.FACT_COMPARE_UNDECIDED_STRATEGY)
    return {
        "label": schema.COMPARE_ATTACKS_LABEL if include_candidates else "確定した攻略の読み取りだけで比べています。",
        "group_labels": dict(schema.COMPARE_GROUP_LABELS),
        "same_strategy": same_strategy,
        "same_obstacle": same_obstacle,
        "a_only": a_only,
        "b_only": b_only,
        "facts": facts,
    }


def compare_attacks_for_documents(
    session: Any,
    document_a: str,
    document_b: str,
    *,
    title_a: str = "",
    title_b: str = "",
) -> dict:
    """2 本の論文の読み取りを読み、比較の区画を返す（呼び出し側が両方の閲覧を保証）。

    教員・研究者の面（2 本の論文の比較）からだけ呼ぶ。確定の段と候補（未確認）の段を分けて返す。
    """
    from core.attack_patterns import store

    cards = store.load_cards(session)
    statuses = (readings_store.STATUS_CONFIRMED, readings_store.STATUS_CANDIDATE)
    rows_a = readings_store.load_document_readings(session, document_a, statuses=statuses)
    rows_b = readings_store.load_document_readings(session, document_b, statuses=statuses)
    return compare_attacks(rows_a, rows_b, cards, title_a=title_a, title_b=title_b, include_candidates=True)


__all__ = [
    "build_document_dto",
    "build_document_view",
    "load_document_titles",
    "collect_keys",
    "compare_attacks",
    "compare_attacks_for_documents",
    "sentence_key",
    "window_around",
    "compare_groups",
    "paper_details",
    "pick_source_quote",
    "split_by_status",
    "load_entry_names",
    "load_ref_index",
    "material_choices",
    "papers_dto",
    "reading_dto",
    "storyline",
    "strategy_index_by_entry",
    "strategy_key_for_entry",
    "table_usage",
]
