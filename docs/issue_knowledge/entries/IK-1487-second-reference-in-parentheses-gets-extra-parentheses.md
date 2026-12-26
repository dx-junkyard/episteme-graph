---
id: IK-1487
title: "著者が括弧でくくった式の参照の並びで、2 つ目以降にだけ括弧が足され「(1, (2))」になった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX の本文の式の参照が、紙面と同じ形で読める"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 括弧を足すかどうかを、参照の直前の 1 字が開き括弧かで決めていた。並びの 2 つ目の直前は読点なので、著者の括弧の中にいると分からなかった。
generalization:
  level: general
  general_form: "囲みの中にいるかを直前の 1 字で決め、囲みの 2 つ目以降の要素を外と読む"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection, reproduction]
  note: "依頼された不備を調べる途中で、b6a4c73c と 41685f16 の本文に「(1, (2))」「(28, (29))」が並ぶのを見つけた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    開き括弧の後ろに参照と継ぎ目（読点・and・ダッシュ）だけが並んでいれば、括弧の中と読む。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_structure_ik1486.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の原稿を取り込み直すこと（原本は手元に無く、要求の本文と最小の合成断片だけで確かめた。取り込み済みの教材は再取り込みまで変わらない）"
related: [IK-1486]
view_of: []
history: []
---

## 課題

「dispersion relations (1, (2))」のように、2 つ目の番号にだけ括弧が重なった。

## 発見の観点

文書構造から作ったブロックの本文を、参照の形で全件検索した（`data_inspection`）。

## 解決の観点

著者の書いた括弧を優先し、足すのは括弧の外だけにした。

## 一般化

並びの要素の体裁は、隣の 1 字ではなく並び全体の外側で決める。
