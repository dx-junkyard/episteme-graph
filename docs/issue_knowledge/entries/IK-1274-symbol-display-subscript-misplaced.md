---
id: IK-1274
title: "記号の表示名 Π^[n]_ij をそのまま数式として描き、上付き・下付きが 1 字ずつにしか掛からず崩れる"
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
    processing: [wording]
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
    処理軸 wording — knowledge_symbols の canonical は波括弧を落とした読みの形で、描画用ではない。
generalization:
  level: general
  general_form: "照合用の正規化した名前をそのまま表示に使い、組版の区切りが失われる"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop 第 2 周のペルソナ（S2・T1）が是正の反映後の実機で比較画面を使った所見。
resolution:
  perspective: [single_point_fix]
  note: >-
    描画には同じ行の notation_variants の波括弧つきの書き方を優先し、無ければ ^[…]・_ab を波括弧で包む（display_symbol）。
  landed_in: [backend/core/paper_compare/compare.py]
  verification:
    methods: [guardrail, manual_ui]
    unverified: ["なし"]
related: []
view_of: []
history: []
---

## 課題

症状: Π^[n]_ij が「Π[n]_i j」と描かれた。

## 発見の観点

実機（稼働中の管理画面）で操作した。

## 解決の観点

設計書 paper_pair_compare_design.md §8 の追補を参照。

## 一般化

frontmatter の general_form を参照。
