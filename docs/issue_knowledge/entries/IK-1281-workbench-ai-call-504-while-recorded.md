---
id: IK-1281
title: "作業台の反例・対立する枠が nginx の待ち時間 120s を超えて 504 を返すのに、裏では記帳され、画面は失敗と見せる"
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
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [budget]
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
    接続軸 contract — 中継の待ち時間（全 location 120s）が、AI の呼び出しの所要時間を見込んでいなかった。統制軸 budget。
generalization:
  level: general
  general_form: "中継の待ち時間切れを処理の失敗として描く"
pattern: failure-reported-as-success
discovery:
  perspective: [reproduction]
  note: "goal_loop 第 2 周の学生ペルソナ（S2・S3）が、是正を反映した実機で使って見つけた。"
resolution:
  perspective: [single_point_fix]
  note: "/api/me/workbench/ の location を 300s に延ばし（取り込みの上限も 150m に）、画面は 504 を「時間がかかっています。更新で確かめられます」と出す。"
  landed_in:
    - "frontend/nginx.conf"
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

作業台の反例・対立する枠が nginx の待ち時間 120s を超えて 504 を返すのに、裏では記帳され、画面は失敗と見せる

## 発見の観点

第 2 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r2/）。

## 解決の観点

/api/me/workbench/ の location を 300s に延ばし（取り込みの上限も 150m に）、画面は 504 を「時間がかかっています。更新で確かめられます」と出す。

## 一般化

中継の待ち時間切れを処理の失敗として描く（型 `failure-reported-as-success`）。
