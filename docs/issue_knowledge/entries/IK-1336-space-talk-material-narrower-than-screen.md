---
id: IK-1336
title: "知識の空間の対話の材料が画面より狭く、AI が画面に出ている文・状態・論文を「無い」「切れていて言えない」と答えた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [graph_review]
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
    接続軸 information — 対話の候補は近傍 DTO（画面用に注記を 160 字で切ったもの）から作り、さらに 120 字で切っていた。行の状態（確定 / 候補 / 推定）・文脈の事実・注記の無い事実は渡さず、通ってきた論文に現れるか・同じ分野の論文（2 つ先）も材料に無かった。画面に見えている情報が AI の段で落ちる。処理・構造・統制は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "画面用に切り詰めた投影を AI の材料に流用すると、画面にある情報を AI が知らない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "第 2 周の再演（P4 #1・#2・N5・P3 N4・P1 N3）で、対話が画面の行を数え違え、先に読む論文を答えられなかった。"
resolution:
  perspective: [carry_through]
  note: "build_neighborhood に note_limit を足し、対話は 400 字で受ける。候補に状態・文脈の事実・注記の無い事実・通ってきた直近の論文に現れるか（索引から決定論）を添え、中心か出発点が論文なら同じ分野の論文を 8 本まで足す（候補の上限 16 → 24）。指示に原文を確かめる場所と、名前の一致だけの候補の言い方を固定で入れる。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/talk.py"
    - "backend/core/knowledge_space/builder.py"
    - "backend/core/knowledge_space/schema.py"
    - "frontend/public/js/knowledge-space.js"
    - "backend/tests/test_knowledge_space_wave2.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実際の LLM の応答は呼んでいない（外部 API を呼ばない規律）。材料に入ることだけを確かめた"
related: []
view_of: []
history: []
---

## 課題

対話が画面と違う材料で答えた。

## 発見の観点

第 2 周の再演（P4 #1・#2・N5・P3 N4・P1 N3）で、対話が画面の行を数え違え、先に読む論文を答えられなかった。

## 解決の観点

画面の投影ではなく索引から、画面と同じ情報を切らずに渡す。

## 一般化

AI の材料は画面の写しではなく、画面と同じ正本から組む。
