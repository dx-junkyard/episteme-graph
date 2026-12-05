"""部品の短い名前 — 生成 + 検査 + 保存の唯一の入口。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12.4。

流れ: 素材（非 LLM）→ 部品が 0 件なら AI を呼ばず ``skipped`` → 生成 1 コール → 機械検査（項目単位）→
通った名前が 0 件で、落ちた項目があれば理由を添えて 1 回だけ作り直し（LLM は最大 2 回）→
``store.insert_candidates``。既存の名前（approved / 見送り）は変えない（PN4）。

- LLM 関数は**このモジュールの属性**（``generate_text_with_structured_output``）で、テストは
  ``patch("core.theory_part_names.builder.generate_text_with_structured_output")`` で差し替える。
- 回数の上限（CostGate）と監査はルート側。LLM の例外は外に出さず ``failed``（既存の名前は変えない）。
- 生成の入口は教員の明示操作だけ（PN2）。パイプラインのステージにしない。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from pydantic import BaseModel

from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.theory_part_names import prompt, schema, store
from core.theory_part_names.material import build_material
from core.theory_part_names.validator import validate_names

logger = logging.getLogger(__name__)

FEATURE_GENERATE = "admin:theory_part_names"
CREATED_BY = "theory_part_names"

STATUS_SAVED = "saved"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"

MAX_LLM_CALLS_PER_OPERATION = 2


def _items_of(response: Any) -> list[dict] | None:
    if response is None:
        return None
    data = response.model_dump() if isinstance(response, BaseModel) else response
    if not isinstance(data, dict) or not isinstance(data.get("names"), list):
        return None
    return [dict(n) for n in data["names"] if isinstance(n, dict)]


def _generate(messages: list[dict], model: str | None) -> list[dict] | None:
    response = structured_call(
        messages,
        prompt.PartNamesWire,
        structured_fn=generate_text_with_structured_output,
        model=model,
        degraded=None,
        log_label="theory part names generate",
    )
    return _items_of(response)


def _result(status: str, facts: list[str], *, created=None, dropped=None, skipped=None) -> dict:
    return {
        "status": status,
        "created": list(created or []),
        "dropped": [
            {"handle": str(d.get("handle") or ""), "name": str(d.get("name") or ""), "reason": str(d.get("reason") or "")}
            for d in (dropped or [])
        ],
        "skipped_facts": list(skipped or []),
        "facts": list(facts),
    }


def build_and_store_names(
    session: Any,
    document_id: str,
    *,
    dto: Mapping[str, Any],
    paper: Mapping[str, Any] | None,
    user_id: Any = None,
    model: str | None = None,
    language: str = "ja",
    before_llm: Any = None,
) -> dict:
    """名前の候補を作って保存する。保存したら ``created`` に行を返す。コミットは呼び出し側。

    ``before_llm`` は最初の LLM 呼び出しの直前に 1 回だけ呼ぶ関数（日次上限の消費）。素材が無く AI を
    呼ばないときは呼ばない。例外（429 など）はそのまま外へ出す。
    """
    if not (dto or {}).get("available"):
        return _result(STATUS_SKIPPED, [schema.FACT_NOT_AVAILABLE])
    try:
        live = store.list_live(session, document_id)
        material = build_material(dto, paper, live, language=language)
    except Exception:  # noqa: BLE001
        logger.warning("theory part names: material failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_NO_PARTS])
    if not material["table"]:
        return _result(STATUS_SKIPPED, [schema.FACT_NO_PARTS])

    try:
        dismissed = store.dismissed_names(session, document_id)
    except Exception:  # noqa: BLE001
        logger.warning("theory part names: dismissed lookup failed", exc_info=True)
        dismissed = {}

    if before_llm is not None:
        before_llm()
    messages: list[dict] = [{"role": "user", "content": prompt.build_generation_prompt(material)}]
    accepted: list[dict] = []
    dropped: list[dict] = []
    try:
        with usage_context(feature=FEATURE_GENERATE, user_id=user_id, document_id=document_id):
            items = _generate(messages, model)
            if items is None:
                return _result(STATUS_FAILED, [schema.FACT_LLM_FAILED])
            accepted, dropped = validate_names(items, material, dismissed=dismissed)
            if not accepted and dropped:
                messages = messages + [{"role": "user", "content": prompt.build_repair_prompt(dropped)}]
                retry = _generate(messages, model)
                if retry is not None:
                    accepted, dropped_retry = validate_names(retry, material, dismissed=dismissed)
                    dropped = dropped + dropped_retry
    except Exception:  # noqa: BLE001 — LLM の例外は外に出さない
        logger.warning("theory part names: generation failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_LLM_FAILED])

    if not accepted:
        return _result(STATUS_FAILED, [schema.FACT_ALL_DROPPED], dropped=dropped)

    basis_base = {"model": model or ""}
    rows = {r["handle"]: r for r in material["table"]}
    try:
        saved = store.insert_candidates(
            session,
            document_id=document_id,
            items=[
                {
                    "part_key": a["part_key"],
                    "part_kind": a["part_kind"],
                    "name": a["name"],
                    "basis": {
                        **basis_base,
                        "heading": rows.get(a["handle"], {}).get("heading", ""),
                        "process": rows.get(a["handle"], {}).get("process", []),
                        "symbols": rows.get(a["handle"], {}).get("symbols", []),
                    },
                }
                for a in accepted
            ],
            created_by=user_id,
        )
    except Exception:  # noqa: BLE001
        logger.warning("theory part names: save failed for %s", document_id, exc_info=True)
        return _result(STATUS_FAILED, [schema.FACT_SAVE_FAILED], dropped=dropped)

    skipped = [f"{s['name']}: {s['reason']}" for s in saved["skipped"]]
    if not saved["created"]:
        return _result(STATUS_SAVED, [schema.FACT_NOTHING_NEW], dropped=dropped, skipped=skipped)
    return _result(
        STATUS_SAVED, [schema.FACT_SAVED], created=saved["created"], dropped=dropped, skipped=skipped
    )
