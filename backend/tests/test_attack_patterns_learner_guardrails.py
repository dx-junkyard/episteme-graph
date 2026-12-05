"""攻略の型のライブラリ Phase 3 — 学習者側のガードレール（§11・AK-O1 / AK3 / AK7 / AK-O2）。"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tests.guardrail_helpers import assert_source_does_not_import, assert_source_forbids  # noqa: E402

LEARNER = BACKEND / "core" / "attack_patterns" / "learner.py"
ROUTE = BACKEND / "api" / "routes" / "attack_patterns_learning.py"
LEARNING = BACKEND / "api" / "routes" / "learning.py"
WORKBENCH_ROUTE = BACKEND / "api" / "routes" / "workbench.py"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_core_is_pure_of_fastapi_and_llm():
    src = _src(LEARNER)
    assert_source_does_not_import(src, ["fastapi", "starlette", "core.llm", "core.llm_worker", "openai"],
                                  context="learner.py")
    assert "generate_text" not in src


def test_learner_route_is_projected_read_only_and_calls_no_llm():
    src = _src(ROUTE)
    assert "route_class=LearnerDisplayRoute" in src
    assert_source_does_not_import(src, ["core.llm", "core.llm_worker"], context=ROUTE.name)
    for method in ("@learning_router.post", "@learning_router.put", "@learning_router.patch",
                   "@learning_router.delete"):
        assert method not in src
    # 読み取りの表には core.attack_patterns.learner を通してだけ触れる。
    assert "readings_store" not in src and "paper_attack_readings" not in src


def test_learner_reads_confirmed_rows_only():
    src = _src(LEARNER)
    assert "STATUS_CANDIDATE" not in src
    assert "statuses=(readings_store.STATUS_CONFIRMED,)" in src


def test_learner_reads_frozen_cards_only():
    src = _src(LEARNER)
    assert "library_entry_versions" in src and "latest_version_no > 0" in src
    # 教員向けの読み口（候補を含む）を学習者側で使わない。
    assert "store.load_cards(" not in src
    assert "mc_store.load_cards(" not in src


def test_allowed_set_is_a_required_keyword():
    tree = ast.parse(_src(LEARNER))
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    for name in ("learner_storyline", "learner_card_papers"):
        kwonly = [a.arg for a in fns[name].args.kwonlyargs]
        assert "allowed_document_ids" in kwonly, name
        defaults = dict(zip(kwonly, fns[name].args.kw_defaults))
        assert defaults["allowed_document_ids"] is None, name  # 既定値なし（必須）
    kwonly = [a.arg for a in fns["documents_with_storyline"].args.kwonlyargs]
    assert "document_ids" in kwonly


def test_no_writes_and_no_ledger():
    src = _src(LEARNER)
    assert_source_forbids(src, ["INSERT INTO", "UPDATE ", "DELETE FROM", "SET status"], context="learner.py")
    assert_source_forbids(src, ["epistemic_ledger", "assumption_nodes", "core.doubt"], context="learner.py")


def test_predict_is_not_stored_and_has_no_answer_field():
    src = _src(LEARNER)
    for banned in ('"correct"', '"answer"', '"is_correct"', "record_interest_trace", "reconstruction"):
        assert banned not in src, banned


def test_opening_flag_is_attached_in_the_route_layer():
    src = _src(LEARNING)
    assert src.count("_attach_attack_storyline_flags(") >= 3  # 定義 + 2 つの開幕
    assert "paper_attack_readings" not in src and "attack_patterns.readings_store" not in src
    opening = _src(BACKEND / "core" / "discuss" / "opening.py")
    assert "attack" not in opening  # core の開幕投影は非改変（LLM 0 回のまま）


def test_workbench_reaches_teacher_readings_through_the_learner_projection():
    src = _src(WORKBENCH_ROUTE)
    assert "attack_learner.learner_storyline(" in src
    assert "readings_store" not in src and "paper_attack_readings" not in src
    assert "LearnerDisplayRoute" not in src.split('me_router = APIRouter(')[1].split(")")[0]
