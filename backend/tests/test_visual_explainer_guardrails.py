"""論文の図解（PV層）— ガードレール（構造で守る約束）。

設計: ``docs/features/paper_visual_explainer_design.md`` PV1〜PV10・§6.3・§7.1。
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.guardrail_helpers import (
    assert_module_tree_does_not_import,
    assert_module_tree_forbids,
    assert_source_forbids,
    extract_function_source,
)
from tests.visual_explainer_testkit import BACKEND, tiny_material

from core import display_projection  # noqa: E402
from core.visual_explainer import prompt, validator  # noqa: E402

PKG = BACKEND / "core" / "visual_explainer"


def _src(name: str) -> str:
    return (PKG / name).read_text(encoding="utf-8")


def _calls_named(path: Path, name: str) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called == name:
                count += 1
    return count


def _imports_module(path: Path, module: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            return True
        if isinstance(node, ast.Import) and any(a.name == module for a in node.names):
            return True
    return False


class TestPackageDiscipline:
    def test_no_fastapi(self):
        assert_module_tree_does_not_import(PKG, ["fastapi"])

    def test_no_row_deletion(self):
        assert_module_tree_forbids(PKG, ["DELETE FROM", "delete from"])

    def test_only_builder_and_verify_call_the_llm(self):
        # direction.py = 動画の演出（§17.3・1 回の操作で 1 コール）。
        # concepts.py = 「この論文ならではの概念」の図（§21・概念を選ぶ 1 コールと、概念ごとに描く 1 コール）。
        callers = {p.name for p in PKG.glob("*.py") if _calls_named(p, "structured_call")}
        assert callers == {"builder.py", "verify.py", "direction.py", "concepts.py"}
        assert _calls_named(PKG / "concepts.py", "structured_call") == 2
        assert not _imports_module(PKG / "concepts.py", "core.llm")  # LLM 関数は builder が渡す
        importers = {p.name for p in PKG.glob("*.py") if _imports_module(p, "core.llm")}
        assert importers <= {"builder.py", "verify.py", "direction.py"}
        # 1 回の操作で AI は最大 3 コール: 生成と修復は 1 つの関数を 2 度通る。
        assert _calls_named(PKG / "builder.py", "structured_call") == 1
        assert _calls_named(PKG / "verify.py", "structured_call") == 1
        assert _calls_named(PKG / "direction.py", "structured_call") == 1

    def test_material_and_validator_are_not_llm_callers(self):
        for name in ("material.py", "validator.py", "prompt.py"):
            assert_source_forbids(_src(name), ["generate_text", "structured_call(", "from core.llm import"], context=name)

    def test_material_reads_artifacts_only_through_the_canonical_reader(self):
        src = _src("material.py")
        assert "document_run_artifacts(" in src
        assert_source_forbids(
            src,
            ["document_analysis_artifacts", "SELECT stage_outputs", ", stage_outputs", "stage_outputs->",
             "FROM theory_claims\n", "FROM theory_claims "],
            context="material.py",
        )
        assert "theory_claims_live" in src


class TestPrompt:
    def test_contract_phrases_are_in_the_source(self):
        literals = {
            node.value
            for node in ast.walk(ast.parse(_src("prompt.py")))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        for rule in (*prompt.GENERATION_RULES, *prompt.VERIFY_RULES, prompt.RULE_NO_NUMERIC_PLATES):
            assert rule in literals, rule

    def test_contract_phrases_reach_the_prompt(self):
        material = tiny_material(reconstructed=True)
        material["all_equations_reconstructed"] = True
        text = prompt.build_generation_prompt(material, max_plates=6)
        for rule in prompt.GENERATION_RULES:
            assert rule in text
        assert prompt.RULE_NO_NUMERIC_PLATES in text
        from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE

        assert UNTRUSTED_SOURCE_NOTICE in text
        # 指示が先、素材（untrusted 区画）が後。
        assert text.index(prompt.RULE_ONE_POINT) < text.index(UNTRUSTED_SOURCE_NOTICE)

    def test_no_domain_words_in_instructions(self):
        words = ("バイアス", "歪度", "尖度", "重力", "銀河", "galaxy", "skewness", "kurtosis", "宇宙", "cosmolog")
        assert_source_forbids(_src("prompt.py"), words, context="prompt.py")
        static = "\n".join(
            [
                *prompt.GENERATION_RULES,
                *prompt.VERIFY_RULES,
                prompt.GENERATION_INTRO,
                prompt.VERIFY_INTRO,
                prompt.spec_shapes_text(),
                prompt.vocabulary_text(),
            ]
        )
        assert_source_forbids(static, words, context="static prompt")

    def test_spec_shapes_come_from_schema(self):
        from core.visual_explainer import schema

        text = prompt.spec_shapes_text()
        for plate_type, model in schema.SPEC_MODELS.items():
            assert f"- {plate_type}:" in text
            for field in model.model_fields:
                assert f"{field}:" in text
        assert_source_forbids(_src("prompt.py"), ['"question"', '"approach"', '"nodes"'], context="prompt.py")

    def test_no_system_role_or_sampling_parameters(self):
        for name in ("prompt.py", "builder.py", "verify.py"):
            assert_source_forbids(_src(name), ['"system"', "'system'", "temperature=", "max_tokens="], context=name)


class TestValidatorVocabulary:
    def test_uses_display_projection_internal_id_regex(self):
        assert validator.INTERNAL_ID_TOKEN_RE is display_projection.INTERNAL_ID_TOKEN_RE
        src = _src("validator.py")
        assert "from core.display_projection import INTERNAL_ID_TOKEN_RE" in src
        assert_source_forbids(src, ['"tex_', "r'tex_", "claim_span", "theory_op_", "_IMMEDIATE_DIGIT_PREFIXES", "eq[_"], context="validator.py")

    def test_escalation_terms_come_from_the_canonical_list(self):
        from episteme_graph.agents.discuss_opening.schema import FORBIDDEN_PHRASES

        assert set(FORBIDDEN_PHRASES) <= set(validator.forbidden_terms())


class TestBuilderOrder:
    def test_checks_run_before_saving(self):
        body = extract_function_source(_src("builder.py"), "build_and_store_plates")
        i_material = body.index("build_material(")
        i_skip = body.index("STATUS_SKIPPED")
        i_generate = body.index("_generate(")
        i_validate = body.index("validate_plates(")
        i_verify = body.index("run_verification(")
        i_save = body.index("store.save_candidates(")
        assert i_material < i_skip < i_generate < i_validate < i_verify < i_save
        assert "usage_context(FEATURE_GENERATE" in body
        assert "session.close()" in body

    def test_feature_names(self):
        from core.llm_usage.schema import KNOWN_FEATURES
        from core.visual_explainer import builder, verify

        assert builder.FEATURE_GENERATE == "admin:visual_explainer"
        assert verify.FEATURE_VERIFY == "admin:visual_explainer_verify"
        assert {builder.FEATURE_GENERATE, verify.FEATURE_VERIFY} <= set(KNOWN_FEATURES)
