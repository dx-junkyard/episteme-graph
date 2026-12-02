"""手法のカード — 学習者側のガードレール（Phase 4・MC-O1 / MC-O2 / MC3 / MC7 / MC8 / MC9）。

- 学習者のルーターは ``LearnerDisplayRoute``・LLM を呼ばない・DELETE / PUT / PATCH を持たない。
- 学習者向けの解決は候補を使わない（``include_candidate=False`` の 1 箇所を通す）・凍結版の無い段は上へ落ちる。
- 痕跡 kind ``card_unclear`` は登録簿に宣言され、問いの軌跡・コース単位の dashboard・digest・worker・
  わたしの地図から構造的に外れる。教員向けは専用の k-匿名集約だけ。
- 降下路の出典リビールの ``method_card`` は参照だけ（説明文を載せない）で、解決器が付けたときだけ付く。
- SA層 kind ``method_card``: 開いているカードのキーと DTO が一致したときだけ一般の説明の欄を出す・
  casual では kinds から外れる・数を出さない。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import trace_registry  # noqa: E402
from core.assistant_context import registered_kinds  # noqa: E402
from core.assistant_context import resolve as resolve_screen_context  # noqa: E402
from core.assistant_context.schema import ScreenContext, selected_method_card_key  # noqa: E402
from core.descent import engine  # noqa: E402
from core.method_cards import resolve  # noqa: E402
from tests.guardrail_helpers import (  # noqa: E402
    assert_source_does_not_import,
    assert_source_forbids,
    extract_function_source,
)

ROUTE = BACKEND / "api" / "routes" / "method_cards_learning.py"
LEARNER = BACKEND / "core" / "method_cards" / "learner.py"
UNCLEAR = BACKEND / "core" / "method_cards" / "unclear.py"
SERVICES = BACKEND / "api" / "services.py"
KIND_KEY = "kind:approximates.truncate_order"
FAMILY_KEY = "family:approximates"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestRouter:
    def test_learner_display_route_and_no_llm(self):
        src = _src(ROUTE)
        assert "route_class=LearnerDisplayRoute" in src
        assert_source_does_not_import(src, ["core.llm", "core.llm_worker", "openai"], context=ROUTE.name)
        assert_source_forbids(src, ["@learning_router.put", "@learning_router.delete",
                                    "@learning_router.patch", "DELETE FROM"], context=ROUTE.name)

    def test_unclear_is_written_through_the_single_trace_entry(self):
        src = _src(ROUTE)
        assert "record_interest_trace(" in src
        assert "INSERT INTO" not in src

    def test_core_modules_do_not_import_fastapi_or_llm(self):
        for path in (LEARNER, UNCLEAR):
            assert_source_does_not_import(_src(path), ["fastapi", "starlette", "core.llm", "openai"], context=path.name)
            assert_source_forbids(_src(path), ["DELETE FROM", "INSERT INTO"], context=path.name)

    def test_unclear_aggregate_uses_the_privacy_gate(self):
        body = extract_function_source(_src(UNCLEAR), "aggregate_unclear")
        assert "privacy.meets_k_anonymity" in body and "privacy.bucket_count_range" in body
        assert "COUNT(DISTINCT user_id)" in body


class TestLearnerResolution:
    def test_learner_resolver_never_includes_candidates(self):
        body = extract_function_source(_src(BACKEND / "core" / "method_cards" / "resolve.py"),
                                       "learner_card_ref_for_step")
        assert "include_candidate=False" in body
        assert "include_candidate=True" not in body

    def test_candidate_reading_is_ignored_and_unfrozen_levels_fall_back(self):
        candidate = {"status": "candidate", "family": "approximates", "kind_key": "approximates.truncate_order"}
        confirmed = {**candidate, "status": "confirmed"}
        both = {FAMILY_KEY, KIND_KEY}
        assert resolve.learner_card_ref_for_step("approximate", "approximates", candidate, frozen=both)["card_key"] == FAMILY_KEY
        assert resolve.learner_card_ref_for_step("approximate", "approximates", confirmed, frozen=both)["card_key"] == KIND_KEY
        assert resolve.learner_card_ref_for_step("approximate", "approximates", confirmed, frozen={FAMILY_KEY})["card_key"] == FAMILY_KEY
        assert resolve.learner_card_ref_for_step("approximate", "approximates", confirmed, frozen=set()) is None

    def test_learner_ref_carries_no_reading_state(self):
        confirmed = {"status": "confirmed", "family": "approximates", "kind_key": "approximates.truncate_order"}
        ref = resolve.learner_card_ref_for_step("approximate", "approximates", confirmed, frozen={KIND_KEY})
        assert set(ref) == {"card_key", "level", "name", "mark"}


class TestTraceRegistry:
    def test_card_unclear_is_declared_with_a_teacher_aggregation(self):
        spec = trace_registry.TRACE_KINDS["card_unclear"]
        assert spec.learner_trajectory is False
        assert spec.teacher_dashboard is False
        assert spec.personal_map is False
        assert spec.teacher_aggregations
        assert spec.statuses == frozenset({"open", "dismissed"})

    def test_excluded_from_trajectory_and_dashboard(self):
        src = _src(SERVICES)
        for name in ("get_interest_traces", "aggregate_interest_dashboard"):
            assert "'card_unclear'" in extract_function_source(src, name), name

    def test_digests_workers_and_personal_map_do_not_read_it(self):
        src = _src(SERVICES)
        for name in ("get_tension_digest", "get_anchor_digest"):
            assert "card_unclear" not in extract_function_source(src, name)
        for rel in ("core/tension/worker.py", "core/structure_anchor/worker.py",
                    "core/personal_graph/queries.py", "core/personal_graph/derive.py"):
            assert "card_unclear" not in _src(BACKEND / rel), rel


class TestDescent:
    def test_reveal_items_carry_only_a_ref_from_the_resolver(self):
        chains = [{"derivation_id": "d1", "steps": [
            {"step_id": "s1", "operation": "approximate", "input_equation_ids": ["e1"],
             "output_equation_ids": ["e2"], "reason": "r"},
            {"step_id": "s2", "operation": "transform", "input_equation_ids": ["e1"],
             "output_equation_ids": [], "reason": "r2"},
        ]}]

        def _resolver(derivation_id, step_id, operation):
            if step_id == "s1":
                return {"card_key": KIND_KEY, "level": "kind", "name": "次数で打ち切る", "mark": "n次",
                        "one_line": "説明文は載せない"}
            return None

        reveal = engine._reveal_rung(chains, ["e1"], {}, _resolver)
        first, second = reveal["items"]
        assert first["method_card"] == {"card_key": KIND_KEY, "level": "kind", "name": "次数で打ち切る", "mark": "n次"}
        assert "method_card" not in second

    def test_reveal_without_a_resolver_is_unchanged(self):
        chains = [{"derivation_id": "d1", "steps": [{"step_id": "s1", "operation": "approximate",
                                                      "input_equation_ids": ["e1"], "output_equation_ids": []}]}]
        reveal = engine._reveal_rung(chains, ["e1"], {})
        assert "method_card" not in reveal["items"][0]

    def test_reveal_survives_a_failing_resolver(self):
        chains = [{"derivation_id": "d1", "steps": [{"step_id": "s1", "operation": "approximate",
                                                      "input_equation_ids": ["e1"], "output_equation_ids": []}]}]

        def _boom(*_a):
            raise RuntimeError("x")

        reveal = engine._reveal_rung(chains, ["e1"], {}, _boom)
        assert "method_card" not in reveal["items"][0]


def _card_dto(key=KIND_KEY, available=True):
    return {"available": available, "card_key": key, "name": "次数で打ち切る", "path_label": "変える › 近似",
            "status_label": "教員が確認", "one_line": "一言", "contrast_line": "特徴", "keeps": "残る",
            "loses": "失う", "use_when": "場面", "breaks_when": "条件", "version_no": 3}


class TestScreenContext:
    def test_method_card_kind_is_registered_for_both_screens(self):
        assert "method_card" in registered_kinds("learning")
        assert "method_card" in registered_kinds("graph_review")

    def test_key_shape_is_validated(self):
        assert selected_method_card_key({"method_card_key": KIND_KEY}) == KIND_KEY
        assert selected_method_card_key({"method_card_key": "named:abc-def"}) == "named:abc-def"
        assert selected_method_card_key({"method_card_key": "drop table"}) == ""
        assert selected_method_card_key({}) == ""

    def test_facts_only_when_the_open_card_matches(self):
        ctx = ScreenContext(screen="learning", selection={"method_card_key": KIND_KEY})
        facts = resolve_screen_context(ctx, {"method_card": _card_dto()}, kinds=("method_card",))
        assert facts and "次数で打ち切る" in facts[0]
        assert any("一言" in f for f in facts)
        assert not any("3" in f for f in facts)  # 版の番号などの数を出さない
        other = ScreenContext(screen="learning", selection={"method_card_key": FAMILY_KEY})
        assert resolve_screen_context(other, {"method_card": _card_dto()}, kinds=("method_card",)) == []
        assert resolve_screen_context(ctx, {"method_card": _card_dto(available=False)}, kinds=("method_card",)) == []
        assert resolve_screen_context(ctx, {}, kinds=("method_card",)) == []

    def test_graph_review_resolves_the_same_facts(self):
        ctx = ScreenContext(screen="graph_review", selection={"method_card_key": KIND_KEY})
        facts = resolve_screen_context(ctx, {"method_card": _card_dto()}, kinds=("method_card",))
        assert facts and "次数で打ち切る" in facts[0]

    def test_casual_and_elicit_turns_exclude_the_card(self):
        src = _src(BACKEND / "api" / "routes" / "learning.py")
        # casual は ("element",)、elicit は ("view",) で解決する（method_card は入らない）。
        assert '("view",) if _cycle_mode == "elicit"' in src
        assert 'else ("element",) if _is_casual' in src
        body = extract_function_source(src, "_learning_screen_sources")
        assert '"method_card" in wanted' in body

    def test_learner_screen_source_uses_frozen_cards_only(self):
        body = extract_function_source(_src(BACKEND / "api" / "routes" / "learning.py"), "_screen_method_card")
        assert "load_frozen_cards" in body and "load_cards(" not in body.replace("load_frozen_cards(", "")


class TestDescentStepAddress:
    """申し送り a: 降下路の参照に「この論文での使われ方」の番地を足す（表示投影で残る）。"""

    def _chains(self):
        return [{"derivation_id": "deriv_eq_chain_1", "steps": [
            {"step_id": "step_3", "operation": "approximate", "input_equation_ids": ["e1"],
             "output_equation_ids": [], "reason": "r"},
        ]}]

    def _resolver(self, *_a):
        return {"card_key": KIND_KEY, "level": "kind", "name": "次数で打ち切る", "mark": "n次"}

    def test_reveal_adds_document_and_step_ref_when_document_given(self):
        doc = "0b4c2c1e-1111-2222-3333-444455556666"
        reveal = engine._reveal_rung(self._chains(), ["e1"], {}, self._resolver, document_id=doc)
        card = reveal["items"][0]["method_card"]
        assert card["document_id"] == doc
        assert card["step_ref"] == "deriv_eq_chain_1:step_3"
        assert "one_line" not in card

    def test_reveal_without_document_has_no_address(self):
        card = engine._reveal_rung(self._chains(), ["e1"], {}, self._resolver)["items"][0]["method_card"]
        assert "step_ref" not in card and "document_id" not in card

    def test_learner_projection_keeps_step_ref(self):
        from core.display_projection import project_for_learner

        doc = "0b4c2c1e-1111-2222-3333-444455556666"
        reveal = engine._reveal_rung(self._chains(), ["e1"], {}, self._resolver, document_id=doc)
        projected = project_for_learner({"rungs": [reveal]})
        card = projected["rungs"][0]["items"][0]["method_card"]
        assert card["step_ref"] == "deriv_eq_chain_1:step_3"
        assert card["document_id"] == doc
