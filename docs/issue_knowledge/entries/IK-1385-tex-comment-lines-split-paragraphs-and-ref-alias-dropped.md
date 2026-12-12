---
id: IK-1385
title: "コメントだけの行が空行になって段落が割れ（The sum / 脚注 / is over …）、参照の別名 \\eq{x} が地の文で消えてラベル名が残った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "TeX の段落と参照を原本どおりに読む"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — コメントの除去が改行を残し（TeX は改行も食べる）、地の文では引数つきマクロを展開しなかった。ほかの軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "入力言語の字句規則（行末の扱い）を実装が一部しか再現しない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, data_inspection]
  note: "seq 15371（gives rise to gauge.）・15478（The sum）。"
resolution:
  perspective: [single_point_fix]
  note: >-
    コメントは行末の改行まで外す（次の行が空行なら残す）。参照だけを置き換え先に持つ別名は本文の段で開く。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "\\\\% の扱いは従来どおり（行送りの後のコメントを百分率と読む）"
related: [IK-1380, IK-1381, IK-1382, IK-1383, IK-1384, IK-1386, IK-1387]
view_of: []
history: []
---

## 課題

コメントだけの行が空行になって段落が割れ（The sum / 脚注 / is over …）、参照の別名 \\eq{x} が地の文で消えてラベル名が残った。

## 発見の観点

seq 15371（gives rise to gauge.）・15478（The sum）。

## 解決の観点

コメントは行末の改行まで外す（次の行が空行なら残す）。参照だけを置き換え先に持つ別名は本文の段で開く。 2104.04394 の文の切れ端 11 ブロックが元の段落に戻った。

## 一般化

入力言語の字句規則（行末の扱い）を実装が一部しか再現しない。
