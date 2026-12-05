"""手法のカード Phase 3 — 結び付けの読み出しと、同一性リンクの読み手の derivation_step 対応（§22.2）。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.deliberation import identity_links  # noqa: E402
from core.method_cards import named_links  # noqa: E402


def _raw(link_id, status, *, step="s1", deriv="d1", key="mc|named|taylor-expansion", **over):
    row = {
        "link_id": link_id, "link_status": status, "mapping_justification": "llm_candidate",
        "evidence": [{"quote": "We expand to first order."}], "step_id": "uuid-" + step,
        "agent_derivation_id": deriv, "agent_step_id": f"{deriv}:{step}",
        "entry_id": "e1", "candidate_key": key, "name": "テイラー展開",
        "body": {"method_card": {"family": "approximates", "parent": "kind:approximates.truncate_order",
                                 "intent": {"must": ["x"]}}},
        "entry_review_status": "candidate",
    }
    row.update(over)
    return row


def test_collect_step_links_prefers_confirmed():
    links = named_links.collect_step_links([_raw("a", "candidate"), _raw("b", "confirmed")])
    assert links["d1:s1"]["id"] == "b" and links["d1:s1"]["status"] == "confirmed"
    assert links["d1:s1"]["card_key"] == "named:taylor-expansion"
    assert links["d1:s1"]["quote"] == "We expand to first order."
    assert "intent" not in links["d1:s1"]


def test_collect_step_links_ignores_non_named_entries():
    assert named_links.collect_step_links([_raw("a", "confirmed", key="mc|kind|approximates.take_limit")]) == {}
    assert named_links.collect_step_links([_raw("a", "confirmed", key="cand|eq|x")]) == {}


def test_load_step_links_reads_live_steps_only():
    captured = {}

    class _Result:
        def mappings(self):
            return self

        def fetchall(self):
            return [_raw("a", "confirmed")]

    class _Session:
        def execute(self, stmt, params):
            captured["sql"] = str(stmt)
            captured["params"] = params
            return _Result()

    out = named_links.load_step_links(_Session(), "00000000-0000-0000-0000-000000000007")
    assert "d1:s1" in out
    sql = captured["sql"]
    assert "s.superseded_at IS NULL" in sql
    assert "l.status IN ('candidate', 'confirmed')" in sql
    assert "e.review_status <> 'dismissed'" in sql and "e.status = 'active'" in sql
    assert captured["params"]["named_prefix"] == "mc|named|%"
    assert named_links.load_step_links(_Session(), "not-a-uuid") == {}


def test_identity_link_readers_know_derivation_step():
    assert identity_links.INSTANCE_TYPE_DISPLAY["derivation_step"] == "式の手順"
    assert "derivation_step" in identity_links.STRANDED_ELEMENT_TYPES
    assert identity_links.instance_is_live("derivation_step", "s1", set(), set(), {"s1"}) is True
    assert identity_links.instance_is_live("derivation_step", "s2", set(), set(), {"s1"}) is False
    assert identity_links.instance_is_live("derivation_step", "s1", set(), set()) is False
    # 既存の呼び出し（4 引数）はそのまま動く。
    assert identity_links.instance_is_live("theory_module", "m", set(), {"m"}) is True
    assert identity_links.instance_is_live("equation", "e", set()) is True


def test_describe_instance_marks_replaced_steps_as_stranded(monkeypatch):
    class _Result:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class _Session:
        def execute(self, stmt, params):
            sql = str(stmt)
            if "FROM documents" in sql:
                return _Result(None)
            if "knowledge_derivation_steps" in sql:
                return _Result(None)  # live でない
            return _Result(None)

        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(identity_links, "get_session", lambda: _Session())
    out = identity_links.describe_instance(
        {"instance_element_type": "derivation_step", "instance_element_id": "x", "instance_document_id": ""}
    )
    assert out["instance_type_label"] == "式の手順"
    assert out["instance_stranded_note"]
    assert identity_links.link_undecidable_note(out) == identity_links.LINK_UNDECIDABLE_STRANDED_NOTE


def test_describe_instance_labels_live_steps(monkeypatch):
    class _Result:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class _Session:
        def execute(self, stmt, params):
            sql = str(stmt)
            if "FROM knowledge_derivation_steps" in sql:
                return _Result(("approximate", ["eq_7"]))
            if "FROM knowledge_equations_live" in sql:
                return _Result(({"label": "(7)"}, "(7)"))
            return _Result(None)

        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(identity_links, "get_session", lambda: _Session())
    out = identity_links.describe_instance(
        {"instance_element_type": "derivation_step", "instance_element_id": "x",
         "instance_document_id": "00000000-0000-0000-0000-000000000007"}
    )
    assert "instance_stranded_note" not in out
    assert out["instance_label"]  # 操作の日本語名（+ 式の印字番号）


def test_learner_journey_excludes_derivation_step_links(monkeypatch):
    from core.personal_graph import queries

    assert {"theory_module", "derivation_step"} <= queries.LEARNER_EXCLUDED_IDENTITY_ELEMENT_TYPES
    rows = [
        {"status": "confirmed", "instance_element_type": "derivation_step", "instance_document_id": "d"},
        {"status": "confirmed", "instance_element_type": "theory_component", "instance_document_id": "d"},
    ]
    monkeypatch.setattr(identity_links, "list_for_shared_part", lambda _id: rows)
    monkeypatch.setattr(identity_links, "confirmed_links_for_document", lambda _id: rows)
    assert [r["instance_element_type"] for r in queries.fetch_confirmed_links_for_shared_part("p")] == [
        "theory_component"
    ]
    assert [r["instance_element_type"] for r in queries.fetch_confirmed_identity_links("d")] == ["theory_component"]


def test_locations_resolve_derivation_steps_from_live_rows():
    src = (BACKEND / "core" / "library" / "locations.py").read_text(encoding="utf-8")
    block = src[src.index('("derivation_step"'):]
    block = block[: block.index("),")]
    assert "knowledge_derivation_steps" in block and "superseded_at IS NULL" in block


def test_library_route_filters_replaced_steps():
    src = (BACKEND / "api" / "routes" / "library.py").read_text(encoding="utf-8")
    assert src.count("_live_step_ids(") >= 3  # 定義 + 呼び出し 2
    assert "superseded_at IS NULL" in src[src.index("def _live_step_ids"):src.index("def _link_resolves_to_live_component")]
