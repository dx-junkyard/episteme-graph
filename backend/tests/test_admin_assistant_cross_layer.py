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
            [{"compared": [{"symbol": "M_max", "relative_diff": 0.0045, "axis": "literature"}],
              "condition": "…"}],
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

    def test_learner_view_section_states_what_is_not_drawn(self):
        """根拠の線の一行は学習者向けの応答にあるが、学習画面は描いていない（現在の事実）。"""
        body = _norm(kb.section_for_howto("admin_operations/doubt.md#learner-view")["body"])
        assert "出典カードはこの一行を描いておらず" in body
        app_js = (ROOT / "frontend" / "public" / "js" / "app.js").read_text(encoding="utf-8")
        resolver = (BACKEND / "core" / "assistant_context" / "resolvers" / "learning.py").read_text(encoding="utf-8")
        # この記述が真である間だけ通る（描くようにしたら KB を直す）
        assert "evidence_lines_fact" not in app_js
        assert "evidence_lines_fact" not in resolver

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
        assert "研究室の外の実行による確認があります（道具: 条件 → 結果）。" in body
        assert s["evidence"].endswith("研究室の外の実行による確認があります（道具: 条件 → 結果）。")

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
        assert "研究室の外の実行による確認があります（道具: 条件 → 結果）。" in m18
