"""数式描画の共有の口（js/math-macros.js = window.EGMath）のガードレール（IK-1220）。

- 画面で KaTeX を呼ぶ箇所は、すべて ``EGMath.renderToString`` / ``EGMath.autoRenderOptions`` を通す
  （マクロ表・パッケージ命令の展開・描画失敗時の代替を面ごとに足さない — P-0014）。
- KaTeX を読み込むページは math-macros.js を、KaTeX を呼ぶスクリプトより前に読み込む。
- 動画のレンダラ（videorenderer）も同じファイルを COPY して読む（複製を書かない）。
- 描画できなかった式は赤い生 TeX ではなく、素の式 + 控えめな印に落とす。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend" / "public"
JS_DIR = PUBLIC / "js"
SHARED = JS_DIR / "math-macros.js"
FIXTURE = Path(__file__).parent / "fixtures" / "tex_macros" / "package_macro_cases.json"

_RENDER_CALL_RE = re.compile(r"([A-Za-z_$][\w$]*)\s*\.\s*renderToString\s*\(")


def _js_sources():
    return sorted(p for p in JS_DIR.glob("*.js") if p.name != SHARED.name)


def test_shared_file_declares_the_single_entry():
    text = SHARED.read_text(encoding="utf-8")
    assert "root.EGMath = {" in text
    for name in ("renderToString", "autoRenderOptions", "expandPackageMacros", "isFailed", "MACROS"):
        assert name in text, name
    # physics / tensor の主要命令を受けること
    for cmd in ("qty", "dd", "dv", "pdv", "vb", "expval", "abs", "norm", "order", "tensor", "indices", "braket"):
        assert f"{cmd}:" in text or f'"\\\\{cmd}"' in text, cmd
    assert "この式は描画できませんでした" in text


def test_every_katex_render_call_goes_through_egmath():
    offenders = []
    for path in _js_sources():
        for match in _RENDER_CALL_RE.finditer(path.read_text(encoding="utf-8")):
            if match.group(1) not in ("EGMath", "m"):
                offenders.append(f"{path.name}: {match.group(0)}")
            elif match.group(1) == "m":
                # m は EGMath を指す局所変数に限る（paper-plates / simulation-lab）
                src = path.read_text(encoding="utf-8")
                assert re.search(r"\bm\s*=\s*(?:root|window)\.EGMath\b", src), path.name
    assert offenders == [], offenders


def test_auto_render_uses_shared_options():
    for path in _js_sources():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "renderMathInElement(" in line and "typeof" not in line and "if (" not in line:
                assert "EGMath.autoRenderOptions" in line, f"{path.name}: {line.strip()}"


@pytest.mark.parametrize("page", ["index.html", "admin.html"])
def test_pages_load_shared_file_before_renderers(page):
    html = (PUBLIC / page).read_text(encoding="utf-8")
    assert "katex.min.js" in html
    pos = html.find('src="/js/math-macros.js')
    assert pos >= 0, page
    for script in re.findall(r'<script[^>]+src="/js/([\w-]+)\.js', html):
        src = (JS_DIR / f"{script}.js")
        if not src.exists() or script == "math-macros":
            continue
        if "EGMath" in src.read_text(encoding="utf-8"):
            assert html.find(f'src="/js/{script}.js') > pos, f"{page}: {script}.js は math-macros.js の後に読む"


def test_videorenderer_copies_shared_file():
    dockerfile = (ROOT / "videorenderer" / "Dockerfile").read_text(encoding="utf-8")
    ignore = (ROOT / "videorenderer" / "Dockerfile.dockerignore").read_text(encoding="utf-8")
    stage = (ROOT / "videorenderer" / "stage" / "stage.html").read_text(encoding="utf-8")
    assert "COPY frontend/public/js/math-macros.js /app/stage/math-macros.js" in dockerfile
    assert "!frontend/public/js/math-macros.js" in ignore
    assert stage.find('src="math-macros.js"') < stage.find('src="paper-plates.js"')
    assert not (ROOT / "videorenderer" / "stage" / "math-macros.js").exists()


def test_frontend_expansion_matches_python_fixture_node():
    """node が使える環境だけ: JS の expandPackageMacros が Python と同じ出力を返す。"""
    if shutil.which("node") is None:
        pytest.skip("node unavailable")
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
    script = (
        "global.window = {};"
        f"require({json.dumps(str(SHARED))});"
        f"const cases = {json.dumps(cases)};"
        "const bad = cases.filter(c => window.EGMath.expandPackageMacros(c.input) !== c.expected);"
        "console.log(JSON.stringify(bad));"
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.strip()) == []
