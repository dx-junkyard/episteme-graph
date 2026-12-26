"""管理画面の DI モジュールが apiFetch に渡すパスの規律（2026-11-27・goal_loop 第 2 周）。

admin.js の ``apiFetch(path)`` は ``API + path``（API = "/api"）で組む。DI で受けたモジュールが
``"/api/admin/..."`` を渡すと ``/api/api/admin/...`` になり、nginx の SPA フォールバックが index.html を
200 で返して「Unexpected token '<'」で画面が開かない（並べて比べる画面で実際に起きた）。
単体の DTO 差し込みでは見えないので、全 JS を走査して固定する。
"""
from __future__ import annotations

import re
from pathlib import Path

JS_DIR = Path(__file__).resolve().parents[2] / "frontend" / "public" / "js"
# apiFetch( "…" ) / apiFetch( '…' ) と、直前の行で var path = "/api/…" を作って渡す形の両方を見る。
_DIRECT = re.compile(r"""apiFetch(?:Raw)?\(\s*["']/api/""")
_PATH_VAR = re.compile(r"""var\s+path\s*=\s*["']/api/""")
# 定数に "/api/…" を置いて apiFetch に渡す形（部品の一覧の CATALOG_PATH で実際に起きた — 2026-12-05）。
_CONST = re.compile(r"""\b(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*["']/api/""")


def test_no_module_passes_api_prefixed_path_to_api_fetch():
    offenders: list[str] = []
    for js in sorted(JS_DIR.glob("admin*.js")):
        text = js.read_text(encoding="utf-8")
        if "deps.apiFetch" not in text and js.name != "admin.js":
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if _DIRECT.search(line) or (_PATH_VAR.search(line) and "deps.apiFetch" in text):
                offenders.append(f"{js.name}:{i}: {line.strip()[:120]}")
    assert offenders == [], "apiFetch には /api を除いたパスを渡す: " + "; ".join(offenders)


def test_no_api_prefixed_constant_is_passed_to_api_fetch():
    """``var CATALOG_PATH = "/api/…"`` を ``apiFetch(CATALOG_PATH)`` に渡すと二重の接頭辞になる（全 JS）。"""
    offenders: list[str] = []
    for js in sorted(JS_DIR.glob("*.js")):
        text = js.read_text(encoding="utf-8")
        if "apiFetch" not in text:
            continue
        for name in set(_CONST.findall(text)):
            pat = re.compile(r"apiFetch(?:Raw)?\(\s*" + re.escape(name) + r"\b")
            for i, line in enumerate(text.splitlines(), 1):
                if pat.search(line):
                    offenders.append(f"{js.name}:{i}: {line.strip()[:120]}")
    assert offenders == [], "apiFetch には /api を除いたパスを渡す: " + "; ".join(offenders)


def test_direct_api_prefixed_literal_is_not_passed_anywhere():
    """admin*.js 以外（学習画面・共有部品）も含めて、apiFetch に /api 付きの文字列を直接渡さない。"""
    offenders: list[str] = []
    for js in sorted(JS_DIR.glob("*.js")):
        for i, line in enumerate(js.read_text(encoding="utf-8").splitlines(), 1):
            if _DIRECT.search(line):
                offenders.append(f"{js.name}:{i}: {line.strip()[:120]}")
    assert offenders == [], "apiFetch には /api を除いたパスを渡す: " + "; ".join(offenders)
