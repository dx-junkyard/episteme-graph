---
id: IK-1245
title: "グラフレビュー「論文の順」が「Define 番号なしの式」等の英語工程名・番号なし式のチップ数百個と DSL の内部識別子で読めない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "論文の順で章ごとに何を定義し何を導くかを見せる"
  layers: [graph_review, graph_paper_layer]
classification:
  axes:
    processing: [wording]
    structure: [representation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    A層が焼き込む英語の工程名+式 ID のラベルを読み時の ID 置換だけで表示していた。工程名は訳されず、印字番号の無い式は論文層の正本を通らず「番号なしの式」に落ちた。章の下に式の詳細ノードのチップを全部並べていた。
generalization:
  level: repo_pattern
  general_form: "生成側の内部表現（英語の工程名・式 ID・snake_case の識別子）を表示の正本として素通しにすると、利用者の画面が機械の語彙で埋まる"
pattern: projection-mistaken-for-source
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [canonical_source, representation_change]
  note: >-
    式の詳細ノードの表示名を route の読み時射影で日本語の工程名（element_vocab.OPERATION_LABELS）+ 論文層の式の呼び名（印字番号→定義する記号→本文先頭）に組み直す（全消費者が同じ component-graph DTO を通る 1 箇所）。論文の順は章の骨組み（工程ごとの対象の列）だけを既定で見せ、式と操作のチップは章ごとに畳む。主張の並び（claim チェーン）のノード・英語の合成主張・DSL の識別子は出さない。
  landed_in:
    - "backend/api/routes/theory_components.py"
    - "frontend/public/js/admin-graph-review.js"
    - "backend/tests/test_graph_paper_layer_api.py"
  verification:
    methods: [scratch_db, guardrail]
    unverified:
      - "画面の目視確認（Playwright での撮影）はしていない"
      - "主グラフのノードの theory_object が英語のまま残る（A層の主張本文）"
related: [IK-1207]
view_of: []
history: []
---

## 課題

グラフレビュー「論文の順」が「Define 番号なしの式」等の英語工程名・番号なし式のチップ数百個と DSL の内部識別子で読めない。A層が焼き込む英語の工程名+式 ID のラベルを読み時の ID 置換だけで表示していた。工程名は訳されず、印字番号の無い式は論文層の正本を通らず「番号なしの式」に落ちた。章の下に式の詳細ノードのチップを全部並べていた。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

式の詳細ノードの表示名を route の読み時射影で日本語の工程名（element_vocab.OPERATION_LABELS）+ 論文層の式の呼び名（印字番号→定義する記号→本文先頭）に組み直す（全消費者が同じ component-graph DTO を通る 1 箇所）。論文の順は章の骨組み（工程ごとの対象の列）だけを既定で見せ、式と操作のチップは章ごとに畳む。主張の並び（claim チェーン）のノード・英語の合成主張・DSL の識別子は出さない。

## 一般化

生成側の内部表現（英語の工程名・式 ID・snake_case の識別子）を表示の正本として素通しにすると、利用者の画面が機械の語彙で埋まる
