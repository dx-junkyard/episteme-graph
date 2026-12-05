---
id: IK-1239
title: "部品を作る場面から共通ライブラリが見えず、同じ項目があるか分からない（教員向けの類似検索しか無く学生の経路が無い）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で部品を作るとき、共通ライブラリに同じものがあるかを知る"
  layers: [learner_experience_b, concept_registry]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
    governance: [assignment]
  axis_confidence:
    processing: low
    structure: low
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 target — 共通ライブラリの照合は /api/admin/library/entries/similar（教員のみ・埋め込みを呼ぶ）にしかなく、作業台（全ロール）から届く経路が無かった。統制軸 assignment — 部品の作り手（学生）とライブラリの読み手（教員）の間の照合の口を誰も持っていなかった。
generalization:
  level: general
  general_form: "同じ情報を別の利用者の面でしか引けず、必要な場面に口が無い"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "S1・S2 の報告（部品の画面にライブラリを引く導線が無い）。"
resolution:
  perspective: [carry_through]
  note: "library_lookup.py（確定済み・生きた項目だけ・決定論・埋め込みなし: 正規化ラベルの完全一致 / 語の重なり / 式の骨格の一致）と POST /library/lookup を足し、部品の作成前後とカードで出す。"
  landed_in:
    - "backend/core/workbench/library_lookup.py"
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail]
    unverified:
      - "確定済みの項目が少ない開発 DB で照合したのみ"
related: []
view_of: []
history: []
---

## 課題

部品を作る場面から共通ライブラリが見えず、同じ項目があるか分からない（教員向けの類似検索しか無く学生の経路が無い）

## 発見の観点

S1・S2 の報告（部品の画面にライブラリを引く導線が無い）。

## 解決の観点

library_lookup.py（確定済み・生きた項目だけ・決定論・埋め込みなし: 正規化ラベルの完全一致 / 語の重なり / 式の骨格の一致）と POST /library/lookup を足し、部品の作成前後とカードで出す。

## 一般化

同じ情報を別の利用者の面でしか引けず、必要な場面に口が無い（型 `available-but-unwired`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
