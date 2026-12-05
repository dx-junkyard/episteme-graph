---
id: IK-1244
title: "作業台の一覧の取得失敗（502）が「まだ枠がありません」と空に見え、退いた部品が一覧に混ざる"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で自分の枠と部品の一覧を見る"
  layers: [learner_experience_b, frontend_learning_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: low
    connection: low
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — loadFrames / loadParts が失敗時に一覧を空配列にし、空の文を描いていた。退いた部品も同じ一覧に並べていた。
generalization:
  level: general
  general_form: "取得の失敗を空の結果として描く"
pattern: failure-reported-as-success
discovery:
  perspective: [reproduction]
  note: "S1 の操作中に api-server が落ち、502 と並んで「まだ枠がありません」と出た。"
resolution:
  perspective: [single_point_fix]
  note: "失敗フラグを持ち、失敗時は前に読めた一覧を消さず「読み込めませんでした。消えたわけではありません」を出す。退いた部品は既定で畳む。"
  landed_in:
    - "frontend/public/js/workbench.js"
    - "backend/tests/test_workbench_fit_remediation.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "実際の 502 を起こしての確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台の一覧の取得失敗（502）が「まだ枠がありません」と空に見え、退いた部品が一覧に混ざる

## 発見の観点

S1 の操作中に api-server が落ち、502 と並んで「まだ枠がありません」と出た。

## 解決の観点

失敗フラグを持ち、失敗時は前に読めた一覧を消さず「読み込めませんでした。消えたわけではありません」を出す。退いた部品は既定で畳む。

## 一般化

取得の失敗を空の結果として描く（型 `failure-reported-as-success`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
