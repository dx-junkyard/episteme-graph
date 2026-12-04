---
id: IK-1344
title: "攻略の行で同じ文が妨げと手放したものの両方に出て、「何も手放さない」の型に文が結ばれていても何も言わなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "論文の攻略の筋を 1 行ずつ見せる"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [logic]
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
    構造軸 representation — 1 つの文が 2 つの役割を持つことを表す場所が無かった。処理軸 logic — 型と結ばれた文の食い違いを検査していなかった。
generalization:
  level: repo_pattern
  general_form: "1 つの項目が 2 つの役割を持つことを表せないと、二重に出るか、片方の役割が消える"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "実 DB の確定済みの読み取りで、妨げと手放したものに同じ主張が結ばれているのを見た。"
resolution:
  perspective: [representation_change]
  note: >-
    共通の文は shared_claims にまとめ「妨げであり手放したものでもある文」の 1 行にする。何も手放さない型に文があれば、食い違いを事実文で書く。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/derive.py"
    - "backend/core/attack_patterns/schema.py"
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "学習者の面は従来どおり両方の欄に出す。実機の学習画面では見ていない"
related: []
view_of: []
history: []
---

## 課題

攻略の行で同じ文が妨げと手放したものの両方に出て、「何も手放さない」の型に文が結ばれていても何も言わなかった。

## 発見の観点

実 DB の確定済みの読み取りで、妨げと手放したものに同じ主張が結ばれているのを見た。

## 解決の観点

共通の文は shared_claims にまとめ「妨げであり手放したものでもある文」の 1 行にする。何も手放さない型に文があれば、食い違いを事実文で書く。

## 一般化

1 つの項目が 2 つの役割を持つことを表せないと、二重に出るか、片方の役割が消える。
