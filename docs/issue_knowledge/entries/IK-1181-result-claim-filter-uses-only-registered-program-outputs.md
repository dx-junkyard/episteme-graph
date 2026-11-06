---
id: IK-1181
title: "論文の結果の文（観測系の主張の D 段）を学習者の選択肢・実行の検証でプログラムの登録済みの出力の記号だけで絞っていたため、出力の記号が未登録のプログラム（自分のコードを持ち込んだもの）では、記載値・予想に同じ量を書いても結果の文が一覧に出ず、選んで実行すると 422 になった"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/simulation_bridge_design.md §4.5"
  - "docs/features/stakes_ledger_design.md §4.1"
feature_context:
  realizing: "学習者が自分のコードで論文の結果の量（最大質量）を再現し、その量を述べる論文の結果の文を記帳先に選んで実行・共有する"
  layers: [simulation_bridge_sb]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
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
    処理軸 logic — IK-1164 ① の絞り込み（service.targets_for_symbols に渡す記号）が、一覧では本人のプログラムの
    io_contract.outputs だけ、実行の検証ではそのプログラムの io_contract.outputs だけを使っていた。自分のコードを
    持ち込んだプログラムは io_contract.outputs が空のことがあり（IK-1166）、その場合 D 段はどの呼び出しでも 0 件になった。
    接続軸 information — 同じ量の記号は実行の要求（記載値・予想）と過去の run の理論の出力（M_\mathrm{max} 等）に既に
    あったのに、絞り込みの入力に運ばれていなかった。構造軸・統制軸 none。
generalization:
  level: repo_pattern
  general_form: "候補の絞り込みを上流の宣言欄だけに結び付けたため、宣言が空の経路では、同じ情報を実行時の入力や過去の結果が持っていても候補が消え、選択が検証で拒まれる"
pattern: available-but-unwired
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    砂場（ura-dev 8081f83b を再ビルド）で st-11 のプログラム c62657e6（自分の numpy 版 TOV を source_code_path で持ち込んだもの・
    io_contract.outputs が空）の概要の observation_targets が A〜C の 4 件だけで 9c458bf5（M_max の結果の文）が出ず、
    observation_claim_ids=[9c458bf5…]・reference/prediction に M_\mathrm{max} を入れた run 作成が 422「この論文の観測系の主張から
    選んでください。」になった。過去 run cc7dfb4d の result.theory_outputs には M_\mathrm{max}・R_{1.4} 等が出ていた。
resolution:
  perspective: [carry_through, guardrail_fix]
  note: >-
    絞り込みの記号の集合を広げた。実行の検証 = io_contract.outputs ∪ 要求の記載値の記号 ∪ 予想の記号
    （service.request_quantity_symbols）。一覧 = 本人の全プログラムの出力 ∪ 本人の過去の run の理論の出力・記載値・予想の記号
    （service.history_quantity_symbols）。共有は従来どおり（run の compared ∪ 理論の出力）。記号の同一判定は quantity.same_quantity
    （M_\mathrm{max} と M_max は同じ量）。出力の記号が未登録のプログラムがあるときは一覧の facts に
    「出力の記号が未登録のプログラムがあるため、論文の結果の文は、実行で入れた記載値・予想と、これまでの実行の出力の記号で絞ります。」
    を足し、画面（simulation-lab.js）は出力の記号の無いプログラムではサーバーが絞った結果の文をそのまま出す。
  landed_in:
    - "backend/core/simulation_bridge/service.py"
    - "backend/api/routes/simulation_lab.py"
    - "backend/core/simulation_bridge/schema.py"
    - "frontend/public/js/simulation-lab.js"
    - "backend/tests/test_simulation_lab_api.py"
    - "93982c7e"
  verification:
    methods: [guardrail]
    unverified:
      - "砂場での実機確認（c62657e6 での一覧と 9c458bf5 を選んだ実行・共有）は未実施"
      - "出力の記号が無いプログラムでは画面の「論文の記載値と並べる」欄が出ないため、画面だけで記載値の記号を入れる経路は無い（IK-1166 の側の課題）"
related: [IK-1164, IK-1166]
view_of: []
history:
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      絞り込みの記号を、実行の記載値・予想と過去の run の記号まで広げ、出力の記号が未登録のときの事実文を足した（episteme-graph 93982c7e）。
---

## 課題

症状: 出力の記号（io_contract.outputs）が空のプログラムでは、論文の結果の文（D 段）が観測系の主張の一覧に出ず、API で選んで
実行すると 422 になる。学習者は自分の TOV で M_max を確かめても、IK-1164 ① で用意した記帳先を選べない。

原因（確定）: D 段の絞り込みに使う記号が、登録済みのプログラムの出力だけだった（basis）。

## 発見の観点

砂場の再現（reproduction）で一覧と 422 を見て、プログラムの io_contract と過去 run の result.theory_outputs を突き合わせた
（data_inspection）。

## 解決の観点

同じ量の記号を既に持っている実行の要求と過去の run を絞り込みの入力に運んだ（carry_through）。空の出力・記載値の記号・
過去の run の記号のそれぞれで D 段が通ることをテストで固定した（guardrail_fix）。

## 一般化

宣言欄（契約・スキーマ）で候補を絞る機能全般で再発しうる。確かめ方: 宣言欄が空の経路を 1 本作り、実行時の入力・過去の結果に
同じ情報があるのに候補が消えないかを見る。
