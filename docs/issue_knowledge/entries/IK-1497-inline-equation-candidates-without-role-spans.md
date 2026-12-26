---
id: IK-1497
title: "役割判定が見ていない段落からも行内の式を拾うので、式の要求の候補 span が空か、対象の式を含まない"
status: open
recorded_at: 2026-12-26
resolved_at: null
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "式の役割を、本文の役割が付いた文を根拠に読む"
  layers: [pipeline_a, deployment]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [budget]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確認済み: 候補 span が空の要求の段落は、役割判定の出力に無かった。この運転では役割判定の段落数に上限が掛けてあり、2 つの論文でちょうど上限の数だけが処理されていた。上限は節ごとに間引くので節の後ろの段落が外れる。式の側は同じ段落を間引かない。対象の文だけが span に無い要求もあり、役割判定の入力の字数上限で段落の後ろが切れたためと読めるが、こちらは確かめていない。
generalization:
  level: repo_pattern
  general_form: "前段が予算で対象を間引いたことを後段が知らず、同じ母集合を全部扱うので、根拠の無い問いを出す"
pattern: upstream-loss-masked-downstream
discovery:
  perspective: [data_inspection]
  note: "要求 25867・25877・25925・25933・25941・25946 の段落と、役割判定の要求・応答の段落を突き合わせた。"
resolution:
  perspective: [pending]
  note: >-
    未解決。span の ID を式の側で作ると出所の無い参照になるので作らない。対象の文が字数上限で切れたという読みと、上限なしの既定で流したときに空の候補が残るかは未確認。
related: [IK-1496]
view_of: []
history: []
---

## 課題

行内の式の要求で、候補 span が空、または対象の式を含まないものがある。LLM は根拠の span を選べない。

## 発見の観点

段落ごとに役割判定が見たかを数えた（`data_inspection`）。

## 解決の観点

原因の主な部分は運転用の上限（`RHETORICAL_ROLE_MAX_BLOCKS`）で、製品の既定は上限なし。担当の外なので記帳だけにした。直すなら、上限を外すか、役割の無い本文を「役割は未判定」と印を付けて渡す。字数上限は 2026-12-26 に別の担当が役割判定の側で広げている。

## 一般化

前段に上限を掛けたら、後段が同じ母集合を前提にしていないかを確かめる。
