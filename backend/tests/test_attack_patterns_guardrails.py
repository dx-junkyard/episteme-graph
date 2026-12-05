"""攻略の型のライブラリ — ガードレール（AK1 / AK2 / AK6 / AK7 / AK8 / AK9 / AK12・Phase 1）。"""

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

CORE = BACKEND / "core" / "attack_patterns"
ROUTE = BACKEND / "api" / "routes" / "attack_patterns.py"
MAIN = BACKEND / "api" / "main.py"


def test_core_does_not_import_fastapi_or_llm():
    # LLM を呼ぶのは Phase 2 の builder.py だけ（§7.4）。ほかは LLM 0 回。
    assert_module_tree_does_not_import(CORE, ["fastapi", "starlette", "openai"])
    for path in CORE.glob("*.py"):
        if path.name == "builder.py":
            continue
        src = path.read_text(encoding="utf-8")
        assert_source_does_not_import(src, ["core.llm", "core.llm_worker"], context=path.name)
        assert "generate_text" not in src, path.name


def test_pure_modules_do_not_touch_the_db():
    for name in ("vocab.py", "schema.py", "resolve.py", "projection.py"):
        src = (CORE / name).read_text(encoding="utf-8")
        assert_source_does_not_import(src, ["sqlalchemy", "core.postgres"], context=name)


def test_vocab_does_not_import_method_cards():
    # core.method_cards.schema が攻略の型の語彙を読むので、逆向きの import で循環させない。
    src = (CORE / "vocab.py").read_text(encoding="utf-8")
    assert_source_does_not_import(src, ["core.method_cards"], context="vocab.py")


def test_no_writes_anywhere():
    # AK8: 行を消さない。AK12: AI も本層もライブラリのエントリを書かない（取り込みは既存のシード取込）。
    # 書き込みは Phase 2 の読み取りの表（paper_attack_readings）だけで、readings_store.py の 1 か所。
    assert_module_tree_forbids(CORE, [
        "DELETE FROM", "delete from", "UPDATE library_entries", "INSERT INTO library_entries",
    ])
    for path in CORE.glob("*.py"):
        if path.name == "readings_store.py":
            continue
        assert_source_forbids(path.read_text(encoding="utf-8"), ["INSERT INTO", "UPDATE paper_attack_readings", "SET status"], context=path.name)
    src = ROUTE.read_text(encoding="utf-8")
    assert_source_forbids(src, ["@router.put", "@router.delete", "DELETE FROM", "INSERT INTO"], context=str(ROUTE))


def test_route_is_registered_and_gated():
    src = ROUTE.read_text(encoding="utf-8")
    assert "route_class=TeacherDisplayRoute" in src
    assert src.count("Depends(_require_teacher)") == 7
    assert "_ensure_document_viewable(" in src and "_ensure_document_editable(" in src
    assert "from core.llm import" not in src and "openai" not in src
    main = MAIN.read_text(encoding="utf-8")
    assert "from routes import attack_patterns as attack_patterns_routes" in main
    assert "app.include_router(attack_patterns_routes.router)" in main


def test_a_layer_is_untouched():
    # AK9: A層は攻略の型の語彙を知らない。
    assert_module_tree_forbids(ROOT / "src" / "episteme_graph", ["attack_card", "attack_patterns"])


def test_hidden_intent():
    from core.attack_patterns import projection

    assert "intent" in projection.HIDDEN_KEYS


def _string_constants(path: Path) -> list[str]:
    """文字列定数（docstring は除く — 禁止の語を説明として書くため）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    return [
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def test_no_evaluative_or_open_world_words():
    """AK5 / AK6: 良し悪し・推奨・「誰も試していない」を言わない（固定文・語彙・同梱カード）。"""
    import json

    banned = ("推奨", "おすすめ", "優れ", "強力", "安易", "妥協", "ごまかし", "誰も", "存在しない", "未踏", "世界初", "難易度")
    texts = [s for name in ("vocab.py", "schema.py", "projection.py") for s in _string_constants(CORE / name)]
    cards = json.loads((BACKEND / "library_common" / "attack_cards.json").read_text(encoding="utf-8"))
    for entry in cards:
        card = entry["body"]["attack_card"]
        texts += [entry["name"], card["move_line"], card["pays_line"], card["tell_line"], card["fails_when"]]
    for text in texts:
        for word in banned:
            assert word not in text, (word, text)


def test_dto_builders_return_no_numeric_keys():
    """AK7: DTO に数（本数・割合・確信度）のキーを足さない。"""
    from core.attack_patterns import projection
    from tests.test_attack_patterns_resolve import TAGS, method_cards, strategy_cards

    banned = {"count", "counts", "ratio", "share", "confidence", "score", "weight", "total", "n", "k", "limit"}

    def keys(value):
        if isinstance(value, dict):
            return set(value) | set().union(*(keys(v) for v in value.values())) if value else set()
        if isinstance(value, list):
            return set().union(*(keys(v) for v in value)) if value else set()
        return set()

    cards, methods = strategy_cards(), method_cards(TAGS)
    for dto in (
        projection.build_table(cards),
        projection.build_card_dto(cards, methods, "strategy:truncate-expansion"),
        projection.build_readings_dto([]),
    ):
        assert not (keys(dto) & banned)


def test_only_migration_107_belongs_to_attack_patterns():
    owners = sorted(
        p.name for p in (BACKEND / "db").glob("*.sql")
        if "'strategy'" in p.read_text(encoding="utf-8") or "attack_card" in p.read_text(encoding="utf-8")
    )
    assert owners == ["107_attack_strategy_entry_type.sql"]


def test_learner_route_only_in_the_phase3_module():
    # Phase 3（§11・AK-O1）: 学習者の経路は routes/attack_patterns_learning.py の 1 か所で、表示投影を必ず通る。
    owners = []
    for path in (BACKEND / "api" / "routes").rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        if "/api/learning" in src and "attack-pattern" in src:
            owners.append(path.name)
    assert owners == ["attack_patterns_learning.py"], owners
    src = (BACKEND / "api" / "routes" / "attack_patterns_learning.py").read_text(encoding="utf-8")
    assert "route_class=LearnerDisplayRoute" in src
