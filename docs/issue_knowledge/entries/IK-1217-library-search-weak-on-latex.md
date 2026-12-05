---
id: IK-1217
title: "ライブラリの検索が式・記号に弱い（空白の有無で外れ、\\Pi が \\pi に当たる）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "共通部品を式・記号で探す"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [meaning]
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
    処理軸 input_handling — 保存された式は字句を空白で区切った形なのに、検索語はそのまま ILIKE で照合した。接続軸 meaning — 大文字小文字を区別しない照合が LaTeX の命令（\\Pi と \\pi）の別を消した。
generalization:
  level: repo_pattern
  general_form: "保存側と検索側で正規化の規則が違い、照合の大文字小文字の扱いが記法の意味の区別を消す"
pattern: substring-match-false-positive
discovery:
  perspective: [symptom_report, reproduction]
  note: "S2 が検索語を変えて当たり外れを記録した。"
resolution:
  perspective: [canonical_source]
  note: "store.latex_search_pattern が検索語を骨格の字句区切りに通して空白・波括弧を落とし、保存側も同じく落として突き合わせる。命令を含む検索語は大文字小文字を区別する（LIKE）。"
  landed_in:
    - "backend/core/library/store.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "counterterm・成長率 など、名前に現れない語の検索（本件の対象外）"
related: []
view_of: []
history: []
---

## 課題

ライブラリの検索が式・記号に弱い（空白の有無で外れ、\\Pi が \\pi に当たる）。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

S2 が検索語を変えて当たり外れを記録した。

## 解決の観点

store.latex_search_pattern が検索語を骨格の字句区切りに通して空白・波括弧を落とし、保存側も同じく落として突き合わせる。命令を含む検索語は大文字小文字を区別する（LIKE）。

## 一般化

保存側と検索側で正規化の規則が違い、照合の大文字小文字の扱いが記法の意味の区別を消す。
