---
id: IK-1197
title: "式の多い論文で理論操作グラフの辺が数十万本になり、保存の段で api-server がメモリ不足で落ちる"
status: open
recorded_at: 2026-11-21
resolved_at: null
sources:
  - "docs/pipeline/overview.md"
  - "docs/features/paper_radar_design.md"
feature_context:
  realizing: "解析した論文の理論操作グラフを保存する"
  layers: [pipeline_a]
classification:
  axes:
    processing: [resource]
    structure: [representation]
    connection: [none]
    governance: [resume]
  axis_confidence:
    processing: high
    structure: low
    connection: medium
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 処理軸 resource — 保存の段でコンテナがメモリ不足の強制終了（OOM）になったことを docker
    inspect で 2 回確認した。対象は 1
    本の論文で、グラフのノードは千余り、辺は数万〜二十万本、成果ファイルは数十〜二百メガバイトだった。構造軸
    representation は仮説 —
    ノード数に対して辺が全結合に近く、辺を持つ表現そのものが大きすぎる疑いがあるが、辺が増える箇所は未確認（low）。統制軸
    resume — 落ちた後に実行中のままのタスク行と run 行が残り、次の再実行が拒否された。接続軸は none。
generalization:
  level: repo_pattern
  general_form: "成果物の大きさに上限も分割も無く、最も大きい 1 件を保存する瞬間にプロセス全体が落ち、同じプロセスで走っていた他の処理も巻き添えになる"
pattern: external-budget-exceeded
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    レーダー候補 20 本の一括解析（2026-11-20〜21）。2611.05112 の保存で api-server
    が落ち、単独で再実行しても同じ段で再び落ちた。並走していた 2 本の解析も中断した。
resolution:
  perspective: [pending]
  note: >-
    未解決。辺が増える原因（導出の step 間に辺を張る規則か、辺の修復の応答か）を確かめる。保存を分割するか、辺の本数に
    上限と報告を置くかは、その後に決める。落ちた後の実行中の行を起動時に片付ける手当ても要る。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 1 本の論文の保存の段で api-server がメモリ不足で落ちる。並走していた別の論文の解析も止まる。落ちた後は「実行中」のタスクと run が残り、再実行が 409 で拒否される。

原因（仮説）: グラフの辺がノード数に対して過大で、成果ファイルと保存時の展開がメモリに収まらない。

## 発見の観点

同じ論文で 2 回再現した（reproduction）。成果ファイルの大きさと辺の本数を退避ファイルで確かめた（data_inspection）。

## 解決の観点

未解決（pending）。方針は resolution.note に書いた。

## 一般化

1 件ごとの成果の大きさに上限が無いと、最大の 1 件が共有プロセスを落とす。大きさは保存の前に測り、越えたら分割するか、事実として報告して縮退する。
