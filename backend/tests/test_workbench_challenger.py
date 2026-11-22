"""作業台の素材表と反例役（``core/workbench/material.py`` / ``challenger.py``）。

LLM は注入した関数で差し替える（live で呼ばない）。store は in-memory の fake。
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.workbench import challenger, material, schema  # noqa: E402
from core.workbench import prompt as wb_prompt  # noqa: E402
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id  # noqa: E402

OWNER = str(uuid.UUID(int=10))
D1, D2, D3, HIDDEN = doc_id(1), doc_id(2), doc_id(3), doc_id(9)
TITLES = {D1: "重力波の偏極", D2: "暗黒物質の直接探索", D3: "宇宙の大規模構造", HIDDEN: "見えない論文"}
THESES = {
    D1: {"central_question": "偏極は何種類あるか", "central_thesis": "スカラー偏極は観測で制限される"},
    D2: {"central_question": "", "central_thesis": ""},
    D3: {"central_question": "構造はどう育つか", "central_thesis": "揺らぎの成長は重力で決まる"},
}


def _setup(scope=None):
    fake = FakeStore()
    s = FakeSession()
    frame = fake.create_frame(s, owner_id=OWNER, title="観測の枠", question="何を測るか",
                              scope_mode="selected" if scope else "all_visible", scope_document_ids=scope or [])
    region = fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="region", label="重力の観測",
                              description="重力波の観測を扱う")
    fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="axis", label="観測の手段")
    frame = fake.get_frame(s, owner_id=OWNER, frame_id=frame["id"])
    return fake, s, frame, region


def _material(fake, s, frame, visible, theses=THESES, limit=schema.MAX_MATERIAL_DOCUMENTS):
    nodes = fake.list_nodes(s, owner_id=OWNER, frame_id=frame["id"], include_retired=False)
    placements = fake.list_placements(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=visible)
    titles = {d: TITLES[d] for d in visible}
    return material.build_material(
        s, frame=frame, nodes=nodes, placements=placements, titles=titles,
        allowed_document_ids=visible, thesis_loader=lambda _s, docs: {d: theses.get(d, {}) for d in docs},
        limit=limit,
    )


class TestMaterial:
    def test_unreadable_documents_never_enter(self):
        fake, s, frame, _ = _setup(scope=[D1, HIDDEN])
        mat = _material(fake, s, frame, [D1, D2, D3])
        assert [d["document_id"] for d in mat["documents"]] == [D1]
        assert "見えない論文" not in str(mat)

    def test_handles_and_thesis_or_title_only(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        assert mat["handles"] == {"D1": D1, "D2": D2, "D3": D3}
        d2 = mat["documents"][1]
        assert d2["title"] == "暗黒物質の直接探索" and d2["central_thesis"] == ""
        assert schema.FACT_MATERIAL_TITLE_ONLY in mat["facts"]

    def test_truncation_keeps_overflow_first_and_reports_coverage(self):
        fake, s, frame, region = _setup()
        fake.set_self_placement(s, owner_id=OWNER, frame_id=frame["id"], document_id=D1, action="place",
                                node_id=region["id"], allowed_document_ids=[D1, D2, D3])
        fake.set_self_placement(s, owner_id=OWNER, frame_id=frame["id"], document_id=D3, action="overflow",
                                allowed_document_ids=[D1, D2, D3])
        mat = _material(fake, s, frame, [D1, D2, D3], limit=2)
        kept = {d["document_id"] for d in mat["documents"]}
        assert kept == {D3, D2}  # はみ出し → まだ置かれていない が残り、置けた D1 が省かれる
        assert mat["omitted_document_ids"] == [D1]
        assert mat["coverage"]["truncated"] == 1 and mat["coverage"]["reasons"]
        assert schema.FACT_MATERIAL_TRUNCATED in mat["facts"]

    def test_thesis_from_artifacts_falls_back_to_skeleton(self):
        out = material.thesis_from_artifacts({
            "paper_skeleton": {"central_question": {"text": "問い"}, "headline_claim": {"text": "主結論"}},
        })
        assert out == {"central_question": "問い", "central_thesis": "主結論"}
        assert material.thesis_from_artifacts(None) == {"central_question": "", "central_thesis": ""}

    def test_state_line_is_not_a_verbatim_source(self):
        fake, s, frame, _ = _setup()
        fake.set_self_placement(s, owner_id=OWNER, frame_id=frame["id"], document_id=D1, action="overflow",
                                allowed_document_ids=[D1])
        mat = _material(fake, s, frame, [D1])
        assert "はみ出し" in mat["documents"][0]["state_line"]
        assert not material.quote_is_verbatim("はみ出し", material.source_texts_for(mat, "D1"))


class TestPrompt:
    def test_untrusted_notice_and_sections(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1])
        content = wb_prompt.build_counterexample_messages(mat)[0]["content"]
        assert UNTRUSTED_SOURCE_NOTICE in content
        assert wb_prompt.SECTION_SOURCES in content and wb_prompt.SECTION_FRAME in content
        assert content.index(wb_prompt.SECTION_FRAME) < content.index(wb_prompt.SECTION_SOURCES)
        assert "一字一句" in content
        msgs = wb_prompt.build_counterexample_messages(mat)
        assert all(m["role"] == "user" for m in msgs)

    def test_control_sequences_are_stripped_from_paper_text(self):
        fake, s, frame, _ = _setup()
        nodes = fake.list_nodes(s, owner_id=OWNER, frame_id=frame["id"])
        mat = material.build_material_from_parts(
            frame=frame, nodes=nodes, scope_docs=[D1], placements=[],
            titles={D1: "題\x1b[31m赤\x1b[0m"}, theses={}, allowed_document_ids=[D1],
        )
        assert "\x1b" not in mat["documents"][0]["title"]


def _run(fake, s, frame, mat, items=None, *, fail=False, visible=(D1, D2, D3)):
    calls = []

    def _fn(*, messages, response_format, **kwargs):
        calls.append({"messages": messages, "response_format": response_format, **kwargs})
        if fail:
            raise RuntimeError("provider down")
        return challenger.CounterexampleOutput(items=[challenger.CounterexampleItem(**i) for i in items or []])

    original = challenger.store
    challenger.store = fake
    try:
        result = challenger.run_counterexample(
            s, owner_id=OWNER, frame=frame, material=mat, allowed_document_ids=list(visible), structured_fn=_fn,
        )
    finally:
        challenger.store = original
    return result, calls


class TestCounterexample:
    def test_verbatim_items_are_saved_with_kind_label(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        result, calls = _run(fake, s, frame, mat, [
            {"document": "D3", "kind": "does_not_fit", "statement": "構造形成は観測の枠に収まらない",
             "evidence_quote": "揺らぎの成長は重力で決まる"},
            {"document": None, "kind": "axis_cannot_distinguish", "statement": "手段の軸では区別できない",
             "evidence_quote": "観測の手段"},
        ])
        assert result["available"] is True and result["dropped"] is False
        assert len(calls) == 1
        saved = result["challenges"]
        assert [c["document_id"] for c in saved] == [D3, None]
        assert saved[0]["statement"].startswith("〔どこにも収まらない〕")
        assert schema.split_counterexample_kind(saved[0]["statement"])[0] == "does_not_fit"
        assert all(c["kind"] == "counterexample" for c in saved)

    def test_paraphrased_quote_is_dropped(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        result, _ = _run(fake, s, frame, mat, [
            {"document": "D1", "kind": "straddles", "statement": "x",
             "evidence_quote": "スカラー偏極は観測により制限される"},  # 「で」→「により」の言い換え
            {"document": "D1", "kind": "straddles", "statement": "y",
             "evidence_quote": "スカラー偏極は観測で制限される"},
        ])
        assert len(result["challenges"]) == 1
        assert result["dropped"] is True
        assert schema.FACT_CHALLENGE_SOME_DROPPED in result["facts"]

    def test_quote_must_come_from_the_named_paper(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        result, _ = _run(fake, s, frame, mat, [
            {"document": "D1", "kind": "does_not_fit", "statement": "x",
             "evidence_quote": "揺らぎの成長は重力で決まる"},  # D3 の文
        ])
        assert result["challenges"] == []
        assert result["facts"][0] == schema.FACT_CHALLENGE_ALL_DROPPED

    def test_unknown_handle_and_kind_and_missing_document_are_dropped(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        result, _ = _run(fake, s, frame, mat, [
            {"document": "D9", "kind": "does_not_fit", "statement": "x", "evidence_quote": "観測の手段"},
            {"document": "D1", "kind": "invent", "statement": "x", "evidence_quote": "観測の手段"},
            {"document": None, "kind": "does_not_fit", "statement": "x", "evidence_quote": "観測の手段"},
        ])
        assert result["challenges"] == [] and result["dropped"] is True
        assert fake.challenges == {}

    def test_items_are_capped(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        items = [{"document": None, "kind": "missing_region", "statement": f"指摘{i}", "evidence_quote": "観測の手段"}
                 for i in range(10)]
        result, _ = _run(fake, s, frame, mat, items)
        assert len(result["challenges"]) == schema.MAX_CHALLENGES_PER_CALL

    def test_llm_failure_is_distinguished_from_zero_findings(self):
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1, D2, D3])
        failed, _ = _run(fake, s, frame, mat, fail=True)
        assert failed["available"] is False
        assert failed["facts"][0] == schema.FACT_CHALLENGE_FAILED
        empty, _ = _run(fake, s, frame, mat, [])
        assert empty["available"] is True and empty["challenges"] == []
        assert empty["facts"][0] == schema.FACT_CHALLENGE_NONE
        assert failed["facts"][0] != empty["facts"][0]

    def test_feature_is_attributed(self, monkeypatch):
        seen = {}
        from contextlib import contextmanager

        @contextmanager
        def _ctx(feature, **kwargs):
            seen["feature"], seen["user_id"] = feature, kwargs.get("user_id")
            yield

        monkeypatch.setattr(challenger, "usage_context", _ctx)
        fake, s, frame, _ = _setup()
        mat = _material(fake, s, frame, [D1])
        _run(fake, s, frame, mat, [])
        assert seen == {"feature": "workbench:counterexample", "user_id": OWNER}
