---
id: IK-1165
title: "台帳候補の文と段階が一致の軸（agreement_level）だけから作られるため、配線なしで記載値と比べて reference の軸が測れている実行の候補が「一致の度合いは測れませんでした / unmeasured」になる"
status: open
recorded_at: 2026-11-06
resolved_at: null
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
  perspective: [pending]
  note: >-
    未解決。候補: 文と段階が言う軸を、共有が候補を作る判定と同じ 3 軸から決める（一致が未測定で記載値が測れていれば記載値の軸）。
  landed_in: []
related: [IK-1164]
view_of: []
history: []
---

## 課題

症状: 配線なしで記載値と比べ「記載値との一致: 一致」だった実行を共有すると、台帳の候補の文が「一致の度合いは測れませんでした」、
段階が unmeasured になり、教員には何も確かめていない実行に見える。

原因（確定）: 共有が候補を作る判定（3 軸）と、候補の文・段階を作る判定（一致の軸だけ）が別々にあった。

## 発見の観点

ペルソナの通しで共有した候補の文と、実行の段階表示を突き合わせた（reproduction）。砂場 DB の台帳行で level と statement を確かめた（data_inspection）。

## 解決の観点

未解決。候補: 文と段階が言う軸を、共有が候補を作る判定と同じ 3 軸から決める（一致が未測定で記載値が測れていれば記載値の軸）。

## 一般化

複数の評価軸を持つ結果を 1 文に要約する箇所全般で再発しうる。確かめ方: 軸ごとに片方だけ測れた結果を作り、要約文と段階が
処理を起こした理由の軸を言うかを見る。
