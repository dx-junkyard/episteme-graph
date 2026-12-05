"""手法のカード Phase 2 — ガードレール（§21・MC6 / MC7 / MC9 / MC10 / TM11 / TM12 と登録漏れ）。"""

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
FEATURE = "admin:method_kinds"
PHASE2_FILES = ("readings.py", "kind_material.py", "kind_prompt.py", "kind_validator.py", "kind_builder.py")


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_phase2_core_files_exist_and_do_not_import_fastapi():
    for name in PHASE2_FILES:
        assert_source_does_not_import(_src(CORE / name), ["fastapi", "starlette"], context=name)


def test_no_row_deletion():
    for name in PHASE2_FILES:
        assert_source_forbids(_src(CORE / name), ["DELETE FROM", "delete from"], context=name)
    assert "@router.delete" not in _src(ROUTE)


def test_only_kind_builder_calls_the_llm():
    for path in CORE.glob("*.py"):
        if path.name in ("kind_builder.py", "name_builder.py"):  # name_builder は Phase 3（§22.4）
            continue
        src = _src(path)
        assert "generate_text" not in src, path.name
        assert_source_does_not_import(src, ["core.llm", "core.llm_worker"], context=path.name)
    builder_src = _src(CORE / "kind_builder.py")
    assert "from core.llm import generate_text_with_structured_output" in builder_src
    assert "structured_fn=generate_text_with_structured_output" in builder_src
    assert "usage_context(feature=FEATURE_READ_KINDS" in builder_src


def test_validator_and_prompt_and_material_do_not_write():
    for name in ("kind_material.py", "kind_prompt.py", "kind_validator.py", "kind_builder.py"):
        assert_source_forbids(_src(CORE / name), ["INSERT INTO", "UPDATE method_step_kinds"], context=name)


def test_untrusted_notice_in_prompt():
    src = _src(CORE / "kind_prompt.py")
    assert "UNTRUSTED_SOURCE_NOTICE" in src and "from core.text_hygiene import" in src


def test_prompt_has_no_domain_words():
    """MC1: 族と型は語彙から組む。プロンプトの文に分野の語を書かない。"""
    from core.method_cards import kind_prompt

    text = "\n".join(kind_prompt.READING_RULES)
    for word in ("物理", "宇宙", "粒子", "重力", "physics", "cosmolog", "particle"):
        assert word not in text


def test_llm_feature_is_registered_in_all_places():
    from core import llm_policy
    from core.config import Settings
    from core.llm_usage.schema import KNOWN_FEATURES

    assert FEATURE in KNOWN_FEATURES
    assert llm_policy.scene_for_feature(FEATURE) == llm_policy.SCENE_METHOD_CARDS == "method_cards"
    assert llm_policy._FEATURE_ENV_SETTINGS[FEATURE] == ("method_kind_llm_model", "fast")
    assert llm_policy.SCENES["method_cards"]["features"] == (FEATURE, "admin:method_names")
    fields = Settings.model_fields
    assert "method_kind_llm_model" in fields
    assert fields["method_kind_max_calls_per_day"].default == 20


def test_disclosure_declares_the_touchpoint():
    from core.disclosure_axes import get_data_kind

    assert FEATURE in {t.feature for t in get_data_kind("course_materials").ai_touchpoints}


def test_audit_entity_registered():
    from core.schema import AUDIT_ENTITY_METHOD_STEP_KIND, AUDIT_ENTITY_TYPES

    assert AUDIT_ENTITY_METHOD_STEP_KIND == "method_step_kind" and AUDIT_ENTITY_METHOD_STEP_KIND in AUDIT_ENTITY_TYPES
    assert "AUDIT_ENTITY_METHOD_STEP_KIND" in _src(ROUTE)


def test_env_example_lists_settings():
    env = _src(ROOT / ".env.example")
    assert "METHOD_KIND_LLM_MODEL" in env and "METHOD_KIND_MAX_CALLS_PER_DAY" in env


def test_effective_family_is_decided_in_one_place():
    """§21.6: 族の実効値は builder の 1 箇所（``_effective_family``）。route・projection は族を決めない。"""
    src = _src(BUILDER)
    assert src.count("def _effective_family(") == 1
    tree = ast.parse(src)
    record_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_module_record")
    record_src = ast.get_source_segment(src, record_fn) or ""
    assert "reading" not in record_src  # 保存行は読み取りを見ない（TM11 / TM12）
    fp_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_structure_fingerprint")
    assert "reading" not in (ast.get_source_segment(src, fp_fn) or "")
    records_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_theory_module_records")
    assert "step_readings" not in (ast.get_source_segment(src, records_fn) or "")


def test_only_the_teacher_get_passes_readings():
    """学習者の経路・パイプラインのステージは読み取りを渡さない（§21.3）。"""
    src = _src(TC_ROUTE)
    assert len(re.findall(r"include_step_readings=True", src)) == 1
    for path in (BACKEND / "api" / "routes").rglob("*.py"):
        if path == TC_ROUTE:
            continue
        assert "include_step_readings" not in _src(path), path
    orchestrator = _src(BACKEND / "core" / "document_pipeline" / "orchestrator.py")
    assert "step_readings" not in orchestrator


def test_dto_does_not_carry_numbers_from_readings():
    """MC7: 読み取りの DTO に確信度・件数を載せない。"""
    from core.method_cards.projection import kind_reading_dto

    dto = kind_reading_dto(
        {"id": "r", "status": "candidate", "family": "approximates", "kind_key": "approximates.take_limit",
         "evidence_quote": "q", "origin": "ai", "confidence": 0.9, "count": 3},
        "approximates",
    )
    assert not any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in dto.values())
    assert "confidence" not in dto and "count" not in dto


def test_a_layer_is_untouched():
    from tests.guardrail_helpers import assert_module_tree_forbids

    assert_module_tree_forbids(ROOT / "src" / "episteme_graph", ["method_step_kinds", "method_kinds"])
