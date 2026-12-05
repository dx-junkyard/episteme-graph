"""一致の軸が未測定で記載値の軸が測れている実行の statement と台帳候補（sim-sandbox E-0011 / IK-1165）。

配線なしで論文の記載値と比べた実行は reference_level=match なのに、statement と候補の level が
「一致の度合いは測れませんでした / unmeasured」になっていた。共有は記載値の軸が測れていることを理由に
候補を作るので、候補の文と段階もその軸で言う。数値は文に入れない（SB1）。確定の上限は不変（SB1）。
"""

from __future__ import annotations

from core.simulation_bridge import comparator, schema, service, store

GOOD = "def simulate(inputs, params):\n    return {'M': 2.0714}\n"


class _OkSandbox:
    def run(self, source, *, entrypoint, inputs, params, seed):
        return schema.SandboxResult(status=schema.RUN_STATUS_SUCCEEDED, outputs={"M": 2.0714}, facts=[], error="")


def _reference_only_run():
    return service.run_pipeline(
        program={"source_code": GOOD, "provenance": {}}, catalog={}, values={}, params={},
        instrument_params=None, reference={"M": {"value": 2.062, "unit": "M_sun"}}, seed=1,
        sandbox_client=_OkSandbox(), wiring=None, module_label="L_TOV",
    )


class TestStatementAxis:
    def test_agreement_measured_wins(self):
        c = {"agreement_level": "rough", "reference_level": "match"}
        assert comparator.statement_axis(c) == ("agreement", "rough")

    def test_reference_used_when_agreement_unmeasured(self):
        c = {"agreement_level": "unmeasured", "reference_level": "diverge"}
        assert comparator.statement_axis(c) == ("reference", "diverge")

    def test_both_unmeasured(self):
        assert comparator.statement_axis({}) == ("agreement", "unmeasured")
        assert comparator.statement_axis(None) == ("agreement", "unmeasured")
        assert comparator.statement_axis({"agreement_level": "x", "reference_level": "y"}) == ("agreement", "unmeasured")

    def test_reference_statement_is_closed_world_and_has_no_digits(self):
        c = comparator.compare({"M": 2.0714}, None, reference={"M": {"value": 2.062}})
        assert (c.agreement_level, c.reference_level) == ("unmeasured", "match")
        s = comparator.comparison_statement(c, module_label="L_TOV", wiring_name="")
        assert s == schema.FACT_CLOSED_WORLD_PREFIX + "理論モジュール『L_TOV』について、模擬観測は論文の記載値と一致しています。"
        assert not any(ch.isdigit() for ch in s.replace("L_TOV", ""))
        assert schema.AGREEMENT_FACTS["unmeasured"] not in s


class TestPipelineAndCandidate:
    def test_run_statement_says_reference_and_facts_keep_agreement_unmeasured(self):
        status, result, _ = _reference_only_run()
        assert status == schema.RUN_STATUS_SUCCEEDED
        assert "論文の記載値と一致しています" in result["statement"]
        # statement が言う記載値の文は facts で 1 つに畳み、一致の軸が測れなかった事実は facts に残す
        assert not any("論文の記載値と一致しています" in f for f in result["facts"])
        assert any(schema.AGREEMENT_FACTS["unmeasured"] in f for f in result["facts"])
        assert schema.FACT_NOT_VERIFICATION in result["facts"]

    def test_candidate_level_and_statement_follow_reference_axis(self):
        _, result, _ = _reference_only_run()
        built: list[dict] = []

        class _Store:
            SimulationStateError = store.SimulationStateError

            @staticmethod
            def build_ledger_candidate(**kw):
                cand = store.build_ledger_candidate(**kw)
                built.append(cand)
                return cand

            @staticmethod
            def append_ledger_candidate(session, **kw):
                return kw["candidate"]

            @staticmethod
            def set_run_ledger_candidate(session, **kw):
                return None

        run = {"id": "r1", "document_id": "d1", "program_id": "p1", "inputs": {"values": {"K": 235}}, "result": result}
        out = service.ledger_candidates_for_run(
            None, run=run, claim_ids=["c1"], created_by="u1", store_module=_Store
        )
        assert len(out) == 1
        cand = built[0]
        assert cand["level"] == "match"
        assert cand["level_axis"] == "reference"
        assert "論文の記載値と一致しています" in cand["statement"]
        assert schema.AGREEMENT_FACTS["unmeasured"] not in cand["statement"]

    def test_legacy_statement_is_rewritten_for_candidate(self):
        legacy = schema.closed_world("理論モジュール『L』について、" + schema.AGREEMENT_FACTS["unmeasured"])
        result = {
            "statement": legacy,
            "comparison": {"agreement_level": "unmeasured", "separation_level": "unmeasured", "reference_level": "rough"},
        }
        assert service.candidate_statement(result) == (
            schema.FACT_CLOSED_WORLD_PREFIX + "理論モジュール『L』について、模擬観測は論文の記載値とおおむね一致しています。"
        )

    def test_agreement_statement_unchanged(self):
        result = {"statement": "S", "comparison": {"agreement_level": "match", "reference_level": "diverge"}}
        assert service.candidate_statement(result) == "S"

    def test_build_candidate_defaults_level_axis_to_agreement(self):
        cand = store.build_ledger_candidate(
            run={"id": "r"}, statement="s", level="match", facts=[], reconstructed_inputs=False, created_by="u"
        )
        assert cand["level_axis"] == "agreement"
