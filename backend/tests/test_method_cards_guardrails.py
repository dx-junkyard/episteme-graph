"""手法のカード — ガードレール（MC2 / MC3 / MC9 / MC10・§20.5）。"""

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
    assert_module_tree_does_not_import,
    assert_module_tree_forbids,
    assert_source_does_not_import,
    assert_source_forbids,
)

CORE = BACKEND / "core" / "method_cards"
ROUTE = BACKEND / "api" / "routes" / "method_cards.py"
BUILDER = BACKEND / "core" / "theory_modules" / "builder.py"
TM_SCHEMA = BACKEND / "core" / "theory_modules" / "schema.py"
RESOLVER_FUNCTIONS = {"card_ref_for_family", "card_ref_for_operation", "card_ref_for_kind"}


def test_core_does_not_import_fastapi_or_llm():
    assert_module_tree_does_not_import(CORE, ["fastapi", "starlette", "openai", "core.llm", "core.llm_worker"])


def test_resolver_vocab_schema_projection_do_not_touch_the_db():
    for name in ("vocab.py", "schema.py", "resolve.py", "projection.py"):
        src = (CORE / name).read_text(encoding="utf-8")
        assert_source_does_not_import(src, ["sqlalchemy", "core.postgres"], context=name)


def test_no_writes_anywhere():
    # MC9: 行を消さない。Phase 1 は書き込みも無い（カードの確定・凍結は既存のライブラリ API）。
    assert_module_tree_forbids(CORE, ["DELETE FROM", "delete from", "INSERT INTO", "UPDATE library_entries"])
    route_src = ROUTE.read_text(encoding="utf-8")
    assert_source_forbids(
        route_src,
        ["@router.post", "@router.put", "@router.patch", "@router.delete", "DELETE FROM"],
        context=str(ROUTE),
    )


def test_route_does_not_call_the_llm():
    src = ROUTE.read_text(encoding="utf-8")
    assert_source_does_not_import(src, ["core.llm", "core.llm_worker", "openai"], context=str(ROUTE))
    assert "consume_daily_quota" not in src


def test_route_uses_teacher_gate_and_display_route():
    src = ROUTE.read_text(encoding="utf-8")
    assert "route_class=TeacherDisplayRoute" in src
    assert src.count("Depends(_require_teacher)") == 2
    assert "_ensure_document_viewable" in src


def test_intent_is_listed_as_hidden():
    from core.method_cards import projection

    assert "intent" in projection.HIDDEN_KEYS


def _method_card_values(path: Path) -> list[ast.AST]:
    """``"method_card": <式>`` の値の式を全部集める（dict リテラルのキー）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    values: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "method_card":
                    values.append(value)
    return values


def test_theory_module_refs_all_go_through_the_resolver():
    """MC3: 理論モジュール DTO の ``method_card`` は ``core/method_cards/resolve.py`` の戻り値だけ（§8.1）。"""
    builder_values = _method_card_values(BUILDER)
    assert len(builder_values) >= 3  # members / process_icons / sinks
    schema_values = _method_card_values(TM_SCHEMA)
    assert schema_values  # icon_families
    for value in builder_values + schema_values:
        if isinstance(value, ast.Constant) and value.value is None:
            continue  # other 族は参照なし
        assert isinstance(value, ast.Call) and isinstance(value.func, ast.Name), ast.dump(value)
        assert value.func.id in RESOLVER_FUNCTIONS


def test_order_of_resolution_lives_only_in_resolve():
    """§4.1 の順（語 → 型）は resolve.py にだけ書く。ほかの場所で OPERATION_TO_KIND を引かない。"""
    for path in [*CORE.glob("*.py"), BUILDER, TM_SCHEMA, ROUTE]:
        if path.name in {"resolve.py", "vocab.py"} and path.parent == CORE:
            continue
        assert "OPERATION_TO_KIND" not in path.read_text(encoding="utf-8"), str(path)


def test_a_layer_is_untouched():
    # MC10: A層は method_cards の語彙を知らない。
    assert_module_tree_forbids(ROOT / "src" / "episteme_graph", ["method_card", "method_cards"])


def test_no_migration_in_phase_1():
    # §20: Phase 1 は migration なし（同一性リンクの要素型・requires は Phase 2 / 4）。
    for path in (BACKEND / "db").glob("*.sql"):
        assert "method_card" not in path.read_text(encoding="utf-8"), path.name


def test_learner_api_is_not_built_yet():
    # 学習者向けは Phase 4（MC-O1: 学習者に届くのは凍結版だけ）。Phase 1 で学習者の経路を作らない。
    for path in (BACKEND / "api" / "routes").rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        assert "/api/learning/courses/{course_id}/method-cards" not in src
        assert "learning/courses/{cid}/method-cards" not in src
