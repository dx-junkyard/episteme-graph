---
id: IK-1489
title: "PDF の式番号の割れ残り（「(79)」「(101」「) Therefore」）が本文の段落として扱われ、役割の判定にかけられた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "PDF から取り込んだ論文の役割の判定が、本文の文だけを対象にする"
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
    処理軸 input_handling — GROBID が式番号を式から切り離して段落（p）に出した形を、パーサが中身を見ずに本文の段落にしていた。IK-1474 の是正は式の候補の側だけで、段落の側には届いていなかった。
generalization:
  level: repo_pattern
  general_form: "外部の読み取り器の種別をそのまま信じ、中身の無い断片を本文として後段の母集合に入れる"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection]
  note: "gr-qc/9505006 のブロックで、番号だけの段落と「) 」で始まる段落を全件挙げた（seq 25049・25057・25061 など）。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    括弧の付いた番号だけ、または括弧と句読点だけの段落は、理由（raw.equation_number_fragment）を付けて非本文の型で残す。式の直後の段落の頭に残った閉じ括弧・句点は外し、外した字を残す。括弧の無い数字だけの段落は番号と言い切れないので本文のまま。
  landed_in:
    - "src/episteme_graph/agents/document_structure/grobid_parser.py"
    - "src/tests/agents/document_structure/test_grobid_structure_recovery.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の PDF を取り込み直すこと（手元に無い）"
      - "式番号が式から切り離されること自体（GROBID の出力）は直していない。番号を式へ結び直すこともしていない"
      - "「(12) So we may hope …」のように番号の後ろに文が続く段落は、箇条の番号と分けられないので残る"
      - "GROBID を通らない PDF の経路"
related: [IK-1474, IK-1488]
view_of: []
history: []
---

## 課題

式番号だけの段落が 1 件の本文として役割の判定に渡り、応答では unknown になっていた。

## 発見の観点

ブロックの本文を短い順に見た（`data_inspection`）。

## 解決の観点

落とさずに型と理由で外した。番号を前後どちらの式に結ぶかは推測になるので決めない。

## 一般化

同じ断片は、式の側と段落の側の両方から入ってくる。片側だけを塞いでも残る。
