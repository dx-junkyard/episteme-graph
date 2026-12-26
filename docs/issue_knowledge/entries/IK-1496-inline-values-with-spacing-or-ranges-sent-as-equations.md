---
id: IK-1496
title: "字間の命令・誤差・範囲・符号の付いた値の書き方が、行内の式の候補として LLM に渡っていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "本文の行内の数式から、記号どうしの関係だけを式として読む"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確認済み: 流し直しの要求に、字間の命令つきの値、誤差つきの測定値、値の集合、添字の範囲、値が数式の外に出た符号だけの辺、同じ記号に添字を付けただけの代入が候補として載っていた。同じ文字列を判定関数に渡すと、値ではないと返った。字間を詰める命令と等号の並びは、不等号と読まれていた。
generalization:
  level: repo_pattern
  general_form: "値かどうかを決まった書き方との一致で決めると、書き方のゆれを含む値が、意味のある関係として後段へ流れる"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "要求 25867〜25946 の対象の式を並べて読み、判定関数に同じ文字列を通した。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    値の判定に、字間の命令・誤差・分数・角度・値の列挙と範囲・符号だけの辺・添字だけが違う同じ記号の代入を足した。除いた式は理由付きで診断に残る。注の中の定義、べき等や共役の式は内容のある関係なので候補に残し、テストで固定した。
  landed_in:
    - "src/episteme_graph/agents/equation_semantics/input_builder.py"
    - "src/tests/agents/equation_semantics/test_inline_tex_source.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
      - "記号を含む単位や、三つ以上の辺を持つ値の比較は従来どおり候補に残る"
      - "添字だけが違う代入のうち、内容のある条件（極値での値など）を除いてしまう場合があるかは数えていない"
related: [IK-1474]
view_of: []
history: []
---

## 課題

`k=1,...,N`、`z\sim\,1`、`\phi=\phi_o`、`s_\pm=\pm` のような値の指定が、式の役割を問う要求として LLM に渡っていた。後段に偽の依存を作り、呼び出しも増やす。

## 発見の観点

実物の要求の対象の式を並べた（`data_inspection`）。指摘のうち注の中の定義は、記号どうしの関係だったので不備に数えなかった。

## 解決の観点

1 つの判定関数の中で書き方のゆれを吸収した。上付きの違い（べき等・共役）は字面で代入と区別できるので、添字だけに限った。

## 一般化

字面で値を見分けるときは、組版だけの命令を先に落としてから判定する。
