---
id: IK-1267
title: "手続きの共有を記号 1 字の一致で決めると、θ・η のような裸のギリシャ文字で無関係なモジュールが総当たりに組になる"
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
    processing: [logic]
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
    処理軸 logic — 最初の規則が非汎用の記号 1 つの一致で組にしていた。θ（FoG ではガンマ分布の母数、EFT では速度発散）・η（ln D と共形時間）で 18 組が出た。
generalization:
  level: general
  general_form: "短い名前の一致を同一の根拠にし、分野ごとに別の量へ当てた同じ字を同じものとみなす"
pattern: same-name-different-referents
discovery:
  perspective: [data_inspection]
  note: >-
    博士課程のペルソナ S2 の所見を、是正担当が開発 DB（読み取りのみ）の実物 5 組で確かめた。
resolution:
  perspective: [single_point_fix]
  note: >-
    手続きの根拠を、式の形の一致か「具体的な記号」（添字つき・裸のギリシャ文字名でない）の一致に限った。1 つのモジュールの相手は上限 3 つ。
  landed_in: [backend/core/paper_compare/compare.py]
  verification:
    methods: [guardrail, scratch_db]
    unverified: ["5 組以外の論文の組"]
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "比較の規則は core/paper_compare の 1 箇所に置き、画面は素通しにした"
related: []
view_of: []
history: []
---

## 課題

症状: EFT × Horndeski の手続きが η・θ だけを根拠に 18 組並んだ（是正後 0 組）。

## 発見の観点

開発 DB（読み取りのみ）の実物の組で比較の出力を確かめた。

## 解決の観点

設計書 paper_pair_compare_design.md の実装記録を参照。

## 一般化

frontmatter の general_form を参照。
