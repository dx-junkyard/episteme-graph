---
id: IK-1243
title: "枠を作る場面に軸の立て方の手がかりが無い（読める論文・自分の部品・ライブラリの項目が見えない）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で初学者が最初の軸と領域を立てる"
  layers: [learner_experience_b, frontend_learning_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
    governance: [none]
  axis_confidence:
    processing: low
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 target — 手がかりになる情報（論文の題・部品・ライブラリ）は別の面や別の画面にあり、枠を作るフォームから届かなかった。
generalization:
  level: general
  general_form: "判断に要る材料が別の面にあり、判断する場面に口が無い"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "S1 の報告（例文 1 つだけで軸を自分の知識だけで立てた）。"
resolution:
  perspective: [carry_through]
  note: "GET /hints（名前の列挙だけ・AI なし・枠に書き込まない = WB4）と、枠の作成・ノードの追加の両フォームの「手がかりを見る」。"
  landed_in:
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "実利用での効果は未確認"
related: []
view_of: []
history: []
---

## 課題

枠を作る場面に軸の立て方の手がかりが無い（読める論文・自分の部品・ライブラリの項目が見えない）

## 発見の観点

S1 の報告（例文 1 つだけで軸を自分の知識だけで立てた）。

## 解決の観点

GET /hints（名前の列挙だけ・AI なし・枠に書き込まない = WB4）と、枠の作成・ノードの追加の両フォームの「手がかりを見る」。

## 一般化

判断に要る材料が別の面にあり、判断する場面に口が無い（型 `available-but-unwired`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
