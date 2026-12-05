"""知識の空間 — ガードレール（``docs/features/knowledge_space_design.md`` §2 / §7）。

- core が FastAPI / LLM を import しない・書き込みの SQL が無い（KS1・KS9）
- 論文に触れる読み取りは ``allowed_document_ids`` をキーワード専用の必須引数に持つ（KS3）
- 全体を返す関数・ルートが無い（ルートは node / q を必須にする — KS2）
- DTO に数らしいキーが無い（KS4）
- 対話（talk）: core は LLM のクライアントを直接呼ばず注入を受ける・LLM を呼ぶルートは talk の 1 本だけ・
  応答に数らしいキーが無い（KS8）
"""

from __future__ import annotations

import ast
import inspect
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tests.guardrail_helpers import assert_module_tree_does_not_import, assert_module_tree_forbids  # noqa: E402

CORE = BACKEND / "core" / "knowledge_space"
ROUTE = BACKEND / "api" / "routes" / "knowledge_space.py"

#: 論文（documents とその知識の表）に触れる読み取り関数。
PAPER_READERS = (
    "load_document_titles",
    "load_document_rows",
    "load_identity_appearances",
    "load_method_kind_appearances",
    "load_attack_appearances",
    "load_placements",
    "load_space_material",
)
PAPER_TABLES = ("documents", "element_identity_links", "method_step_kinds", "paper_attack_readings",
                "landscape_placements", "theory_claims_live", "knowledge_derivation_steps", "chunks",
                "knowledge_evidence")


def test_core_does_not_import_fastapi_or_llm():
    assert_module_tree_does_not_import(CORE, ["fastapi", "core.llm", "openai", "core.llm_worker"])
    assert_module_tree_forbids(CORE, ["generate_embeddings", "generate_text"])


def test_core_has_no_write_sql():
    text = "\n".join(p.read_text(encoding="utf-8") for p in CORE.glob("*.py"))
    assert not re.search(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", text, re.I)
    assert ".commit(" not in text
    route = ROUTE.read_text(encoding="utf-8")
    assert not re.search(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", route, re.I)
    assert ".commit(" not in route


def test_paper_readers_require_keyword_only_allowed_document_ids():
    from core.knowledge_space import sources

    for name in PAPER_READERS:
        sig = inspect.signature(getattr(sources, name))
        param = sig.parameters.get("allowed_document_ids")
        assert param is not None, name
        assert param.kind is inspect.Parameter.KEYWORD_ONLY, name
        assert param.default is inspect.Parameter.empty, name


def test_every_paper_table_query_is_in_a_gated_function():
    tree = ast.parse((CORE / "sources.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        body = ast.get_source_segment((CORE / "sources.py").read_text(encoding="utf-8"), node) or ""
        touches = any(re.search(rf"\bFROM\s+{t}\b", body) for t in PAPER_TABLES)
        if touches:
            assert node.name in PAPER_READERS, node.name
            assert "ANY(CAST(:docs AS uuid[]))" in body, node.name


def test_empty_allowed_set_issues_no_sql():
    from core.knowledge_space import sources

    class Boom:
        def execute(self, *a, **k):  # pragma: no cover - 呼ばれたら失敗
            raise AssertionError("SQL must not be issued for an empty allowed set")

    for name in PAPER_READERS[:-1]:
        result = getattr(sources, name)(Boom(), allowed_document_ids=set())
        assert not result, name


def test_no_function_returns_the_whole_space():
    for path in list(CORE.glob("*.py")) + [ROUTE]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                assert not re.search(r"(whole|full_graph|all_nodes|entire|overview|dump)", node.name), node.name
    import routes.knowledge_space as ks

    for route in ks.router.routes:
        import typing

        params = inspect.signature(route.endpoint).parameters.values()
        required = {p.name for p in params if p.name in ("node", "q")}
        # 本文で受ける対話（talk）は、本文のモデルが node を必須にする。
        hints = typing.get_type_hints(route.endpoint)
        for p in params:
            fields = getattr(hints.get(p.name), "model_fields", None) or {}
            if "node" in fields and fields["node"].is_required():
                required.add("node")
        assert required, route.path
    # neighborhood の node は必須（省略で全体を返す形にしない）
    sig = inspect.signature(ks.get_knowledge_space_neighborhood)
    assert sig.parameters["node"].default.is_required()


def test_builder_index_is_not_a_dto():
    """索引（全体）は route の応答にしない。応答は build_neighborhood / search だけ。"""
    src = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        is_route = any(
            isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ("get", "post")
            for d in node.decorator_list
        )
        if not is_route:
            continue
        for ret in (n for n in ast.walk(node) if isinstance(n, ast.Return)):
            assert not (isinstance(ret.value, ast.Name) and ret.value.id == "index"), node.name
    assert "build_neighborhood(" in src and "search.search(" in src


NUMERIC_KEY_RE = re.compile(r"^(count|counts|total|totals|confidence|weight|score|scores|cosine|similarity|n|k|num_\w+|\w+_count)$")


def test_dto_has_no_numeric_keys():
    import importlib.util

    spec = importlib.util.spec_from_file_location("_ks_fixtures", Path(__file__).with_name("test_knowledge_space_core.py"))
    fixtures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixtures)
    from core.knowledge_space import builder, search

    index = builder.build_index(fixtures._material())

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert not NUMERIC_KEY_RE.match(str(key)), key
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for ref in index["nodes"]:
        walk(builder.build_neighborhood(index, ref))
    walk(search.search(index, "近似"))


def test_vocabulary_lives_in_schema():
    """関係・濃さ・凡例の日本語は schema に置く（builder / search / route に表を書かない — KS5）。"""
    from core.knowledge_space import schema

    for rel in schema.REL_ORDER:
        assert set(schema.REL_LABELS[rel]) == {schema.DIR_IN, schema.DIR_OUT}
    for path in (CORE / "builder.py", CORE / "search.py"):
        text = path.read_text(encoding="utf-8")
        for label in schema.FILL_LABELS + tuple(schema.LEGEND_AXIS):
            assert label not in text, (path.name, label)


def test_talk_core_receives_the_call_by_injection():
    """core の talk は 1 往復を ``turn=`` で受ける（LLM のクライアント・共通骨格を import しない — 上の検査と同じ範囲）。"""
    from core.knowledge_space import talk

    sig = inspect.signature(talk.run_talk)
    assert sig.parameters["turn"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["turn"].default is inspect.Parameter.empty
    text = (CORE / "talk.py").read_text(encoding="utf-8")
    assert "UNTRUSTED_SOURCE_NOTICE" in text and "strip_control_sequences" in text


def test_only_talk_route_calls_llm():
    src = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(src)
    callers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            body = ast.get_source_segment(src, node) or ""
            if "structured_turn(" in body:
                callers.add(node.name)
    assert callers == {"_talk_turn", "turn"}  # turn は _talk_turn の内側の関数
    # 上限の消費は 422 / 404 の検査（resolve_center）の後
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "talk_knowledge_space")
    body = ast.get_source_segment(src, fn) or ""
    assert body.index("status_code=422") < body.index("resolve_center(") < body.index("consume_daily_quota(")
    assert "window_history(" in body


def test_talk_dto_has_no_numeric_keys():
    import importlib.util
    from types import SimpleNamespace

    spec = importlib.util.spec_from_file_location("_ks_fixtures_talk_g", Path(__file__).with_name("test_knowledge_space_core.py"))
    fixtures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixtures)
    from core.knowledge_space import builder, schema, talk

    index = builder.build_index(fixtures._material())
    center = schema.paper_ref(fixtures.D1)

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert not NUMERIC_KEY_RE.match(str(key)), key
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    out = {"reply": "x", "move_to": "K1", "destinations": [{"handle": "K1", "reason": "r"}]}
    walk(talk.run_talk(index, center, "近似", prior_messages=[],
                       turn=lambda **kw: SimpleNamespace(reply="x", parsed=out, degraded=False)))
    walk(talk.degraded_result(index, center, "近似"))
