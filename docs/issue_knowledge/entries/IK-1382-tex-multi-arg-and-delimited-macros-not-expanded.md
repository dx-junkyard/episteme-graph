---
id: IK-1382
title: "引数 2 つ以上の論文マクロ・決まった文字列を要求する \\def・波括弧の無い引数が展開されず、未知の命令のまま渡った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "論文の定義したマクロを展開して標準の LaTeX にする"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — マクロの読み取りが引数 0〜1 個・波括弧の引数だけに限られていた。ほかの軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "入力の文法のうち実装が扱う部分集合が狭く、扱えない形を黙って素通しする"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "2104.04394 の \\def\\SU(2) と 1004.1780 の \\bk{W}\\psi。"
resolution:
  perspective: [single_point_fix]
  note: >-
    引数 9 個まで・波括弧の無い 1 トークンの引数・命令名の後の決まった文字列を扱う。引数を詰めて別の制御語にならないよう空白を挟む。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_document_pipeline.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "区切り文字つきの引数（\\def\\x#1.{…}）は扱わない"
related: [IK-1380, IK-1381, IK-1383, IK-1384, IK-1385, IK-1386, IK-1387]
view_of: []
history: []
---

## 課題

引数 2 つ以上の論文マクロ・決まった文字列を要求する \\def・波括弧の無い引数が展開されず、未知の命令のまま渡った。

## 発見の観点

2104.04394 の \\def\\SU(2) と 1004.1780 の \\bk{W}\\psi。

## 解決の観点

引数 9 個まで・波括弧の無い 1 トークンの引数・命令名の後の決まった文字列を扱う。引数を詰めて別の制御語にならないよう空白を挟む。 未展開の論文マクロ 20 → 0。

## 一般化

入力の文法のうち実装が扱う部分集合が狭く、扱えない形を黙って素通しする。
