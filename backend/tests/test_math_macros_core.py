"""数式の描画の是正（IK-1220〜1224）— Python 側の規則。

- パッケージの命令（physics / tensor）の展開は ``agents/tex_package_macros.py`` が正本で、
  画面側（``js/math-macros.js``）と同じ出力を返す（fixture ``tex_macros/package_macro_cases.json``）。
- 命令語の直後に英字が続く箇所の空白を落とさない（``\\phi X`` を ``\\phiX`` にしない）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from episteme_graph.agents.tex_package_macros import (  # noqa: E402
    GLUED_PREFIX_COMMANDS,
    collapse_tex_whitespace,
    expand_package_macros,
    join_tex,
    split_glued_commands,
    uses_package_macros,
)

FIXTURE = Path(__file__).parent / "fixtures" / "tex_macros" / "package_macro_cases.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["input"][:40] for c in CASES])
def test_expansion_matches_fixture(case):
    assert expand_package_macros(case["input"]) == case["expected"]


def test_expansion_leaves_no_package_command_when_args_present():
    for case in CASES:
        if case["input"] in ("\\qty", "\\vb", "\\braket{a|b}"):
            continue
        assert not uses_package_macros(case["expected"]), case


def test_expansion_never_raises_on_broken_input():
    for text in ("\\qty(", "\\dv{", "\\tensor{T}", "\\vb", "\\", "", None, "\\dd[", "\\pdv{f}{"):
        assert isinstance(expand_package_macros(text), str)


class TestBoundary:
    def test_join_keeps_space_after_control_word(self):
        assert join_tex("\\phi", "X") == "\\phi X"
        assert join_tex("\\phi", "_1") == "\\phi_1"
        assert join_tex("G_{3", "X") == "G_{3X"
        assert join_tex("", "X") == "X"

    def test_collapse_whitespace(self):
        assert collapse_tex_whitespace("\\bar W ( \\lambda )") == "\\bar W(\\lambda)"
        assert collapse_tex_whitespace("G _ { 3 \\phi X }") == "G_{3\\phi X}"
        assert collapse_tex_whitespace("x y") == "xy"

    def test_split_glued_only_uppercase_continuation(self):
        assert split_glued_commands("G_{3\\phiX}") == "G_{3\\phi X}"
        assert split_glued_commands("\\barW(\\lambda)") == "\\bar W(\\lambda)"
        assert split_glued_commands("\\hatB^abc") == "\\hat B^abc"
        # 正しい命令（先頭命令 + 小文字）は分けない
        for ok in ("\\dots", "\\ddots", "\\multimap", "\\beth", "\\checkmark", "\\barwedge", "\\pitchfork",
                   "\\varphi", "\\phi", "\\hbar"):
            assert split_glued_commands(ok) == ok

    def test_glued_prefix_list_matches_frontend(self):
        js = (ROOT / "frontend" / "public" / "js" / "math-macros.js").read_text(encoding="utf-8")
        start = js.index("var GLUED_PREFIXES = [")
        block = js[start:js.index("];", start)]
        for name in GLUED_PREFIX_COMMANDS:
            assert f'"{name}"' in block, name


class TestConsumers:
    def test_skeleton_symbol_unit_keeps_space(self):
        from core.library import equation_skeleton as es

        tiers = es.tiered_skeletons("H = 2\\bar X G_{3\\phi X} + G_{3\\phi}")
        names = set(tiers["symbol_unit"].symbol_map.values())
        assert "G_{3\\phi X}" in names
        assert not any("\\phiX" in n for n in names)

    def test_skeleton_join_mirrors_src(self):
        from core.library import equation_skeleton as es

        for left, right in (("\\phi", "X"), ("\\phi", "_"), ("a", "b"), ("", "x"), ("\\bar", "{")):
            assert es._join_tex(left, right) == join_tex(left, right)

    def test_symbol_registry_normalize_keeps_command_boundary(self):
        from episteme_graph.agents.symbol_registry.builder import normalize_symbol

        assert normalize_symbol("\\bar W(\\lambda)") == "\\bar W(λ)"
        assert normalize_symbol("\\bar{W}") == normalize_symbol("\\bar W") == "\\bar W"
        assert normalize_symbol("\\hat{B}^{abc}") == "\\hat B^abc"
        assert normalize_symbol("\\mathrm{b}_1") == "b_1"
        assert normalize_symbol("x y") == "xy"

    def test_plain_math_expands_package_commands(self):
        from core.theory_modules.schema import canvas_math, plain_math

        assert plain_math("\\vb v") == "v"
        assert plain_math("\\vb{x}_i") == "x_i"
        assert "vb" not in canvas_math("\\vb x")
        assert plain_math("G_{3\\phiX}") == "G_3φ X"

    def test_ingest_expands_only_when_package_declared(self):
        from core.document_pipeline import tex_archive as ta

        with_pkg = ta._extract_simple_macros(
            "\\documentclass{article}\\usepackage{amsmath,physics}\\begin{document}x\\end{document}"
        )
        without = ta._extract_simple_macros("\\documentclass{article}\\begin{document}x\\end{document}")
        assert ta._clean_equation("\\dd s^2 = \\qty(1+a)", macros=with_pkg) == "\\mathrm{d} s^2 = \\left(1+a\\right)"
        assert ta._clean_equation("\\qty(x)", macros=without) == "\\qty(x)"
        assert ta._clean_inline_math("\\vb x", with_pkg) == "\\mathbf{x}"
