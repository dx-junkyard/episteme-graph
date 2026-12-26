---
id: IK-1475
title: "完全な TeX の式が、式の中の (2) を印字番号と読む検査・所属記号を知らない判定・文章の箱の括弧のために、根拠に使えない式にされていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "式の抽出の質から、主張や導出の根拠に使ってよいかを決める"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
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
    seq 25210 の部品生成の入力で can_support_claim が偽の式を、意味づけの依頼と受理判定に掛け直して確かめた。eq_qae は抽出の状態が complete だが、δ^{(2)} の (2) が印字番号として読まれ、ラベル qae と食い違うとされた。eq_4_8 は関係が \in だけで unparsed、eq_tex_b147 は hbox の中の「type i)」の閉じ括弧が 2 つ以上余って partial になった。控えの TeX の式を通すと、番号の誤読は seq 24212・24223・25010 の 3 件。
generalization:
  level: general
  general_form: "ある入力経路の壊れ方を見つける検査を、その壊れ方が起きない経路の入力にも掛け、正しい入力を疑わしいとする"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [data_inspection]
  note: "頭脳から、TeX 由来なのに根拠に使えない式が 3 件あるという報告を受けた。IK-1458 の是正の後の run。"
resolution:
  perspective: [single_point_fix]
  note: >-
    印字番号との突き合わせは TeX 経路では行わない。受理判定の関係に所属・包含・to を足し、文章の箱の中の括弧を対応の検査から外す。
  landed_in:
    - "src/episteme_graph/agents/equation_semantics/schema.py"
    - "src/episteme_graph/agents/equation_semantics/acceptance_gate.py"
    - "src/tests/agents/equation_semantics/test_unrecoverable_and_repeated_candidates.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機で解析し直した式が根拠として使われること"
      - "関係の記号を持たない TeX の表示式（内積だけの式・seq 25028）は unparsed のまま（IK-1458 と同じ残り）"
      - "文章の箱の中に波括弧がある式"
related: [IK-1458]
view_of: []
history: []
---

## 課題

TeX 原稿から取った完全な式が、主張の根拠にも導出にも使えない扱いになり、その式に拠る部品は確認待ちに落ちていた。

## 発見の観点

部品生成の入力の印から、印を付けた判定まで遡った（`data_inspection`）。3 件とも原因が違った。

## 解決の観点

PDF の文字層の乱れを見つける検査を PDF に限り、判定の知らない形を足した（`single_point_fix`）。

## 一般化

同じ症状（根拠に使えない TeX の式）でも、付けた判定は一つとは限らない。式ごとに判定を通し直して分ける。
