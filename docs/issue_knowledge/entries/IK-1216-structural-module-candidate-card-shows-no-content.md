---
id: IK-1216
title: "理論モジュールの構造一致の候補カードに、両モジュールの中身（工程・式）が無く判断できない"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "構造の一致の候補を確かめる"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    接続軸 information — knowledge_theory_modules_live に工程・受け取る式・生む式があるのに、候補カードはモジュールのラベル 1 行しか受け取らなかった。
generalization:
  level: repo_pattern
  general_form: "判断の材料が保存されているのに、判断する面へ運ばれない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "T1 が「定義・結果を導出の構造」を中身が読めず見送った。"
resolution:
  perspective: [carry_through]
  note: "identity-candidates の理論モジュールの行に module_view（工程・理論対象・受け取る式・生む式。式は論文層の表示の正本で描く）を足し、カードに並べた。"
  landed_in:
    - "backend/api/routes/library.py"
    - "frontend/public/js/admin-library-tools.js"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "画面での目視（反映前）"
related: []
view_of: []
history: []
---

## 課題

理論モジュールの構造一致の候補カードに、両モジュールの中身（工程・式）が無く判断できない。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1 が「定義・結果を導出の構造」を中身が読めず見送った。

## 解決の観点

identity-candidates の理論モジュールの行に module_view（工程・理論対象・受け取る式・生む式。式は論文層の表示の正本で描く）を足し、カードに並べた。

## 一般化

判断の材料が保存されているのに、判断する面へ運ばれない。
