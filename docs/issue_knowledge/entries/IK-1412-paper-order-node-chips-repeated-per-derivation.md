---
id: IK-1412
title: "論文の順の章で、同じ式の操作のチップが導出の連なりの数だけくり返された"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "章ごとに、何を定義し何を導くかを短い並びで読む"
  layers: [graph_review, graph_paper_layer]
classification:
  axes:
    processing: [none]
    structure: [decomposition]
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
    構造軸 decomposition — チップの単位がノード（導出の連なりごとの手順）で、読み手の単位（式の操作）と食い違い、同じ見出しのノードが 4 つ並んだ。
generalization:
  level: general
  general_form: "表示の単位を内部の行の単位のまま並べ、読み手にとって同じものが複数回出る"
pattern: unit-of-work-undefined
discovery:
  perspective: [symptom_report]
  note: "S3 が Rovelli–Smolin の章「Area」で同じ並びが 4 回並ぶと報告（B3）。"
resolution:
  perspective: [single_point_fix]
  note: >-
    paperNodeChips で同じ見出しのノードを 1 チップに畳み（先頭を開く・畳んだ ID は選択強調に使う）、式の詳細に「この式を使う手順」として列挙する。
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [guardrail]
    unverified:
      - "画面での目視（未実施）"
related: []
view_of: []
history: []
---

## 課題

論文の順の章で、同じ式の操作のチップが導出の連なりの数だけくり返された。

## 発見の観点

S3 が Rovelli–Smolin の章「Area」で同じ並びが 4 回並ぶと報告（B3）。

## 解決の観点

paperNodeChips で同じ見出しのノードを 1 チップに畳み（先頭を開く・畳んだ ID は選択強調に使う）、式の詳細に「この式を使う手順」として列挙する。

## 一般化

表示の単位を内部の行の単位のまま並べ、読み手にとって同じものが複数回出る。
