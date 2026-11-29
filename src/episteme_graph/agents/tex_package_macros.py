"""TeX のパッケージ命令の展開と、命令語の境界を保つ結合（IK-1220〜1224）。

正本の宣言:

- **パッケージの命令の展開**: physics（``\\qty`` ``\\dd`` ``\\dv`` ``\\pdv`` ``\\vb`` ``\\expval``
  ``\\abs`` ``\\norm`` ``\\order`` …）・tensor（``\\tensor`` ``\\indices``）・physics 形の
  ``\\braket{a}{b}`` を標準の LaTeX に書き換える。KaTeX はこれらを知らず、区切り記号を引数に取る形
  （``\\qty(…)``）は KaTeX の ``macros`` でも受けられない。画面側の同じ規則は
  ``frontend/public/js/math-macros.js`` の ``expandPackageMacros``（一致は
  ``backend/tests/fixtures/tex_macros/package_macro_cases.json`` で固定）。
- **命令語の境界**: 字句を連結・空白を除くとき、命令語（``\\phi``）の直後に英字が続くなら空白を
  1 つ保つ（``\\phi X`` を ``\\phiX`` という別の命令にしない）。``join_tex`` / ``collapse_tex_whitespace``
  を使い、``"".join`` / ``re.sub(r"\\s+", "", …)`` を LaTeX に直接書かない。
- **詰まった命令の読み直し**: 既に詰まって保存された ``\\phiX`` ``\\barW`` を、既知の命令語 +
  英字に分け直す（``split_glued_commands``）。表示の直前にだけ使い、保存値は書き換えない。

決定論・stdlib のみ・例外を出さない（src / backend の両方から import する）。
"""
from __future__ import annotations

import re

__all__ = [
    "GLUED_PREFIX_COMMANDS",
    "collapse_tex_whitespace",
    "expand_package_macros",
    "join_tex",
    "split_glued_commands",
    "uses_package_macros",
]

_CONTROL_WORD_END_RE = re.compile(r"\\[A-Za-z]+$")

#: 詰まった命令（``\\phiX``）を分け直すときに先頭として認める命令語。ギリシャ文字とアクセント・
#: 書体の命令だけ（分野語を入れない）。画面側の同じ表は math-macros.js の GLUED_PREFIXES。
GLUED_PREFIX_COMMANDS: tuple[str, ...] = (
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "pi",
    "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon", "phi",
    "varphi", "chi", "psi", "omega",
    "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon",
    "Phi", "Psi", "Omega",
    "bar", "hat", "tilde", "vec", "dot", "ddot", "check", "breve", "acute", "grave",
    "widehat", "widetilde", "overline", "underline",
    "partial", "nabla", "ell", "hbar",
)

_PACKAGE_COMMANDS = frozenset({
    "qty", "pqty", "bqty", "Bqty", "vqty", "abs", "norm", "order", "expval", "ev",
    "vb", "vu", "va", "ensuremath", "braket", "comm", "acomm", "dd", "dv", "pdv",
    "tensor", "indices",
})
_PACKAGE_COMMAND_RE = re.compile(r"\\(" + "|".join(sorted(_PACKAGE_COMMANDS, key=len, reverse=True)) + r")(?![A-Za-z])")

_MAX_STEPS = 20000


def join_tex(left: str, right: str) -> str:
    """2 つの LaTeX 断片をつなぐ。命令語で終わり、次が英字で始まるときだけ空白を挟む。"""
    if not left:
        return right or ""
    if not right:
        return left
    if _CONTROL_WORD_END_RE.search(left) and right[0].isalpha():
        return left + " " + right
    return left + right


def collapse_tex_whitespace(text: str) -> str:
    """空白を取り除く。ただし命令語の直後に英字が続く箇所は空白 1 つを残す。"""
    parts = re.split(r"\s+", str(text or ""))
    out = ""
    for part in parts:
        if part:
            out = join_tex(out, part)
    return out


def _glued_split_re() -> re.Pattern[str]:
    names = sorted(GLUED_PREFIX_COMMANDS, key=len, reverse=True)
    return re.compile(r"\\(" + "|".join(names) + r")([A-Z][A-Za-z]*)")


_GLUED_RE = _glued_split_re()


def split_glued_commands(text: str) -> str:
    """詰まって保存された命令（``\\phiX`` / ``\\barW``）を ``\\phi X`` / ``\\bar W`` に分け直す。

    既知の先頭命令（``GLUED_PREFIX_COMMANDS``）の直後に**大文字**が続くときだけ分ける。LaTeX の
    命令は先頭命令 + 小文字で続くもの（``\\dots`` ``\\multimap`` ``\\beth`` ``\\checkmark``）が
    あるので、小文字の続きは分けない（画面側は KaTeX が未定義と言った名前だけを分ける）。
    """

    def _split(match: "re.Match[str]") -> str:
        return "\\" + match.group(1) + " " + match.group(2)

    return _GLUED_RE.sub(_split, str(text or ""))


def uses_package_macros(tex: str) -> bool:
    """式に展開対象のパッケージ命令があるか。"""
    return bool(_PACKAGE_COMMAND_RE.search(str(tex or "")))


# ---------------------------------------------------------------------------
# 字句の読み取り
# ---------------------------------------------------------------------------

def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t\n":
        i += 1
    return i


def _read_balanced(s: str, i: int, open_: str, close: str) -> tuple[str, int] | None:
    if i >= len(s) or s[i] != open_:
        return None
    depth = 0
    k = i
    while k < len(s):
        c = s[k]
        if c == "\\":
            k += 2
            continue
        if c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return s[i + 1:k], k + 1
        k += 1
    return None


def _read_bars(s: str, i: int) -> tuple[str, int] | None:
    if i >= len(s) or s[i] != "|":
        return None
    depth = 0
    k = i + 1
    while k < len(s):
        c = s[k]
        if c == "\\":
            k += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == "|" and depth == 0:
            return s[i + 1:k], k + 1
        k += 1
    return None


def _read_arg(s: str, i: int) -> tuple[str, int] | None:
    j = _skip_ws(s, i)
    if j >= len(s):
        return None
    c = s[j]
    if c == "{":
        return _read_balanced(s, j, "{", "}")
    if c == "\\":
        m = re.match(r"\\([A-Za-z]+|.)", s[j:])
        return (m.group(0), j + len(m.group(0))) if m else None
    if c.isascii() and c.isalnum():
        return c, j + 1
    return None


def _read_braced(s: str, i: int) -> tuple[str, int] | None:
    j = _skip_ws(s, i)
    return _read_balanced(s, j, "{", "}") if j < len(s) and s[j] == "{" else None


def _read_optional(s: str, i: int) -> tuple[str, int] | None:
    j = _skip_ws(s, i)
    return _read_balanced(s, j, "[", "]") if j < len(s) and s[j] == "[" else None


def _read_delimited(s: str, i: int) -> tuple[str, str, str, int] | None:
    j = _skip_ws(s, i)
    if j >= len(s):
        return None
    c = s[j]
    pairs = {"(": ("(", ")", "(", ")"), "[": ("[", "]", "[", "]"), "{": ("{", "}", "\\{", "\\}")}
    if c in pairs:
        o, cl, lo, lc = pairs[c]
        r = _read_balanced(s, j, o, cl)
        return (lo, lc, r[0], r[1]) if r else None
    if c == "|":
        r = _read_bars(s, j)
        return ("|", "|", r[0], r[1]) if r else None
    return None


def _stagger_indices(spec: str) -> str:
    out: list[str] = []
    s = str(spec or "")
    i = 0
    while i < len(s):
        i = _skip_ws(s, i)
        if i >= len(s):
            break
        c = s[i]
        if c not in "^_":
            i += 1
            continue
        arg = _read_arg(s, i + 1)
        if not arg:
            break
        out.append(c + "{" + expand_package_macros(arg[0]) + "}")
        i = arg[1]
    return "{}".join(out)


def _math_d(order: str | None) -> str:
    return "\\mathrm{d}^{" + order + "}" if order else "\\mathrm{d}"


def _rewrite(name: str, s: str, i: int) -> tuple[str, int] | None:  # noqa: C901 — 命令ごとの分岐
    star = False
    if i < len(s) and s[i] == "*":
        star = True
        i += 1
    x = expand_package_macros
    if name == "qty":
        r = _read_delimited(s, i)
        if not r:
            return None
        return "\\left" + r[0] + x(r[2]) + "\\right" + r[1], r[3]
    if name in ("pqty", "bqty", "Bqty", "vqty", "abs", "norm", "order", "expval", "ev",
                "vb", "vu", "va", "ensuremath"):
        a = _read_arg(s, i) if name in ("vb", "vu", "va") else _read_braced(s, i)
        if not a:
            return None
        body, end = x(a[0]), a[1]
        simple = {
            "pqty": "\\left(" + body + "\\right)",
            "bqty": "\\left[" + body + "\\right]",
            "Bqty": "\\left\\{" + body + "\\right\\}",
            "vqty": "\\left|" + body + "\\right|",
            "abs": "\\left\\lvert " + body + "\\right\\rvert ",
            "norm": "\\left\\lVert " + body + "\\right\\rVert ",
            "order": "\\mathcal{O}\\left(" + body + "\\right)",
            "ensuremath": "{" + body + "}",
            "vb": ("\\boldsymbol{" if star else "\\mathbf{") + body + "}",
            "vu": "\\hat{" + ("\\boldsymbol{" if star else "\\mathbf{") + body + "}}",
            "va": "\\vec{" + body + "}",
        }
        if name in simple:
            return simple[name], end
        b = _read_braced(s, end)
        if b:
            state = x(b[0])
            return "\\left\\langle " + state + "\\middle|" + body + "\\middle|" + state + "\\right\\rangle ", b[1]
        return "\\left\\langle " + body + "\\right\\rangle ", end
    if name == "braket":
        a = _read_braced(s, i)
        b = _read_braced(s, a[1]) if a else None
        if not b:
            return None
        return "\\left\\langle " + x(a[0]) + "\\middle|" + x(b[0]) + "\\right\\rangle ", b[1]
    if name in ("comm", "acomm"):
        a = _read_braced(s, i)
        b = _read_braced(s, a[1]) if a else None
        if not b:
            return None
        o, c = ("\\left[", "\\right]") if name == "comm" else ("\\left\\{", "\\right\\}")
        return o + x(a[0]) + "," + x(b[0]) + c, b[1]
    if name == "dd":
        opt = _read_optional(s, i)
        after = opt[1] if opt else i
        order = opt[0] if opt else None
        j = _skip_ws(s, after)
        if j < len(s) and s[j] == "{":
            a = _read_balanced(s, j, "{", "}")
            if a:
                return _math_d(order) + x(a[0]), a[1]
        if j < len(s) and s[j] == "(":
            a = _read_balanced(s, j, "(", ")")
            if a:
                return _math_d(order) + "\\left(" + x(a[0]) + "\\right)", a[1]
        return _math_d(order), after
    if name in ("dv", "pdv"):
        sym = "\\mathrm{d}" if name == "dv" else "\\partial "
        opt = _read_optional(s, i)
        a = _read_braced(s, opt[1] if opt else i)
        if not a:
            return None
        b = _read_braced(s, a[1])
        pow_ = "^{" + opt[0] + "}" if opt and opt[0] else ""
        if not b:
            return "\\frac{" + sym + pow_ + "}{" + sym + x(a[0]) + pow_ + "}", a[1]
        c = _read_braced(s, b[1]) if name == "pdv" else None
        if c:
            return (
                "\\frac{" + sym + "^{2}" + x(a[0]) + "}{" + sym + x(b[0]) + " " + sym + x(c[0]) + "}",
                c[1],
            )
        return "\\frac{" + sym + pow_ + x(a[0]) + "}{" + sym + x(b[0]) + pow_ + "}", b[1]
    if name == "tensor":
        pre = _read_optional(s, i)
        a = _read_braced(s, pre[1] if pre else i)
        b = _read_braced(s, a[1]) if a else None
        if not b:
            return None
        prefix = "{}" + _stagger_indices(pre[0]) if pre else ""
        return prefix + "{" + x(a[0]) + "}" + _stagger_indices(b[0]), b[1]
    if name == "indices":
        a = _read_braced(s, i)
        if not a:
            return None
        return "{}" + _stagger_indices(a[0]), a[1]
    return None


def expand_package_macros(tex: str) -> str:
    """パッケージの命令を標準の LaTeX に書き換える（決定論・例外を出さない）。

    読めない形（引数が欠けている等）の命令はそのまま残す。
    """
    s = str(tex if tex is not None else "")
    if "\\" not in s:
        return s
    try:
        out = ""
        i = 0
        steps = 0
        while i < len(s) and steps < _MAX_STEPS:
            steps += 1
            c = s[i]
            if c != "\\":
                out += c
                i += 1
                continue
            m = re.match(r"\\([A-Za-z]+)", s[i:])
            if not m:
                out += s[i:i + 2]
                i += 2
                continue
            name = m.group(1)
            nxt = i + len(m.group(0))
            if name in _PACKAGE_COMMANDS:
                r = _rewrite(name, s, nxt)
                if r:
                    out = join_tex(out, r[0])
                    i = r[1]
                    if _CONTROL_WORD_END_RE.search(out) and i < len(s) and s[i].isalpha():
                        out += " "
                    continue
            out += m.group(0)
            i = nxt
        if i < len(s):
            out += s[i:]
        return out
    except Exception:  # noqa: BLE001 — 読めない入力は元のまま
        return s
