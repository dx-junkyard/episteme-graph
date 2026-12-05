"""式の詳細層の受け渡し辺を「同じ工程の重複」で畳む規則の正本（IK-1207）。

導出チェーンは、同じ工程（操作・入力式・出力式・主張が同一の step）を chain ごとに
繰り返し持つ。旧来の規則は「先行するすべての step のうち、出力が後続の入力に重なる
もの」から辺を張っていたため、同じ式を出す重複 step が k 個・使う step が m 個あると
k×m 本の辺ができた（実測: ノード 1,197 に辺 62,739 本。step の型は 98 種で、同じ工程が
最大 46 回重複していた）。

規則（決定論・分野非依存）:
    受け手 ``t`` と辺の種別が同じで、出し手の **工程の型（signature）** が同じ辺の
    うち、``t`` より前で **いちばん近い** 出し手からの 1 本だけを残す。

同じ型の出し手は同じ式・主張を出すので、遠い重複からの辺は近い重複からの辺と同じ
受け渡しを言っている（同じ意味の辺の重複）。**型の違う出し手**（別の工程が同じ式を
出す場合）からの辺は畳まない。畳まれた重複 step 自身は、自分より後で次の重複が
現れるまでの受け手への辺をそのまま持つ。

この規則は2か所で使う:
  * 構築時（``normalizer._detail_edges_from_records``）— 畳んだ結果だけを生成する。
  * 読み時（backend の保存済みグラフの読み出し）— 既に保存された全対全の辺を畳む。
どちらも同じ ``fold_duplicate_producer_edges`` の意味で、構築時の出力に読み時の規則を
掛けても何も変わらない（冪等。テストで固定）。

stdlib のみに依存する（backend からも import する）。
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any, TypeVar

E = TypeVar("E")

#: 構築時の詳細 step ノード ID（``normalizer`` が ``eq_op_{counter:04d}`` で振る）。
#: 番号が導出チェーンを並べた順序そのもの。
DETAIL_NODE_ID_RE = re.compile(r"^eq_op_(\d+)$")


def _ids(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(sorted({str(v) for v in value if str(v or "").strip()}))


def step_signature(
    *,
    operation: Any,
    inputs: Any,
    outputs: Any,
    input_claims: Any = (),
    required_claims: Any = (),
    output_claims: Any = (),
) -> tuple:
    """工程の型。操作と入出力（式・主張）が同じ step は同じ型になる。"""
    return (
        str(operation or ""),
        _ids(inputs),
        _ids(outputs),
        _ids(input_claims),
        _ids(required_claims),
        _ids(output_claims),
    )


def node_step_signature(node: Mapping[str, Any]) -> tuple:
    """保存済みグラフの詳細ノード（dict）から工程の型を作る。"""
    return step_signature(
        operation=node.get("operation"),
        inputs=node.get("input_equation_ids"),
        outputs=node.get("output_equation_ids"),
        input_claims=node.get("input_claim_ids"),
        required_claims=node.get("required_claim_ids"),
        output_claims=node.get("output_claim_ids"),
    )


def detail_node_order(node_id: str) -> int | None:
    """``eq_op_NNNN`` の番号（チェーンを並べた順）。詳細 step ノードでなければ None。"""
    match = DETAIL_NODE_ID_RE.match(str(node_id or ""))
    return int(match.group(1)) if match else None


def fold_duplicate_producer_edges(
    edges: Iterable[E],
    *,
    signature_of: Mapping[str, tuple],
    order_of: Mapping[str, int],
    source: Callable[[E], str],
    target: Callable[[E], str],
    edge_type: Callable[[E], str],
) -> tuple[list[E], int]:
    """同じ型の重複 step から同じ受け手への辺を、いちばん近い 1 本に畳む。

    Args:
        edges: 辺（任意の型。アクセサで出し手・受け手・種別を読む）。
        signature_of: 詳細 step ノード ID → 工程の型。
        order_of: 詳細 step ノード ID → 並び順。
    Returns:
        ``(残した辺（元の並び順）, 畳んだ本数)``。出し手か受け手が詳細 step ノードで
        ない辺（主グラフの辺など）は触らない。
    """
    edge_list = list(edges)
    best: dict[tuple, tuple[int, int]] = {}
    for index, edge in enumerate(edge_list):
        src = source(edge)
        tgt = target(edge)
        if src not in signature_of or tgt not in signature_of or src not in order_of:
            continue
        key = (tgt, edge_type(edge), signature_of[src])
        rank = order_of[src]
        current = best.get(key)
        if current is None or rank > current[0]:
            best[key] = (rank, index)
    keep_index = {index for _, index in best.values()}
    kept: list[E] = []
    folded = 0
    for index, edge in enumerate(edge_list):
        src = source(edge)
        tgt = target(edge)
        if src in signature_of and tgt in signature_of and src in order_of:
            if index not in keep_index:
                folded += 1
                continue
        kept.append(edge)
    return kept, folded


def fold_stored_graph_edges(
    nodes: Iterable[Mapping[str, Any]], edges: Iterable[Mapping[str, Any]]
) -> tuple[list[Mapping[str, Any]], int]:
    """保存済みグラフ（dict）の辺を畳む。詳細 step ノードは ``eq_op_NNNN`` の ID で見分ける。"""
    signature_of: dict[str, tuple] = {}
    order_of: dict[str, int] = {}
    for node in nodes:
        if not isinstance(node, Mapping):
            continue
        node_id = str(node.get("component_id") or node.get("id") or "")
        order = detail_node_order(node_id)
        if order is None:
            continue
        signature_of[node_id] = node_step_signature(node)
        order_of[node_id] = order

    def _src(edge: Mapping[str, Any]) -> str:
        return str(edge.get("source_component_id") or edge.get("source") or edge.get("from") or "")

    def _tgt(edge: Mapping[str, Any]) -> str:
        return str(edge.get("target_component_id") or edge.get("target") or edge.get("to") or "")

    def _type(edge: Mapping[str, Any]) -> str:
        return str(edge.get("edge_type") or edge.get("relation") or "")

    return fold_duplicate_producer_edges(
        [edge for edge in edges if isinstance(edge, Mapping)],
        signature_of=signature_of,
        order_of=order_of,
        source=_src,
        target=_tgt,
        edge_type=_type,
    )
