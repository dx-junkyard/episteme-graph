---
id: IK-1237
title: "枠を直した前後の差・対立する枠との比較が「0」と出る（置けた/はみ出したの集合だけを比べ、ノードの移動と対応を数えていない）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台でノードを直した効果と、別の切り方の枠との違いを見る"
  layers: [learner_experience_b]
classification:
  axes:
    processing: [logic]
    structure: [aggregation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: low
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 aggregation — diff_fits と compare_frames が置けた/はみ出しの 2 値に畳んでから比べていた。全論文が置ける状況ではノード間の移動（12 本）も切り方の違いも 0 に見えた。
generalization:
  level: general
  general_form: "比較の前に値を粗い 2 値へ畳み、差の本体（どこからどこへ）を落とす"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [reproduction, data_inspection]
  note: "S1 が 2 回計算し、placements では 12 本が移ったのに画面は「前回から 0 本」と出ることを API で確かめた。"
resolution:
  perspective: [representation_change]
  note: "diff に moved（前→後のノード）、compare に pairs / cross（同じ論文がそれぞれの枠でどこに入ったか）を足し、画面に表で出す。"
  landed_in:
    - "backend/core/workbench/fit.py"
    - "backend/core/workbench/compare.py"
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail]
    unverified:
      - "実 API での通しは未実施"
related: []
view_of: []
history: []
---

## 課題

枠を直した前後の差・対立する枠との比較が「0」と出る（置けた/はみ出したの集合だけを比べ、ノードの移動と対応を数えていない）

## 発見の観点

S1 が 2 回計算し、placements では 12 本が移ったのに画面は「前回から 0 本」と出ることを API で確かめた。

## 解決の観点

diff に moved（前→後のノード）、compare に pairs / cross（同じ論文がそれぞれの枠でどこに入ったか）を足し、画面に表で出す。

## 一般化

比較の前に値を粗い 2 値へ畳み、差の本体（どこからどこへ）を落とす（型 `information-dropped-as-unrepresentable`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
