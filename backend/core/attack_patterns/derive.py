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
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.attack_patterns import readings_store, resolve, schema, vocab

logger = logging.getLogger(__name__)

_CLAIMS_BY_KEY_SQL = """
    SELECT id::text AS id, stable_key, text, concepts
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

CLAIM_TEXT_CHARS = 600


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
            claims[str(raw.get("stable_key"))] = {
                "claim_id": str(raw.get("id") or ""),
                "text": _clean(raw.get("text")),
                "about_entry_ids": concept_entry_ids(raw.get("concepts")),
            }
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
            out.append({"stable_key": key, "claim_id": hit["claim_id"], "text": hit["text"]})
        return out

    obstacle_claims = _claims(row.get("obstacle_claim_keys") or [])
    concession_claims = _claims(row.get("concession_claim_keys") or [])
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
    if not obstacle_claims:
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
        "steps": step_items,
        "concession_claims": concession_claims,
        "about": about,
        "stage_key": stage,
        "stage_label": _stage_label(stage),
        "refs_replaced": dropped,
        "facts": facts,
        "_order": (order.index(stage) if stage in order else len(order),
                   min((steps[k].get("step_index") or 0) for k in row.get("step_keys") or [] if k in steps)
                   if any(k in steps for k in row.get("step_keys") or []) else 0),
    }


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
) -> dict:
    """``GET /documents/{id}/attack-readings`` の DTO（§9）。"""
    dtos = [
        reading_dto(r, ref_index, strategy_cards=strategy_cards, entry_names=entry_names,
                    method_cards=method_cards, step_readings=step_readings, step_links=step_links)
        for r in rows
    ]
    confirmed = [d for d in dtos if d["status"] == readings_store.STATUS_CONFIRMED]
    candidates = [d for d in dtos if d["status"] == readings_store.STATUS_CANDIDATE]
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
    try:
        session = session_factory()
        try:
            rows = readings_store.load_document_readings(session, document_id)
            ref_index = load_ref_index(session, document_id, rows)
            entry_names = load_entry_names(session, collect_keys(rows)[2])
            choices = material_mod.load_material(session, document_id, strategy_cards=strategy_cards)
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
    )


def papers_dto(rows: Iterable[Mapping[str, Any]], titles: Mapping[str, str], *, hidden: bool) -> dict:
    """現れる論文（題の列挙・閲覧できない教材は真偽の 1 文）。"""
    seen: list[str] = []
    for row in rows or []:
        doc = str(row.get("document_id") or "")
        if doc and doc not in seen:
            seen.append(doc)
    documents = [{"document_id": d, "title": titles[d]} for d in seen if titles.get(d)]
    documents.sort(key=lambda p: p["title"])
    facts: list[str] = []
    if hidden:
        facts.append(schema.FACT_HIDDEN_PAPERS)
    return {"papers": documents, "papers_hidden": bool(hidden), "papers_facts": facts}


def table_usage(
    rows: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
    titles: Mapping[str, str],
) -> dict[str, dict]:
    """攻略の表の各行（妨げの型）に足す ``{used_strategies, papers}``（確定した読み取りだけ）。"""
    by_entry = strategy_index_by_entry(strategy_cards)
    out: dict[str, dict] = {}
    for row in rows or []:
        key = str(row.get("obstacle_kind") or vocab.OTHER)
        bucket = out.setdefault(key, {"strategy_keys": [], "documents": []})
        card = by_entry.get(str(row.get("strategy_entry_id") or ""))
        if card is not None and card["card_key"] not in bucket["strategy_keys"]:
            bucket["strategy_keys"].append(card["card_key"])
        doc = str(row.get("document_id") or "")
        if doc and doc not in bucket["documents"]:
            bucket["documents"].append(doc)
    result: dict[str, dict] = {}
    for key, bucket in out.items():
        refs = [resolve.strategy_ref(strategy_cards[k]) for k in bucket["strategy_keys"] if k in strategy_cards]
        refs = sorted([r for r in refs if r], key=lambda r: resolve.strategy_sort_key(strategy_cards[r["card_key"]]))
        papers = sorted(
            [{"document_id": d, "title": titles[d]} for d in bucket["documents"] if titles.get(d)],
            key=lambda p: p["title"],
        )
        result[key] = {"used_strategies": refs, "papers": papers}
    return result


def compare_groups(
    rows: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
    titles: Mapping[str, str],
    *,
    by_about: bool,
) -> list[dict]:
    """同じ対象（または妨げ）についての確定した読み取りを、攻略の型ごとに並べる（§8）。"""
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


def compare_attacks(
    rows_a: Iterable[Mapping[str, Any]],
    rows_b: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
) -> dict:
    """2 本の論文の比較の「攻略」の区画（確定した読み取りだけ・妨げの型で 3 分け）。"""
    by_entry = strategy_index_by_entry(strategy_cards)

    def _index(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for row in rows or []:
            if row.get("status") and row.get("status") != readings_store.STATUS_CONFIRMED:
                continue
            ok = str(row.get("obstacle_kind") or vocab.OTHER)
            card = by_entry.get(str(row.get("strategy_entry_id") or ""))
            ref = resolve.strategy_ref(card) if card else None
            bucket = out.setdefault(ok, [])
            if ref and not any(r["card_key"] == ref["card_key"] for r in bucket):
                bucket.append({"card_key": ref["card_key"], "name": ref["name"],
                               "concession_name": ref["concession_name"]})
        return out

    a, b = _index(rows_a), _index(rows_b)
    order = vocab.obstacle_keys()

    def _item(ok: str) -> dict:
        return {"obstacle_kind": ok, "obstacle_name": vocab.obstacle_name(ok),
                "a_strategies": a.get(ok, []), "b_strategies": b.get(ok, [])}

    both = [_item(k) for k in order if k in a and k in b]
    a_only = [_item(k) for k in order if k in a and k not in b]
    b_only = [_item(k) for k in order if k in b and k not in a]
    facts: list[str] = []
    if not a and not b:
        facts.append(schema.FACT_NO_CONFIRMED_READINGS)
    return {"both": both, "a_only": a_only, "b_only": b_only, "facts": facts,
            "label": "確定した攻略の読み取りだけで比べています。"}


def compare_attacks_for_documents(session: Any, document_a: str, document_b: str) -> dict:
    """2 本の論文の確定した読み取りを読み、比較の区画を返す（呼び出し側が両方の閲覧を保証）。"""
    from core.attack_patterns import store

    cards = store.load_cards(session)
    rows_a = readings_store.load_document_readings(session, document_a, statuses=(readings_store.STATUS_CONFIRMED,))
    rows_b = readings_store.load_document_readings(session, document_b, statuses=(readings_store.STATUS_CONFIRMED,))
    return compare_attacks(rows_a, rows_b, cards)


__all__ = [
    "build_document_dto",
    "build_document_view",
    "load_document_titles",
    "collect_keys",
    "compare_attacks",
    "compare_attacks_for_documents",
    "compare_groups",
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
