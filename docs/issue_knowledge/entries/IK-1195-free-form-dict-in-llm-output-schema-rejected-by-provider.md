---
id: IK-1195
title: "LLM に渡す出力スキーマに自由な dict（図の仕様）を置いていて、提供元の strict な構造化出力が 400 で拒否し、図解が 1 枚も作れない"
status: resolved
recorded_at: 2026-11-14
resolved_at: 2026-11-14
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "AI に閉じた語彙の仕様（型ごとに形の違う JSON）を構造化出力で書かせる"
  layers: [shared_infra]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    接続軸 contract — backend/core/visual_explainer/schema.py の PlateDraftLLM.spec は dict（中身は受け取った後に
    validate_spec で検査）で、builder がそのモデルを response_format に渡していた。開発スタックで実行すると提供元が
    「'additionalProperties' is required to be supplied and to be false」の 400 を返した（api-server のログ）。
    出力側の契約（閉じたオブジェクトだけ）と、こちらの出力モデル（自由な dict）が両立していない。構造軸 representation —
    型ごとの仕様を「あとで検査する自由な入れ物」で表していて、提供元に渡せる形を持っていなかった。処理軸は none。
    統制軸は none（テストが LLM 関数を差し替えていて契約が検査されなかった点は発見の遅れで、原因ではない。medium）。
generalization:
  level: repo_pattern
  general_form: "外部の生成器に渡す出力の型に、あとで別に検査する自由な入れ物を含め、生成器側の型の契約を実物で確かめないまま出荷する"
pattern: unchecked-type-contract-at-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    開発スタックでテスト教員として「図解を作る」を実行し、failed の応答とログの 400 を読んだ。単体テストは LLM 関数を
    差し替えるので、提供元がスキーマを受け付けるかは見えていなかった。
resolution:
  perspective: [representation_change, guardrail_fix]
  note: >-
    仕様モデルから、長さ・個数の制約と validator を外した閉じた wire モデル（型ごとの仕様の和）を機械的に導き
    （schema.relaxed_model / PlatesLLMWire / ReviewLLMWire）、生成と照合の response_format をそれに替えた。
    受け取った後の検査（validate_spec・V1〜V9）は元のまま。wire の全オブジェクトが閉じていることをテストで固定した。
  landed_in:
    - "backend/core/visual_explainer/schema.py"
    - "backend/core/visual_explainer/builder.py"
    - "backend/core/visual_explainer/verify.py"
    - "backend/tests/test_visual_explainer_schema.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "OpenAI 以外の提供元（Gemini / Vertex）が同じ wire スキーマ（anyOf の和）を受け付けること"
      - "range / comparison の型の図が実物の生成で検査を通ること（実機の実行では range の図が形の検査で落ちた）"
related: [IK-1194]
view_of: []
history: []
---

## 課題

症状: 「図解を作る」を押すと、数秒で「AI の呼び出しが失敗したため、図解を作れませんでした。」になる。

原因: 図の仕様を自由な dict として出力スキーマに置いていた。strict な構造化出力は閉じたオブジェクトしか受けない。

## 発見の観点

実機で 1 回実行して分かった（reproduction）。LLM を差し替えるテストは 21,000 件通っていた。

## 解決の観点

提供元に渡す形（wire）と、こちらが検査する形（仕様モデル）を分け、wire は仕様モデルから導く（二重定義しない）。
長さの越えは wire で弾かず、検査で理由つきで落として作り直しに回す。

## 一般化

構造化出力のモデルを新しく書いたら、差し替えなしの呼び出しを 1 回流す。スキーマの拒否は従量が掛からない。
