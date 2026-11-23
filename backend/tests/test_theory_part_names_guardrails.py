"""部品の短い名前のガードレール（設計書 §12 PN1〜PN7・§12.7 の登録漏れ）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests.guardrail_helpers import assert_source_does_not_import, assert_source_forbids  # noqa: E402

CORE = BACKEND / "core" / "theory_part_names"
ROUTE = BACKEND / "api" / "routes" / "theory_part_names.py"
FEATURE = "admin:theory_part_names"


def _sources():
    return {p: p.read_text(encoding="utf-8") for p in sorted(CORE.glob("*.py"))}


def test_core_does_not_import_fastapi():
    for path, src in _sources().items():
        assert_source_does_not_import(src, ["fastapi", "starlette"], context=str(path))


def test_no_row_deletion_anywhere():
    for path, src in {**_sources(), ROUTE: ROUTE.read_text(encoding="utf-8")}.items():
        assert_source_forbids(src, ["DELETE FROM", "delete from"], context=str(path))
    assert "router.delete" not in ROUTE.read_text(encoding="utf-8")
    assert "@router.delete" not in ROUTE.read_text(encoding="utf-8")


def test_only_the_builder_calls_the_llm():
    for path, src in _sources().items():
        if path.name == "builder.py":
            continue
        assert "generate_text" not in src, path


def test_untrusted_notice_in_prompt():
    src = (CORE / "prompt.py").read_text(encoding="utf-8")
    assert "UNTRUSTED_SOURCE_NOTICE" in src and "from core.text_hygiene import" in src


def test_llm_feature_is_registered_in_all_four_places():
    from core import llm_policy
    from core.config import Settings
    from core.llm_usage.schema import KNOWN_FEATURES

    assert FEATURE in KNOWN_FEATURES
    assert llm_policy.scene_for_feature(FEATURE) == llm_policy.SCENE_THEORY_PART_NAMES == "theory_part_names"
    assert llm_policy._FEATURE_ENV_SETTINGS[FEATURE][0] == "theory_part_names_llm_model"
    fields = Settings.model_fields
    assert "theory_part_names_llm_model" in fields
    assert fields["theory_part_names_max_calls_per_day"].default == 20
    assert llm_policy.SCENES["theory_part_names"]["features"] == (FEATURE,)


def test_disclosure_declares_the_touchpoint():
    from core.disclosure_axes import get_data_kind

    spec = get_data_kind("course_materials")
    assert FEATURE in {t.feature for t in spec.ai_touchpoints}


def test_audit_entity_registered():
    from core.schema import AUDIT_ENTITY_THEORY_PART_NAME, AUDIT_ENTITY_TYPES

    assert AUDIT_ENTITY_THEORY_PART_NAME in AUDIT_ENTITY_TYPES


def test_env_example_lists_names():
    env = (BACKEND.parent / ".env.example").read_text(encoding="utf-8")
    assert "THEORY_PART_NAMES_LLM_MODEL" in env and "THEORY_PART_NAMES_MAX_CALLS_PER_DAY" in env


def test_migration_is_idempotent_plain_sql_without_fk_to_users():
    sql = (BACKEND / "db" / "103_theory_part_names.sql").read_text(encoding="utf-8")
    code = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert "CREATE TABLE IF NOT EXISTS theory_part_names" in code
    assert "REFERENCES users" not in code and "%%" not in sql
    assert re.search(r"CREATE UNIQUE INDEX IF NOT EXISTS uq_theory_part_names_live", code)
    assert "status IN ('candidate', 'approved')" in code
    for status in ("candidate", "approved", "dismissed", "superseded"):
        assert f"'{status}'" in code
    assert "INSERT INTO" not in code  # シードなし


def test_vocab_matches_migration():
    from core.theory_part_names import schema

    sql = (BACKEND / "db" / "103_theory_part_names.sql").read_text(encoding="utf-8")
    for value in (*schema.STATUSES, *schema.ORIGINS, *schema.PART_KINDS):
        assert f"'{value}'" in sql


def test_router_registered_in_main_with_admin_prefix_once():
    src = (BACKEND / "api" / "main.py").read_text(encoding="utf-8")
    assert src.count("theory_part_names_routes.router") == 1
    assert 'prefix="/api/admin"' in ROUTE.read_text(encoding="utf-8")
