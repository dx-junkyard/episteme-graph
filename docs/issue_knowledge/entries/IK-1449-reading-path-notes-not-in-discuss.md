---
id: IK-1449
title: "指導者が読む順に書いた注記（後の研究による訂正など）が読む順の一覧の中でしか読めず、論文を別の入口から開いた議論では見えず、AI にも渡っていなかった"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/features/reading_path_design.md"
feature_context:
  realizing: "指導者が論文について書いた注記が、どの入口から開いたその論文の議論でも、出どころを分けて見え、AI の応答にも反映される"
  layers: [discuss, frontend_learning_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 読む順の項目の注記は読む順の一覧の DTO にだけ載り、同じ論文の議論の開幕 DTO と議論のプロンプトへは
    運ばれていなかった。注記の行も読み手の権限も揃っていたので、表現と処理の不良ではなく、面への配線が無かった。
generalization:
  level: repo_pattern
  general_form: "ある面で書かれた対象への注記が、その面の一覧にだけ配線され、同じ対象を別の入口から開いた面と AI の文脈には届かない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "LQG 周回 C3: 論文の海から開いた論文の議論で、指導者が読む順に書いた「この値は後の論文で数え直された」が見えず、AI も触れなかった。"
resolution:
  perspective: [carry_through]
  note: >-
    core/reading_paths/notes.py（RP-N1〜N3）が本人に宛てられた読む順のうち当の論文の項目の注記を集め、document 直付けの議論の開幕 DTO に
    reading_path_notes、議論の system 末尾に出どころを分けた区画として足す。discuss.js の renderReadingPathNotesSection が区画を描く。
  landed_in:
    - "backend/core/reading_paths/notes.py"
    - "backend/api/routes/learning.py"
    - "frontend/public/js/discuss.js"
    - "backend/tests/test_reading_path_notes.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "AI が実際の対話で注記に触れるか（開幕 API の実応答と単体テストだけ）"
      - "コース配下の議論（注記を出していない）"
related: [IK-1441]
view_of: []
history: []
---

## 課題

指導者が読む順に書いた注記が、読む順の一覧の中でしか読めず、論文を別の入口から開いた議論では見えず、AI にも渡っていなかった。

## 発見の観点

LQG 周回（C3）の症状報告。

## 解決の観点

本人に宛てられた読む順のうち当の論文の項目の注記を、議論の開幕 DTO と議論のプロンプトへ運ぶ（出どころは指導者の注記と明示・保存なし・LLM 0 回）。
開幕 API の実応答に `reading_path_notes` が載ることを確かめた。

## 一般化

対象への注記を一覧の面にだけ配線すると、同じ対象を別の入口から開いた面と AI の文脈には届かない。
