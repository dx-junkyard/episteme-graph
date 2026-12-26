---
id: IK-1509
title: "論文の図解の指示文が、くぼんだ面の絵の物体の欄を「省略可」とだけ書き、空で返した図が検査で落ちた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "AI が絵の型の欄を契約どおりに埋める"
  layers: [shared_infra]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 contract — 物体が要るかは面の形で決まり、検査はそれを知っているが、欄ごとの制約から機械的に作る指示文には、欄をまたぐ条件が現れない。
generalization:
  level: general
  general_form: "欄ごとの制約だけから契約の説明を作り、ほかの欄の値で決まる必須の条件が相手に伝わらない"
pattern: contract-changed-one-side
discovery:
  perspective: [trace_walk]
  note: "seq 26547 の応答で、shape が wells・bodies が空のことばの図が「欄の形が決まりに合わない」として落ち、その鍵の用語の図が無くなって別の理由も付いた。"
resolution:
  perspective: [explicit_contract]
  note: >-
    契約の正本は schema の検査（wells では 1〜2 個が必須）。欄の説明にその条件を書き、指示文へ機械的に出す。
  landed_in:
    - "backend/core/visual_explainer/schema.py"
    - "backend/tests/test_visual_explainer_picture_plates.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実際の作り直しの結果（AI の呼び出しをしていない）"
      - "落ちた理由の文は「欄の形が決まりに合わない」のままで、どの欄かは作り直しの要求に出ない"
      - "欄をまたぐほかの条件（lanes の steps の数・elimination の kept など）が指示文に出ているかは直していない"
related: [IK-1472]
view_of: []
history: []
---

## 課題

指示文では「最大2・省略可」とだけ読めるので、物体を置かずに面だけを使った図が落ちた。作り直しでは面の形を変えて通っている（seq 26548）。

## 発見の観点

落ちた図の仕様を検査に通して理由を出し、指示文の同じ欄と読み比べた（`trace_walk`）。

## 解決の観点

条件を欄の宣言に書いた（`explicit_contract`）。検査は変えていない。

## 一般化

契約の説明を機械的に作るときは、欄をまたぐ検査が説明に出ているかを別に見る。
