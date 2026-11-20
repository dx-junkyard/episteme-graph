---
id: IK-1196
title: "図解のレーン図で、生成された文のタイルが枠からはみ出して矢印や結果の箱に重なる（見本の短い記号でだけ確かめていた）"
status: resolved
recorded_at: 2026-11-14
resolved_at: 2026-11-14
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "AI が選んだ項目を、決まった部品で図に描く"
  layers: [frontend_learning_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: high
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — frontend/public/css/paper-plates.css の .pp-tile が white-space: nowrap で、親のセルは
    min-width: 0 の grid 列。見本のタイルは記号 1〜2 個だったので収まっていたが、実物の生成は「歪度の残り１方程式」の
    ような語句を入れ、枠を越えて隣の列に重なった（開発スタックの生成結果を表示ハーネスで描いて確認）。長い入力の扱いの不良。
    他の軸は none（統制軸は、表示の確認が見本の fixture だけだった点が発見の遅れに当たるが原因ではない。medium）。
generalization:
  level: general
  general_form: "表示部品の折り返し・幅を、手で作った見本の中身の長さにだけ合わせ、生成された中身の長さで確かめない"
pattern: guardrail-does-not-cover-new-path
discovery:
  perspective: [data_inspection]
  note: "実機で生成・承認した図の学習者向け DTO を、共有レンダラで描いて目で見た。"
resolution:
  perspective: [single_point_fix]
  note: "タイルを枠の中で折り返す（max-width: 100%・overflow-wrap: anywhere・nowrap を外す）。CSS の版番号を上げた。"
  landed_in:
    - "frontend/public/css/paper-plates.css"
  verification:
    methods: [manual_ui]
    unverified:
      - "comparison / range の型で、生成された長い語句が枠に収まること"
      - "実際の学習画面（discuss の開幕）とスライド再生の中での見え方"
related: [IK-1195]
view_of: []
history: []
---

## 課題

症状: レーン図のタイルの文字が枠を越え、矢印と結果の箱に重なる。

原因: タイルを折り返さない指定にしていた。見本は記号だけだった。

## 発見の観点

実物の生成結果を描いて見た（data_inspection）。

## 解決の観点

タイル 1 箇所の CSS を直した（single_point_fix）。狭い幅（400px）でも横にはみ出さないことを見た。

## 一般化

閉じた語彙の部品でも、欄に入る文の長さは生成器が決める。部品は長い中身で確かめる。
