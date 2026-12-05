---
id: IK-1214
title: "教員が自分で足した関係が候補になり、確定すると足したときの理由が「記録なし」と出る"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "概念どうしの関係を足す"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [assignment]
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
    接続軸 information — 足したときの理由（reason）が確定の理由（review_note）へ運ばれなかった。統制軸 assignment — 足した本人の判断なのに、別の確定操作を要求していた。
generalization:
  level: repo_pattern
  general_form: "同じ人の同じ判断が 2 つの記録に割れ、前段の理由が後段に運ばれない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "T1 が関係を足したら候補になり、確定後「確定の理由: 記録なし」と出た。"
resolution:
  perspective: [carry_through]
  note: "POST /relations に confirm（画面の既定オン）を足し、本人の判断としてその場で確定（確定の理由 = 足したときの理由）。既存の行も、足した本人が理由なしで確定した場合は足したときの理由を確定の理由として表示する。"
  landed_in:
    - "backend/api/routes/library.py"
    - "frontend/public/js/admin.js"
  verification:
    methods: [guardrail]
    unverified:
      - "画面での目視（反映前）"
related: []
view_of: []
history: []
---

## 課題

教員が自分で足した関係が候補になり、確定すると足したときの理由が「記録なし」と出る。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1 が関係を足したら候補になり、確定後「確定の理由: 記録なし」と出た。

## 解決の観点

POST /relations に confirm（画面の既定オン）を足し、本人の判断としてその場で確定（確定の理由 = 足したときの理由）。既存の行も、足した本人が理由なしで確定した場合は足したときの理由を確定の理由として表示する。

## 一般化

同じ人の同じ判断が 2 つの記録に割れ、前段の理由が後段に運ばれない。
