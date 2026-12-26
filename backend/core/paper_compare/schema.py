"""2 本の論文の部品を並べて比べる — 語彙・事実文・上限（paper_pair_compare_design.md §3〜§5）。

FastAPI・LLM・sqlalchemy を import しない（純データ）。数値（一致度・件数）を DTO に出さない（PC4）。
事実文はこのファイルが正本で、画面（admin-paper-compare.js）は素通しする。
"""

from __future__ import annotations

#: 3 つの軸（画面の区画の順）。
AXIS_EQUATIONS = "equations"
AXIS_SYMBOLS = "symbols"
AXIS_PROCEDURES = "procedures"
AXES: tuple[str, ...] = (AXIS_EQUATIONS, AXIS_SYMBOLS, AXIS_PROCEDURES)

#: 記号の関係（同じ記号のときの 3 段 — 断定しない = PC5）。
SYMBOL_SAME_DEFINITION_FORM = "same_definition_form"
SYMBOL_SAME_DEFINITION_INPUTS = "same_definition_inputs"
SYMBOL_DEFINITIONS_WORDED_DIFFERENTLY = "definitions_worded_differently"
SYMBOL_DEFINITIONS_DIFFER = "definitions_may_differ"
SYMBOL_UNCOMPARABLE = "definition_not_comparable"
SYMBOL_RELATIONS: tuple[str, ...] = (
    SYMBOL_SAME_DEFINITION_FORM,
    SYMBOL_SAME_DEFINITION_INPUTS,
    SYMBOL_DEFINITIONS_WORDED_DIFFERENTLY,
    SYMBOL_DEFINITIONS_DIFFER,
    SYMBOL_UNCOMPARABLE,
)
SYMBOL_RELATION_LABELS: dict[str, str] = {
    SYMBOL_SAME_DEFINITION_FORM: "同じ記号・定める式も同じ形",
    SYMBOL_SAME_DEFINITION_INPUTS: "同じ記号・同じ記号から定めている（式の書き方は違います）",
    SYMBOL_DEFINITIONS_WORDED_DIFFERENTLY: "両方にある（定義の書き方は異なります）",
    SYMBOL_DEFINITIONS_DIFFER: "同じ記号・別の意味の可能性（定義の文の主な語が食い違います）",
    SYMBOL_UNCOMPARABLE: "同じ記号（片方に定義の文が無く、意味は比べられません）",
}

#: 手続きの共有の根拠の種類（工程の型だけの一致は数えない = PC6）。
BASIS_EQUATION = "equation"
BASIS_SYMBOL = "symbol"

#: 片側だけの一覧の上限（全件は返さない。切ったことは事実文で言う — 件数は出さない）。
ONE_SIDE_MAX_ITEMS = 40
#: 両方にある式の上限。
BOTH_EQUATIONS_MAX_ITEMS = 60
#: 1 つの式に添える相手の式の上限。
PARTNERS_PER_ITEM_MAX = 3
#: 記号の対応表の上限（行）。
SYMBOL_MAP_MAX_ROWS = 12
#: 定義の文の長さの上限。
DEFINITION_MAX_CHARS = 160
#: 共有の手続きの上限。
BOTH_PROCEDURES_MAX_ITEMS = 30
#: 手続きの根拠に挙げる記号・式の上限。
BASIS_ITEMS_MAX = 4
#: 両方にある記号の上限（汎用の記号を除く）。
BOTH_SYMBOLS_MAX_ITEMS = 80
#: 汎用の記号（畳む側）の上限。
GENERIC_SYMBOLS_MAX_ITEMS = 40
#: 手続きの共有を記号だけで言うときの下限: 「具体的な記号」（添字つき・2 字以上で裸のギリシャ文字名
#: でないもの）なら 1 つ、裸のギリシャ文字（``\\theta`` / ``\\eta``）だけなら 2 つ以上（§5.4 の実測）。
PROCEDURE_MIN_PLAIN_SYMBOLS = 2
#: 汎用の記号とみなす照合キーの長さ（``k`` / ``x`` / ``t`` / ``a`` — 1 文字）。
GENERIC_SYMBOL_KEY_MAX_LEN = 1

#: 閉世界の言い方（PC3）。
FACT_CLOSED_WORLD = (
    "この 2 本の解析結果の中で比べています。解析で拾えなかった式・記号・手続きは、"
    "どちらの側にも現れません。"
)
FACT_NOT_IDENTITY = (
    "式の形・記号の一致は「同じ道具」の候補であって、同じものだという確定ではありません。"
    "確定は共通ライブラリで教員が行います。"
)
#: 一致した式に、AI が前後の文から復元した式（原文の式が取れなかったもの）が含まれるとき（ks_loop 第 2 周 Y9・IK-1346）。
#: 取り込みの経路（PDF / TeX）を言わない — TeX の取り込みでも、原文の式が取れず復元した式はある。
#: 一致に復元した式が無ければ出さない（式の一覧の各行には印 ``reconstructed_mark`` が付く）。
FACT_RECONSTRUCTED_TEMPLATE = (
    "「{title}」の一致した式には、原文の式が取れず AI が前後の文から復元したものが含まれます。"
    "復元した式の一致は、根拠としては弱いものです。"
)
#: 定義の文そのものが式（TeX の環境・命令ばかりの文）のとき（Y9）。生の TeX を出さず、式は論文の順で見てもらう。
FACT_DEFINITION_IS_EQUATION = "定義は式で書かれています（「論文の順で開く」で式を見られます）。"
#: 定める式へ送れない（族の記号の定義を補った等）ときの言い方（開く入口が無いのに「開く」と言わない）。
FACT_DEFINITION_IS_EQUATION_NO_LINK = "定義は式で書かれています。"
FACT_NO_EQUATIONS_TEMPLATE = "「{title}」には、比べられる式の解析結果がありません。"
FACT_NO_SYMBOLS_TEMPLATE = "「{title}」には、比べられる記号の解析結果がありません。"
FACT_NO_PROCEDURES_TEMPLATE = (
    "「{title}」には、理論モジュール（手続き）を導出できる解析結果がありません。"
)
FACT_TRUNCATED = "一覧が長いため、先頭の項目だけを並べています。"
FACT_NO_SHARED_EQUATIONS = "この 2 本の解析結果の中では、同じ形の式は見つかっていません。"
FACT_NO_SHARED_SYMBOLS = (
    "この 2 本の解析結果の中では、汎用の記号のほかに共通する記号は見つかっていません。"
)
FACT_NO_SHARED_PROCEDURES = (
    "この 2 本の解析結果の中では、式か記号の一致を伴って共有している手続きは見つかっていません。"
    "工程の名前（定義・導出など）が同じだけの組は、共有に数えていません。"
)
FACT_GENERIC_SYMBOLS = (
    "1 文字で定義の文の無い記号（汎用の記号）は、たまたま同じ字を使っているだけのことが多いので畳んでいます。"
)
FACT_SAME_DOCUMENT = "同じ論文どうしは比べられません。別の論文を選んでください。"
FACT_SAME_PAPER_VERSION = (
    "この 2 本は同じ論文の別の版とみなしました。版どうしの比較としてお読みください。"
)

#: 手続きの共有の根拠の文（記号の列挙は DTO の ``symbols`` に分けて持つ）。
BASIS_EQUATION_TEXT = "同じ形の式を含みます"
BASIS_SYMBOL_TEXT = "同じ記号を定めるか、共通の基礎として受け取ります"

#: 共通ライブラリ側の区画。
LIBRARY_CONFIRMED_LABEL = "確定済みの共通部品"
LIBRARY_CANDIDATE_LABEL = "共通ライブラリの候補（まだ確定していません）"

#: 定義の文として数える下限（主な語の数）。式（= / \\equiv）を含む文はこの下限によらず数える。
DEFINITION_MIN_CONTENT_WORDS = 3
#: 「別の意味の可能性」と言うために、両方の定義の文に要る主な語の数（§5.3: 散文どうしで語が重ならないときだけ）。
CONFLICT_MIN_CONTENT_WORDS = 5


# ---------------------------------------------------------------------------
# 語（概念）の重なり — 分野の地図の同じ場所に置かれている組（§9・IK-1420）
# ---------------------------------------------------------------------------

#: 区画の見出し。
CONCEPTS_LABEL = "分野の地図で同じ場所に置かれているもの"
#: 区画の上限（行）。
CONCEPTS_MAX_ITEMS = 20
#: 区画が何を言っているか（式の一致とは別の事実であることを言う）。
FACT_CONCEPTS_ABOUT = (
    "式の書き方が違っても、2 本が分野の地図の同じ場所（領域・概念）に置かれていれば並べています。"
    "論文の位置づけ（分野の地図への配置）の記録で、式や記号の一致ではありません。"
)
#: 片方でも AI の推定（未確認）の配置を含むとき。
FACT_CONCEPTS_INFERRED = (
    "配置には、教員がまだ確認していない AI の推定を含みます（行ごとに出所を添えています）。"
)
FACT_CONCEPTS_NONE = "この 2 本は、分野の地図の同じ場所には置かれていません。"
FACT_CONCEPTS_NOT_PLACED_TEMPLATE = "「{title}」は、分野の地図にまだ置かれていません。"
#: 対応が付かないノード（前の版の地図にしか無い）は並べない。
FACT_CONCEPTS_UNMAPPED = (
    "前の版の地図で置かれ、現行版に対応する場所が無い配置は、この区画に並べていません。"
)
