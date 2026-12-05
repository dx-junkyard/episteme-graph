---
id: IK-1165
title: "台帳候補の文と段階が一致の軸（agreement_level）だけから作られるため、配線なしで記載値と比べて reference の軸が測れている実行の候補が「一致の度合いは測れませんでした / unmeasured」になる"
status: resolved
recorded_at: 2026-11-06
resolved_at: 2026-11-06
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
feature_context:
  realizing: "学習者が配線なしで論文の記載値と比べた実行を共有し、教員が台帳の候補の文と段階から確定・見送りを判断する"
  layers: [simulation_bridge_sb, doubt_d]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 共有で候補を作るかは service.is_unmeasured_run が 3
    軸（一致・分離・記載値）で判定するのに、候補の文（comparator.comparison_statement）と
    level（service.ledger_candidates_for_run）は一致の軸だけを読む。配線なしの run は一致が未測定に固定されるので、記載値の軸が match
    でも文は「一致の度合いは測れませんでした」、level は unmeasured になる。接続軸 meaning — 候補を作った理由（記載値と一致）と候補が言うこと（測れなかった）が食い違い、教員は「何も確かめていない
    run」と読む。構造軸は none（候補の形はlevel の語彙で記載値の段階も表せる）、統制軸は none（判断の順序・責務の問題ではない）。
generalization:
  level: repo_pattern
  general_form: "ある処理を起こす条件は複数の軸で判定するのに、その処理が作る文は一つの軸だけから組むため、条件を満たした理由が文から消える"
pattern: rule-enforced-per-surface
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0011（2026-11-06・campaign
    c-sandbox-p01-simlab・st-11-m1-neutron-first-sim・s-sim-own-code-share・コース 1bad7d9f・対象版 820ca694） の run
    2（20261106T140444Z-87643）で、実行の段階が「一致: 未測定 / 分離: 未測定 / 記載値との一致: 一致（相対差 0.004547）」なのに、共有で立った候補 c84784ac（run
    cc7dfb4d）の statement が「…について、一致の度合いは測れませんでした。」・level unmeasured
    だった（E-0011-data/ledger-ea819881-after-share.json）。sim-sandbox E-0012（2026-11-06・campaign
    c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版 820ca694） の教員も同じ文を読んだ。
resolution:
  perspective: [canonical_source, guardrail_fix]
  note: >-
    文と段階が言う軸の判定を comparator.statement_axis 1
    か所に置いた（一致が測れていれば一致、未測定で記載値が測れていれば記載値、どちらも無ければ一致の未測定）。comparison_statement・facts
    の重複畳み（statement_fact）・ledger_candidates_for_run の level
    が同じ判定を読む。記載値の軸の文は「理論モジュール『…』について、模擬観測は論文の記載値と一致しています。」で、閉世界・数値なし（SB1）。候補に level_axis（agreement /
    reference）を足した。修正前に保存された run の文は共有時に service.candidate_statement が直す。確定の上限（indirectly_supported
    止まり）は不変。相対差の数値は文に入れない（SB1 の事実文は数値なし・教員向けの数値は SB6 の指標カタログの経路）。実機（砂場 api-server・2026-11-06）: st-11 が E-0012 の
    d5b1d425 と同じ payload で run 798206a0 を作って共有し、候補 83548810 はlevel match・level_axis
    reference・文「…について、模擬観測は論文の記載値と一致しています。」（sim-sandbox E-0011 の追記）。
  landed_in:
    - "backend/core/simulation_bridge/comparator.py"
    - "backend/core/simulation_bridge/service.py"
    - "backend/core/simulation_bridge/store.py"
    - "backend/tests/test_simulation_bridge_reference_axis_statement.py"
    - "docs/features/simulation_bridge_design.md §4.5"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "教員の画面での候補の読まれ方（uxsim の教員ペルソナでの再実施はしていない）"
      - "配線ありで一致と記載値の両方が測れた実行は従来どおり一致の軸を言う（記載値の段階は候補の文に出ない）"
related: [IK-1164]
view_of: []
history:
  - date: '2026-11-06'
    field: status
    from: open
    to: resolved
    reason: >-
      文と段階が言う軸の判定を comparator.statement_axis に寄せ、記載値の軸の文・段階・level_axis を候補に入れた（episteme-graph の本コミット）。
---

## 課題

症状: 配線なしで記載値と比べ「記載値との一致: 一致」だった実行を共有すると、台帳の候補の文が「一致の度合いは測れませんでした」、
段階が unmeasured になり、教員には何も確かめていない実行に見える。

原因（確定）: 共有が候補を作る判定（3 軸）と、候補の文・段階を作る判定（一致の軸だけ）が別々にあった。

## 発見の観点

ペルソナの通しで共有した候補の文と、実行の段階表示を突き合わせた（reproduction）。砂場 DB の台帳行で level と statement を確かめた（data_inspection）。

## 解決の観点

文と段階が言う軸の判定を 1 か所（statement_axis）に寄せ、実行の文・facts の畳み・候補の level が同じ判定を読むようにした（canonical_source）。
数値は文に入れない（SB1）。テストで記載値の軸の文・段階・旧形式の文の書き換え・閉世界の前置きを固定した（guardrail_fix）。

## 一般化

複数の評価軸を持つ結果を 1 文に要約する箇所全般で再発しうる。確かめ方: 軸ごとに片方だけ測れた結果を作り、要約文と段階が
処理を起こした理由の軸を言うかを見る。
