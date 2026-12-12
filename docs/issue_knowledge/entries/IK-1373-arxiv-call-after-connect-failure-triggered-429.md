---
id: IK-1373
title: "論文レーダーの検索で arXiv への接続に失敗した直後、同じ操作の流れで seed のメタデータを取りに行き 429 を受けて 10 分の抑制に入った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §27"
feature_context:
  realizing: "教員の一連の操作で arXiv API を叩く回数を 1〜2 回に抑え、混雑のブロックを人の操作で延ばさない"
  layers: [paper_radar, paper_discovery]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [budget]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    統制軸 budget — arXiv の呼び出しの抑制は 429 を受けたときだけ立ち、接続の失敗（タイムアウト・接続拒否）の直後は次の呼び出しを
    そのまま出していた。接続の失敗は混雑の前触れであることが多く、続く呼び出しが 429 を招いた。処理・構造・接続は見たが要素なし。
generalization:
  level: general
  general_form: "外部 API の失敗のうち一部の種類にだけ抑制を掛け、ほかの失敗の直後は同じ操作の流れで次の呼び出しを出す"
pattern: external-budget-exceeded
discovery:
  perspective: [external_constraint, symptom_report]
  note: "api-server のログで「radar search failed … arXiv への接続に失敗しました」の直後に「radar seed metadata rate-limited for 1102.3660」が続いた。"
resolution:
  perspective: [order_and_budget]
  note: >-
    接続の失敗のあと CONNECT_FAILURE_BACKOFF_SECONDS（60 秒・混雑クールダウンの秒数を超えない・0 で無効）は HTTP を出さずに ArxivApiError を
    投げる。429 ではないので arxiv_blocked（アクセス制限中のバナー）は立てない。リトライではなく抑制（PD7 と衝突しない）。
  landed_in:
    - "backend/core/paper_discovery/arxiv_client.py"
    - "backend/tests/test_paper_discovery_supply_terms.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実際の arXiv の接続失敗での挙動（外部 API 未呼び出し）"
      - "抑制の窓の長さが適切か（実測なし）"
      - "画面は 502 の事実文のままで、控えている最中であることを専用に言う表示は無い"
related: [IK-1372]
view_of: []
history: []
---

## 課題

検索で arXiv への接続に失敗した（502）直後に、同じ操作の流れで seed のメタデータを取りに行き、429 を受けて 10 分の抑制に入った。

## 発見の観点

LQG の周回の api-server のログ。

## 解決の観点

接続の失敗のあとも短い抑制の窓を立て、その間は HTTP を出さない。429 の抑制とは別の状態で持ち、「アクセス制限中」とは言わない。

## 一般化

外部 API の抑制は失敗の種類ごとに考え、どの失敗の直後にも同じ操作の流れで次の呼び出しを重ねない。
