"""作業台（Workbench）のガードレール（``docs/features/workbench_design.md`` §3・§9）。

- core は FastAPI を import しない・LLM のテキスト生成を呼ばない（埋め込みは embedding.py 経由のみ）
- ``DELETE FROM`` を書かない・ルーターに DELETE メソッドを置かない（WB7）
- ``workbench_`` の表を読み書きするのは作業台のモジュールだけ（全文走査 — WB-O3
  「到達・当てはまりの宛先は本人だけ」を ``rule-enforced-per-surface`` で守る）
- ルーターの依存は ``_get_current_user``（全ロール）で、教員ゲートを掛けない（WB-O2）
- ルーターは ``LearnerDisplayRoute`` を付けず、表示投影の対象外リストに理由つきで載る（WB-O4）
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from tests.guardrail_helpers import assert_source_does_not_import  # noqa: E402

CORE_DIR = BACKEND / "core" / "workbench"
ROUTE = BACKEND / "api" / "routes" / "workbench.py"
CORE_FILES = sorted(CORE_DIR.glob("*.py"))

#: ``workbench_`` の表に触れてよいファイル（作業台の実装・その migration・テスト）。
ALLOWED_TABLE_READERS = {ROUTE.resolve(), *(p.resolve() for p in CORE_FILES)}


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_core_does_not_import_fastapi_or_llm_generation():
    for path in CORE_FILES:
        assert_source_does_not_import(_read(path), ["fastapi"], context=str(path))
        src = _read(path)
        for forbidden in ("generate_text", "generate_structured", "generate_conversation_turn"):
            assert forbidden not in src, f"{path.name} が LLM のテキスト生成を呼んでいる: {forbidden}"


def test_embedding_goes_through_the_common_helper_only():
    for path in CORE_FILES:
        src = _read(path)
        if "generate_embeddings" in src:
            raise AssertionError(f"{path.name} は embed_with_context を使う（generate_embeddings を直接呼ばない）")
    assert "from core.llm_worker.embedding import embed_with_context" in _read(CORE_DIR / "fit.py")


def test_no_delete_statements():
    for path in [*CORE_FILES, ROUTE]:
        assert not re.search(r"\bDELETE\s+FROM\b", _read(path), re.IGNORECASE), path.name


def test_router_has_no_delete_method_and_no_teacher_gate():
    src = _read(ROUTE)
    assert ".delete(" not in src
    assert "_require_teacher" not in src and "_require_system_admin" not in src
    assert "Depends(_get_current_user)" in src


def test_router_is_not_a_learner_display_route_and_is_declared_excluded():
    src = _read(ROUTE)
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "APIRouter":
            assert not any(k.arg == "route_class" for k in node.keywords)
    guard = _read(BACKEND / "tests" / "test_display_projection_guardrails.py")
    assert re.search(r'EXCLUDED_ROUTE_MODULES = \{[^}]*"workbench"', guard)
    assert "WB-O4" in guard


def test_workbench_tables_are_read_only_by_workbench_modules():
    offenders = []
    for base in (BACKEND / "core", BACKEND / "api", ROOT / "src"):
        for path in base.rglob("*.py"):
            if path.resolve() in ALLOWED_TABLE_READERS:
                continue
            if re.search(
                r"\b(FROM|JOIN|INTO|UPDATE)\s+workbench_(frames|frame_\w+|parts|part_instances|challenges)\b",
                _read(path),
                re.IGNORECASE,
            ):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"作業台の表を作業台以外のモジュールが読んでいる: {offenders}"


def test_every_store_query_against_workbench_tables_scopes_the_owner():
    """``FROM`` / ``UPDATE`` / ``INSERT`` の各 SQL 文字列に持ち主の条件が現れること。"""
    src = _read(CORE_DIR / "store.py")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "sa_text":
            continue
        arg = node.args[0] if node.args else None
        text = ""
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            text = arg.value
        elif isinstance(arg, ast.JoinedStr):
            text = "".join(v.value for v in arg.values if isinstance(v, ast.Constant))
        if "workbench_" not in text:
            continue
        # 内部の下請け（同じ枠の中のノード数・親の実在）は、呼び出し前に持ち主を確かめた枠 id でだけ呼ぶ。
        if "COUNT(*) FROM workbench_frame_nodes" in text or "SELECT 1 FROM workbench_frame_nodes" in text:
            continue
        assert "owner_id" in text, text[:200]


def test_known_features_and_scene_are_registered():
    from core import llm_policy
    from core.llm_usage.schema import KNOWN_FEATURES

    for feature in ("embedding:workbench_fit", "workbench:counterexample", "workbench:rival_frame"):
        assert feature in KNOWN_FEATURES
    assert llm_policy.scene_for_feature("embedding:workbench_fit") is None
    assert llm_policy.scene_for_feature("workbench:counterexample") == "workbench"
    assert llm_policy.scene_for_feature("workbench:rival_frame") == "workbench"
    assert llm_policy._FEATURE_ENV_SETTINGS["workbench:counterexample"] == ("workbench_llm_model", "fast")


def test_settings_have_workbench_limits():
    from core.config import Settings

    fields = Settings.model_fields
    assert fields["workbench_upload_max_per_day"].default == 3
    assert fields["workbench_fit_max_calls_per_day"].default == 30
    assert fields["workbench_llm_model"].default == ""
