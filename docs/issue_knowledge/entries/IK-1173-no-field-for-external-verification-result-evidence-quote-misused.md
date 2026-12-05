---
id: IK-1173
title: "根拠の線が内部 ID を必須にし、外部で得た検証結果（別ツールの Experiment・コーパス外の実行）を指す欄が無いため、主張自身の ID で代用し、要約を検証スコープの evidence_quote（原文の引用の欄）に入れると教員の画面で論文の引用と同じ形に描かれる"
status: deferred
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/architecture/data-model.md"
  - "docs/architecture/layer_registry.md"
feature_context:
  realizing: "教員が研究室の外で得た検証結果（probe-agent の Experiment）を、論文の主張の台帳に出所付きで記帳する"
  layers: [doubt_d, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 根拠の線は evidence_ids / claim_ids / equation_ids のいずれかを必須にし（外部文献の種類でも
    422）、検証スコープのevidence_quote は原文の引用の欄で、外部結果の出所・識別子・条件・数値を持つ欄がどちらにも無い。外部結果は理由の自由文にしか残らない。接続軸 meaning —
    evidence_quote に入れた外部結果の要約は教員の画面で「根拠: 「…」」と論文の引用と同じ形に描かれ、区別は文中の但し書きだけ。処理軸は none（各 API は契約どおりに動いた）。
generalization:
  level: repo_pattern
  general_form: "外部で得た結果を記録する欄が表現に無いため、既存の別の意味の欄（内部参照・原文の引用）に入れるしかなく、読み手には別の種類の根拠に見える"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, reproduction]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の (d)（直接 API・te-03・claim 58757200・document 7954db7d）。ID なしの根拠の線は 422、claim_ids に主張自身を入れると
    200、検証スコープの evidence_quote に Experiment #2 の偽陽性率の要約を入れると 200
    で、画面は論文の引用と同じ形（E-0012-data/ledger-58757200-bbh-after.json）。機構の確認（20261106T142730Z-90196）手 10 でも 422。
resolution:
  perspective: [deferred_decision]
  note: >-
    製品境界の判断待ち（検証シミュレーション層と probe-agent のどちらが外部の確認を持つか）。案: 台帳に「外部の確認」の行（出所・識別子・条件・数値・記帳者）を足し、根拠の線・スコープの
    evidence_quote とは別に描く。
  landed_in: []
related: [IK-1176]
view_of: []
history: []
---

## 課題

症状: 外部の Experiment の結果を台帳に記帳しようとすると、根拠の線は ID が要り、スコープの引用欄に入れると論文の引用に見える。

原因（確定）: 台帳の表現に外部の確認を置く欄が無い（basis）。

## 発見の観点

台帳の API に外部結果を実際に送り、応答と描画を読んだ（data_inspection・reproduction）。

## 解決の観点

製品境界の判断（deferred_decision）。判断が付けば表現の追加（representation_change）。

## 一般化

内部の文書だけを根拠の出所に想定した記録の仕組み全般で再発しうる。確かめ方: コーパス外の出所を持つ結果を記帳し、出所の種類が
読み手に区別して見えるかを見る。
