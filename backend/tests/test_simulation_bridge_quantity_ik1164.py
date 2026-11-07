"""IK-1164 ②③ — 比べた量を台帳候補・確定スコープ・学生向けの一行まで運び、量と主張の対応を事実文で示す。

正本: ``docs/issue_knowledge/entries/IK-1164-*.md``（resolution.note の②③）。

- ③ 共有で立つ台帳候補は ``compared``（記号・記載値・出力・相対差・単位）を持ち、教員の確定で
  スコープの ``precision`` = 「M_max: 出力 2.07138 と記載値 2.07（相対差 0.45%）」・``domain`` =
  理論モジュール名になる。学生向けの一行は「何を何と比べた記録か」を言う（KT7: 内部 ID・記帳者なし）。
- ② 比べた記号が観測系の主張の本文・正規化文・概念名（と平易な別名）のどれにも現れなければ、候補の
  facts と共有の応答に「比べた量（M_max）はこの主張の本文に現れません。」を出す。共有も確定も止めない。

DB・LLM・sim-runner には触らない。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.simulation_bridge import comparator, quantity, schema, service  # noqa: E402
from core.simulation_bridge import store  # noqa: E402
from tests.test_simulation_bridge_store import FakeSession  # noqa: E402

DOC = "dddddddd-dddd-dddd-dddd-dddddddddddd"


def _tov_run(*, wiring_id: str = "", obtained: float = 2.07138, reference_value: float = 2.07) -> dict:
    """配線なしで M_max を論文の記載値と比べた run（sim-sandbox E-0011 の形）。"""
    comparison = comparator.compare(
        {"M_max": obtained, "R_max": 11.2},
        None,
        reference={"M_max": {"value": reference_value, "unit": "M_sun", "source_note": "Table 1"}},
    ).to_dict()
    statement = comparator.comparison_statement(comparison, module_label="TOV 方程式", wiring_name="")
    return {
        "id": "run-tov",
        "program_id": "prog-1",
        "wiring_id": wiring_id,
        "document_id": DOC,
        "inputs": {
            "values": {"Gamma": 2.0, "K": 100.0},
            "reference": {"M_max": {"value": reference_value, "unit": "M_sun", "source_note": "Table 1"}},
        },
        "result": {
            "theory_outputs": {"M_max": obtained, "R_max": 11.2},
            "observed": service.observed_from_theory({"M_max": obtained, "R_max": 11.2}),
            "comparison": comparison,
            "statement": statement,
            "facts": list(comparison["facts"]),
            "reconstructed_inputs": False,
            "wiring_name": "",
        },
    }


class _StoreModule:
    """``ledger_candidates_for_run`` に渡す store の差し替え（追記を記録するだけ）。"""

    SimulationStateError = store.SimulationStateError
    build_ledger_candidate = staticmethod(store.build_ledger_candidate)

    def __init__(self):
        self.appended: list[tuple[str, dict]] = []
        self.marked: list[str] = []

    def append_ledger_candidate(self, session, *, target_type, target_id, candidate, **_kw):
        self.appended.append((target_id, dict(candidate)))
        return dict(candidate)

    def set_run_ledger_candidate(self, session, *, run_id, candidate_id):
        self.marked.append(candidate_id)


# ---------------------------------------------------------------------------
# ③ 比べた量の運搬
# ---------------------------------------------------------------------------


class TestComparedQuantities:
    def test_reference_comparison_is_carried(self):
        compared = quantity.compared_quantities(_tov_run())
        assert compared == [{
            "symbol": "M_max",
            "reference_value": 2.07,
            "obtained_value": 2.07138,
            "relative_diff": pytest.approx(abs(2.07138 - 2.07) / 2.07),
            "unit": "M_sun",
            "axis": "reference",
            "obtained_kind": "theory",
        }]

    def test_nothing_compared_is_empty_list(self):
        run = _tov_run()
        run["inputs"].pop("reference")
        run["result"]["comparison"] = comparator.compare({"M_max": 2.07}, None).to_dict()
        assert quantity.compared_quantities(run) == []

    def test_old_unwired_zero_relative_difference_is_not_compared(self):
        run = _tov_run()
        run["result"]["comparison"]["metrics"]["by_symbol"]["R_max"] = {
            schema.METRIC_RELATIVE_DIFFERENCE: 0.0, schema.METRIC_SEPARATION_RATIO: None,
            schema.METRIC_REFERENCE_DIFFERENCE: None,
        }
        assert quantity.compared_symbols(quantity.compared_quantities(run)) == ["M_max"]

    def test_precision_and_learner_summary_wording(self):
        compared = quantity.compared_quantities(_tov_run())
        assert quantity.precision_text(compared) == "M_max: 出力 2.07138 M_sun と記載値 2.07 M_sun（相対差 0.067%）"
        assert quantity.learner_compared_summary(compared) == "M_max の出力を記載値と比べ、相対差 0.067%"
        without_unit = [dict(compared[0], unit="", relative_diff=0.0045)]
        assert quantity.precision_text(without_unit) == "M_max: 出力 2.07138 と記載値 2.07（相対差 0.45%）"
        two = without_unit + [dict(without_unit[0], symbol="R_1.4", relative_diff=0.012)]
        assert quantity.precision_text(two).count("・") == 1
        assert quantity.precision_text([]) == ""
        assert quantity.learner_compared_summary([]) == ""

    def test_module_label_is_read_from_statement(self):
        assert comparator.module_label_of(_tov_run()["result"]["statement"]) == "TOV 方程式"
        assert comparator.module_label_of("このモデルのもとでは、一致しています。") == ""


class TestCandidateAndConfirm:
    def test_candidate_carries_compared_and_api_exposes_it(self):
        mod = _StoreModule()
        service.ledger_candidates_for_run(
            None, run=_tov_run(), claim_ids=["c1"], created_by="u1", store_module=mod,
        )
        (_cid, cand), = mod.appended
        assert [c["symbol"] for c in cand["compared"]] == ["M_max"]
        assert cand["module_label"] == "TOV 方程式"

        import routes.doubt as doubt

        out = doubt._simulation_candidate_out(cand)
        assert out["compared"] == [{
            "symbol": "M_max", "reference_value": 2.07, "obtained_value": 2.07138,
            "relative_diff": pytest.approx(abs(2.07138 - 2.07) / 2.07), "unit": "M_sun", "axis": "reference",
        }]
        assert doubt._simulation_candidate_out({"candidate_id": "old"})["compared"] == []

    def test_confirm_scope_has_precision_domain_and_compared(self):
        session = FakeSession()
        compared = [dict(quantity.compared_quantities(_tov_run())[0], unit="", relative_diff=0.0045)]
        cand = store.build_ledger_candidate(
            run=_tov_run(), statement="理論モジュール『TOV 方程式』について、模擬観測は論文の記載値と一致しています。",
            level="match", facts=[schema.FACT_NOT_VERIFICATION], reconstructed_inputs=False, created_by="u1",
            level_axis="reference", compared=compared, module_label="TOV 方程式",
        )
        store.append_ledger_candidate(session, target_type="claim", target_id="c1", candidate=cand, document_id=DOC)
        out = store.decide_ledger_candidate(
            session, target_type="claim", target_id="c1", candidate_id=cand["candidate_id"],
            action="confirm", actor_id="t2", document_id=DOC,
        )
        scope = out["scope"]
        assert scope["precision"] == "M_max: 出力 2.07138 と記載値 2.07（相対差 0.45%）"
        assert scope["domain"] == "理論モジュール『TOV 方程式』"
        assert scope["condition"] == "入力 Gamma=2.0, K=100.0"
        assert scope["system"] == "配線なし"
        assert scope["compared"] == compared

    def test_confirm_old_candidate_without_compared_keeps_old_scope(self):
        session = FakeSession()
        cand = store.build_ledger_candidate(
            run=_tov_run(), statement="一致しています。", level="match", facts=[], reconstructed_inputs=False,
            created_by="u1",
        )
        for key in ("compared", "compared_absent", "module_label"):
            cand.pop(key)
        store.append_ledger_candidate(session, target_type="claim", target_id="c1", candidate=cand, document_id=DOC)
        scope = store.decide_ledger_candidate(
            session, target_type="claim", target_id="c1", candidate_id=cand["candidate_id"],
            action="confirm", actor_id="t2", document_id=DOC,
        )["scope"]
        assert scope["precision"] == "" and scope["domain"] == ""
        assert "compared" not in scope


class TestLearnerLine:
    def _scope(self, **kw):
        base = {
            "condition": "入力 Gamma=2.0, K=100.0",
            "domain": "理論モジュール『TOV 方程式』",
            "precision": "M_max: 出力 2.07138 と記載値 2.07（相対差 0.45%）",
            "system": "配線なし",
            "recorded_by": "teacher-uuid",
            "compared": [{"symbol": "M_max", "reference_value": 2.07, "obtained_value": 2.07138,
                          "relative_diff": 0.0045, "unit": "", "axis": "reference", "obtained_kind": "theory"}],
        }
        base.update(kw)
        return base

    def test_simulation_scope_says_what_was_compared(self):
        import routes.doubt as doubt

        scope = doubt._scope_out(self._scope())
        line = doubt._learner_fact_line("claim", "indirectly_supported", [scope])
        assert line == (
            # IK-1187: どんな実行で・何の値を何の値と比べたか・SB1 の固定文
            "この内容には検証シミュレーションの記録があります（配線なし（模擬観測は理論の出力そのもの）の実行 1 回で、M_max の出力 2.07138 を"
            "論文の記載値 2.07 と比べ、相対差 0.45%。記録された条件: 入力 Gamma=2.0, K=100.0）。"
            "シミュレーションの一致は検証ではなく、分析の妥当性の候補にとどまります。"
        )
        # KT7: 記帳者・内部 ID を出さない
        assert "teacher-uuid" not in line and "run" not in line

    def test_scope_without_compared_keeps_condition_wording(self):
        import routes.doubt as doubt

        scope = doubt._scope_out(self._scope(compared=None))
        assert "compared" not in scope
        line = doubt._learner_fact_line("claim", "indirectly_supported", [scope])
        assert line == "この内容には検証の記録（記録された条件: 「入力 Gamma=2.0, K=100.0」）があります。"

    def test_learner_projection_drops_compared_numbers_from_scopes(self):
        # 学習者向けの scopes は 4 軸だけ（compared の生の数値列は一行の文でだけ言う）
        import inspect

        import routes.doubt as doubt

        src = inspect.getsource(doubt.learner_ledger_line)
        assert 'k in ("condition", "domain", "precision", "system")' in src


# ---------------------------------------------------------------------------
# ② 比べた量と主張の対応
# ---------------------------------------------------------------------------

CHI_EFT_CLAIM = {
    "text": "Chiral EFT constrains the pressure of neutron matter between 1 and 2 n_0.",
    "normalized_text": "χEFT は 1–2ρ₀ の中性子物質の圧力を制約する",
    "concepts": ["chiral effective field theory", {"name": "neutron matter"}],
}


class TestQuantityClaimMatch:
    @pytest.mark.parametrize("claim", [
        {"text": "The maximum mass reaches 2.06 solar masses.", "normalized_text": "", "concepts": []},
        {"text": "", "normalized_text": "最大質量は 2.06 M☉ に達する", "concepts": []},
        {"text": "We obtain $M_{\\rm max} = 2.06\\,M_\\odot$.", "normalized_text": "", "concepts": []},
        {"text": "M_max is 2.06", "normalized_text": "", "concepts": []},
        {"text": "x", "normalized_text": "", "concepts": [{"name": "Maximum mass"}]},
    ])
    def test_symbol_or_alias_found(self, claim):
        assert quantity.symbol_in_claim("M_max", claim)

    def test_absent_symbols(self):
        compared = [{"symbol": "M_max"}]
        assert quantity.absent_symbols(compared, CHI_EFT_CLAIM) == ["M_max"]
        # 本文が引けないときは判定しない（事実文を出さない）
        assert quantity.absent_symbols(compared, None) == []
        assert quantity.absent_symbols(compared, {"text": "", "normalized_text": "", "concepts": []}) == []
        # 1 つでも現れれば空
        both = compared + [{"symbol": "n_0"}]
        assert quantity.absent_symbols(both, CHI_EFT_CLAIM) == []

    def test_single_letter_symbol_is_case_sensitive(self):
        assert not quantity.symbol_in_claim("A", {"text": "a dense star", "normalized_text": ""})
        assert quantity.symbol_in_claim("R", {"text": "R grows with the radius", "normalized_text": ""})

    def test_mismatch_fact_in_candidate_and_share_facts(self, monkeypatch):
        monkeypatch.setattr(service, "claim_texts", lambda s, ids: {"c1": dict(CHI_EFT_CLAIM)})
        mod = _StoreModule()
        share_facts: list[str] = []
        service.ledger_candidates_for_run(
            None, run=_tov_run(), claim_ids=["c1"], created_by="u1", store_module=mod, share_facts=share_facts,
        )
        (_cid, cand), = mod.appended
        assert cand["facts"][0] == "比べた量（M_max）はこの主張の本文に現れません。"
        assert cand["compared_absent"] == ["M_max"]
        assert share_facts == ["比べた量（M_max）は主張「χEFT は 1–2ρ₀ の中性子物質の圧力を制約する」の本文に現れません。"]
        # 共有も候補も止めない
        assert cand["status"] == "candidate" and mod.marked

    def test_no_mismatch_fact_when_symbol_appears(self, monkeypatch):
        monkeypatch.setattr(service, "claim_texts", lambda s, ids: {
            "c1": {"text": "The maximum mass is 2.06 M_sun.", "normalized_text": "", "concepts": []},
        })
        mod = _StoreModule()
        share_facts: list[str] = []
        service.ledger_candidates_for_run(
            None, run=_tov_run(), claim_ids=["c1"], created_by="u1", store_module=mod, share_facts=share_facts,
        )
        (_cid, cand), = mod.appended
        assert not any("現れません" in f for f in cand["facts"])
        assert cand["compared_absent"] == []
        assert share_facts == []

    def test_claim_texts_is_fail_soft(self):
        class _Broken:
            rolled_back = False

            def execute(self, *a, **k):
                raise RuntimeError("no table")

            def rollback(self):
                self.rolled_back = True

        broken = _Broken()
        assert service.claim_texts(broken, ["c1"]) == {}
        assert broken.rolled_back


# ---------------------------------------------------------------------------
# ① 第 4 段 D（結果の量の文）— core/doubt/observation_targets
# ---------------------------------------------------------------------------

from core.doubt import observation_targets  # noqa: E402


class _Result:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _ClaimsSession:
    """D段の SQL（``parent_claim_id IS NOT NULL`` を含む）と本文ラベルだけに答える fake。"""

    def __init__(self, claims, graph=None, claim_type_rows=()):
        # claims: [(id, doc, text, parent, claim_type, origin)]
        self.claims = claims
        self.graph = graph
        self.claim_type_rows = list(claim_type_rows)

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "theory_component_graphs" in sql and "SELECT document_id" in sql:
            return _Result([("doc-1", self.graph)] if self.graph else [])
        if "parent_claim_id IS NOT NULL" in sql:
            return _Result([(c[0], c[1], c[2], c[3], c[4]) for c in self.claims])
        if "claim_type = ANY" in sql:
            return _Result(self.claim_type_rows)
        if "COALESCE(NULLIF(normalized_text" in sql:
            return _Result([(c[0], c[2]) for c in self.claims])
        if "COALESCE(origin" in sql:
            return _Result([(c[0], c[5], c[4]) for c in self.claims])
        return _Result([])

    def rollback(self):
        pass


TOV_CLAIMS = [
    ("parent-1", "doc-1",
     r"Across $N=15$ runs, we find a maximum mass $M_\mathrm{max}=2.06^{+0.07}_{-0.09}$ and $R_{1.4}=12.85$ km.",
     "", "main_result", "claim_object"),
    ("child-mmax", "doc-1",
     r"Across $N=15$ independent training runs, the inferred neutron star maximum mass is $M_\mathrm{max}=2.06^{+0.07}_{-0.09}$ (68% CI).",
     "parent-1", "main_result", "atomic_rewrite"),
    ("child-r14", "doc-1",
     r"Across $N=15$ independent training runs, the inferred radius of a 1.4 $M_\odot$ star is $R_{1.4}=12.85^{+0.03}_{-0.06}$ km.",
     "parent-1", "main_result", "atomic_rewrite"),
    ("def-eps", "doc-1",
     r"where $\varepsilon_\mathrm{join}\approx 75$ MeV/fm$^3$ marks the crust-core junction.",
     "", "definition", "claim_object"),
    ("res-words", "doc-1", "The inferred EOS satisfies causality.", "", "result", "atomic_rewrite"),
    ("synth", "doc-1", r"An equation of this paper gives $M_\mathrm{max}=2.0$.", "", "result_claim", "equation_synthesis"),
]


class TestResultClaimStage:
    def test_quantities_are_read_from_text(self):
        assert observation_targets.result_quantities_of(TOV_CLAIMS[1][2]) == ["M_max"]
        assert observation_targets.result_quantities_of(TOV_CLAIMS[2][2]) == ["R_1.4"]
        assert observation_targets.result_quantities_of(r"$\Lambda_{1.4}=684$") == ["Λ_1.4"]
        assert observation_targets.result_quantities_of("Mmax = 2.06 (+0.07/-0.09)") == ["Mmax"]
        # 件数・添字（N=15・z=0）は量に数えない
        assert observation_targets.result_quantities_of("Across $N=15$ runs at z=0.") == []

    def test_result_claims_only_when_requested(self):
        session = _ClaimsSession(TOV_CLAIMS)
        assert observation_targets.observation_claim_targets(session, document_ids=["doc-1"]) == []

    def test_result_claims_with_parent_dedupe_and_exclusions(self):
        session = _ClaimsSession(TOV_CLAIMS)
        got = observation_targets.observation_claim_targets(
            session, document_ids=["doc-1"], include_result_claims=True
        )
        by_id = {g["claim_id"]: g for g in got}
        # atomic の子がある親は外す・定義文（ε_join≈75 MeV/fm³）は拾わない・数値の無い結果文と式の合成は外す
        assert sorted(by_id) == ["child-mmax", "child-r14"]
        assert by_id["child-mmax"]["identified_via"] == "result_claim"
        assert by_id["child-mmax"]["result_quantities"] == ["M_max"]
        assert by_id["child-r14"]["result_quantities"] == ["R_1.4"]

    def test_earlier_stage_wins_over_result_stage(self):
        session = _ClaimsSession(TOV_CLAIMS, claim_type_rows=[("child-mmax", "doc-1")])
        got = observation_targets.observation_claim_targets(
            session, document_ids=["doc-1"], include_result_claims=True
        )
        mmax = next(g for g in got if g["claim_id"] == "child-mmax")
        assert mmax["identified_via"] == "claim_type"
        assert "result_quantities" not in mmax


class TestTargetsForSymbols:
    TARGETS = [
        {"claim_id": "obs", "label": "χEFT の観測", "identified_via": "dsl_measures"},
        {"claim_id": "child-mmax", "label": "M_max の文", "identified_via": "result_claim",
         "result_quantities": ["M_max"]},
        {"claim_id": "child-r14", "label": "R_1.4 の文", "identified_via": "result_claim",
         "result_quantities": ["R_1.4"]},
        {"claim_id": "lam", "label": "Λ の文", "identified_via": "result_claim", "result_quantities": ["Λ_1.4"]},
    ]

    def test_result_claims_are_kept_only_for_matching_outputs(self):
        got = service.targets_for_symbols(self.TARGETS, ["M_max", "R_max"])
        assert [g["claim_id"] for g in got] == ["obs", "child-mmax"]
        assert got[1]["note"] == "この論文の結果の文（M_max）"
        assert "note" not in got[0]

    def test_spelling_variants_match_but_prefixes_do_not(self):
        assert [g["claim_id"] for g in service.targets_for_symbols(self.TARGETS, ["Mmax"])] == ["obs", "child-mmax"]
        assert [g["claim_id"] for g in service.targets_for_symbols(self.TARGETS, ["Lambda_1.4"])] == ["obs", "lam"]
        # 部分一致では当てない（M を M_max に当てない）
        assert [g["claim_id"] for g in service.targets_for_symbols(self.TARGETS, ["M", "R"])] == ["obs"]
        assert [g["claim_id"] for g in service.targets_for_symbols(self.TARGETS, [])] == ["obs"]

    def test_symbols_from_program_and_run(self):
        program = {"io_contract": {"outputs": [{"symbol": "M_max"}, "R_1.4", {"symbol": "M_max"}]}}
        assert service.program_output_symbols(program) == ["M_max", "R_1.4"]
        assert service.program_output_symbols({}) == []
        assert service.run_quantity_symbols(_tov_run()) == ["M_max", "R_max"]

    def test_absent_fact_is_not_raised_for_the_matching_result_claim(self, monkeypatch):
        # ①の記帳先（結果の文）に付けると、②の「本文に現れません」は出ない
        monkeypatch.setattr(service, "claim_texts", lambda s, ids: {
            "child-mmax": {"text": TOV_CLAIMS[1][2], "normalized_text": "", "concepts": []},
        })
        mod = _StoreModule()
        share_facts: list[str] = []
        service.ledger_candidates_for_run(
            None, run=_tov_run(), claim_ids=["child-mmax"], created_by="u1", store_module=mod,
            share_facts=share_facts,
        )
        (_cid, cand), = mod.appended
        assert cand["compared_absent"] == []
        assert not any("現れません" in f for f in cand["facts"])
        assert share_facts == []


class TestWidenedSymbolsIk1181:
    def test_request_symbols_include_reference_and_prediction(self):
        got = service.request_quantity_symbols(
            {"io_contract": {}},
            reference={"M_\\mathrm{max}": {"value": 2.062, "unit": "M☉"}},
            prediction=[{"symbol": "R_{1.4}", "value": 12.0}],
        )
        assert got == ["M_\\mathrm{max}", "R_{1.4}"]
        kept = service.targets_for_symbols(TestTargetsForSymbols.TARGETS, got)
        assert [t["claim_id"] for t in kept] == ["obs", "child-mmax", "child-r14"]

    def test_history_symbols_from_programs_and_past_runs(self):
        programs = [{"io_contract": {"outputs": []}}, {"io_contract": {"outputs": [{"symbol": "P_c"}]}}]
        runs = [{
            "result": {"theory_outputs": {"M_\\mathrm{max}": 2.07, "R_at_M_max": 11.0}},
            "inputs": {"reference": {"R_{1.4}": {"value": 12.85}}},
            "prediction": [{"symbol": "Lambda_1.4", "value": 600}],
        }]
        assert service.history_quantity_symbols(programs, runs) == [
            "P_c", "M_\\mathrm{max}", "R_at_M_max", "R_{1.4}", "Lambda_1.4",
        ]
        assert service.history_quantity_symbols([], []) == []
