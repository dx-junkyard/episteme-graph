---
id: IK-1269
title: "式の使う記号に漸化式の前の項（Π^{[n-1]}）が入らず、「同じ記号から定めている」が判定できない"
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
    接続軸 information — equation_semantics の used_symbols に Π^{[n-1]}_{ij} が無い（RSD 側は δ・θ・z…、FoG 側は 𝓗・f）。
generalization:
  level: general
  general_form: "上流の抽出が落とした要素を、下流の照合が「別の意味の可能性」として見せる"
pattern: upstream-loss-masked-downstream
discovery:
  perspective: [data_inspection]
  note: >-
    博士課程のペルソナ S2 の所見を、是正担当が開発 DB（読み取りのみ）の実物 5 組で確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決。比較は used_symbols があれば SYMBOL_SAME_DEFINITION_INPUTS で言い分ける規則を持つが、この式では上流の材料が無い。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: Π^[n]_ij が「同じ記号・別の意味の可能性」と表示される。

## 発見の観点

開発 DB（読み取りのみ）の実物の組で比較の出力を確かめた。

## 解決の観点

設計書 paper_pair_compare_design.md の実装記録を参照。

## 一般化

frontmatter の general_form を参照。
