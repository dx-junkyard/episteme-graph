"""攻略の型のライブラリ — 攻略の読み取りの材料（非 LLM・§7.3）。

設計: ``docs/features/attack_pattern_library_design.md`` §7.3。

採用 run の成果（live 行）だけを読む。持ち手は種別ごとの連番:

- ``P…`` 妨げの候補の主張: ``claim_type`` ∈ {problem_statement, method_motivation, limitation, uncertainty}
- ``L…`` 手放した候補の主張: ``claim_type`` ∈ {approximation, assumption, limitation}
- ``S…`` 式の手順: 入力と出力の式を両方持つ live の手順（手法の型の読み取りと同じ母集合）。操作の語・
  読み取った型（確定・候補の別つき）・結ばれた名前のある手法を添える。同じ stable_key の手順は 1 つにまとめる。
- ``K…`` 攻略の型の一覧: 取り込み済みで見送られていないカード（キー・名前・妨げ・手放すもの・``move_line``）

主張の型は材料の絞り込みにだけ使い、**妨げの型の判定には使わない**（AI にも渡さない — IK-1300）。
主張・手順の文は untrusted。ここでは制御文字を落として長さを切るだけで、区画への隔離はプロンプト側（``prompt``）。
上限は先頭切り捨てにせず、取りこぼしを ``coverage_report`` の形で返す（種別ごと）。
§18.4 の「背景・先行研究の型の主張を妨げの候補に足すか」は実測前なので足さない（設計書どおり）。

``load_material`` だけが DB を読む（SELECT のみ）。``build_material`` は純関数。FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

logger = logging.getLogger(__name__)

OBSTACLE_CLAIM_TYPES: tuple[str, ...] = ("problem_statement", "method_motivation", "limitation", "uncertainty")
CONCESSION_CLAIM_TYPES: tuple[str, ...] = ("approximation", "assumption", "limitation")

#: 種別ごとの上限（材料表に載せる数）。超えた分は coverage で報告する。
OBSTACLE_CLAIMS_MATERIAL_MAX = 60
CONCESSION_CLAIMS_MATERIAL_MAX = 60
STEPS_MATERIAL_MAX = 80
CLAIM_TEXT_CHARS = 400
STEP_SUMMARY_CHARS = 200

HANDLE_OBSTACLE = "P"
HANDLE_CONCESSION = "L"
HANDLE_STEP = "S"
HANDLE_STRATEGY = "K"

REASON_MATERIAL_LIMIT = "material_limit"

_CLAIMS_SQL = """
    SELECT id::text AS id, stable_key, claim_type, text, concepts, created_at
      FROM theory_claims_live
     WHERE document_id = CAST(:document_id AS uuid)
       AND claim_type = ANY(:types)
       AND stable_key IS NOT NULL
     ORDER BY created_at, id
"""

_STEPS_SQL = """
    SELECT id::text AS id, stable_key, agent_derivation_id, agent_step_id, step_index, operation,
           input_equation_ids, output_equation_ids, agent_payload
      FROM knowledge_derivation_steps
     WHERE document_id = CAST(:document_id AS uuid)
       AND superseded_at IS NULL
       AND stable_key IS NOT NULL
     ORDER BY agent_derivation_id, step_index, agent_step_id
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


def clean(text: Any, limit: int) -> str:
    from core.text_hygiene import strip_control_sequences

    return " ".join(strip_control_sequences(str(text or "")).split())[:limit]


def concept_entry_ids(concepts: Any) -> list[str]:
    """主張の ``concepts`` 要素に付いた概念の接地（``entry_id``）。出てきた順・重複なし。"""
    out: list[str] = []
    for item in _as_list(concepts):
        if isinstance(item, Mapping):
            entry_id = str(item.get("entry_id") or "").strip()
            if entry_id and entry_id not in out:
                out.append(entry_id)
    return out


def step_ref_of(row: Mapping[str, Any]) -> str:
    from core.knowledge_objects.stable_key import derivation_step_agent_id

    did = str(row.get("agent_derivation_id") or "").strip()
    sid = str(row.get("agent_step_id") or "").strip()
    if did and sid and not sid.startswith(f"{did}:"):
        return derivation_step_agent_id(did, sid)
    return sid


def is_target_step(row: Mapping[str, Any]) -> bool:
    return bool(_as_list(row.get("input_equation_ids"))) and bool(_as_list(row.get("output_equation_ids")))


def _coverage(population: int, processed: int, unit: str) -> dict:
    from episteme_graph.agents.coverage_report import build_coverage_report

    reasons = [REASON_MATERIAL_LIMIT] if processed < population else []
    return build_coverage_report(population=population, processed=processed, reasons=reasons, unit=unit)


def _claim_items(rows: list[Mapping[str, Any]], prefix: str, limit: int) -> tuple[list[dict], dict, dict]:
    items: list[dict] = []
    handles: dict[str, dict] = {}
    seen: set[str] = set()
    unique: list[Mapping[str, Any]] = []
    for row in rows:
        key = str(row.get("stable_key") or "").strip()
        text = clean(row.get("text"), CLAIM_TEXT_CHARS)
        if not key or not text or key in seen:
            continue
        seen.add(key)
        unique.append(row)
    for index, row in enumerate(unique[:limit], start=1):
        handle = f"{prefix}{index}"
        text = clean(row.get("text"), CLAIM_TEXT_CHARS)
        items.append({"handle": handle, "text": text})
        handles[handle] = {
            "kind": "claim",
            "stable_key": str(row.get("stable_key")),
            "claim_id": str(row.get("id") or ""),
            "text": text,
            "about_entry_ids": concept_entry_ids(row.get("concepts")),
        }
    return items, handles, _coverage(len(unique), min(len(unique), limit), "claim")


def build_material(
    *,
    obstacle_rows: Iterable[Mapping[str, Any]],
    concession_rows: Iterable[Mapping[str, Any]],
    step_rows: Iterable[Mapping[str, Any]],
    strategy_cards: Mapping[str, Mapping[str, Any]],
    step_readings: Mapping[str, Mapping[str, Any]] | None = None,
    step_links: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict:
    """読み取りの材料表。

    戻り値: ``{"items": {obstacle_claims, concession_claims, steps, strategies}, "handles": {handle: {...}},
    "coverage": {obstacle_claims, concession_claims, steps}}``。``items`` はプロンプトに渡す形（内部 ID・
    stable_key・主張の型を含めない）。``handles`` はサーバ側の照合用。
    """
    from core.attack_patterns import resolve
    from core.element_vocab import operation_label
    from core.method_cards import resolve as mc_resolve
    from core.theory_modules.builder import analysis_family_for_operation

    obstacle_items, obstacle_handles, obstacle_cov = _claim_items(
        list(obstacle_rows or []), HANDLE_OBSTACLE, OBSTACLE_CLAIMS_MATERIAL_MAX,
    )
    concession_items, concession_handles, concession_cov = _claim_items(
        list(concession_rows or []), HANDLE_CONCESSION, CONCESSION_CLAIMS_MATERIAL_MAX,
    )

    readings = step_readings or {}
    links = step_links or {}
    unique_steps: list[Mapping[str, Any]] = []
    seen_steps: set[str] = set()
    for row in step_rows or []:
        key = str(row.get("stable_key") or "").strip()
        if not key or key in seen_steps or not is_target_step(row):
            continue
        seen_steps.add(key)
        unique_steps.append(row)
    step_items: list[dict] = []
    step_handles: dict[str, dict] = {}
    for index, row in enumerate(unique_steps[:STEPS_MATERIAL_MAX], start=1):
        handle = f"{HANDLE_STEP}{index}"
        operation = str(row.get("operation") or "").strip()
        ref_key = step_ref_of(row)
        ref = mc_resolve.card_ref_for_step(
            operation, analysis_family_for_operation(operation), readings.get(ref_key), links.get(ref_key),
            include_candidate=True,
        ) or {}
        method_state = "confirmed" if (ref.get("link") == "confirmed" or ref.get("reading") == "confirmed") else (
            "candidate" if (ref.get("link") == "candidate" or ref.get("reading") == "candidate") else "")
        item = {
            "handle": handle,
            "operation": operation,
            "operation_label": operation_label(operation),
            "method": str(ref.get("name") or ""),
            "method_reading": method_state,  # confirmed / candidate / ""（語・族からの既定）
            "summary_by_analysis": clean(_as_dict(row.get("agent_payload")).get("reason"), STEP_SUMMARY_CHARS),
        }
        step_items.append(item)
        step_handles[handle] = {
            "kind": "step",
            "stable_key": str(row.get("stable_key")),
            "step_id": str(row.get("id") or ""),
            "step_ref": ref_key,
            "operation": operation,
        }

    strategy_items: list[dict] = []
    strategy_handles: dict[str, dict] = {}
    for index, card_key in enumerate(resolve.iter_strategy_keys(strategy_cards), start=1):
        row = strategy_cards[card_key]
        ref = resolve.strategy_ref(row)
        if ref is None:
            continue
        handle = f"{HANDLE_STRATEGY}{index}"
        card = row.get("attack_card") if isinstance(row.get("attack_card"), Mapping) else {}
        strategy_items.append({
            "handle": handle,
            "name": ref["name"],
            "obstacles": [o["key"] for o in ref["obstacles"]],
            "concession": ref["concession"],
            "move_line": str((card or {}).get("move_line") or ""),
        })
        strategy_handles[handle] = {
            "kind": "strategy",
            "card_key": card_key,
            "entry_id": str(row.get("entry_id") or ""),
        }

    handles: dict[str, dict] = {}
    for part in (obstacle_handles, concession_handles, step_handles, strategy_handles):
        handles.update(part)
    return {
        "items": {
            "obstacle_claims": obstacle_items,
            "concession_claims": concession_items,
            "steps": step_items,
            "strategies": strategy_items,
        },
        "handles": handles,
        "coverage": {
            "obstacle_claims": obstacle_cov,
            "concession_claims": concession_cov,
            "steps": _coverage(len(unique_steps), min(len(unique_steps), STEPS_MATERIAL_MAX), "derivation_step"),
        },
    }


def has_readable_material(material: Mapping[str, Any]) -> bool:
    """AI を呼ぶ意味があるか（主張か手順が 1 つ以上あり、攻略の型の一覧があるか）。"""
    items = material.get("items") or {}
    has_text = bool(items.get("obstacle_claims") or items.get("concession_claims") or items.get("steps"))
    return has_text


def load_claim_rows(session: Any, document_id: str, types: Iterable[str]) -> list[dict]:
    rows = session.execute(
        sa_text(_CLAIMS_SQL), {"document_id": document_id, "types": list(types)}
    ).mappings().fetchall()
    return [dict(r) for r in rows]


def load_step_rows(session: Any, document_id: str) -> list[dict]:
    rows = session.execute(sa_text(_STEPS_SQL), {"document_id": document_id}).mappings().fetchall()
    return [dict(r) for r in rows]


def load_material(session: Any, document_id: str, *, strategy_cards: Mapping[str, Any] | None = None) -> dict:
    """DB から材料を読む（SELECT のみ）。"""
    from core.attack_patterns import store
    from core.method_cards import named_links, readings

    cards = strategy_cards if strategy_cards is not None else store.load_cards(session)
    return build_material(
        obstacle_rows=load_claim_rows(session, document_id, OBSTACLE_CLAIM_TYPES),
        concession_rows=load_claim_rows(session, document_id, CONCESSION_CLAIM_TYPES),
        step_rows=load_step_rows(session, document_id),
        strategy_cards=cards,
        step_readings=readings.load_step_readings(session, document_id),
        step_links=named_links.load_step_links(session, document_id),
    )


__all__ = [
    "CONCESSION_CLAIM_TYPES",
    "HANDLE_CONCESSION",
    "HANDLE_OBSTACLE",
    "HANDLE_STEP",
    "HANDLE_STRATEGY",
    "OBSTACLE_CLAIM_TYPES",
    "build_material",
    "clean",
    "concept_entry_ids",
    "has_readable_material",
    "is_target_step",
    "load_claim_rows",
    "load_material",
    "load_step_rows",
    "step_ref_of",
]
