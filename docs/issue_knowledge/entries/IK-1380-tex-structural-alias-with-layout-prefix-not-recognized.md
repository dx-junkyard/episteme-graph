---
id: IK-1380
title: "式の環境の別名マクロに組版の命令（\\nopagebreak[3]）が付いていると別名と認められず、式が地の文に流れて積分・積の記号が剥がれた断片で LLM に渡った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "TeX の式を式として切り出し、LLM に崩れない式を渡す"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [information]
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
    処理軸 input_handling — 別名の置き換え先が「環境の印 1 つ」の形のときだけ別名と認める判定で、前に付く組版だけの命令を想定していなかった。接続軸 information — 式の中身が後段（役割判定・主張採否・要約）で失われた。構造・統制は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "構文の別名を認める判定が、意味を持たない付属の命令が前後に付いた形を想定しておらず、別名として扱われないまま下流で中身が落ちる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, symptom_report]
  note: "LLM 役の報告（seq 15009 ほか約 35 件）から実物の TeX と文書構造を突き合わせた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    別名の判定の前に組版だけの命令（nopagebreak・vspace など）を外す。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "既に取り込んだ 4 本の解析成果（作り直しは指揮者の判断）"
related: [IK-1381, IK-1382, IK-1383, IK-1384, IK-1385, IK-1386, IK-1387]
view_of: []
history: []
---

## 課題

式の環境の別名マクロに組版の命令（\\nopagebreak[3]）が付いていると別名と認められず、式が地の文に流れて積分・積の記号が剥がれた断片で LLM に渡った。

## 発見の観点

LLM 役の報告（seq 15009 ほか約 35 件）から実物の TeX と文書構造を突き合わせた。

## 解決の観点

別名の判定の前に組版だけの命令（nopagebreak・vspace など）を外す。 式が地の文に漏れたブロック 113 → 0、式ブロック 1102.3660: 8 → 172・1004.1780: 1 → 65（MinIO の原本で数えた）。

## 一般化

構文の別名を認める判定が、意味を持たない付属の命令が前後に付いた形を想定しておらず、別名として扱われないまま下流で中身が落ちる。
