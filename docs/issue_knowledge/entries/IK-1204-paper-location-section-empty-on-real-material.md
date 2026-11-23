---
id: IK-1204
title: "部品の「論文での該当箇所」が実物の教材では何も出ない（辿る経路の入口が実物では空で、見本の入力でだけ通っていた）"
status: resolved
recorded_at: 2026-11-23
resolved_at: 2026-11-23
sources:
  - "docs/features/theory_architecture_diagram_design.md"
feature_context:
  realizing: "部品を選んだとき、論文のどの章・式に当たるかを示す"
  layers: [graph_review]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [review]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — frontend/public/js/admin-graph-review.js の moduleDetailHtml が、成員の手順からグラフのノードを経て論文層へ引く経路だけで章を引いており、式の詳細層を持たない教材ではその中間の値が全部空で後段へ届かなかった。統制軸 review — 単体テストの入力が中間の値が非空の見本だけで、実物の形で通る検査が無かった（medium）。
generalization:
  level: repo_pattern
  general_form: "辿る経路の中間の値が入力の形によって空になり得るのに、見本の入力でだけ確かめて、実物の形では経路が途切れる"
pattern: last-mile-missing
discovery:
  perspective: [trace_walk, data_inspection]
  note: "実機 API の応答で中間の値が空であることを確かめ、画面で該当箇所から論文の順まで歩いて何も出ないことを見た。"
resolution:
  perspective: [carry_through]
  note: "別の経路（成員の式の ID から論文層の式を引く）を足し、中間の値が空でも後段へ届くようにした。"
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [manual_ui, docker_e2e]
    unverified:
      - "教員本人のブラウザでの目視は未実施"
      - "実物の教材すべてでの該当箇所の網羅確認"
related: [IK-1196]
view_of: []
history: []
---

## 課題

症状: 該当箇所の区画が実物の教材で空になる。

原因: 引く経路が 1 本で、その途中の値が実物の形では空だった。見本の入力では非空で、単体テストは通っていた。

## 発見の観点

実機の応答を確かめ、画面を歩いた（trace_walk・data_inspection）。設計書の pre-mortem は last-mile-missing を予告していた。

## 解決の観点

引く経路を足して中間の空を迂回した（carry_through）。

## 一般化

経路の途中の値が空になる入力の形があるなら、実物の形でも端から端まで通ることを確かめる。
