---
id: IK-1271
title: "教材行の ⋯ メニューのパネルが click の伝播を止め、document に付けた委譲のリスナーへ届かずモーダルが開かない"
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
    connection: [contract]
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
    接続軸 contract — bindMaterialMoreMenus のパネルが stopPropagation する。admin-paper-compare.js は document への委譲で拾おうとしていた。
generalization:
  level: general
  general_form: "入口の部品が、既存の容器の暗黙の振る舞い（イベントの伝播を止める）を前提に置かずに作られる"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop 第 2 周のペルソナ（S2・T1）が是正の反映後の実機で比較画面を使った所見。
resolution:
  perspective: [single_point_fix]
  note: >-
    ほかの行メニュー項目と同じく、admin.js が項目に直接リスナーを付けて PaperCompare.openPicker を呼ぶ。委譲は撤去。
  landed_in: [frontend/public/js/admin.js, frontend/public/js/admin-paper-compare.js]
  verification:
    methods: [guardrail, manual_ui]
    unverified: ["なし"]
related: []
view_of: []
history: []
---

## 課題

症状: 項目を押しても #paper-compare-modal が作られなかった。

## 発見の観点

実機（稼働中の管理画面）で操作した。

## 解決の観点

設計書 paper_pair_compare_design.md §8 の追補を参照。

## 一般化

frontmatter の general_form を参照。
