---
id: IK-1285
title: "議論で「閲覧できる周辺資料まで」を選んでも、直前の引用の段が開いた論文を焦点に戻し、他の論文の出典が全部落ちる"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/focus_document_design.md"
feature_context:
  realizing: "論文との議論で、学習者が範囲を広げて別の論文の扱いを尋ねる"
  layers: [discuss, corpus_roaming, rag_chat]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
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
    接続軸 condition — 学習者が明示した all_visible は FD-note 1 で①段（明示）にだけ伝わり、③段（直前の引用）と FD3 の除外には伝わらなかった。開いた論文が焦点に戻り、焦点の外の行は焦点内の最良より厳密に高いものしか残らなかった。
generalization:
  level: general
  general_form: "本人が明示した広い範囲が段の一部にしか伝わらず、別の段が黙って範囲を狭める"
pattern: condition-not-propagated
discovery:
  perspective: [symptom_report, trace_walk]
  note: "学生ペルソナ S3 の第 2 周の所見（出典 4 件がすべて開いた論文）を、焦点の段と prefer_focus の除外をたどって確かめた。"
resolution:
  perspective: [carry_through, guardrail_fix]
  note: "resolve_focus_document に learner_widened_scope を足し、FocusDocument.widened を prefer_focus まで運ぶ。widened のときは除外せず、焦点の外の採用できる行を最低 1 件残す。"
  landed_in:
    - "backend/core/focus_document.py"
    - "backend/api/routes/learning.py"
    - "backend/tests/test_focus_document_widened.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の再質問（LLM・埋め込みを新たに呼ぶ確認はしていない）"
      - "採用の判定（LLM）が他の論文の行を採用しない場合は、焦点の外の行が残らない"
related: []
view_of: []
history: []
---

## 課題

範囲を広げて「別の論文では」と聞いても、出典が開いた論文だけになった。

## 発見の観点

焦点の段と FD3 の除外をたどった（symptom_report / trace_walk）。

## 解決の観点

本人の明示を除外の段まで運んだ（carry_through）。

## 一般化

本人が明示した範囲は、範囲に触れる全ての段に運ぶ。
