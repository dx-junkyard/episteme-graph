---
id: IK-1211
title: "共通部品 × 論文を一望する材料が無く、装置模型と理論の部品が同じ一覧に混ざる"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "論文群に共通の道具立てを一望して説明の材料にする"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 aggregation — 部品と論文の結び付きは行として揃っているのに、それを部品 × 論文に集約する読み手が無く、エントリ一覧は種類・状態を混ぜた名前の羅列だった。
generalization:
  level: repo_pattern
  general_form: "行は揃っているのに、横断して読む集約の面が無い"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "T1 が物語 4（5 分で共通の道具立てを説明）を果たせなかった。"
resolution:
  perspective: [first_class_state]
  note: "GET /api/admin/library/overview（理論の部品と装置模型を分け、行内に現れる論文の題を列挙・数は出さない）と一望の画面を足した。"
  landed_in:
    - "backend/api/routes/library.py"
    - "frontend/public/js/admin-library-tools.js"
    - "frontend/public/admin.html"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "画面での目視（反映前）"
      - "ゼミ資料として使えるかの利用者評価"
related: []
view_of: []
history: []
---

## 課題

共通部品 × 論文を一望する材料が無く、装置模型と理論の部品が同じ一覧に混ざる。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1 が物語 4（5 分で共通の道具立てを説明）を果たせなかった。

## 解決の観点

GET /api/admin/library/overview（理論の部品と装置模型を分け、行内に現れる論文の題を列挙・数は出さない）と一望の画面を足した。

## 一般化

行は揃っているのに、横断して読む集約の面が無い。
