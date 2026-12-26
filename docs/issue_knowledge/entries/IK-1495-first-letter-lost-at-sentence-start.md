---
id: IK-1495
title: "1305.3463 の段落の途中で「We conclude」が「e conclude」になっていた"
status: open
recorded_at: 2026-12-26
resolved_at: null
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ本文に、原稿の字がすべて残る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [unknown]
    governance: [none]
  axis_confidence:
    processing: low
    structure: medium
    connection: low
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 原稿の誤記か、頭の 1 字だけを引数に取る書き方の読み落とし。原稿の該当の行（here. の直後）を見れば確定する。頭の字を太字・色・飾り文字の命令でくくる書き方と、改行・字下げの命令を 20 通りほど試したが、自然な書き方では字は落ちなかった。落ちたのは、色の命令の後ろの字を波括弧でくくらない書き方だけだった。
generalization:
  level: instance
  general_form: "読み取りの出力に欠けた字があるが、原稿の誤記か読み落としかを区別できない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, reproduction]
  note: "seq 25427 の tex_b222。同じ論文のほかのブロックに、文の頭の字が欠けた箇所は無かった。"
resolution:
  perspective: [pending]
  note: >-
    原稿が手元に無く、原因を確かめられない。推測では直さない。
  landed_in: []
related: [IK-1463]
view_of: []
history: []
---

## 課題

段落の最後の文が「e conclude that there are no sufficient …」で始まっていた。

## 発見の観点

同じ論文の 157 ブロックで、文の頭が小文字のところを挙げ、書き方ごとに断片を通した（`reproduction`）。

## 解決の観点

未解決（原因は仮説）。原稿を見られるときに確かめる。

## 一般化

字が欠けたように見える出力は、原稿の側の誤りのこともある。
