---
id: IK-1288
title: "作業台の僅差の配置で、本人がノードに書いた語が論文の題・要点に現れても判定に使われず、スカラー・テンソルの論文が f(R) に入る"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で自分の枠に論文を当てはめ、部品を結ぶ"
  layers: [learner_experience_b, frontend_learning_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 判定が埋め込みの近さだけで、ノードの名前・説明に本人が書いた決定論の手がかりを使っていなかった。
generalization:
  level: general
  general_form: "曖昧な近さの判定で、手元にある明示の手がかりを使わない"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [reproduction, data_inspection]
  note: "goal_loop 第 3 周の学生ペルソナ（S2）が新しい論文 2 本の追加後に使い、保存済みの当てはまりの記録と突き合わせた。"
resolution:
  perspective: [single_point_fix]
  note: "最良から z が 0.35 以内の候補のうち、語が一致するものが 1 つだけならそれに決める。升目に〔自動〕の印と［置き直す］を付けた。"
  landed_in:
    - "backend/core/workbench/fit.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台の僅差の配置で、本人がノードに書いた語が論文の題・要点に現れても判定に使われず、スカラー・テンソルの論文が f(R) に入る

## 発見の観点

第 3 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r3/）。

## 解決の観点

最良から z が 0.35 以内の候補のうち、語が一致するものが 1 つだけならそれに決める。升目に〔自動〕の印と［置き直す］を付けた。

## 一般化

曖昧な近さの判定で、手元にある明示の手がかりを使わない（型 `extent-decided-by-proxy-signal`）。
