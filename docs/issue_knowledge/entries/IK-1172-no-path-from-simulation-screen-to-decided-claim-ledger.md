---
id: IK-1172
title: "検証シミュレーションの画面から判断した観測系の主張の台帳へ辿る導線が無く、その主張は原稿スタジオの支える主張にも前提の地図にも出ないため、教員が確定の結果（検証状態の変化）をどの画面でも確かめられない"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/features/knowledge_landscape_design.md"
feature_context:
  realizing: "教員が共有された実行の台帳候補を確定・見送りした後、その主張の台帳で検証状態の変化を確かめる"
  layers: [simulation_bridge_sb, doubt_d, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 接続軸 target — 候補の判断の画面は主張の台帳への参照（リンク）を出さない。観測系の主張（ea819881）は原稿スタジオのノードの「支える主張」に入っておらず、台帳行は course_id ''
    のため前提の地図（コースの台帳の散布図）にも出ない。台帳は API では読めるが、画面の経路がどこからも届かない。確定に要る確認:
    観測系の主張がスタジオの支える主張に入らない理由（主グラフのノードに紐付かない主張か）と、台帳行の course_id が空になる経路（共有で作った行にコースが入らない）。
generalization:
  level: repo_pattern
  general_form: "判断の画面から、判断が書き込んだ記録の画面へ渡る導線が無く、判断の結果を利用者が確かめられない"
pattern: last-mile-missing
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の run 1（20261106T141256Z-88619）手 7〜9 と機構の確認（20261106T142730Z-90196）手 6〜8。te-03 は原稿スタジオ・前提の地図を探したが
    ea819881 は出なかった。台帳行は course_id ''（E-0011-data/ledger-ea819881-after-share.json）。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: 候補の判断の画面に「この主張の台帳を開く」を置く（台帳の画面は既にある）。共有で台帳行を作るときに run の course_id を入れる。
  landed_in: []
related: [IK-1164, IK-1171]
view_of: []
history: []
---

## 課題

症状: 教員は確定・見送りの後、主張の検証状態の変化をどの画面でも見つけられない。

原因（仮説）: 判断の画面から台帳への導線が無く、観測系の主張がスタジオ・前提の地図の経路に乗っていない（basis）。

## 発見の観点

教員ペルソナの通しで画面を探した（reproduction）。台帳行の course_id を読んだ（data_inspection）。

## 解決の観点

未解決。リンクを置くのは小さいが、course_id が空になる経路の確認が先。

## 一般化

ある画面の判断が別の層の記録を書く仕組み全般で再発しうる。確かめ方: 判断の直後に、判断が書いた記録の画面へ一操作で行けるかを見る。
