---
id: IK-1345
title: "教員が攻略の読み取りを確定したときの理由が監査に残るのに、画面のどこにも出なかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "確定した読み取りの理由を後から読み返す"
  layers: [graph_review, decision_context]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [review]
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
    接続軸 information — 監査の記録から表示 DTO へ理由が渡っていなかった。統制軸 review — 確定の手続を再構成する手段が欠けていた。
generalization:
  level: repo_pattern
  general_form: "記録してある判断の理由が表示面に配線されていないと、確定の手続を後から読めない"
pattern: available-but-unwired
discovery:
  perspective: [trace_walk]
  note: "PATCH の承認から theory_review_events への記帳と、読み取りの DTO を辿った。"
resolution:
  perspective: [carry_through]
  note: >-
    教員の面だけ、監査の最新の理由を確定の理由として DTO に載せる。学習者の経路では読まない。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/readings_store.py"
    - "backend/core/attack_patterns/derive.py"
    - "backend/api/routes/attack_patterns.py"
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "実行中の API の PATCH 応答は実機で確かめていない"
related: []
view_of: []
history: []
---

## 課題

教員が攻略の読み取りを確定したときの理由が監査に残るのに、画面のどこにも出なかった。

## 発見の観点

PATCH の承認から theory_review_events への記帳と、読み取りの DTO を辿った。

## 解決の観点

教員の面だけ、監査の最新の理由を確定の理由として DTO に載せる。学習者の経路では読まない。

## 一般化

記録してある判断の理由が表示面に配線されていないと、確定の手続を後から読めない。
