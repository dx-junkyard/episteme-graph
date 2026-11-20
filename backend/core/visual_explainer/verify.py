"""論文の図解 — 独立照合（担当 B・AI・候補）。

設計: ``docs/features/paper_visual_explainer_design.md`` §7.3。

生成とは別の 1 コール。図の可視テキストと素材だけを渡し、生成側の理由付けは渡さない。
指摘の逐語引用は V5 と同じ検査（``validator.quote_in_original``）を通し、通らない指摘は捨てる。
指摘は図に自動で反映しない（PV1 — 保存は builder が行の evidence に添えるだけ）。
U層 feature ``admin:visual_explainer_verify``。呼び出しの失敗は例外を外に出さず ``([], False)``。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

from pydantic import BaseModel

from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.visual_explainer import prompt, schema
from core.visual_explainer.validator import quote_in_original

logger = logging.getLogger(__name__)

FEATURE_VERIFY = "admin:visual_explainer_verify"

#: 素材の逐語引用が無くてよい指摘の種類（「根拠が見当たらない」は引く根拠が無いことの指摘、
#: 「一般的な説明の誤り」は論文に無い話題の指摘を含むため引用が無いことがある）。
QUOTE_OPTIONAL_KINDS = frozenset({"unsupported", "general_error", "clarity"})


def _findings_of(response: Any) -> list[dict]:
    if response is None:
        return []
    if isinstance(response, BaseModel):
        data = response.model_dump()
    elif isinstance(response, Mapping):
        data = dict(response)
    else:
        return []
    items = data.get("findings")
    return [dict(f) for f in items if isinstance(f, Mapping)] if isinstance(items, list) else []


def filter_findings(raw: list[dict], plates: list[Mapping[str, Any]], material: Mapping[str, Any]) -> list[dict]:
    """指摘を検査して残す（純関数）。

    - ``schema.ReviewFinding`` の形（kind は ``FINDING_KINDS``）に合わないものは捨てる。
    - ``source_quote`` は素材に逐語で在ること。空は ``unsupported`` だけ許す。
    - ``plate_order`` は存在する図の番号か None。
    """
    orders = {int(p.get("order")) for p in plates if isinstance(p, Mapping) and isinstance(p.get("order"), int)}
    kept: list[dict] = []
    for item in raw:
        try:
            finding = schema.ReviewFinding.model_validate(item)
        except Exception:  # noqa: BLE001
            continue
        if finding.plate_order is not None and finding.plate_order not in orders:
            continue
        quote = finding.source_quote.strip()
        if quote:
            if not quote_in_original(quote, material):
                continue
        elif finding.kind not in QUOTE_OPTIONAL_KINDS:
            continue
        kept.append(finding.model_dump())
    return kept


def run_verification(
    plates: list[dict],
    material: dict,
    *,
    document_id: str,
    user_id: str,
    model: str | None = None,
    structured_fn: Callable[..., Any] | None = None,
) -> tuple[list[dict], bool]:
    """``(指摘の列 = schema.ReviewFinding の dict, 照合が行われたか)`` を返す。

    ``structured_fn`` は builder が自分の LLM 関数を渡すための差し込み口（省略時はこのモジュールの
    ``generate_text_with_structured_output``）。呼び出しが失敗しても例外を外に出さず ``([], False)``。
    """
    if not plates:
        return [], False
    try:
        content = prompt.build_verification_prompt(plates, material)
        with usage_context(FEATURE_VERIFY, user_id=user_id or None, document_id=document_id or None):
            response = structured_call(
                content,
                schema.ReviewLLMWire,
                structured_fn=structured_fn or generate_text_with_structured_output,
                model=model,
                degraded=None,
                log_label="visual explainer verify",
            )
    except Exception:  # noqa: BLE001 — 照合の失敗で図の保存を止めない
        logger.warning("visual explainer verify failed document=%s", document_id, exc_info=True)
        return [], False
    if response is None:
        return [], False
    try:
        return filter_findings(_findings_of(response), plates, material), True
    except Exception:  # noqa: BLE001
        logger.warning("visual explainer verify: findings filter failed document=%s", document_id, exc_info=True)
        return [], False


__all__ = ["FEATURE_VERIFY", "filter_findings", "run_verification"]
