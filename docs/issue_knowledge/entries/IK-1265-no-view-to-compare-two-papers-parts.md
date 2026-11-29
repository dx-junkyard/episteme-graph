---
id: IK-1265
title: "2 本の論文の部品を横に並べる手段が無く、共有と差は API の JSON を自分で集合演算しないと分からない"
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
    構造軸 decomposition — グラフレビュー・理論モジュール・ライブラリがすべて 1 論文単位のモーダルで、2 本の対を単位にした読み出しが無かった。
generalization:
  level: general
  general_form: "部品のデータは揃っているが、比べたい単位（2 つの対象の対）で見る入口が無い"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: >-
    博士課程のペルソナ S2 の所見を、是正担当が開発 DB（読み取りのみ）の実物 5 組で確かめた。
resolution:
  perspective: [explicit_contract]
  note: >-
    読み時導出の比較 core/paper_compare と GET /api/admin/documents/{a}/compare/{b}、教材行の入口を足した。
  landed_in: [backend/core/paper_compare/compare.py, backend/api/routes/paper_compare.py, frontend/public/js/admin-paper-compare.js]
  verification:
    methods: [guardrail, scratch_db]
    unverified: ["画面は差し込み DTO の単体撮影のみ（稼働中 API での通しは未確認）"]
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "比較の規則は core/paper_compare の 1 箇所に置き、画面は素通しにした"
related: []
view_of: []
history: []
---

## 課題

症状: 2 ループ RSD と FoG が Π^[n] 基底を共有することが、画面ではなく自作のスクリプトでしか分からなかった。

## 発見の観点

開発 DB（読み取りのみ）の実物の組で比較の出力を確かめた。

## 解決の観点

設計書 paper_pair_compare_design.md の実装記録を参照。

## 一般化

frontmatter の general_form を参照。
