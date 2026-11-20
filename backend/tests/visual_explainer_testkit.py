"""論文の図解（PV層）のテスト用の共通部品（素材 fixture の読み込みと、見本の図を持ち手の入力に直す）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

FIXTURES = BACKEND / "tests" / "fixtures" / "visual_explainer"
PLATES_FIXTURE = FIXTURES / "arxiv_2407_01221_plates.json"
MATERIAL_FIXTURE = FIXTURES / "arxiv_2407_01221_material_source.json"
PICTURE_PLATES_FIXTURE = FIXTURES / "picture_plates.json"


def load_picture_plates() -> list[dict]:
    """絵の型の見本（``[{plate_type, section, title, spec, narration, general_note, caption}]``）。

    正本は ``core/visual_explainer/catalog_samples.json``（絵の部品ライブラリ §20）。
    ``tests/fixtures/visual_explainer/picture_plates.json`` はその写しで、一致を ``test_visual_explainer_catalog.py`` が固定する。
    """
    from core.visual_explainer.catalog import picture_sample_plates

    return picture_sample_plates()


def picture_drafts(material: dict, plate_types: tuple[str, ...] = ("scene", "elimination")) -> list[dict]:
    """絵の型の見本を LLM の出力形に直す（出所は素材表の最初の節の持ち手）。"""
    handle = material["table"]["S"][0]["handle"]
    by_type = {p["plate_type"]: p for p in load_picture_plates()}
    drafts = []
    for plate_type in plate_types:
        plate = dict(by_type[plate_type])
        plate["source_handles"] = [handle]
        plate["evidence_quotes"] = []
        plate["notes"] = []
        drafts.append(plate)
    return drafts


def load_plates_fixture() -> dict:
    return json.loads(PLATES_FIXTURE.read_text(encoding="utf-8"))


def load_material_source() -> dict:
    return json.loads(MATERIAL_FIXTURE.read_text(encoding="utf-8"))


def sample_material(**overrides) -> dict:
    from core.visual_explainer.material import build_material_from_parts

    src = load_material_source()
    kwargs = dict(
        document_id=src["document_id"],
        artifacts=src["artifacts"],
        claims=src["claims"],
        language=src.get("language") or "ja",
        source_fingerprint="fp-sample",
    )
    kwargs.update(overrides)
    return build_material_from_parts(**kwargs)


def sample_drafts(material: dict) -> list[dict]:
    """見本の 6 図を LLM の出力形（``PlateDraftLLM``）に直す。出所は節の題 → ``S`` の持ち手。"""
    by_title = {item["title"]: item["handle"] for item in material["table"]["S"]}
    drafts = []
    for plate in load_plates_fixture()["plates"]:
        draft = {k: plate[k] for k in ("plate_type", "title", "spec", "caption", "narration", "notes")}
        draft["source_handles"] = [by_title[s["section_title"]] for s in plate["sources"]]
        draft["evidence_quotes"] = []
        drafts.append(draft)
    return drafts


def tiny_material(*, reconstructed: bool = False, extra_section_text: str = "") -> dict:
    """小さな素材（節 2 つ・式 2 本）。分野の語を使わない。"""
    from core.visual_explainer.material import build_material_from_parts

    artifacts = {
        "paper_skeleton": {
            "paper_goal": {"text": "量 A から量 B を求める方法を示す。", "evidence_block_ids": ["b1"]},
            "logical_blocks": [
                {"label": "準備", "summary": "式を並べる。", "section_ids": ["s1"], "evidence_block_ids": ["b1"]}
            ],
        },
        "thesis_reconstruction": {
            "central_question": "量 B は求まるか。",
            "central_thesis": {"text": "量 B は式 1 から求まる。", "equation_ids": ["eq_one"], "evidence_block_ids": ["b2"]},
            "support_structure": {
                "assumptions": [{"text": "線形の範囲に限る。", "evidence_block_ids": ["b3"]}],
            },
        },
        "equation_semantics": {
            "equations": [
                {
                    "equation_id": "eq_one",
                    "label": "1",
                    "semantics": {"summary": "Defines B."},
                    "source_extraction": {
                        "latex": "B = 2.75\\,\\alpha A + 125",
                        "source_location": {"section_id": "s1", "block_id": "b2"},
                    },
                    "confidence_policy": {"must_not_treat_as_source_extracted": reconstructed},
                },
                {
                    "equation_id": "eq_two",
                    "label": "2",
                    "semantics": {"summary": "Relates C."},
                    "source_extraction": {
                        "latex": "C = 0.31\\,\\beta B",
                        "source_location": {"section_id": "s2", "block_id": "b4"},
                    },
                    "confidence_policy": {"must_not_treat_as_source_extracted": True},
                },
            ]
        },
        "symbol_registry": {
            "records": [
                {"canonical_symbol": "\\alpha", "definition_status": "defined", "defining_equation_ids": ["eq_one"],
                 "definition_evidence_texts": ["[tex_b2] alpha is the coefficient"]},
            ]
        },
        "document_structure": {
            "sections": [
                {"section_id": "s1", "title": "Setup", "order": 0},
                {"section_id": "s2", "title": "Results", "order": 1},
            ],
            "blocks": [
                {"block_id": "b1", "section_id": "s1", "order": 0, "text": "We introduce the quantity A and the quantity B."},
                {"block_id": "b2", "section_id": "s1", "order": 1, "text": "B depends linearly on A with slope 2.75."},
                {"block_id": "b3", "section_id": "s2", "order": 2, "text": "The result holds in the linear regime only. " + extra_section_text},
                {"block_id": "b4", "section_id": "s2", "order": 3, "text": "We find C close to 0.31 for B near one."},
            ],
        },
    }
    claims = [
        {"claim_type": "result", "claim_tier": "paper_core", "origin": "claim_object",
         "text": "B grows with A.", "evidence_text": "", "block_id": "b2"},
        {"claim_type": "result", "claim_tier": "paper_core", "origin": "claim_object",
         "text": "Future surveys will be able to measure C.", "evidence_text": "", "block_id": "b4"},
        {"claim_type": "definition_claim", "claim_tier": None, "origin": "equation_synthesis",
         "text": "Equation eq_one defines B.", "evidence_text": "", "block_id": "b2"},
    ]
    return build_material_from_parts(
        document_id="00000000-0000-0000-0000-0000000000aa",
        artifacts=artifacts,
        claims=claims,
        language="ja",
        source_fingerprint="fp-tiny",
    )


def handle_of(material: dict, prefix: str, **match) -> str:
    for item in material["table"].get(prefix, []):
        if all(item.get(k) == v for k, v in match.items()):
            return item["handle"]
    raise KeyError((prefix, match))
