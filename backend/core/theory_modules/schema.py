"""理論モジュール層 — 定数・事実文・表示ラベルの正本（純データ + 純関数）。

設計: ``docs/features/theory_module_layer_design.md``（TM1〜TM10・§5 導出規則・§8.1 DTO）。

このモジュールは FastAPI / sqlalchemy / LLM / embedding を import しない。
表示に関わる規律は3つ:

- TM6 数値非表示: 閾値 k・接点の本数・工程の型の多重度・構造の指紋・モジュールの数を
  DTO に載せない。``FORBIDDEN_KEYS`` をガードレールが DTO 全体に再帰走査する。
- TM10 内部 ID 非表示: 式は印字番号（「式 (12)」）か「番号なし: 要約の先頭」で示し、
  ``eq_tex_*`` / ``eq_op_*`` / ``theory_op_*`` をラベルに使わない。
- TM5 分野中立: ラベルの語は ``core/element_vocab.py`` の既存訳語表と論文データからだけ
  取る。新しい訳語表をここに作らない。

**閾値はコード定数であって環境変数から読まない**（§5.4 / SA7 と同じ扱い）。値を変える
ときは設計書 §3 に実測を足して変え、規則を変えたら ``RULE_VERSION`` を上げる。

モジュールの読み時キー ``module_key``（§5.7 / §13.3）について: 材料は「document_id + 成員 step が
生む式の **equation stable_key**（KO2・内容由来）の昇順列 + level」である。式の stable_key は
呼び出し側（route とパイプラインステージ）が ``persistence.equation_stable_key_map`` で計算して
builder に渡す（builder は DB も persistence も import しない）。写像に無い式は
``EQUATION_ID_KEY_PREFIX + equation_id`` を材料にする。Phase 0（``m1``）は ``equation_id`` の
昇順列を材料にしていた。差し替えに合わせて ``RULE_VERSION`` を ``m2`` に上げた（旧キーとの対応は
取らない）。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from core import display_projection as _dp
from core.text_hygiene import strip_control_sequences

# ---------------------------------------------------------------------------
# ``$…$`` → 表示用プレーンテキスト（正本・TM10）
#
# 事実文に載せるモジュールのラベル（related の対象外の名指し・近い構造の対）、保存行の
# ``visual_label``、グラフレビューのノード名がこの 1 つの関数を通る（judge-deep-07 ②:
# 保存時の旧規則で落とした ``textbfx`` が事実文にそのまま出ていた）。
# ---------------------------------------------------------------------------

_PLAIN_WRAPPER_COMMANDS = (
    "mathrm|rm|bm|mathbf|boldsymbol|text|textrm|textbf|textit|textsf|texttt|textnormal|emph|mathsf|mathtt|"
    "mathcal|mathbb|mathfrak|mathit|mathscr|operatorname|"
    "tilde|hat|bar|vec|dot|ddot|overline|underline|widetilde|widehat"
)
_PLAIN_WRAPPERS_RE = re.compile(r"\\(?:" + _PLAIN_WRAPPER_COMMANDS + r")\s*\{([^{}]*)\}")
_PLAIN_WRAPPERS_BARE_RE = re.compile(
    r"\\(?:" + _PLAIN_WRAPPER_COMMANDS + r")(?:\s+([A-Za-z0-9])|(?![A-Za-z])\s*([^\sA-Za-z0-9{}\\_^$]))"
)
#: 書体の切り替え命令（引数を取らず以降の字の書体を変える — ``{\\cal L}`` / ``\\bf x``）。
#: 命令名を字として残さない（IK-0835: ``\\cal L_\\star`` が「cal L_star」になった）。
#: 書体は記号の同一性に関わらない（``\\mathcal{L}`` も「L」— 囲む形の書体命令と同じ扱い）。
FONT_SWITCH_RE = re.compile(
    r"\\(?:rm|bf|it|bm|cal|sf|tt|sl|sc|mit|boldmath|displaystyle|textstyle|scriptstyle|scriptscriptstyle)"
    r"(?![A-Za-z])\s*"
)
_PLAIN_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "odot": "⊙", "infty": "∞", "partial": "∂",
    "nabla": "∇", "times": "×", "cdot": "·", "pm": "±", "ell": "ℓ", "hbar": "ℏ",
    # 区切り・省略・関係の記号（``\\langle \\cdots \\rangle`` が「langle cdots rangle」に
    # なっていた — judge-deep-07 ②）。
    "langle": "⟨", "rangle": "⟩", "cdots": "⋯", "ldots": "…", "dots": "…", "parallel": "∥",
    "perp": "⊥", "prime": "′", "to": "→", "leq": "≤", "geq": "≥", "le": "≤", "ge": "≥",
    "sim": "∼", "approx": "≈", "propto": "∝", "neq": "≠",
    # 矢印・関係（``\\rightarrow`` は下の ``\\right`` の除去に先に食われて「arrow」になっていた）。
    "rightarrow": "→", "leftarrow": "←", "longrightarrow": "→", "Rightarrow": "⇒", "mapsto": "↦",
    "leftrightarrow": "↔", "equiv": "≡", "simeq": "≃", "ll": "≪", "gg": "≫",
    "int": "∫", "sum": "Σ", "prod": "Π", "sqrt": "√",
    # 関数名は前後を空ける（``p\\sin\\theta`` が「psinθ」と 1 語に読めていた）。
    "sin": " sin ", "cos": " cos ", "tan": " tan ", "ln": " ln ", "log": " log ", "exp": " exp ",
    # 添字の印（``\\mathcal{L}_\\star`` → 「L_⋆」 — 印は落とさず字にする。IK-0835）。
    "star": "⋆", "ast": "∗",
    # ``\\l`` は LaTeX では地の文の字（ł）で、数式の中では定義されない。物理の論文は ``\\l_P``（プランク長）の
    # ように ℓ の意味で書く（IK-1410。KaTeX 側の受け皿は frontend の math-macros.js の MACROS）。
    "l": "ℓ",
}


_PLAIN_FRAC_HEAD_RE = re.compile(r"\\[dt]?frac(?![A-Za-z])\s*")
_PLAIN_FRAC_COMPOUND_RE = re.compile(r"[\s+\-=/]")


_PLAIN_SIZING_RE = re.compile(r"\\(?:big|Big|bigg|Bigg)[lrm]?(?![A-Za-z])\s*")
_PLAIN_DOT_ACCENT_RE = re.compile(
    r"\\(?P<cmd>ddot|dot)(?![A-Za-z])\s*(?:\{\s*(?P<braced>\\[A-Za-z]+|[A-Za-z0-9])\s*\}|(?P<bare>\\[A-Za-z]+|[A-Za-z0-9]))"
)
_DOT_COMBINING = {"dot": "\u0307", "ddot": "\u0308"}


def _dot_accent(match: "re.Match[str]") -> str:
    base = match.group("braced") or match.group("bare") or ""
    if base.startswith("\\"):
        base = _PLAIN_GREEK.get(base[1:], base)
        if base.startswith("\\"):
            return match.group(0)
    return unicodedata.normalize("NFC", base + _DOT_COMBINING[match.group("cmd")])


def _balanced_group(text: str, start: int) -> tuple[str, int] | None:
    """``text[start]`` が ``{`` のとき、対応する ``}`` までの中身と次の位置を返す。"""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "{" and (index == 0 or text[index - 1] != "\\"):
            depth += 1
        elif char == "}" and text[index - 1] != "\\":
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
    return None


def _frac_argument(text: str, start: int) -> tuple[str, int] | None:
    """``\\frac`` の引数 1 つ（``{…}`` か、波括弧なしの 1 字・1 命令語 — ``\\frac12`` / ``\\frac{S}\\hbar``）。

    IK-1410: 波括弧なしの分数が「fracS_Nℏ=frac12」と字の連なりで出ていた。
    """
    position = start
    while position < len(text) and text[position].isspace():
        position += 1
    if position >= len(text):
        return None
    if text[position] == "{":
        return _balanced_group(text, position)
    if text[position] == "\\":
        word = re.match(r"\\[A-Za-z]+", text[position:])
        if word is None:
            return None
        return word.group(0), position + len(word.group(0))
    if text[position] in "}^_$&":
        return None
    return text[position], position + 1


def _expand_fractions(text: str, depth: int = 0) -> str:
    """``\\frac{分子}{分母}`` を「分子/分母」に開く（波括弧の入れ子を数える）。

    分子・分母が 1 項でなければ括弧で囲む。対応する波括弧が取れない分数はそのまま残す
    （後段の命令名の除去に任せる — 例外を出さない）。
    """
    if depth > 4:
        return text
    out: list[str] = []
    position = 0
    while True:
        match = _PLAIN_FRAC_HEAD_RE.search(text, position)
        if match is None:
            out.append(text[position:])
            break
        numerator = _frac_argument(text, match.end())
        denominator = None
        if numerator is not None:
            denominator = _frac_argument(text, numerator[1])
        if numerator is None or denominator is None:
            out.append(text[position:match.end()])
            position = match.end()
            continue

        def _term(value: str) -> str:
            value = _expand_fractions(value, depth + 1).strip()
            return f"({value})" if _PLAIN_FRAC_COMPOUND_RE.search(value) else value

        out.append(text[position:match.start()])
        out.append(f"{_term(numerator[0])}/{_term(denominator[0])}")
        position = denominator[1]
    return "".join(out)


def _expand_tex_for_plain(text: str) -> str:
    """A層の正本（``agents/tex_package_macros``）を関数内 import で使う（SA層解決器の推移的純粋性
    検査は backend だけを sys.path に置くので、読めない環境では元のまま返す）。"""
    try:
        from episteme_graph.agents.tex_package_macros import expand_package_macros, split_glued_commands
    except Exception:  # noqa: BLE001
        return text
    return split_glued_commands(expand_package_macros(text))


def plain_math(text: str) -> str:
    """``$…$`` の LaTeX を、ノードのラベル（プレーンテキスト）用に読める形へ落とす。

    数式描画の代替ではなく、``\\Delta\\Sigma(R)`` を「ΔΣ(R)」程度に整えるだけ。詳細ペインは
    ``theory_object`` の ``$…$`` を数式として描く。
    """
    out = str(text or "").replace("$", "")
    # パッケージの命令（\\vb v / \\qty(…) / \\dd）は標準の LaTeX に開いてから落とす（「vb v」の残骸を
    # 出さない）。詰まって保存された命令（\\barW）は分け直す（IK-1220 / IK-1222）。
    out = _expand_tex_for_plain(out)
    # 二重化した区切り（JSON 由来の ``\\Theta`` / TeX の改行 ``\\``）を先に畳む
    # （第 14 周: 「\Θ^2_GW\」の残骸）。関係記号は読める記号へ（``z\mid Λ`` →「z | Λ」）。
    out = re.sub(r"\\\\+(?=[A-Za-z])", r"\\", out)
    out = re.sub(r"\\\\+", " ", out)
    out = re.sub(r"\\(?:mid|vert)\b", " | ", out)
    # エスケープした波括弧・記号（``\{\Theta\}`` / ``\_``）はバックスラッシュごと畳む
    # （第 17 周: 波括弧だけ消えて「\Θ^2_GW\」が残った）。
    out = re.sub(r"\\[{}]", "", out)
    out = re.sub(r"\\([_%&#])", r"\1", out)
    # 区切りの大きさの命令（``\\Big(`` / ``\\bigl[``）は字を残さない（IK-1410: 「Big(a/a Big)²」）。
    out = _PLAIN_SIZING_RE.sub("", out)
    # 時間微分の点（``\\dot{a}`` → 「ȧ」）は量そのものを変えるので、落とさず結合文字で残す（IK-1410:
    # 修正フリードマン方程式の ȧ が a になっていた）。ほかの飾り（hat / tilde / bar / vec）は従来どおり落とす。
    out = _PLAIN_DOT_ACCENT_RE.sub(_dot_accent, out)
    # 分数は中身を「分子/分母」に開く（``\\frac{Z_2}{2!b_1}`` が「fracZ_22!b_1」になっていた）。
    out = _expand_fractions(out)
    # 記号名の置換は装飾コマンドを剥がす前に行う（剥がした後だと ``\\cdot\\vec{k}`` が
    # ``\\cdotk`` になって名前の境界が消える）。
    out = re.sub(r"\\([A-Za-z]+)", lambda m: _PLAIN_GREEK.get(m.group(1), m.group(0)), out)
    for _ in range(3):
        out = _PLAIN_WRAPPERS_RE.sub(r"\1", out)
        out = _PLAIN_WRAPPERS_BARE_RE.sub(lambda m: m.group(1) or m.group(2) or "", out)
    out = FONT_SWITCH_RE.sub("", out)
    out = re.sub(r"\\(?:left|right|quad|qquad)(?![A-Za-z])|\\[,;!]", "", out)
    out = re.sub(r"\\([A-Za-z]+)", r"\1", out)
    out = out.replace("{", "").replace("}", "")
    # 名前の付かない残りのバックスラッシュ（``\ `` 等）は表示に出さない。
    out = out.replace("\\", "")
    return re.sub(r"\s+", " ", out).strip()



# ---------------------------------------------------------------------------
# キャンバス用の記号の整形（構成図）。plain_math は変えない（保存行・事実文が通るため）。
# ---------------------------------------------------------------------------

_SUBSCRIPTS = dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ"))
_SUPERSCRIPTS = dict(zip(
    "0123456789+-=()abcdefghijklmnoprstuvwxyz",
    "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻ",
))
_SCRIPT_TOKEN_RE = re.compile(r"([_^])(?:\(([0-9A-Za-z])\)|([0-9A-Za-z]))(?![0-9A-Za-z])")
_PLACEMENT_RESIDUE_RE = re.compile(r"^\s*\[[A-Za-z]\]\s*")


def canvas_math(text: Any) -> str:
    """キャンバスの札・帯用の記号の整形。``plain_math`` の結果に対し、``_`` / ``^`` の直後が
    英数字 1 文字（または括弧つきの 1 文字）で、対応する Unicode の下付き・上付きがあるものだけ置き換える。
    置き換え不能な添字が 1 つでもあれば全体を元のまま返す（半端に崩さない）。先頭の ``[b]`` のような
    配置指定の残骸は落とす。"""
    out = _PLACEMENT_RESIDUE_RE.sub("", plain_math(text))
    ok = True

    def _replace(match: "re.Match[str]") -> str:
        nonlocal ok
        table = _SUBSCRIPTS if match.group(1) == "_" else _SUPERSCRIPTS
        char = match.group(2) or match.group(3)
        mapped = table.get(char)
        if mapped is None:
            ok = False
            return match.group(0)
        if match.group(2):  # 括弧つき
            return table["("] + mapped + table[")"]
        return mapped

    replaced = _SCRIPT_TOKEN_RE.sub(_replace, out)
    if not ok or re.search(r"[_^]", replaced):
        return out
    return replaced


# ---------------------------------------------------------------------------
# 規則の版と閾値（env から読まない）
# ---------------------------------------------------------------------------

#: 導出規則の版（§5.7 / §13.3）。§5.2〜5.5 の規則や閾値を変えたら上げる。
#: ``m2``（Phase 1・2026-09-23）: ``module_key`` の材料を式の ``equation_id`` から
#: **equation stable_key**（KO2・内容由来）へ差し替えた。保存行の stable_key も規則の版を
#: 材料に含むので、版を上げると保存済みの行は全て superseded になる（旧キーとの対応は取らない）。
RULE_VERSION = "m2"

#: 外枠モジュールの接点の上限 k（§5.4）。
OUTER_INTERFACE_LIMIT = 3

#: 内側モジュール（外枠の再分割）の接点の上限（§5.4 / §12.3）。内側の接点は「外枠の中で他の
#: 内側モジュールと受け渡す式の本数」（共有の基礎と、外枠そのものの入出力は数えない）。境目の
#: 候補（``INNER_HUB_MIN_CONSUMERS`` の分岐点と循環のまとまりの手前）は、切ったあとの全ての
#: 内側モジュールの接点がこの値以下のときだけ採る。
INNER_INTERFACE_LIMIT = 2

#: 内側の分岐点とみなす「外枠の中でその式を消費する他の初期モジュールの数」の下限（§5.4 / §12.3）。
#: この本数以上に使われる式（共有の基礎を除く）を生む手順は、内側モジュールの先頭になる。
INNER_HUB_MIN_CONSUMERS = 2

#: 共有の基礎とみなす「消費する成員 step の数」の下限（§5.3。入次数は問わない）。
SHARED_FOUNDATION_MIN_CONSUMERS = 4

#: 構造の指紋による同一性候補（規則 ⑤）の対象とする外枠の、成員 step の下限（§13.4）。
MODULE_IDENTITY_MIN_MEMBERS = 3

#: 同上。汎用でない（``generic == false``）工程の型（``edge_type``）の種類の下限（§13.4）。
MODULE_IDENTITY_MIN_PROCESS_KINDS = 2

#: ``module_key`` / 保存行の材料で、equation stable_key が引けない式に付ける接頭辞（§13.3）。
#: 内容由来のキーでないことが材料の字面で分かるようにする。
EQUATION_ID_KEY_PREFIX = "eqid:"

#: 構造の指紋で、A層の語彙が読めず工程の型が分類できない手順の表記（§13.4）。
#: この値を含む指紋のモジュールは同一性候補の対象にしない。
UNCLASSIFIED_EDGE_TYPE = "unclassified"

# ---------------------------------------------------------------------------
# 語彙（DTO の列挙値）
# ---------------------------------------------------------------------------

LEVEL_OUTER = "outer"
LEVEL_INNER = "inner"

ISOLATED_CYCLE = "cycle"
ISOLATED_INTERFACE_TOO_WIDE = "interface_too_wide"

#: 成員にする step を持つチェーンの種別（§5.2-1）。
MEMBER_CHAIN_TYPES: tuple[str, ...] = ("equation_chain", "mixed_chain")
#: 成員にせず sink として持つチェーンの種別（§5.2-3）。
SINK_CHAIN_TYPES: tuple[str, ...] = ("system_level",)
#: 主張の列（依存ではない。§5.2-2 / §7）。
CLAIM_CHAIN_TYPES: tuple[str, ...] = ("claim_chain",)

#: 詳細ノードとして読む graph_layer（main は集約なので step と対応付けない）。
DETAIL_GRAPH_LAYERS: tuple[str, ...] = ("equation_detail", "debug")
GRAPH_LAYER_DEBUG = "debug"

#: 裏付けの強さの順（弱いほど後ろ）。モジュールの裏付けは成員の最も弱いもの（§5.6）。
BACKING_ORDER: tuple[str, ...] = (
    "source_backed",
    "partially_source_backed",
    "review_required",
)
BACKING_INFERRED = "inferred"

#: 本文スニペットの上限（論文層の reference index と同じ 200 字）。
TEXT_SNIPPET_MAX = 200
#: 「番号なし: 要約の先頭」の上限（TM10）。
LABEL_SNIPPET_MAX = 40
#: 理論対象の上限（normalizer の ``_theory_object`` と同じ 120 字）。
THEORY_OBJECT_MAX = 120
#: 理論対象に印字番号を並べるときの上限。
THEORY_OBJECT_LABELS_MAX = 3

#: TM6: DTO に出してはならないキー（ガードレールが再帰走査する）。正本は display_projection（DP2）。
FORBIDDEN_KEYS: tuple[str, ...] = _dp.THEORY_MODULE_FORBIDDEN_KEYS

#: TM10: 表示ラベル・本文に出してはならない内部 ID の形（テスト兼用）。
INTERNAL_ID_RE = _dp.THEORY_MODULE_INTERNAL_ID_RE
#: 式 ID の形（本文中の式 ID を印字番号へ置き換えるための抽出）。
EQUATION_ID_TOKEN_RE = _dp.THEORY_MODULE_EQUATION_ID_TOKEN_RE

# ---------------------------------------------------------------------------
# 事実文（TM8）。語彙表ではなく固定文として個別に置く。
# ---------------------------------------------------------------------------

FACT_NO_DERIVATIONS = "導出の解析結果が無いため、理論モジュールを組めません。"
FACT_NO_EQUATION_STEPS = "この教材では式の導出が再現されていないため、理論モジュールを組めません。"
FACT_CLAIM_CHAINS_ONLY = (
    "導出の解析結果は主張の並びだけで、式の手順を含みません。主張の並びは「論文の順」で見られます。"
)
FACT_NO_EQUATIONS = "式の解析結果が無いため、式は印字番号ではなく「番号なし」で示します。"
FACT_NO_CLAIMS = "主張の解析結果が無いため、理論対象は式の印字番号で示します。"
FACT_NO_COMPONENTS = "コンポーネントの解析結果が無いため、部品との照合は表示できません。"
FACT_NO_GRAPH = "理論操作グラフが無いため、式の詳細ノードとの対応と裏付けは表示できません。"
FACT_INFERRED_STEPS_EXCLUDED = "推定扱いの手順は理論モジュールに含めていません。"
#: 循環（§5.5 の読み替え = 実装記録 §12 の逸脱 1）。末尾に式の表示ラベルを「、」で並べる。
FACT_CYCLE_PREFIX = "導出のつながりに循環があるため、次の式を含む手順はひとまとまりとして扱っています: "
#: 接点が単独で上限を超え、隣と併合できなかった手順（§5.5）。
FACT_INTERFACE_TOO_WIDE = "受け渡す式が多く、隣の手順とまとめられなかった手順を単独のモジュールとして残しています。"
FACT_SINKS = "論文全体をまとめる手順は、モジュールではなく結果の吸い込み口として別に示します。"
FACT_BUILD_FAILED = "理論モジュールの導出に失敗したため表示できません。"

# ---------------------------------------------------------------------------
# 保存用出力（build_theory_module_records）の skip 語彙（§13.4 / TM14）
# ---------------------------------------------------------------------------

#: builder が例外を出した（保存しない）。
RECORDS_SKIP_BUILD_FAILED = "build_failed"
#: 導出の解析結果（derivation_chain artifact）が無い（保存しない = 素材欠落を「全部消えた」と読まない）。
RECORDS_SKIP_NO_DERIVATIONS = "no_derivations"

# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


def clean_text(value: Any) -> str:
    """制御文字を除き、前後の空白を落とす。"""
    return strip_control_sequences(str(value or "")).strip()


def truncate_snippet(value: Any, limit: int = TEXT_SNIPPET_MAX) -> str:
    """本文の丸め。``$...$`` の途中で切らない（論文層と同じ規則）。"""
    text = clean_text(value)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if cut.count("$") % 2 == 1:
        marker = cut.rfind("$")
        cut = cut[:marker] if marker >= 0 else cut
    return cut.rstrip()


def contains_internal_id(value: Any) -> bool:
    """文字列に内部 ID が混ざっているか（TM10）。"""
    return bool(INTERNAL_ID_RE.search(str(value or "")))


def equation_summary(record: Any) -> str:
    """式レコードの要約（``semantics.summary``）→ 本文（plain_text / latex）の順。"""
    rec = record if isinstance(record, dict) else {}
    semantics = rec.get("semantics") if isinstance(rec.get("semantics"), dict) else {}
    reconstruction = rec.get("reconstruction") if isinstance(rec.get("reconstruction"), dict) else {}
    extraction = rec.get("source_extraction") if isinstance(rec.get("source_extraction"), dict) else {}
    for candidate in (
        semantics.get("summary"),
        reconstruction.get("plain_text"),
        extraction.get("plain_text"),
        reconstruction.get("latex"),
        extraction.get("latex"),
    ):
        text = clean_text(candidate)
        if text and not contains_internal_id(text):
            return text
    return ""


def equation_display_label(record: Any) -> str:
    """式の表示ラベル（TM10）。``label`` があれば「式 (N)」、無ければ「番号なし: 要約の先頭」。

    ``equation_id`` は**決して**ラベルに使わない。レコードが無い式は「番号なし」。
    """
    rec = record if isinstance(record, dict) else {}
    label = clean_text(rec.get("label")).strip("()").strip()
    if label and not contains_internal_id(label):
        return f"式 ({label})"
    # 番号なしの式の表示は論文層の正本（LaTeX の先頭 → 定義する記号 → 平文）に委ねる（第 21 周 R2・P-0014:
    # ここに英語要約を先に取る複製があり、学習者の一覧が「番号なし: Defines the …」で埋まった）。
    from core.graph_paper_layer.schema import equation_display_label as _paper_label  # 遅延 import（循環回避）

    paper = _paper_label(rec)
    if paper and paper != "番号なし" and not contains_internal_id(paper):
        return paper
    summary = equation_summary(rec)
    # 要約の候補は式本文（LaTeX）に落ちうる。文字数で切った生の TeX は描けないので出さない。
    from core.latex_display import looks_like_bare_tex
    from core.text_excerpt import excerpt

    if summary and not looks_like_bare_tex(summary):
        cut = excerpt(summary, LABEL_SNIPPET_MAX)
        if cut:
            return f"番号なし: {cut}"
    return "番号なし"


def has_printed_label(record: Any) -> bool:
    rec = record if isinstance(record, dict) else {}
    label = clean_text(rec.get("label")).strip("()").strip()
    # TeX の \label キー（eq:mod_dcf）は印字番号ではない（IK-0858 —「式 (eq:mod_dcf)」としない）。
    return bool(label) and not contains_internal_id(label) and not _dp.is_tex_label_key(label)


# ---------------------------------------------------------------------------
# 表示文字列の内部 ID 置換（第 15 周 te-02/te-05・PL7 / TM10）
# ---------------------------------------------------------------------------

#: 途中で切れた式 ID（``eq_eqcand_inline_blk_3df32664_``）も末尾の区切りごと拾う。
_EQUATION_ID_WITH_TAIL_RE = _dp.THEORY_MODULE_EQUATION_ID_WITH_TAIL_RE
#: その他の内部 ID（途中切れの末尾区切り込み）。
_OTHER_INTERNAL_ID_WITH_TAIL_RE = _dp.THEORY_MODULE_OTHER_INTERNAL_ID_WITH_TAIL_RE
#: 式の左辺として添える記号列の上限（長い式は添えない）。
_LHS_MAX_CHARS = 24
UNIDENTIFIED_ELEMENT_TEXT = _dp.UNIDENTIFIED_ELEMENT_TEXT
UNNUMBERED_EQUATION_TEXT = "番号なしの式"


def equation_lhs_symbol(record: Any) -> str:
    """式の左辺の短い記号列（``=`` の手前）。取れない・長いときは空。"""
    rec = record if isinstance(record, dict) else {}
    latex = clean_text(rec.get("latex") or rec.get("normalized_latex") or rec.get("raw_text") or "")
    if "=" not in latex:
        return ""
    lhs = " ".join(latex.split("=", 1)[0].split()).strip().strip("&").strip()
    if not lhs or len(lhs) > _LHS_MAX_CHARS or contains_internal_id(lhs):
        return ""
    return lhs


def equation_display_name(record: Any) -> str:
    """式の表示名: 印字番号があれば「式 (N)」、無ければ「番号なしの式（左辺 X）」。"""
    rec = record if isinstance(record, dict) else {}
    if has_printed_label(rec):
        return f"式 ({clean_text(rec.get('label')).strip('()').strip()})"
    lhs = equation_lhs_symbol(rec)
    return f"{UNNUMBERED_EQUATION_TEXT}（左辺 {lhs}）" if lhs else UNNUMBERED_EQUATION_TEXT


def mask_internal_ids_readable(text: Any, equation_records: dict | None = None) -> str:
    """表示文字列中の内部 ID を読める語に置き換える（ID を出さない）。

    式 ID → :func:`equation_display_name`（記録が無ければ「番号なしの式」）、
    その他の内部 ID → 「（本文を特定できない要素）」。途中切れの ID も末尾ごと置き換える。
    """
    records = equation_records or {}

    def _eq(match: "re.Match[str]") -> str:
        token = match.group(0)
        record = records.get(token) or records.get(token.rstrip("_.-"))
        return equation_display_name(record) if record else UNNUMBERED_EQUATION_TEXT

    masked = _EQUATION_ID_WITH_TAIL_RE.sub(_eq, str(text or ""))
    return _OTHER_INTERNAL_ID_WITH_TAIL_RE.sub(UNIDENTIFIED_ELEMENT_TEXT, masked).strip()


# ---------------------------------------------------------------------------
# モジュールの「受け取る記号 → 定める記号」（第 22 周・IK-0608）
#
# 外枠の境界をまたぐ式（inputs / outputs）だけでは、孤立したモジュールが何を受け取り何を出す
# 計算かが読めない。成員の式の ``defined_symbols`` / ``used_symbols``（equation_semantics の記録）
# から決定論で導く。表示だけ — 指紋・stable_key・identity_eligible・module_key の材料は変えない（TM12）。
# 記号は「名前だけ」（dict の repr を作らない — IK-0627）。
# ---------------------------------------------------------------------------

#: 受け取る記号の表示上限。
MODULE_INPUT_SYMBOLS_MAX = 8
#: 定める記号の表示上限。
MODULE_OUTPUT_SYMBOLS_MAX = 4
#: 上限で切ったことを示す末尾の印（件数は書かない）。
SYMBOL_LIST_TRUNCATED_MARK = "…"
#: 1 記号の表示上限（引数並びまで抱えた長い「記号」は一覧に出さない — 式本文は member_equations で読む）。
SYMBOL_DISPLAY_MAX_CHARS = 40

#: 照合キーで外す書体の命令（囲む形）。アクセント（``\\hat`` 等）は記号の区別に関わるので外さない。
_SYMBOL_NORM_RE = re.compile(
    r"\\(?:mathrm|mathcal|mathbf|mathit|rm|text|textrm|textbf|textit|textsf|texttt|textnormal|mathsf|mathtt|"
    r"mathbb|mathfrak|mathscr|boldsymbol|bm|pmb|operatorname)\s*\{([^{}]*)\}"
)
_SYMBOL_NORM_BARE_RE = re.compile(
    r"\\(?:mathrm|mathcal|mathbf|mathit|textrm|textbf|textit|mathsf|mathtt|mathbb|mathfrak|mathscr|"
    r"boldsymbol|bm|pmb)(?![A-Za-z])\s*(?=[A-Za-z0-9\\])"
)
#: TeX の間隔命令（見た目の間隔にしか効かない — IK-1022）。``F_{\\!EOS}`` と ``F_EOS`` を同じ記号にする。
#: 非英字の命令（``\\!`` ``\\,`` ``\\;`` ``\\:`` ``\\>`` ``\\ ``）と、語の命令（``\\quad`` ``\\qquad``
#: ``\\enspace`` ``\\thinspace`` ``\\medspace`` ``\\thickspace`` ``\\negthinspace``）。
TEX_SPACING_COMMAND_RE = re.compile(
    r"\\(?:[!,;:> ]|(?:qquad|quad|enspace|thinspace|medspace|thickspace|negthinspace|negmedspace|negthickspace)(?![A-Za-z]))"
)


def strip_tex_spacing(text: Any) -> str:
    """TeX の間隔命令を落とす（記号の照合・表示の正本 — IK-1022）。``symbol_lookup.symbol_key`` も使う。"""
    return TEX_SPACING_COMMAND_RE.sub("", str(text or ""))


_COMMAND_RE = re.compile(r"\\([A-Za-z]+)")
_BARE_COMMAND_RE = re.compile(r"\\([A-Za-z]+)\s*(?:_.*)?")
_PROSE_RE = re.compile(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}")
#: dict の repr（``{'symbol': 'z'}``）は記号名ではない（IK-0627）。
_DICT_REPR_RE = re.compile(r"^\{\s*['\"]")
#: 関係式（``q < q_c`` / ``k \\in \\{…\\}``）は記号ではない。
_RELATION_RE = re.compile(r"[<>=]|\\(?:in|leq?|geq?|neq|approx|sim|simeq|equiv|propto|ll|gg)(?![A-Za-z])")


def symbol_match_key(name: Any) -> str:
    """記号名の照合キー。``core.simulation_bridge.codegen.normalize_symbol`` と同じ規則
    （逐語の一致はテストで固定。theory_modules は simulation_bridge を import しない層なので
    ここに置き、正本を 1 つにするときは codegen 側がこちらへ委譲する）。"""
    text = strip_tex_spacing(str(name or "").replace("$", ""))
    for _ in range(3):
        text = _SYMBOL_NORM_RE.sub(r"\1", text)
    # 書体の切り替え（``{\\cal L}``）は命令名ごと外す（「call」にしない — IK-0835）。
    text = FONT_SWITCH_RE.sub("", text)
    # 引数を波括弧で囲まない書体の命令（``\\mathcal L`` / ``\\boldsymbol\\theta``）は命令だけ外す。
    text = _SYMBOL_NORM_BARE_RE.sub("", text)
    # 添字の印は書き方によらず同じ記号（``L_\\star`` と ``L_*``）。
    text = re.sub(r"\\(?:star|ast)(?![A-Za-z])", "*", text)
    text = re.sub(r"\\[A-Za-z]+", lambda m: m.group(0)[1:], text)
    return re.sub(r"[{}\\\s]", "", text).lower()


def _latex_token_sets() -> tuple[frozenset[str], frozenset[str]]:
    """(記号でない LaTeX 命令名, ギリシャ文字名)。正本は A層 equation_semantics（関数内 import・
    読めない環境では空集合に縮退 = 除外が弱まるだけで落とさない）。"""
    try:
        from episteme_graph.agents.equation_semantics import schema as es_schema
    except Exception:  # noqa: BLE001
        return frozenset(), frozenset()
    return (
        frozenset(getattr(es_schema, "_LATEX_NON_SYMBOL_TOKENS", ()) or ()),
        frozenset(getattr(es_schema, "_LATEX_GREEK_NAMES", ()) or ()),
    )


def clean_symbol_name(raw: Any) -> str:
    """表示してよい記号名（文字列）を返す。表示に向かないものは ""。

    除くもの: 文字列でない値 / 内部 ID を含む（``sym_N`` を含む表示投影の語彙）/ dict の repr / 数字で始まる（``180\\degree/\\pi`` / ``4\\pi``）/
    関係式（``q < q_c``）/ 数値だけ（``0.75`` / ``-1`` / ``1/3``）/
    記号でない LaTeX 命令だけ（``\\ln`` / ``\\sum_i`` / ``\\nabla_\\mu``）/ 英単語の並び（散文）/
    ``SYMBOL_DISPLAY_MAX_CHARS`` を超える長さ。
    """
    if not isinstance(raw, str):
        return ""
    name = strip_tex_spacing(strip_control_sequences(raw)).strip().strip("$").strip()
    if not name or len(name) > SYMBOL_DISPLAY_MAX_CHARS:
        return ""
    if contains_internal_id(name) or _dp.contains_internal_id(name) or _DICT_REPR_RE.match(name):
        return ""
    if name[0].isdigit() or _RELATION_RE.search(name):
        return ""
    non_symbol, greek = _latex_token_sets()
    bare = _BARE_COMMAND_RE.fullmatch(name)
    if bare and bare.group(1) in non_symbol:
        return ""
    has_greek = any(cmd in greek for cmd in _COMMAND_RE.findall(name))
    letters = re.sub(r"\\[A-Za-z]+", " ", name)
    if not has_greek and not re.search(r"[A-Za-z]", letters):
        return ""
    if _PROSE_RE.search(re.sub(r"[{}]", " ", letters)):
        return ""
    return name


def equation_used_symbols(record: Any) -> list[str]:
    """式が使う記号名（``semantics.used_symbols`` → 無ければ式レコード直下）。名前だけ・重複なし。"""
    rec = record if isinstance(record, dict) else {}
    semantics = rec.get("semantics") if isinstance(rec.get("semantics"), dict) else {}
    raws: list = []
    for source in (semantics.get("used_symbols"), rec.get("used_symbols")):
        if isinstance(source, list):
            raws.extend(source)
    out: list[str] = []
    for raw in raws:
        name = raw.get("symbol") if isinstance(raw, dict) else raw
        name = clean_symbol_name(name)
        if name and name not in out:
            out.append(name)
    return out


def cap_symbol_list(names: list[str], limit: int) -> list[str]:
    """上限で切る。切ったときだけ末尾に ``SYMBOL_LIST_TRUNCATED_MARK`` を足す（件数は書かない）。"""
    if len(names) <= limit:
        return list(names)
    return list(names[:limit]) + [SYMBOL_LIST_TRUNCATED_MARK]


# ---------------------------------------------------------------------------
# 構成図のアイコンの族（AD1 / AD7）
#
# 族のキーは A層 ``component_graph.schema.classify_operation`` の edge_type をそのまま使い、
# ラベルは ``core.element_vocab.OPERATION_LABELS`` から代表の動詞キーで引く（新しい訳語表を
# 作らない）。設計: ``docs/features/theory_architecture_diagram_design.md`` §3。
# ---------------------------------------------------------------------------

#: 順序つきの ``(family, 代表の動詞キー)``。凡例と絵柄表の並びの正本。
ICON_FAMILIES: tuple[tuple[str, str], ...] = (
    ("defines", "define"),
    ("constructs", "construct"),
    ("normalizes", "normalize"),
    ("linearizes", "linearize"),
    ("approximates", "approximate"),
    ("substitutes", "substitute"),
    ("solves", "solve"),
    ("eliminates", "eliminate"),
    ("derives", "derive"),
    ("constrains", "constrain"),
    ("diagnoses", "diagnose"),
    ("compares", "compare"),
)
ICON_FAMILY_OTHER = "other"
ICON_FAMILY_OTHER_LABEL = "その他の操作"

_ICON_FAMILY_KEYS = {family for family, _verb in ICON_FAMILIES}


def icon_family_for_edge_type(edge_type: Any) -> str:
    """edge_type → 族。表に無いもの（``requires_review`` / ``transforms`` / 空 / 未知）は ``other``。"""
    key = str(edge_type or "").strip()
    return key if key in _ICON_FAMILY_KEYS else ICON_FAMILY_OTHER


def icon_family_label(family: Any) -> str:
    """族の日本語ラベル（``element_vocab.operation_label`` から。``other`` だけ定数）。"""
    from core.element_vocab import operation_label

    key = str(family or "").strip()
    for fam, verb in ICON_FAMILIES:
        if fam == key:
            return operation_label(verb)
    return ICON_FAMILY_OTHER_LABEL


#: 工程の系統（設計書 §13 IC3）。``(group, 系統名, 属する族)`` の順序つき表。系統は族を 4 つにまとめた
#: 色・外形の区別で、``other`` はどの系統にも入れない。系統名の正本はここ（JS に書かない）。
ICON_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("place", "置く", ("defines", "constructs")),
    ("transform", "変える", ("normalizes", "linearizes", "approximates", "substitutes")),
    ("reduce", "絞る", ("solves", "eliminates", "derives")),
    ("check", "確かめる", ("constrains", "diagnoses", "compares")),
)


def icon_group_for_family(family: Any) -> str | None:
    """族 → 系統のキー。``other`` と表に無い族は ``None``（どの系統にも入れない）。"""
    key = str(family or "").strip()
    for group, _label, families in ICON_GROUPS:
        if key in families:
            return group
    return None


def icon_group_catalog() -> list[dict]:
    """``[{group, label, families}]``（表の順）。件数は載せない。"""
    return [
        {"group": group, "label": label, "families": list(families)}
        for group, label, families in ICON_GROUPS
    ]


def primary_family_of(families: Any) -> str:
    """成員の手順の族の列から、最も多い族（同数は列の中で早く現れた方）。空なら ``other``。"""
    counts: dict[str, int] = {}
    order: list[str] = []
    for fam in families or []:
        key = str(fam or "").strip() or ICON_FAMILY_OTHER
        if key not in counts:
            counts[key] = 0
            order.append(key)
        counts[key] += 1
    named = [key for key in order if key != ICON_FAMILY_OTHER]
    if not named:
        return ICON_FAMILY_OTHER
    order = named  # other は数えない（other しか無いときだけ other）
    best = order[0]
    for key in order[1:]:
        if counts[key] > counts[best]:
            best = key
    return best


#: 区画（段階）の名前の下に出す 1 文（構成図）。分野の語は入れない。キー集合は A層
#: ``THEORY_STAGES`` と一致させる（テストで固定）。日本語の段階名は ``element_vocab`` が正本。
STAGE_HINTS: tuple[tuple[str, str], ...] = (
    ("theory_basis", "出発点になる定義と仮定"),
    ("observation_model", "観測をどう式にするか"),
    ("observable_construction", "観測できる量を組み立てる"),
    ("equation_system", "式どうしを組み合わせる"),
    ("elimination", "不要な量を消す"),
    ("consistency_relation", "満たすべき関係を導く"),
    ("diagnostic_application", "関係を使って確かめる・比べる"),
)

#: 結果の吸い込み口の札の見出し（構成図）。
SINK_HEADING = "論文全体の結果をまとめる"


def icon_family_catalog() -> list[dict]:
    """``[{family, label, method_card}]``（表の順 + 末尾に other）。件数は載せない。

    ``method_card`` は手法のカードへの参照（``core/method_cards/resolve.py`` が唯一の解決器・
    ``other`` は ``None``）。説明文は載せない（MC3）。循環を避けて関数の中で import する。
    """
    from core.method_cards.resolve import card_ref_for_family

    rows = [
        {"family": fam, "label": icon_family_label(fam), "method_card": card_ref_for_family(fam)}
        for fam, _verb in ICON_FAMILIES
    ]
    rows.append({"family": ICON_FAMILY_OTHER, "label": ICON_FAMILY_OTHER_LABEL, "method_card": None})
    return rows
