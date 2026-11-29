---
id: IK-1273
title: "比較の各項目から論文の該当箇所へ移れず、論文ごとの入口は押すと比較が閉じる"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/paper_pair_compare_design.md"
feature_context:
  realizing: "2 本の論文の式・記号・手続きを並べ、同じ道具と違う道具を突き合わせる"
  layers: [graph_review, concept_registry]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    接続軸 information — DTO が項目の番地（式・章）を運んでいなかった。
generalization:
  level: general
  general_form: "移動先の装置（openAt）はあるのに、一覧の項目が番地を運ばず結ばれていない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop 第 2 周のペルソナ（S2・T1）が是正の反映後の実機で比較画面を使った所見。
resolution:
  perspective: [carry_through]
  note: >-
    DTO に section_id / equation_id を足し、各行に「論文の順で開く」（GraphReview.openAt）と「比較に戻る」を付けた。
  landed_in: [backend/core/paper_compare/compare.py, frontend/public/js/admin-paper-compare.js]
  verification:
    methods: [guardrail, manual_ui]
    unverified: ["グラフ未構築の論文では論文の順が空になる（グラフレビュー側の事実文のまま）"]
related: []
view_of: []
history: []
---

## 課題

症状: Π^[n] の行から両論文の該当箇所へ移る手段が無かった。

## 発見の観点

実機（稼働中の管理画面）で操作した。

## 解決の観点

設計書 paper_pair_compare_design.md §8 の追補を参照。

## 一般化

frontmatter の general_form を参照。
