---
id: IK-1200
title: "日本語要約の段から全体を再実行しても、要約の済んだチャンクは飛ばされ、要約は前回のまま残る"
status: open
recorded_at: 2026-11-21
resolved_at: null
sources:
  - "docs/pipeline/overview.md"
  - "docs/features/paper_radar_design.md"
feature_context:
  realizing: "解析を最初の LLM の段からやり直す"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
    governance: [completion]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 condition — 要約の段は「要約がまだ無いチャンクだけ」を対象にする条件で動き、再実行という呼び出し側の
    意図（作り直す）を受け取らない。全体再実行の後、段の記録の対象件数が全チャンクではなく前回「要約なし」だった数件だけだっ
    た。統制軸 completion —
    段は完了と記録されるので、作り直されなかったことは対象件数を見ないと分からない。処理軸・構造軸は none。
generalization:
  level: repo_pattern
  general_form: "やり直しの指示を出しても、済んでいるものは飛ばすという段の条件が勝ち、やり直されなかった事実は完了の記録に隠れる"
pattern: condition-not-propagated
discovery:
  perspective: [data_inspection]
  note: >-
    別の LLM で 5
    本を全体再実行した際（2026-11-21）、工程別の比較で要約の段の対象件数が前回の一割未満だった。
resolution:
  perspective: [pending]
  note: >-
    未解決。全体再実行のときは要約も作り直すか、作り直さないことを段の記録に理由付きで残すかを決める（要約は検索の鍵なので、
    頻繁に変えない判断もありうる）。
  landed_in: []
related: [IK-1198]
view_of: []
history: []
---

## 課題

症状: 最初の LLM の段から再実行しても、チャンクの日本語要約は前回のまま。

原因: 要約の段が「未作成のものだけ」を対象にし、再実行の意図を受け取らない。

## 発見の観点

再実行の前後で段の記録の対象件数を比べた（data_inspection）。

## 解決の観点

未解決（pending）。方針は resolution.note に書いた。

## 一般化

「済んでいれば飛ばす」は再開には正しく、やり直しには誤り。段は呼び出しの意図を受け取るか、飛ばした事実を報告する。
