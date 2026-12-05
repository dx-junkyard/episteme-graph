---
id: IK-1335
title: "TeX の取り込みで、マクロの \\ensuremath を外すと直前の制御語と英字が詰まり（\\leq\\kmax → \\leqk_{\\rm UV}）、数式が描けなくなる"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-05
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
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
    処理軸 logic — tex_archive._expand_simple_macros は展開結果が英字で始まるときだけ前の制御語との間に空白を残すが、展開結果が \\ensuremath{…} で始まると空白を入れず、その後の _unwrap_ensuremath が波括弧を外して \\leq と k が詰まる。論文 2611.03556 の原文は $k\\leq\\kmax$（\\newcommand{\\kmax}{\\ensuremath{k_{\\rm UV}}}）。チャンク・主張・逐語の全部が \\leqk の形で保存され、画面は KaTeX が描けず生の文字を出す。構造・接続・統制は見たが要素なし。
generalization:
  level: general
  general_form: "マクロ展開で包みを外す段が、外した後の字句の境界を守らないと、別の制御語ができる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, trace_walk]
  note: "第 2 周の再演（P1 N6）の k\\leqk_UV を、開発 DB のチャンク → MinIO の元の TeX → _expand_simple_macros の再現まで辿った。"
resolution:
  perspective: [single_point_fix]
  note: "_unwrap_ensuremath で、包みを外した継ぎ目の直前が制御語で終わり、後ろが英字で始まるときに空白を残す。保存済みの文（チャンク・主張・逐語）は再解析まで元のまま。表示側での推測の補修はしない（逐語を書き換えることになる）。"
  principles: []
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_latex_display.py"
  verification:
    methods: [guardrail]
    unverified:
      - "当の論文の再解析はしていない（保存済みの文は元のまま）"
related: []
view_of: []
history: []
---

## 課題

数式の空白が落ちて描けない。原因は TeX 取り込みのマクロ展開。

## 発見の観点

第 2 周の再演（P1 N6）の k\\leqk_UV を、開発 DB のチャンク → MinIO の元の TeX → _expand_simple_macros の再現まで辿った。

## 解決の観点

未解決。取り込み側の 1 箇所で境界を守り、対象の論文を再解析する。

## 一般化

包みを外す変換は、外した後の字句の境界を検査する。
