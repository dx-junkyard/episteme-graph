---
id: IK-1471
title: "開発用の bridge の要求ファイルが、出力スキーマを response_format と note の両方に書き、図解の要求が 1 件 250KB 前後になった"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
feature_context:
  realizing: "製品の LLM 要求をファイルで頭脳へ渡し、読む量を抑える"
  layers: [cycle_verification]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [none]
    governance: [none]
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
    確認済み: seq 24411 / 24449 で、同じスキーマが response_format と note に 1 回ずつあった。要求の本文（messages）には無い。頭脳が使う brain show は note を全文、response_format を先頭だけ出すので、読まれているのは note の方だった。
generalization:
  level: general
  general_form: "受け渡しの記録に同じ内容を二つの欄で持ち、片方は誰にも読まれないまま大きさだけを占める"
pattern: duplicate-canonical-sources
discovery:
  perspective: [data_inspection, trace_walk]
  note: "図解の担当が、要求の中で出力スキーマが 2 回現れると記していた（IK-1465）。"
resolution:
  perspective: [canonical_source]
  note: >-
    スキーマは note に 1 回だけ置き、response_format のスキーマは指紋に替える。応答の再利用の鍵も同じ形に直してから作るので、旧い要求ファイルの応答も再利用できる。製品が送る要求と note の内容は変えていない。
  landed_in:
    - "uxsim/sandbox/claude_proxy.py"
    - "uxsim/tests/test_bridge.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "稼働中の proxy を再起動しての確認"
      - "要求ファイルの response_format からスキーマを直接読んでいる頭脳の手順があるか（見た範囲の brain.py と運転の手順書は note を読む）"
      - "素材表と図の仕様の字下げが占める大きさ（スキーマの二重とは別）"
related: [IK-1465]
view_of: []
history: []
---

## 課題

図解の要求は、本文に加えて同じスキーマを二度持っていた。

## 発見の観点

要求ファイルの欄ごとの大きさを測り（`data_inspection`）、どの欄が読まれるかを brain.py の表示まで辿った（`trace_walk`）。

## 解決の観点

note を指し示しに替えると brain show でスキーマが見えなくなるので、読まれない側を削った。同じ 2 件を直した形で書き直すと、どちらもスキーマ 1 回分だけ小さくなった。

## 一般化

重複を消すときは、読まれている方を残す。

## 2026-12-26 の流し直しでの確認

効いた。稼働中の中継が作った図解の要求（seq 24792・24802・25218 ほか）で、スキーマの本体は note に 1 回だけあり、response_format には指紋だけが
入っていた。是正前の要求（24411・24449）には両方に本体がある。頭脳は note を読んで応答を返せている（24792・25218 の応答は形の修復に回っていない）。
図解の要求ファイルはなお大きいが、残りは本文（素材表）で、重複ではない。
