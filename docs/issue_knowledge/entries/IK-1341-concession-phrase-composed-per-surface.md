---
id: IK-1341
title: "「手放すもの」の言い方が面ごとに組み立てられ、論文によって変わる型の書き方が揃わなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "攻略の型・手法のカード・グラフレビューで手放すものを示す"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [wording]
    structure: [aggregation]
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
    構造軸 aggregation — 型名と「論文によって変わる」の組み立てが各画面の JS と DTO に散っていた。処理軸 wording — 面ごとに書き方が違った。
generalization:
  level: repo_pattern
  general_form: "同じ言い回しを各面で組み立てると、面ごとに書き方がずれる"
pattern: duplicate-canonical-sources
discovery:
  perspective: [doc_code_diff]
  note: "グラフレビュー・カード・比較の 3 面の表示を並べて見た。"
resolution:
  perspective: [canonical_source]
  note: >-
    vocab.concession_phrase を正本にし、DTO の concession_text を各面が素通しで描く。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/vocab.py"
    - "backend/core/attack_patterns/resolve.py"
    - "backend/core/attack_patterns/projection.py"
    - "frontend/public/js/method-card.js"
  verification:
    methods: [guardrail]
    unverified:
      - "学習者の画面での表示は実機で見ていない"
related: []
view_of: []
history: []
---

## 課題

「手放すもの」の言い方が面ごとに組み立てられ、論文によって変わる型の書き方が揃わなかった。

## 発見の観点

グラフレビュー・カード・比較の 3 面の表示を並べて見た。

## 解決の観点

vocab.concession_phrase を正本にし、DTO の concession_text を各面が素通しで描く。

## 一般化

同じ言い回しを各面で組み立てると、面ごとに書き方がずれる。
