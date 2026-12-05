"""手法のカード — 名前のある手法の原案の**唯一の入口**（手順 1 つ・材料 → 生成 → 検査 → 保存・§22.4）。

設計: ``docs/features/method_cards_design.md`` §22.4。

流れ: 手順が live か → 生きている結び付けがあれば AI を呼ばず事実文 → 対象外なら事実文 → 材料（非 LLM）→
``before_llm``（日次上限の消費）→ 1 コール → 検査 → 保存。

- ``existing``: 候補の結び付けだけを作る（``mapping_justification='llm_candidate'``）。
- ``new``: 同じ正規化名のカードが既にあればそれを使う。無ければ候補のエントリ（``candidate_key = mc|named|d-…``・
  ``review_status='candidate'``・``mapping_justification='llm_candidate'``）を作り、候補の結び付けを作る。
  同じキーのエントリが見送られていれば作り直さない（事実文）。
- ``none``: 何も保存しない。
- 見送り済みの組は作り直さない（``create_candidate`` が既存行を返す）。
- LLM の例外・応答なし・検査落ちは外に出さず ``failed`` + 事実文（何も保存しない）。
- LLM 関数は**このモジュールの属性**（``generate_text_with_structured_output``）で、テストは
  ``patch("core.method_cards.name_builder.generate_text_with_structured_output")`` で差し替える。
- 書き込みは既存の関数（``core.library.store.create_entry`` / ``core.deliberation.identity_links.create_candidate``）
  だけを通す（それぞれ自前のトランザクション）。``session`` は読みだけに使う。コミットは呼び出し側の責務ではない。
- 生成の入口は教員の明示操作だけ。パイプラインのステージにしない。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from pydantic import BaseModel

from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.method_cards import name_material, name_prompt, named_links, readings, resolve, schema, store, vocab
from core.method_cards.name_validator import validate_draft

logger = logging.getLogger(__name__)

FEATURE_DRAFT_NAMES = "admin:method_names"

STATUS_SAVED = "saved"
STATUS_SKIPPED = "skipped"
STATUS_NONE = "none"
STATUS_FAILED = "failed"


def _result(status: str, facts: list[str], *, decision: str = "", link=None, card_ref=None,
            created_entry_id: str = "", reason: str = "") -> dict:
    return {
        "status": status,
        "decision": decision,
        "link": link,
        "card_ref": card_ref,
        "created_entry_id": created_entry_id,
        "reason": reason,
        "facts": list(facts),
    }


def _generate(material: Mapping[str, Any], model: str | None) -> dict | None:
    response = structured_call(
        [{"role": "user", "content": name_prompt.build_draft_prompt(material["item"], material["catalog"])}],
        name_prompt.NameDraftWire,
        structured_fn=generate_text_with_structured_output,
        model=model,
        degraded=None,
        log_label="method names draft",
    )
    if response is None:
        return None
    data = response.model_dump() if isinstance(response, BaseModel) else response
    return data if isinstance(data, dict) else None


def _find_card_by_name(cards: Mapping[str, dict], name: str, aliases: list[str]) -> dict | None:
    """名前か別名の正規化が一致する、取り込み済みの名前のある手法（見送りは ``load_cards`` が除く）。"""
    from core.library.schema import normalize_label

    wanted = {normalize_label(x) for x in [name, *aliases] if str(x or "").strip()}
    wanted.discard("")
    if not wanted:
        return None
    for key, row in cards.items():
        if not str(key).startswith(vocab.CARD_KEY_NAMED_PREFIX):
            continue
        names = [row.get("name") or "", *(row.get("aliases") or [])]
        if wanted & {normalize_label(x) for x in names if str(x or "").strip()}:
            return row
    return None


def _instance_ref(document_id: str, step_id: str):
    from core.deliberation.schema import ELEMENT_DERIVATION_STEP, SCOPE_DOCUMENT, ElementRef

    # derivation_step は W層 ElementRef の要素型ではない（同一性リンクの instance 型だけ）ので validate() を通さない。
    return ElementRef(
        scope=SCOPE_DOCUMENT, element_type=ELEMENT_DERIVATION_STEP, element_id=str(step_id),
        document_id=str(document_id),
    )


def create_step_link(
    *, document_id: str, step_row: Mapping[str, Any], entry_id: str, name: str, justification: str,
    quote: str = "", created_by: Any = None, reason: str = "",
) -> dict:
    """手順 → 名前のある手法の同一性リンクの候補を 1 本作る（既存行があればそのまま返る = P4）。"""
    from core.deliberation import identity_links

    return identity_links.create_candidate(
        _instance_ref(document_id, str(step_row.get("id") or "")),
        entry_id,
        local_expression={"name": name},
        evidence=[{"quote": quote}] if quote else None,
        reason=reason,
        created_by=None if created_by is None else str(created_by),
        mapping_justification=justification,
    )


def _link_payload(link: Mapping[str, Any], name: str) -> dict:
    return {
        "id": str(link.get("id") or ""),
        "status": str(link.get("status") or ""),
        "mapping_justification": str(link.get("mapping_justification") or ""),
        "name": name,
        "quote": next(
            (str(e.get("quote") or "") for e in (link.get("evidence") or []) if isinstance(e, dict)), ""
        ),
    }


def build_and_store_draft(
    session: Any,
    document_id: str,
    step: str,
    *,
    user_id: Any = None,
    model: str | None = None,
    before_llm: Any = None,
) -> dict:
    """手順 1 つの名前のある手法の原案を作り、候補として保存する。

    ``before_llm`` は LLM 呼び出しの直前に 1 回だけ呼ぶ関数（日次上限の消費）。AI を呼ばないときは呼ばない。
    例外（429 など）はそのまま外へ出す。戻り値の ``link`` は ``{id, status, mapping_justification, name, quote}``。
    """
    parsed = store.parse_step_ref(step)
    if parsed is None:
        return _result(STATUS_FAILED, [schema.FACT_STEP_NOT_FOUND])
    step_row = readings.find_live_step(session, document_id, parsed[0], parsed[1])
    if step_row is None:
        return _result(STATUS_SKIPPED, [schema.FACT_STEP_NOT_FOUND])
    if named_links.live_link_for_step(session, step_row["id"]) is not None:
        return _result(STATUS_SKIPPED, [schema.FACT_NAMES_ALREADY_LINKED])
    if not name_material.is_target(step_row):
        return _result(STATUS_SKIPPED, [schema.FACT_NAMES_STEP_NOT_TARGET])
    try:
        material = name_material.load_material(session, document_id, step_row)
    except Exception:  # noqa: BLE001
        logger.warning("method names: material failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_NAMES_LLM_FAILED])

    if before_llm is not None:
        before_llm()

    try:
        with usage_context(feature=FEATURE_DRAFT_NAMES, user_id=user_id, document_id=document_id):
            raw = _generate(material, model)
    except Exception:  # noqa: BLE001 — LLM の例外は外に出さない（何も保存しない）
        logger.warning("method names: generation failed for %s", document_id, exc_info=True)
        raw = None
    if raw is None:
        return _result(STATUS_FAILED, [schema.FACT_NAMES_LLM_FAILED])

    checked = validate_draft(raw, material)
    decision = str(checked.get("decision") or "")
    if not checked.get("ok"):
        return _result(STATUS_FAILED, [schema.FACT_NAMES_DROPPED], decision=decision,
                       reason=str(checked.get("reason") or ""))
    if decision == name_prompt.DECISION_NONE:
        return _result(STATUS_NONE, [schema.FACT_NAMES_DRAFT_NONE], decision=decision)

    cards: Mapping[str, dict] = material.get("cards") or {}
    quote = str(checked.get("evidence_quote") or "")
    facts: list[str] = []
    created_entry_id = ""
    try:
        if decision == name_prompt.DECISION_EXISTING:
            row = cards.get(checked["existing_key"]) or {}
            entry_id = str(row.get("entry_id") or "")
            name = str(row.get("name") or "")
            card_ref = resolve.card_ref_for_named(row)
            facts.append(schema.FACT_NAMES_DRAFT_EXISTING)
        else:
            new = checked["new"]
            existing = _find_card_by_name(cards, new["name"], new["aliases"])
            if existing is not None:
                entry_id = str(existing.get("entry_id") or "")
                name = str(existing.get("name") or "")
                card_ref = resolve.card_ref_for_named(existing)
                facts.append(schema.FACT_NAMES_DRAFT_EXISTING)
            else:
                from core.library import schema as lib_schema
                from core.library import store as lib_store

                slug = vocab.draft_slug_for_name(new["name"])
                card_key = vocab.card_key_for_named(slug)
                candidate_key = vocab.seed_key_for(card_key)
                prior = lib_store.get_entry_by_candidate_key(candidate_key)
                if prior is not None and str(prior.get("review_status") or "") == lib_schema.REVIEW_STATUS_DISMISSED:
                    return _result(STATUS_SKIPPED, [schema.FACT_NAMES_ENTRY_DISMISSED], decision=decision)
                body = dict(new["body"])
                body["key"] = card_key
                if prior is None:
                    prior = lib_store.create_entry(
                        domain_key=lib_schema.DOMAIN_KEY_UNASSIGNED,
                        entry_type="method",
                        name=new["name"],
                        aliases=new["aliases"],
                        summary=str(body["card"]["one_line"]),
                        body={"method_card": body},
                        created_by=None if user_id is None else str(user_id),
                        review_status=lib_schema.REVIEW_STATUS_CANDIDATE,
                        mapping_justification=lib_schema.JUSTIFICATION_LLM,
                        candidate_key=candidate_key,
                    )
                    created_entry_id = str(prior.get("id") or "")
                entry_id = str(prior.get("id") or "")
                name = str(prior.get("name") or new["name"])
                card_ref = resolve.card_ref_for_named(
                    {"card_key": card_key, "name": name, "method_card": body}
                )
                facts.append(schema.FACT_NAMES_DRAFT_NEW)
                if checked.get("fields_dropped"):
                    facts.append(schema.FACT_NAMES_FIELDS_DROPPED)
        if not entry_id:
            return _result(STATUS_FAILED, [schema.FACT_NAMES_SAVE_FAILED], decision=decision)
        link = create_step_link(
            document_id=document_id, step_row=step_row, entry_id=entry_id, name=name,
            justification="llm_candidate", quote=quote, created_by=user_id,
            reason="AI がこの手順を名前のある手法にあたると読みました。",
        )
    except Exception:  # noqa: BLE001
        logger.warning("method names: save failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_NAMES_SAVE_FAILED], decision=decision,
                       created_entry_id=created_entry_id)

    outcome = str(link.get("outcome") or "")
    if outcome in ("existing_rejected", "existing_revoked"):
        return _result(STATUS_SKIPPED, [schema.FACT_NAMES_LINK_DISMISSED], decision=decision,
                       card_ref=card_ref, created_entry_id=created_entry_id)
    return _result(STATUS_SAVED, facts, decision=decision, link=_link_payload(link, name), card_ref=card_ref,
                   created_entry_id=created_entry_id)


__all__ = ["FEATURE_DRAFT_NAMES", "build_and_store_draft", "create_step_link"]
