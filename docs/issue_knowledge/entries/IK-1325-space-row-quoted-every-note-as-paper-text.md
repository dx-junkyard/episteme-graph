---
id: IK-1325
title: "知識の空間の一覧で、線に添える文を出所によらず「」で囲み、解析の要約が論文の文に見えた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間の一覧の行に、結びつきの根拠の文を添える"
  layers: [frontend_admin_ui]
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
    接続軸 meaning — サーバの note は位置づけの逐語・手法の型の解析の要約・部品の名前の 3 系統だったが、画面は種別を受け取らずすべてを「」で囲んで引用に見せた（knowledge-space.js itemRow）。攻略の 2 つの文（何に阻まれたか・何を手放したか）は役の区別なく 1 本だけ出ていた。サーバが note_kind / notes[].kind_label / role_label を足したので、画面は種別と役を受けて書き分ける。処理・構造・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "出所の違う文を同じ見た目（引用符）で出すと、読み手は全部を原文の引用と読む"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report, data_inspection]
  note: "ペルソナ周回（第 1 周）で、手法の行の「」の中身が論文に無い英文（解析の要約）だと指摘され、開発 DB の method_step_kinds の根拠を読んで確かめた。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: "「」で囲むのは kind が論文の文のものだけ。解析の要約はサーバの kind_label を添えて地の文で出す。攻略の線は役ごとに 1 行。context_facts を行の下に出す。種別の日本語は JS に持たない。"
  principles: []
  landed_in:
    - "frontend/public/js/knowledge-space.js"
    - "frontend/public/css/knowledge-space.css"
    - "docs/manual/teacher/30-admin-knowledge-space.md"
    - "backend/tests/test_knowledge_space_ui_static.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "画面は担当 B のハーネス（開発 DB から組んだ本物の DTO をそのまま流す）で確かめた。開発スタックの実機（稼働中の API に担当 A のバックエンドを載せた状態）では未確認"
      - "数式（$…$）を含む根拠の文の描画は、ハーネスに数式の部品を載せていないので見ていない"
related: []
view_of: []
history: []
---

## 課題

一覧の行の下の「」に、論文の本文ではない英文（解析の要約）や部品の名前そのものが入っていた。攻略の型の行は「何に阻まれたか」「何を手放したか」が区別されなかった。

## 発見の観点

ペルソナの指摘を受け、開発 DB の根拠の出どころを読んだ。

## 解決の観点

出所の種別と役をサーバから受け、画面は「」を論文の文にだけ使う。

## 一般化

引用符は「原文そのもの」の約束。原文でない文を出すときは、出所の種別を言葉で添え、引用の見た目にしない。
