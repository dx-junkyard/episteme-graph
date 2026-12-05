---
id: IK-1314
title: "知識の空間が、同じ論文の 2 つの取り込みを同じ題の 2 本として見せ、濃さも 2 本と数えた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先までたどる面）"
  layers: [graph_review, knowledge_objects]
classification:
  axes:
    processing: [none]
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
    接続軸 meaning — document（取り込み）と論文を同じものとして数えた。題の見分け（workbench/titles.py）と同じ論文の判定（document_refs.representative_document_ids）の正本は在ったが、空間は呼んでいなかった。ほかの軸は見たが要素なし。
generalization:
  level: general
  general_form: "取り込みの単位で数えると、同じ対象の別の取り込みが別の対象として数えられ、段の表示が事実とずれる"
pattern: available-but-unwired
discovery:
  perspective: [reproduction, data_inspection]
  note: "ペルソナ全員が同じ題の論文 2 本を見た。DB で題の重複がこの 1 組だけで、ファイル名も同一と確かめた。"
resolution:
  perspective: [canonical_source]
  note: "論文の点の題は workbench/titles.display_titles（重なるときだけ形式と取り込み日を添える）、濃さは document_refs.representative_document_ids の代表で数える。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/sources.py"
    - "backend/core/knowledge_space/builder.py"
    - "backend/tests/test_knowledge_space_core.py"
  verification:
    methods: [guardrail]
    unverified:
      - "設計書 §12.2 の「PDF 版と TeX 版は別々に数える」の改め（追補は指揮役）"
      - "画面での見た目は未確認"
related: []
view_of: []
history: []
---

## 課題

知識の空間で、同じ題の論文の点が 2 つ並び、片方を開くと別の教員の取り込みだった。部品の濃さが「別の論文 2 本以上に現れる」になっていた。

## 発見の観点

ペルソナ全員が同じ題の論文 2 本を見た。DB で題の重複がこの 1 組だけで、ファイル名も同一と確かめた。

## 解決の観点

論文の点の題は workbench/titles.display_titles（重なるときだけ形式と取り込み日を添える）、濃さは document_refs.representative_document_ids の代表で数える。

## 一般化

数える単位（論文）と保存の単位（取り込み）が違う所では、既存の同一性の判定を呼んでから数える。
