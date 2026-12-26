---
id: IK-1492
title: "節の命令を使わない論文の走り込み見出し（「Introduction.—The …」）が本文の文に混ざり、主張の頭に付いた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "レター形式の TeX の論文でも、見出しと本文が分かれる"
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
    処理軸 input_handling — TeX の経路は section と paragraph の命令だけを見出しと読み、書体の命令で組んだ見出しを扱っていなかった。PDF の経路には同じ書式の判定が既にあった。
generalization:
  level: repo_pattern
  general_form: "同じ書式を扱う判定が片方の取り込み経路にだけあり、もう片方では素通りする"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection]
  note: "採否の要求の Current Span の頭を見た（seq 25317・25473・25797）。同じ論文のブロックに 5 つの見出しがあった。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    段落の頭が「短い見出し + 句点 + ダッシュ + 大文字か式」なら、見出しのブロックと本文に分ける。節は作らない（paragraph 命令と同じ扱い）。見出しが謝辞なら、次の見出しまでを後付けにする。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_structure_ik1486.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の原稿を取り込み直すこと（原本は手元に無く、要求の本文と最小の合成断片だけで確かめた。取り込み済みの教材は再取り込みまで変わらない）"
      - "句点の無い形（「Introduction—」）と、ダッシュの無い形（太字の後に本文が続く形）は対象外"
      - "レター形式の論文の謝辞がこの書式のとき、実物で後付けに移ること"
related: [IK-1444]
view_of: []
history: []
---

## 課題

「Results.—All results are based on …」が 1 つの文として主張になった。

## 発見の観点

span の頭の形で分類した（`data_inspection`）。

## 解決の観点

句点とダッシュが続く形は、普通の文の終わりには現れない。この形だけを見出しと読み、長いものは文のまま残す。

## 一般化

取り込みの経路が複数あるとき、書式の判定は経路ごとに欠ける。
