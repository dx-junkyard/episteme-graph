"""比べた量（記号・記載値・出力・相対差）の運搬と、量と主張の本文の対応の検査（SB層・IK-1164 ②③）。

決定論・非LLM・DB 非接触（主張の本文は呼び出し側が渡す）。

- :func:`compared_quantities` — run の比較が持つ「何を何と比べたか」を台帳候補の ``compared`` にする（③）。
- :func:`precision_text` / :func:`learner_compared_summary` — 確定スコープの ``precision`` 軸と、
  学生向けの一行に入れる「何を何と比べた記録か」の句（③）。
- :func:`learner_simulation_record_line` — 学生向けの一行の検証シミュレーション由来の文（どんな実行で・何の値を
  何の値と比べたか・SB1 の固定文 — IK-1187）。
- :func:`absent_symbols` / :func:`quantity_absent_fact` — 比べた記号が観測系の主張の本文・正規化文・
  概念名のどれにも現れないときの事実文（②）。共有も確定も止めない（判断は教員）。

記号の平易な別名の表は :data:`QUANTITY_ALIASES` の 1 か所だけに置く（小さく保つ）。
"""

from __future__ import annotations

import math
import re
from typing import Any, Iterable, Mapping, Sequence

from . import schema

__all__ = [
    "AXIS_AGREEMENT",
    "AXIS_REFERENCE",
    "QUANTITY_ALIASES",
    "absent_symbols",
    "compared_quantities",
    "compared_symbols",
    "format_percent",
    "format_value",
    "learner_compared_summary",
    "learner_compared_values",
    "learner_simulation_record_line",
    "normalize_symbol",
    "precision_text",
    "quantity_absent_fact",
    "quantity_key",
    "result_claim_note",
    "same_quantity",
    "symbol_in_claim",
]

#: ``compared[].axis`` — 論文の記載値と比べた（reference）/ 模擬観測を理論の出力と比べた（agreement）。
AXIS_REFERENCE = "reference"
AXIS_AGREEMENT = "agreement"

#: 記号の平易な別名（正規化した記号 → 主張の本文に現れうる語）。小さく保つ（IK-1164 ②）。
#: キーは :func:`normalize_symbol` を通した形（小文字・``_{}\\^`` と空白を除く）。
QUANTITY_ALIASES: dict[str, tuple[str, ...]] = {
    "mmax": ("maximum mass", "max mass", "最大質量"),
    "m": ("mass", "質量"),
    "r1.4": ("radius", "半径"),
    "r": ("radius", "半径"),
    "lambda": ("tidal deformability", "潮汐変形"),
    "λ": ("tidal deformability", "潮汐変形"),
    "lambda1.4": ("tidal deformability", "潮汐変形"),
    "λ1.4": ("tidal deformability", "潮汐変形"),
    "b0": ("magnetic field", "field strength", "磁場"),
    "b": ("magnetic field", "磁場"),
}

_TEX_COMMANDS = re.compile(r"\\(?:mathrm|rm|text|mathit|operatorname|textrm)\b")
_SYMBOL_STRIP = re.compile(r"[\\{}_^$\s]")
#: 共有の応答・候補の事実文で名指しする記号の上限（長い列挙で文を崩さない）。
_SYMBOLS_IN_FACT_MAX = 4
#: 学生向けの一行で「何を何と比べたか」を言う量の上限。
_LEARNER_ITEMS_MAX = 3

FACT_QUANTITY_ABSENT = "比べた量（{symbols}）はこの主張の本文に現れません。"
FACT_QUANTITY_ABSENT_NAMED = "比べた量（{symbols}）は主張「{label}」の本文に現れません。"


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    return None


def _point(entry: Any) -> float | None:
    """観測の表の 1 項目（``{mean, std}`` か数値）・理論の出力（数値か数値の一覧）を 1 値に畳む。"""
    from .comparator import scalar

    if isinstance(entry, Mapping):
        return scalar(entry.get("mean"))
    return scalar(entry)


def compared_quantities(run: Mapping[str, Any]) -> list[dict]:
    """run の比較が持つ「何を何と比べたか」（台帳候補の ``compared``・決定論）。

    記載値と比べた記号（``by_symbol[sym].reference_difference`` がある）ごとに
    ``{"symbol", "reference_value", "obtained_value", "relative_diff", "unit", "axis": "reference",
    "obtained_kind"}``。配線ありで模擬観測と理論の出力の相対差が測れた記号は
    ``axis: "agreement"``（``reference_value`` は理論の出力・``obtained_value`` は模擬観測の平均・``unit`` は空）。
    配線なしの一致の相対差は測っていないので載せない（旧 run の 0.0 を「比べた」と読ませない）。
    何も比べていなければ空リスト。
    """
    result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
    inputs = run.get("inputs") if isinstance(run.get("inputs"), Mapping) else {}
    comparison = result.get("comparison") if isinstance(result.get("comparison"), Mapping) else {}
    metrics = comparison.get("metrics") if isinstance(comparison.get("metrics"), Mapping) else {}
    by_symbol = metrics.get("by_symbol") if isinstance(metrics.get("by_symbol"), Mapping) else {}
    reference = inputs.get("reference") if isinstance(inputs.get("reference"), Mapping) else {}
    theory = result.get("theory_outputs") if isinstance(result.get("theory_outputs"), Mapping) else {}
    observed = result.get("observed") if isinstance(result.get("observed"), Mapping) else {}
    wired = bool(str(run.get("wiring_id") or "").strip())
    obtained_kind = "observed" if wired else "theory"

    out: list[dict] = []
    for symbol in sorted(by_symbol, key=str):
        entry = by_symbol[symbol]
        if not isinstance(entry, Mapping):
            continue
        name = str(symbol)
        ref_diff = _finite(entry.get(schema.METRIC_REFERENCE_DIFFERENCE))
        if ref_diff is not None:
            ref_entry = reference.get(symbol)
            ref_value = _point(ref_entry.get("value")) if isinstance(ref_entry, Mapping) else _point(ref_entry)
            obtained = _point(observed.get(symbol)) if wired else None
            if obtained is None:
                obtained = _point(theory.get(symbol))
            out.append({
                "symbol": name,
                "reference_value": ref_value,
                "obtained_value": obtained,
                "relative_diff": ref_diff,
                "unit": str(ref_entry.get("unit") or "").strip() if isinstance(ref_entry, Mapping) else "",
                "axis": AXIS_REFERENCE,
                "obtained_kind": obtained_kind,
            })
        rel = _finite(entry.get(schema.METRIC_RELATIVE_DIFFERENCE))
        if wired and rel is not None:
            out.append({
                "symbol": name,
                "reference_value": _point(theory.get(symbol)),
                "obtained_value": _point(observed.get(symbol)),
                "relative_diff": rel,
                "unit": "",
                "axis": AXIS_AGREEMENT,
                "obtained_kind": "observed",
            })
    return out


def compared_symbols(compared: Iterable[Mapping[str, Any]] | None) -> list[str]:
    """比べた記号（重複なし・出現順）。"""
    names: list[str] = []
    for item in compared or []:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("symbol") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def format_value(value: Any) -> str:
    numeric = _finite(value)
    return "?" if numeric is None else f"{numeric:.6g}"


def format_percent(ratio: Any) -> str:
    """相対差（比）を百分率の短い表記にする（0.0045 → 「0.45%」）。"""
    numeric = _finite(ratio)
    if numeric is None:
        return "?"
    pct = abs(numeric) * 100.0
    if pct >= 10:
        text = f"{pct:.0f}"
    elif pct >= 1:
        text = f"{pct:.1f}"
    else:
        text = f"{pct:.2g}"
    return f"{text}%"


def _with_unit(value: Any, unit: str) -> str:
    text = format_value(value)
    return f"{text} {unit}" if unit else text


def _obtained_word(item: Mapping[str, Any]) -> str:
    return "模擬観測" if str(item.get("obtained_kind") or "") == "observed" else "出力"


def precision_text(compared: Iterable[Mapping[str, Any]] | None) -> str:
    """確定スコープの ``precision`` 軸（量ごとに 1 句・「・」でつなぐ）。比べた量が無ければ空文字。

    例: 「M_max: 出力 2.07138 と記載値 2.07（相対差 0.45%）」。
    """
    clauses: list[str] = []
    for item in compared or []:
        if not isinstance(item, Mapping):
            continue
        symbol = str(item.get("symbol") or "").strip()
        if not symbol:
            continue
        unit = str(item.get("unit") or "").strip()
        pct = format_percent(item.get("relative_diff"))
        if str(item.get("axis") or "") == AXIS_AGREEMENT:
            clauses.append(
                f"{symbol}: 模擬観測 {format_value(item.get('obtained_value'))} と理論の出力 "
                f"{format_value(item.get('reference_value'))}（相対差 {pct}）"
            )
        else:
            clauses.append(
                f"{symbol}: {_obtained_word(item)} {_with_unit(item.get('obtained_value'), unit)} と記載値 "
                f"{_with_unit(item.get('reference_value'), unit)}（相対差 {pct}）"
            )
    return "・".join(clauses)


def learner_compared_summary(compared: Iterable[Mapping[str, Any]] | None) -> str:
    """学生向けの一行に入れる「何を何と比べた記録か」（例: 「M_max の出力を記載値と比べ、相対差 0.45%」）。

    内部 ID・記帳者は含めない（KT7）。量が多いときは先頭 3 件と「ほか N 件」。比べた量が無ければ空文字。
    """
    items = [i for i in (compared or []) if isinstance(i, Mapping) and str(i.get("symbol") or "").strip()]
    phrases: list[str] = []
    for item in items[:_LEARNER_ITEMS_MAX]:
        # IK-1186: 学生に見せる記号は TeX を外した形（M_\mathrm{max} → M_max）
        symbol = learner_display_text(item.get("symbol"))
        pct = format_percent(item.get("relative_diff"))
        if str(item.get("axis") or "") == AXIS_AGREEMENT:
            phrases.append(f"{symbol} の模擬観測を理論の出力と比べ、相対差 {pct}")
        else:
            phrases.append(f"{symbol} の{_obtained_word(item)}を記載値と比べ、相対差 {pct}")
    if not phrases:
        return ""
    rest = len(items) - len(phrases)
    text = "。".join(phrases)
    return text + (f"（ほか {rest} 件）" if rest > 0 else "")


def learner_compared_values(compared: Iterable[Mapping[str, Any]] | None) -> str:
    """学生向けの一行に入れる「何の値を何の値と比べたか」（IK-1187）。

    例: 「M_max の出力 2.07138 M☉ を論文の記載値 2.062 M☉ と比べ、相対差 0.45%」。値の有効数字・単位は
    :func:`precision_text`（学生の API に既に出ている ``precision`` 軸）と同じ規則（数を足さない — KT7）。
    量が多いときは先頭 3 件と「ほか N 件」。比べた量が無ければ空文字。
    """
    items = [i for i in (compared or []) if isinstance(i, Mapping) and str(i.get("symbol") or "").strip()]
    phrases: list[str] = []
    for item in items[:_LEARNER_ITEMS_MAX]:
        symbol = learner_display_text(item.get("symbol"))
        unit = str(item.get("unit") or "").strip()
        pct = format_percent(item.get("relative_diff"))
        if str(item.get("axis") or "") == AXIS_AGREEMENT:
            phrases.append(
                f"{symbol} の模擬観測 {format_value(item.get('obtained_value'))} を理論の出力 "
                f"{format_value(item.get('reference_value'))} と比べ、相対差 {pct}"
            )
        else:
            phrases.append(
                f"{symbol} の{_obtained_word(item)} {_with_unit(item.get('obtained_value'), unit)} を論文の記載値 "
                f"{_with_unit(item.get('reference_value'), unit)} と比べ、相対差 {pct}"
            )
    if not phrases:
        return ""
    rest = len(items) - len(phrases)
    text = "。".join(phrases)
    return text + (f"（ほか {rest} 件）" if rest > 0 else "")


#: IK-1187: 学生向けの一行の検証シミュレーション由来の文（語は「検証シミュレーションの記録」。直接検証の文とは分ける）。
LEARNER_SIMULATION_RECORD_LINE = "この内容には検証シミュレーションの記録があります（{run}、{values}{tail}）。{not_verification}"
LEARNER_SIMULATION_RUN_NO_WIRING = "配線なし（模擬観測は理論の出力そのもの）の実行 1 回で"
LEARNER_SIMULATION_RUN_WIRED = "配線『{system}』の実行 1 回で"


def learner_simulation_record_line(compared: Iterable[Mapping[str, Any]] | None, *, system: Any, condition: Any) -> str:
    """確定スコープ 1 件（= 候補 1 件 = 実行 1 回からの確定）の学生向けの一行（IK-1187）。

    どんな実行か（配線なし／配線の名前）・何の値を何の値と比べたか・記録された条件を言い、末尾に検証シミュレーションの
    画面と同じ固定の事実文（SB1: :data:`schema.FACT_NOT_VERIFICATION`）を置く。比べた量が無ければ空文字。
    """
    values = learner_compared_values(compared)
    if not values:
        return ""
    system_text = learner_display_text(system).strip()
    run = (
        LEARNER_SIMULATION_RUN_WIRED.format(system=system_text)
        if system_text and system_text != schema.NO_WIRING_SYSTEM_LABEL
        else LEARNER_SIMULATION_RUN_NO_WIRING
    )
    condition_text = str(condition or "").strip()
    tail = f"。記録された条件: {condition_text}" if condition_text else ""
    return LEARNER_SIMULATION_RECORD_LINE.format(
        run=run, values=values, tail=tail, not_verification=schema.FACT_NOT_VERIFICATION,
    )


def normalize_symbol(text: Any) -> str:
    """記号・本文の照合用の形（TeX の書体命令と ``_{}\\^$``・空白を除いて小文字）。"""
    raw = _TEX_COMMANDS.sub("", str(text or ""))
    return _SYMBOL_STRIP.sub("", raw).lower()


_GREEK_NAMES: tuple[tuple[str, str], ...] = tuple(sorted({
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "varepsilon": "ε", "epsilon": "ε", "rho": "ρ",
    "sigma": "σ", "tau": "τ", "lambda": "λ", "mu": "μ", "nu": "ν", "omega": "ω", "chi": "χ", "phi": "φ",
    "theta": "θ",
}.items(), key=lambda kv: -len(kv[0])))


def quantity_key(symbol: Any) -> str:
    """記号どうしの同一判定の鍵（:func:`normalize_symbol` + 先頭の綴りのギリシャ文字名を文字に寄せる）。

    ``M_max`` / ``M_{\\rm max}`` / ``Mmax`` → ``mmax``、``Lambda_1.4`` / ``\\Lambda_{1.4}`` / ``Λ_1.4`` → ``λ1.4``。
    """
    key = normalize_symbol(symbol)
    for name, letter in _GREEK_NAMES:
        if key.startswith(name):
            return letter + key[len(name):]
    return key


# ---------------------------------------------------------------------------
# IK-1186: 学習者に見せる文の軽い TeX 整形（表示用。照合の鍵 quantity_key と同じ規則に寄せる）
# ---------------------------------------------------------------------------

#: 書体命令（``\mathrm{max}`` → ``max``・``{\rm max}`` → ``max``）。意味を持つ命令（``\frac`` 等）は触らない。
_DISPLAY_FONT_WITH_ARG = re.compile(r"\\(?:mathrm|text|mathit|operatorname|textrm|mathbf|textit|textbf)\s*\{([^{}]*)\}")
_DISPLAY_FONT_SWITCH = re.compile(r"\\(?:rm|it|bf)\b\s*")
#: 空白の命令（``\,`` ``\;`` ``\!`` ``\ `` ``~``）。
_DISPLAY_SPACING = re.compile(r"\\[,;:! ]")
#: 添字・上付きの波括弧で、中身が記号・数字・点だけのもの（``_{1.4}`` → ``_1.4``）。``^{+0.07}`` は残す。
_DISPLAY_SCRIPT_BRACES = re.compile(r"([_^])\{\s*([A-Za-z0-9.\u0370-\u03ff]+)\s*\}")
_DISPLAY_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "odot": "☉",
}
_DISPLAY_GREEK_RE = re.compile(r"\\(" + "|".join(sorted(_DISPLAY_GREEK, key=len, reverse=True)) + r")(?![A-Za-z])")


def learner_display_text(text: Any) -> str:
    r"""学習者に見せる記号・文の軽い整形（IK-1186）。``$``・書体命令・空白命令を外し、ギリシャ文字名を文字にする。

    ``$M_\mathrm{max}$`` → ``M_max``、``$R_{1.4}$`` → ``R_1.4``、``\Lambda_{1.4}`` → ``Λ_1.4``、
    ``$N=15$`` → ``N=15``。照合の鍵（:func:`quantity_key`）と同じく書体を区別しない。本文の TeX 全体は除かない
    （``\frac``・``^{+0.07}`` などの意味を持つ書き方は残す — 論文の原文の意味を変えない）。
    """
    out = str(text or "")
    if not out:
        return ""
    if "\\" not in out and "$" not in out and "{" not in out:
        return out
    out = _DISPLAY_FONT_WITH_ARG.sub(lambda m: m.group(1).strip(), out)
    out = _DISPLAY_FONT_SWITCH.sub("", out)
    out = _DISPLAY_SPACING.sub(" ", out)
    out = _DISPLAY_GREEK_RE.sub(lambda m: _DISPLAY_GREEK[m.group(1)], out)
    out = out.replace("$", "")
    # 書体を外して残った「{max}」（``{\rm max}`` の形）と添字の波括弧
    prev = None
    while prev != out:
        prev = out
        out = _DISPLAY_SCRIPT_BRACES.sub(r"\1\2", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def same_quantity(symbol: Any, quantities: Iterable[Any] | None) -> bool:
    """run / プログラムの出力の記号が、結果の文から取り出した記号の列のどれかと同じ量か（IK-1164 ①）。

    部分一致ではなく鍵の一致で判定する（``M`` を ``M_max`` に当てない）。
    """
    key = quantity_key(symbol)
    if not key:
        return False
    return any(quantity_key(q) == key for q in quantities or [])


def result_claim_note(symbols: Sequence[str]) -> str:
    """D段（結果の文）の項目に添える短い言い表し（例: 「この論文の結果の文（M_max）」）。"""
    names = [str(s).strip() for s in symbols or [] if str(s or "").strip()]
    return f"この論文の結果の文（{_symbols_text(names)}）" if names else "この論文の結果の文"


def _concept_names(concepts: Any) -> list[str]:
    names: list[str] = []
    for item in concepts if isinstance(concepts, (list, tuple)) else []:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, Mapping):
            for key in ("name", "label", "concept", "term"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    names.append(value)
                    break
    return names


def _claim_haystacks(claim: Mapping[str, Any]) -> list[str]:
    texts = [str(claim.get("text") or ""), str(claim.get("normalized_text") or "")]
    texts.extend(_concept_names(claim.get("concepts")))
    return [t for t in texts if t.strip()]


def symbol_in_claim(symbol: str, claim: Mapping[str, Any]) -> bool:
    """比べた記号が主張の本文・正規化文・概念名のどれかに現れるか（大文字小文字を区別しない）。

    記号そのまま（前後が英数字でない位置）、TeX の書き方の揺れを除いた形（2 文字以上の記号）、
    :data:`QUANTITY_ALIASES` の平易な別名のどれかで照合する。1 文字の記号は英文の冠詞などと
    取り違えないよう、そのままの綴り（大文字小文字を区別）でだけ照合する。
    """
    name = str(symbol or "").strip()
    if not name:
        return True
    haystacks = _claim_haystacks(claim)
    if not haystacks:
        return False
    norm = normalize_symbol(name)
    single = len(norm) <= 1
    flags = 0 if single else re.IGNORECASE
    exact = re.compile(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", flags)
    aliases = [a.lower() for a in QUANTITY_ALIASES.get(norm, ())]
    for hay in haystacks:
        if exact.search(hay):
            return True
        lowered = hay.lower()
        if not single and norm and norm in normalize_symbol(hay):
            return True
        if any(alias in lowered for alias in aliases):
            return True
    return False


def absent_symbols(compared: Iterable[Mapping[str, Any]] | None, claim: Mapping[str, Any] | None) -> list[str]:
    """比べた記号のうち、主張に 1 つも現れないときだけその記号の一覧を返す（1 つでも現れれば空）。

    主張の本文が引けない（``claim`` が空）ときは判定しない（空 = 事実文を出さない・fail-soft）。
    """
    symbols = compared_symbols(compared)
    if not symbols or not claim or not _claim_haystacks(claim):
        return []
    if any(symbol_in_claim(s, claim) for s in symbols):
        return []
    return symbols


def _symbols_text(symbols: Sequence[str]) -> str:
    shown = list(symbols)[:_SYMBOLS_IN_FACT_MAX]
    rest = len(symbols) - len(shown)
    return "、".join(shown) + (f" ほか {rest} 件" if rest > 0 else "")


def quantity_absent_fact(symbols: Sequence[str], *, label: str = "") -> str:
    """②の事実文。``label`` を渡すと主張の本文の先頭を名指しする（共有の応答で複数の主張を見分ける）。"""
    if not symbols:
        return ""
    text = _symbols_text(symbols)
    short = str(label or "").strip()
    if short:
        if len(short) > 40:
            short = short[:39] + "…"
        return FACT_QUANTITY_ABSENT_NAMED.format(symbols=text, label=short)
    return FACT_QUANTITY_ABSENT.format(symbols=text)
