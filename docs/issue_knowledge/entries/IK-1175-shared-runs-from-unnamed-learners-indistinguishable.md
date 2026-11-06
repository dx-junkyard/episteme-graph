---
id: IK-1175
title: "共有した学習者が名前を登録していないと教員の一覧で全員「名前を登録していない利用者」と表示され、複数の共有された実行を教員が誰のものか区別できない"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/features/account_lifecycle_management_design.md"
feature_context:
  realizing: "教員が共有された実行の一覧から、学習者ごとに実行を読み分けて判断する"
  layers: [simulation_bridge_sb, account_lifecycle]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: low
    governance: low
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 構造軸 representation — 共有者の表示は users.profile_name だけで、空なら「名前を登録していない利用者」（ログイン ID にフォールバックしない=
    設計どおり）。名前の無い利用者どうしを区別する表現（コース内の通し番号など、ID を出さない区別子）が無い。砂場の uxsim
    アカウントが名前を登録していないことが発現の条件で、実運用でどれだけ起きるかは見ていない。確定に要る確認: 受講者が名前を登録しないまま共有する経路が実運用にあるか（受講登録で名前が必須か）。
generalization:
  level: repo_pattern
  general_form: "識別子を出さない方針の表示で、名前の無い利用者がすべて同じ語に畳まれ、読み手が別人の記録を区別できない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [reproduction]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の run 1 手 3 と機構の確認（20261106T142730Z-90196）手 3。共有された実行 3 件がすべて「名前を登録していない利用者」。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: 名前が無い共有者にコース内の区別子（「名前未登録の受講者 1」等、ID を出さない）を付ける。受講時に名前の登録を促すのが先かもしれない。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 教員の共有一覧で、名前を登録していない学習者の実行がすべて同じ表示になり区別できない。

原因（仮説）: 名前の無い利用者を区別する表現が無い（basis）。uxsim アカウントの名前未登録が発現の条件。

## 発見の観点

教員ペルソナの通しで一覧を読んだ（reproduction）。

## 解決の観点

未解決。実運用で名前未登録の共有が起きるかの確認が先。

## 一般化

識別子を伏せた表示全般で再発しうる。確かめ方: 名前の無い利用者を複数作って同じ一覧に並べ、区別できるかを見る。
