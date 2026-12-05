"""作業台の当てはまりの計算（``core/workbench/fit.py``）のテスト（実 DB・実 embedding 不使用）。

正本: ``docs/features/workbench_design.md`` §6。純関数は直接、``compute_fit`` は in-memory の
store・埋め込み・重心を注入して確かめる。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.label_vocab import ANCHOR_LANDING_THRESHOLD_MID, ANCHOR_LANDING_THRESHOLD_NEAR  # noqa: E402
from core.workbench import fit, schema  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id, install, vec  # noqa: E402

OWNER = "user-a"
OTHER = "user-b"
D1, D2, D3, D4 = doc_id(1), doc_id(2), doc_id(3), doc_id(4)


@pytest.fixture(autouse=True)
def _reset_gate():
    fit.reset_daily_counter()
    yield
    fit.reset_daily_counter()


@pytest.fixture
def fake(monkeypatch):
    f = FakeStore()
    install(monkeypatch, f, [fit])
    return f


# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


class TestPure:
    def test_assign_uses_landing_thresholds(self):
        # 単位ベクトルどうしの cosine を閾値の上下に置く。
        near_node = vec(1, 0)
        docs = {
            "near": vec(1, 0),                       # cos = 1
            "mid": vec(ANCHOR_LANDING_THRESHOLD_MID + 0.01, (1 - (ANCHOR_LANDING_THRESHOLD_MID + 0.01) ** 2) ** 0.5),
            "far": vec(0, 1),                        # cos = 0
        }
        result = fit.assign_placements(docs, {"n1": near_node})
        assert result["method"] == schema.FIT_METHOD_ABSOLUTE  # 論文が少ないときは絶対の閾値
        out = {d: v[schema.NO_AXIS_KEY] for d, v in result["assignments"].items()}
        assert out["near"] == {"node_id": "n1", "nearness": schema.NEARNESS_NEAR}
        assert out["mid"] == {"node_id": "n1", "nearness": schema.NEARNESS_MID}
        assert out["far"] == {"node_id": None, "nearness": None}

    def test_thresholds_are_the_calibrated_landing_values(self):
        assert ANCHOR_LANDING_THRESHOLD_NEAR > ANCHOR_LANDING_THRESHOLD_MID
        src = (BACKEND / "core" / "workbench" / "fit.py").read_text(encoding="utf-8")
        assert "ANCHOR_LANDING_THRESHOLD_NEAR" in src and "ANCHOR_LANDING_THRESHOLD_MID" in src

    def test_assign_picks_nearest_node_deterministically(self):
        out = fit.assign_placements({"d": vec(1, 0)}, {"b": vec(1, 0), "a": vec(1, 0)})["assignments"]
        assert out["d"][schema.NO_AXIS_KEY]["node_id"] == "a"

    def test_assign_does_not_return_scores(self):
        result = fit.assign_placements({"d": vec(1, 0)}, {"n": vec(1, 0)})
        assert set(result) == {"method", "assignments"}
        assert set(result["assignments"]["d"][schema.NO_AXIS_KEY]) == {"node_id", "nearness"}

    def test_source_hash_changes_with_label_or_description(self):
        a = fit.node_source_hash({"label": "x", "description": "y"})
        assert a != fit.node_source_hash({"label": "x", "description": "z"})
        assert a != fit.node_source_hash({"label": "w", "description": "y"})
        assert a == fit.node_source_hash({"label": " x ", "description": "y"})

    def test_nodes_needing_embedding_only_changed(self):
        n1 = {"id": "n1", "label": "a", "description": ""}
        n2 = {"id": "n2", "label": "b", "description": ""}
        stored = {"n1": (fit.node_source_hash(n1), "[1]"), "n2": ("stale", "[1]")}
        n3 = {"id": "n3", "label": "c", "description": ""}
        assert [n["id"] for n in fit.nodes_needing_embedding([n1, n2, n3], stored)] == ["n2", "n3"]

    def test_scope_is_intersection_with_visible(self):
        frame = {"scope_mode": "selected", "scope_document_ids": [D1, D2]}
        assert fit.scope_documents(frame, [D2, D3]) == [D2]
        assert fit.scope_documents({"scope_mode": "all_visible"}, [D3, D1]) == sorted([D1, D3])

    def test_diff(self):
        prev = {"nodes": {"n": [D1]}, "overflow": [D2, D3]}
        cur = {"nodes": {"n": [D1, D2]}, "overflow": [D3, D4], "not_counted": []}
        d = fit.diff_fits(prev, cur)
        assert d == {"has_previous": True, "newly_placed": [D2], "newly_overflow": [D4], "moved": [], "facts": []}
        assert fit.diff_fits(None, cur)["has_previous"] is False

    def test_summary_without_vector_counts_only_self(self):
        rows = [
            {"document_id": D1, "source": "self", "status": "confirmed", "node_id": "n"},
            {"document_id": D2, "source": "vector", "status": "proposed", "node_id": None},
            {"document_id": D3, "source": "self", "status": "rejected", "node_id": None},
        ]
        s = fit.summarize_placements(rows, [D1, D2, D3, D4], include_vector=False)
        assert s["nodes"] == {"n": [D1]}
        assert s["overflow"] == [D3]
        assert s["not_counted"] == [D2, D4]


# ---------------------------------------------------------------------------
# compute_fit
# ---------------------------------------------------------------------------


def _setup(fake: FakeStore, scope=None):
    s = FakeSession()
    frame = fake.create_frame(s, owner_id=OWNER, title="枠", scope_mode="selected" if scope else "all_visible",
                              scope_document_ids=scope or [])
    region = fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="region", label="領域A")
    concept = fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="concept", label="概念B")
    fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="axis", label="軸")
    return s, frame, region, concept


def _embed_factory(calls):
    def _embed(texts, *, owner_id):
        calls.append(list(texts))
        return [vec(1, 0) if t.startswith("領域A") else vec(0, 1) for t in texts]
    return _embed


CENTROIDS = {D1: vec(1, 0), D2: vec(0, 1), D3: vec(-1, -1)}


def _centroid(_session, doc):
    return CENTROIDS.get(doc)


class TestComputeFit:
    def test_places_and_overflows_and_records(self, fake):
        s, frame, region, concept = _setup(fake)
        calls: list = []
        result = fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1, D2, D3, D4],
                                 daily_limit=5, embed=_embed_factory(calls), centroid=_centroid)
        assert result["available"] is True
        assert len(calls) == 1 and len(calls[0]) == 2  # 軸は埋め込まない・1 バッチ
        detail = result["fit"]["detail"]
        assert detail["nodes"] == {region["id"]: [D1], concept["id"]: [D2]}
        assert detail["overflow"] == [D3]
        assert detail["unmeasured"] == [D4]  # 重心が無い論文ははみ出しに数えない
        assert result["fit"]["placed_count"] == 2 and result["fit"]["overflow_count"] == 1
        assert result["diff"]["has_previous"] is False

    def test_other_owner_gets_none(self, fake):
        s, frame, *_ = _setup(fake)
        assert fit.compute_fit(s, owner_id=OTHER, frame_id=frame["id"], allowed_document_ids=[D1],
                               daily_limit=5, embed=_embed_factory([]), centroid=_centroid) is None

    def test_unreadable_documents_are_never_placed(self, fake):
        s, frame, *_ = _setup(fake, scope=[D1, D2])
        result = fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D2],
                                 daily_limit=5, embed=_embed_factory([]), centroid=_centroid)
        placed = {doc for docs in result["fit"]["detail"]["nodes"].values() for doc in docs}
        assert D1 not in placed and D1 not in result["fit"]["detail"]["overflow"]
        assert all(doc != D1 for (_f, doc, _axis) in fake.placements)

    def test_self_placement_is_not_moved_by_recompute(self, fake):
        s, frame, region, concept = _setup(fake)
        fake.set_self_placement(s, owner_id=OWNER, frame_id=frame["id"], document_id=D1, action="place",
                                node_id=concept["id"], allowed_document_ids=[D1])
        fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1, D2],
                        daily_limit=5, embed=_embed_factory([]), centroid=_centroid)
        row = fake.placements[(frame["id"], D1, schema.NO_AXIS_KEY)]
        assert row["source"] == "self" and row["node_id"] == concept["id"]

    def test_second_fit_reports_diff_and_skips_unchanged_embeddings(self, fake):
        s, frame, region, concept = _setup(fake)
        calls: list = []
        fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1, D2, D3],
                        daily_limit=5, embed=_embed_factory(calls), centroid=_centroid)
        # D3 を受ける新しい領域を足す。
        new = fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="region", label="領域C")
        calls2: list = []

        def _embed(texts, *, owner_id):
            calls2.append(list(texts))
            return [vec(-1, -1) for _ in texts]

        result = fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1, D2, D3],
                                 daily_limit=5, embed=_embed, centroid=_centroid)
        assert calls2 == [["領域C"]]  # 変わったノードだけ
        assert result["diff"]["newly_placed"] == [D3]
        assert result["fit"]["detail"]["nodes"][new["id"]] == [D3]
        assert result["frame_revision"] == fake.frames[frame["id"]]["revision"]

    def test_embedding_failure_is_reported_honestly(self, fake):
        s, frame, region, concept = _setup(fake)
        fake.set_self_placement(s, owner_id=OWNER, frame_id=frame["id"], document_id=D1, action="place",
                                node_id=region["id"], allowed_document_ids=[D1])

        def _boom(texts, *, owner_id):
            raise RuntimeError("provider down")

        result = fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1, D2, D3],
                                 daily_limit=5, embed=_boom, centroid=_centroid)
        assert result["available"] is False
        assert schema.FACT_EMBEDDING_FAILED in result["facts"]
        detail = result["fit"]["detail"]
        assert detail["nodes"] == {region["id"]: [D1]}
        assert detail["overflow"] == []  # 自動の対象をはみ出しに数えない
        assert detail["not_counted"] == [D2, D3]
        assert result["fit"]["overflow_count"] == 0

    def test_daily_limit_degrades_without_calling_embed(self, fake):
        s, frame, *_ = _setup(fake)
        calls: list = []
        result = fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1],
                                 daily_limit=0, embed=_embed_factory(calls), centroid=_centroid)
        assert calls == []
        assert result["available"] is False
        assert schema.FACT_EMBEDDING_LIMIT in result["facts"]

    def test_no_placeable_nodes(self, fake):
        s = FakeSession()
        frame = fake.create_frame(s, owner_id=OWNER, title="t")
        fake.create_node(s, owner_id=OWNER, frame_id=frame["id"], kind="axis", label="軸")
        result = fit.compute_fit(s, owner_id=OWNER, frame_id=frame["id"], allowed_document_ids=[D1],
                                 daily_limit=5, embed=_embed_factory([]), centroid=_centroid)
        assert result["available"] is False
        assert schema.FACT_NO_PLACEABLE_NODES in result["facts"]

    def test_embedding_uses_registered_feature(self):
        from core.llm_usage.schema import KNOWN_FEATURES

        assert fit.FEATURE_WORKBENCH_FIT == "embedding:workbench_fit"
        assert fit.FEATURE_WORKBENCH_FIT in KNOWN_FEATURES
        src = (BACKEND / "core" / "workbench" / "fit.py").read_text(encoding="utf-8")
        assert "embed_with_context(texts, feature=FEATURE_WORKBENCH_FIT" in src
