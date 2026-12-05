"""手法のカード — 型の読み取りの**唯一の入口**（材料 → 生成 → 検査 → 保存・§4.3 / §21.3）。

設計: ``docs/features/method_cards_design.md`` §21.3。

流れ: 材料（非 LLM）→ 対象が 0 件なら AI を呼ばず ``skipped`` → 束（``KIND_BUNDLE_SIZE``）ごとに 1 コール・
1 操作 ``KIND_MAX_CALLS_PER_OPERATION`` コールまで → 検査（項目単位）→ 保存。

- 型が ``unspecified`` で族も解析と同じ項目は保存しない（読み直しの情報が無い）。
- LLM の例外・応答なしは外に出さず ``failed`` + 事実文。**どれかの束が失敗したら何も保存しない**。
- 取りこぼしは ``coverage_report`` の形で返す（母集合 = 対象の手順 / 処理 = 読み取りを保存した手順）。
- LLM 関数は**このモジュールの属性**（``generate_text_with_structured_output``）で、テストは
  ``patch("core.method_cards.kind_builder.generate_text_with_structured_output")`` で差し替える。
- 回数の上限（CostGate）と監査はルート側（``before_llm`` で最初のコールの直前に 1 回だけ消費する）。
- 生成の入口は教員の明示操作だけ。パイプラインのステージにしない。
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel

from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.method_cards import kind_material, kind_prompt, readings, schema
from core.method_cards.kind_validator import validate_readings

logger = logging.getLogger(__name__)

FEATURE_READ_KINDS = "admin:method_kinds"

STATUS_SAVED = "saved"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"


def _items_of(response: Any) -> list[dict] | None:
    if response is None:
        return None
    data = response.model_dump() if isinstance(response, BaseModel) else response
    if not isinstance(data, dict) or not isinstance(data.get("readings"), list):
        return None
    return [dict(r) for r in data["readings"] if isinstance(r, dict)]


def _generate(bundle: list[dict], model: str | None) -> list[dict] | None:
    response = structured_call(
        [{"role": "user", "content": kind_prompt.build_reading_prompt(bundle)}],
        kind_prompt.KindReadingsWire,
        structured_fn=generate_text_with_structured_output,
        model=model,
        degraded=None,
        log_label="method kinds read",
    )
    return _items_of(response)


def _coverage(population: int, processed: int, reasons: list[str]) -> dict:
    from episteme_graph.agents.coverage_report import build_coverage_report

    return build_coverage_report(
        population=population, processed=processed, reasons=reasons, unit="derivation_step",
    )


def _result(status: str, facts: list[str], *, created=None, dropped=None, coverage=None) -> dict:
    return {
        "status": status,
        "created": list(created or []),
        "dropped": [{"handle": str(d.get("handle") or ""), "reason": str(d.get("reason") or "")} for d in dropped or []],
        "coverage": coverage or _coverage(0, 0, []),
        "facts": list(facts),
    }


def build_and_store_readings(
    session: Any,
    document_id: str,
    *,
    user_id: Any = None,
    model: str | None = None,
    before_llm: Any = None,
) -> dict:
    """型の読み取りを作って候補として保存する。コミットは呼び出し側。

    ``before_llm`` は最初の LLM 呼び出しの直前に 1 回だけ呼ぶ関数（日次上限の消費）。対象が無く AI を
    呼ばないときは呼ばない。例外（429 など）はそのまま外へ出す。
    """
    try:
        material = kind_material.load_material(session, document_id)
    except Exception:  # noqa: BLE001
        logger.warning("method kinds: material failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_KINDS_LLM_FAILED])
    items = material.get("items") or []
    population = int(material.get("population") or 0)
    if not items:
        return _result(STATUS_SKIPPED, [schema.FACT_KINDS_NO_TARGET], coverage=_coverage(population, 0, []))

    size = schema.KIND_BUNDLE_SIZE
    bundles = [items[i:i + size] for i in range(0, len(items), size)]
    read_bundles = bundles[: schema.KIND_MAX_CALLS_PER_OPERATION]
    over_limit = len(bundles) > len(read_bundles)

    if before_llm is not None:
        before_llm()

    accepted: list[dict] = []
    dropped: list[dict] = []
    returned: set[str] = set()
    try:
        with usage_context(feature=FEATURE_READ_KINDS, user_id=user_id, document_id=document_id):
            for bundle in read_bundles:
                response = _generate(bundle, model)
                if response is None:
                    return _result(STATUS_FAILED, [schema.FACT_KINDS_LLM_FAILED],
                                   coverage=_coverage(population, 0, ["llm_failed"]))
                ok, bad = validate_readings(
                    response, material, allowed_handles=[item["handle"] for item in bundle],
                )
                accepted.extend(ok)
                dropped.extend(bad)
                returned.update(str((r or {}).get("handle") or "") for r in response)
    except Exception:  # noqa: BLE001 — LLM の例外は外に出さない（何も保存しない）
        logger.warning("method kinds: generation failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_KINDS_LLM_FAILED],
                       coverage=_coverage(population, 0, ["llm_failed"]))

    to_save: list[dict] = []
    unspecified = False
    for item in accepted:
        if not item["kind_key"] and item["family"] == item["analysis_family"]:
            unspecified = True  # 読み直しの情報が無い — 保存しない
            continue
        to_save.append(item)

    reasons: list[str] = []
    if over_limit:
        reasons.append(schema.KIND_REASON_CALL_LIMIT)
    if dropped:
        reasons.append(schema.KIND_REASON_VALIDATION)
    if unspecified:
        reasons.append(schema.KIND_REASON_UNSPECIFIED)
    read_handles = {item["handle"] for bundle in read_bundles for item in bundle}
    if read_handles - returned:
        reasons.append(schema.KIND_REASON_NOT_RETURNED)

    facts: list[str] = []
    if over_limit:
        facts.append(schema.FACT_KINDS_TRUNCATED)
    if unspecified:
        facts.append(schema.FACT_KINDS_UNSPECIFIED)

    if not to_save:
        if dropped and not accepted:
            return _result(STATUS_FAILED, [schema.FACT_KINDS_ALL_DROPPED, *facts], dropped=dropped,
                           coverage=_coverage(population, 0, reasons))
        return _result(STATUS_SAVED, [schema.FACT_KINDS_NOTHING_NEW, *facts], dropped=dropped,
                       coverage=_coverage(population, 0, reasons))

    rows = [
        {
            "step_id": step_id,
            "family": item["family"],
            "kind_key": item["kind_key"],
            "analysis_family": item["analysis_family"],
            "evidence_quote": item["evidence_quote"],
        }
        for item in to_save
        for step_id in item["step_ids"]
    ]
    try:
        saved = readings.insert_candidates(
            session, document_id=document_id, items=rows, created_by=user_id,
            basis={"model": model or "", "feature": FEATURE_READ_KINDS},
        )
    except Exception:  # noqa: BLE001
        logger.warning("method kinds: save failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_KINDS_SAVE_FAILED], dropped=dropped,
                       coverage=_coverage(population, 0, reasons))

    created = saved["created"]
    coverage = _coverage(population, len({row["step_id"] for row in created}), reasons)
    if not created:
        return _result(STATUS_SAVED, [schema.FACT_KINDS_NOTHING_NEW, *facts], dropped=dropped, coverage=coverage)
    return _result(STATUS_SAVED, [schema.FACT_KINDS_SAVED, *facts], created=created, dropped=dropped,
                   coverage=coverage)


__all__ = ["FEATURE_READ_KINDS", "build_and_store_readings"]
