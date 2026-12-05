"""式の詳細層の辺を「同じ工程の重複」で畳む規則（IK-1207）。

導出チェーンが同じ step を chain ごとに繰り返すと、旧来の「先行するすべての出し手から
辺を張る」規則では辺が（重複数 × 受け手数）に膨らみ、1 本の論文で 6 万本を超えた。
新しい規則は、同じ型の出し手のうち受け手にいちばん近い 1 本だけをつなぐ。
"""
from episteme_graph.agents.component_assembly.schema import ComponentAssemblyResult
from episteme_graph.agents.component_graph.edge_folding import (
    fold_stored_graph_edges,
    step_signature,
)
from episteme_graph.agents.component_graph.normalizer import ComponentGraphNormalizer
from episteme_graph.agents.component_graph.schema import (
    GRAPH_LAYER_EQUATION_DETAIL,
    GRAPH_SCHEMA_VERSION,
    ComponentGraphResult,
)
from episteme_graph.agents.derivation_chain.schema import (
    DerivationChainRecord,
    DerivationChainResult,
    DerivationStep,
)


def _step(step_id, operation, inputs, outputs):
    return DerivationStep(
        step_id=step_id,
        input_equation_ids=list(inputs),
        operation=operation,
        output_equation_ids=list(outputs),
        review_status="teacher_review_required",
    )


def _duplicated_chains(copies: int) -> DerivationChainResult:
    """同じ 3 工程（定義 → 線形化 → 解く）を ``copies`` 本のチェーンが繰り返す。"""
    chains = []
    for i in range(copies):
        chains.append(DerivationChainRecord(
            derivation_id=f"deriv_{i}",
            document_id="doc",
            source_section_ids=[],
            steps=[
                _step("s1", "define_metric", [], ["eq_metric"]),
                _step("s2", "linearize_field_equation", ["eq_metric"], ["eq_linear"]),
                _step("s3", "solve_mode_equation", ["eq_linear", "eq_metric"], ["eq_solution"]),
            ],
        ))
    return DerivationChainResult(document_id="doc", cartridge_id=None, chains=chains)


def _normalize(derivations):
    return ComponentGraphNormalizer().normalize(
        ComponentGraphResult(
            document_id="doc", graph_schema_version=GRAPH_SCHEMA_VERSION,
            cartridge_id=None, nodes=[], edges=[], review_notes=[], confidence=0.8,
        ),
        components=ComponentAssemblyResult(
            document_id="doc", components_version="v1", cartridge_id=None,
            components=[], assembly_hints=[], review_notes=[], confidence=0.8,
        ),
        derivations=derivations,
    )


def _detail_edges(result):
    return [e for e in result.edges if e.graph_layer == GRAPH_LAYER_EQUATION_DETAIL]


def _all_pairs(result) -> set[tuple[str, str]]:
    """旧規則（先行するすべての出し手から張る）が作る組。比較の基準として再計算する。"""
    detail = sorted(
        (n for n in result.nodes if n.component_id.startswith("eq_op_")),
        key=lambda n: n.component_id,
    )
    pairs = set()
    for j, target in enumerate(detail):
        for source in detail[:j]:
            if set(source.output_equation_ids) & set(target.input_equation_ids):
                pairs.add((source.component_id, target.component_id))
    return pairs


def _node_dicts(result):
    return [
        {
            "component_id": n.component_id,
            "operation": n.operation,
            "input_equation_ids": list(n.input_equation_ids),
            "output_equation_ids": list(n.output_equation_ids),
            "input_claim_ids": list(n.input_claim_ids),
            "required_claim_ids": list(n.required_claim_ids),
            "output_claim_ids": list(n.output_claim_ids),
        }
        for n in result.nodes
    ]


def test_edge_count_grows_linearly_with_duplicated_chains():
    small = len(_detail_edges(_normalize(_duplicated_chains(5))))
    large = len(_detail_edges(_normalize(_duplicated_chains(50))))
    # 1 チェーンあたりの辺は一定（重複 50 本でも 5 本のときの 10 倍まで）。
    assert large <= small * 10
    # 旧規則なら重複数の二乗で増える。
    assert len(_all_pairs(_normalize(_duplicated_chains(50)))) > large * 10


def test_kept_edges_are_a_subset_of_the_old_rule_and_reach_the_nearest_producer():
    result = _normalize(_duplicated_chains(4))
    kept = {(e.source, e.target) for e in _detail_edges(result)}
    assert kept <= _all_pairs(result)
    by_id = {n.component_id: n for n in result.nodes}
    for source, target in kept:
        # 出し手は受け手より前で、同じ型の出し手のうちいちばん近い。
        same = [
            n.component_id for n in result.nodes
            if n.component_id.startswith("eq_op_")
            and n.component_id < target
            and n.operation == by_id[source].operation
            and n.output_equation_ids == by_id[source].output_equation_ids
            and n.input_equation_ids == by_id[source].input_equation_ids
        ]
        assert source == max(same)


def test_every_consumer_keeps_an_incoming_edge_for_each_input():
    """畳んでも受け渡しの事実は落ちない: 先行する出し手がある入力式には必ず辺が残る。"""
    result = _normalize(_duplicated_chains(6))
    detail = sorted((n for n in result.nodes if n.component_id.startswith("eq_op_")), key=lambda n: n.component_id)
    kept = _detail_edges(result)
    for j, target in enumerate(detail):
        produced_before = {eq for n in detail[:j] for eq in n.output_equation_ids}
        needed = set(target.input_equation_ids) & produced_before
        carried = {
            eq for e in kept if e.target == target.component_id for eq in e.evidence_equation_ids
        }
        assert needed <= carried


def test_producers_of_a_different_signature_are_not_folded():
    derivations = DerivationChainResult(document_id="doc", cartridge_id=None, chains=[
        DerivationChainRecord(
            derivation_id="a", document_id="doc", source_section_ids=[],
            steps=[_step("s1", "define_metric", [], ["eq_x"])],
        ),
        DerivationChainRecord(
            derivation_id="b", document_id="doc", source_section_ids=[],
            steps=[
                _step("s1", "derive_relation", ["eq_y"], ["eq_x"]),
                _step("s2", "solve_system", ["eq_x"], ["eq_z"]),
            ],
        ),
    ])
    result = _normalize(derivations)
    sources = {e.source for e in _detail_edges(result) if e.target == "eq_op_0003"}
    assert sources == {"eq_op_0001", "eq_op_0002"}


def test_read_time_fold_is_idempotent_on_new_graphs():
    """構築時の出力に読み時の規則を掛けても何も変わらない（2 か所の規則が同じ意味）。"""
    result = _normalize(_duplicated_chains(8))
    edges = [
        {"source_component_id": e.source, "target_component_id": e.target, "edge_type": e.edge_type}
        for e in result.edges
    ]
    kept, folded = fold_stored_graph_edges(_node_dicts(result), edges)
    assert folded == 0
    assert kept == edges


def test_read_time_fold_of_old_all_pairs_equals_new_rule():
    result = _normalize(_duplicated_chains(8))
    by_id = {n.component_id: n for n in result.nodes}
    old_edges = [
        {"source_component_id": s, "target_component_id": t, "edge_type": by_id[t].operation}
        for s, t in sorted(_all_pairs(result))
    ]
    # edge_type は受け手の種別で決まる（構築時と同じ）。比較は組だけで行う。
    kept, folded = fold_stored_graph_edges(_node_dicts(result), old_edges)
    assert folded > 0
    assert {(e["source_component_id"], e["target_component_id"]) for e in kept} == {
        (e.source, e.target) for e in _detail_edges(result)
    }


def test_step_signature_ignores_order_and_duplicates():
    assert step_signature(operation="op", inputs=["b", "a", "a"], outputs=["x"]) == step_signature(
        operation="op", inputs=["a", "b"], outputs=["x"]
    )
