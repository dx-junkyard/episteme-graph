---
id: IK-1280
title: "作業台の 2 軸の升目で、片方の軸ではみ出した論文が升目から消え、最良と次点がほぼ同じ論文が最良のノードへ押し込まれて偽の空きが出る"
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
    structure: [representation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 軸の中で最良の z を選ぶとき次点との差を見ておらず、決めきれない論文を押し込んでいた。構造軸 representation — 升目が両方の軸で置けた論文しか表さなかった。
generalization:
  level: general
  general_form: "判定の確からしさを捨てて最良の 1 つに丸め、表示が片側の欠けた行を落とす"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [reproduction]
  note: "goal_loop 第 2 周の学生ペルソナ（S2・S3）が、是正を反映した実機で使って見つけた。"
resolution:
  perspective: [single_point_fix]
  note: "最良と次点の差が 0.15 未満なら、その軸でははみ出しにする。升目に「未定」の行と列を足し、空きのマスは「自動の配置では」と書く。"
  landed_in:
    - "backend/core/workbench/fit.py"
    - "backend/core/workbench/schema.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台の 2 軸の升目で、片方の軸ではみ出した論文が升目から消え、最良と次点がほぼ同じ論文が最良のノードへ押し込まれて偽の空きが出る

## 発見の観点

第 2 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r2/）。

## 解決の観点

最良と次点の差が 0.15 未満なら、その軸でははみ出しにする。升目に「未定」の行と列を足し、空きのマスは「自動の配置では」と書く。

## 一般化

判定の確からしさを捨てて最良の 1 つに丸め、表示が片側の欠けた行を落とす（型 `extent-decided-by-proxy-signal`）。
