---
id: IK-1210
title: "確定した共通部品・候補から、論文のどの章・式に現れるかへ辿れない"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "共通部品が論文のどこに現れるかを一覧し、論文の該当箇所へ移る"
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
    接続軸 information — 同一性リンクは論文・式の ID を持ち、論文層は式 → 章を解決できるのに、ライブラリの一覧はその所在を受け取らず部品名と論文名だけを出していた。
generalization:
  level: repo_pattern
  general_form: "辿り先を解決できる材料が隣の層にあるのに、一覧の面へ渡されず、利用者は別の画面を手で辿るしかない"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report, trace_walk]
  note: "教師ペルソナ T1 が確定した部品から論文の該当箇所へ移ろうとして止まった。"
resolution:
  perspective: [carry_through]
  note: "core/library/locations.py が knowledge_*_live と document_structure の 1 stage だけで章（論文層 _PaperIndex.resolve_section と同じ規則）と印字番号を引き、候補カードと詳細の各行に所在の一文とグラフレビューの入口を足した。"
  landed_in:
    - "backend/core/library/locations.py"
    - "backend/api/routes/library.py"
    - "frontend/public/js/admin-library-tools.js"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "画面での目視（反映前）"
      - "論文の順・式への焦点合わせ（GraphReview に公開口が無く、グラフレビューを開くところまで）"
related: []
view_of: []
history: []
---

## 課題

確定した共通部品・候補から、論文のどの章・式に現れるかへ辿れない。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

教師ペルソナ T1 が確定した部品から論文の該当箇所へ移ろうとして止まった。

## 解決の観点

core/library/locations.py が knowledge_*_live と document_structure の 1 stage だけで章（論文層 _PaperIndex.resolve_section と同じ規則）と印字番号を引き、候補カードと詳細の各行に所在の一文とグラフレビューの入口を足した。

## 一般化

辿り先を解決できる材料が隣の層にあるのに、一覧の面へ渡されず、利用者は別の画面を手で辿るしかない。
