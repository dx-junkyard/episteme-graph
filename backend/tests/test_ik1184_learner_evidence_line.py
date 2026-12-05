"""IK-1184: 記帳した外部検証（根拠の線の一行 ``evidence_lines_fact``）が学生に見える。

- 出典カード（app.js）: fact_line の次の行に evidence_lines_fact を描く。キーが無ければ描かない。
- 学習チャットの画面文脈（resolve_verification）: 台帳の事実文として渡す（上限 MAX_LEARNING_VERIFICATION_FACTS・
  文字数 MAX_TEXT_CHARS・ID / 生 TeX の遮断は既存の _safe）。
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
_EVIDENCE = ("根拠の線が記録されています（種類: 外部文献・外部検証）。"
             "研究室の外の実行による確認があります（probe-agent: K235 の状態方程式 → 最大質量は記載値と一致）。")


def _ctx() -> ScreenContext:
    return ScreenContext(screen=SCREEN_LEARNING,
                         selection={"course_id": "c1", "kind": "element", "element_type": "claim",
                                    "element_id": "claim-uuid"},
                         view={"mode": "chat"}, visible_entities=[])


def _ledger(**over) -> dict:
    d = {"fact_line": "この内容の検証の記録はまだありません。", "evidence_lines_fact": _EVIDENCE,
         "falsification_conditions": []}
    d.update(over)
    return d


class TestResolverCarriesEvidenceLine:
    def test_evidence_line_follows_fact_line(self):
        facts = lr.resolve_verification(_ctx(), {"ledger": _ledger()})
        assert facts == ["この内容の検証の記録はまだありません。", _EVIDENCE]

    def test_absent_key_adds_nothing(self):
        led = _ledger()
        led.pop("evidence_lines_fact")
        assert lr.resolve_verification(_ctx(), {"ledger": led}) == ["この内容の検証の記録はまだありません。"]

    def test_cap_and_length_follow_existing_constants(self):
        led = _ledger(support_fact_line="この内容を支える経路は、このコーパスの中では一本だけです。",
                      falsification_conditions=[{"statement": "高次項が効く場合", "kind_label": "観測"}],
                      evidence_lines_fact="根拠の線が記録されています（種類: 外部検証）。" + "あ" * 400)
        facts = lr.resolve_verification(_ctx(), {"ledger": led})
        assert len(facts) == ac_schema.MAX_LEARNING_VERIFICATION_FACTS
        assert facts[1].startswith("根拠の線が記録されています")
        assert len(facts[1]) <= ac_schema.MAX_TEXT_CHARS + 1

    def test_internal_id_in_line_is_dropped(self):
        """KT7 / SA4: 内部 ID が混ざった文は欄ごと落とす（既存の _safe）。"""
        led = _ledger(evidence_lines_fact="研究室の外の実行による確認があります"
                                          "（probe: 9c458bf5-16c5-4ee2-9940-3979703aa504 → 一致）。")
        facts = lr.resolve_verification(_ctx(), {"ledger": led})
        assert all("9c458bf5" not in f for f in facts)

    def test_resolver_uses_safe_with_text_limit(self):
        import inspect

        src = inspect.getsource(lr.resolve_verification)
        assert '_safe(ledger.get("evidence_lines_fact"), MAX_TEXT_CHARS)' in src


class TestSourceCardDrawsEvidenceLine:
    def _fn(self, name: str) -> str:
        m = re.search(r"\n  (async )?function " + name + r"\(.*?\n  }\n", _APP_JS, re.S)
        assert m, name
        return m.group(0)

    def test_fetch_caches_evidence_line_only_when_present(self):
        src = self._fn("fetchLearnerLedgerFactLine")
        assert "if (data.evidence_lines_fact) _ledgerEvidenceLineCache[cacheKey] = String(data.evidence_lines_fact);" in src

    def test_component_popup_draws_it_after_fact_line(self):
        src = self._fn("appendLearnerLedgerLine")
        fact = src.index("container.appendChild(makeLedgerLineDiv(text))")
        ev = src.index("container.appendChild(makeLedgerLineDiv(evidence))")
        assert fact < ev
        assert "var evidence = text ? learnerLedgerEvidenceLine(targetType, targetId) : \"\";" in src

    def test_source_card_draws_it_after_group_line(self):
        i_line = _APP_JS.index("if (card.isConnected) card.appendChild(makeLedgerLineDiv(line));")
        i_ev = _APP_JS.index("if (card.isConnected) card.appendChild(makeLedgerLineDiv(ev));")
        assert 0 < i_ev - i_line < 200
        assert "var evidence = learnerLedgerEvidenceLine(combined[i].kind, combined[i].id);" in _APP_JS

    def test_draws_server_text_only(self):
        """KT7: サーバの投影の文を textContent で描くだけ（件数・ID・数値を画面側で足さない）。"""
        src = self._fn("learnerLedgerEvidenceLine")
        assert "_ledgerEvidenceLineCache[key] || \"\"" in src
        assert "div.textContent = text;" in self._fn("makeLedgerLineDiv")
