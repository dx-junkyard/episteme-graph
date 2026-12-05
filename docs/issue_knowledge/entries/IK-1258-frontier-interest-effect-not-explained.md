---
id: IK-1258
title: "「この先を知りたい」を押した後に何が起きるか、なぜその領域には出ないかが画面に無い"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "地図の端への関心を、学習者の明示タップで k-匿名の集約として教員に届ける"
  layers: [corpus_roaming, frontend_learning_ui]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 wording — 押した結果はボタンのラベルが変わるだけで、記録の行き先（名前を出さない集約として教員へ・取り込みは教員の判断）と、ボタンが縁の信号のある領域にしか出ない規則が画面に無かった。仕組み（CR5 / CR6 / CR10）は正しく、言明が欠けていた。
generalization:
  level: general
  general_form: "記録が誰にどう届くかと、操作が現れる条件を、操作の場で言わない"
pattern: disclosure-not-declared
discovery:
  perspective: [symptom_report]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [explicit_contract]
  note: >-
    事実文の正本を corpus_view に 2 つ置いた（FACT_FRONTIER_WHERE = 出る条件、FACT_FRONTIER_RECORDED = 押した後）。landscape に frontier_note（端があるときだけ）、POST の応答に fact を返し、corpus-sea.js は素通しで描く。地図・論文リストは押しても変えない（CR5）。
  landed_in:
    - "backend/core/corpus_view.py"
    - "backend/api/routes/corpus.py"
    - "frontend/public/js/corpus-sea.js"
    - "backend/tests/test_corpus_roaming_api.py"
    - "docs/manual/student/02-student.md"
  verification:
    methods: [guardrail]
    unverified:
      - "稼働中の API・画面では未確認（再ビルドが必要）"
      - "統計推論の領域に縁が出ないこと自体は変えていない（縁は置けなかった主題の信号から決まる）"
related: []
view_of: []
history: []
---

## 課題

症状: 押しても「気になるに追加済み」に変わるだけで、何が起きたか分からない。統計推論の方向には押す場所が無い理由も分からない。

## 発見の観点

所見の画面の写し（symptom_report）。

## 解決の観点

出る条件と押した後の行き先を、サーバの事実文として宣言した（explicit_contract）。

## 一般化

記録を取る操作は、その場で記録の行き先を言う。
