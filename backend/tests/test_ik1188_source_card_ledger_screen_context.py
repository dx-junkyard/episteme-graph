"""IK-1188: 出典カードに描いた台帳の一行が、次の問いの学習チャットの画面文脈（kind verification）に届く。

- app.js: 記帳のある一行を描いた対象の参照（種別・ID だけ・上限 3）を ``visible_entities`` に ``where: "source_card_ledger"`` で載せる。
- サーバ: 選択した要素の台帳が無いとき、その参照を grounding の論文の中で台帳の学習者向けの投影から引き（記帳のある行だけ）、
  ``resolve_verification`` が対象ごとに 1 文・上限 ``MAX_LEARNING_VERIFICATION_FACTS`` で渡す。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.assistant_context import SCREEN_LEARNING, ScreenContext  # noqa: E402
from core.assistant_context import schema as ac_schema  # noqa: E402
from core.assistant_context.resolvers import learning as lr  # noqa: E402

_APP_JS = (ROOT / "frontend" / "public" / "js" / "app.js").read_text(encoding="utf-8")
CLAIM = "9c458bf5-16c5-4ee2-9940-3979703aa504"
DOC = "ce667c63-6a22-4292-8c21-c85c5930496e"
FACT = ("この内容には検証シミュレーションの記録があります（配線なし（模擬観測は理論の出力そのもの）の実行 1 回で、M_max の出力 2.07138 M☉ を論文の記載値 "
        "2.062 M☉ と比べ、相対差 0.45%）。シミュレーションの一致は検証ではなく、分析の妥当性の候補にとどまります。")
EVIDENCE = "根拠の線が記録されています（種類: 外部検証）。"


def _ctx(entities=None, selection=None) -> ScreenContext:
    return ScreenContext(screen=SCREEN_LEARNING,
                         selection=selection or {"course_id": "c1", "kind": "topic", "topic_id": "t11", "document_id": DOC},
                         view={"mode": "chat"}, visible_entities=entities or [])


def _line(**over) -> dict:
    d = {"exists": True, "recorded": True, "target_type": "claim", "target_id": CLAIM, "target_label": "the inferred maximum mass",
         "fact_line": FACT, "evidence_lines_fact": EVIDENCE}
    d.update(over)
    return d


class TestResolver:
    def test_source_card_line_reaches_verification_kind(self):
        facts = lr.resolve_verification(_ctx(), {"source_card_ledgers": [_line()]})
        assert facts == [lr.SOURCE_CARD_LEDGER_FACT.format(kind="主張", label="the inferred maximum mass",
                                                           line=f"{FACT} {EVIDENCE}")]

    def test_selected_ledger_wins(self):
        facts = lr.resolve_verification(_ctx(), {"ledger": {"fact_line": "この内容の検証の記録はまだありません。"},
                                                 "source_card_ledgers": [_line()]})
        assert facts == ["この内容の検証の記録はまだありません。"]

    def test_cap_and_unsafe_dropped(self):
        lines = [_line(target_id=str(i), target_label=f"claim {i}") for i in range(5)]
        lines.insert(0, _line(fact_line="内部 ID 9c458bf5-16c5-4ee2-9940-3979703aa504 を含む"))
        facts = lr.resolve_verification(_ctx(), {"source_card_ledgers": lines})
        assert len(facts) == ac_schema.MAX_LEARNING_VERIFICATION_FACTS
        assert all(CLAIM not in f for f in facts)

    def test_unnamed_and_equation(self):
        facts = lr.resolve_verification(_ctx(), {"source_card_ledgers": [_line(target_type="equation", target_label="")]})
        assert facts == [lr.SOURCE_CARD_LEDGER_FACT_UNNAMED.format(kind="数式", line=f"{FACT} {EVIDENCE}")]

    def test_unrecorded_line_not_passed(self):
        """追補: 行があっても記録の無い一行（「まだありません」）は渡さない。recorded が無い行も渡さない。"""
        lines = [_line(recorded=False, fact_line="この内容の検証の記録はまだありません。"),
                 {k: v for k, v in _line().items() if k != "recorded"}]
        assert lr.resolve_verification(_ctx(), {"source_card_ledgers": lines}) == []

    def test_nothing_without_sources(self):
        assert lr.resolve_verification(_ctx(), {}) == []


class _Session:
    def close(self):
        pass

    def rollback(self):
        pass


class TestRouteSources:
    def _run(self, monkeypatch, entities, grounding=frozenset({DOC})):
        import routes.learning as learning

        calls = []

        def fake(session, target_type, target_id, *, document_id, allowed_document_ids):
            calls.append((target_type, target_id, document_id, set(allowed_document_ids)))
            return _line(target_type=target_type, target_id=target_id)

        monkeypatch.setattr(learning, "learner_recorded_ledger_line_in_documents", fake)
        monkeypatch.setattr(learning, "_pg_session", lambda: _Session())
        lines = learning._screen_source_card_ledgers(_ctx(entities), grounding_document_ids=set(grounding))
        return lines, calls

    def test_only_source_card_refs_capped(self, monkeypatch):
        ents = [{"type": "claim", "id": CLAIM}]  # ⚓ の参照（where なし）は台帳を引かない
        ents += [{"type": "claim", "id": f"00000000-0000-4000-8000-00000000000{i}", "where": "source_card_ledger"}
                 for i in range(5)]
        lines, calls = self._run(monkeypatch, ents)
        assert len(lines) == len(calls) == ac_schema.MAX_LEARNING_VERIFICATION_FACTS
        assert all(c[1] != CLAIM and c[2] == DOC and c[3] == {DOC} for c in calls)

    def test_non_uuid_claim_and_unknown_type_dropped(self, monkeypatch):
        ents = [{"type": "claim", "id": "claim_7", "where": "source_card_ledger"},
                {"type": "component", "id": CLAIM, "where": "source_card_ledger"},
                {"type": "equation", "id": "eq_r14", "where": "source_card_ledger"}]
        lines, calls = self._run(monkeypatch, ents)
        assert [(c[0], c[1]) for c in calls] == [("equation", "eq_r14")]

    def test_no_grounding_no_lookup(self, monkeypatch):
        lines, calls = self._run(monkeypatch, [{"type": "claim", "id": CLAIM, "where": "source_card_ledger"}],
                                 grounding=frozenset())
        assert lines == [] and calls == []

    def test_where_word_matches_app_js(self):
        import routes.learning as learning

        assert f'SOURCE_CARD_LEDGER_WHERE = "{learning.SCREEN_SOURCE_CARD_LEDGER_WHERE}"' in _APP_JS


class TestDocumentGate:
    def test_only_targets_in_grounding_documents(self, monkeypatch):
        import routes.doubt as doubt

        monkeypatch.setattr(doubt, "_target_document_ids", lambda s, t, i, document_id=None: [DOC])
        monkeypatch.setattr(doubt, "learner_ledger_line",
                            lambda s, t, i, document_id=None: {"doc": document_id, "recorded": True})
        ok = doubt.learner_recorded_ledger_line_in_documents(
            None, "claim", CLAIM, document_id=None, allowed_document_ids={DOC.upper()})
        assert ok == {"doc": DOC, "recorded": True}
        # 追補: 行があっても記録の無い一行は返さない
        monkeypatch.setattr(doubt, "learner_ledger_line",
                            lambda s, t, i, document_id=None: {"doc": document_id, "recorded": False})
        assert doubt.learner_recorded_ledger_line_in_documents(
            None, "claim", CLAIM, document_id=None, allowed_document_ids={DOC}) is None
        assert doubt.learner_recorded_ledger_line_in_documents(
            None, "claim", CLAIM, document_id=None, allowed_document_ids={"11111111-1111-4111-8111-111111111111"}) is None
        assert doubt.learner_recorded_ledger_line_in_documents(
            None, "component", CLAIM, document_id=None, allowed_document_ids={DOC}) is None
        # 論文の中でしか一意でない式は、画面の論文が無ければ引かない（IK-0899）
        assert doubt.learner_recorded_ledger_line_in_documents(
            None, "equation", "eq_r14", document_id="", allowed_document_ids={DOC}) is None


class TestAppJsStatic:
    def _fn(self, name: str) -> str:
        start = _APP_JS.index(f"function {name}(")
        end = _APP_JS.find("\n  }\n", start)
        return _APP_JS[start:end]

    def test_refs_are_reference_only_and_capped(self):
        assert "const SOURCE_CARD_LEDGER_MAX_REFS = 3;" in _APP_JS
        body = self._fn("screenContextEntities")
        assert "entities.push({ type: ref.type, id: ref.id, where: SOURCE_CARD_LEDGER_WHERE });" in body
        # 文（fact_line・表示名）は送らない（SA1）
        note = self._fn("noteSourceCardLedgerRef")
        assert "fact_line" not in note and "label" not in note

    def test_only_recorded_lines_and_reset_per_answer(self):
        annotate = self._fn("annotateOneSourceCardLedger")
        assert re.search(r"if \(learnerLedgerRecorded\(combined\[i\]\.kind, combined\[i\]\.id\)\)", _APP_JS)
        assert "learnerLedgerExists" not in _APP_JS
        assert "annotateOneSourceCardLedger(card, chunkId, gen)" in _APP_JS
        reset = self._fn("annotateSourceCardsWithLedger")
        assert "_sourceCardLedgerRefs = [];" in reset and "++_sourceCardLedgerGen" in reset
        assert annotate
        assert "_ledgerRecordedCache[cacheKey] = data.recorded === true;" in _APP_JS


class TestRecordedFlag:
    def test_recorded_rule(self):
        import routes.doubt as doubt

        f = doubt.learner_line_is_recorded
        assert f("unknown", [], False) is False and f("untested", [], False) is False
        assert f("indirectly_supported", [], False) is True
        assert f("unknown", [{"condition": "x"}], False) is True
        assert f("untested", [], True) is True

    def test_unrecorded_projection_says_false(self):
        import inspect

        import routes.doubt as doubt

        assert '"recorded": False,' in inspect.getsource(doubt._learner_unrecorded_line)
        assert '"recorded": learner_line_is_recorded(' in inspect.getsource(doubt.learner_ledger_line)


class TestChatContextScreenLog:
    def test_kind_counts_follow_block(self):
        import routes.learning as learning

        ctx = _ctx()
        sources = {"source_card_ledgers": [_line()]}
        facts = lr.resolve_verification(ctx, sources)
        block = "\n".join(facts)
        counts = learning._screen_block_kind_counts(ctx, sources, block, kinds=None)
        assert counts.get("verification") == 1
        assert learning._screen_block_kind_counts(ctx, sources, "", kinds=None) == {}
        assert learning._screen_block_kind_counts(ctx, sources, block, kinds=("view",)) == {}

    def test_route_logs_kinds_and_has_ledger(self):
        import inspect

        import routes.learning as learning

        src = inspect.getsource(learning)
        assert 'logger.info("chat_context_screen %s"' in src
        assert '"has_ledger": bool(_screen_diag.get("has_ledger"))' in src
        assert "diag=_screen_diag," in src
