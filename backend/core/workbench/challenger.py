"""作業台の反例役（``workbench:counterexample``・1 回の呼び出し。設計書 §7）。

枠（本人の問いとノード）と素材表（``material.py``）を渡し、「この論文はどこにも収まらない /
2 つの領域にまたがる / この軸では区別できない / 対応する領域が無い」を逐語の根拠つきで出させる。

- **LLM 関数は呼び出し側から注入する**（``structured_fn``）。core は LLM のテキスト生成関数を
  名指ししない（``tests/test_workbench_guardrails.py``）。ルートが自モジュールの関数を渡し、
  テストはそれを差し替える。
- **検査（WB5）**: ``document`` は素材表の持ち手だけ・``kind`` は 4 語彙だけ・
  ``evidence_quote`` は渡した資料（その論文の題・中心の問い・中心命題、または枠の文）の
  逐語の部分文字列だけ。満たさない項目は**その項目だけ**落とす。
- **失敗を成功に見せない**: 呼び出しの失敗は ``available: False`` + 事実文。指摘ゼロの成功・
  全部落とした結果とは事実文で区別する。
- 保存は ``store.create_challenge``（DB の kind は ``counterexample`` のまま・細かい種別は
  ``schema.format_counterexample_statement`` で statement の頭に付ける — 列を足さない）。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Iterable, Mapping

from pydantic import BaseModel, Field

from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.text_hygiene import strip_control_sequences
from core.workbench import material as wb_material
from core.workbench import prompt as wb_prompt
from core.workbench import schema, store

logger = logging.getLogger(__name__)

FEATURE_COUNTEREXAMPLE = "workbench:counterexample"


class CounterexampleItem(BaseModel):
    document: str | None = None
    kind: str = ""
    statement: str = ""
    evidence_quote: str = ""


class CounterexampleOutput(BaseModel):
    items: list[CounterexampleItem] = Field(default_factory=list)


def _items_of(response: Any) -> list[dict] | None:
    if response is None:
        return None
    if isinstance(response, BaseModel):
        data = response.model_dump()
    elif isinstance(response, Mapping):
        data = dict(response)
    else:
        return None
    items = data.get("items")
    if not isinstance(items, list):
        return None
    out = []
    for item in items:
        if isinstance(item, BaseModel):
            item = item.model_dump()
        if isinstance(item, Mapping):
            out.append(dict(item))
    return out


def validate_items(items: Iterable[Mapping[str, Any]], material: Mapping[str, Any]) -> tuple[list[dict], list[dict]]:
    """``(残した項目, 落とした項目と理由)``。残した項目は ``document_id`` に解決済み。"""
    handles: Mapping[str, str] = material.get("handles") or {}
    kept: list[dict] = []
    dropped: list[dict] = []
    seen: set[tuple] = set()
    for raw in items:
        kind = str(raw.get("kind") or "").strip()
        handle_raw = raw.get("document")
        handle = str(handle_raw).strip() if handle_raw not in (None, "") else None
        if handle and handle.lower() in ("null", "none"):
            handle = None
        statement = wb_material.normalize_ws(strip_control_sequences(str(raw.get("statement") or "")))
        quote = wb_material.normalize_ws(strip_control_sequences(str(raw.get("evidence_quote") or "")))
        reason = None
        if kind not in schema.COUNTEREXAMPLE_KINDS:
            reason = "unknown_kind"
        elif handle is not None and handle not in handles:
            reason = "unknown_document"
        elif handle is None and kind in schema.COUNTEREXAMPLE_KINDS_REQUIRING_DOCUMENT:
            reason = "document_required"
        elif not statement:
            reason = "empty_statement"
        elif not wb_material.quote_is_verbatim(quote, wb_material.source_texts_for(material, handle)):
            reason = "quote_not_verbatim"
        if reason:
            dropped.append({"reason": reason, "kind": kind, "document": handle})
            continue
        key = (kind, handle, statement)
        if key in seen:
            dropped.append({"reason": "duplicate", "kind": kind, "document": handle})
            continue
        seen.add(key)
        kept.append(
            {
                "kind": kind,
                "document_id": handles.get(handle) if handle else None,
                # プロンプト内の論文の持ち手（D5 など）を題に置き換えてから保存する（S1 所見 7・S2-F8）。
                "statement": wb_material.replace_handles(statement, material)[: schema.MAX_STATEMENT_CHARS - 20],
                "evidence_quote": quote[: schema.MAX_QUOTE_CHARS],
            }
        )
        if len(kept) >= schema.MAX_CHALLENGES_PER_CALL:
            break
    return kept, dropped


def run_counterexample(
    session: Any,
    *,
    owner_id: str,
    frame: Mapping[str, Any],
    material: Mapping[str, Any],
    allowed_document_ids: Iterable[Any],
    structured_fn: Callable[..., Any],
) -> dict:
    """反例役を 1 回呼び、検査を通った指摘を保存して返す（commit は呼び出し側）。

    戻り値: ``{available, facts, challenges: [保存した行], dropped: bool}``。
    """
    allowed = store.allowed_set(allowed_document_ids)
    facts = list(material.get("facts") or [])
    messages = wb_prompt.build_counterexample_messages(material)
    try:
        with usage_context(FEATURE_COUNTEREXAMPLE, user_id=str(owner_id) or None):
            response = structured_call(
                messages,
                CounterexampleOutput,
                structured_fn=structured_fn,
                degraded=None,
                log_label="workbench counterexample",
            )
    except Exception:  # noqa: BLE001 — 失敗は事実文で返す
        logger.warning("workbench counterexample: call failed", exc_info=True)
        response = None
    items = _items_of(response)
    if items is None:
        return {"available": False, "facts": [schema.FACT_CHALLENGE_FAILED, *facts], "challenges": [], "dropped": False}

    kept, dropped = validate_items(items[: schema.MAX_CHALLENGES_PER_CALL * 2], material)
    saved: list[dict] = []
    for item in kept:
        row = store.create_challenge(
            session,
            owner_id=owner_id,
            frame_id=str(frame["id"]),
            kind=schema.CHALLENGE_KIND_COUNTEREXAMPLE,
            document_id=item["document_id"],
            statement=schema.format_counterexample_statement(item["kind"], item["statement"]),
            evidence_quote=item["evidence_quote"],
            allowed_document_ids=allowed,
        )
        if row:
            saved.append(row)
    if not items:
        facts.insert(0, schema.FACT_CHALLENGE_NONE)
    elif not saved:
        facts.insert(0, schema.FACT_CHALLENGE_ALL_DROPPED)
    elif dropped:
        facts.insert(0, schema.FACT_CHALLENGE_SOME_DROPPED)
    return {"available": True, "facts": facts, "challenges": saved, "dropped": bool(dropped) or (bool(kept) and not saved)}


__all__ = [
    "CounterexampleItem",
    "CounterexampleOutput",
    "FEATURE_COUNTEREXAMPLE",
    "run_counterexample",
    "validate_items",
]
