"""保存済み理論操作グラフと解析の生成ログを読む経路の大きさの規律（IK-1207）。

実測（2026-11-26）: 辺 62,753 本のグラフを持つ論文で、グラフレビューを開くだけで api-server
（7.6GB）がメモリ不足で落ちた。原因は 3 つ:

1. 辺の大半が「同じ工程の重複 step から同じ受け手への辺」で、読み手がそれを全部載せていた。
2. 解析の生成ログ（``document_analysis_artifacts``）を全 stage 丸ごと読み、理論操作グラフの
   生成ログ（1 本で 219MB）まで Python に載せていた（教材一覧も同じ）。
3. 論文層がノードごとに導出チェーン全体の手順を複製していた。

ここでは「辺が数万本の合成グラフでも、読み出した辺と応答が上限以下に収まる」こと、
「生成ログは必要な stage だけを SQL 側で絞って読む」ことを構造的に固定する。
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "api"))

from core import component_graph_read as cgr  # noqa: E402
from core.document_pipeline import persistence  # noqa: E402


# ---------------------------------------------------------------------------
# 合成グラフ: 同じ 3 工程を COPIES 回繰り返し、辺は旧規則（全対全）で張ってある
# ---------------------------------------------------------------------------

COPIES = 120
_PATTERN = [
    ("define_metric", [], ["eq_metric"]),
    ("linearize_field_equation", ["eq_metric"], ["eq_linear"]),
    ("solve_mode_equation", ["eq_linear", "eq_metric"], ["eq_solution"]),
    ("derive_observable", ["eq_solution", "eq_metric"], ["eq_observable"]),
]


def _synthetic_graph() -> dict:
    nodes = [
        {"component_id": "theory_op_0001", "graph_layer": "main", "label": "Theory basis"},
    ]
    counter = 0
    for _ in range(COPIES):
        for operation, inputs, outputs in _PATTERN:
            counter += 1
            nodes.append({
                "component_id": f"eq_op_{counter:04d}",
                "graph_layer": "equation_detail",
                "operation": operation,
                "input_equation_ids": inputs,
                "output_equation_ids": outputs,
                "input_claim_ids": [],
                "required_claim_ids": [],
                "output_claim_ids": [],
                "parent_component_id": "theory_op_0001",
            })
    detail = nodes[1:]
    edges = []
    for j, target in enumerate(detail):
        for source in detail[:j]:
            overlap = [eq for eq in source["output_equation_ids"] if eq in target["input_equation_ids"]]
            if not overlap:
                continue
            edges.append({
                "edge_id": f"eq_edge_{len(edges) + 1:05d}",
                "source_component_id": source["component_id"],
                "target_component_id": target["component_id"],
                "edge_type": target["operation"].split("_")[0] + "s",
                "relation": target["operation"].split("_")[0] + "s",
                "evidence": {
                    "evidence_equation_ids": overlap,
                    "evidence_claim_ids": [f"synth_claim_{k:04d}" for k in range(12)],
                },
            })
    edges.append({
        "edge_id": "main_edge_1",
        "source_component_id": "theory_op_0001",
        "target_component_id": "theory_op_0001",
        "edge_type": "defines",
    })
    return {"document_id": "doc-1", "nodes": nodes, "edges": edges}


#: 合成グラフの辺の上限（ノード数の定数倍）。全対全なら数万本になる。
def _edge_bound(graph: dict) -> int:
    return 4 * len(graph["nodes"])


class _Row(tuple):
    pass


class _StreamingSession:
    """head クエリと辺のストリームを返す fake（実 DB の 2 段読みと同じ形）。"""

    def __init__(self, graph: dict) -> None:
        self.graph = graph
        self.sql: list[str] = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.sql.append(sql)
        head = {k: v for k, v in self.graph.items() if k != "edges"}
        assert "jsonb_array_elements" not in sql
        return _Result([(head, "array", [], None)])

    def connection(self):
        return _Connection(self)

    def rollback(self):
        pass

    def close(self):
        pass


class _Connection:
    def __init__(self, session: _StreamingSession) -> None:
        self.session = session

    def execution_options(self, **kwargs):
        assert kwargs.get("stream_results") is True
        return self

    def execute(self, statement, params=None):
        sql = str(statement)
        self.session.sql.append(sql)
        assert "jsonb_array_elements" in sql
        # psycopg2 と同じく辺を 1 行ずつ返す（json 文字列でも dict でも読む）。
        return iter([(json.dumps(edge),) for edge in self.session.graph["edges"]])


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class TestStoredGraphReadIsBounded:
    def test_synthetic_graph_has_tens_of_thousands_of_edges(self):
        graph = _synthetic_graph()
        assert len(graph["edges"]) > 20_000

    def test_streaming_read_keeps_edges_under_bound(self):
        graph = _synthetic_graph()
        session = _StreamingSession(graph)
        loaded = cgr.load_latest_component_graph("doc-1", session)
        assert len(loaded["edges"]) <= _edge_bound(graph)
        assert loaded[cgr.EDGE_FOLDING_KEY] == {"folded": True}
        # 主グラフの辺（詳細 step でない端点）は触らない。
        assert any(e["edge_id"] == "main_edge_1" for e in loaded["edges"])
        # 辺は DB 側で展開して流し読む（本体のクエリは辺を含まない）。
        assert any("graph_json - 'edges'" in sql for sql in session.sql)

    def test_streaming_and_whole_read_fold_identically(self):
        graph = _synthetic_graph()
        streamed = cgr.load_latest_component_graph("doc-1", _StreamingSession(graph))
        whole = cgr.fold_graph_edges(dict(graph))
        assert [e["edge_id"] for e in streamed["edges"]] == [e["edge_id"] for e in whole["edges"]]

    def test_every_consumed_equation_still_has_an_incoming_edge(self):
        """畳んでも受け渡しの事実は落ちない（P4）。"""
        graph = _synthetic_graph()
        kept = cgr.fold_graph_edges(dict(graph))["edges"]
        detail = [n for n in graph["nodes"] if n["component_id"].startswith("eq_op_")]
        carried: dict[str, set] = {}
        for edge in kept:
            carried.setdefault(edge["target_component_id"], set()).update(
                edge.get("evidence", {}).get("evidence_equation_ids", [])
            )
        for j, target in enumerate(detail):
            produced = {eq for n in detail[:j] for eq in n["output_equation_ids"]}
            needed = set(target["input_equation_ids"]) & produced
            assert needed <= carried.get(target["component_id"], set())

    def test_component_graph_response_is_bounded_and_says_it_folded(self, monkeypatch):
        import routes.theory_components as tc

        graph = _synthetic_graph()
        monkeypatch.setattr(tc, "_ensure_document_viewable", lambda *a, **k: None)
        monkeypatch.setattr(tc, "_components_for_document", lambda doc: [])
        monkeypatch.setattr(tc, "_pg_session", lambda: _StreamingSession(graph))
        monkeypatch.setattr(tc, "_mask_node_equation_ids", lambda doc, g: None)
        monkeypatch.setattr(tc, "_build_graph_reference_index", lambda doc, g, *a: {})
        monkeypatch.setattr(tc, "_graph_analysis_degradation", lambda doc: None)
        response = tc.get_component_graph("doc-1", current_user={"id": "u", "role": "SYSTEM_ADMIN"})
        assert len(response.edges) <= _edge_bound(graph)
        assert response.edge_folding_fact == cgr.FACT_EDGES_FOLDED
        body = response.model_dump_json()
        # 全対全（2 万本超）なら数 MB を超える。上限はノード数に比例。
        assert len(body.encode()) < 2_000_000
        # 事実文に数を書かない（GR3 / PL4）。
        assert not any(ch.isdigit() for ch in cgr.FACT_EDGES_FOLDED)

    def test_unfolded_graph_carries_no_fact(self):
        graph = {"nodes": [{"component_id": "eq_op_0001"}], "edges": []}
        loaded = cgr.fold_graph_edges(graph)
        assert cgr.EDGE_FOLDING_KEY not in loaded


# ---------------------------------------------------------------------------
# 生成ログは必要な stage だけを SQL 側で読む
# ---------------------------------------------------------------------------


class _ArtifactSession:
    def __init__(self) -> None:
        self.sql: list[tuple[str, dict]] = []

    def execute(self, statement, params=None):
        self.sql.append((str(statement), dict(params or {})))
        return self

    def fetchall(self):
        return []


class TestArtifactStageFilter:
    def test_default_reads_all_stages(self):
        session = _ArtifactSession()
        persistence.load_run_artifacts(session, ["00000000-0000-0000-0000-000000000001"])
        sql, _ = session.sql[0]
        assert "stage IN" not in sql and "stage NOT IN" not in sql

    def test_stages_filter_is_in_sql(self):
        session = _ArtifactSession()
        persistence.load_run_artifacts(
            session, ["00000000-0000-0000-0000-000000000001"], stages=("document_structure",)
        )
        sql, params = session.sql[0]
        assert "stage IN" in sql
        assert "document_structure" in params.values()

    def test_exclude_stages_is_in_sql(self):
        session = _ArtifactSession()
        persistence.load_run_artifacts(
            session, ["00000000-0000-0000-0000-000000000001"], exclude_stages=persistence.GRAPH_LOG_STAGES
        )
        sql, params = session.sql[0]
        assert "stage NOT IN" in sql
        assert "component_graph" in params.values()

    def test_empty_stages_issue_no_sql(self):
        session = _ArtifactSession()
        assert persistence.load_run_artifacts(
            session, ["00000000-0000-0000-0000-000000000001"], stages=()
        ) == {}
        assert session.sql == []

    def test_legacy_blob_is_filtered_too(self, monkeypatch):
        class _RunSession:
            def execute(self, statement, params=None):
                return self

            def fetchall(self):
                return [(
                    "doc-1", "run-1",
                    {"_artifacts": {"component_graph": {"edges": [1]}, "document_structure": {"blocks": []}}},
                    "completed", "",
                )]

        monkeypatch.setattr(persistence, "load_run_artifacts", lambda *a, **k: {})
        out = persistence.resolve_artifact_runs(_RunSession(), ["doc-1"], stages=("document_structure",))
        assert set(out["doc-1"]["stage_outputs"]["_artifacts"]) == {"document_structure"}

    def test_display_readers_skip_the_graph_log_by_default(self, monkeypatch):
        from core.deliberation import refs

        captured: dict = {}

        def _fake(document_id, **kwargs):
            captured.update(kwargs)
            return {}

        monkeypatch.setattr(persistence, "document_run_artifacts", _fake)
        refs.document_run_artifacts("doc-1")
        assert captured["exclude_stages"] == persistence.GRAPH_LOG_STAGES


def _function_source(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"{name} not found in {path}")


class TestReadersDoNotLoadWholeGraphOrLog:
    def test_list_materials_reads_only_document_structure(self):
        body = _function_source(BACKEND / "api/routes/admin.py", "list_materials")
        assert 'stages=("document_structure",)' in body

    @pytest.mark.parametrize(
        "path, name",
        [
            ("api/routes/theory_components.py", "_stored_component_graph"),
            ("core/deliberation/graph_dialogue.py", "load_latest_graph"),
            ("core/personal_graph/queries.py", "fetch_component_graph"),
            ("core/deliberation/context_lens.py", "_load_component_graph"),
            ("core/document_pipeline/persistence.py", "load_stored_component_graph_json"),
        ],
    )
    def test_graph_readers_use_the_folding_loader(self, path, name):
        body = _function_source(BACKEND / path, name)
        assert "load_latest_component_graph" in body
        assert "SELECT graph_json" not in body

    def test_paper_layer_reads_artifacts_once(self):
        body = _function_source(BACKEND / "api/routes/theory_components.py", "build_paper_layer_for_document")
        assert body.count("document_run_artifacts(") == 1


class TestPaperLayerChainsAreNotDuplicatedPerNode:
    def test_steps_live_in_derivation_chains_once(self):
        from core.graph_paper_layer import build_paper_layer

        steps = [{"step_id": f"s{i}", "operation": "derive_x", "input_equation_ids": [], "output_equation_ids": []}
                 for i in range(30)]
        nodes = [{"component_id": f"eq_op_{i:04d}", "graph_layer": "equation_detail",
                  "linked_derivation_ids": ["der_1"]} for i in range(1, 201)]
        artifacts = {"derivation_chain": {"chains": [{"derivation_id": "der_1", "steps": steps}]}}
        out = build_paper_layer({"document_id": "doc-1", "nodes": nodes, "edges": []}, artifacts)
        assert len(out["derivation_chains"]["der_1"]["steps"]) == 30
        for node in out["nodes"].values():
            for item in node["derivations"]:
                assert "steps" not in item
        # 200 ノード × 30 手順を複製しない。
        assert len(json.dumps(out, ensure_ascii=False).encode()) < 200_000
