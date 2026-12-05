"""手法のカード Phase 3 — ガードレール（§22・MC1 / MC6 / MC7 / MC9 / MC10 / TM11 / TM12 と登録漏れ）。"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests.guardrail_helpers import assert_source_does_not_import, assert_source_forbids  # noqa: E402

CORE = BACKEND / "core" / "method_cards"
ROUTE = BACKEND / "api" / "routes" / "method_cards.py"
TC_ROUTE = BACKEND / "api" / "routes" / "theory_components.py"
BUILDER = BACKEND / "core" / "theory_modules" / "builder.py"
FEATURE = "admin:method_names"
PHASE3_FILES = ("named_links.py", "name_material.py", "name_prompt.py", "name_validator.py", "name_builder.py")


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_phase3_core_files_do_not_import_fastapi_and_do_not_delete():
    for name in PHASE3_FILES:
        src = _src(CORE / name)
        assert_source_does_not_import(src, ["fastapi", "starlette"], context=name)
        assert_source_forbids(src, ["DELETE FROM", "delete from"], context=name)
    assert "@router.delete" not in _src(ROUTE)


def test_only_name_builder_calls_the_llm_in_phase3():
    for name in ("named_links.py", "name_material.py", "name_prompt.py", "name_validator.py"):
        src = _src(CORE / name)
        assert "generate_text" not in src
        assert_source_does_not_import(src, ["core.llm", "core.llm_worker"], context=name)
    src = _src(CORE / "name_builder.py")
    assert "from core.llm import generate_text_with_structured_output" in src
    assert "structured_fn=generate_text_with_structured_output" in src
    assert "usage_context(feature=FEATURE_DRAFT_NAMES" in src
    assert "name_builder.build_and_store_draft" in _src(ROUTE)


def test_phase3_files_write_only_through_existing_functions():
    """書き込みは既存の関数（library store / identity_links）だけ。SQL の INSERT / UPDATE を書かない。"""
    for name in PHASE3_FILES:
        assert_source_forbids(_src(CORE / name), ["INSERT INTO", "UPDATE "], context=name)


def test_named_links_reads_live_steps_only():
    src = _src(CORE / "named_links.py")
    assert src.count("superseded_at IS NULL") >= 2


def test_untrusted_notice_in_prompt():
    src = _src(CORE / "name_prompt.py")
    assert "UNTRUSTED_SOURCE_NOTICE" in src and "from core.text_hygiene import" in src


def test_llm_feature_is_registered_in_all_places():
    from core import llm_policy
    from core.config import Settings
    from core.disclosure_axes import get_data_kind
    from core.llm_usage.schema import KNOWN_FEATURES

    assert FEATURE in KNOWN_FEATURES
    assert llm_policy.scene_for_feature(FEATURE) == llm_policy.SCENE_METHOD_CARDS
    assert llm_policy._FEATURE_ENV_SETTINGS[FEATURE] == ("method_name_llm_model", "fast")
    fields = Settings.model_fields
    assert "method_name_llm_model" in fields
    assert fields["method_name_max_calls_per_day"].default == 20
    assert FEATURE in {t.feature for t in get_data_kind("course_materials").ai_touchpoints}
    env = _src(ROOT / ".env.example")
    assert "METHOD_NAME_LLM_MODEL" in env and "METHOD_NAME_MAX_CALLS_PER_DAY" in env


def test_trust_boundary_guardrail_covers_the_prompt():
    assert '"name_prompt.py", "build_draft_prompt"' in _src(BACKEND / "tests" / "test_pdf_trust_boundary_guardrails.py")


def test_links_do_not_reach_records_or_fingerprints():
    src = _src(BUILDER)
    tree = ast.parse(src)
    for fn_name in ("_module_record", "_structure_fingerprint", "build_theory_module_records"):
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn_name)
        assert "link" not in (ast.get_source_segment(src, fn) or "").replace("linked", ""), fn_name
    # 族の実効値は読み取りだけから決まる（結び付けは族を変えない）。
    eff = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_effective_family")
    assert "link" not in (ast.get_source_segment(src, eff) or "")


def test_only_the_teacher_get_passes_links():
    src = _src(TC_ROUTE)
    assert "_step_links_for_modules(document_id) if include_step_readings else {}" in src
    # Phase 4（MC-O1）: 学習者向けの method_cards_learning.py は結び付けを読むが、確定済みだけを使う
    # （core/method_cards/learner.py の _confirmed を通す — test_method_cards_learner_api.py が固定）。
    learner_route = BACKEND / "api" / "routes" / "method_cards_learning.py"
    for path in (BACKEND / "api" / "routes").rglob("*.py"):
        if path in (TC_ROUTE, ROUTE, learner_route):
            continue
        text = _src(path)
        assert "named_links" not in text and "step_links" not in text, path
    orchestrator = _src(BACKEND / "core" / "document_pipeline" / "orchestrator.py")
    assert "step_links" not in orchestrator and "named_links" not in orchestrator


def test_learner_routes_do_not_mention_named_methods():
    for name in ("learning.py", "corpus.py", "personal_map.py"):
        path = BACKEND / "api" / "routes" / name
        if path.exists():
            text = _src(path)
            assert "method_names" not in text and "mc|named" not in text and "named_links" not in text


def test_intent_never_reaches_dtos():
    from core.method_cards import projection

    assert "intent" in projection.HIDDEN_KEYS
    src = _src(CORE / "named_links.py")
    assert '"intent"' not in src


def test_dto_does_not_carry_numbers_from_links():
    from core.method_cards.projection import method_link_dto

    dto = method_link_dto({"id": "l", "status": "candidate", "name": "x", "mapping_justification": "llm_candidate",
                           "quote": "q", "confidence": 0.9, "count": 3})
    assert not any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in dto.values())


def test_a_layer_is_untouched():
    from tests.guardrail_helpers import assert_module_tree_forbids

    assert_module_tree_forbids(ROOT / "src" / "episteme_graph", ["method_card", "method_cards", "method_names"])


def test_resolution_order_is_written_only_in_resolve():
    """§22.3: 結び付けと読み取りの順は ``card_ref_for_step`` にだけ書く（builder は引数を渡すだけ）。"""
    src = _src(BUILDER)
    assert re.search(r"card_ref_for_step\(step\.operation, analysis_family, reading, link\)", src)
    for path in (*CORE.glob("*.py"), BUILDER, ROUTE):
        if path.name == "resolve.py":
            continue
        assert 'link_status == "confirmed"' not in _src(path), path
