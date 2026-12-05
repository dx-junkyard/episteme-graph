"""作業台の対立する枠（``core/workbench/rival.py``）。LLM は注入した関数で差し替える。"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE  # noqa: E402
from core.workbench import fit as wb_fit  # noqa: E402
from core.workbench import material, rival, schema  # noqa: E402
from core.workbench import prompt as wb_prompt  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id, vec  # noqa: E402

OWNER = str(uuid.UUID(int=10))
D1, D2 = doc_id(1), doc_id(2)
TITLES = {D1: "論文一", D2: "論文二"}


@pytest.fixture
def env(monkeypatch):
    fake = FakeStore()
    for module in (rival, wb_fit):
        monkeypatch.setattr(module, "store", fake)
    wb_fit.reset_daily_counter()
    s = FakeSession()
    frame = fake.create_frame(s, owner_id=OWNER, title="私の枠", question="何を問うか")
    fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="region", label="観測")
    frame = fake.get_frame(s, owner_id=OWNER, frame_id=frame["id"])
    nodes = fake.list_nodes(s, owner_id=OWNER, frame_id=frame["id"])
    mat = material.build_material_from_parts(
        frame=frame, nodes=nodes, scope_docs=[D1, D2], placements=[], titles=TITLES, theses={},
        allowed_document_ids=[D1, D2],
    )
    return {"fake": fake, "s": s, "frame": frame, "material": mat}


def _fn(output=None, fail=False, calls=None):
    def _inner(*, messages, response_format, **kwargs):
        if calls is not None:
            calls.append(messages)
        if fail:
            raise RuntimeError("down")
        return rival.RivalOutput(**output)
    return _inner


def _fit_stub(calls):
    def _compute(session, *, owner_id, frame_id, allowed_document_ids, daily_limit):
        calls.append({"frame_id": frame_id, "allowed": list(allowed_document_ids), "limit": daily_limit})
        return {"available": True, "facts": [], "fit": None, "previous_fit": None,
                "diff": {"has_previous": False, "newly_placed": [], "newly_overflow": []}, "frame_revision": 1}
    return _compute


OUTPUT = {
    "title": "方法で切る枠",
    "question": "どの手法で確かめたか",
    "rationale": "あなたの枠は対象で切っていますが、この枠は手法で切ります。",
    "nodes": [
        {"kind": "axis", "label": "手法", "description": "確かめ方", "parent": None},
        {"kind": "region", "label": "観測で確かめる", "description": "", "parent": 0},
        {"kind": "region", "label": "観測", "description": "本人と同じ名前", "parent": None},
        {"kind": "concept", "label": "数値計算", "description": "", "parent": 7},
        {"kind": "bogus", "label": "語彙外", "description": "", "parent": None},
        {"kind": "region", "label": "観測で確かめる", "description": "重複", "parent": None},
    ],
}


class TestValidate:
    def test_drops_own_labels_duplicates_unknown_kinds_and_bad_parents(self, env):
        shaped, dropped = rival.validate_rival(OUTPUT, env["material"])
        labels = [n["label"] for n in shaped["nodes"]]
        assert labels == ["手法", "観測で確かめる", "数値計算"]
        assert shaped["nodes"][1]["parent"] == 0
        assert shaped["nodes"][2]["parent"] is None  # 存在しない添字は親なし
        assert {d["reason"] for d in dropped} == {"same_as_own_frame", "unknown_kind", "duplicate"}

    def test_node_cap(self, env):
        many = {"title": "t", "nodes": [{"kind": "region", "label": f"領域{i}"} for i in range(20)]}
        shaped, dropped = rival.validate_rival(many, env["material"])
        assert len(shaped["nodes"]) == schema.MAX_RIVAL_NODES
        assert any(d["reason"] == "over_limit" for d in dropped)

    def test_prompt_shows_own_labels_only_to_avoid_them(self, env):
        content = wb_prompt.build_rival_messages(env["material"])[0]["content"]
        assert UNTRUSTED_SOURCE_NOTICE in content
        assert "同じ切り方を避けるためだけ" in content
        assert "観測" in content and "論文一" in content


class TestRun:
    def test_creates_ai_rival_frame_with_same_scope_and_computes_fit(self, env):
        calls, fits = [], []
        result = rival.run_rival(
            env["s"], owner_id=OWNER, frame=env["frame"], material=env["material"],
            allowed_document_ids=[D1, D2], structured_fn=_fn(OUTPUT, calls=calls),
            fit_daily_limit=7, compute_fit=_fit_stub(fits),
        )
        assert result["available"] is True
        assert len(calls) == 1
        rv = result["rival_frame"]
        assert rv["origin"] == "ai_rival" and rv["rival_of_frame_id"] == env["frame"]["id"]
        assert rv["scope_mode"] == env["frame"]["scope_mode"]
        assert schema.RIVAL_RATIONALE_SEPARATOR in rv["question"]
        assert fits == [{"frame_id": rv["id"], "allowed": [D1, D2], "limit": 7}]
        nodes = env["fake"].list_nodes(env["s"], owner_id=OWNER, frame_id=rv["id"])
        assert [n["label"] for n in nodes] == ["手法", "観測で確かめる", "数値計算"]
        assert nodes[1]["parent_id"] == nodes[0]["id"]
        # 本人の枠は 1 文字も変わらない（WB4）
        own = env["fake"].list_nodes(env["s"], owner_id=OWNER, frame_id=env["frame"]["id"])
        assert [n["label"] for n in own] == ["観測"]
        assert schema.FACT_RIVAL_SOME_NODES_DROPPED in result["facts"]

    def test_failure_saves_nothing(self, env):
        before = len(env["fake"].frames)
        result = rival.run_rival(
            env["s"], owner_id=OWNER, frame=env["frame"], material=env["material"],
            allowed_document_ids=[D1, D2], structured_fn=_fn(fail=True), fit_daily_limit=1,
            compute_fit=_fit_stub([]),
        )
        assert result["available"] is False and result["rival_frame"] is None
        assert result["facts"][0] == schema.FACT_RIVAL_FAILED
        assert len(env["fake"].frames) == before

    def test_no_placeable_nodes_saves_nothing(self, env):
        before = len(env["fake"].frames)
        out = {"title": "軸だけ", "nodes": [{"kind": "axis", "label": "軸1"}]}
        result = rival.run_rival(
            env["s"], owner_id=OWNER, frame=env["frame"], material=env["material"],
            allowed_document_ids=[D1, D2], structured_fn=_fn(out), fit_daily_limit=1,
            compute_fit=_fit_stub([]),
        )
        assert result["available"] is False
        assert result["facts"][0] == schema.FACT_RIVAL_NO_NODES
        assert len(env["fake"].frames) == before

    def test_real_fit_runs_on_the_rival(self, env, monkeypatch):
        monkeypatch.setattr(wb_fit, "_default_embed", lambda texts, *, owner_id: [vec(1, 0) for _ in texts])
        monkeypatch.setattr(wb_fit, "_default_centroid", lambda session, doc: {D1: vec(1, 0), D2: vec(0, 1)}[doc])
        result = rival.run_rival(
            env["s"], owner_id=OWNER, frame=env["frame"], material=env["material"],
            allowed_document_ids=[D1, D2], structured_fn=_fn(OUTPUT), fit_daily_limit=5,
        )
        fit = result["fit"]["fit"]
        assert fit["placed_count"] == 1 and fit["overflow_count"] == 1
