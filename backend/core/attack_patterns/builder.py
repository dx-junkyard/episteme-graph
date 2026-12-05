"""攻略の型のライブラリ — 攻略の読み取りの**唯一の入口**（材料 → 生成 → 検査 → 保存・§7.4）。

設計: ``docs/features/attack_pattern_library_design.md`` §7.4。

流れ: 材料（非 LLM）→ 材料が無ければ AI を呼ばず ``skipped`` → 1 操作 = 1 コール（応答が形として読めないか、
どの項目も根拠を示せなかったときだけ修復 1 回）→ 検査（項目単位）→ 保存（候補）。

公開口は 3 つ（定額枠の代役で実機を確かめられるように、プロンプトを組む段と応答を保存する段を分ける）:

- ``build_prompt_for_document(session, document_id)`` → ``{"status", "prompt", "material", "facts"}``（AI を呼ばない）
- ``store_readings_from_response(session, document_id, response, material, ...)`` → 結果（応答は文字列・dict・
  pydantic のどれでもよい。検査して候補として保存する）
- ``build_and_store_readings(session, document_id, ..., generate_fn=None)`` → 上の 2 つを生成でつなぐ。
  ``generate_fn(prompt: str, model) -> response | None`` を注入できる（既定はこのモジュールの ``_generate``）。

- LLM の例外・応答なしは外に出さず ``failed`` + 事実文（何も保存しない）。
- 回数の上限（CostGate）と監査はルート側（``before_llm`` で最初のコールの直前に 1 回だけ消費する）。
- 生成の入口は教員の明示操作だけ。パイプラインのステージにしない。
- 理論モジュールの builder・同一性候補・D層の台帳に渡さない（AK10 / AK-O2）。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

from pydantic import BaseModel

from core.attack_patterns import material as material_mod
from core.attack_patterns import prompt as prompt_mod
from core.attack_patterns import readings_store, schema
from core.attack_patterns.validator import validate_readings
from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import extract_json, structured_call

logger = logging.getLogger(__name__)

FEATURE_READ_ATTACKS = "admin:attack_readings"

STATUS_SAVED = "saved"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"

#: 1 操作のコールの上限（本体 1 + 修復 1）。
MAX_CALLS_PER_OPERATION = 2


def _generate(prompt_text: str, model: str | None) -> Any:
    return structured_call(
        [{"role": "user", "content": prompt_text}],
        prompt_mod.AttackReadingsWire,
        structured_fn=generate_text_with_structured_output,
        model=model,
        degraded=None,
        log_label="attack readings",
    )


def parse_response(response: Any) -> list[dict] | None:
    """応答 → 項目の列。形として読めなければ ``None``。

    文字列（代役の応答・フェンス付き JSON を含む）・dict・pydantic を受ける。
    """
    if response is None:
        return None
    data: Any = response
    if isinstance(response, BaseModel):
        data = response.model_dump()
    elif isinstance(response, (str, bytes)):
        text = response.decode("utf-8", "replace") if isinstance(response, bytes) else response
        try:
            data = extract_json(text)
        except Exception:  # noqa: BLE001
            return None
    if not isinstance(data, Mapping) or not isinstance(data.get("readings"), list):
        return None
    return [dict(r) if isinstance(r, Mapping) else r for r in data["readings"]]


def _result(status: str, facts: list[str], *, created=None, dropped=None, dropped_handles=None,
            coverage=None, superseded=None, calls: int = 0) -> dict:
    return {
        "status": status,
        "created": list(created or []),
        "superseded": list(superseded or []),
        "dropped": [{"index": d.get("index"), "reason": str(d.get("reason") or "")} for d in dropped or []],
        "dropped_handles": [
            {"index": d.get("index"), "handle": str(d.get("handle") or ""), "reason": str(d.get("reason") or "")}
            for d in dropped_handles or []
        ],
        "coverage": coverage or {},
        "facts": list(dict.fromkeys(facts)),
        "llm_calls": calls,
    }


def _truncation_facts(material: Mapping[str, Any]) -> list[str]:
    coverage = material.get("coverage") or {}
    if any(bool((c or {}).get("truncated")) for c in coverage.values()):
        return [schema.FACT_READINGS_TRUNCATED]
    return []


def build_prompt_for_document(session: Any, document_id: str) -> dict:
    """材料を読んでプロンプトを組むだけ（AI を呼ばない）。

    戻り値 ``{"status": "ready" | "skipped" | "failed", "prompt": str, "material": dict, "facts": [...]}``。
    """
    try:
        material = material_mod.load_material(session, document_id)
    except Exception:  # noqa: BLE001
        logger.warning("attack readings: material failed for %s", document_id, exc_info=True)
        return {"status": STATUS_FAILED, "prompt": "", "material": {}, "facts": [schema.FACT_READINGS_LLM_FAILED]}
    if not material_mod.has_readable_material(material):
        return {"status": STATUS_SKIPPED, "prompt": "", "material": material,
                "facts": [schema.FACT_READINGS_NO_MATERIAL]}
    return {
        "status": "ready",
        "prompt": prompt_mod.build_reading_prompt(material.get("items") or {}),
        "material": material,
        "facts": _truncation_facts(material),
    }


def _validate(response: Any, material: Mapping[str, Any], document_id: str):
    items = parse_response(response)
    if items is None:
        return None, [], [], []
    accepted, dropped, dropped_handles = validate_readings(items, material, document_id=document_id)
    return items, accepted, dropped, dropped_handles


def store_validated(
    session: Any,
    document_id: str,
    accepted: list[dict],
    *,
    material: Mapping[str, Any],
    user_id: Any = None,
    model: str | None = None,
    dropped=None,
    dropped_handles=None,
    calls: int = 0,
) -> dict:
    facts = _truncation_facts(material)
    coverage = material.get("coverage") or {}
    if any(a.get("obstacle_kind_coerced") for a in accepted):
        facts.append(schema.FACT_READINGS_COERCED)
    if not accepted:
        if dropped:
            return _result(STATUS_FAILED, [schema.FACT_READINGS_ALL_DROPPED, *facts], dropped=dropped,
                           dropped_handles=dropped_handles, coverage=coverage, calls=calls)
        return _result(STATUS_SAVED, [schema.FACT_READINGS_NOTHING_NEW, *facts], dropped=dropped,
                       dropped_handles=dropped_handles, coverage=coverage, calls=calls)
    try:
        saved = readings_store.insert_candidates(
            session, document_id=document_id, items=accepted, created_by=user_id,
            basis={"model": model or "", "feature": FEATURE_READ_ATTACKS},
        )
    except Exception:  # noqa: BLE001
        logger.warning("attack readings: save failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_READINGS_SAVE_FAILED], dropped=dropped,
                       dropped_handles=dropped_handles, coverage=coverage, calls=calls)
    if saved.get("superseded"):
        facts.append(schema.FACT_READINGS_SUPERSEDED)
    created = saved.get("created") or []
    head = schema.FACT_READINGS_SAVED if created else schema.FACT_READINGS_NOTHING_NEW
    return _result(STATUS_SAVED, [head, *facts], created=created, superseded=saved.get("superseded"),
                   dropped=dropped, dropped_handles=dropped_handles, coverage=coverage, calls=calls)


def store_readings_from_response(
    session: Any,
    document_id: str,
    response: Any,
    material: Mapping[str, Any],
    *,
    user_id: Any = None,
    model: str | None = None,
) -> dict:
    """応答（文字列・dict・pydantic）を検査して候補として保存する（AI を呼ばない）。コミットは呼び出し側。"""
    items, accepted, dropped, dropped_handles = _validate(response, material, document_id)
    if items is None:
        return _result(STATUS_FAILED, [schema.FACT_READINGS_LLM_FAILED], coverage=material.get("coverage") or {})
    return store_validated(session, document_id, accepted, material=material, user_id=user_id, model=model,
                           dropped=dropped, dropped_handles=dropped_handles)


def build_and_store_readings(
    session: Any,
    document_id: str,
    *,
    user_id: Any = None,
    model: str | None = None,
    before_llm: Callable[[], None] | None = None,
    generate_fn: Callable[[str, str | None], Any] | None = None,
) -> dict:
    """攻略の読み取りを作って候補として保存する。コミットは呼び出し側。

    ``before_llm`` は最初の LLM 呼び出しの直前に 1 回だけ呼ぶ関数（日次上限の消費）。材料が無く AI を
    呼ばないときは呼ばない。例外（429 など）はそのまま外へ出す。
    """
    prepared = build_prompt_for_document(session, document_id)
    material = prepared.get("material") or {}
    if prepared["status"] != "ready":
        return _result(prepared["status"], prepared["facts"], coverage=material.get("coverage") or {})

    generate = generate_fn or _generate
    if before_llm is not None:
        before_llm()

    calls = 0
    try:
        with usage_context(feature=FEATURE_READ_ATTACKS, user_id=user_id, document_id=document_id):
            calls += 1
            response = generate(prepared["prompt"], model)
            items, accepted, dropped, dropped_handles = _validate(response, material, document_id)
            needs_repair = items is None or (not accepted and bool(dropped))
            if needs_repair and calls < MAX_CALLS_PER_OPERATION:
                reasons = [str(d.get("reason") or "") for d in dropped] if items is not None else []
                calls += 1
                response = generate(prompt_mod.build_repair_prompt(material.get("items") or {}, reasons), model)
                items, accepted, dropped, dropped_handles = _validate(response, material, document_id)
    except Exception:  # noqa: BLE001 — LLM の例外は外に出さない（何も保存しない）
        logger.warning("attack readings: generation failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_READINGS_LLM_FAILED], coverage=material.get("coverage") or {},
                       calls=calls)
    if items is None:
        return _result(STATUS_FAILED, [schema.FACT_READINGS_LLM_FAILED], coverage=material.get("coverage") or {},
                       calls=calls)
    return store_validated(session, document_id, accepted, material=material, user_id=user_id, model=model,
                           dropped=dropped, dropped_handles=dropped_handles, calls=calls)


__all__ = [
    "FEATURE_READ_ATTACKS",
    "MAX_CALLS_PER_OPERATION",
    "build_and_store_readings",
    "build_prompt_for_document",
    "parse_response",
    "store_readings_from_response",
    "store_validated",
]
