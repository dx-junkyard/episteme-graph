---
id: IK-1283
title: "作業台で論文の題としてファイル名が出て、同じ論文の別の取り込みが見分けられない 2 行になる"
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
    構造軸 representation — 題の解決が documents.title→filename の COALESCE だけで、arXiv の写しと別取り込みの区別を持たなかった。
generalization:
  level: general
  general_form: "表示名の解決が 1 列の値だけに頼り、同名や欠損を区別できない"
pattern: same-name-different-referents
discovery:
  perspective: [reproduction]
  note: "goal_loop 第 2 周の学生ペルソナ（S2・S3）が、是正を反映した実機で使って見つけた。"
resolution:
  perspective: [single_point_fix]
  note: "titles.py を正本にした。題がファイル名なら arXiv のメタデータの写しの題を使い、同じ題の論文には形式と取り込み日を添える。_document_titles と論文一覧がここを通る。"
  landed_in:
    - "backend/core/workbench/titles.py"
    - "backend/api/routes/workbench.py"
  verification:
    methods: [guardrail]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台で論文の題としてファイル名が出て、同じ論文の別の取り込みが見分けられない 2 行になる

## 発見の観点

第 2 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r2/）。

## 解決の観点

titles.py を正本にした。題がファイル名なら arXiv のメタデータの写しの題を使い、同じ題の論文には形式と取り込み日を添える。_document_titles と論文一覧がここを通る。

## 一般化

表示名の解決が 1 列の値だけに頼り、同名や欠損を区別できない（型 `same-name-different-referents`）。
