"""攻略の型のライブラリ Phase 2 — 攻略の読み取りの材料（§7.3・実 DB 不使用）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import material  # noqa: E402
from core.attack_patterns import prompt as prompt_mod  # noqa: E402
from tests.test_attack_patterns_resolve import strategy_cards  # noqa: E402

DOC = "11111111-1111-1111-1111-111111111111"
ENTRY = "33333333-3333-3333-3333-333333333333"


def claim(i: int, text: str, *, claim_type: str = "problem_statement", concepts=None) -> dict:
    return {"id": f"c{i}", "stable_key": f"k1:claim{i}", "claim_type": claim_type, "text": text,
            "concepts": concepts or []}


def step(i: int, operation: str = "truncate_series", *, inputs=("eq_1",), outputs=("eq_2",), key=None) -> dict:
    return {"id": f"s{i}", "stable_key": key or f"k1:step{i}", "agent_derivation_id": "d1",
            "agent_step_id": f"d1:s{i}", "step_index": i, "operation": operation,
            "input_equation_ids": list(inputs), "output_equation_ids": list(outputs),
            "agent_payload": {"reason": f"summary {i}"}}


def sample_material(**over) -> dict:
    args = dict(
        obstacle_rows=[claim(1, "Galaxy bias parameters are unknown.",
                             concepts=[{"name": "bias", "entry_id": ENTRY}, {"name": "x"}])],
        concession_rows=[claim(2, "We assumed the tree-level approximation.", claim_type="approximation")],
        step_rows=[step(1), step(2, inputs=(), outputs=("eq_3",))],
        strategy_cards=strategy_cards(),
    )
    args.update(over)
    return material.build_material(**args)


def test_handles_are_per_kind_and_prompt_items_hide_internal_ids():
    m = sample_material()
    items = m["items"]
    assert [i["handle"] for i in items["obstacle_claims"]] == ["P1"]
    assert [i["handle"] for i in items["concession_claims"]] == ["L1"]
    # 入力の式の無い手順は母集合に入れない（手法の型の読み取りと同じ母集合）。
    assert [i["handle"] for i in items["steps"]] == ["S1"]
    assert all(i["handle"].startswith("K") for i in items["strategies"]) and items["strategies"]
    dumped = json.dumps(items, ensure_ascii=False)
    assert "k1:" not in dumped and "claim_type" not in dumped and "problem_statement" not in dumped
    assert m["handles"]["P1"]["stable_key"] == "k1:claim1"
    assert m["handles"]["P1"]["about_entry_ids"] == [ENTRY]
    assert m["handles"]["S1"]["step_ref"] == "d1:s1"
    assert m["handles"]["K1"]["card_key"].startswith("strategy:")


def test_duplicate_stable_keys_collapse_and_empty_text_is_skipped():
    rows = [claim(1, "A"), {**claim(1, "A again")}, claim(3, "  ")]
    m = sample_material(obstacle_rows=rows)
    assert [i["text"] for i in m["items"]["obstacle_claims"]] == ["A"]


def test_limit_is_reported_with_coverage_not_silently_cut(monkeypatch):
    monkeypatch.setattr(material, "OBSTACLE_CLAIMS_MATERIAL_MAX", 2)
    m = sample_material(obstacle_rows=[claim(i, f"text {i}") for i in range(1, 6)])
    cov = m["coverage"]["obstacle_claims"]
    assert len(m["items"]["obstacle_claims"]) == 2
    assert cov["population"] == 5 and cov["processed"] == 2 and cov["truncated"]
    assert material.REASON_MATERIAL_LIMIT in cov["reasons"]


def test_control_sequences_are_removed():
    m = sample_material(obstacle_rows=[claim(1, "bad\x1b[0m text\x00 here")])
    assert m["items"]["obstacle_claims"][0]["text"] == "bad text here"


def test_no_text_means_not_readable():
    m = sample_material(obstacle_rows=[], concession_rows=[], step_rows=[])
    assert material.has_readable_material(m) is False
    assert material.has_readable_material(sample_material()) is True


def test_claim_types_used_only_for_narrowing():
    assert set(material.OBSTACLE_CLAIM_TYPES) == {"problem_statement", "method_motivation", "limitation", "uncertainty"}
    assert set(material.CONCESSION_CLAIM_TYPES) == {"approximation", "assumption", "limitation"}


def test_prompt_isolates_material_with_notice():
    from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE

    text = prompt_mod.build_reading_prompt(sample_material()["items"])
    assert UNTRUSTED_SOURCE_NOTICE in text
    head, _, region = text.partition(UNTRUSTED_SOURCE_NOTICE)
    assert "Galaxy bias" in region and "Galaxy bias" not in head
    assert "small_ratio" in head  # 閉じた語彙は指示側


def test_load_material_reads_live_rows_only():
    calls: list[str] = []

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def mappings(self):
            return self

        def fetchall(self):
            return self._rows

    class _Session:
        def execute(self, stmt, params=None):
            sql = str(stmt)
            calls.append(sql)
            if "theory_claims_live" in sql:
                types = params["types"]
                return _Result([claim(1, "x")] if "problem_statement" in types else [])
            if "knowledge_derivation_steps" in sql and "superseded_at IS NULL" in sql:
                return _Result([step(1)])
            return _Result([])

    import core.method_cards.named_links as nl
    import core.method_cards.readings as rd

    orig = (rd.load_step_readings, nl.load_step_links)
    rd.load_step_readings = lambda s, d: {}
    nl.load_step_links = lambda s, d: {}
    try:
        m = material.load_material(_Session(), DOC, strategy_cards=strategy_cards())
    finally:
        rd.load_step_readings, nl.load_step_links = orig
    assert m["items"]["obstacle_claims"] and m["items"]["steps"]
    assert not any("FROM theory_claims " in c or "FROM theory_claims\n" in c for c in calls)
