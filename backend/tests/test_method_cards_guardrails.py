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
RESOLVER_FUNCTIONS = {"card_ref_for_family", "card_ref_for_operation", "card_ref_for_kind", "card_ref_for_step"}
#: Phase 2（§21.3）/ Phase 3（§22.4）: LLM を呼ぶのは型の読み取りと名前のある手法の原案の唯一の入口だけ。
LLM_ENTRIES = {"kind_builder.py", "name_builder.py"}


def test_core_does_not_import_fastapi_or_llm():
    assert_module_tree_does_not_import(CORE, ["fastapi", "starlette", "openai"])
    for path in CORE.glob("*.py"):
        if path.name in LLM_ENTRIES:
            continue
        assert_source_does_not_import(
            path.read_text(encoding="utf-8"), ["core.llm", "core.llm_worker"], context=path.name,
        )


def test_resolver_vocab_schema_projection_do_not_touch_the_db():
    for name in ("vocab.py", "schema.py", "resolve.py", "projection.py"):
        src = (CORE / name).read_text(encoding="utf-8")
        assert_source_does_not_import(src, ["sqlalchemy", "core.postgres"], context=name)


def test_no_writes_anywhere():
    # MC9: 行を消さない。カードの確定・凍結は既存のライブラリ API（library_entries を書かない）。
    # Phase 2 の書き込みは型の読み取りの表（method_step_kinds）だけで、readings.py に閉じる。
    assert_module_tree_forbids(CORE, ["DELETE FROM", "delete from", "UPDATE library_entries", "INSERT INTO library_entries"])
    for path in CORE.glob("*.py"):
        if path.name == "readings.py":
            continue
        assert_source_forbids(
            path.read_text(encoding="utf-8"),
            ["INSERT INTO method_step_kinds", "UPDATE method_step_kinds"],
            context=path.name,
        )
    route_src = ROUTE.read_text(encoding="utf-8")
    assert_source_forbids(route_src, ["@router.put", "@router.delete", "DELETE FROM"], context=str(ROUTE))


def test_route_does_not_call_the_llm_directly():
    src = ROUTE.read_text(encoding="utf-8")
    assert_source_forbids(src, ["from core.llm import", "import core.llm\n", "openai"], context=str(ROUTE))
    assert "generate_text" not in src
    assert "kind_builder.build_and_store_readings" in src  # 唯一の入口を通す


def test_route_uses_teacher_gate_and_display_route():
    src = ROUTE.read_text(encoding="utf-8")
    assert "route_class=TeacherDisplayRoute" in src
    assert src.count("Depends(_require_teacher)") == 8  # Phase 4 で集約（unclear-insights）を 1 本足した
    assert "_ensure_document_viewable" in src
    assert src.count("_ensure_document_editable(") >= 5  # 書き込み 5 本は編集権限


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


def test_only_migration_105_belongs_to_method_cards():
    # §20 / §21 / §22: Phase 1 は migration なし、Phase 2 は 105（method_step_kinds）、Phase 3 は 106（CHECK の張り替え）、
    # Phase 4 は 109（関係の語 requires のシードだけ）。
    owners = sorted(
        path.name for path in (BACKEND / "db").glob("*.sql")
        if "method_card" in path.read_text(encoding="utf-8") or "method_step_kinds" in path.read_text(encoding="utf-8")
    )
    assert owners == [
        "105_method_step_kinds.sql", "106_method_named_links.sql", "109_relation_kind_requires.sql",
    ]


def test_learner_api_lives_only_in_the_learner_router():
    # Phase 4（MC-O1）: 学習者の経路は routes/method_cards_learning.py だけ（教員向けルーターに学習者の経路を混ぜない）。
    for path in (BACKEND / "api" / "routes").rglob("*.py"):
        if path.name == "method_cards_learning.py":
            continue
        src = path.read_text(encoding="utf-8")
        assert "/courses/{course_id}/method-cards" not in src, path.name
