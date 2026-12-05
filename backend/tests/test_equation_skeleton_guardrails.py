"""共通ライブラリの「式」の層のガードレール（shared_library_vision_design.md §7 CL1〜CL10）。

- 骨格の純粋性（FastAPI / sqlalchemy / LLM を import しない = CL10 / KR5）
- 候補の導出が LLM・embedding を呼ばない
- CL4: 規則の本体が ``vector_similarity`` の候補を新しく作らない（近さは範囲を絞るだけ）
- CL4: 一覧の route が近さだけの候補を既定で外す引数を持つ
- CL9: migration 101 に DELETE が無く、冪等なシードだけ
- 語彙の 3 か所（core/schema.py・core/library/schema.py・admin.js）に同じ値と文言
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests.guardrail_helpers import extract_function_source  # noqa: E402

SKELETON = BACKEND / "core" / "library" / "equation_skeleton.py"
RULES = BACKEND / "core" / "library" / "identity_candidates.py"
ROUTE = BACKEND / "api" / "routes" / "library.py"
MIGRATION = BACKEND / "db" / "101_library_equation_skeleton.sql"
ADMIN_JS = ROOT / "frontend" / "public" / "js" / "admin.js"


class TestPurity:
    def test_skeleton_module_imports_nothing_heavy(self):
        source = SKELETON.read_text(encoding="utf-8")
        for forbidden in ("fastapi", "sqlalchemy", "core.llm", "openai", "core.postgres"):
            assert not re.search(rf"^\s*(from|import)\s+{re.escape(forbidden)}", source, re.M), forbidden

    def test_skeleton_module_imports_only_stdlib(self):
        # パッケージ core の初期化は別として、このモジュール自身は標準ライブラリだけを読む。
        source = SKELETON.read_text(encoding="utf-8")
        imported = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z_][\w.]*)", source, re.M))
        assert imported <= {"__future__", "hashlib", "re", "unicodedata", "dataclasses", "typing"}, imported

    def test_rules_do_not_call_llm_or_embedding(self):
        source = RULES.read_text(encoding="utf-8")
        assert "from core.llm" not in source and "import core.llm" not in source
        assert "generate_embeddings(" not in source and "embed_with_context(" not in source


class TestCL4ProximityIsNotABasis:
    def test_rules_never_assign_vector_similarity_to_a_new_candidate(self):
        source = RULES.read_text(encoding="utf-8")
        assert "justification = schema.JUSTIFICATION_VECTOR" not in source
        assert "mapping_justification=schema.JUSTIFICATION_VECTOR" not in source

    def test_chunk_proxy_requires_a_shape(self):
        body = extract_function_source(RULES.read_text(encoding="utf-8"), "_chunk_proxy_shape_twin")
        assert "skeleton_index" in body and "_skeleton_evidence" in body

    def test_route_hides_proximity_only_by_default(self):
        source = ROUTE.read_text(encoding="utf-8")
        for fn in ("list_entries", "list_identity_candidates"):
            body = extract_function_source(source, fn)
            assert "include_proximity_only: bool = False" in body, fn
            assert "is_proximity_only_candidate" in body, fn
            assert "proximity_only_hidden" in body, fn


class TestMigration101:
    def test_plain_idempotent_seed_without_delete(self):
        sql = MIGRATION.read_text(encoding="utf-8")
        body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
        assert "DELETE" not in body.upper()
        assert body.count("ON CONFLICT") == 2
        assert "'equation'" in body and "'skeleton_match'" in body
        assert "%%" not in body


class TestVocabularyInThreePlaces:
    def test_values_and_labels_agree(self):
        from core import schema as core_schema
        from core.library import schema as library_schema

        assert "equation" in core_schema.LIBRARY_ENTRY_TYPES
        assert "skeleton_match" in core_schema.MAPPING_JUSTIFICATIONS
        js = ADMIN_JS.read_text(encoding="utf-8")
        assert f'equation: "{library_schema.ENTRY_TYPE_LABELS["equation"]}"' in js
        assert f'skeleton_match: "{library_schema.JUSTIFICATION_LABELS["skeleton_match"]}"' in js
        sql = MIGRATION.read_text(encoding="utf-8")
        assert f"('equation', '{library_schema.ENTRY_TYPE_LABELS['equation']}')" in sql
        assert (
            f"('skeleton_match', '{library_schema.JUSTIFICATION_LABELS['skeleton_match']}')" in sql
        )

    def test_skeleton_match_is_a_machine_justification(self):
        from core.deliberation import identity_links

        assert "skeleton_match" in identity_links.MACHINE_JUSTIFICATIONS


class TestMatchTierVocabulary:
    def test_tier_vocabulary_lives_in_one_place(self):
        # 段の語彙の正本は core/library/schema.py。規則の本体は定数で参照し、文字列を直書きしない。
        source = RULES.read_text(encoding="utf-8")
        for literal in ('"symbol_unit"', '"sign_insensitive"', '"exact_form"'):
            assert literal not in source, literal

    def test_tiers_keep_a_single_justification(self):
        # 段が増えても mapping_justification は skeleton_match のまま（新しい migration を作らない）。
        source = RULES.read_text(encoding="utf-8")
        body = extract_function_source(source, "_link_equation")
        assert "schema.JUSTIFICATION_SKELETON" in body
        assert not (BACKEND / "db" / "103_library_equation_tiers.sql").exists()
