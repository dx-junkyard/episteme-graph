"""IK-1177: 教員の Copilot が層をまたぐ問い（承認と台帳・外部結果の置き場・学生からの見え方）に答える。

- 文脈ログ: 往復ごとに分類と引いた節・素通しした節を 1 行で残す（原因確定用）。
- 分類: sim-sandbox E-0012 / E-0013 / E-0016 の 4 問が関係を説明する項目に解決する（語の重なり・LLM の寄せ戻し）。
- KB の語の固定: 学生の見え方の節の文が、コードが学生向けに出す固定の文と一致する。
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

from core.admin_assistant import capabilities as caps  # noqa: E402
from core.admin_assistant import intent as intent_mod  # noqa: E402
from core.admin_assistant import knowledge as kb  # noqa: E402
from core.admin_assistant.schema import INTENT_GUIDANCE, INTENT_LOCATE, IntentResult  # noqa: E402
from tests.test_admin_assistant import _headers, api, pytestmark_api  # noqa: E402,F401

# sim-sandbox E-0012 / E-0013 / E-0016 で、別の画面の手順が返った問い（逐語）。
Q_APPROVAL = "主張を承認しても、台帳の検証状態は変わらないのですか？ 承認と台帳の記帳はどこでつながっているのですか？"
Q_EXTERNAL = "研究室の外のツールで確かめた結果は、台帳のどこに記帳するのが正しいのですか？"
Q_SEEN = (
    "いま、BBH の論文の主張には研究室の外で確かめた結果を記帳しました。共有した学生と、BBH の論文を読む学生の"
    "画面には、それぞれ何がどの言葉で見えるようになりましたか？ 承認したことと台帳の記帳は、学生から区別して"
    "見えますか？"
)
Q_EXTERNAL_SEEN = "この主張の台帳の外部検証は、学生にはどのような言葉で見えますか。論文の引用とは区別されますか"

EXPECTED = [
    (Q_APPROVAL, "doubt.approval_vs_ledger"),
    (Q_EXTERNAL, "doubt.record_external_result"),
    (Q_SEEN, "doubt.learner_view"),
    (Q_EXTERNAL_SEEN, "doubt.learner_view"),
]
TABS = ("materials", "doubt-atlas", "knowledge-library", "course-management", "")


def _norm(text: str) -> str:
    """Markdown の折り返し（改行 + 字下げ）を外して 1 続きの文にする。"""
    import re

    return re.sub(r"\n[ \t]*", "", text or "")


def _chat_context_records(caplog) -> list[dict]:
    out = []
    for rec in caplog.records:
        msg = rec.getMessage()
        if msg.startswith("assistant_chat_context "):
            out.append(json.loads(msg[len("assistant_chat_context "):]))
    return out


@pytestmark_api
class TestChatContextLog:
    def test_guidance_logs_hits_and_pasted_section(self, api, caplog):
        client, _store, _mp, _svc = api
        caplog.set_level(logging.INFO, logger="routes.admin_assistant")
        r = client.post("/api/admin/assistant/chat",
                        json={"message": "教材のアップロード方法を教えて",
                              "screen_context": {"tab": "materials"}},
                        headers=_headers("TEACHER"))
        assert r.status_code == 200
        recs = _chat_context_records(caplog)
        assert len(recs) == 1
        rec = recs[0]
        assert rec["intent"] == "guidance"
        assert rec["source"] == "heuristic"
        assert rec["tab"] == "materials"
        assert rec["pasted"].startswith("admin_operations/")
        assert rec["kb_hits"] and all("score" in h and "doc" in h for h in rec["kb_hits"])
        assert isinstance(rec["manual_hits"], list)
        # 発話の逐語は残さない
        assert "アップロード方法を教えて" not in json.dumps(rec, ensure_ascii=False)

    def test_log_keeps_only_selection_keys(self, api, caplog):
        client, _store, _mp, _svc = api
        caplog.set_level(logging.INFO, logger="routes.admin_assistant")
        client.post("/api/admin/assistant/chat",
                    json={"message": "教材のアップロード方法を教えて",
                          "screen_context": {"tab": "materials",
                                             "selection": {"material_id": "m-secret-1"}}},
                    headers=_headers("TEACHER"))
        rec = _chat_context_records(caplog)[0]
        assert rec["selection_keys"] == ["material_id"]
        assert "m-secret-1" not in json.dumps(rec)


class TestClassifyCrossLayerQuestions:
    @pytest.mark.parametrize("message,cap_id", EXPECTED)
    @pytest.mark.parametrize("tab", TABS)
    def test_keyword_path_resolves_relation_capability(self, message, cap_id, tab):
        res = intent_mod.classify(message, "TEACHER", screen_context={"tab": tab}, allow_llm=False)
        assert res.capability_id == cap_id
        # 「どこで」「どこに」を含んでも、点灯先の無い項目は説明で答える
        assert res.intent == INTENT_GUIDANCE

    @pytest.mark.parametrize("message,cap_id", EXPECTED)
    def test_llm_refinement_cannot_pull_back_to_procedure(self, message, cap_id, monkeypatch):
        """LLM が近くの手順の項目（E-0016 では検証状態の記帳・コースの公開）を選んでも関係の項目を残す。"""
        monkeypatch.setattr(
            intent_mod, "_refine_with_llm",
            lambda *a, **k: IntentResult(intent=INTENT_LOCATE, answer="",
                                         capability_id="doubt.record_verification_status", source="llm"),
        )
        res = intent_mod.classify(message, "TEACHER", screen_context={"tab": "materials"}, allow_llm=True)
        assert res.capability_id == cap_id
        assert res.intent == INTENT_GUIDANCE
        assert res.source == "llm"

    def test_llm_prompt_mentions_relation_questions(self):
        import inspect

        src = inspect.getsource(intent_mod._refine_with_llm)
        assert "関係を説明する項目を選ぶ" in src

    def test_relation_capabilities_are_registered_with_sections(self):
        for cap_id in caps.RELATION_CAPABILITY_IDS:
            cap = caps.get_capability(cap_id)
            assert cap is not None
            assert cap.screen == "doubt-atlas"
            assert not cap.locate_steps  # 画面の一か所を指す操作ではない
            assert cap.keywords
            section = kb.section_for_howto(cap.howto_doc)
            assert section and section["body"].strip(), cap_id
            assert caps.can_access(cap_id, "TEACHER")

    def test_existing_routes_unchanged(self):
        """語を足したことで既存の問いの解決が変わらない（代表例）。"""
        cases = [
            ("教材ってどこからアップロードするの？", "materials", "materials.upload", INTENT_LOCATE),
            ("凍結していなくても学生に見えるのですか", "knowledge-library", "library.what_students_see", None),
            ("このコースを学生に公開して", "course-management", "course.publish", None),
        ]
        for msg, tab, cap_id, intent in cases:
            res = intent_mod.classify(msg, "TEACHER", screen_context={"tab": tab}, allow_llm=False)
            assert res.capability_id == cap_id, msg
            if intent:
                assert res.intent == intent


@pytestmark_api
class TestChatAnswersCrossLayer:
    @pytest.mark.parametrize("message,cap_id", EXPECTED)
    def test_chat_pastes_relation_section(self, api, caplog, message, cap_id):
        client, _store, _mp, _svc = api
        caplog.set_level(logging.INFO, logger="routes.admin_assistant")
        r = client.post("/api/admin/assistant/chat",
                        json={"message": message, "screen_context": {"tab": "materials"}},
                        headers=_headers("TEACHER"))
        assert r.status_code == 200
        data = r.json()
        assert data["intent"] == "guidance"
        assert data["locate_plan"] is None
        cap = caps.get_capability(cap_id)
        expected_doc = cap.howto_doc
        assert data["citations"][0]["doc"] == expected_doc
        rec = _chat_context_records(caplog)[-1]
        assert rec["capability_id"] == cap_id
        assert rec["pasted"] == expected_doc


# ---------------------------------------------------------------------------
# KB の語の固定（学生に見える文はコードの固定の文と同じ）
# ---------------------------------------------------------------------------

_OPS_DOUBT = (ROOT / "docs" / "admin_operations" / "doubt.md").read_text(encoding="utf-8")
_MANUAL_18 = (ROOT / "docs" / "manual" / "teacher" / "18-admin-doubt-atlas.md").read_text(encoding="utf-8")
_MANUAL_27 = (ROOT / "docs" / "manual" / "teacher" / "27-admin-simulation-bridge.md").read_text(encoding="utf-8")


def _learner_strings() -> dict:
    from core.label_vocab import VERIFICATION_STATUS_LABELS_LEDGER, learner_atlas_wording
    from core.simulation_bridge import schema as sb_schema
    from routes.doubt import _learner_evidence_lines_fact, _learner_fact_line

    return {
        "status_labels": [learner_atlas_wording(v) for v in VERIFICATION_STATUS_LABELS_LEDGER.values()],
        "unrecorded": _learner_fact_line("claim", "unknown", []),
        "indirect": _learner_fact_line("claim", "indirectly_supported", []),
        "refuted": _learner_fact_line("claim", "refuted", []),
        "simulation": _learner_fact_line(
            "claim", "indirectly_supported",
            # IK-1187: どんな実行で・何の値を何の値と比べたか・SB1 の固定文
            [{"compared": [{"symbol": "M_max", "obtained_value": 2.07138, "reference_value": 2.062,
                            "relative_diff": 0.0045, "unit": "M☉", "axis": "reference"}],
              "system": "配線なし", "condition": "…"}],
        ),
        "evidence": learner_atlas_wording(_learner_evidence_lines_fact([
            {"line_kind": "observation"},
            {"line_kind": "external_verification",
             "external_ref": {"tool": "道具", "conditions": "条件", "result_summary": "結果"}},
        ])),
        "share": [sb_schema.FACT_LEDGER_DECISION_CANDIDATE, sb_schema.FACT_LEDGER_DECISION_CONFIRMED,
                  sb_schema.FACT_LEDGER_DECISION_DISMISSED],
        "ext_kind": "外部検証",
        "ref_kind": "外部文献",
    }


class TestKbWordingPinnedToCode:
    def test_learner_view_section_quotes_code_strings(self):
        body = _norm(kb.section_for_howto("admin_operations/doubt.md#learner-view")["body"])
        s = _learner_strings()
        for label in s["status_labels"]:
            assert f"「{label}」" in body, label
        for key in ("unrecorded", "indirect", "refuted", "simulation", "evidence"):
            # 根拠の線の一行は 2 文（種類の文 + 外部検証の文）。KB では 2 文の間に地の文があってもよい。
            for sentence in [x + "。" for x in s[key].split("。") if x]:
                assert sentence in body, sentence
        for fact in s["share"]:
            assert fact in body, fact
        # 外部検証と外部文献（論文の引用）を種類の語で区別すると書いている
        assert "外部検証" in body and "外部文献" in body

    def test_learner_view_section_states_evidence_line_is_drawn(self):
        """IK-1184: 根拠の線の一行は出典カードの事実の一行の次の行に出て、学習チャットの台帳の事実にも入る。"""
        body = _norm(kb.section_for_howto("admin_operations/doubt.md#learner-view")["body"])
        assert "出典カードで 1 の事実の一行の次の行に出て" in body
        assert "描いておらず" not in body and "描かれていません" not in body
        assert "描いておらず" not in _norm(_MANUAL_18)
        app_js = (ROOT / "frontend" / "public" / "js" / "app.js").read_text(encoding="utf-8")
        resolver = (BACKEND / "core" / "assistant_context" / "resolvers" / "learning.py").read_text(encoding="utf-8")
        # この記述が真である間だけ通る（描かなくしたら KB を直す）
        assert "data.evidence_lines_fact" in app_js
        assert 'ledger.get("evidence_lines_fact")' in resolver

    def test_approval_section_states_separation(self):
        body = _norm(kb.section_for_howto("admin_operations/doubt.md#approval-vs-ledger")["body"])
        assert "別々の記録" in body
        assert "現在は" in body
        assert "承認しても、台帳の検証状態・検証スコープ・根拠の線は変わりません" in body
        assert "明示的合意" in body and "部品の説明への承認" in body
        # 明示的合意の正本（ledger_builder）が C 層の説明の承認だけを数えている間だけ通る
        builder = (BACKEND / "core" / "doubt" / "ledger_builder.py").read_text(encoding="utf-8")
        assert "component_explanation_endorsement_summary" in builder
        block = builder.split("consensus_explicit（C層承認集計")[1].split("return list(targets.values())")[0]
        assert "component_explanations" in block
        assert "theory_claims" not in block and "review_status" not in block

    def test_external_section_names_fields_and_kind(self):
        from core.doubt.schema import EXTERNAL_REF_REQUIRED_KEYS

        body = _norm(kb.section_for_howto("admin_operations/doubt.md#external-verification")["body"])
        assert "種類「**外部検証**」" in body
        assert "外部文献" in body
        # 必須の 4 欄（tool / run_ref / conditions / result_summary）を日本語で挙げている
        assert set(EXTERNAL_REF_REQUIRED_KEYS) == {"tool", "run_ref", "conditions", "result_summary"}
        assert "道具・実行の参照・条件・結果の要約は必須" in body
        s = _learner_strings()
        assert "研究室の外の実行による確認があります（道具: 結果）。" in body
        assert s["evidence"].endswith("研究室の外の実行による確認があります（道具: 結果）。")

    def test_teacher_manual_sections(self):
        m18 = _norm(_MANUAL_18)
        m27 = _norm(_MANUAL_27)
        s = _learner_strings()
        assert "{#approval-vs-ledger}" in _MANUAL_18 and "{#learner-view}" in _MANUAL_18
        assert "{#simulation-learner-view}" in _MANUAL_27
        for label in s["status_labels"]:
            assert f"「{label}」" in m18
        assert s["simulation"].rstrip("。") in m18 and s["simulation"].rstrip("。") in m27
        for fact in s["share"]:
            assert fact in m27
        assert "研究室の外の実行による確認があります（道具: 結果）。" in m18


# ---------------------------------------------------------------------------
# 画面文脈の解決: 開いている台帳の対象の「学生に見える一行」（SA1〜SA7）
# ---------------------------------------------------------------------------

_CLAIM = "9c458bf5-16c5-4ee2-9940-3979703aa504"
_DOC = "ce667c63-6a22-4292-8c21-c85c5930496e"
_LEDGER_SC = {"tab": "materials",
              "selection": {"ledger_target": {"target_type": "claim", "target_id": _CLAIM, "document_id": _DOC}}}
_LEARNER_LINE = {
    "exists": True,
    "target_id": _CLAIM,
    "target_type": "claim",
    "target_label": "the inferred maximum mass is M_max=2.06",
    "verification_status": "indirectly_supported",
    "verification_status_label": "間接的な支持あり",
    "scopes": [{"condition": "K235"}],
    "fact_line": "この内容には検証の記録（記録された条件: 「K235」）があります。",
    "evidence_lines_fact": "根拠の線が記録されています（種類: 外部検証）。"
                           "研究室の外の実行による確認があります（probe-agent: K=235 で M_max は 2.07）。",
    "falsification_conditions": [],
}


class TestLearnerViewBlockFormat:
    def test_block_is_fixed_header_and_learner_sentences_only(self):
        import routes.admin_assistant as route_mod

        block = route_mod.format_learner_view_block(dict(_LEARNER_LINE))
        assert block == (
            "[学生に見える一行] 対象「the inferred maximum mass is M_max=2.06」"
            "／検証状態の札: 間接的な支持あり"
            "／出典カードの一行: この内容には検証の記録（記録された条件: 「K235」）があります。"
            "／根拠の線の一行（出典カードで事実の一行の次の行）: 根拠の線が記録されています（種類: 外部検証）。"
            "研究室の外の実行による確認があります（probe-agent: K=235 で M_max は 2.07）。"
        )
        assert _CLAIM not in block and "indirectly_supported" not in block

    def test_unrecorded_line_without_evidence(self):
        import routes.admin_assistant as route_mod

        block = route_mod.format_learner_view_block({
            "exists": False, "target_id": _CLAIM, "target_type": "claim",
            "verification_status": "unknown", "verification_status_label": "検証情報なし",
            "fact_line": "この内容の検証の記録はまだありません。",
        })
        assert block == ("[学生に見える一行] 検証状態の札: 検証情報なし"
                         "／出典カードの一行: この内容の検証の記録はまだありません。")

    def test_ledger_target_shape_is_checked(self):
        import routes.admin_assistant as route_mod

        f = route_mod._ledger_target_from_context
        assert f(_LEDGER_SC) == {"target_type": "claim", "target_id": _CLAIM, "document_id": _DOC}
        assert f({"selection": {"ledger_target": {"target_type": "claim"}}}) is None
        assert f({"selection": {"ledger_target": "claim:x"}}) is None
        assert f({"selection": {"ledger_target": {"target_type": "claim", "target_id": "x" * 500}}}) is None
        assert f({}) is None


class TestResolveLearnerViewLine:
    def test_unreadable_when_teacher_cannot_view(self, monkeypatch):
        from fastapi import HTTPException

        import routes.admin_assistant as route_mod
        import routes.doubt as doubt_mod

        def deny(*a, **k):
            raise HTTPException(status_code=404, detail="Ledger entry not found")

        monkeypatch.setattr(doubt_mod, "_ledger_target_access", deny)
        called = []
        monkeypatch.setattr(doubt_mod, "learner_ledger_line_or_unrecorded", lambda *a, **k: called.append(1))
        out = route_mod.resolve_learner_view_line(
            {"target_type": "claim", "target_id": _CLAIM, "document_id": _DOC}, {"id": "u1", "role": "TEACHER"})
        assert out == {"unreadable": True}
        assert not called  # 閲覧ゲートを通らなければ台帳を引かない

    def test_reads_learner_projection_through_view_gate(self, monkeypatch):
        import routes.admin_assistant as route_mod
        import routes.doubt as doubt_mod

        gate_calls, line_calls, closed = [], [], []

        class _FakeSession:
            def close(self):
                closed.append(1)

        monkeypatch.setattr(doubt_mod, "_ledger_target_access",
                            lambda tt, tid, user, document_id=None: gate_calls.append((tt, tid, document_id))
                            or {"document_id": _DOC, "can_edit": False})
        monkeypatch.setattr(doubt_mod, "learner_ledger_line_or_unrecorded",
                            lambda session, tt, tid, document_id=None: line_calls.append((tt, tid, document_id))
                            or dict(_LEARNER_LINE))
        monkeypatch.setattr(route_mod, "_pg_session", lambda: _FakeSession())
        out = route_mod.resolve_learner_view_line(
            {"target_type": "claim", "target_id": _CLAIM, "document_id": _DOC}, {"id": "u1", "role": "TEACHER"})
        assert out["fact_line"] == _LEARNER_LINE["fact_line"]
        assert gate_calls == [("claim", _CLAIM, _DOC)]
        assert line_calls and line_calls[0][0:2] == ("claim", _CLAIM)
        assert closed == [1]

    def test_invalid_target_type_is_unreadable(self):
        import routes.admin_assistant as route_mod

        out = route_mod.resolve_learner_view_line(
            {"target_type": "table", "target_id": "x", "document_id": None}, {"id": "u1", "role": "TEACHER"})
        assert out == {"unreadable": True}


@pytestmark_api
class TestChatLearnerViewBlock:
    def _post(self, client, message, sc):
        return client.post("/api/admin/assistant/chat", json={"message": message, "screen_context": sc},
                           headers=_headers("TEACHER"))

    def test_block_precedes_kb_section_when_ledger_open(self, api, caplog):
        client, _store, mp, _svc = api
        import routes.admin_assistant as route_mod

        mp.setattr(route_mod, "resolve_learner_view_line", lambda target, user: dict(_LEARNER_LINE))
        caplog.set_level(logging.INFO, logger="routes.admin_assistant")
        data = self._post(client, Q_EXTERNAL_SEEN, _LEDGER_SC).json()
        assert data["intent"] == "guidance"
        head, _, rest = data["answer"].partition("\n\n")
        assert head.startswith("[学生に見える一行] ")
        assert "研究室の外の実行による確認があります（probe-agent: K=235 で M_max は 2.07）。" in head
        assert "台帳の記帳が学生にどう見えるか" not in head
        assert "出典カードの一行" in rest  # KB の節が後ろに続く
        assert _CLAIM not in data["answer"] and _DOC not in data["answer"]
        assert data["citations"][0]["doc"] == "admin_operations/doubt.md#learner-view"
        rec = _chat_context_records(caplog)[-1]
        assert rec["screen_block"] == "shown"
        assert rec["selection_keys"] == ["ledger_target"]

    def test_no_ledger_open_adds_one_line(self, api):
        client, _store, mp, _svc = api
        import routes.admin_assistant as route_mod

        mp.setattr(route_mod, "resolve_learner_view_line",
                   lambda target, user: (_ for _ in ()).throw(AssertionError("引かない")))
        data = self._post(client, Q_EXTERNAL_SEEN, {"tab": "materials"}).json()
        assert data["answer"].endswith("台帳を開いてから聞くと、その対象の学生に見える一行を示します。")
        assert not data["answer"].startswith("[学生に見える一行]")

    def test_unreadable_target(self, api):
        client, _store, mp, _svc = api
        import routes.admin_assistant as route_mod

        mp.setattr(route_mod, "resolve_learner_view_line", lambda target, user: {"unreadable": True})
        data = self._post(client, Q_EXTERNAL_SEEN, _LEDGER_SC).json()
        assert data["answer"].startswith(route_mod.LEARNER_VIEW_UNREADABLE_NOTE)

    def test_other_capability_with_learner_words_also_gets_block(self, api):
        """承認の問いでも、台帳を開いていて「学生」「区別」を含めば学生に見える一行を添える。"""
        client, _store, mp, _svc = api
        import routes.admin_assistant as route_mod

        mp.setattr(route_mod, "resolve_learner_view_line", lambda target, user: dict(_LEARNER_LINE))
        data = self._post(client, "承認したことと台帳の記帳は、学生にとってつながって見えますか", _LEDGER_SC).json()
        assert data["answer"].startswith("[学生に見える一行] ")

    def test_unrelated_question_with_ledger_open_has_no_block(self, api):
        client, _store, mp, _svc = api
        import routes.admin_assistant as route_mod

        mp.setattr(route_mod, "resolve_learner_view_line",
                   lambda target, user: (_ for _ in ()).throw(AssertionError("引かない")))
        data = self._post(client, "教材のアップロード方法を教えて", _LEDGER_SC).json()
        assert "[学生に見える一行]" not in data["answer"]


# ---------------------------------------------------------------------------
# 画面: 開いている台帳の参照を Copilot の画面文脈に載せる（静的検査）
# ---------------------------------------------------------------------------

_JS = ROOT / "frontend" / "public" / "js"


class TestScreenContextUiStatic:
    def test_doubt_atlas_exposes_open_ledger_target(self):
        src = (_JS / "doubt-atlas.js").read_text(encoding="utf-8")
        assert "getOpenLedgerTarget: getOpenLedgerTarget" in src
        assert "rememberOpenLedger(container, targetType, targetId, documentId);" in src
        # 参照だけ（種類・対象・論文）を返す
        assert "return { target_type: e.target_type, target_id: e.target_id, document_id: e.document_id };" in src
        assert "getClientRects().length === 0" in src  # 隠れた区画は数えない

    def test_admin_registers_doubt_atlas_screen_context(self):
        src = (_JS / "admin.js").read_text(encoding="utf-8")
        assert 'AA.registerScreenContext("doubt-atlas", function () {' in src
        assert "window.DoubtAtlas.getOpenLedgerTarget()" in src
        assert "{ ledger_target: lt }" in src

    def test_simulation_bridge_context_has_ledger_target(self):
        src = (_JS / "admin-simulation-bridge.js").read_text(encoding="utf-8")
        assert "if (ledgerTarget) selection.ledger_target = ledgerTarget;" in src
        assert 'return { target_type: "claim", target_id: String(cur.claimId), document_id: String(state.documentId || "") };' in src
        assert "isOpen: isOpen," in src

    def test_assistant_merges_simulation_ledger_target(self):
        src = (_JS / "admin-assistant.js").read_text(encoding="utf-8")
        assert "function simulationLedgerTarget()" in src
        assert "sel.ledger_target = lt;" in src
