---
id: IK-1167
title: "シミュレーションコード生成の構造化出力スキーマが入れ子に自由形のオブジェクト（io_contract: dict）を持つため OpenAI の strict mode で毎回 400 になり、テキスト JSON への再試行で生成 1 回あたりの LLM 呼び出しが 2 倍になる"
status: resolved
recorded_at: 2026-11-06
resolved_at: 2026-11-06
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
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    応答モデルを入れ子のモデル（_IoContract・_ContractItem・_CannotComputeItem）にし、自由形の dict / list[Any] を無くした。extra="allow" は
    additionalProperties: true になるので使わない。正規化（_normalize_contract）は dict で受けるので、テキスト JSON の代替経路は残す。テストで openai の
    type_to_response_format_param が作るスキーマを歩き、全オブジェクトが additionalProperties: false・required =
    全プロパティ・自由形のオブジェクトと要素型の無い配列が無いことを固定した。実機（砂場 api-server・2026-11-06）: st-11 の生成 1 回（module m2:b460f996…・program
    4c0e9009）で OpenAI への呼び出しは 1 回・200、構造化出力の失敗と再試行のログは無し。
  landed_in:
    - "backend/core/simulation_bridge/codegen.py"
    - "backend/tests/test_simulation_bridge_codegen.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "生成の中身の質（strict で応答の自由度が下がったことの影響）は比べていない"
      - "OpenAI 以外のプロバイダ（Gemini / Vertex のスキーマ変換）での生成"
related: [IK-1168]
view_of: []
history:
  - date: '2026-11-06'
    field: status
    from: open
    to: resolved
    reason: >-
      応答モデルの入れ子を閉じたモデルにし、strict スキーマの要件をテストで固定した（episteme-graph の本コミット）。
---

## 課題

症状: 下書きの生成のたびに構造化出力が 400 で失敗し、テキスト JSON で再試行して動く。生成 1 回が LLM 2 回になる。

原因（確定）: 応答モデルの入れ子に自由形のオブジェクトがあり、strict mode の要件（入れ子にも additionalProperties: false）を満たさない。

## 発見の観点

ペルソナの通しで審判 E が予算超過を拾い（reproduction）、api-server のログで 400 の理由を確かめた（data_inspection）。

## 解決の観点

応答の形を入れ子のモデルとして明示し（explicit_contract）、strict スキーマの要件をテストで固定した（guardrail_fix）。
代替経路は消さない（プロバイダの一時障害の受け皿）。

## 一般化

構造化出力を使う LLM 呼び出し全般で、応答モデルに自由形の dict・Any を置くと再発しうる。確かめ方: 応答モデルの strict スキーマを
生成し、全オブジェクトが閉じているかを見る（代替経路があると実害が呼び出し回数にしか出ない）。
