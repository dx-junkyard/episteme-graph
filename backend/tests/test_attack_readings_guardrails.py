"""攻略の型のライブラリ Phase 2 — ガードレール（AK2 / AK3 / AK7 / AK8 / AK10 / AK-O2 と登録漏れ）。"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests.guardrail_helpers import (  # noqa: E402
    assert_module_tree_forbids,
    assert_source_does_not_import,
    assert_source_forbids,
)

CORE = BACKEND / "core" / "attack_patterns"
ROUTE = BACKEND / "api" / "routes" / "attack_patterns.py"
FEATURE = "admin:attack_readings"
PHASE2_FILES = ("material.py", "prompt.py", "validator.py", "builder.py", "readings_store.py", "derive.py")


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_phase2_files_do_not_import_fastapi():
    for name in PHASE2_FILES:
        assert_source_does_not_import(_src(CORE / name), ["fastapi", "starlette"], context=name)


def test_no_row_deletion_and_no_delete_route():
    for name in PHASE2_FILES:
        assert_source_forbids(_src(CORE / name), ["DELETE FROM", "delete from"], context=name)
    assert "@router.delete" not in _src(ROUTE)


def test_only_builder_calls_the_llm():
    src = _src(CORE / "builder.py")
    assert "from core.llm import generate_text_with_structured_output" in src
    assert "structured_fn=generate_text_with_structured_output" in src
    assert "usage_context(feature=FEATURE_READ_ATTACKS" in src
    for path in CORE.glob("*.py"):
        if path.name != "builder.py":
            assert "generate_text" not in _src(path), path.name


def test_only_readings_store_writes():
    for name in PHASE2_FILES:
        if name == "readings_store.py":
            continue
        assert_source_forbids(_src(CORE / name), ["INSERT INTO", "UPDATE paper_attack_readings"], context=name)


def test_ai_does_not_write_sentences():
    """AK2: AI の出力の形は持ち手と語彙のキーだけ（文の欄を持たない）。"""
    from core.attack_patterns import prompt

    fields = set(prompt.AttackReadingWire.model_fields)
    assert fields == {"obstacle_kind", "obstacle", "strategy", "steps", "concessions", "concession_kind"}


def test_untrusted_notice_and_no_domain_words_in_prompt():
    from core.attack_patterns import prompt

    src = _src(CORE / "prompt.py")
    assert "UNTRUSTED_SOURCE_NOTICE" in src and "from core.text_hygiene import" in src
    text = "\n".join(prompt.READING_RULES)
    for word in ("物理", "宇宙", "粒子", "重力", "銀河", "physics", "cosmolog", "particle", "galaxy"):
        assert word not in text


def test_not_bound_to_the_ledger_or_theory_modules():
    """AK-O2: D層の台帳・前提に結ばない。AK10: 理論モジュール・同一性候補の材料にしない。"""
    for name in PHASE2_FILES:
        src = _src(CORE / name)
        assert_source_forbids(src, ["epistemic_ledger", "assumption_nodes", "element_identity_links",
                                    "knowledge_theory_modules"], context=name)
        assert "build_theory_modules" not in src and "build_theory_module_records" not in src
    assert_source_forbids(_src(BACKEND / "core" / "theory_modules" / "builder.py"),
                          ["paper_attack_readings", "attack_patterns"], context="theory_modules/builder.py")
    assert_source_forbids(_src(BACKEND / "core" / "library" / "identity_candidates.py"),
                          ["paper_attack_readings"], context="identity_candidates.py")
    assert_source_forbids(_src(BACKEND / "core" / "document_pipeline" / "orchestrator.py"),
                          ["attack_patterns", "paper_attack_readings"], context="orchestrator.py")


def test_not_on_learner_surfaces():
    for path in (BACKEND / "api" / "routes").rglob("*.py"):
        if path.name in ("attack_patterns.py", "method_cards.py", "paper_compare.py"):
            continue
        src = _src(path)
        assert "paper_attack_readings" not in src and "attack_patterns.readings_store" not in src, path


def test_visible_set_is_required_in_cross_document_reads():
    from core.attack_patterns import readings_store

    tree = ast.parse(_src(CORE / "readings_store.py"))
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        if fn.name in ("load_confirmed_readings", "confirmed_outside_exists"):
            assert "visible_document_ids" in [a.arg for a in fn.args.kwonlyargs]
    assert readings_store.load_confirmed_readings(None, visible_document_ids=set()) == []


def test_store_uses_candidate_flow():
    src = _src(CORE / "readings_store.py")
    assert "select_supersedable" in src and "resolve_transition" in src


def test_llm_feature_is_registered_in_all_places():
    from core import llm_policy
    from core.config import Settings
    from core.llm_usage.schema import KNOWN_FEATURES

    assert FEATURE in KNOWN_FEATURES
    assert llm_policy.scene_for_feature(FEATURE) == llm_policy.SCENE_ATTACK_PATTERNS == "attack_patterns"
    assert llm_policy._FEATURE_ENV_SETTINGS[FEATURE] == ("attack_reading_llm_model", "fast")
    assert llm_policy.SCENES["attack_patterns"]["features"] == (FEATURE,)
    fields = Settings.model_fields
    assert "attack_reading_llm_model" in fields
    assert fields["attack_reading_max_calls_per_day"].default == 20
    env = _src(ROOT / ".env.example")
    assert "ATTACK_READING_LLM_MODEL" in env and "ATTACK_READING_MAX_CALLS_PER_DAY" in env


def test_disclosure_declares_the_touchpoint():
    from core.disclosure_axes import get_data_kind

    assert FEATURE in {t.feature for t in get_data_kind("course_materials").ai_touchpoints}


def test_audit_entity_registered():
    from core.schema import AUDIT_ENTITY_ATTACK_READING, AUDIT_ENTITY_TYPES

    assert AUDIT_ENTITY_ATTACK_READING == "attack_reading" and AUDIT_ENTITY_ATTACK_READING in AUDIT_ENTITY_TYPES
    assert "AUDIT_ENTITY_ATTACK_READING" in _src(ROUTE)


def test_a_layer_is_untouched():
    assert_module_tree_forbids(ROOT / "src" / "episteme_graph", ["paper_attack_readings", "attack_reading"])


def test_reading_dto_carries_no_numbers():
    from core.attack_patterns import derive
    from tests.test_attack_readings_api import INDEX, _cards, _row

    dto = derive.strip_private(derive.reading_dto(_row(), INDEX, strategy_cards=_cards()))

    def walk(value):
        if isinstance(value, dict):
            for k, v in value.items():
                assert k not in {"count", "confidence", "score", "ratio", "total"}
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        else:
            assert not (isinstance(value, (int, float)) and not isinstance(value, bool)), value

    walk(dto)
