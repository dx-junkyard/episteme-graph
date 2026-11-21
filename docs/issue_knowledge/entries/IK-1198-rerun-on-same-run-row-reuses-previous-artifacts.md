---
id: IK-1198
title: "ステージ指定の再実行は同じ run 行を使い回すため、途中で落ちて再開すると未到達の段が前回の成果を再利用して完了になり、失敗の記録も前回分が残る"
status: open
recorded_at: 2026-11-21
resolved_at: null
sources:
  - "docs/pipeline/overview.md"
  - "docs/features/paper_radar_design.md"
feature_context:
  realizing: "解析を途中の段からやり直す"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [version]
    governance: [resume]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 version — 再実行が新しい run を作らず前回と同じ run
    行に成果を上書きするので、ある段の成果が「今回のもの」か「前回のもの」かを run からは区別できない。統制軸
    resume — 再実行の途中でプロセスが落ち、再解析（再開）を呼ぶと、今回まだ実行していない後段に前回の成果が残ってい
    たため再利用され、その段を実行せずに完了になった。失敗の記録（呼び出しの失敗の要約）も同じ run
    に紐づく前回の分が表示され続けた。処理軸・構造軸は none（個々の段の処理は正しく動いている）。
generalization:
  level: repo_pattern
  general_form: "やり直しが前回と同じ記録の器を使い回し、器の中の各部分が今回の実行で作られたかどうかの印を持たないため、中断後の再開が前回の残りを今回の成果として扱う"
pattern: stale-derivative-served
discovery:
  perspective: [data_inspection, trace_walk]
  note: >-
    別の LLM で 5 本を全体再実行した際（2026-11-21）、落ちた 2 本を再開すると 20
    秒で完了になった。段ごとの記録を見ると、後段 3 工程は前回の実行の成果のままだった。退避した run
    の識別子が再実行の前後で同じだった。
resolution:
  perspective: [pending]
  note: >-
    未解決。当面の回避は、再開ではなく未到達の段を明示して再実行すること。恒久策は、再実行の開始時に開始段より後ろの成果を無
    効にするか、段ごとに「どの実行で作ったか」の印を持たせること。
  landed_in: []
related: [IK-1197]
view_of: []
history: []
---

## 課題

症状: やり直しの途中で落ちた解析を再開すると、後段を実行しないまま完了になる。教材の行には前回の失敗の記録が残る。

原因: 再実行が同じ run 行を使い回し、段ごとの成果に実行の印が無い。

## 発見の観点

段ごとの記録と成果の中身を見比べた（data_inspection）。再実行と再開の経路を追った（trace_walk）。

## 解決の観点

未解決（pending）。方針は resolution.note に書いた。

## 一般化

同じ器への上書きでやり直すなら、器の各部分に「いつの実行のものか」を持たせる。持たせないなら、やり直しの開始時に後ろを空にする。
