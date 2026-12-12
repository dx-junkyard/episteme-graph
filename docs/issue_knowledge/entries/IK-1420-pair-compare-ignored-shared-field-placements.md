---
id: IK-1420
title: "2 本の比較が式の書き方の一致しか見ず、同じ分野の入門 2 本で「両方にある 0 件」と出ていた（地図の同じ場所への配置・添字の ℓ を使っていなかった）"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/features/paper_pair_compare_design.md"
feature_context:
  realizing: "2 本の論文の部品を並べて比べ、同じ道具を使っている所を見つける"
  layers: [graph_review, knowledge_landscape]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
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
    接続軸 information — 両方の論文が分野の地図の同じ概念に置かれている事実（landscape_placements）は既にあったが比較に渡っていなかった。処理軸 logic — 記号の照合キーが添字の \\ell と l を別の字にしていた。式の段は正しく、拾えない組は書き方が実際に違う（総説に面積の式が無い・係数 ℏ と和の範囲・面の振幅の書き方）。
generalization:
  level: general
  general_form: "2 つの対象の重なりを、機械で照合できる 1 種類の表現（式の形）だけで判定し、既に別の層で記録されている重なり（分類・配置）を使わない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report, data_inspection]
  note: "LQG 周回 r1 の 3 名が、スピンネットワーク・面積・振幅が両方に出るのに比較が式 0・手続き 0 と報告（B4）。開発 DB で 610674b5 × 6d0ed934 を core で実行し段ごとに切り分け、面積の式の骨格（a1a97e8a・3d29f9e0・6d0ed934）を出して比べた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    比較の DTO に区画 concepts（両方が現行版の地図の同じ場所に置かれている組・観点と出所ラベル・数なし・LLM 0 回）を足し、記号の照合（compare_symbol_key / case_signature）で添字の ℓ を l に畳んだ。式の段・部分式の下限・一般形の除外は緩めていない（誤って結ぶ方向）。画面は renderConcepts。
  landed_in:
    - "backend/core/paper_compare/compare.py"
    - "backend/core/paper_compare/loaders.py"
    - "frontend/public/js/admin-paper-compare.js"
    - "backend/tests/test_paper_compare_concepts_ik1420.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "開発スタックへの反映と比較の画面の目視（backend と frontend の再ビルドが要る）"
      - "配置の無い分野（atlas の凍結版が無いドメイン）での表示"
related: [IK-1265]
view_of: []
history: []
---

## 課題

2 本の比較が式の書き方の一致しか見ず、同じ分野の入門 2 本で「両方にある 0 件」と出ていた（地図の同じ場所への配置・添字の ℓ を使っていなかった）。

## 発見の観点

LQG 周回 r1 の 3 名が、スピンネットワーク・面積・振幅が両方に出るのに比較が式 0・手続き 0 と報告（B4）。開発 DB で 610674b5 × 6d0ed934 を core で実行し段ごとに切り分け、面積の式の骨格（a1a97e8a・3d29f9e0・6d0ed934）を出して比べた。

## 解決の観点

比較の DTO に区画 concepts（両方が現行版の地図の同じ場所に置かれている組・観点と出所ラベル・数なし・LLM 0 回）を足し、記号の照合（compare_symbol_key / case_signature）で添字の ℓ を l に畳んだ。式の段・部分式の下限・一般形の除外は緩めていない（誤って結ぶ方向）。画面は renderConcepts。

## 一般化

2 つの対象の重なりを、機械で照合できる 1 種類の表現（式の形）だけで判定し、既に別の層で記録されている重なり（分類・配置）を使わない。
