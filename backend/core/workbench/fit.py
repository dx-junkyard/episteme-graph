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
import re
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


def node_axis_keys(nodes: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """置けるノードごとに、属する軸（祖先のうち最も近い軸ノード）の id を返す。

    祖先に軸が無いノードは :data:`schema.NO_AXIS_KEY`。循環・退いた祖先は辿り止める。
    """
    by_id = {str(n.get("id")): n for n in nodes if n.get("id")}
    out: dict[str, str] = {}
    for node in nodes:
        if node.get("kind") not in schema.PLACEABLE_NODE_KINDS:
            continue
        nid = str(node.get("id") or "")
        axis = schema.NO_AXIS_KEY
        seen = {nid}
        parent = str(node.get("parent_id") or "")
        while parent and parent not in seen:
            seen.add(parent)
            parent_node = by_id.get(parent)
            if parent_node is None:
                break
            if parent_node.get("kind") == schema.NODE_KIND_AXIS:
                if parent_node.get("status", schema.NODE_STATUS_ACTIVE) == schema.NODE_STATUS_ACTIVE:
                    axis = parent
                break
            parent = str(parent_node.get("parent_id") or "")
        out[nid] = axis
    return out


def axis_groups(nodes: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """``{axis_key: [node_id, ...]}``（置けるノードだけ・node_id の辞書順）。"""
    groups: dict[str, list[str]] = {}
    for nid, axis in node_axis_keys(nodes).items():
        groups.setdefault(axis, []).append(nid)
    return {k: sorted(v) for k, v in sorted(groups.items())}


def _node_stats(
    document_vectors: Mapping[str, Sequence[float]],
    node_vectors: Mapping[str, Sequence[float]],
) -> tuple[dict[tuple[str, str], float], dict[str, tuple[float, float]]]:
    """全論文 × 全ノードの cosine と、ノードごとの (平均, 標準偏差)。"""
    scores: dict[tuple[str, str], float] = {}
    per_node: dict[str, list[float]] = {}
    for doc, vector in document_vectors.items():
        for node_id, node_vector in node_vectors.items():
            value = cosine(vector, node_vector)
            if value is None:
                continue
            scores[(doc, node_id)] = value
            per_node.setdefault(node_id, []).append(value)
    stats: dict[str, tuple[float, float]] = {}
    for node_id, values in per_node.items():
        mean = sum(values) / len(values)
        var = sum((v - mean) ** 2 for v in values) / len(values)
        stats[node_id] = (mean, math.sqrt(var))
    return scores, stats


def assign_placements(
    document_vectors: Mapping[str, Sequence[float]],
    node_vectors: Mapping[str, Sequence[float]],
    *,
    groups: Mapping[str, Sequence[str]] | None = None,
    assign_documents: Iterable[str] | None = None,
    near: float = ANCHOR_LANDING_THRESHOLD_NEAR,
    mid: float = ANCHOR_LANDING_THRESHOLD_MID,
    relative_min_documents: int = schema.FIT_RELATIVE_MIN_DOCUMENTS,
    place_z: float = schema.FIT_RELATIVE_PLACE_Z,
    near_z: float = schema.FIT_RELATIVE_NEAR_Z,
    margin_z: float = schema.FIT_RELATIVE_MARGIN_Z,
    paper_texts: Mapping[str, str] | None = None,
    node_texts: Mapping[str, str] | None = None,
    term_window_z: float = schema.FIT_TERM_TIEBREAK_Z,
) -> dict:
    """論文ごと・軸ごとに 1 つのノードを選び、届けば置く。

    戻り値: ``{"method": "relative"|"absolute", "assignments": {doc: {axis_key: {node_id, nearness}}}}``。
    届かない軸は ``node_id=None`` / ``nearness=None``（その軸でははみ出し）。

    - **相対の判定**（範囲の測れた論文が ``relative_min_documents`` 本以上）: ノードごとに、範囲の
      論文に対する cosine の平均と標準偏差で標準化した値（z）を使う。論文は軸の中で z が最大の
      ノードを選び、z ≥ ``place_z`` かつ cosine ≥ ``mid``（絶対の下限）なら置く。z ≥ ``near_z`` で
      「かなり近い」。どのノードにも特に近くない論文は、その軸ではみ出す。
    - **絶対の判定**（論文が少ないとき）: 従来どおり最も近いノードの cosine を ``near`` / ``mid`` と比べる。

    実測（設計書 §11.10）: 短いノード文 × 論文重心の cosine はコーパス全体が同じ分野だと
    狭い帯に集まり、絶対の閾値だけでは全論文が置けてしまう。どのノードにも引き寄せられる
    「大きい」ノード（例: N 体シミュレーション）も、ノードごとの標準化で吸い込みが止まる。
    同点は node_id の辞書順で決定論的に選ぶ。cosine・z の値は返さない。
    """
    if groups is None:
        groups = {schema.NO_AXIS_KEY: sorted(node_vectors)}
    targets = sorted(document_vectors) if assign_documents is None else sorted(
        d for d in set(str(x) for x in assign_documents) if d in document_vectors
    )
    scores, stats = _node_stats(document_vectors, node_vectors)
    relative = len(document_vectors) >= max(2, int(relative_min_documents))
    out: dict[str, dict[str, dict]] = {}
    for doc in targets:
        per_axis: dict[str, dict] = {}
        for axis, node_ids in sorted(groups.items()):
            scored: list[tuple[float, str, float]] = []  # (判定の値, node_id, cosine)
            for node_id in sorted(n for n in node_ids if n in node_vectors):
                value = scores.get((doc, node_id))
                if value is None:
                    continue
                if relative:
                    mean, std = stats.get(node_id, (value, 0.0))
                    key = (value - mean) / std if std > 1e-9 else 0.0
                else:
                    key = value
                scored.append((key, node_id, value))
            # 値の大きい順・同点は node_id の辞書順（決定論）。
            scored.sort(key=lambda t: (-t[0], t[1]))
            best_node = scored[0][1] if scored else None
            best_key = scored[0][0] if scored else None
            best_cos = scored[0][2] if scored else None
            second_key = scored[1][0] if len(scored) > 1 else None
            nearness = None
            if best_key is not None and best_cos is not None:
                if relative:
                    decided = second_key is None or (best_key - second_key) >= margin_z
                    if paper_texts and node_texts:
                        # 僅差のとき（最良から term_window_z 以内）: 本人がノードの名前・説明に書いた語が
                        # 論文の題・要点に現れるノードが 1 つだけで、最良のノードには現れないなら、それを
                        # 決め手にする（決定論・埋め込みなし。第 3 周 M2 の実測 — 設計書 §11.12）。
                        close = [
                            t for t in scored if best_key - t[0] < term_window_z and t[0] >= place_z and t[2] >= mid
                        ]
                        hits = [t for t in close if shared_terms(node_texts.get(t[1], ""), paper_texts.get(doc, ""))]
                        best_hit = any(t[1] == best_node for t in hits)
                        if len(hits) == 1 and (not best_hit or not decided):
                            best_key, best_node, best_cos = hits[0]
                            decided = True
                    if best_key >= place_z and best_cos >= mid and decided:
                        nearness = schema.NEARNESS_NEAR if best_key >= near_z else schema.NEARNESS_MID
                elif best_cos >= near:
                    nearness = schema.NEARNESS_NEAR
                elif best_cos >= mid:
                    nearness = schema.NEARNESS_MID
            per_axis[axis] = (
                {"node_id": best_node, "nearness": nearness} if nearness else {"node_id": None, "nearness": None}
            )
        out[doc] = per_axis
    return {
        "method": schema.FIT_METHOD_RELATIVE if relative else schema.FIT_METHOD_ABSOLUTE,
        "assignments": out,
    }


def _row_axis(row: Mapping[str, Any], node_axis: Mapping[str, str] | None) -> str:
    """置き方の行が属する軸。ノードがあればノードの軸を正とし、無ければ行の ``axis_key``。"""
    node_id = row.get("node_id")
    if node_id and node_axis and str(node_id) in node_axis:
        return node_axis[str(node_id)]
    return str(row.get("axis_key") or schema.NO_AXIS_KEY)


def effective_placements(
    placements: Sequence[Mapping[str, Any]],
    node_axis: Mapping[str, str] | None = None,
) -> list[dict]:
    """論文 × 軸ごとに、いちばん新しく書かれた行だけを残す（各行に ``axis`` を足して返す）。

    軸を足す前（migration 104 以前）の行は ``axis_key`` が軸の外のまとまりのまま、ノードは軸の
    下にあることがある。読み手はノードの軸を正とするので、同じ論文 × 軸に行が 2 つ並びうる。
    """
    def _stamp(row: Mapping[str, Any]) -> str:
        value = row.get("updated_at") or row.get("created_at") or ""
        return value.isoformat() if hasattr(value, "isoformat") else str(value)

    latest: dict[tuple[str, str], dict] = {}
    for row in sorted(placements or (), key=_stamp):
        doc = str(row.get("document_id") or "")
        axis = _row_axis(row, node_axis)
        latest[(doc, axis)] = {**dict(row), "axis": axis}
    return [latest[k] for k in sorted(latest)]


def summarize_placements(
    placements: Sequence[Mapping[str, Any]],
    scope_docs: Sequence[str],
    *,
    include_vector: bool,
    node_axis: Mapping[str, str] | None = None,
    groups: Iterable[str] | None = None,
) -> dict:
    """置き方の行から記録の detail を作る（論文 × 軸）。

    - 本人の行（self）は常に数える（node あり = 置けた / node なし = その軸ではみ出し）。
    - 自動の行（vector）は ``include_vector`` のときだけ、かつ今の軸のまとまり（``groups``）に
      属する行だけ数える（軸を組み替えた後の古い自動の行を数えない）。
    - 論文は 1 つ以上の軸で置ければ「置けた」、数えた軸のすべてではみ出せば「はみ出し」。
    - 範囲にあって数えなかった論文は ``not_counted``。
    - ``axes`` に軸ごとの ``nodes`` / ``overflow`` を持つ（2 軸の升目と軸ごとのはみ出しの材料）。
    """
    scope = set(scope_docs)
    group_set = set(groups) if groups is not None else None
    per_doc: dict[str, dict[str, str | None]] = {}
    self_docs: set[str] = set()
    for row in effective_placements(placements, node_axis):
        doc = str(row.get("document_id") or "")
        if doc not in scope:
            continue
        source = row.get("source")
        axis = row["axis"]
        if source == schema.PLACEMENT_SOURCE_SELF:
            self_docs.add(doc)
        else:
            if not include_vector:
                continue
            if row.get("status") != schema.PLACEMENT_STATUS_PROPOSED:
                continue
            if group_set is not None and axis not in group_set:
                continue
        node_id = row.get("node_id")
        if source == schema.PLACEMENT_SOURCE_SELF and row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
            node_id = None
        per_doc.setdefault(doc, {})[axis] = str(node_id) if node_id else None

    nodes: dict[str, list[str]] = {}
    overflow: list[str] = []
    axes: dict[str, dict] = {}
    for doc, by_axis in per_doc.items():
        placed_any = False
        for axis, node_id in by_axis.items():
            entry = axes.setdefault(axis, {"nodes": {}, "overflow": []})
            if node_id:
                placed_any = True
                nodes.setdefault(node_id, []).append(doc)
                entry["nodes"].setdefault(node_id, []).append(doc)
            else:
                entry["overflow"].append(doc)
        if not placed_any:
            overflow.append(doc)
    return {
        "nodes": {k: sorted(v) for k, v in sorted(nodes.items())},
        "overflow": sorted(overflow),
        "axes": {
            axis: {
                "nodes": {k: sorted(v) for k, v in sorted(entry["nodes"].items())},
                "overflow": sorted(entry["overflow"]),
            }
            for axis, entry in sorted(axes.items())
        },
        "self_document_ids": sorted(self_docs),
        "not_counted": sorted(scope - set(per_doc)),
    }


def placed_document_ids(detail: Mapping[str, Any] | None) -> set[str]:
    out: set[str] = set()
    for docs in ((detail or {}).get("nodes") or {}).values():
        out.update(str(d) for d in docs or [])
    return out


def overflow_document_ids(detail: Mapping[str, Any] | None) -> set[str]:
    return {str(d) for d in ((detail or {}).get("overflow") or [])}


def document_nodes(detail: Mapping[str, Any] | None) -> dict[str, set[str]]:
    """``{document_id: {置かれたノード}}``（記録の ``nodes`` から）。"""
    out: dict[str, set[str]] = {}
    for node_id, docs in ((detail or {}).get("nodes") or {}).items():
        for doc in docs or []:
            out.setdefault(str(doc), set()).add(str(node_id))
    return out


def diff_fits(previous: Mapping[str, Any] | None, current: Mapping[str, Any]) -> dict:
    """前回の記録との差。前回が無ければ差は空（比べる相手が無いことは ``has_previous`` で示す）。

    - ``newly_placed``: 今回置けて、前回は置けていなかった論文（前回はみ出し・未計測を含む）
    - ``newly_overflow``: 今回はみ出して、前回ははみ出していなかった論文
    - ``moved``: 前回も今回も置けていて、置かれたノードが変わった論文
      （``[{document_id, from_node_ids, to_node_ids}]``）。ノードの説明を直すと置き場所は
      変わるが置けた数は変わらないことが多く、これが無いと差が 0 に見えた（S1 所見 2）。
    今回数えなかった論文（``not_counted``）は差に入れない（失敗を変化として報告しない）。
    """
    if previous is None:
        return {"has_previous": False, "newly_placed": [], "newly_overflow": [], "moved": [], "facts": []}
    facts: list[str] = []
    if previous.get("rule_version") != current.get("rule_version"):
        facts.append(schema.FACT_DIFF_RULE_CHANGED)
    if "scope_document_ids" in previous and "scope_document_ids" in current and set(
        previous.get("scope_document_ids") or []
    ) != set(current.get("scope_document_ids") or []):
        facts.append(schema.FACT_DIFF_SCOPE_CHANGED)
    prev_placed = placed_document_ids(previous)
    prev_overflow = overflow_document_ids(previous)
    cur_placed = placed_document_ids(current)
    cur_overflow = overflow_document_ids(current)
    prev_nodes = document_nodes(previous)
    cur_nodes = document_nodes(current)
    moved = [
        {
            "document_id": doc,
            "from_node_ids": sorted(prev_nodes.get(doc, set())),
            "to_node_ids": sorted(cur_nodes.get(doc, set())),
        }
        for doc in sorted(cur_placed & prev_placed)
        if prev_nodes.get(doc, set()) != cur_nodes.get(doc, set())
    ]
    return {
        "has_previous": True,
        "newly_placed": sorted(cur_placed - prev_placed),
        "newly_overflow": sorted(cur_overflow - prev_overflow),
        "moved": moved,
        "facts": facts,
    }


# ---------------------------------------------------------------------------
# 計算本体（DB・埋め込みは注入できる）
# ---------------------------------------------------------------------------


def _default_embed(texts: list[str], *, owner_id: str) -> list[list[float]]:
    from core.llm_worker.embedding import embed_with_context

    return embed_with_context(texts, feature=FEATURE_WORKBENCH_FIT, user_id=owner_id)


_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-\u2010][A-Za-z0-9]+)*")
_TERM_STOP = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "these", "are", "using", "use", "can", "into",
    "its", "our", "via", "between", "which", "how", "what", "not", "all", "one", "two", "show", "paper",
    "theory", "model", "models", "analysis", "results", "method", "methods", "data", "large", "scale",
})
MAX_REASON_TERMS = 5


_CJK_SPLIT_RE = re.compile(r"[\s・、。，,．.（）()「」『』:：;；/／\-–—=＝+＋*＊<>＜＞\[\]{}0-9０-９]+")
_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]")
_CJK_STOP = frozenset({"論文", "理論", "研究", "扱う", "使う", "する", "こと", "もの", "ための"})


def _node_terms(node_text: str) -> list[str]:
    """ノードの名前・説明から照合に使う語（英字の語と、記号で区切った日本語の句）。"""
    terms: list[str] = []
    for word in _TERM_RE.findall(str(node_text or "")):
        if len(word) >= 3 and word.casefold() not in _TERM_STOP:
            terms.append(word)
    for chunk in _CJK_SPLIT_RE.split(str(node_text or "")):
        chunk = chunk.strip()
        if len(chunk) >= 3 and _CJK_CHAR_RE.search(chunk) and not _TERM_RE.search(chunk) and chunk not in _CJK_STOP:
            terms.append(chunk)
    return terms


def shared_terms(node_text: str, paper_text: str, limit: int = MAX_REASON_TERMS) -> list[str]:
    """ノードの名前・説明に本人が書いた語のうち、論文の題・要点にも現れるもの（ノードの順）。

    英字の語は語として（大小無視）、日本語の句（中黒・読点などで区切った 3 文字以上）は論文の文の中に
    そのまま現れるかで見る。置かれた理由の手がかりと、僅差のときの決め手に使う（埋め込み・LLM なし）。
    一致しなければ空。
    """
    paper_text = str(paper_text or "")
    paper_words = {w.casefold() for w in _TERM_RE.findall(paper_text)}
    out: list[str] = []
    for term in _node_terms(node_text):
        if term in out:
            continue
        hit = term.casefold() in paper_words if _TERM_RE.fullmatch(term) else term in paper_text
        if hit:
            out.append(term)
            if len(out) >= limit:
                break
    return out


def _default_thesis_loader(session: Any, document_ids: Sequence[str]) -> dict:
    from core.workbench.material import default_thesis_loader

    return default_thesis_loader(session, document_ids)


def _default_centroid(session: Any, document_id: str) -> list[float] | None:
    from core.paper_discovery.ranking import document_centroid

    return document_centroid(session, document_id)


def _default_title_loader(session: Any, document_ids: Sequence[str]) -> dict[str, str]:
    from sqlalchemy import text as sa_text

    ids = [str(d) for d in document_ids if d]
    if not ids:
        return {}
    rows = session.execute(
        sa_text("SELECT id::text, COALESCE(title, '') FROM documents WHERE id::text = ANY(CAST(:ids AS text[]))"),
        {"ids": ids},
    ).fetchall()
    return {str(r[0]): str(r[1] or "") for r in rows or []}


def load_paper_texts(
    session: Any,
    document_ids: Sequence[str],
    thesis_loader: Callable[[Any, Sequence[str]], Mapping[str, Mapping[str, str]]],
    title_loader: Callable[[Any, Sequence[str]], Mapping[str, str]] | None = None,
) -> dict[str, str]:
    """論文ごとの「題 + 中心の問い + 中心命題」（語の照合の材料）。読めなければ空（照合しないだけ）。"""
    docs = sorted({str(d) for d in document_ids if d})
    if not docs:
        return {}
    try:
        theses = thesis_loader(session, docs) or {}
    except Exception:  # noqa: BLE001
        logger.debug("workbench fit: theses unavailable", exc_info=True)
        theses = {}
    try:
        titles = (title_loader or _default_title_loader)(session, docs) or {}
    except Exception:  # noqa: BLE001
        logger.debug("workbench fit: titles unavailable", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        titles = {}
    out: dict[str, str] = {}
    for doc in docs:
        thesis = theses.get(doc) or {}
        text = " ".join(
            x for x in (titles.get(doc), thesis.get("central_question"), thesis.get("central_thesis")) if x
        )
        if text:
            out[doc] = text
    return out


def _placement_reasons(
    detail: Mapping[str, Any],
    nodes: Sequence[Mapping[str, Any]],
    paper_texts: Mapping[str, str],
) -> dict[str, dict[str, list[str]]]:
    """``{document_id: {node_id: [共通の語]}}``（置けた論文だけ・語が無い組は載せない）。"""
    node_text = {str(n.get("id")): node_embed_text(n) for n in nodes}
    out: dict[str, dict[str, list[str]]] = {}
    for doc, node_ids in document_nodes(detail).items():
        for nid in sorted(node_ids):
            terms = shared_terms(node_text.get(nid, ""), paper_texts.get(doc, ""))
            if terms:
                out.setdefault(doc, {})[nid] = terms
    return out


def compute_fit(
    session: Any,
    *,
    owner_id: str,
    frame_id: str,
    allowed_document_ids: Iterable[Any],
    daily_limit: int,
    embed: Callable[..., list[list[float]]] | None = None,
    centroid: Callable[[Any, str], list[float] | None] | None = None,
    thesis_loader: Callable[[Any, Sequence[str]], Mapping[str, Mapping[str, str]]] | None = None,
    title_loader: Callable[[Any, Sequence[str]], Mapping[str, str]] | None = None,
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

    all_nodes = store.list_nodes(session, owner_id=owner_id, frame_id=frame["id"], include_retired=False)
    node_axis = node_axis_keys(all_nodes)
    groups = {
        axis: [n for n in ids if n in node_vectors] for axis, ids in axis_groups(all_nodes).items()
    }
    groups = {axis: ids for axis, ids in groups.items() if ids}

    unmeasured: list[str] = []
    method = None
    paper_texts: dict[str, str] = {}
    if available and scope_docs:
        # 相対の判定の統計は範囲の測れた論文すべてで取る（本人が置いた論文も含める）。
        # 本人が置いた行（論文 × 軸）は store の upsert が上書きしない（``WHERE p.source <> 'self'``）
        # ので、ここでは全論文を割り当てる（2 軸の枠で片方の軸だけ本人が置いた論文も、
        # もう片方の軸は自動で置ける）。
        doc_vectors: dict[str, list[float]] = {}
        for doc in scope_docs:
            try:
                vec = centroid(session, doc)
            except Exception:  # noqa: BLE001
                logger.debug("workbench fit: centroid unavailable for %s", doc, exc_info=True)
                vec = None
            if vec:
                doc_vectors[doc] = list(vec)
            elif doc not in self_docs:
                unmeasured.append(doc)
        paper_texts = load_paper_texts(session, sorted(doc_vectors), thesis_loader or _default_thesis_loader, title_loader)
        node_texts = {str(n.get("id")): node_embed_text(n) for n in nodes}
        result = assign_placements(
            doc_vectors, node_vectors, groups=groups, paper_texts=paper_texts, node_texts=node_texts
        )
        method = result["method"]
        assigned = result["assignments"]
        store.upsert_vector_placements(
            session,
            owner_id=owner_id,
            frame_id=frame["id"],
            rows=[
                {"document_id": d, "axis_key": axis, **v}
                for d, per_axis in assigned.items()
                for axis, v in per_axis.items()
            ],
            allowed_document_ids=allowed,
            frame_revision=revision,
        )
        if unmeasured:
            facts.append(schema.FACT_UNMEASURED_DOCUMENTS)
        if method == schema.FIT_METHOD_ABSOLUTE:
            facts.append(schema.FACT_FIT_FEW_DOCUMENTS)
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

    detail = summarize_placements(
        counted_rows,
        scope_docs,
        include_vector=available,
        node_axis=node_axis,
        groups=list(groups) or None,
    )
    if available and paper_texts:
        detail["reasons"] = _placement_reasons(detail, nodes, paper_texts)
    detail["available"] = bool(available)
    detail["rule_version"] = schema.FIT_RULE_VERSION
    detail["scope_document_ids"] = sorted(scope_docs)
    detail["unmeasured"] = sorted(unmeasured)
    detail["facts"] = list(facts)
    if method:
        detail["method"] = method
    placed_count = len(placed_document_ids(detail))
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
    "axis_groups",
    "document_nodes",
    "effective_placements",
    "node_axis_keys",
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
