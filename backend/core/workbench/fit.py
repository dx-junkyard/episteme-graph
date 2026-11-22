"""作業台の当てはまりの計算（LLM を呼ばない。設計書 §6）。

1. 範囲の論文 = 枠の ``scope_mode`` と ``allowed_document_ids``（**必須キーワード引数**）の積。
2. 変わったノード（``embedding_source_hash`` 不一致・未作成）だけ 1 バッチで埋め込む
   （``core/llm_worker/embedding.py::embed_with_context``・feature ``embedding:workbench_fit``・
   本人キーの日次 CostGate）。
3. 論文ごとに重心（``ranking.document_centroid``）とノードの cosine を取り、最も近い
   領域・概念に置く。閾値は論文テキスト × アンカーの校正値
   （``label_vocab.ANCHOR_LANDING_THRESHOLD_NEAR/MID``）。届かなければはみ出し。
4. 本人が置いた行（source='self'）は動かさない。
5. 記録を 1 行追記し、前回の記録との差（新しく置けた・新しくはみ出した論文）を返す。

埋め込みが作れないとき（上限・障害・置けるノードなし）は ``available: False`` と事実文を返し、
**本人が置いた分だけ**の記録にする（自動の対象だった論文をはみ出しに数えない =
``failure-reported-as-success`` の回避）。

純計算（ハッシュ・割り当て・数え上げ・差分）は DB なしでテストできる純関数に分けてある。
"""

from __future__ import annotations

import hashlib
import logging
import math
from typing import Any, Callable, Iterable, Mapping, Sequence

from core.label_vocab import ANCHOR_LANDING_THRESHOLD_MID, ANCHOR_LANDING_THRESHOLD_NEAR
from core.llm_worker.cost_gate import CostGate, today_str
from core.workbench import schema, store

logger = logging.getLogger(__name__)

FEATURE_WORKBENCH_FIT = "embedding:workbench_fit"

#: 日次上限のカウンタ（プロセス内・本人キー）。1 回の計算で埋め込みを作るときだけ 1 消費する。
_gate = CostGate()


def reset_daily_counter() -> None:
    """テスト用（日次カウンタを空にする）。"""
    _gate.daily_counts.clear()
    _gate.session_counts.clear()


# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


def node_embed_text(node: Mapping[str, Any]) -> str:
    """ノードの埋め込みに渡すテキスト（題 + 説明）。"""
    label = " ".join(str(node.get("label") or "").split())
    description = " ".join(str(node.get("description") or "").split())
    return (label + ("\n" + description if description else "")).strip()[: schema.MAX_NODE_EMBED_TEXT_CHARS]


def node_source_hash(node: Mapping[str, Any]) -> str:
    return hashlib.sha256(node_embed_text(node).encode("utf-8")).hexdigest()


def parse_vector(raw: Any) -> list[float] | None:
    """pgvector の値（リスト / ``"[0.1,0.2]"`` 文字列）を ``list[float]`` へ。解釈できなければ ``None``。"""
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        values: Iterable[Any] = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not (text.startswith("[") and text.endswith("]")):
            return None
        body = text[1:-1].strip()
        if not body:
            return None
        values = body.split(",")
    else:
        return None
    out: list[float] = []
    for value in values:
        try:
            out.append(float(value))
        except (TypeError, ValueError):
            return None
    return out or None


def cosine(left: Sequence[float], right: Sequence[float]) -> float | None:
    if not left or not right or len(left) != len(right):
        return None
    dot = sum(a * b for a, b in zip(left, right))
    ln = math.sqrt(sum(a * a for a in left))
    rn = math.sqrt(sum(b * b for b in right))
    if ln <= 0.0 or rn <= 0.0:
        return None
    return dot / (ln * rn)


def scope_documents(frame: Mapping[str, Any], allowed_document_ids: Iterable[Any]) -> list[str]:
    """範囲の論文 = scope と読める論文の積（WB3）。"""
    allowed = set(store.allowed_set(allowed_document_ids))
    if frame.get("scope_mode") == schema.SCOPE_SELECTED:
        selected = set(store.allowed_set(frame.get("scope_document_ids") or []))
        return sorted(selected & allowed)
    return sorted(allowed)


def nodes_needing_embedding(
    nodes: Sequence[Mapping[str, Any]],
    stored: Mapping[str, tuple[str, Any]],
) -> list[Mapping[str, Any]]:
    """置けるノードのうち、埋め込みが無いか題・説明が変わったものだけ。"""
    out = []
    for node in nodes:
        nid = str(node.get("id") or "")
        current = stored.get(nid)
        if current is None or current[0] != node_source_hash(node):
            out.append(node)
    return out


def assign_placements(
    document_vectors: Mapping[str, Sequence[float]],
    node_vectors: Mapping[str, Sequence[float]],
    *,
    near: float = ANCHOR_LANDING_THRESHOLD_NEAR,
    mid: float = ANCHOR_LANDING_THRESHOLD_MID,
) -> dict[str, dict]:
    """論文ごとに最も近いノードを選び、閾値に届けば置く（``{doc: {node_id, nearness}}``）。

    届かない論文は ``node_id=None`` / ``nearness=None``（はみ出し）。同点は node_id の辞書順で
    決定論的に選ぶ。cosine の値は返さない（数は本人に見せるが、内部の類似度は出さない）。
    """
    out: dict[str, dict] = {}
    ordered_nodes = sorted(node_vectors.items())
    for doc in sorted(document_vectors):
        vector = document_vectors[doc]
        best_node: str | None = None
        best_score: float | None = None
        for node_id, node_vector in ordered_nodes:
            score = cosine(vector, node_vector)
            if score is None:
                continue
            if best_score is None or score > best_score:
                best_node, best_score = node_id, score
        if best_score is not None and best_score >= near:
            out[doc] = {"node_id": best_node, "nearness": schema.NEARNESS_NEAR}
        elif best_score is not None and best_score >= mid:
            out[doc] = {"node_id": best_node, "nearness": schema.NEARNESS_MID}
        else:
            out[doc] = {"node_id": None, "nearness": None}
    return out


def summarize_placements(
    placements: Sequence[Mapping[str, Any]],
    scope_docs: Sequence[str],
    *,
    include_vector: bool,
) -> dict:
    """置き方の行から記録の detail を作る。

    - 本人の行（self）は常に数える（node あり = 置けた / node なし = はみ出し）。
    - 自動の行（vector）は ``include_vector`` のときだけ数える。
    - 範囲にあって数えなかった論文は ``not_counted``（置けた・はみ出しのどちらにも数えない）。
    """
    scope = set(scope_docs)
    nodes: dict[str, list[str]] = {}
    overflow: list[str] = []
    self_docs: list[str] = []
    counted: set[str] = set()
    for row in placements:
        doc = str(row.get("document_id") or "")
        if doc not in scope:
            continue
        source = row.get("source")
        if source == schema.PLACEMENT_SOURCE_SELF:
            self_docs.append(doc)
        elif not include_vector:
            continue
        if source == schema.PLACEMENT_SOURCE_VECTOR and row.get("status") != schema.PLACEMENT_STATUS_PROPOSED:
            continue
        node_id = row.get("node_id")
        if source == schema.PLACEMENT_SOURCE_SELF and row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
            node_id = None
        if node_id:
            nodes.setdefault(str(node_id), []).append(doc)
        else:
            overflow.append(doc)
        counted.add(doc)
    return {
        "nodes": {k: sorted(v) for k, v in sorted(nodes.items())},
        "overflow": sorted(overflow),
        "self_document_ids": sorted(self_docs),
        "not_counted": sorted(scope - counted),
    }


def placed_document_ids(detail: Mapping[str, Any] | None) -> set[str]:
    out: set[str] = set()
    for docs in ((detail or {}).get("nodes") or {}).values():
        out.update(str(d) for d in docs or [])
    return out


def overflow_document_ids(detail: Mapping[str, Any] | None) -> set[str]:
    return {str(d) for d in ((detail or {}).get("overflow") or [])}


def diff_fits(previous: Mapping[str, Any] | None, current: Mapping[str, Any]) -> dict:
    """前回の記録との差。前回が無ければ差は空（比べる相手が無いことは ``has_previous`` で示す）。

    - ``newly_placed``: 今回置けて、前回は置けていなかった論文（前回はみ出し・未計測を含む）
    - ``newly_overflow``: 今回はみ出して、前回ははみ出していなかった論文
    今回数えなかった論文（``not_counted``）は差に入れない（失敗を変化として報告しない）。
    """
    if previous is None:
        return {"has_previous": False, "newly_placed": [], "newly_overflow": []}
    prev_placed = placed_document_ids(previous)
    prev_overflow = overflow_document_ids(previous)
    cur_placed = placed_document_ids(current)
    cur_overflow = overflow_document_ids(current)
    return {
        "has_previous": True,
        "newly_placed": sorted(cur_placed - prev_placed),
        "newly_overflow": sorted(cur_overflow - prev_overflow),
    }


# ---------------------------------------------------------------------------
# 計算本体（DB・埋め込みは注入できる）
# ---------------------------------------------------------------------------


def _default_embed(texts: list[str], *, owner_id: str) -> list[list[float]]:
    from core.llm_worker.embedding import embed_with_context

    return embed_with_context(texts, feature=FEATURE_WORKBENCH_FIT, user_id=owner_id)


def _default_centroid(session: Any, document_id: str) -> list[float] | None:
    from core.paper_discovery.ranking import document_centroid

    return document_centroid(session, document_id)


def compute_fit(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    allowed_document_ids: Iterable[Any],
    daily_limit: int,
    embed: Callable[..., list[list[float]]] | None = None,
    centroid: Callable[[Any, str], list[float] | None] | None = None,
) -> dict | None:
    """当てはまりを計算して記録を 1 行足し、結果を返す。他人の枠は ``None``。

    commit は呼び出し側。戻り値のキー: ``available`` / ``facts`` / ``fit``（追記した記録）/
    ``previous_fit`` / ``diff`` / ``frame_revision``。
    """
    embed = embed or _default_embed
    centroid = centroid or _default_centroid
    frame = store.get_frame(session, owner_id=owner_id, frame_id=frame_id)
    if frame is None:
        return None
    allowed = store.allowed_set(allowed_document_ids)
    scope_docs = scope_documents(frame, allowed)
    revision = int(frame.get("revision") or 0)
    facts: list[str] = []

    nodes = [
        n
        for n in store.list_nodes(session, owner_id=owner_id, frame_id=frame["id"], include_retired=False)
        if n.get("kind") in schema.PLACEABLE_NODE_KINDS
    ]
    previous = store.list_fits(session, owner_id=owner_id, frame_id=frame["id"], limit=1)
    previous_fit = previous[0] if previous else None

    available = True
    if not scope_docs:
        facts.append(schema.FACT_NO_DOCUMENTS)
    if not nodes:
        available = False
        facts.append(schema.FACT_NO_PLACEABLE_NODES)

    node_vectors: dict[str, list[float]] = {}
    if available and scope_docs:
        stored = store.load_node_embeddings(session, owner_id=owner_id, frame_id=frame["id"])
        pending = nodes_needing_embedding(nodes, stored)[: schema.MAX_NODES_PER_EMBED_BATCH]
        if pending:
            if not _gate.check_and_count(daily_limit=int(daily_limit), daily_key=(today_str(), str(owner_id))):
                available = False
                facts.append(schema.FACT_EMBEDDING_LIMIT)
            else:
                try:
                    vectors = embed([node_embed_text(n) for n in pending], owner_id=str(owner_id))
                    if len(vectors or []) != len(pending):
                        raise ValueError("embedding count mismatch")
                except Exception:  # noqa: BLE001 — 障害は事実文で正直に縮退する
                    logger.warning("workbench fit: embedding failed", exc_info=True)
                    available = False
                    facts.append(schema.FACT_EMBEDDING_FAILED)
                else:
                    updates = {
                        str(n["id"]): (list(v), node_source_hash(n)) for n, v in zip(pending, vectors)
                    }
                    store.set_node_embeddings(session, owner_id=owner_id, frame_id=frame["id"], embeddings=updates)
                    for nid, (vec, _h) in updates.items():
                        node_vectors[nid] = vec
        if available:
            for nid, (_hash, raw) in stored.items():
                if nid in node_vectors:
                    continue
                if any(str(n["id"]) == nid and node_source_hash(n) == _hash for n in nodes):
                    vec = parse_vector(raw)
                    if vec:
                        node_vectors[nid] = vec
            if not node_vectors:
                available = False
                facts.append(schema.FACT_EMBEDDING_FAILED)

    placements = store.list_placements(
        session, owner_id=owner_id, frame_id=frame["id"], allowed_document_ids=allowed
    )
    self_docs = {
        str(p["document_id"]) for p in placements if p.get("source") == schema.PLACEMENT_SOURCE_SELF
    }

    unmeasured: list[str] = []
    if available and scope_docs:
        doc_vectors: dict[str, list[float]] = {}
        for doc in scope_docs:
            if doc in self_docs:
                continue
            try:
                vec = centroid(session, doc)
            except Exception:  # noqa: BLE001
                logger.debug("workbench fit: centroid unavailable for %s", doc, exc_info=True)
                vec = None
            if vec:
                doc_vectors[doc] = list(vec)
            else:
                unmeasured.append(doc)
        assigned = assign_placements(doc_vectors, node_vectors)
        store.upsert_vector_placements(
            session,
            owner_id=owner_id,
            frame_id=frame["id"],
            rows=[{"document_id": d, **v} for d, v in assigned.items()],
            allowed_document_ids=allowed,
            frame_revision=revision,
        )
        if unmeasured:
            facts.append(schema.FACT_UNMEASURED_DOCUMENTS)
        placements = store.list_placements(
            session, owner_id=owner_id, frame_id=frame["id"], allowed_document_ids=allowed
        )
        # 解析未了で今回測れなかった論文の自動の行は、今回の数に入れない。
        counted_rows = [
            p
            for p in placements
            if p.get("source") == schema.PLACEMENT_SOURCE_SELF or str(p.get("document_id")) in assigned
        ]
    else:
        counted_rows = placements

    detail = summarize_placements(counted_rows, scope_docs, include_vector=available)
    detail["available"] = bool(available)
    detail["unmeasured"] = sorted(unmeasured)
    detail["facts"] = list(facts)
    placed_count = sum(len(v) for v in detail["nodes"].values())
    overflow_count = len(detail["overflow"])
    fit = store.append_fit(
        session,
        owner_id=owner_id,
        frame_id=frame["id"],
        frame_revision=revision,
        placed_count=placed_count,
        overflow_count=overflow_count,
        detail=detail,
    )
    diff = diff_fits(previous_fit.get("detail") if previous_fit else None, detail)
    return {
        "available": bool(available),
        "facts": facts,
        "fit": fit,
        "previous_fit": previous_fit,
        "diff": diff,
        "frame_revision": revision,
    }


__all__ = [
    "FEATURE_WORKBENCH_FIT",
    "assign_placements",
    "compute_fit",
    "cosine",
    "diff_fits",
    "node_embed_text",
    "node_source_hash",
    "nodes_needing_embedding",
    "overflow_document_ids",
    "parse_vector",
    "placed_document_ids",
    "reset_daily_counter",
    "scope_documents",
    "summarize_placements",
]
