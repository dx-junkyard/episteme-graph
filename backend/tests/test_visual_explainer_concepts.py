"""論文の図解 — 「この論文ならではの概念」の図（AI が自由に描く SVG・設計書 §21）。

確かめること:
- SVG はサニタイザを通ったものだけが保存形になる（script・外部参照・viewBox なしは落ちる）。
- 概念は節の本文の逐語引用を持つものだけ（引用が原文に無い概念は描く前に落とす）。
- 図の中の文字にも本体と同じ検査が掛かる（内部 ID・挙げた節に無い数値）。
- 本体の生成の語彙には自由描画と特有の概念を入れない（concepts.py だけが作る）。
- builder は本体の図が決まったあとで概念の図を足し、別の 1 コールで照合し、図ごとの印で保存に渡す。
- 学習者向けの投影は、照合が行われ指摘の付かなかった概念の図だけを出す。
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from tests.visual_explainer_testkit import picture_drafts, sample_drafts, sample_material, tiny_material

from core import element_explanations as ee
from core.label_vocab import PLATE_FREEFORM_NOTICE, PLATE_SECTION_LABELS
from core.visual_explainer import builder, concepts, freeform, projection, schema, store
from core.visual_explainer import validator as v

GOOD_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540">'
    '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#0b1d3a"/><stop offset="1" stop-color="#1f4e79"/></linearGradient></defs>'
    '<rect x="0" y="0" width="960" height="540" fill="url(#bg)"/>'
    '<circle cx="480" cy="270" r="120" fill="#f2c14e" opacity="0.9"/>'
    '<text x="480" y="470" font-size="24" font-family="sans-serif" fill="#ffffff" text-anchor="middle">量 B</text>'
    "</svg>"
)


def _quote(material: dict) -> str:
    """素材の最初の節の本文から取った逐語引用。"""
    for section in material["sections"].values():
        text = " ".join(str(section.get("full_text") or "").split())
        if len(text) >= 12:
            return text[:40]
    raise AssertionError("fixture has no section text")


def _concept(material: dict, **over) -> dict:
    base = {
        "name": "量 B の決まり方",
        "explanation": "量 B がどう決まるかを表す、この論文の要の考え方です。",
        "narration": "ここでは量 B の決まり方を見ます。",
        "visual_idea": "中央に大きな円を置き、下に名前を添える。",
        "evidence_quotes": [_quote(material)],
        "source_handles": [],
    }
    base.update(over)
    return base


class TestFreeformSpec:
    def test_clean_svg_passes_and_keeps_gradient(self):
        cleaned = freeform.clean_svg(GOOD_SVG)
        assert "linearGradient" in cleaned and "viewBox" in cleaned

    @pytest.mark.parametrize(
        "bad",
        [
            GOOD_SVG.replace("<circle", "<script>alert(1)</script><circle"),
            GOOD_SVG.replace("<circle", '<image href="http://example.com/a.png"/><circle'),
            GOOD_SVG.replace(' viewBox="0 0 960 540"', ""),
            GOOD_SVG.replace("<circle", '<circle onclick="x()"'),
            "",
        ],
    )
    def test_unsafe_svg_is_rejected(self, bad):
        with pytest.raises(freeform.SvgRejected):
            freeform.clean_svg(bad)
        with pytest.raises(ValueError):
            schema.validate_spec("freeform", {"svg": bad, "alt": ""})

    def test_svg_texts_reads_labels_not_markup(self):
        assert freeform.svg_texts(GOOD_SVG) == ["量 B"]
        assert freeform.svg_texts("not xml") == []

    def test_freeform_is_outside_the_generation_vocabulary(self):
        assert "freeform" not in schema.PLATE_TYPES
        assert "freeform" not in schema.SPEC_MODELS  # 生成の 1 コールの出力（wire）に入らない
        assert schema.CONCEPT_SECTION not in schema.PLATE_SECTIONS
        assert "freeform" in schema.STORED_PLATE_TYPES
        assert schema.CONCEPT_SECTION in schema.STORED_PLATE_SECTIONS
        assert PLATE_SECTION_LABELS["concept"]

    def test_visible_strings_use_labels_and_alt(self):
        plate = {"plate_type": "freeform", "title": "題", "spec": {"svg": GOOD_SVG, "alt": "円の絵"}}
        strings = v.plate_visible_strings(plate)
        assert "量 B" in strings and "円の絵" in strings
        assert not any("<svg" in s for s in strings)


class TestCheckConcept:
    def test_good_concept_becomes_a_stored_plate(self):
        material = tiny_material()
        plate, reason = concepts.check_concept(_concept(material), {"svg": GOOD_SVG, "alt": "円"}, material)
        assert reason is None
        assert plate["plate_type"] == "freeform" and plate["section"] == "concept"
        assert plate["sources"] and plate["sources"][0]["evidence_quote"]
        schema.PlateDraft.model_validate({k: plate[k] for k in schema.PlateDraft.model_fields})

    def test_concept_without_verbatim_quote_is_dropped(self):
        material = tiny_material()
        plate, reason = concepts.check_concept(
            _concept(material, evidence_quotes=["この文は論文にありません。"]), {"svg": GOOD_SVG, "alt": ""}, material
        )
        assert plate is None and reason["reason"] == concepts.REASON_NO_QUOTE

    def test_unsafe_svg_is_dropped(self):
        material = tiny_material()
        bad = GOOD_SVG.replace("<circle", "<script>1</script><circle")
        plate, reason = concepts.check_concept(_concept(material), {"svg": bad, "alt": ""}, material)
        assert plate is None and reason["reason"] == concepts.REASON_SVG

    def test_internal_id_in_picture_text_is_dropped(self):
        material = tiny_material()
        svg = GOOD_SVG.replace("量 B", "eq_tex_12")
        plate, reason = concepts.check_concept(_concept(material), {"svg": svg, "alt": ""}, material)
        assert plate is None and reason["reason"] == concepts.REASON_TEXT

    def test_number_not_in_cited_section_is_dropped(self):
        material = tiny_material()
        svg = GOOD_SVG.replace("量 B", "98765.4 倍")
        plate, reason = concepts.check_concept(_concept(material), {"svg": svg, "alt": ""}, material)
        assert plate is None and reason["reason"] == concepts.REASON_NUMBER


class TestMerge:
    def test_inserts_after_stage_and_term_and_remaps_findings(self):
        plates = [
            {"order": 0, "section": "stage", "plate_type": "scene", "title": "a"},
            {"order": 1, "section": "term", "plate_type": "peaks", "title": "b"},
            {"order": 2, "section": "result", "plate_type": "peaks", "title": "c"},
        ]
        concept = [{"section": "concept", "plate_type": "freeform", "title": "x"}]
        findings = [{"kind": "error", "plate_order": 2}, {"kind": "clarity", "plate_order": None}]
        merged, moved, orders = concepts.merge_concept_plates(plates, findings, concept)
        assert [p["title"] for p in merged] == ["a", "b", "x", "c"]
        assert [p["order"] for p in merged] == [0, 1, 2, 3]
        assert orders == [2]
        assert moved == [{"kind": "error", "plate_order": 3}, {"kind": "clarity", "plate_order": 0}]
        assert plates[2]["order"] == 2  # 入力は変えない


class FakeLLM:
    """本体の生成・照合と、概念の選択・描画を出力の形で出し分ける。"""

    def __init__(self, generations, picks, drawings, findings=None, verify_error_on=None):
        self.generations = list(generations)
        self.picks = picks
        self.drawings = list(drawings)
        self.findings = findings or []
        self.verify_error_on = verify_error_on
        self.kinds = []

    def __call__(self, messages, response_format, model=None, **_kw):
        if response_format is schema.ReviewLLMWire:
            self.kinds.append("verify")
            if self.verify_error_on == self.kinds.count("verify"):
                raise RuntimeError("verify down")
            return schema.ReviewLLMOutput.model_validate({"findings": self.findings})
        if response_format is concepts.ConceptPicksOutput:
            self.kinds.append("select")
            if isinstance(self.picks, Exception):
                raise self.picks
            return {"concepts": self.picks}
        if response_format is concepts.ConceptDrawing:
            self.kinds.append("draw")
            return self.drawings.pop(0)
        self.kinds.append("generate")
        return schema.PlatesLLMOutput.model_validate({"plates": self.generations.pop(0)})


class FakeSession:
    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture
def env(monkeypatch):
    state = {"saved": [], "material": sample_material()}
    monkeypatch.setattr(builder, "get_session", lambda: FakeSession())
    monkeypatch.setattr(builder, "build_material", lambda session, document_id: state["material"])
    monkeypatch.setattr(store, "list_plates", lambda session, document_id, statuses=None: [])

    def fake_save(session, document_id, plates, **kwargs):
        state["saved"].append({"plates": plates, **kwargs})
        return [f"id-{i}" for i, _ in enumerate(plates)]

    monkeypatch.setattr(store, "save_candidates", fake_save)
    monkeypatch.setattr(builder, "_max_concepts", lambda: 2)
    return state


def _main_drafts(material) -> list[dict]:
    keep = {"glance", "range"}
    return [d for d in sample_drafts(material) if d["plate_type"] in keep] + picture_drafts(
        material, ("apparatus", "question_fork", "elimination", "peaks", "mix_separate")
    )


def _run(fake, **kwargs):
    with patch("core.visual_explainer.builder.generate_text_with_structured_output", fake):
        return builder.build_and_store_plates("doc-1", user_id="u-1", **kwargs)


class TestBuilderWithConcepts:
    def test_concept_plate_is_added_and_verified_separately(self, env):
        material = env["material"]
        fake = FakeLLM([_main_drafts(material)], [_concept(material)], [{"svg": GOOD_SVG, "alt": "円"}])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds == ["generate", "verify", "select", "draw", "verify"]
        plates = env["saved"][0]["plates"]
        concept = [p for p in plates if p["plate_type"] == "freeform"]
        assert len(concept) == 1 and concept[0]["section"] == "concept"
        assert concept[0]["flags"]["verified_separately"] is True
        assert [p["order"] for p in plates] == list(range(len(plates)))
        # 本体の図には図ごとの印を付けない（引数の verification_ran が効く）。
        assert all("verified_separately" not in p["flags"] for p in plates if p["plate_type"] != "freeform")

    def test_concept_verification_failure_keeps_plate_but_marks_unverified(self, env):
        material = env["material"]
        fake = FakeLLM(
            [_main_drafts(material)], [_concept(material)], [{"svg": GOOD_SVG, "alt": ""}], verify_error_on=2
        )
        out = _run(fake)
        assert out["status"] == "saved" and out["verification_ran"] is True
        concept = [p for p in env["saved"][0]["plates"] if p["plate_type"] == "freeform"][0]
        assert concept["flags"]["verified_separately"] is False

    def test_unquoted_concept_is_dropped_before_drawing(self, env):
        material = env["material"]
        fake = FakeLLM([_main_drafts(material)], [_concept(material, evidence_quotes=["論文に無い文です。"])], [])
        out = _run(fake)
        assert out["status"] == "saved"
        assert "draw" not in fake.kinds
        assert all(p["plate_type"] != "freeform" for p in env["saved"][0]["plates"])
        assert any(d["reason"] == concepts.REASON_NO_QUOTE for d in out["dropped"])

    def test_unsafe_svg_gets_one_redraw_then_drops(self, env):
        material = env["material"]
        bad = {"svg": GOOD_SVG.replace("<circle", "<script>1</script><circle"), "alt": ""}
        fake = FakeLLM([_main_drafts(material)], [_concept(material)], [bad, bad])
        out = _run(fake)
        assert fake.kinds.count("draw") == concepts.MAX_LLM_CALLS_PER_CONCEPT
        assert all(p["plate_type"] != "freeform" for p in env["saved"][0]["plates"])
        assert out["status"] == "saved"

    def test_selection_failure_does_not_stop_main_plates(self, env):
        material = env["material"]
        fake = FakeLLM([_main_drafts(material)], RuntimeError("down"), [])
        out = _run(fake)
        assert out["status"] == "saved"
        assert len(env["saved"][0]["plates"]) == 7

    def test_include_concepts_false_makes_no_concept_calls(self, env):
        fake = FakeLLM([_main_drafts(env["material"])], [], [])
        _run(fake, include_concepts=False)
        assert fake.kinds == ["generate", "verify"]

    def test_llm_call_budget(self):
        assert builder.max_concept_llm_calls(0) == 0
        assert builder.max_concept_llm_calls(3) == 1 + 3 * concepts.MAX_LLM_CALLS_PER_CONCEPT + 1


def _row(plate: dict, *, status="candidate", verified=True, findings=None) -> dict:
    return {
        "id": "p-1",
        "role": ee.ROLE_VISUAL_PLATE,
        "status": status,
        "body": plate["caption"],
        "evidence": {
            "plate_type": plate["plate_type"],
            "order": 0,
            "title": plate["title"],
            "spec": plate["spec"],
            "narration": plate["narration"],
            "section": plate["section"],
            "general_note": "",
            "overlay": plate["overlay"],
            "sources": plate["sources"],
            "notes": [],
            "flags": {"verification_ran": verified},
            "review_findings": findings or [],
            "language": "ja",
        },
    }


class TestProjection:
    def _plate(self):
        material = tiny_material()
        plate, _ = concepts.check_concept(_concept(material), {"svg": GOOD_SVG, "alt": "円"}, material)
        return plate

    def test_learner_gets_verified_concept_plate_with_notice(self):
        got = projection.project_plates_for_learner([_row(self._plate())], audio_flags={})
        assert len(got) == 1
        assert got[0]["section"] == "concept" and got[0]["section_label"] == PLATE_SECTION_LABELS["concept"]
        assert got[0]["schematic_notice"] == PLATE_FREEFORM_NOTICE
        assert got[0][schema.SPEC_KEY]["svg"].startswith("<svg")

    def test_learner_does_not_get_unverified_or_flagged_concept_plate(self):
        assert projection.project_plates_for_learner([_row(self._plate(), verified=False)], audio_flags={}) == []
        flagged = _row(self._plate(), findings=[{"kind": "error", "plate_order": 0, "quoted_text": "x"}])
        assert projection.project_plates_for_learner([flagged], audio_flags={}) == []


class TestStoreFlag:
    def test_per_plate_verification_flag_overrides_argument(self, monkeypatch):
        material = tiny_material()
        plate, _ = concepts.check_concept(_concept(material), {"svg": GOOD_SVG, "alt": ""}, material)
        plate["flags"]["verified_separately"] = False
        captured = {}
        monkeypatch.setattr(store, "dismissed_plate_keys", lambda session, document_id: set())

        def fake_insert(session, document_id, items):
            captured["items"] = items
            return [{"id": "x"}]

        monkeypatch.setattr(ee, "insert_candidates", fake_insert)
        store.save_candidates(
            None, "doc", [plate], created_by="t", source_fingerprint="fp", language="ja",
            review_findings=[], verification_ran=True,
        )
        evidence = captured["items"][0]["evidence"]
        assert evidence["flags"]["verification_ran"] is False
        assert evidence["section"] == "concept" and evidence["plate_type"] == "freeform"


class TestFrontendWiring:
    """画面の配線（静的）: 自由描画は画像として出し、渡り歩く画面から図解を開ける。"""

    ROOT = __import__("pathlib").Path(__file__).resolve().parents[2] / "frontend" / "public"

    def _read(self, rel: str) -> str:
        return (self.ROOT / rel).read_text(encoding="utf-8")

    def test_freeform_is_rendered_as_image_not_inner_html(self):
        src = self._read("js/paper-plates.js")
        start = src.index("function renderFreeform(")
        block = src[start : src.index("function renderGlance(")]
        assert "freeform: renderFreeform" in src
        assert '"data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg)' in block
        assert 'doc.createElement("img")' in block
        assert "innerHTML" not in block and "DOMParser" not in block
        assert "schematic_notice" in block  # 注記の文言はサーバの値

    def test_knowledge_space_opens_plates_on_click_only(self):
        src = self._read("js/knowledge-space.js")
        assert 'pb.setAttribute("data-ui-anchor", "knowledge-space.open-plates")' in src
        start = src.index("function openPlates(")
        block = src[start : src.index("function openTarget(")]
        assert '"/admin/documents/" + encodeURIComponent(documentId) + "/visual-explainer"' in block
        assert "window.PaperPlates.openPlayer(" in block
        # apiFetch は Response を返す: JSON を取り出してから plates を読む（実機で常に「まだありません」になった）。
        assert "return res.json();" in block and "data.plates" in block
        assert "res.plates" not in block
        assert 'all[i].status !== "dismissed"' in block
        assert "plate.status_label" in block  # 状態のラベルはサーバの値
        # 移動のたびには取らない: 図解の取得は openPlates の中にしか無い。
        assert src.count("/visual-explainer") == 1
        assert "body.ks-open .pp-player" in self._read("css/knowledge-space.css")

    def test_graph_review_has_plates_button(self):
        src = self._read("js/admin-graph-review.js")
        assert 'data-ui-anchor="graph-review.open-plates"' in src
        assert "window.VisualExplainer.open(state.documentId" in src


def test_concept_name_with_english_gloss_is_not_backstage_text():
    """概念の名前に併記した論文の語（term / state）は、仕様の欄名の検査に掛けない。"""
    from core.visual_explainer import concepts

    assert concepts._text_problem(["ラプラス項（Laplace term）", "半古典状態（semiclassical state）"], "ja") is False
    assert concepts._text_problem(["eq_tex_12 の式"], "ja") is True
