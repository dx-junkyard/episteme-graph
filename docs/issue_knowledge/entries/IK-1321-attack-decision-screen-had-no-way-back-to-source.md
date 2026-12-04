---
id: IK-1321
title: "攻略の読み取りを確定する画面に、論文の逐語と在りかへ戻る道が無かった（主張の文は解析の書き換えだった）"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "グラフレビューの「この論文の攻略」で、候補を原文と照らしてから確定する"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [review]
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
    接続軸 information — 主張の行は在りか（ブロック・文の範囲・章）を持ち、論文の逐語は knowledge_evidence に在るのに、読み取りの DTO は
    主張の文（解析の書き換え）だけを運んでいた。統制軸 review — 確定（人の判断）の画面に、判断の根拠へ戻る手段が無かった。
    処理・構造の軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "人に確定を求める画面が、確定の対象の根拠（原文・在りか）を運ばず、判断のために別の画面や API へ降りさせる"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report, trace_walk]
  note: "P5（全部読む教員）が W層の概要 API から evidence をたどってようやく原文を読めた。主張の source_scope と knowledge_evidence の span が一致することを DB で確かめた。"
resolution:
  perspective: [carry_through]
  note: >-
    主張の在りか（block_id・span_id の範囲・section_id）から、同じブロックで範囲が完全に一致する文、無ければ範囲を含む段落を逐語で選ぶ
    （どれも無ければ出さない＝推測しない）。候補・筋の行の主張の下に「原文（その文 / その文を含む段落）」の折りたたみと、論文の順の
    その章へ送るボタンを置いた。確定の理由は任意の 1 行で、既存の PATCH の reason を監査の記録にだけ残す（行の列は増やさない）。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/derive.py"
    - "backend/core/attack_patterns/schema.py"
    - "backend/api/routes/attack_patterns.py"
    - "frontend/public/js/admin-graph-review.js"
    - "docs/manual/teacher/26-admin-graph-review.md"
  verification:
    methods: [guardrail]
    unverified:
      - "span_id が範囲の形でない主張（span_001 など）は段落だけになる。段落の割合は実データで数えていない"
      - "実機の画面での章への送りは確かめていない"
related: [IK-1315]
view_of: []
history: []
---

## 課題

「この論文の攻略」の候補の行には主張の文（多くは解析の書き換え）だけが並び、論文の原文と章へ戻る道が無かった。確定の理由も残せなかった。

## 発見の観点

確定する教員の手順を、根拠を開くところまで辿った。

## 解決の観点

在りかから論文の逐語を決定論で選んで同じ行に運び、章へ送る。理由は既存の受け口で監査に残す。

## 一般化

確定の画面は、確定の対象と一緒にその根拠への道を運ぶ。根拠が引けないときは推測で埋めず、出さない。
