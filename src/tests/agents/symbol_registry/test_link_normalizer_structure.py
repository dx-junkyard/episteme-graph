"""EquationLinkNormalizer の構造の規則（2026-12-05 是正）。

shared_symbol を「記号の字面が同じ」だけで結ばない: 文書の順・直前の定義・値の設定・
共有の基礎で絞り、宣言どうしの 2 本循環を 1 本にし、もう一度掛けても同じ結果になる
（冪等）。例の記号は中立のもの（x, y, z, u, v, w）だけを使い、分野の語を入れない。
"""
from __future__ import annotations

from episteme_graph.agents.equation_semantics.schema import (
    DefinedSymbol,
    EquationCandidate,
    EquationSemanticsResult,
)
from episteme_graph.agents.symbol_registry.link_normalizer import (
    SHARED_FOUNDATION_MIN_CONSUMERS,
    EquationLinkNormalizer,
    _is_value_setting,
)

from .test_link_normalizer import _equation, _result


def _norm(result):
    return EquationLinkNormalizer().normalize(result, None)


def _by_id(result):
    return {e.equation_id: e for e in result.equations}


def _snapshot(result):
    return {
        e.equation_id: (
            tuple(e.semantics.input_equation_ids),
            tuple(e.semantics.output_equation_ids),
            {k: tuple(v) for k, v in e.semantics.link_provenance.items()},
            {k: tuple(v) for k, v in e.semantics.withheld_input_links.items()},
            e.semantics.link_status,
        )
        for e in result.equations
    }


# ---------------------------------------------------------------------------
# 文書の順
# ---------------------------------------------------------------------------

def test_definer_after_user_is_not_an_input():
    user = _equation("eq_use", used=["x"])
    definer = _equation("eq_def", defined=[DefinedSymbol("x", "defined")])
    result = _result([user, definer])  # 使う式が先、定義が後
    summary = _norm(result)
    assert _by_id(result)["eq_use"].semantics.input_equation_ids == []
    assert summary["shared_symbol_skipped"].get("definer_not_preceding") == 1


def test_no_document_order_means_no_shared_symbol_link_but_declared_kept():
    # block_id が番号の列にならない（uuid 風）→ 順が取れない → shared_symbol で結ばない。
    definer = _equation("eq_def", defined=[DefinedSymbol("x", "defined")], block_id="blk_9f3ac2e1")
    user = _equation("eq_use", used=["x"], block_id="blk_c07d5b44")
    other = _equation("eq_other", block_id="blk_77ab01fe")
    declared = _equation("eq_decl", input_ids=["eq_other"], block_id="blk_1a2b3c4x")
    result = _result([definer, user, other, declared])
    summary = _norm(result)
    eqs = _by_id(result)
    assert eqs["eq_use"].semantics.input_equation_ids == []
    assert eqs["eq_decl"].semantics.input_equation_ids == ["eq_other"]
    assert summary["document_order_available"] is False


def test_same_block_definer_after_use_is_linked_where_clause():
    # 同じブロック（段落）の中で、使う式の後ろに置かれた定義（「…, where x = …」）。
    user = _equation("eq_use", used=["x"], block_id="tb5")
    user.candidate_trace_ids = ["c_use"]
    definer = _equation("eq_def", defined=[DefinedSymbol("x", "defined")], block_id="tb5")
    definer.candidate_trace_ids = ["c_def"]
    result = _result([user, definer])
    result.equation_candidates = [
        _candidate("c_use", "tb5", 10),
        _candidate("c_def", "tb5", 80),
    ]
    _norm(result)
    assert _by_id(result)["eq_use"].semantics.input_equation_ids == ["eq_def"]


def _candidate(candidate_id, block_id, span_start):
    return EquationCandidate(
        candidate_id=candidate_id,
        document_id="doc",
        raw_text="x",
        source_location={"page": 1, "block_id": block_id, "span_start": span_start,
                         "span_end": span_start + 1},
        detection_method=[],
        candidate_score=0.9,
        matched_label=None,
        extraction_status="complete",
        acceptance_status="accepted",
        accepted_equation_id=None,
        merge_target_hint=None,
    )


# ---------------------------------------------------------------------------
# 直前の定義 1 つ
# ---------------------------------------------------------------------------

def test_only_nearest_preceding_definition_is_used():
    first = _equation("eq_first", defined=[DefinedSymbol("u", "defined")])
    middle_user = _equation("eq_mid", used=["u"])
    second = _equation("eq_second", defined=[DefinedSymbol("u", "redefined")])
    late_user = _equation("eq_late", used=["u"])
    result = _result([first, middle_user, second, late_user])
    summary = _norm(result)
    eqs = _by_id(result)
    assert eqs["eq_mid"].semantics.input_equation_ids == ["eq_first"]
    assert eqs["eq_late"].semantics.input_equation_ids == ["eq_second"]
    assert summary["shared_symbol_skipped"].get("earlier_definition_superseded") == 1


# ---------------------------------------------------------------------------
# 値の設定
# ---------------------------------------------------------------------------

def test_value_setting_is_not_used_as_a_definition():
    general = _equation("eq_general", defined=[DefinedSymbol("v", "defined")], raw_text="v = y z")
    setting = _equation("eq_setting", defined=[DefinedSymbol("v", "defined")], raw_text="v = 5")
    user = _equation("eq_use", used=["v"], raw_text="w = v^2")
    result = _result([general, setting, user])
    _norm(result)
    # 直前の「定義」は値の設定 v = 5 だが、一般の定義 v = y z の方を採る。
    assert _by_id(result)["eq_use"].semantics.input_equation_ids == ["eq_general"]


def test_value_setting_detection_is_format_only():
    def rec(text):
        return _equation("eq", raw_text=text)

    assert _is_value_setting(rec("x = 5"))
    assert _is_value_setting(rec(r"y_{1} = y_{2} = 3.1"))
    assert _is_value_setting(rec(r"z = 0.99 \pm 0.01"))
    assert _is_value_setting(rec(r"u = \{0.1, 0.3, 1.0\}~\mathrm{cm}"))
    assert not _is_value_setting(rec("x = y + 1"))
    assert not _is_value_setting(rec("x + y = 0"))
    assert not _is_value_setting(rec(r"x \equiv \{u, v\}, \qquad i = 1"))


# ---------------------------------------------------------------------------
# 共有の基礎
# ---------------------------------------------------------------------------

def _foundation_case(with_other_inputs: bool):
    base = _equation("eq_base", defined=[DefinedSymbol("x", "defined")])
    eqs = [base]
    users = []
    for i in range(SHARED_FOUNDATION_MIN_CONSUMERS):
        if with_other_inputs:
            local = _equation(f"eq_local{i}", defined=[DefinedSymbol(f"y{i}", "defined")])
            eqs.append(local)
            user = _equation(f"eq_user{i}", used=["x", f"y{i}"])
        else:
            user = _equation(f"eq_user{i}", used=["x"])
        eqs.append(user)
        users.append(user)
    return _result(eqs), users


def test_shared_foundation_is_withheld_when_other_inputs_exist():
    result, users = _foundation_case(with_other_inputs=True)
    summary = _norm(result)
    for i, user in enumerate(users):
        assert user.semantics.input_equation_ids == [f"eq_local{i}"]
        assert user.semantics.withheld_input_links == {"eq_base": ["shared_foundation"]}
    assert summary["withheld_counts"]["shared_foundation"] == len(users)


def test_shared_foundation_kept_when_it_is_the_only_upstream():
    result, users = _foundation_case(with_other_inputs=False)
    _norm(result)
    for user in users:
        assert user.semantics.input_equation_ids == ["eq_base"]
        assert user.semantics.withheld_input_links == {}


def test_declared_link_from_foundation_is_never_withheld():
    result, users = _foundation_case(with_other_inputs=True)
    users[0].semantics.input_equation_ids = ["eq_base"]
    _norm(result)
    assert "eq_base" in users[0].semantics.input_equation_ids
    assert "derivation_step" in users[0].semantics.link_provenance["eq_base"]


def test_withheld_links_survive_serialization_and_export():
    result, users = _foundation_case(with_other_inputs=True)
    _norm(result)
    restored = EquationSemanticsResult.from_dict(result.to_dict())
    assert _by_id(restored)["eq_user0"].semantics.withheld_input_links == {
        "eq_base": ["shared_foundation"]
    }
    export = {e["equation_id"]: e for e in result.to_equations_export()}
    assert export["eq_user0"]["withheld_input_links"] == {"eq_base": ["shared_foundation"]}


# ---------------------------------------------------------------------------
# 宣言どうしの循環 / 逆向き
# ---------------------------------------------------------------------------

def test_declared_two_cycle_keeps_symbol_definition_direction():
    # eq_a は x を使い、eq_b が x を定義する（eq_b は eq_a の後ろ — 「where」）。
    eq_a = _equation("eq_a", used=["x"], input_ids=["eq_b"])
    eq_b = _equation("eq_b", defined=[DefinedSymbol("x", "defined")], input_ids=["eq_a"])
    result = _result([eq_a, eq_b])
    _norm(result)
    eqs = _by_id(result)
    assert eqs["eq_a"].semantics.input_equation_ids == ["eq_b"]
    assert eqs["eq_b"].semantics.input_equation_ids == []
    assert eqs["eq_b"].semantics.withheld_input_links == {"eq_a": ["declared_cycle"]}


def test_declared_two_cycle_without_symbol_support_keeps_document_order():
    eq_a = _equation("eq_a", input_ids=["eq_b"])
    eq_b = _equation("eq_b", input_ids=["eq_a"])
    result = _result([eq_a, eq_b])
    _norm(result)
    eqs = _by_id(result)
    assert eqs["eq_b"].semantics.input_equation_ids == ["eq_a"]
    assert eqs["eq_a"].semantics.input_equation_ids == []
    assert eqs["eq_a"].semantics.withheld_input_links == {"eq_b": ["declared_cycle"]}


def test_backward_declared_link_without_cycle_is_preserved():
    early = _equation("eq_early", input_ids=["eq_late"])
    late = _equation("eq_late")
    result = _result([early, late])
    _norm(result)
    assert _by_id(result)["eq_early"].semantics.input_equation_ids == ["eq_late"]
    assert _by_id(result)["eq_early"].semantics.link_provenance["eq_late"] == ["derivation_step"]


# ---------------------------------------------------------------------------
# 冪等
# ---------------------------------------------------------------------------

def test_normalize_twice_is_identical():
    result, _ = _foundation_case(with_other_inputs=True)
    extra_a = _equation("eq_ca", used=["x"], input_ids=["eq_cb"])
    extra_b = _equation("eq_cb", input_ids=["eq_ca"])
    result.equations.extend([extra_a, extra_b])
    _result(result.equations)  # 追加分にも並び順の番号を振る
    _norm(result)
    first = _snapshot(result)
    _norm(result)
    assert _snapshot(result) == first


def test_stale_shared_symbol_input_is_recomputed_not_promoted():
    # 保存済みの成果: eq_use の入力 eq_old は shared_symbol だけの出所を持つ。
    # いまの記号表では eq_old は何も定義しない → 捨てられ、derivation_step に化けない。
    eq_old = _equation("eq_old")
    eq_decl = _equation("eq_decl")
    eq_use = _equation("eq_use", input_ids=["eq_old", "eq_decl"])
    eq_use.semantics.link_provenance = {
        "eq_old": ["shared_symbol"],
        "eq_decl": ["derivation_step", "shared_symbol"],
    }
    eq_use.semantics.link_status = "derived"
    eq_old.semantics.output_equation_ids = ["eq_use"]  # 写しとしての出力（宣言ではない）
    eq_old.semantics.link_status = "axiomatic"
    eq_decl.semantics.link_status = "axiomatic"
    result = _result([eq_old, eq_decl, eq_use])
    _norm(result)
    use = _by_id(result)["eq_use"]
    assert use.semantics.input_equation_ids == ["eq_decl"]
    assert use.semantics.link_provenance == {"eq_decl": ["derivation_step"]}


def test_legacy_record_without_provenance_keeps_all_inputs_and_outputs():
    eq_a = _equation("eq_a", output_ids=["eq_c"])
    eq_b = _equation("eq_b")
    eq_c = _equation("eq_c", input_ids=["eq_b"])
    result = _result([eq_a, eq_b, eq_c])
    _norm(result)
    assert _by_id(result)["eq_c"].semantics.input_equation_ids == ["eq_a", "eq_b"]
