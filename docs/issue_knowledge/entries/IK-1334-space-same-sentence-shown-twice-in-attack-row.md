---
id: IK-1334
title: "知識の空間で、同じ文が「何に阻まれたか」「何を手放したか」に 2 行で出て、大文字小文字だけ違う同じ文も 2 行並んだ"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — 線に添える文の重複の判定が辞書の完全一致（note not in notes）だけで、空白・大文字小文字・末尾の句点だけ違う文を別の文として足していた。攻略の読み取りは妨げと手放したものの主張が同じ文（または同じ段落の逐語）に当たると、役ごとに同じ文を 2 行出していた。構造・接続・統制は見たが要素なし。
generalization:
  level: general
  general_form: "重複の判定を表記の完全一致だけで行うと、表記ゆれの同じ文が別物として並ぶ"
pattern: substring-match-false-positive
discovery:
  perspective: [symptom_report, data_inspection]
  note: "第 2 周の再演（P1 N4・P2 N7・P3 N2）で、同じ文が 2 行並ぶ行を指摘された。"
resolution:
  perspective: [single_point_fix]
  note: "注記の同一性の鍵 schema.note_identity（NFKC・空白・casefold・末尾の句点）で畳む。妨げと手放したものが同じ文なら「何に阻まれたか・何を手放したか（同じ文 / 同じ段落）」の 1 行にする。手放すものの型が「何も手放さない」なら「何を手放したか」と言わない。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/sources.py"
    - "backend/core/knowledge_space/builder.py"
    - "backend/core/knowledge_space/schema.py"
    - "backend/tests/test_knowledge_space_wave2.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "既存の画面（攻略の型のカード・比較）の同じ畳み方は担当 Y の持ち場で、言い方の一致はこちらでは確かめていない"
related: []
view_of: []
history: []
---

## 課題

同じ文が役ごと・表記ゆれごとに重複した。

## 発見の観点

第 2 周の再演（P1 N4・P2 N7・P3 N2）で、同じ文が 2 行並ぶ行を指摘された。

## 解決の観点

同一性の鍵を 1 つにして畳み、役の名前で同じ文だと言う。

## 一般化

重複の判定は、比べる前に表記を揃える。
