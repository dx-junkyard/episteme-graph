"""IK-1180: 配線の改訂で add する部品の slot 名は LLM の案を使わず常にシステムが振る。

以前は LLM の slot が空・既存と衝突・形が不正なときだけ ``_new_slot`` で振り直し、それ以外は
LLM の案（``my_lockin`` など）をそのまま配線の名前にしていた。slot は配線の辺・set_param・
保存された配線の参照に使われる変わってはならない名前なので、LLM には作らせない
（利用者の規則 2026-11-07）。LLM はフェイク。
"""

from __future__ import annotations

from core.simulation_bridge import revision

from tests.test_simulation_bridge_revision import _Fake, _catalog, _comparison, _wiring


def _propose(changes):
    fake = _Fake({"changes": changes})
    return fake, revision.propose_revision(_wiring(), _comparison(), _catalog(), structured_fn=fake)


def test_llm_slot_name_for_add_is_ignored_and_system_assigns_it():
    _fake, p = _propose([
        {"op": "add", "slot": "my_smoother", "entry_id": "avg", "reason": "平均化でばらつきを抑える"},
    ])
    [added] = p.changes
    assert added.slot == "signal_processing_1"
    assert [part["slot"] for part in p.parts] == ["amp", "noise", "signal_processing_1"]
    assert {"from_slot": "noise", "to_slot": "signal_processing_1"} in p.edges
    assert not any(part["slot"] == "my_smoother" for part in p.parts)


def test_two_adds_get_distinct_system_slots():
    _fake, p = _propose([
        {"op": "add", "slot": "x", "entry_id": "avg", "reason": "1"},
        {"op": "add", "slot": "x", "entry_id": "avg", "reason": "2"},
    ])
    assert [c.slot for c in p.changes] == ["signal_processing_1", "signal_processing_2"]


def test_prompt_tells_the_llm_not_to_name_new_slots():
    fake, _p = _propose([])
    content = fake.calls[0]["messages"][-1]["content"]
    assert "add では slot を書かないでください" in content
