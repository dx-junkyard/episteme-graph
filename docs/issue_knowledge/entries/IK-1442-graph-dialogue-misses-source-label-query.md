---
id: IK-1442
title: "グラフ全体の対話が、原稿のラベル名（「式 (simp)」）で問われた式を材料に入れられなかった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/graph_dialogue_review_design.md"
feature_context:
  realizing: "教員が原稿の式ラベルで式を指して尋ねても、グラフ全体の対話がその式を材料に答える"
  layers: [graph_review, graph_paper_layer]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 式の原稿でのラベル（TeX の \label 由来。equation_semantics の record の label）は解析成果にあったが、
    論文層の式 DTO に運ばれず、対話の材料選び（問いの語との一致）から届かなかった。構造軸は low の none（ラベルを持つ欄が DTO に
    無かったことを表現の欠落と見るか迷った）。
generalization:
  level: repo_pattern
  general_form: "利用者が使う呼び名（原稿のラベル）が解析成果にはあるのに、照合する段へ運ばれず、その呼び名で指した対象が見つからない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "LQG 周回（FINDINGS D3）: 教員が「式 (simp)」と尋ね、グラフ全体の対話がその式を材料に入れなかった。"
resolution:
  perspective: [carry_through]
  note: >-
    論文層の式に source_label（原稿でのラベル）を持たせ、graph_dialogue の式の材料選びで問いの語とラベルが一致したら材料に入れ、
    行に「原稿でのラベル: …」を添える。1 ターン 1 コールは不変。
    追記（2026-12-12）: 数字で始まる原稿のラベル（4dZBF）は問いの語の切り出し（英字で始まる語）で dZBF になり一致しなかった →
    graph_dialogue._label_named_in_query がラベルそのもの（と eq: などの接頭辞を外した形）を前後が英数字でない位置で探す。
  landed_in:
    - "backend/core/graph_paper_layer/builder.py"
    - "backend/core/deliberation/graph_dialogue.py"
    - "backend/tests/test_graph_dialogue_equations.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の LLM 応答（式 (simp) を名指しして答えるか）は確かめていない"
      - "PDF 経路の教材（原稿のラベルが無い）での振る舞い"
      - "記号だけのラベル・1 文字のラベル（当てない）"
related: [IK-1401]
view_of: []
history: []
---

## 課題

グラフ全体の対話が、原稿のラベル名（「式 (simp)」）で問われた式を材料に入れられなかった。

## 発見の観点

LQG 周回（FINDINGS D3）の症状報告。

## 解決の観点

原稿のラベルを論文層の式まで運び、問いの語との一致で材料に入れて行にラベルを添える。

## 一般化

利用者が使う呼び名が解析成果にはあるのに、照合する段へ運ばれず、その呼び名で指した対象が見つからない。

追記（2026-12-12）: 数字で始まるラベル（`4dZBF`）が語の切り出しで `dZBF` になり一致しなかった。`_label_named_in_query` がラベルそのものを語境界で探す。
