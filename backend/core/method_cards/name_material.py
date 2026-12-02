"""手法のカード — 名前のある手法の原案の材料（非 LLM・手順 1 つ・§22.4）。

設計: ``docs/features/method_cards_design.md`` §22.4。

- 手順 1 つ分の材料は型の読み取りと同じ組み立て（``kind_material.step_item`` / ``add_step_evidence`` /
  ``load_texts``）を使う（コピペしない）。
- 足すのは その手順の実効の族と型（確定した読み取り → 語 → 解析の族）と、**その族の名前のある手法の一覧**
  （キー・名前・別名・親の型の名前）。AI に既存の一覧を渡し、既存を選べる形にする（重複カードを作らない）。
- 対象 = live の手順のうち ``chain_type ∈ {equation_chain, mixed_chain}``・入力と出力の式を両方持つもの
  （理論モジュールの成員と同じ条件）。語だけで型が決まる手順も対象にする（型と名前は別の段）。
- 資料由来の文は untrusted。プロンプト側（``name_prompt``）が区画に隔離する。

``build_material`` は純関数。``load_material`` だけが DB を読む（SELECT のみ）。FastAPI / LLM を import しない。
"""

from __future__ import annotations

from typing import Any, Mapping

from core.method_cards import kind_material, readings, resolve, schema, store, vocab


def is_target(row: Mapping[str, Any] | None) -> bool:
    """原案の対象の手順か（成員と同じ条件）。"""
    if not isinstance(row, Mapping):
        return False
    if str(row.get("chain_type") or "").strip() not in kind_material.TARGET_CHAIN_TYPES:
        return False
    return bool(kind_material._ids(row.get("input_equation_ids"))) and bool(
        kind_material._ids(row.get("output_equation_ids"))
    )


def effective_family_and_kind(row: Mapping[str, Any], reading: Mapping[str, Any] | None) -> tuple[str, str]:
    """手順の実効の族と型（確定した読み取り → 語 → 解析の族）。型が無ければ ``""``。"""
    operation = str(row.get("operation") or "").strip()
    analysis = kind_material._analysis_family(operation)
    if isinstance(reading, Mapping) and str(reading.get("status") or "") == "confirmed":
        family = resolve.reading_family(reading)
        if family:
            return family, resolve.reading_kind_key(reading)
    ref = resolve.card_ref_for_operation(operation, analysis)
    if ref is not None and ref.get("level") == vocab.LEVEL_KIND:
        return analysis, str(ref["card_key"])[len(vocab.CARD_KEY_KIND_PREFIX):]
    return analysis, ""


def named_catalog(cards: Mapping[str, dict], family: str) -> list[dict]:
    """その族の名前のある手法の一覧（名前の順・``NAMED_CATALOG_MAX`` まで）。プロンプトに載せる形。"""
    out: list[dict] = []
    for key, row in cards.items():
        if not str(key).startswith(vocab.CARD_KEY_NAMED_PREFIX):
            continue
        method_card = row.get("method_card") or {}
        if str(method_card.get("family") or "") != family:
            continue
        parent = vocab.parse_card_key(method_card.get("parent"))
        kind_label = ""
        if parent is not None and parent[0] == vocab.LEVEL_KIND:
            kind = vocab.kind_row(parent[1])
            kind_label = kind[2] if kind else ""
        out.append({
            "key": str(key),
            "name": str(row.get("name") or ""),
            "aliases": [str(a) for a in (row.get("aliases") or [])][: schema.ALIASES_MAX_ITEMS],
            "kind": kind_label,
        })
    out.sort(key=lambda r: (r["name"], r["key"]))
    return out[: schema.NAMED_CATALOG_MAX]


def build_material(
    row: Mapping[str, Any],
    equations: Mapping[str, Mapping[str, Any]],
    evidence: Mapping[str, str],
    *,
    reading: Mapping[str, Any] | None,
    cards: Mapping[str, dict],
) -> dict:
    """原案の材料。

    戻り値: ``{"item": プロンプトに渡す手順の材料（内部 ID なし）, "texts": 逐語検査の材料,
    "family", "kind_key", "catalog": [{key, name, aliases, kind}], "step_id"}``。
    """
    from core.theory_modules.schema import icon_family_label

    group = kind_material.step_item(row, equations)
    kind_material.add_step_evidence(group, row, evidence)
    family, kind_key = effective_family_and_kind(row, reading)
    kind = vocab.kind_row(kind_key) if kind_key else None
    inputs = [x for x in group["inputs"] if x]
    outputs = [x for x in group["outputs"] if x]
    item = {
        "operation": group["operation"],
        "family": family,
        "family_label": icon_family_label(family),
        "kind": kind_key,
        "kind_label": kind[2] if kind else "",
        "summary_by_analysis": group["summary"],
        "assumptions": list(group["assumptions"]),
        "input_equations": inputs,
        "output_equations": outputs,
        "evidence": list(group["evidence"]),
    }
    texts = [group["summary"], *group["assumptions"], *inputs, *outputs, *group["evidence"]]
    return {
        "item": item,
        "texts": [t for t in texts if t],
        "family": family,
        "kind_key": kind_key,
        "catalog": named_catalog(cards, family),
        "step_id": str(row.get("id") or ""),
    }


def load_material(session: Any, document_id: str, step_row: Mapping[str, Any]) -> dict:
    """DB から材料を読む（SELECT のみ）。"""
    equations, evidence = kind_material.load_texts(session, document_id, [step_row])
    found = readings.load_step_readings(session, document_id)
    reading = None
    for key in readings.step_ref_keys(step_row.get("agent_derivation_id"), step_row.get("agent_step_id")):
        if key in found:
            reading = found[key]
            break
    cards = store.load_cards(session)
    material = build_material(step_row, equations, evidence, reading=reading, cards=cards)
    material["cards"] = cards  # 原案の保存で既存のカードを引くため（プロンプトには渡さない）
    return material


__all__ = ["build_material", "effective_family_and_kind", "is_target", "load_material", "named_catalog"]
