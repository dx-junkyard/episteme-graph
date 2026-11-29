"""式の骨格（共通ライブラリの「式」の層・``shared_library_vision_design.md`` §4.3）。

正規化した LaTeX の**完全一致**では、別の論文どうしの同じ式は 1 つも拾えなかった（2026-11-21 の
実測: 29 論文・2,055 行で完全一致 38 形はすべて同じ論文を 2 回取り込んだ組）。同じ式でも論文ごとに
記号・添字の名前・太字や空白の書き方が違うからである。ここでは記号を**初出順のプレースホルダ**に
置き換えた形（骨格）を作り、骨格が一致した 2 式を「記号を読み替えると同じ形になる」候補にする
（§4.3 の 2 段目。3 段目の「変形で一致」は機械は言わない = CL-O2）。

純関数のみ。FastAPI / sqlalchemy / LLM を import しない（KR5 / CL10）。

手順（:func:`skeleton`）:

1. **入力の選び方は既存の正本に従う**: ``latex`` が空なら ``plain_text``（
   ``episteme_graph.agents.content_normalization.normalize_equation_for_hash`` と同じ選び方）と
   Unicode NFKC。ただし ``normalize_equation_for_hash`` の**空白の除去はここでは通さない** —
   ``\\alpha b`` が ``\\alphab`` になり命令の境目が壊れるため、字句に分けてから空白を捨てる。
   数式モードの囲み（``$`` ``\\[`` ``\\(`` 等）は字句の段で捨てる（同じ集合）。
2. **表示だけの命令を落とす**: ``\\bm`` ``\\mathbf`` ``\\boldsymbol`` ``\\mathit``（中身は残す）/
   ``\\left`` ``\\right`` ``\\big`` 系 / 空白命令（``\\,`` ``\\;`` ``\\!`` ``\\quad`` …）/
   ``\\displaystyle`` / ``\\label`` ``\\tag``（引数ごと）/ ``\\nonumber`` / 環境
   （``\\begin{aligned}`` 等）/ ``&`` / ``\\\\`` / 単独の ``{}`` / 末尾の句読点。
   ``\\overset{A}{B}`` / ``\\stackrel`` は飾り A を落として B を残す。
   定義の等号（``:=`` ``\\equiv`` ``\\coloneqq`` ``\\triangleq``）は ``=`` に揃える（論文ごとの流儀の差）。
   ``\\cdot`` は掛け算の並置と同じに扱って落とす（``\\times`` は残す — 外積・桁表記と区別できない）。
3. **記号をプレースホルダに置き換える**: ラテン文字 1 字・ギリシャ文字命令・``\\ell`` ``\\hbar`` 等・
   ``\\mathcal`` ``\\mathbb`` 等の書体つきの文字・``\\hat`` ``\\bar`` 等のアクセントつきの塊・
   ``\\mathrm{..}`` / ``\\text{..}`` の語を、初出順に ``V1, V2, …``（同じ記号は同じプレースホルダ）。
   **添字（``_``）の中**の記号は別の名前空間 ``I1, I2, …``（添字の規約 ``ij`` / ``\\mu\\nu`` の
   違いを吸収する）。上付き（``^``）は冪と区別できないので構造として残し、中身は通常の記号として扱う。
   演算子・関数（``\\int`` ``\\sum`` ``\\frac`` ``\\partial`` ``\\exp`` ``\\sin`` ``\\log`` ``\\nabla`` …）・
   括弧・``= + -`` ・``\\pi`` ``\\infty`` は残す。グループの波括弧は引数（``\\frac`` ``\\sqrt``
   ``^`` ``_``）のときだけ残し、それ以外は平らにする（``{x}`` と ``x`` を同じにする）。
4. **数値リテラルは ``N`` に畳む**。理由: 同じ形の式でも係数・次数の数値の書き方
   （``1/2`` と ``0.5``・展開の次数の番号 ``P_{13}`` と ``P_{22}``）が論文ごとに違い、数値を残すと
   形の一致が数値の一致に引きずられる。畳んだ結果「係数だけ違う式」が同じ骨格になり得るので、
   数値の並びを :attr:`SkeletonResult.numbers` に残し、:func:`symbol_correspondence` が
   ``numbers_match`` で「数値が違う」ことを候補の根拠に添える（CL5・黙って落とさない）。

限界（設計書 §12 にも書く）:

- **和・積の項の並び替えには対応しない**（``a+b`` と ``b+a`` は別の骨格）。可換性を辿るには
  式の木を正規化する数式処理が要り、本層の非スコープ（§11）。
- 記号の「役割」（定める量・受け取る量）までは見ない。初出順なので ``x = f(y)`` と ``y = f(x)``
  は同じ骨格になる（同じ形なので一致は正しいが、対応表は位置で付く）。
- 添字の中の数値と記号を区別しないと ``P_{11}`` と ``P_{lin}`` が別の骨格になる（区別は保つ）。
- 骨格が同じでも物理的に同じ式とは限らない（§4.3: 骨格の一致は「同一性の**候補**」まで）。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# 語彙（コード定数）
# ---------------------------------------------------------------------------

#: 骨格のハッシュの桁数（``candidate_key`` に使う）。
SKELETON_DIGEST_CHARS = 32

#: 別名の統一（§12.4 の段 1）を骨格に入れるか。
ALIAS_UNIFY = True

#: 可換な並び（和の項・積の因子）を形のキーで正準化するか（設計書 §12.3 の試行の結果で決める）。
REORDER_COMMUTATIVE = False

#: 骨格の規則の版。規則を変えたら上げる（evidence に残し、旧い版の候補と言い分ける）。
#: ``s2``（2026-11-22・§12.4）= 別名の統一（``\\vec`` ``\\Braket`` ``\\td`` ``\\dd`` …）と、演算子の
#: 種類に並列の ``,`` を数えない下限。骨格のハッシュが ``s1`` と変わる。
SKELETON_RULE_VERSION = "s2"

#: 候補にする下限（:func:`is_substantial`）— 2026-11-21 の開発スタックの実データ
#: （29 論文・2,055 行）で決めた値。根拠は設計書 §12。
#: 骨格の**芯の字句**の数の下限。芯 = 添字（``_{..}``）と波括弧を除いた字句（添字の
#: ``_ { I1 }`` で字句の数が水増しされ、``r_s = R_vir / c_vir`` のような比の定義が下限を
#: 越えてしまうのを防ぐ）。``w(a) = w_0 + w_a(1-a)`` は 12、``x = y/z`` は 5。
SUBSTANTIAL_MIN_TOKENS = 10
#: 記号（``V``）の種類の下限（``w(a) = w_0 + w_a(1-a)`` は ``w`` と ``a`` の 2）。
SUBSTANTIAL_MIN_SYMBOLS = 2
#: 演算子・関数・関係の字句（プレースホルダ・括弧・``^`` ``_`` ``N`` 以外）の種類の下限。
SUBSTANTIAL_MIN_OPERATOR_KINDS = 2

GREEK = frozenset(
    """
    alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa varkappa
    lambda mu nu xi omicron rho varrho sigma varsigma tau upsilon phi varphi chi psi omega
    Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega
    varGamma varDelta varTheta varLambda varXi varPi varSigma varUpsilon varPhi varPsi varOmega
    """.split()
)
#: 記号として扱うギリシャ文字以外の命令。
SYMBOL_COMMANDS = frozenset({"ell", "hbar", "imath", "jmath", "aleph", "beth", "wp", "Re", "Im"})
#: 記号ではなく定数として字句を残すもの（``\\pi`` は π の値として読まれることが多い）。
LITERAL_CONSTANT_COMMANDS = frozenset({"pi", "infty"})
#: 中身を残して命令だけ落とす書体（表示だけ）。
DISPLAY_FONT_COMMANDS = frozenset(
    {"bm", "mathbf", "boldsymbol", "mathit", "pmb", "mathsf", "mathnormal", "bf", "it", "boldmath"}
)
#: 文字の意味を変える書体（記号の一部として残す: ``\\mathcal{L}`` は ``L`` と別の記号）。
SYMBOL_FONT_COMMANDS = frozenset({"mathcal", "mathbb", "mathfrak", "mathscr"})
#: 中身を語（1 つの記号）として読む命令。
TEXT_COMMANDS = frozenset(
    {"text", "textrm", "textit", "textbf", "textsf", "mbox", "mathrm", "operatorname", "rm", "mathtt", "texttt"}
)
#: 後続の文字を語にまとめる書体の切り替え（``{\\rm lin}``）。
TEXT_SWITCH_COMMANDS = frozenset({"rm", "mathrm"})
#: アクセント（記号の一部として残す）。
ACCENT_COMMANDS = frozenset(
    {"hat", "bar", "tilde", "vec", "dot", "ddot", "dddot", "overline", "underline", "widehat",
     "widetilde", "check", "breve", "acute", "grave", "mathring", "overrightarrow"}
)
#: 引数なしで落とす命令（空白・大きさ・表示スタイル）。
DROP_COMMANDS = frozenset(
    {",", ";", "!", ":", " ", "quad", "qquad", "enspace", "thinspace", "medspace", "thickspace",
     "negthinspace", "left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr",
     "biggl", "biggr", "Biggl", "Biggr", "middle", "displaystyle", "textstyle", "scriptstyle",
     "scriptscriptstyle", "nonumber", "notag", "\\", "newline", "cr", "allowbreak", "nobreak",
     "limits", "nolimits", "cdot", "relax", "hfill", "hspace*", "phantom*"}
)
#: 引数ごと落とす命令。
DROP_WITH_ARG_COMMANDS = frozenset({"label", "tag", "hspace", "vspace", "phantom", "hphantom", "vphantom", "ref", "eqref"})
#: 飾り（第 1 引数）を落として第 2 引数を残す命令。
DECORATION_COMMANDS = frozenset({"overset", "stackrel", "underset"})
#: ``=`` に揃える定義の等号。
DEFINITION_EQUALS = frozenset({"equiv", "coloneqq", "triangleq", "doteq", "eqqcolon", "defeq"})
#: 引数を {..} のまま残す命令と、その引数の数。
STRUCTURAL_ARITY = {"frac": 2, "dfrac": 2, "tfrac": 2, "cfrac": 2, "binom": 2, "sqrt": 1}
#: 同じ意味の別名を 1 つに揃える。
COMMAND_ALIASES = {"dfrac": "frac", "tfrac": "frac", "cfrac": "frac", "le": "leq", "ge": "geq",
                   "ne": "neq", "to": "rightarrow", "lbrace": "{", "rbrace": "}", "vert": "|",
                   "lvert": "|", "rvert": "|", "|": "||", "Vert": "||", "lVert": "||", "rVert": "||"}
#: 別名の統一（設計書 §12.4 の段 1。実データの命令の頻度を数えてから作った表 — 推測で網羅しない）。
#: ``\\vec`` / ``\\vb`` は太字と同じ「ベクトルの印」の表示として扱う（中身だけ残す）。
ALIAS_DISPLAY_COMMANDS = frozenset({"vec", "vb", "boxed", "mathclap"})
#: アクセントの別名（論文ごとの自前マクロ ``\\td`` = チルダ、幅つきの別名）。
ALIAS_ACCENTS = {"td": "tilde", "widetilde": "tilde", "widehat": "hat"}
#: 期待値の括弧の別名（中身を ``\\langle … \\rangle`` で囲む）。
ALIAS_EXPECTATION_COMMANDS = frozenset({"Braket", "braket", "expval", "ev"})
#: 後続の 1 文字を書体つきの記号にする切り替え（``\\cal L`` = ``\\mathcal{L}``）。
ALIAS_FONT_SWITCHES = {"cal": "mathcal"}
#: 微分の ``d`` の別名（physics パッケージ ``\\dd``）。``\\mathrm{d}`` と ``{\\rm d}`` は元から ``d``。
ALIAS_DIFFERENTIALS = frozenset({"dd"})
#: 中身を残さず落とす TeX の組版用の命令（式の中身ではない）。
ALIAS_DROP_WITH_TWO_ARGS = frozenset({"addtocounter", "setcounter"})
ALIAS_DROP_WITH_ARG = frozenset({"arabic", "roman"})
ALIAS_DROP = frozenset({"thesection", "qty"})
#: ``\\textcolor{色}{中身}`` は色を落として中身を残す。
ALIAS_COLOR_COMMANDS = frozenset({"textcolor", "color"})

#: 数式モードの囲み（``normalize_equation_for_hash`` と同じ集合 — 字句の段で捨てる）。
MATH_WRAPPERS = frozenset({"[", "]", "(", ")"})
#: 末尾から落とす句読点。
TRAILING_PUNCTUATION = frozenset({".", ",", ";"})

_TOKEN_RE = re.compile(
    r"\\[A-Za-z]+\*?"            # 命令
    r"|\\[^A-Za-z]"              # 記号 1 字の命令（\, \{ \\ など）
    r"|[0-9]+(?:\.[0-9]+)?"      # 数値
    r"|[A-Za-z]"                 # 文字 1 字
    r"|\s+"                      # 空白（区切りとしてだけ使う）
    r"|."                        # その他 1 字
    , re.DOTALL
)

_PLACEHOLDER_RE = re.compile(r"^[VI][0-9]+$")
#: 演算子の種類に数えない字句（括弧・添字の記号・数値・並列の区切りと省略記号）。並列の ``,`` を
#: 数えると ``(n_p, m_p) = (1, 0)`` のような値の組の代入が下限を越える（§12.4 の実測）。
_NON_OPERATOR_TOKENS = frozenset(
    {"{", "}", "^", "_", "N", "(", ")", "[", "]", "'", ",", ";", "\\ldots", "\\dots", "\\cdots"}
)


@dataclass(frozen=True)
class SkeletonResult:
    """骨格の結果（純データ）。

    - ``skeleton``: 骨格の字句を空白で連ねた文字列（内部表現。画面に出さない）。
    - ``digest``: ``sha256(skeleton)`` の先頭 :data:`SKELETON_DIGEST_CHARS` 桁。空の骨格は空文字。
    - ``symbols``: ``((元の記号, "V1"), …)`` 初出順。
    - ``indices``: ``((元の添字の記号, "I1"), …)`` 初出順。
    - ``numbers``: 畳んだ数値リテラルの並び（出現順）。
    - ``token_count`` / ``core_token_count`` / ``symbol_count`` / ``operator_kinds``: 複雑さ（候補の下限の判定に使う。
      **画面に出さない** = CL6）。
    """

    skeleton: str
    digest: str
    symbols: tuple[tuple[str, str], ...] = ()
    indices: tuple[tuple[str, str], ...] = ()
    numbers: tuple[str, ...] = ()
    token_count: int = 0
    core_token_count: int = 0
    symbol_count: int = 0
    operator_kinds: int = 0
    operators: tuple[str, ...] = field(default_factory=tuple)

    @property
    def symbol_map(self) -> dict[str, str]:
        """``{"V1": 元の記号}``。"""
        return {placeholder: original for original, placeholder in self.symbols}

    @property
    def index_map(self) -> dict[str, str]:
        return {placeholder: original for original, placeholder in self.indices}


# ---------------------------------------------------------------------------
# 字句と木
# ---------------------------------------------------------------------------


def _source_text(latex: Any, plain_text: Any = None) -> str:
    source = str(latex or "").strip() or str(plain_text or "").strip()
    return unicodedata.normalize("NFKC", source)


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(text):
        tok = match.group(0)
        if tok.isspace():
            continue
        if tok == "$" or tok == "%":
            continue
        if tok.startswith("\\") and len(tok) == 2 and tok[1] in MATH_WRAPPERS:
            continue
        if tok == "~":
            continue
        tokens.append(tok)
    return tokens


def _parse(tokens: list[str]) -> list[Any]:
    """字句を木にする（``{..}`` を list にまとめる。閉じ忘れ・余りは寛容に扱う）。"""
    root: list[Any] = []
    stack: list[list[Any]] = [root]
    for tok in tokens:
        if tok == "{":
            group: list[Any] = []
            stack[-1].append(group)
            stack.append(group)
        elif tok == "}":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].append(tok)
    return root


def _cmd(tok: Any) -> str:
    return tok[1:] if isinstance(tok, str) and tok.startswith("\\") else ""


def _flat_text(node: Any) -> str:
    """語として読むための平文（``\\mathrm{eff}`` → ``eff``）。"""
    if isinstance(node, list):
        return "".join(_flat_text(n) for n in node)
    if isinstance(node, str):
        if node.startswith("\\"):
            name = node[1:]
            return name if name.isalpha() else ""
        return node
    return ""


#: 記号の印（字句の列の中で「まだプレースホルダを振っていない記号」を表す。並べ替えの段は
#: 記号の**名前を見ずに**並べ、並べ終えてから初出順でプレースホルダを振る）。
_ATOM_MARK = "\x00"


def _atom_token(key: str, *, index: bool) -> str:
    return _ATOM_MARK + ("I" if index else "V") + key


def _is_atom_token(tok: str) -> bool:
    return tok.startswith(_ATOM_MARK)


#: 添字・上付きの直後に置かれたとき、さらに次の波括弧を引数に取る命令。
_ARG_TAKING_COMMANDS = (
    TEXT_COMMANDS | DISPLAY_FONT_COMMANDS | SYMBOL_FONT_COMMANDS | ACCENT_COMMANDS
    | frozenset({"operatorname", "vec", "vb"})
)

#: 数値の印（数値は最後に ``N`` に畳む。記号と添字を塊にする段が元の数値を読めるように残す）。
_NUM_MARK = "\x01"


def _is_num_token(tok: str) -> bool:
    return tok.startswith(_NUM_MARK)


class _Emitter:
    def __init__(self, *, aliases: bool = True) -> None:
        self.out: list[str] = []
        self.aliases = aliases

    def atom(self, key: str, *, index: bool) -> None:
        if key:
            self.out.append(_atom_token(key, index=index))

    # -- 木を辿る ------------------------------------------------------------
    def emit(self, nodes: list[Any], *, index: bool = False) -> None:
        i = 0
        n = len(nodes)
        while i < n:
            node = nodes[i]
            i += 1
            if isinstance(node, list):
                self.emit(node, index=index)
                continue
            tok = node
            name = _cmd(tok)
            if name:
                i = self._emit_command(name, nodes, i, index=index)
                continue
            if tok in ("^", "_"):
                arg, i = _take_arg(nodes, i)
                if (
                    len(arg) == 1
                    and _cmd(arg[0]) in _ARG_TAKING_COMMANDS
                    and i < n
                    and isinstance(nodes[i], list)
                ):
                    # ``P_\\text{m}`` / ``x^\\mathrm{T}``: 添字の命令は直後の波括弧まで引数に取る。
                    arg = [arg[0], nodes[i]]
                    i += 1
                if self.aliases and tok == "^" and arg and all(a == "\\prime" for a in arg):
                    # ``k^\\prime`` と ``k'`` は同じ（別名の統一・§12.5）。
                    self.out.extend(["'"] * len(arg))
                    continue
                self.out.append(tok)
                self.out.append("{")
                self.emit(arg, index=index or tok == "_")
                self.out.append("}")
                continue
            if tok == "&":
                continue
            if tok == ":" and i < n and nodes[i] == "=":
                continue  # ``:=`` → ``=``
            if tok[0].isdigit():
                self.out.append(_NUM_MARK + tok)
                continue
            if tok.isalpha():
                self.atom(tok, index=index)
                continue
            self.out.append(tok)

    def _emit_alias(self, name: str, nodes: list[Any], i: int, *, index: bool) -> int | None:
        """別名の統一（§12.4 の段 1）。扱ったら次の位置、扱わなければ None。"""
        if name in ALIAS_DISPLAY_COMMANDS:
            body, i = _take_arg(nodes, i)
            self.emit(body, index=index)
            return i
        if name in ALIAS_EXPECTATION_COMMANDS:
            body, i = _take_arg(nodes, i)
            self.out.append("\\langle")
            self.emit(body, index=index)
            self.out.append("\\rangle")
            return i
        if name in ALIAS_FONT_SWITCHES:
            if i < len(nodes) and isinstance(nodes[i], str) and nodes[i].isalpha():
                self.atom("\\" + ALIAS_FONT_SWITCHES[name] + "{" + nodes[i] + "}", index=index)
                return i + 1
            return i
        if name in ALIAS_DIFFERENTIALS:
            self.atom("d", index=index)
            return i
        if name in ALIAS_DROP_WITH_TWO_ARGS:
            _, i = _take_arg(nodes, i)
            _, i = _take_arg(nodes, i)
            return i
        if name in ALIAS_DROP_WITH_ARG:
            _, i = _take_arg(nodes, i)
            return i
        if name in ALIAS_DROP:
            return i
        if name in ALIAS_COLOR_COMMANDS:
            _, i = _take_arg(nodes, i)
            if name == "textcolor":
                body, i = _take_arg(nodes, i)
                self.emit(body, index=index)
            return i
        return None

    def _emit_command(self, name: str, nodes: list[Any], i: int, *, index: bool) -> int:
        name = COMMAND_ALIASES.get(name, name)
        if self.aliases:
            i_after = self._emit_alias(name, nodes, i, index=index)
            if i_after is not None:
                return i_after
            name = ALIAS_ACCENTS.get(name, name)
        if name in ("{", "}"):
            self.out.append(name)
            return i
        if name in DROP_COMMANDS:
            if name in ("left", "right", "middle") and i < len(nodes) and nodes[i] == ".":
                return i + 1
            return i
        if name in DROP_WITH_ARG_COMMANDS:
            _, i = _take_arg(nodes, i)
            return i
        if name in ("begin", "end"):
            env, i = _take_arg(nodes, i)
            if name == "begin" and _flat_text(env).rstrip("*") in ("array", "tabular", "alignat"):
                _, i = _take_arg(nodes, i)  # 列の指定
            return i
        if name in DECORATION_COMMANDS:
            _, i = _take_arg(nodes, i)
            body, i = _take_arg(nodes, i)
            self.emit(body, index=index)
            return i
        if name in DEFINITION_EQUALS:
            self.out.append("=")
            return i
        if name in DISPLAY_FONT_COMMANDS:
            if i < len(nodes) and isinstance(nodes[i], list):
                body, i = _take_arg(nodes, i)
                self.emit(body, index=index)
            return i
        if name in TEXT_SWITCH_COMMANDS and not (i < len(nodes) and isinstance(nodes[i], list)):
            # ``{\\rm lin}``: 後続の連続した文字を 1 語にまとめる。
            word = ""
            while i < len(nodes) and isinstance(nodes[i], str) and nodes[i].isalpha() and len(nodes[i]) == 1:
                word += nodes[i]
                i += 1
            if word:
                self.atom(word, index=index)
            return i
        if name in TEXT_COMMANDS:
            body, i = _take_arg(nodes, i)
            word = _flat_text(body)
            if word:
                self.atom(word, index=index)
            return i
        if name in SYMBOL_FONT_COMMANDS:
            body, i = _take_arg(nodes, i)
            self.atom("\\" + name + "{" + _flat_text(body) + "}", index=index)
            return i
        if name in ACCENT_COMMANDS:
            body, i = _take_arg(nodes, i)
            inner = _atom_key(body)
            if inner is not None:
                self.atom("\\" + name + "{" + inner + "}", index=index)
            else:
                self.out.append("\\" + name)
                self.out.append("{")
                self.emit(body, index=index)
                self.out.append("}")
            return i
        if name in GREEK or name in SYMBOL_COMMANDS:
            self.atom("\\" + name, index=index)
            return i
        if name in STRUCTURAL_ARITY:
            self.out.append("\\" + name)
            if name == "sqrt" and i < len(nodes) and nodes[i] == "[":
                # 任意の根の次数 ``\\sqrt[n]{x}``
                close = i + 1
                while close < len(nodes) and nodes[close] != "]":
                    close += 1
                self.out.append("[")
                self.emit(nodes[i + 1:close], index=index)
                self.out.append("]")
                i = close + 1
            for _ in range(STRUCTURAL_ARITY[name]):
                arg, i = _take_arg(nodes, i)
                self.out.append("{")
                self.emit(arg, index=index)
                self.out.append("}")
            return i
        # 演算子・関数・関係・定数（\\int \\sum \\partial \\exp \\pi …）は字句のまま残す。
        self.out.append("\\" + name)
        return i


def _take_arg(nodes: list[Any], i: int) -> tuple[list[Any], int]:
    """``nodes[i]`` を引数として取る（グループならその中身、字句なら 1 つ）。"""
    if i >= len(nodes):
        return [], i
    node = nodes[i]
    if isinstance(node, list):
        return node, i + 1
    return [node], i + 1


def _atom_key(body: list[Any]) -> str | None:
    """アクセントの中身が 1 つの記号ならその鍵（``\\bar\\rho`` → ``\\rho``）。それ以外は None。"""
    flat = [n for n in body if not (isinstance(n, list) and not n)]
    if len(flat) == 1 and isinstance(flat[0], list):
        return _atom_key(flat[0])
    if len(flat) == 1 and isinstance(flat[0], str):
        tok = flat[0]
        name = _cmd(tok)
        if name and (name in GREEK or name in SYMBOL_COMMANDS):
            return tok
        if not name and tok.isalpha():
            return tok
        return None
    if len(flat) == 2 and isinstance(flat[0], str):
        name = _cmd(flat[0])
        if name in DISPLAY_FONT_COMMANDS or name in SYMBOL_FONT_COMMANDS:
            inner = _atom_key(flat[1] if isinstance(flat[1], list) else [flat[1]])
            if inner is None:
                return None
            return inner if name in DISPLAY_FONT_COMMANDS else "\\" + name + "{" + inner + "}"
    return None


def _assign_placeholders(tokens: list[str]) -> tuple[list[str], dict[str, str], dict[str, str]]:
    """記号の印を初出順の ``V1…`` / ``I1…`` に置き換える（記号と添字は別の名前空間）。"""
    symbols: dict[str, str] = {}
    indices: dict[str, str] = {}
    out: list[str] = []
    for tok in tokens:
        if not _is_atom_token(tok):
            out.append(tok)
            continue
        kind, key = tok[1], tok[2:]
        table = indices if kind == "I" else symbols
        if key not in table:
            table[key] = kind + str(len(table) + 1)
        out.append(table[key])
    return out, symbols, indices


# ---------------------------------------------------------------------------
# 可換な並びの正準化（2026-11-21 の試行・設計書 §12.3）
# ---------------------------------------------------------------------------

#: 並びをまたがない区切り（関係と並列）。等号の左右は入れ替えない（移項に踏み込まない）。
_RELATION_TOKENS = frozenset(
    {"=", "<", ">", ",", ";", "\\leq", "\\geq", "\\approx", "\\simeq", "\\sim", "\\propto",
     "\\neq", "\\ll", "\\gg", "\\rightarrow", "\\mapsto", "\\in", "\\subset"}
)
#: 和の項の区切り。
_SIGN_TOKENS = frozenset({"+", "-", "\\pm", "\\mp"})
#: これが最上位にある並びは項を並べ替えない（右へどこまで掛かるかが字句から決まらない）。
_BINDING_OPERATORS = frozenset(
    {"\\int", "\\iint", "\\iiint", "\\oint", "\\sum", "\\prod", "\\lim", "\\partial",
     "\\nabla", "\\max", "\\min", "\\sup", "\\inf"}
)
#: 引数の括弧を取る関数（因子の頭になれる）。
_FUNCTION_HEADS = frozenset(
    {"\\exp", "\\log", "\\ln", "\\sin", "\\cos", "\\tan", "\\sinh", "\\cosh", "\\tanh",
     "\\det", "\\Gamma", "\\erf"}
)
_OPEN_TO_CLOSE = {"{": "}", "(": ")", "[": "]"}


def _build_tree(tokens: list[str]) -> list[Any]:
    """括弧 ``{} () []`` を ``("grp", 開き, 中身, 閉じ)`` にまとめる（対応しない括弧は字句のまま）。"""
    root: list[Any] = []
    stack: list[tuple[str, list[Any]]] = []
    current = root
    for tok in tokens:
        if tok in _OPEN_TO_CLOSE:
            stack.append((tok, current))
            current = []
            continue
        if stack and tok == _OPEN_TO_CLOSE[stack[-1][0]]:
            opener, parent = stack.pop()
            parent.append(("grp", opener, current, tok))
            current = parent
            continue
        current.append(tok)
    while stack:  # 閉じ忘れ: 開きを字句として戻す
        opener, parent = stack.pop()
        parent.append(opener)
        parent.extend(current)
        current = parent
    return current


def _flatten(nodes: list[Any]) -> list[str]:
    out: list[str] = []
    for node in nodes:
        if isinstance(node, tuple):
            out.append(node[1])
            out.extend(_flatten(node[2]))
            out.append(node[3])
        else:
            out.append(node)
    return out


def _shape_key(nodes: list[Any]) -> str:
    """記号の名前を伏せた形のキー（並べる順を記号名に依らずに決める）。"""
    return " ".join(
        ("I" if tok[1] == "I" else "V") if _is_atom_token(tok) else tok for tok in _flatten(nodes)
    )


def _is_group(node: Any, opener: str) -> bool:
    return isinstance(node, tuple) and node[1] == opener


def _split_factors(term: list[Any]) -> list[list[Any]] | None:
    """積の因子に分ける。並べ替えてよいと字句から言えないときは None。"""
    factors: list[list[Any]] = []
    i = 0
    n = len(term)
    while i < n:
        node = term[i]
        factor: list[Any] = [node]
        i += 1
        if isinstance(node, str):
            if node in ("\\frac", "\\binom"):
                for _ in range(2):
                    if i < n and _is_group(term[i], "{"):
                        factor.append(term[i])
                        i += 1
                    else:
                        return None
            elif node == "\\sqrt":
                if i < n and _is_group(term[i], "["):
                    factor.append(term[i])
                    i += 1
                if i < n and _is_group(term[i], "{"):
                    factor.append(term[i])
                    i += 1
                else:
                    return None
            elif _is_atom_token(node) or node in _FUNCTION_HEADS:
                pass
            elif node in ("N", "\\pi", "\\infty"):
                pass
            else:
                return None  # ``/`` ``\\times`` ``!`` ``|`` 演算子など — 並べ替えない
        elif not _is_group(node, "(") and not _is_group(node, "["):
            return None
        # 後置: 添字・上付き・プライム
        while i < n:
            nxt = term[i]
            if nxt in ("^", "_") and i + 1 < n and _is_group(term[i + 1], "{"):
                factor.extend([nxt, term[i + 1]])
                i += 2
            elif nxt == "'":
                factor.append(nxt)
                i += 1
            else:
                break
        # 記号・関数の直後の丸括弧は引数（関数の適用）として同じ因子に含める。
        head = factor[0]
        if (
            isinstance(head, str)
            and (_is_atom_token(head) or head in _FUNCTION_HEADS)
            and i < n
            and _is_group(term[i], "(")
        ):
            factor.append(term[i])
            i += 1
            while i < n and term[i] in ("^", "_") and i + 1 < n and _is_group(term[i + 1], "{"):
                factor.extend([term[i], term[i + 1]])
                i += 2
        factors.append(factor)
    return factors


def _canonical_term(term: list[Any]) -> list[Any]:
    factors = _split_factors(term)
    if not factors or len(factors) < 2:
        return term
    ordered = sorted(factors, key=_shape_key)  # 安定ソート: 同じ形どうしは元の順
    return [node for factor in ordered for node in factor]


def _canonical_segment(segment: list[Any]) -> list[Any]:
    """関係で区切った 1 区間の中で、和の項と積の因子を形のキーで並べる。"""
    if any(isinstance(node, str) and node in _BINDING_OPERATORS for node in segment):
        return segment
    terms: list[tuple[str, list[Any]]] = []
    sign = "+"
    current: list[Any] = []
    for node in segment:
        if isinstance(node, str) and node in _SIGN_TOKENS:
            if current:
                terms.append((sign, current))
                current = []
                sign = node
            elif node == "+":
                sign = sign  # 先頭の ``+`` は意味を持たない
            else:
                sign = node if sign == "+" else ("+" if node == "-" and sign == "-" else node)
            continue
        current.append(node)
    if current:
        terms.append((sign, current))
    elif terms or sign != "+":
        return segment  # 末尾が符号で終わる（崩れた式）— 並べ替えない
    terms = [(sg, _canonical_term(body)) for sg, body in terms]
    if len(terms) < 2:
        if not terms:
            return segment
        sg, body = terms[0]
        return ([sg] if sg != "+" else []) + body
    ordered = sorted(terms, key=lambda pair: (_shape_key(pair[1]), pair[0]))
    out: list[Any] = []
    for position, (sg, body) in enumerate(ordered):
        if position > 0 or sg != "+":
            out.append(sg)
        out.extend(body)
    return out


def _canonical_nodes(nodes: list[Any]) -> list[Any]:
    # 先に括弧の中を正準化する（内側の形が決まってから外側の形のキーを作る）。
    inner = [
        ("grp", node[1], _canonical_nodes(node[2]), node[3]) if isinstance(node, tuple) else node
        for node in nodes
    ]
    out: list[Any] = []
    segment: list[Any] = []
    for node in inner:
        if isinstance(node, str) and node in _RELATION_TOKENS:
            out.extend(_canonical_segment(segment))
            out.append(node)
            segment = []
        else:
            segment.append(node)
    out.extend(_canonical_segment(segment))
    return out


def _reorder_commutative(tokens: list[str]) -> list[str]:
    """可換な並び（和の項・積の因子）を形のキーで正準化する（失敗したら元の列のまま）。"""
    try:
        return _flatten(_canonical_nodes(_build_tree(tokens)))
    except Exception:  # noqa: BLE001
        return tokens


def _strip_trailing(tokens: list[str]) -> list[str]:
    out = list(tokens)
    while out and out[-1] in TRAILING_PUNCTUATION:
        out.pop()
    return out


def _core_tokens(tokens: list[str]) -> list[str]:
    """芯の字句（添字 ``_{..}`` を丸ごと・波括弧を除く）。複雑さの判定だけに使う。"""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "_" and i + 1 < len(tokens) and tokens[i + 1] == "{":
            depth = 0
            i += 1
            while i < len(tokens):
                if tokens[i] == "{":
                    depth += 1
                elif tokens[i] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                i += 1
            i += 1
            continue
        if tok not in ("{", "}"):
            out.append(tok)
        i += 1
    return out


def _collapse_empty_groups(tokens: list[str]) -> list[str]:
    """``^{ }`` / ``_{ }`` の空の引数を落とす（``x^{}`` は ``x``）。"""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        if tokens[i] in ("^", "_") and i + 2 < len(tokens) and tokens[i + 1] == "{" and tokens[i + 2] == "}":
            i += 3
            continue
        out.append(tokens[i])
        i += 1
    return out


# ---------------------------------------------------------------------------
# 公開 API
# ---------------------------------------------------------------------------


def _base_tokens(latex: Any, plain_text: Any = None, *, aliases: bool | None = None) -> list[str]:
    """記号・数値を印のまま残した字句の列（段 1 の正規化まで）。空なら ``[]``。"""
    text = _source_text(latex, plain_text)
    if not text:
        return []
    emitter = _Emitter(aliases=ALIAS_UNIFY if aliases is None else aliases)
    emitter.emit(_parse(_tokenize(text)))
    return _collapse_empty_groups(_strip_trailing(emitter.out))


def _finish(tokens: list[str]) -> SkeletonResult:
    """印つきの字句の列から骨格の結果を作る（数値を ``N`` に畳み、記号を初出順に振る）。"""
    numbers = [tok[1:] for tok in tokens if _is_num_token(tok)]
    tokens = ["N" if _is_num_token(tok) else tok for tok in tokens]
    tokens, symbol_table, index_table = _assign_placeholders(tokens)
    joined = " ".join(tokens)
    digest = (
        hashlib.sha256(joined.encode("utf-8")).hexdigest()[:SKELETON_DIGEST_CHARS] if joined else ""
    )
    operators = tuple(
        sorted({t for t in tokens if not _PLACEHOLDER_RE.match(t) and t not in _NON_OPERATOR_TOKENS})
    )
    return SkeletonResult(
        skeleton=joined,
        digest=digest,
        symbols=tuple(symbol_table.items()),
        indices=tuple(index_table.items()),
        numbers=tuple(numbers),
        token_count=len(tokens),
        core_token_count=len(_core_tokens(tokens)),
        symbol_count=len(symbol_table),
        operator_kinds=len(operators),
        operators=operators,
    )


def skeleton(
    latex: Any, plain_text: Any = None, *, reorder: bool | None = None, aliases: bool | None = None
) -> SkeletonResult:
    """式の骨格を作る（決定論・例外を外に出さない）。

    入力が空・字句に分けられないときは ``skeleton=""`` / ``digest=""`` の結果を返す
    （呼び出し側は :func:`is_substantial` で落とす）。
    """
    try:
        tokens = _base_tokens(latex, plain_text, aliases=aliases)
        if not tokens:
            return SkeletonResult(skeleton="", digest="")
        if REORDER_COMMUTATIVE if reorder is None else reorder:
            tokens = _reorder_commutative(tokens)
        return _finish(tokens)
    except Exception:  # noqa: BLE001 — 骨格が作れない式は候補にしない（空の結果）
        return SkeletonResult(skeleton="", digest="")


def is_substantial(result: SkeletonResult) -> bool:
    """候補にしてよい骨格か（自明な ``V1 = V2`` ・ ``V1 = N`` のような短いものを除く）。

    下限は :data:`SUBSTANTIAL_MIN_TOKENS` / :data:`SUBSTANTIAL_MIN_SYMBOLS` /
    :data:`SUBSTANTIAL_MIN_OPERATOR_KINDS`（実データでの決め方は設計書 §12）。
    """
    if not isinstance(result, SkeletonResult) or not result.digest:
        return False
    return (
        result.core_token_count >= SUBSTANTIAL_MIN_TOKENS
        and result.symbol_count >= SUBSTANTIAL_MIN_SYMBOLS
        and result.operator_kinds >= SUBSTANTIAL_MIN_OPERATOR_KINDS
    )


def symbol_correspondence(a: SkeletonResult, b: SkeletonResult) -> dict:
    """骨格が一致した 2 式の記号の対応表（CL5: なぜ同じと言えたかの材料）。

    Returns:
        ``{"matched": bool, "symbols": [{"placeholder", "a", "b"}], "indices": [...],
        "numbers_match": bool, "renamed": bool}``。骨格が一致しないときは
        ``matched=False`` で表は空（対応を推測で作らない）。``renamed`` は 1 つでも記号名が
        違う（= 完全一致ではなく骨格の一致）ことを示す。
    """
    if not a.digest or a.digest != b.digest or a.skeleton != b.skeleton:
        return {"matched": False, "symbols": [], "indices": [], "numbers_match": False, "renamed": False}
    symbols = _pair_maps(a.symbol_map, b.symbol_map)
    indices = _pair_maps(a.index_map, b.index_map)
    renamed = any(row["a"] != row["b"] for row in [*symbols, *indices])
    return {
        "matched": True,
        "symbols": symbols,
        "indices": indices,
        "numbers_match": list(a.numbers) == list(b.numbers),
        "renamed": renamed,
    }


def _pair_maps(a_map: dict[str, str], b_map: dict[str, str]) -> list[dict]:
    def order(key: str) -> int:
        try:
            return int(key[1:])
        except ValueError:
            return 0

    rows = []
    for placeholder in sorted(set(a_map) | set(b_map), key=order):
        rows.append({"placeholder": placeholder, "a": a_map.get(placeholder, ""), "b": b_map.get(placeholder, "")})
    return rows


# ---------------------------------------------------------------------------
# 仮の名前（§4.2: 名前は形から付ける・片方の論文の見出しを写さない）
# ---------------------------------------------------------------------------

#: 仮の名前であることを示す接頭辞（教員が確定時に直す。確定までこの印を外さない）。
PROVISIONAL_NAME_PREFIX = "仮の名前: "
#: 名前に並べる形の特徴の上限。
PROVISIONAL_NAME_MAX_FEATURES = 3
#: 骨格に現れる字句 → 形の特徴の訳語（出現順に並べる・同じ訳語は 1 回）。
FEATURE_LABELS: tuple[tuple[str, str], ...] = (
    ("\\int", "積分"),
    ("\\sum", "和"),
    ("\\prod", "積"),
    ("\\partial", "偏微分"),
    ("\\nabla", "勾配"),
    ("\\frac", "分数"),
    ("\\sqrt", "平方根"),
    ("\\exp", "指数関数"),
    ("\\log", "対数"),
    ("\\ln", "対数"),
    ("\\sin", "三角関数"),
    ("\\cos", "三角関数"),
    ("\\tan", "三角関数"),
    ("^", "冪"),
)
#: 特徴が 1 つも無いときの言い方。
PROVISIONAL_NAME_FALLBACK_FEATURE = "式の形"


def provisional_entry_name(result: SkeletonResult, defined_symbol: str = "") -> str:
    """式のエントリの仮の名前（決定論）。

    ``仮の名前: {記号} を定める式（分数・積分）`` の形。記号は式が定める記号（解析の
    ``defined_symbols`` の先頭。無ければ骨格の ``V1`` の元の記号）で、**論文の見出し・
    部品名は使わない**。記号の書き方は論文ごとに違うので、名前は仮であることを接頭辞で示す。
    """
    symbol = str(defined_symbol or "").strip()
    if not symbol and result.symbols:
        symbol = result.symbols[0][0]
    tokens = set(result.skeleton.split()) if result.skeleton else set()
    features: list[str] = []
    for token, label in FEATURE_LABELS:
        if token in tokens and label not in features:
            features.append(label)
        if len(features) >= PROVISIONAL_NAME_MAX_FEATURES:
            break
    feature_text = "・".join(features) if features else PROVISIONAL_NAME_FALLBACK_FEATURE
    if symbol:
        return f"{PROVISIONAL_NAME_PREFIX}{symbol} を定める式（{feature_text}）"
    return f"{PROVISIONAL_NAME_PREFIX}{feature_text}の式"



# ---------------------------------------------------------------------------
# 段つきの正準化と部分式（設計書 §12.4）
# ---------------------------------------------------------------------------
# 一致の段（match tier）の語彙の正本は ``core/library/schema.py::EQUATION_MATCH_TIERS``。
# ここは骨格を作る純関数だけを持つ（語彙は文字列で受け渡す）。

#: 上付きを記号の塊に含める印（括弧つきの次数・星・プライム・ダガー）。それ以外の上付きは
#: 冪と区別できないので構造として残す（``x^2`` を ``x`` と別の記号にしない）。
_LABEL_SUPERSCRIPT_TOKENS = frozenset({"(", ")", "[", "]", "*", "\\ast", "\\star", "\\prime", "\\dagger", "'"})


def _raw_key(tok: str) -> str:
    if _is_atom_token(tok):
        return tok[2:]
    if _is_num_token(tok):
        return tok[1:]
    return tok


def _group_end(tokens: list[str], start: int) -> int:
    """``tokens[start] == "{"`` の対応する ``}`` の位置（無ければ -1）。"""
    depth = 0
    for k in range(start, len(tokens)):
        if tokens[k] == "{":
            depth += 1
        elif tokens[k] == "}":
            depth -= 1
            if depth == 0:
                return k
    return -1


_CONTROL_WORD_END_RE = re.compile(r"\\[A-Za-z]+$")


def _join_tex(left: str, right: str) -> str:
    """``agents/tex_package_macros.join_tex`` と同じ規則（このモジュールは A層を import しない層の
    純関数なので複製する。一致は test_math_macros_core.py が固定）。"""
    if not left:
        return right
    if right and _CONTROL_WORD_END_RE.search(left) and right[0].isalpha():
        return left + " " + right
    return left + right


def _merge_symbol_units(tokens: list[str]) -> list[str]:
    """記号 + 添字（+ 印の上付き）を 1 つの記号の塊にする（段 2 = ``symbol_unit``）。

    ``w_0`` ``w_a`` ``w_\\phi`` はそれぞれ 1 つの記号になり、初出順のプレースホルダが振られる。
    添字の中身は塊の名前（記号の対応表に出る元の書き方）にだけ残り、骨格からは消える。
    """
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if not (_is_atom_token(tok) and tok[1] == "V"):
            out.append(tok)
            i += 1
            continue
        key = tok[2:]
        i += 1
        while i + 1 < n and tokens[i] in ("^", "_") and tokens[i + 1] == "{":
            end = _group_end(tokens, i + 1)
            if end < 0:
                break
            inner = tokens[i + 2:end]
            if tokens[i] == "^" and not any(t in _LABEL_SUPERSCRIPT_TOKENS for t in inner):
                break  # 冪は構造として残す
            # 字句の連結は命令語の境界を保つ（``\\phi`` + ``X`` を ``\\phiX`` にしない — IK-1222）。
            joined = ""
            for t in inner:
                joined = _join_tex(joined, _raw_key(t))
            key += tokens[i] + "{" + joined + "}"
            i = end + 1
        out.append(_ATOM_MARK + "V" + key)
    return out


_UNARY_CONTEXT = frozenset({"(", "{", "[", "=", ",", ";", "<", ">", "\\leq", "\\geq", "\\approx",
                            "\\simeq", "\\sim", "\\propto", "\\neq", "\\langle", "|"})


def _drop_signs(tokens: list[str]) -> list[str]:  # noqa: D401
    """符号を無視する（段 3 = ``sign_insensitive``）: ``-`` ``\\pm`` ``\\mp`` を ``+`` にし、
    区間の先頭・括弧の直後の単項の符号を落とす。"""
    out: list[str] = []
    for tok in tokens:
        if tok in ("-", "\\pm", "\\mp"):
            tok = "+"
        if tok == "+" and (not out or out[-1] in _UNARY_CONTEXT or out[-1] == "+"):
            continue
        out.append(tok)
    return out


def tiered_skeletons(latex: Any, plain_text: Any = None) -> dict[str, SkeletonResult]:
    """段ごとの骨格 ``{"skeleton", "symbol_unit", "sign_insensitive"}``（例外を出さない）。

    段 1 ``skeleton`` は :func:`skeleton` と同じ（別名の統一まで）。段 2 は記号と添字を塊に、
    段 3 はさらに符号を無視し和・積の並びを正準化する。段が下がるほど一致は広く・弱くなる。
    """
    empty = SkeletonResult(skeleton="", digest="")
    try:
        base = _base_tokens(latex, plain_text)
        if not base:
            return {"skeleton": empty, "symbol_unit": empty, "sign_insensitive": empty}
        units = _merge_symbol_units(base)
        return {
            "skeleton": _finish(base),
            "symbol_unit": _finish(units),
            # 段 3 は符号を無視したうえで和・積の並びも正準化する（§12.3 で単独では採らなかった
            # 並べ替えを、弱い段にだけ入れる。Hu–Sawicki の f(R) は符号と分母の項の順の両方が違う）。
            "sign_insensitive": _finish(_reorder_commutative(_drop_signs(units))),
        }
    except Exception:  # noqa: BLE001
        return {"skeleton": empty, "symbol_unit": empty, "sign_insensitive": empty}


#: 部分式の下限（式全体の下限より厳しい — 短い部分式は何にでも一致する）。§12.4 の実測で決めた。
SUBEXPRESSION_MIN_TOKENS = 10
SUBEXPRESSION_MIN_SYMBOLS = 3
SUBEXPRESSION_MIN_OPERATOR_KINDS = 1


def is_substantial_subexpression(result: SkeletonResult) -> bool:
    if not isinstance(result, SkeletonResult) or not result.digest:
        return False
    return (
        result.core_token_count >= SUBEXPRESSION_MIN_TOKENS
        and result.symbol_count >= SUBEXPRESSION_MIN_SYMBOLS
        and result.operator_kinds >= SUBEXPRESSION_MIN_OPERATOR_KINDS
    )


@dataclass(frozen=True)
class Subexpression:
    """部分式 1 つ（自分の側の書き方 ``text`` と骨格）。"""

    text: str
    result: SkeletonResult


def render_tokens(tokens: list[str]) -> str:
    """印つきの字句の列を、自分の側の記号で読める LaTeX 風の文字列に戻す（正規化済みの書き方）。"""
    return " ".join(_raw_key(t) for t in tokens)


def _candidate_spans(nodes: list[Any], out: list[list[Any]]) -> None:
    """部分木の候補（括弧の中身・関係で区切った各辺・和の各項・束縛演算子の右側）を集める。"""
    segments: list[list[Any]] = [[]]
    for node in nodes:
        if isinstance(node, tuple):
            out.append(node[2])
            _candidate_spans(node[2], out)
        if isinstance(node, str) and node in _RELATION_TOKENS:
            segments.append([])
        else:
            segments[-1].append(node)
    if len(segments) > 1:
        out.extend(seg for seg in segments if seg)
    for seg in segments:
        terms: list[list[Any]] = [[]]
        for node in seg:
            if isinstance(node, str) and node in _SIGN_TOKENS and terms[-1]:
                terms.append([])
            elif not (isinstance(node, str) and node in _SIGN_TOKENS):
                terms[-1].append(node)
        if len(terms) > 1:
            out.extend(t for t in terms if t)
        for k, node in enumerate(seg):
            if isinstance(node, str) and node in _BINDING_OPERATORS:
                j = k + 1
                while j + 1 < len(seg) and seg[j] in ("^", "_") and _is_group(seg[j + 1], "{"):
                    j += 2
                if j < len(seg):
                    out.append(seg[j:])


#: 部分式を照合する段（§12.5 の実測で決めた。符号と並びを無視して照合し、表示は自分の側の書き方）。
SUBEXPRESSION_LEVEL = "sign_insensitive"


def _is_plain_factor_token(node: Any) -> bool:
    return isinstance(node, str) and (_is_atom_token(node) or _is_num_token(node) or node == "N")


def _is_plain_args(group: Any) -> bool:
    """関数の引数の括弧の中身が記号・数値・並列の区切りだけか（``(z)`` ``(k, z)``）。"""
    return _is_group(group, "(") and all(
        _is_plain_factor_token(t) or t in (",", "'") for t in group[2]
    )


def _is_scripted_plain(span: list[Any], k: int) -> int:
    """``span[k]`` から 1 つの「素朴な因子」を読めたら次の位置、読めなければ -1。

    素朴な因子 = 記号・数値 + ``^{…}`` / ``_{…}``（中身も記号・数値だけ）+ 任意で素朴な引数の
    括弧（``f(z)``）、または数値どうしの分数（``\\frac{1}{3}``）。
    """
    if k < len(span) and span[k] == "\\frac" and k + 2 < len(span):
        num, den = span[k + 1], span[k + 2]
        if (
            _is_group(num, "{") and _is_group(den, "{")
            and all(_is_num_token(t) or t == "N" for t in num[2])
            and all(_is_num_token(t) or t == "N" for t in den[2])
        ):
            return k + 3
        return -1
    if k < len(span) and _is_group(span[k], "(") and _is_polynomial_sum(span[k][2]):
        # 多項式を括った因子（``k^4 (a_0 + a_2\\mu^2 + a_4\\mu^4)``）。
        k += 1
    elif k >= len(span) or not _is_plain_factor_token(span[k]):
        return -1
    else:
        k += 1
    while k + 1 < len(span) and span[k] in ("^", "_") and _is_group(span[k + 1], "{"):
        inner = span[k + 1][2]
        if not inner or not all(_is_plain_factor_token(t) or t in ("-", "+") for t in inner):
            return -1
        k += 2
    if k < len(span) and _is_plain_args(span[k]):
        k += 1
    return k


def _is_polynomial_sum(nodes: list[Any]) -> bool:
    """3 項以上の係数つきの和で、同じ記号が違う冪で 2 回以上現れるもの（1 変数の多項式・展開）。

    ``a_0 + a_2\\mu^2 + a_4\\mu^4`` は多項式、``K_X + 2X K_{XX} - 2G_{3\\phi} - 2X G_{3\\phi X}`` は
    違う関数の組み合わせなので多項式ではない（§12.5: Horndeski の運動項の係数を残すため）。
    """
    if _generic_sum_terms(nodes) < 3:
        return False
    powers: dict[str, set[str]] = {}
    for k, node in enumerate(nodes):
        if isinstance(node, str) and _is_atom_token(node):
            exponent = ""
            if k + 2 < len(nodes) + 1 and k + 1 < len(nodes) and nodes[k + 1] == "^" and k + 2 < len(nodes):
                group = nodes[k + 2]
                if _is_group(group, "{"):
                    exponent = "".join(_raw_key(t) for t in group[2] if isinstance(t, str))
            powers.setdefault(node, set()).add(exponent)
    return any(len(found) >= 2 for found in powers.values())


def _generic_sum_terms(nodes: list[Any]) -> int:
    """素朴な因子の積だけの和なら項の数、そうでなければ 0。"""
    terms = 0
    current = 0
    k = 0
    while k < len(nodes):
        node = nodes[k]
        if isinstance(node, str) and node in _SIGN_TOKENS:
            if current:
                terms += 1
                current = 0
            k += 1
            continue
        nxt = _is_scripted_plain(nodes, k)
        if nxt < 0:
            return 0
        current += 1
        k = nxt
    if current:
        terms += 1
    return terms


#: 関数値の積を一般形とみなす上限（因子の数・引数の和の項の数）。
FUNCTION_VALUE_PRODUCT_MAX_FACTORS = 2
FUNCTION_VALUE_ARG_MAX_TERMS = 2


def _is_plain_sum_args(group: Any) -> bool:
    """引数の括弧の中身が記号・数値か、その 2 項以下の和だけか（``(r - q)`` ``(P_a + P_b)``）。"""
    if not _is_group(group, "("):
        return False
    inner = group[2]
    terms = 0
    expect_factor = True
    for t in inner:
        if isinstance(t, str) and t in _SIGN_TOKENS:
            expect_factor = True
            continue
        if not _is_plain_factor_token(t) or not expect_factor:
            return False
        terms += 1
        expect_factor = False
    return 0 < terms <= FUNCTION_VALUE_ARG_MAX_TERMS


def _is_function_value_product(nodes: list[Any]) -> bool:
    """記号（添字は素朴なもの）に素朴な引数を付けた関数値だけの積で、因子が 2 つ以下か。

    数値の因子・冪・分数・微分・積分などを含む積は対象外（Horndeski の項・運動項の係数・2 点関数の
    定義はどれも当たらない）。
    """
    factors = 0
    k = 0
    while k < len(nodes):
        node = nodes[k]
        if not (isinstance(node, str) and _is_atom_token(node)):
            return False
        k += 1
        if k >= len(nodes) or not _is_plain_sum_args(nodes[k]):
            return False
        k += 1
        factors += 1
    return 0 < factors <= FUNCTION_VALUE_PRODUCT_MAX_FACTORS


def is_generic_form(span: list[Any]) -> bool:
    """部分式が「一般形」か（決定論。§12.5 で実 DB に立った候補から決めた 2 つの型）。

    - **係数つきの和**: 各項が素朴な因子（記号・数値とその冪・添字、素朴な引数の関数値 ``f(z)``、
      数値の分数）の積だけの和（``a_0 + a_2\\mu^2 + a_4\\mu^4`` / ``c_3(z) + f(z) c_1(z)`` /
      ``-\\frac{1}{3} q + \\zeta``）。多項式・係数の組み合わせは、どの論文でも同じ見かけになるが中身は別。
    - **関数 2 つ（以下）の積の期待値**: ``\\langle f(x) g(y) \\rangle`` の形だけのもの。2 点関数の
      定義は右辺（``(2\\pi)^3 \\delta(k+k') P(k)``）の一致で拾えるので、括弧だけの一致は材料にしない。
    """
    nodes = [n for n in span if n is not None]
    if not nodes:
        return False
    # 期待値の括弧だけ
    if nodes[0] == "\\langle" and nodes[-1] == "\\rangle":
        inner = nodes[1:-1]
        factors = 0
        k = 0
        while k < len(inner):
            nxt = _is_scripted_plain(inner, k)
            if nxt < 0:
                if _is_group(inner[k], "(") and factors:
                    k += 1
                    continue
                if inner[k] in ("^", "_") and k + 1 < len(inner) and _is_group(inner[k + 1], "{"):
                    k += 2
                    continue
                if inner[k] == "'":
                    k += 1
                    continue
                return False
            factors += 1
            k = nxt
        if 0 < factors <= 2:
            return True
    # 関数値 2 つ（以下）の積で、引数が記号か記号の和だけ（``H(r-q) f(\\Omega_m)`` と
    # ``P(p) R(P_a + P_b)`` は形が同じでも中身は無関係 — 2026-11-27・IK-1298 で教員が見送った組）
    if _is_function_value_product(nodes):
        return True
    # 係数つきの和（1 項だけの積でも、3 項以上の和を括った因子を含めば一般形）
    terms = _generic_sum_terms(nodes)
    if terms >= 2:
        return True
    return terms == 1 and any(_is_group(node, "(") and _is_polynomial_sum(node[2]) for node in nodes)


_VALUE_JOINERS = frozenset({"\\times", "\\cdot", "\\,"})


def _is_value_declaration(lhs: list[Any], rhs: list[Any]) -> bool:
    """「記号 = 数値（× 単位）」だけの式か（``m_p = 3.2 \\times 10^9 h^{-1} M_\\odot``・IK-1299）。

    左辺は記号 1 つ、右辺は数値を 1 つ以上含み、数値・記号（単位）・``\\times`` と数値だけの
    冪でできているもの。設定値の宣言はどの論文でも同じ形になるが、共通の部品ではない。
    """
    if len(lhs) != 1 or not (isinstance(lhs[0], str) and _is_atom_token(lhs[0])):
        return False
    has_number = False
    k = 0
    while k < len(rhs):
        node = rhs[k]
        if isinstance(node, str) and (_is_num_token(node) or node == "N"):
            has_number = True
        elif isinstance(node, str) and (_is_atom_token(node) or node in _VALUE_JOINERS or node in ("-", "+")):
            pass
        elif node == "^" and k + 1 < len(rhs) and _is_group(rhs[k + 1], "{") and all(
            isinstance(t, str) and (_is_num_token(t) or t in ("-", "+", "N")) for t in rhs[k + 1][2]
        ):
            k += 2
            continue
        else:
            return False
        k += 1
    return has_number


def is_generic_equation(latex: Any, plain_text: Any = None) -> bool:
    """式全体が「一般形の分解」か（右辺がすべて係数つきの和 — ``P(k) = P_1(k) + P_2(k)``）。

    右辺が無い式・判定できない式は偽。式全体の段（骨格・記号と添字の塊・符号を無視）の一致から
    外すために使う（§12.5）。
    """
    try:
        base = _base_tokens(latex, plain_text)
        if not base or "=" not in base:
            return False
        tree = _build_tree(_merge_symbol_units(base))
        sides: list[list[Any]] = [[]]
        for node in tree:
            if isinstance(node, str) and node in _RELATION_TOKENS:
                sides.append([])
            else:
                sides[-1].append(node)
        rhs = [side for side in sides[1:] if side]
        if len(sides) == 2 and rhs and _is_value_declaration(sides[0], rhs[0]):
            return True
        return bool(rhs) and all(is_generic_form(side) for side in rhs)
    except Exception:  # noqa: BLE001
        return False


def subexpressions_with_report(
    latex: Any, plain_text: Any = None, *, level: str | None = None
) -> tuple[list[Subexpression], bool]:
    """部分式の骨格と「一般形を外したか」の真偽（大きい順・骨格で重複除去）。

    ``level`` は照合の段（``symbol_unit`` / ``sign_insensitive``。既定 :data:`SUBEXPRESSION_LEVEL`）。
    表示の ``text`` はどの段でも自分の側の書き方（符号つき）。
    """
    try:
        base = _base_tokens(latex, plain_text)
        if not base:
            return [], False
        units = _merge_symbol_units(base)
        sign_level = (level or SUBEXPRESSION_LEVEL) == "sign_insensitive"

        def _match_result(flat: list[str]) -> SkeletonResult:
            if sign_level:
                return _finish(_reorder_commutative(_drop_signs(flat)))
            return _finish(flat)

        whole = _match_result(units).digest
        spans: list[list[Any]] = []
        _candidate_spans(_build_tree(units), spans)
        seen: set[str] = set()
        found: list[Subexpression] = []
        skipped_generic = False
        for span in spans:
            if any(isinstance(node, str) and node in (",", ";") for node in span):
                continue  # 値・運動量の並び（``k, p, -p``）は形の一致の材料にしない
            flat = _flatten(span)
            result = _match_result(flat)
            if result.digest in seen or result.digest == whole:
                continue
            seen.add(result.digest)
            if not is_substantial_subexpression(result):
                continue
            if is_generic_form(span):
                skipped_generic = True
                continue
            found.append(Subexpression(text=render_tokens(flat), result=result))
        found.sort(key=lambda sub: (-sub.result.core_token_count, sub.result.digest))
        return found, skipped_generic
    except Exception:  # noqa: BLE001
        return [], False


def subexpressions(latex: Any, plain_text: Any = None, *, level: str | None = None) -> list[Subexpression]:
    """部分式の骨格（下限を満たし、一般形でなく、式全体とは違うもの・大きい順）。"""
    return subexpressions_with_report(latex, plain_text, level=level)[0]


# ---------------------------------------------------------------------------
# 読める記号（名前に使う。§12.5: 字句を空白で区切った LaTeX を名前に入れない）
# ---------------------------------------------------------------------------

_GREEK_LETTERS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "varrho": "ρ",
    "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "ell": "ℓ", "hbar": "ℏ", "langle": "⟨", "rangle": "⟩", "prime": "′", "partial": "∂",
    "nabla": "∇", "infty": "∞",
}
_SUPERSCRIPT_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


def readable_symbol(latex: Any) -> str:
    """記号の LaTeX を、名前に入れられる読める文字にする（``\\\\mathrm{SNR}_a`` → ``SNR_a``・
    ``\\\\delta^{(3)}`` → ``δ(3)``・``ds^{2}`` → ``ds²``）。決定論・例外を出さない。"""
    try:
        text = unicodedata.normalize("NFKC", str(latex or ""))
        text = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)\b", "", text)
        text = re.sub(r"\\[,;:! ]", "", text)

        def _greek(match: "re.Match[str]") -> str:
            name = match.group(1)
            return _GREEK_LETTERS.get(name, "")

        text = re.sub(r"\^\s*\{?\s*(\d+)\s*\}?", lambda m: m.group(1).translate(_SUPERSCRIPT_DIGITS), text)
        text = re.sub(r"\^\{?\s*\\prime\s*\}?", "′", text)
        text = re.sub(r"\\([A-Za-z]+)", _greek, text)
        text = text.replace("{", "").replace("}", "").replace("$", "")
        text = re.sub(r"\s+", "", text)
        return text
    except Exception:  # noqa: BLE001
        return ""
