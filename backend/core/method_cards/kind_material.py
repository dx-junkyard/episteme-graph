"""手法のカード — 型の読み取りの材料（非 LLM・§4.3 / §21.3）。

設計: ``docs/features/method_cards_design.md`` §21.3。

- 対象 = live の手順のうち ``chain_type ∈ {equation_chain, mixed_chain}``・入力と出力の式を両方持つ
  （理論モジュールの成員と同じ条件 = TM3）・語だけで型が決まらない・読み取りの行がまだ無いもの。
- 手順ごとに 操作の語 / 解析の要約（``agent_payload.reason``。「解析による要約」と示す）/ 前提の文 /
  入力と出力の式の LaTeX / 逐語根拠。**材料の同じ手順は 1 つにまとめる**（操作の語 + 入力の式 + 出力の式。
  理論モジュールの成員の重複除去と同じキー — 1 つの成員に 1 つの読み取りが付く）。
- 資料由来の文（要約・前提・根拠・式）は untrusted。プロンプト側（``kind_prompt``）が区画に隔離する。
  ここでは制御文字を落とし、長さを切るだけ。

``load_material`` だけが DB を読む（SELECT のみ）。``build_material`` は純関数。FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.method_cards import readings, resolve, schema

logger = logging.getLogger(__name__)

#: 成員になる手順のチェーン種別（``core/theory_modules/schema.MEMBER_CHAIN_TYPES`` と同じ）。
TARGET_CHAIN_TYPES: frozenset[str] = frozenset({"equation_chain", "mixed_chain"})

_EQUATIONS_SQL = """
    SELECT agent_equation_id, latex, plain_text
      FROM knowledge_equations_live
     WHERE document_id = CAST(:document_id AS uuid)
       AND agent_equation_id = ANY(:ids)
"""

_EVIDENCE_SQL = """
    SELECT agent_evidence_id, evidence_text
      FROM knowledge_evidence
     WHERE document_id = CAST(:document_id AS uuid)
       AND agent_evidence_id = ANY(:ids)
       AND superseded_at IS NULL
"""


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _ids(value: Any) -> list[str]:
    out: list[str] = []
    for item in _as_list(value):
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _clean(text: Any, limit: int) -> str:
    from core.text_hygiene import strip_control_sequences

    cleaned = " ".join(strip_control_sequences(str(text or "")).split())
    return cleaned[:limit]


def _analysis_family(operation: str) -> str:
    from core.theory_modules.builder import analysis_family_for_operation

    return analysis_family_for_operation(operation)


def _is_target(row: Mapping[str, Any]) -> bool:
    if str(row.get("chain_type") or "").strip() not in TARGET_CHAIN_TYPES:
        return False
    if not _ids(row.get("input_equation_ids")) or not _ids(row.get("output_equation_ids")):
        return False
    operation = str(row.get("operation") or "").strip()
    ref = resolve.card_ref_for_operation(operation, _analysis_family(operation))
    # 語だけで型が決まる手順（§4.1 の 2）は読まない。
    return not (ref is not None and ref.get("level") == "kind")


def step_item(row: Mapping[str, Any], equations: Mapping[str, Mapping[str, Any]]) -> dict:
    """手順 1 つ分の材料（逐語根拠を除く）。型の読み取りと名前のある手法の原案（§22.4）が共有する。

    ``{operation, analysis_family, summary, assumptions, inputs, outputs, evidence: [], step_ids: []}``。
    """
    operation = str(row.get("operation") or "").strip()
    inputs = _ids(row.get("input_equation_ids"))
    outputs = _ids(row.get("output_equation_ids"))
    payload = _as_dict(row.get("agent_payload"))
    assumptions = _ids(payload.get("assumption_refs")) or _ids(row.get("assumption_ids"))
    return {
        "operation": operation,
        "analysis_family": _analysis_family(operation),
        "summary": _clean(payload.get("reason"), schema.KIND_SUMMARY_CHARS),
        "assumptions": [
            _clean(a, schema.KIND_SUMMARY_CHARS) for a in assumptions[: schema.KIND_ASSUMPTIONS_MAX]
        ],
        "inputs": [_clean((equations.get(eq) or {}).get("latex"), schema.KIND_LATEX_CHARS) for eq in inputs],
        "outputs": [_clean((equations.get(eq) or {}).get("latex"), schema.KIND_LATEX_CHARS) for eq in outputs],
        "evidence": [],
        "step_ids": [],
    }


def add_step_evidence(group: dict, row: Mapping[str, Any], evidence: Mapping[str, str]) -> None:
    """手順の逐語根拠を ``group["evidence"]`` に足す（上限・重複なし）。"""
    for ev_id in _ids(row.get("source_evidence_ids")):
        if len(group["evidence"]) >= schema.KIND_EVIDENCE_MAX:
            break
        text = _clean(evidence.get(ev_id), schema.KIND_EVIDENCE_CHARS)
        if text and text not in group["evidence"]:
            group["evidence"].append(text)


def build_material(
    step_rows: Iterable[Mapping[str, Any]],
    equations: Mapping[str, Mapping[str, Any]],
    evidence: Mapping[str, str],
    *,
    excluded_step_ids: Iterable[str] = (),
) -> dict:
    """読み取りの材料表。

    戻り値: ``{"items": [{handle, operation, analysis_family, summary, assumptions, inputs, outputs, evidence}],
    "handles": {handle: {"step_ids": [...], "analysis_family", "texts": [...]}}, "population": 対象の手順の数}``。
    ``items`` はプロンプトに渡す形（内部 ID を含めない）。``handles`` はサーバ側の照合用。
    """
    excluded = {str(x) for x in excluded_step_ids or ()}
    groups: dict[tuple, dict] = {}
    order: list[tuple] = []
    population = 0
    for row in step_rows or []:
        if not _is_target(row):
            continue
        step_id = str(row.get("id") or "").strip()
        if not step_id or step_id in excluded:
            continue
        population += 1
        operation = str(row.get("operation") or "").strip()
        inputs = _ids(row.get("input_equation_ids"))
        outputs = _ids(row.get("output_equation_ids"))
        key = (operation, frozenset(inputs), frozenset(outputs))
        group = groups.get(key)
        if group is None:
            group = step_item(row, equations)
            groups[key] = group
            order.append(key)
        group["step_ids"].append(step_id)
        add_step_evidence(group, row, evidence)

    items: list[dict] = []
    handles: dict[str, dict] = {}
    for index, key in enumerate(order, start=1):
        group = groups[key]
        handle = f"S{index}"
        inputs = [x for x in group["inputs"] if x]
        outputs = [x for x in group["outputs"] if x]
        items.append({
            "handle": handle,
            "operation": group["operation"],
            "analysis_family": group["analysis_family"],
            "summary_by_analysis": group["summary"],
            "assumptions": list(group["assumptions"]),
            "input_equations": inputs,
            "output_equations": outputs,
            "evidence": list(group["evidence"]),
        })
        texts = [group["summary"], *group["assumptions"], *inputs, *outputs, *group["evidence"]]
        handles[handle] = {
            "step_ids": list(group["step_ids"]),
            "analysis_family": group["analysis_family"],
            "texts": [t for t in texts if t],
        }
    return {"items": items, "handles": handles, "population": population}


def load_texts(session: Any, document_id: str, rows: Iterable[Mapping[str, Any]]) -> tuple[dict, dict]:
    """手順の行の式の LaTeX と逐語根拠を読む（SELECT のみ）。``(equations, evidence)``。"""
    targets = list(rows or [])
    eq_ids = sorted({eq for r in targets for eq in _ids(r.get("input_equation_ids")) + _ids(r.get("output_equation_ids"))})
    ev_ids = sorted({ev for r in targets for ev in _ids(r.get("source_evidence_ids"))})
    equations: dict[str, dict] = {}
    if eq_ids:
        for raw in session.execute(
            sa_text(_EQUATIONS_SQL), {"document_id": document_id, "ids": eq_ids}
        ).mappings().fetchall():
            equations[str(raw.get("agent_equation_id") or "")] = {
                "latex": str(raw.get("latex") or raw.get("plain_text") or ""),
            }
    evidence: dict[str, str] = {}
    if ev_ids:
        for raw in session.execute(
            sa_text(_EVIDENCE_SQL), {"document_id": document_id, "ids": ev_ids}
        ).mappings().fetchall():
            evidence[str(raw.get("agent_evidence_id") or "")] = str(raw.get("evidence_text") or "")
    return equations, evidence


def load_material(session: Any, document_id: str) -> dict:
    """DB から材料を読む（SELECT のみ）。読み取りの行がある手順は除く（MC6）。"""
    rows = readings.load_live_steps(session, document_id)
    excluded = readings.steps_with_any_reading(session, document_id)
    targets = [r for r in rows if _is_target(r) and str(r.get("id") or "") not in excluded]
    equations, evidence = load_texts(session, document_id, targets)
    return build_material(targets, equations, evidence, excluded_step_ids=excluded)


__all__ = [
    "TARGET_CHAIN_TYPES",
    "add_step_evidence",
    "build_material",
    "load_material",
    "load_texts",
    "step_item",
]
