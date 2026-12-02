"""手法のカード — 「まだ分からない」の core のテスト（Phase 4・§9.1・MC-O2・実 DB 不使用）。

- 集約: カード × 版・k 未満は返さない・件数はレンジだけ・取り消し済みは数えない・語彙に無いキーは捨てる。
- payload はキー・版・段だけ（自由記述なし）。取り消しは本人の行だけの status 遷移。
- G層ルール ``method_card.unclear_pending``: 声の版より新しい凍結版が無いカードだけ・件数を文に書かない。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import privacy  # noqa: E402
from core.admin_assistant import next_steps  # noqa: E402
from core.method_cards import unclear  # noqa: E402

KIND_KEY = "kind:approximates.truncate_order"
FAMILY_KEY = "family:approximates"


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.queries: list[tuple[str, dict]] = []

    def execute(self, stmt, params=None):
        self.queries.append((str(stmt), params or {}))
        return _Result(self.rows)


class TestPayload:
    def test_payload_has_only_key_version_level(self):
        assert unclear.build_payload(KIND_KEY, 3, "kind") == {"card_key": KIND_KEY, "version_no": 3, "level": "kind"}


class TestAggregate:
    def test_rows_below_k_are_dropped_and_counts_become_ranges(self):
        session = _Session([
            {"card_key": KIND_KEY, "version_no": "2", "level": "kind", "learners": privacy.K_ANONYMITY},
            {"card_key": FAMILY_KEY, "version_no": "1", "level": "family", "learners": privacy.K_ANONYMITY - 1},
            {"card_key": "nonsense", "version_no": "1", "level": "", "learners": 50},
        ])
        rows = unclear.aggregate_unclear(session)
        assert rows == [{"card_key": KIND_KEY, "version_no": 2, "level": "kind",
                         "count_range": privacy.bucket_count_range(privacy.K_ANONYMITY)}]
        assert "learners" not in rows[0]

    def test_query_counts_open_traces_of_this_kind_by_distinct_user(self):
        session = _Session([])
        unclear.aggregate_unclear(session)
        sql = session.queries[0][0]
        assert "kind = 'card_unclear'" in sql
        assert "status = 'open'" in sql
        assert "COUNT(DISTINCT user_id)" in sql

    def test_withdraw_is_a_status_transition_on_own_rows(self):
        session = _Session([("x",)])
        assert unclear.withdraw(session, "33333333-3333-3333-3333-333333333333",
                                "44444444-4444-4444-4444-444444444444") is True
        sql = session.queries[0][0]
        assert "UPDATE interest_traces SET status = 'dismissed'" in sql
        assert "user_id = CAST(:uid AS uuid)" in sql
        assert "DELETE" not in sql

    def test_withdraw_with_bad_ids_issues_no_sql(self):
        session = _Session([])
        assert unclear.withdraw(session, "nope", "nope") is False
        assert session.queries == []


class TestInsightsAndPending:
    def test_insights_flags_newer_frozen_versions(self):
        rows = [{"card_key": KIND_KEY, "version_no": 1, "count_range": "3-5"}]
        cards = {KIND_KEY: {"name": "次数で打ち切る", "latest_version_no": 2}}
        dto = unclear.insights_dto(rows, cards)
        item = dto["items"][0]
        assert item["newer_version_frozen"] is True
        assert item["fact"] == unclear.FACT_INSIGHT_NEWER_FROZEN
        assert item["card_ref"]["card_key"] == KIND_KEY

    def test_empty_insights_say_so_without_numbers(self):
        dto = unclear.insights_dto([], {})
        assert dto == {"items": [], "facts": [unclear.FACT_INSIGHTS_EMPTY]}

    def test_pending_rows_skip_cards_refrozen_after_the_voice(self):
        rows = [
            {"card_key": KIND_KEY, "version_no": 1},
            {"card_key": KIND_KEY, "version_no": 2},
            {"card_key": FAMILY_KEY, "version_no": 1},
        ]
        latest = {KIND_KEY: 2, FAMILY_KEY: 3}
        assert unclear.pending_rows(rows, latest) == [{"card_key": KIND_KEY, "version_no": 2}]


class TestNextStepRule:
    def test_rule_is_recommended_guidance_reusing_the_library_capability(self):
        rule = next_steps.RULE_CATALOG[next_steps.RULE_METHOD_CARD_UNCLEAR_PENDING]
        assert rule["severity"] == next_steps.SEVERITY_RECOMMENDED
        assert rule["capability_id"] == "library.view_and_freeze"

    def test_evaluator_lights_only_unrefrozen_cards(self, monkeypatch):
        from core.method_cards import store

        monkeypatch.setattr(unclear, "aggregate_unclear", lambda s: [
            {"card_key": KIND_KEY, "version_no": 2, "level": "kind", "count_range": "3-5"},
            {"card_key": FAMILY_KEY, "version_no": 1, "level": "family", "count_range": "3-5"},
        ])
        monkeypatch.setattr(store, "load_cards", lambda s: {
            KIND_KEY: {"name": "次数で打ち切る", "latest_version_no": 2, "entry_id": "e1"},
            FAMILY_KEY: {"name": "近似", "latest_version_no": 4, "entry_id": "e2"},
        })
        out = next_steps._eval_method_card_unclear_pending(object(), "uid")
        assert len(out) == 1
        step, _ts = out[0]
        assert step.step_key == f"{next_steps.RULE_METHOD_CARD_UNCLEAR_PENDING}:{KIND_KEY}@2"
        assert "3-5" not in step.reason  # 件数を文に書かない
        assert "次数で打ち切る" in step.title

    def test_evaluator_is_empty_without_aggregates(self, monkeypatch):
        monkeypatch.setattr(unclear, "aggregate_unclear", lambda s: [])
        assert next_steps._eval_method_card_unclear_pending(object(), "uid") == []
