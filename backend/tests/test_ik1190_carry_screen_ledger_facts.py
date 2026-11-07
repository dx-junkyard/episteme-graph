"""IK-1190: 前の手で画面文脈として渡した出典カードの台帳の一行を、次の手へ運ぶ（IK-1160 の持ち越しと同じ型）。

sim-sandbox E-0018（修正後・run 20261107T015303Z-71647 の手 10）: 画面文脈が 1 往復で消え、AI が前の答えの probe-agent・
人の判断を「根拠なく付け加えた」と撤回した。
"""
from __future__ import annotations

import inspect
import sys
import types
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import routes.learning as learning  # noqa: E402
from core.assistant_context import schema as ac_schema  # noqa: E402

CLAIM = "9c458bf5-16c5-4ee2-9940-3979703aa504"
DOC = "ce667c63-6a22-4292-8c21-c85c5930496e"
FACT = "この内容には検証シミュレーションの記録があります（配線なし（模擬観測は理論の出力そのもの）の実行 1 回で、…）。"
EVIDENCE = "根拠の線が記録されています（種類: 外部検証）。研究室の外の実行による確認があります（probe-agent: 人の判断: 採用（K235））。"
KEY = learning.SCREEN_LEDGER_REFS_KEY


def _uuid(i: int) -> str:
    return f"00000000-0000-4000-8000-{i:012d}"


def _assistant(refs=None, content="a"):
    t = {"role": "assistant", "content": content}
    if refs is not None:
        t[KEY] = refs
    return t


def _history(*assistants):
    out = []
    for a in assistants:
        out += [{"role": "user", "content": "q"}, a]
    return out


class _Session:
    def close(self):
        pass

    def rollback(self):
        pass


def _patch(monkeypatch, recorded=True):
    calls = []

    def fake(session, target_type, target_id, *, document_id, allowed_document_ids):
        calls.append((target_type, target_id))
        return {"recorded": recorded, "target_type": target_type, "target_id": target_id,
                "target_label": f"claim {target_id[-2:]}", "fact_line": FACT, "evidence_lines_fact": EVIDENCE}

    monkeypatch.setattr(learning, "learner_recorded_ledger_line_in_documents", fake)
    monkeypatch.setattr(learning, "_pg_session", lambda: _Session())
    return calls


def _screen(refs=()):
    return types.SimpleNamespace(model_dump=lambda: {
        "selection": {"document_id": DOC},
        "visible_entities": [{"type": r["type"], "id": r["id"], "where": "source_card_ledger"} for r in refs]})


class TestLookback:
    def test_up_to_three_turns_back(self):
        refs = [{"type": "claim", "id": CLAIM}]
        h = _history(_assistant(refs), _assistant(), _assistant())
        assert learning._previous_screen_ledger_refs(h, max_turns=3) == {"refs": refs, "turns_back": 3}
        h4 = _history(_assistant(refs), _assistant(), _assistant(), _assistant())
        assert learning._previous_screen_ledger_refs(h4, max_turns=3)["refs"] == []

    def test_malformed_refs_dropped(self):
        h = _history(_assistant([{"type": "claim", "id": "not-uuid"}, {"type": "component", "id": CLAIM}, "x"]))
        assert learning._previous_screen_ledger_refs(h)["refs"] == []


class TestCarriedBlock:
    def test_carries_previous_turn_fact_with_header_and_log(self, monkeypatch):
        calls = _patch(monkeypatch)
        h = _history(_assistant([{"type": "claim", "id": CLAIM}]))
        block, log = learning._carried_screen_ledger_block(h, None, grounding_document_ids={DOC})
        assert block.startswith(ac_schema.BLOCK_HEADER_LEARNING_CARRIED)
        assert FACT in block and "probe-agent: 人の判断: 採用（K235）" in block
        assert calls == [("claim", CLAIM)]
        assert log == {"from_turns_back": 1, "candidates": 1, "already_in_screen": 0,
                       "carried_refs": [{"type": "claim", "id": CLAIM}]}

    def test_cap(self, monkeypatch):
        calls = _patch(monkeypatch)
        refs = [{"type": "claim", "id": _uuid(i)} for i in range(5)]
        block, log = learning._carried_screen_ledger_block(_history(_assistant(refs)), None, grounding_document_ids={DOC})
        assert len(calls) == len(log["carried_refs"]) == ac_schema.MAX_LEARNING_VERIFICATION_FACTS

    def test_dedupe_with_current_screen(self, monkeypatch):
        calls = _patch(monkeypatch)
        refs = [{"type": "claim", "id": CLAIM}, {"type": "claim", "id": _uuid(1)}]
        block, log = learning._carried_screen_ledger_block(
            _history(_assistant(refs)), _screen([{"type": "claim", "id": CLAIM}]), grounding_document_ids={DOC})
        assert calls == [("claim", _uuid(1))]
        assert log["already_in_screen"] == 1

    def test_nothing_without_previous_refs_or_grounding_or_record(self, monkeypatch):
        calls = _patch(monkeypatch)
        assert learning._carried_screen_ledger_block(_history(_assistant()), None, grounding_document_ids={DOC})[0] == ""
        refs = [{"type": "claim", "id": CLAIM}]
        assert learning._carried_screen_ledger_block(_history(_assistant(refs)), None, grounding_document_ids=set())[0] == ""
        assert calls == []
        _patch(monkeypatch, recorded=False)
        block, log = learning._carried_screen_ledger_block(_history(_assistant(refs)), None, grounding_document_ids={DOC})
        assert block == "" and log["carried_refs"] == []


class TestHistoryPlumbing:
    def test_rehydrate_restores_server_only_key_on_turns_with_sources(self):
        refs = [{"type": "claim", "id": CLAIM}]
        stored = [{"role": "user", "content": "q", "id": "u1"},
                  {"role": "assistant", "content": "答え", "id": "a1", "sources": [{"index": 1, "chunk_id": "c"}], KEY: refs}]
        sent = [{"role": "user", "content": "q", "id": "u1"},
                {"role": "assistant", "content": "答え", "id": "a1", "sources": [{"index": 1, "chunk_id": "c"}]}]
        out = learning._rehydrate_history_sources(sent, stored)
        assert out[1][KEY] == refs
        # 送り返さない手（sources なし）も従来どおり保存済みのメタで戻る
        out2 = learning._rehydrate_history_sources([{"role": "user", "content": "q", "id": "u1"},
                                                    {"role": "assistant", "content": "答え"}], stored)
        assert out2[1][KEY] == refs

    def test_route_wiring(self):
        src = inspect.getsource(learning)
        # 焼き込み・運搬・ログ・学習者向けの履歴から外す
        assert "SCREEN_LEDGER_REFS_KEY: list(_screen_diag.get(\"ledger_refs\") or [])," in src
        assert '_carry_log["screen_ledger"] = _carried_screen_log' in src
        assert "k not in (CITATION_MAP_KEY, SCREEN_LEDGER_REFS_KEY)" in src
        assert "_screen_has_ledger = True" in src
