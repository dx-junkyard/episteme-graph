"""作業台の AI の 2 つの役割のガードレール（``docs/features/workbench_design.md`` §7・WB4・WB5）。

- core（challenger / rival / material / prompt）は LLM のテキスト生成関数を名指しせず、
  ``structured_call`` に注入された関数で 1 回だけ呼ぶ。ルートが自モジュールの関数を渡す。
- 論文由来の文は untrusted 区画 + ``UNTRUSTED_SOURCE_NOTICE``・system ロールを使わない。
- 日次上限の消費は 422 になり得る検査の後・LLM の前。
- 対立する枠（``ai_rival``）はノード・置き方・題・範囲を変えられない。本人の枠へ写す経路が無い。
- 可視性 6 軸の ``workbench`` に 2 つの AI 通過点が宣言されている。
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

CORE = BACKEND / "core" / "workbench"
ROUTE = BACKEND / "api" / "routes" / "workbench.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_source(path: Path, name: str) -> str:
    src = _read(path)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node) or ""
    raise AssertionError(f"{name} not found in {path.name}")


def test_core_ai_modules_use_injected_structured_call_once():
    for name in ("challenger.py", "rival.py"):
        src = _read(CORE / name)
        assert "from core.llm_worker.single_shot import structured_call" in src
        assert src.count("structured_call(") == 1, name
        assert "structured_fn=structured_fn" in src
        assert "usage_context(" in src
        assert "from core.llm import" not in src and "import core.llm" not in src


def test_features_match_registry():
    from core.llm_usage.schema import KNOWN_FEATURES
    from core.workbench import challenger, rival

    assert challenger.FEATURE_COUNTEREXAMPLE == "workbench:counterexample" in KNOWN_FEATURES
    assert rival.FEATURE_RIVAL_FRAME == "workbench:rival_frame" in KNOWN_FEATURES


def test_route_injects_its_own_llm_function():
    src = _read(ROUTE)
    assert "from core.llm import generate_text_with_structured_output" in src
    assert src.count("structured_fn=generate_text_with_structured_output") == 2


def test_prompts_carry_the_untrusted_notice_and_no_system_role():
    src = _read(CORE / "prompt.py")
    assert "from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE" in src
    assert '"system"' not in src and "'system'" not in src
    from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE
    from core.workbench import prompt

    assert UNTRUSTED_SOURCE_NOTICE in prompt.COUNTEREXAMPLE_INSTRUCTIONS
    assert UNTRUSTED_SOURCE_NOTICE in prompt.RIVAL_INSTRUCTIONS


def test_quota_is_consumed_after_422_checks_and_before_llm():
    for func, call in (("request_workbench_challenges", "run_counterexample("),
                       ("request_workbench_rival", "run_rival(")):
        body = _function_source(ROUTE, func)
        i_404 = body.index("_require_frame(")
        i_422 = body.rindex("status_code=422")
        i_quota = body.index("consume_daily_quota(")
        i_llm = body.index(call)
        assert i_404 < i_422 < i_quota < i_llm, func


def test_rival_frames_are_guarded_on_every_mutating_route():
    for func in ("create_workbench_node", "update_workbench_node", "put_workbench_placement"):
        assert "_require_own_editable_frame(" in _function_source(ROUTE, func), func
    patch_body = _function_source(ROUTE, "update_workbench_frame")
    assert "_is_rival(current)" in patch_body and "_rival_read_only()" in patch_body


def test_rival_module_never_writes_the_users_frame():
    src = _read(CORE / "rival.py")
    for forbidden in ("update_node(", "set_self_placement(", "update_frame(", "upsert_vector_placements("):
        assert forbidden not in src, forbidden
    assert "origin=schema.FRAME_ORIGIN_AI_RIVAL" in src


def test_no_copy_or_adopt_route_or_store_function():
    route = _read(ROUTE)
    for path in re.findall(r'@me_router\.\w+\("([^"]+)"', route):
        assert not re.search(r"copy|adopt|import|clone|duplicate|merge|apply", path), path
    for name in ("store.py", "rival.py"):
        for fn in re.findall(r"^def (\w+)", _read(CORE / name), re.M):
            assert not re.search(r"copy|adopt|clone|duplicate|merge", fn), f"{name}:{fn}"


def test_settings_and_env_example():
    from core.config import Settings

    fields = Settings.model_fields
    assert fields["workbench_challenge_max_calls_per_day"].default == 20
    assert fields["workbench_rival_max_calls_per_day"].default == 10
    env = _read(ROOT / ".env.example")
    assert "WORKBENCH_CHALLENGE_MAX_CALLS_PER_DAY=20" in env
    assert "WORKBENCH_RIVAL_MAX_CALLS_PER_DAY=10" in env


def test_disclosure_declares_both_ai_touchpoints():
    from core import disclosure_axes as da

    spec = da.get_data_kind("workbench") if hasattr(da, "get_data_kind") else next(
        s for s in da.all_data_kinds() if s.data_kind == "workbench"
    )
    features = {t.feature for t in spec.ai_touchpoints}
    assert {"embedding:workbench_fit", "workbench:counterexample", "workbench:rival_frame"} <= features


def test_trust_boundary_registry_lists_the_workbench_prompt():
    src = _read(BACKEND / "tests" / "test_pdf_trust_boundary_guardrails.py")
    assert '"workbench" / "prompt.py"' in src
