---
id: IK-1340
title: "2 本の論文の比較の「攻略」が確定と候補を別の段に分け、片方が確定・片方が候補の同じ攻略の型が並ばなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "2 本の論文の攻略を並べて比べる"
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
    構造軸 representation — 比較の DTO が「両方確定」「候補あり」の段で分かれ、行の中で側ごとの確かさを表す場所が無かった。処理軸 logic — 段ごとに独立に突き合わせたため、確定 × 候補の組が両方の段から落ちた。
generalization:
  level: repo_pattern
  general_form: "確かさの区別を段の分け方で表すと、確かさの違う組がどの段にも入らず消える"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, reproduction]
  note: "実 DB の 2 論文の比較 DTO を出し、A 確定・B 候補の同じ攻略の型がどこにも出ないことを見た。"
resolution:
  perspective: [representation_change]
  note: >-
    行は 同じ攻略の型 / 同じ妨げに別の攻略 / 片方だけ に一本化し、側ごとの確定・候補を行の中の印で示す。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/derive.py"
    - "backend/core/attack_patterns/schema.py"
    - "frontend/public/js/admin-paper-compare.js"
    - "frontend/public/js/method-card.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "実行中の API 経由の画面は見ていない（core の DTO を直接描いたハーネスで確認した）"
related: []
view_of: []
history: []
---

## 課題

2 本の論文の比較の「攻略」が確定と候補を別の段に分け、片方が確定・片方が候補の同じ攻略の型が並ばなかった。

## 発見の観点

実 DB の 2 論文の比較 DTO を出し、A 確定・B 候補の同じ攻略の型がどこにも出ないことを見た。

## 解決の観点

行は 同じ攻略の型 / 同じ妨げに別の攻略 / 片方だけ に一本化し、側ごとの確定・候補を行の中の印で示す。

## 一般化

確かさの区別を段の分け方で表すと、確かさの違う組がどの段にも入らず消える。
