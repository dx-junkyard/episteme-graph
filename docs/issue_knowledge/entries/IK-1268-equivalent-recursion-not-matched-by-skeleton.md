---
id: IK-1268
title: "同じ Π^[n] 漸化式でも時間微分の書き方（D_η と (1/𝓗f) D/Dτ）が違うと骨格が一致せず、式の区画に出ない"
status: open
recorded_at: 2026-11-27
resolved_at: null
sources:
  - "docs/features/paper_pair_compare_design.md"
feature_context:
  realizing: "2 本の論文の式・記号・手続きを並べ、同じ道具と違う道具を突き合わせる"
  layers: [graph_review, concept_registry]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    構造軸 representation — 骨格は字句の形しか持たず、D_η ≡ (1/𝓗f) D/Dτ のような定義の展開を知らない。
generalization:
  level: general
  general_form: "数式の同一性を字面の形で代用し、定義を展開すれば同じ式を別物とする"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: >-
    博士課程のペルソナ S2 の所見を、是正担当が開発 DB（読み取りのみ）の実物 5 組で確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決。比較では記号（Π^[n]_ij）と手続き（共通の基礎として受け取る）の区画で共有が出る。定義を展開した骨格を作るかは別の判断。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 2 ループ RSD（eq_Pi_ij）と FoG（eq_tex_b88）の Π^[n] の漸化式が「両方にある式」に出ない。

## 発見の観点

開発 DB（読み取りのみ）の実物の組で比較の出力を確かめた。

## 解決の観点

設計書 paper_pair_compare_design.md の実装記録を参照。

## 一般化

frontmatter の general_form を参照。
