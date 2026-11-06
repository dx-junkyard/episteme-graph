---
id: IK-1167
title: "シミュレーションコード生成の構造化出力スキーマが入れ子に自由形のオブジェクト（io_contract: dict）を持つため OpenAI の strict mode で毎回 400 になり、テキスト JSON への再試行で生成 1 回あたりの LLM 呼び出しが 2 倍になる"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/backend/core-engine.md"
feature_context:
  realizing: "学習者・教員が理論モジュールから検証シミュレーションの下書きコードを生成する"
  layers: [simulation_bridge_sb, shared_infra]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [budget]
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
    接続軸 contract — 応答モデル _ProgramResponse の io_contract が dict（自由形）・cannot_compute が list[Any] で、OpenAI
    のbeta.chat.completions.parse が作る strict スキーマは入れ子のオブジェクトにも additionalProperties: false と全プロパティの required
    を求める。api-server ログ「In context=('properties', 'io_contract'), 'additionalProperties' is required to be supplied
    and to be false」。外部 API の契約をこちらのスキーマが満たしていないのに、単体テストの偽 LLM はモデルを素通しで検査しなかった。統制軸 budget — 失敗をtext_fallback
    が吸収するので動くが、生成 1 回が LLM 2 回になり、uxsim の審判 E が予算超過として拾った。処理軸・構造軸は none。
generalization:
  level: repo_pattern
  general_form: "外部 API の構造化出力の契約（strict なスキーマの要件）をこちらの応答モデルが満たさず、毎回の失敗が代替経路に吸収されて呼び出し回数だけが倍になる"
pattern: unchecked-type-contract-at-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0011（2026-11-06・campaign
    c-sandbox-p01-simlab・st-11-m1-neutron-first-sim・s-sim-own-code-share・コース 1bad7d9f・対象版 820ca694） の両 run で審判 E が
    learning:simulation_codegen の失敗と予算超過を拾い、api-server のログで OpenAI 400 の文言を確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: 応答モデルの入れ子を閉じたモデルにして strict スキーマの要件を満たす。テキスト JSON の代替経路は残す。
  landed_in: []
related: [IK-1168]
view_of: []
history: []
---

## 課題

症状: 下書きの生成のたびに構造化出力が 400 で失敗し、テキスト JSON で再試行して動く。生成 1 回が LLM 2 回になる。

原因（確定）: 応答モデルの入れ子に自由形のオブジェクトがあり、strict mode の要件（入れ子にも additionalProperties: false）を満たさない。

## 発見の観点

ペルソナの通しで審判 E が予算超過を拾い（reproduction）、api-server のログで 400 の理由を確かめた（data_inspection）。

## 解決の観点

未解決。候補: 応答モデルの入れ子を閉じたモデルにして strict スキーマの要件を満たす。テキスト JSON の代替経路は残す。

## 一般化

構造化出力を使う LLM 呼び出し全般で、応答モデルに自由形の dict・Any を置くと再発しうる。確かめ方: 応答モデルの strict スキーマを
生成し、全オブジェクトが閉じているかを見る（代替経路があると実害が呼び出し回数にしか出ない）。
