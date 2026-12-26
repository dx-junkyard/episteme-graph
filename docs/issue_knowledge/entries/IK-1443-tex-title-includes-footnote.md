---
id: IK-1443
title: "TeX の題に脚注（\\footnote{Lectures given at …}）が混ざり、題が「…（脚注: …）」になって一覧・読む順・議論の見出しで読めなかった"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ論文の題が、一覧・紹介の枠・議論の見出しでそのまま読める"
  layers: [pipeline_a]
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
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 題（短い見出し）と脚注（題に付いた注記）は別の情報なのに、本文と同じ脚注の書き出し（「（脚注: …）」）で
    題の文字列に畳まれ、題の欄が注記を区別して表せなかった。処理軸は medium の none（脚注の書き出し自体は本文では仕様どおり）。
generalization:
  level: repo_pattern
  general_form: "本文向けの変換（注記の書き出し）を見出し向けの欄にもそのまま通し、見出しに注記が混ざって読めなくなる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "LQG 周回 第 4 周（STATE.md 2026-12-12）: 講義録の題が脚注つきで一覧・紹介の枠・議論の見出しに出た。"
resolution:
  perspective: [representation_change]
  note: >-
    tex_archive._clean_title が題から脚注を外す（_split_footnote_markers）。本文の脚注の扱いは不変。既存の取り込みの題は変えない
    （新しい取り込みから）。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_title_footnote.py"
  verification:
    methods: [guardrail]
    unverified:
      - "既存の教材の題（再取り込みまで脚注つきのまま）"
      - "独自の命令で書かれた題の注記（2026-12-26 の追補で外すのは thanks・thanksref・tnoteref・altaffiliation・email）"
related: [IK-1453]
view_of: []
history: []
---

## 課題

TeX の `\title{…\footnote{…}}` の脚注が題に混ざり、題が「…（脚注: …）」になって一覧・読む順・議論の見出しで読めなかった。

## 発見の観点

LQG 周回 第 4 周の症状報告。

## 解決の観点

題を組む段（`_clean_title`）で脚注を外す。本文の脚注の書き出しは変えない。

## 一般化

本文向けの変換を見出し向けの欄にも通し、見出しに注記が混ざる。

## 2026-12-26 の追補（`\thanks`）

未確認としていた `\thanks` を合成の TeX で確かめると、注の本文が題に直結して残っていた（「A title」+「Work supported by X」）。`\footnote` と
`\footnotemark` は題から外れていた。`\thanks` は平文にする段で中身だけが残り、脚注のような印が付かないので、後からは見分けられない。
題を平文にする前に、注の命令を引数ごと外すようにした（著者欄で使っている括弧の対応読みを共用。注を外すと題が空になるときは元の文を使う）。
実物の原稿の取り込み直しはしていない。
