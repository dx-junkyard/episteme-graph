"""論文の図解（PV層）— 素材表の組み立て（非 LLM・決定論）。

設計: ``docs/features/paper_visual_explainer_design.md`` §5。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.visual_explainer_testkit import BACKEND, sample_material, tiny_material

from core.display_projection import INTERNAL_ID_TOKEN_RE  # noqa: E402
from core.visual_explainer import material as material_mod  # noqa: E402


@pytest.fixture(scope="module")
def sample():
    return sample_material()


class TestSampleMaterial:
    def test_has_material_and_handles(self, sample):
        assert sample["has_material"] is True
        assert sample["skipped_reason"] is None
        for prefix in ("B", "T", "E", "Y", "S", "C"):
            assert sample["table"].get(prefix), prefix
            for item in sample["table"][prefix]:
                assert material_mod.HANDLE_RE.match(item["handle"])
                assert item["handle"].startswith(prefix)
                assert item["handle"] in sample["handles"]

    def test_prompt_table_has_no_internal_ids(self, sample):
        text = json.dumps(sample["table"], ensure_ascii=False)
        assert not INTERNAL_ID_TOKEN_RE.search(text)
        assert "tex_b" not in text
        assert "claim_span" not in text

    def test_sections_carry_titles_and_bounded_excerpts(self, sample):
        titles = [s["title"] for s in sample["table"]["S"]]
        assert "Consistency relations" in titles
        assert "Conclusion" in titles
        # 合計の上限の中で、短い節の余りを長い節に回す（IK-1465）。
        total = sum(len(item["excerpt"]) for item in sample["table"]["S"])
        assert total <= material_mod.SECTION_EXCERPT_TOTAL_MAX_CHARS
        # 検査用の全文は切らない（結論の数値は節の全文から照合する）。
        conclusion = next(s for s in sample["sections"].values() if s["title"] == "Conclusion")
        assert "0.92" in conclusion["full_text"]

    def test_thesis_parts_use_support_section_labels(self, sample):
        parts = {item["part"] for item in sample["table"]["T"]}
        assert {"中心の問い", "中心命題", "導出の核", "前提"} <= parts

    def test_equations_carry_reconstruction_mark_and_full_latex(self, sample):
        assert sample["all_equations_reconstructed"] is False
        flags = {item["reconstructed"] for item in sample["table"]["E"]}
        assert flags == {True, False}
        assert "-17.26" in sample["equation_latex_text"]
        for item in sample["table"]["E"]:
            assert len(item["latex"]) <= material_mod.EQUATION_LATEX_MAX_CHARS

    def test_claim_kinds_are_coarse_vocabulary(self, sample):
        kinds = {item["kind"] for item in sample["table"]["C"]}
        assert kinds <= {"結果", "見積もり", "仮定", "定義", "その他"}

    def test_coverage_reports_truncation(self, sample):
        from episteme_graph.agents.coverage_report import is_coverage_report

        for key, report in sample["coverage"].items():
            assert is_coverage_report(report), key
        assert sample["coverage"]["claims"]["truncated"] > 0
        assert sample["coverage"]["claims"]["reasons"] == ["max_claims"]

    def test_original_text_excludes_ai_summaries(self, sample):
        # 骨格・中心命題は AI の要約なので、かぎ括弧の照合先に入れない（§2.3 の 1 つ目の型）。
        assert "診断" not in sample["original_text"]

    def test_deterministic(self, sample):
        again = sample_material()
        assert json.dumps(again["table"], ensure_ascii=False, sort_keys=True) == json.dumps(
            sample["table"], ensure_ascii=False, sort_keys=True
        )


class TestTinyMaterial:
    def test_equation_synthesis_claims_are_excluded(self):
        m = tiny_material()
        texts = [c["text"] for c in m["table"]["C"]]
        assert "B grows with A." in texts
        assert not any("defines" in t for t in texts)

    def test_estimate_claim_kind(self):
        m = tiny_material()
        kinds = {c["text"]: c["kind"] for c in m["table"]["C"]}
        assert kinds["Future surveys will be able to measure C."] == "見積もり"
        assert kinds["B grows with A."] == "結果"

    def test_symbol_meaning_strips_internal_ids(self):
        m = tiny_material()
        meaning = m["table"]["Y"][0]["meaning"]
        assert "tex_b" not in meaning
        assert meaning.startswith("alpha is")

    def test_equation_label_and_handles_resolve_sections(self):
        m = tiny_material()
        e1 = m["table"]["E"][0]
        assert e1["label"] == "式 (1)"
        entry = m["handles"][e1["handle"]]
        assert entry["equation_ids"] == ["eq_one"]
        assert entry["section_ids"] == ["s1"]

    def test_section_handle_does_not_name_equations(self):
        m = tiny_material()
        s = m["table"]["S"][0]
        assert s["equations"]  # 素材表には式の持ち手を載せる
        assert m["handles"][s["handle"]]["equation_ids"] == []  # 照合用の索引では式を名指ししない

    def test_all_reconstructed(self):
        assert tiny_material(reconstructed=True)["all_equations_reconstructed"] is True
        assert tiny_material(reconstructed=False)["all_equations_reconstructed"] is False

    def test_no_skeleton_nor_thesis_skips(self):
        out = material_mod.build_material_from_parts(
            document_id="d",
            artifacts={"document_structure": {"sections": [{"section_id": "s1", "title": "A"}], "blocks": []}},
            claims=[],
        )
        assert out["has_material"] is False
        assert out["skipped_reason"] == "no_source_material"

    def test_language_defaults_to_ja(self):
        out = material_mod.build_material_from_parts(document_id="d", artifacts={}, language="xx")
        assert out["language"] == "ja"
        out = material_mod.build_material_from_parts(document_id="d", artifacts={}, language="en")
        assert out["language"] == "en"

    def test_does_not_mutate_inputs(self):
        artifacts = {"paper_skeleton": {"paper_goal": {"text": "goal"}}}
        before = json.dumps(artifacts)
        material_mod.build_material_from_parts(document_id="d", artifacts=artifacts)
        assert json.dumps(artifacts) == before


class TestModules:
    def test_modules_become_m_handles(self):
        fixture = json.loads(
            (BACKEND / "tests" / "fixtures" / "theory_modules" / "arxiv_2407_01221v2_tex.json").read_text("utf-8")
        )
        from core.theory_modules.builder import build_theory_modules

        dto = build_theory_modules(
            document_id=fixture["document_id"], artifacts=fixture["artifacts"], graph_json=fixture["graph_json"]
        )
        assert dto["available"]
        artifacts = dict(fixture["artifacts"])
        artifacts["paper_skeleton"] = {"paper_goal": {"text": "goal"}}
        m = material_mod.build_material_from_parts(
            document_id=fixture["document_id"], artifacts=artifacts, modules=dto["modules"]
        )
        items = m["table"]["M"]
        assert items
        assert all(item["equations"] for item in items)
        assert not INTERNAL_ID_TOKEN_RE.search(json.dumps(items, ensure_ascii=False))


class _FailingSession:
    def execute(self, *_a, **_k):
        raise RuntimeError("db down")

    def rollback(self):
        self.rolled_back = True


class TestBuildMaterialIO:
    def test_reads_artifacts_and_degrades(self, monkeypatch):
        from core.document_pipeline import persistence

        src = json.loads((BACKEND / "tests" / "fixtures" / "visual_explainer" / "arxiv_2407_01221_material_source.json").read_text("utf-8"))
        calls = {}

        def fake_artifacts(document_id, *, policy="adopted", session=None):
            calls["policy"] = policy
            return src["artifacts"]

        monkeypatch.setattr(persistence, "document_run_artifacts", fake_artifacts)
        monkeypatch.setattr(material_mod, "_load_modules", lambda *_a: (_ for _ in ()).throw(RuntimeError("x")))
        out = material_mod.build_material(_FailingSession(), src["document_id"])
        assert calls["policy"] == "adopted"
        assert out["has_material"] is True
        assert out["language"] == "ja"
        assert "C" not in out["table"]  # 主張が読めなければ主張だけ空
        assert "M" not in out["table"]
        from core.discuss.authoring import compute_source_fingerprint

        assert out["source_fingerprint"] == compute_source_fingerprint(src["artifacts"])

    def test_language_from_adopted_run_options(self, monkeypatch):
        from core.document_pipeline import persistence

        monkeypatch.setattr(
            persistence, "resolve_artifact_runs", lambda session, ids, policy, **_k: {ids[0]: {"run_id": "r1"}}
        )

        class _Session:
            def execute(self, *_a, **_k):
                return SimpleNamespace(fetchone=lambda: ({"language": "en"},))

        assert material_mod._load_language(_Session(), "doc") == "en"
