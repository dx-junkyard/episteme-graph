"""保存済み理論操作グラフ（``theory_component_graphs.graph_json``）の読み出しの正本（IK-1207）。

式の多い論文では保存行が数十メガバイト（辺 6 万本）になり、``SELECT graph_json`` で丸ごと
Python に載せると 1 回で約 0.5 GB、正規化・応答の組み立てでその数倍を使って api-server を
落とした。辺の大半は「同じ工程の重複 step から同じ受け手への辺」で、
``episteme_graph.agents.component_graph.edge_folding`` の規則で畳める（構築時の新しい規則と
同じ意味。畳んでも受け渡しの事実は落ちない）。

この関数は

1. 辺を除いた本体（ノード等）を 1 回読み、
2. 辺は DB 側で ``jsonb_array_elements`` に展開して **1 本ずつ流しながら** 畳む

ので、Python に載るのは残す辺だけになる。畳んだ事実は ``graph["edge_folding"]``
（``{"folded": bool}``。本数は載せない — GR3 / PL4）で読み手に渡す。行が無い・JSON でない
ときは ``{}``。

FastAPI 非 import。SQL は読み取りのみ。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text as sa_text

from episteme_graph.agents.component_graph.edge_folding import (
    detail_node_order,
    fold_stored_graph_edges,
    node_step_signature,
)

logger = logging.getLogger(__name__)

#: 応答・読み手に付ける「畳んだ」事実のキー。
EDGE_FOLDING_KEY = "edge_folding"

#: 畳んだときに読み手が出す事実文（数を書かない）。
FACT_EDGES_FOLDED = (
    "同じ工程が導出の中で繰り返し現れるため、同じ受け渡しを表す線は、"
    "受け手にいちばん近い工程からの線だけにまとめて表示しています。"
)

_HEAD_SQL = """
    SELECT graph_json - 'edges' AS head,
           jsonb_typeof(graph_json -> 'edges') AS edges_type,
           validation_results,
           updated_at
    FROM theory_component_graphs
    WHERE document_id = :document_id
    ORDER BY updated_at DESC
    LIMIT 1
"""

_EDGES_SQL = """
    SELECT e.value
    FROM (
        SELECT graph_json
        FROM theory_component_graphs
        WHERE document_id = :document_id
        ORDER BY updated_at DESC
        LIMIT 1
    ) AS t
    CROSS JOIN LATERAL jsonb_array_elements(t.graph_json -> 'edges') WITH ORDINALITY AS e(value, ord)
    ORDER BY e.ord
"""


def _json(value: Any) -> Any:
    if isinstance(value, (str, bytes, bytearray)):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return None
    return value


def fold_graph_edges(graph: dict) -> dict:
    """既に丸ごと読んだグラフ dict の辺を畳む（読み出し経路を通らない読み手向け）。"""
    if not isinstance(graph, dict) or not isinstance(graph.get("edges"), list):
        return graph
    kept, folded = fold_stored_graph_edges(graph.get("nodes") or [], graph["edges"])
    if folded:
        graph = dict(graph)
        graph["edges"] = list(kept)
        graph[EDGE_FOLDING_KEY] = {"folded": True}
    return graph


class _StreamingFolder:
    """辺を 1 本ずつ受け取り、残す辺だけを保持する（``fold_duplicate_producer_edges`` と同じ意味）。"""

    def __init__(self, nodes: list) -> None:
        self.signature_of: dict[str, tuple] = {}
        self.order_of: dict[str, int] = {}
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("component_id") or node.get("id") or "")
            order = detail_node_order(node_id)
            if order is None:
                continue
            self.signature_of[node_id] = node_step_signature(node)
            self.order_of[node_id] = order
        self._passthrough: list[tuple[int, dict]] = []
        self._best: dict[tuple, tuple[int, int, dict]] = {}
        self._index = 0
        self.folded = 0

    def add(self, edge: Any) -> None:
        edge = _json(edge)
        if not isinstance(edge, dict):
            return
        index = self._index
        self._index += 1
        src = str(edge.get("source_component_id") or edge.get("source") or edge.get("from") or "")
        tgt = str(edge.get("target_component_id") or edge.get("target") or edge.get("to") or "")
        if src not in self.signature_of or tgt not in self.signature_of:
            self._passthrough.append((index, edge))
            return
        key = (tgt, str(edge.get("edge_type") or edge.get("relation") or ""), self.signature_of[src])
        rank = self.order_of[src]
        current = self._best.get(key)
        if current is None:
            self._best[key] = (rank, index, edge)
        else:
            self.folded += 1
            if rank > current[0]:
                self._best[key] = (rank, index, edge)

    def edges(self) -> list[dict]:
        merged = self._passthrough + [(index, edge) for _, index, edge in self._best.values()]
        merged.sort(key=lambda pair: pair[0])
        return [edge for _, edge in merged]


def load_latest_component_graph(document_id: str, session: Any) -> dict:
    """最新の保存済みグラフを、辺を畳みながら読む。

    Returns:
        ``graph_json`` の dict（``edges`` は畳んだ後）。``validation_results`` が本体に
        無ければ列の値を補い、``graph_updated_at``（ISO 文字列）を付ける。畳んだときだけ
        ``edge_folding = {"folded": True}`` を付ける。行が無ければ ``{}``。
    """
    params = {"document_id": document_id}
    try:
        head_row = session.execute(sa_text(_HEAD_SQL), params).fetchone()
    except Exception:
        logger.debug("component_graph_read: head query failed for %s", document_id, exc_info=True)
        try:
            session.rollback()
        except Exception:  # pragma: no cover - fake session 防御
            pass
        return _load_whole(document_id, session)
    if not head_row:
        return {}
    try:
        head_width = len(head_row)
    except TypeError:  # pragma: no cover - 防御的
        head_width = 0
    if head_width < 4:
        # 列構成の違う行（テストの fake session 等）は丸ごと読んだ行として扱う。
        return _graph_from_whole_row(head_row)
    graph = _json(head_row[0])
    if not isinstance(graph, dict):
        return {}
    graph = dict(graph)
    if "validation_results" not in graph:
        validation = _json(head_row[2])
        graph["validation_results"] = validation if isinstance(validation, list) else []
    updated_at = head_row[3]
    if updated_at is not None:
        graph["graph_updated_at"] = (
            updated_at.isoformat() if hasattr(updated_at, "isoformat") else str(updated_at)
        )
    if head_row[1] != "array":
        return graph

    folder = _StreamingFolder(graph.get("nodes") if isinstance(graph.get("nodes"), list) else [])
    try:
        connection = session.connection().execution_options(stream_results=True, yield_per=500)
        for row in connection.execute(sa_text(_EDGES_SQL), params):
            folder.add(row[0])
    except Exception:
        logger.debug("component_graph_read: edge stream failed for %s", document_id, exc_info=True)
        try:
            session.rollback()
        except Exception:  # pragma: no cover
            pass
        whole = _load_whole(document_id, session)
        if whole:
            whole.setdefault("graph_updated_at", graph.get("graph_updated_at"))
        return whole
    graph["edges"] = folder.edges()
    if folder.folded:
        graph[EDGE_FOLDING_KEY] = {"folded": True}
    return graph


def _load_whole(document_id: str, session: Any) -> dict:
    """ストリームが使えない環境（fake session 等）の縮退: 丸ごと読んでから畳む。"""
    try:
        row = session.execute(
            sa_text(
                """
                SELECT graph_json, validation_results, updated_at
                FROM theory_component_graphs
                WHERE document_id = :document_id
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ),
            {"document_id": document_id},
        ).fetchone()
    except Exception:
        logger.debug("component_graph_read: whole read failed for %s", document_id, exc_info=True)
        return {}
    if not row:
        return {}
    return _graph_from_whole_row(row)


def _graph_from_whole_row(row: Any) -> dict:
    graph = _json(row[0])
    if not isinstance(graph, dict):
        return {}
    graph = dict(graph)
    if "validation_results" not in graph:
        validation = _json(row[1]) if len(row) > 1 else None
        graph["validation_results"] = validation if isinstance(validation, list) else []
    if len(row) > 2 and row[2] is not None:
        graph["graph_updated_at"] = row[2].isoformat() if hasattr(row[2], "isoformat") else str(row[2])
    return fold_graph_edges(graph)
