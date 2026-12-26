---
id: IK-1488
title: "式の環境の後ろに書かれた句点が次の段落の頭に付き「. Thus, …」で始まるブロックになった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ本文のブロックが、文の頭から始まる"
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
    処理軸 input_handling — 式の環境の終わりで本文を切るとき、環境の外に書かれた前の文の句点を扱っていなかった。句読点だけの断片は外していたが、後ろに文が続く形は対象外だった。
generalization:
  level: repo_pattern
  general_form: "区切りの位置で機械的に切り、区切りの直後に残った前の要素の終わりの字を、次の要素の頭に付ける"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection, reproduction]
  note: "1305.3463 の tex_b112（seq 25364）。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    式の直後の段落の頭にある句読点 1 字を外し、外した字を raw.detached_equation_punctuation に残す。小数（.5）と省略記号は外さない。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_structure_ik1486.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の原稿を取り込み直すこと（原本は手元に無く、要求の本文と最小の合成断片だけで確かめた。取り込み済みの教材は再取り込みまで変わらない）"
related: [IK-1489, IK-0696]
view_of: []
history: []
---

## 課題

式の後ろの「. Thus, the ML estimator …」が、句点から始まる段落として役割の判定に渡った。

## 発見の観点

要求のブロックの頭の字を全件見た（`data_inspection`）。

## 解決の観点

字を消さず、前の式のものとして印を残した。

## 一般化

区切りで切るときは、区切りの両側に残る字がどちらのものかを決める。
