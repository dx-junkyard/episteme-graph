---
id: IK-1468
title: "機械分割の断片を、二層説明の入力が確定した子主張（atomic_subclaim）として渡していた"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "主張の説明を、その主張を組み立てている子の命題から書く"
  layers: [pipeline_a, hierarchical_explanation]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確認済み: seq 24345 / 24362 の atomic_subclaim に文の途中で切れた文があり、同じ運転の seq 24164 で同じ主張は split_required・is_atomic=false だった。入力の組み立ては subclaim_ids を辿るだけで、子の atomicity を見ていなかった。断片を作っていたのは ClaimObjectBuilder で、この入力側ではない。
generalization:
  level: general
  general_form: "前段が「未確定」と印を付けた項目を、印を読まない消費者が確定した項目の名前で後段へ渡す"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection, trace_walk]
  note: "実運転の応答者が、子主張が文の途中で切れていると注記していた。"
resolution:
  perspective: [carry_through, canonical_source]
  note: >-
    atomic かどうかの判定は、後段の共通規則（claim_is_non_atomic）をそのまま使い、非 atomic な子は載せない。元の文は要素の本文として渡っているので失われない。
  landed_in:
    - "backend/core/document_pipeline/contextual_explanation_inputs.py"
    - "backend/tests/test_contextual_explanation_stage.py"
  verification:
    methods: [guardrail]
    unverified:
      - "開発スタックでの流し直し（説明の文が良くなるか）は未実施"
      - "断片の主張そのものが説明の対象の要素に選ばれる場合の扱い（見た要求には現れなかった）は変えていない"
      - "部品・式の上位文脈（supports_claim）は atomicity を見ていない"
      - "断片を持つ親の主張が説明の対象に選ばれた場合（2026-12-26 の運転では選ばれず、この是正の分岐を通っていない）"
related: [IK-1461, IK-1462]
view_of: []
history: []
---

## 課題

主張の説明を作る入力は、子の主張を「atomic_subclaim」として並べる。機械分割の断片も同じ名前で並び、説明を書く側は文の途中で切れた文を確かな命題として読んでいた。

## 発見の観点

断片の文を要求から拾い、同じ運転の別の段の入力で同じ主張の印を確かめた（`data_inspection` / `trace_walk`）。

## 解決の観点

断片の発生源は IK-1461 で減ったが、判定の無い span と複数の文を持つ span では今も断片ができる。印を読む規則をこの入口にも通した。

## 一般化

「未確定」の印は、読む側が全部読んで初めて効く。

## 2026-12-26 の流し直しでの確認

断片は出なかったが、是正が効いたとまでは言えない。二層説明の要求（seq 24772・24773・24775・24776・24781・24782）の atomic_subclaim は、どれも
主語と述語のある完結した文だった。ただし機械分割の断片を持つと分かっている主張（24708 の tex_b22・tex_b30）は説明の対象に入っておらず、
落とす側の分岐を通ったかは分からない。説明の要求が来たのは 2 本の論文だけで、ほかの論文の分は控えに無い（理由は控えからは分からない）。

seq 25080 の「is anomaly-free.」は説明の入力ではなく部品への振り分けの要求で、機械分割の断片でもない（IK-1461 の追記）。
seq 25114・25121 で主張の本文が途中で切れているのも別の原因で、部品生成の入力 builder が振り分けに渡す本文を先頭の固定字数で切っている
（component_assembly/input_builder.py）。24715・24724・24791 にも同じ切れ方がある。現行コードのまま。
