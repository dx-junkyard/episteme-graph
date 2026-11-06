---
id: IK-1182
title: "論文の結果の文（main_result・観測系の第 4 段 D）の台帳に、教員画面のどの導線（原稿スタジオのノード→支える主張、前提の地図、未検証合意リスト、検証シミュレーションの管理画面）からも届かず、教員がその文に外部検証の線や判断の結果を記帳・確認できない"
status: open
recorded_at: 2026-11-07
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md §4.5"
  - "docs/features/knowledge_transfer_design.md §8.1"
  - "docs/features/stakes_ledger_design.md §4.1"
  - "docs/architecture/persona_enactment_testing_design.md"
feature_context:
  realizing: "教員が研究室の外で確かめた結果や共有された実行の判断を、論文の結果の文（最大質量の値の文）の台帳に記帳し、読み直す"
  layers: [doubt_d, simulation_bridge_sb, frontend_admin_ui]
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
    仮説: 接続軸 target — 結果の文の台帳は API では読み書きでき、学習者の画面（検証シミュレーション・出典）からは選べるが、
    教員の台帳を開く経路はどれもこの文を対象に含まない。原稿スタジオのノードの「支える主張」は式の依存を述べる主張だけを持ち
    結果の文を結び付けていない。前提の地図・未検証合意リストは前提と負荷の計算できた点の一覧で、結果の文は入らない。
    検証シミュレーションの管理画面は候補の見出しに主張の文を出すが、台帳を開く導線を持たない（IK-1172 と同じ弁）。
    確定に要る確認: 支える主張の集合の作り方（ノードと主張の結び付けが結果の文を外す規則か、抽出の欠けか）と、
    前提の地図の点の母集団に main_result の主張が入らない規則。
generalization:
  level: repo_pattern
  general_form: "記録の書き込み先は API と別の利用者の画面にはあるのに、記録を管理する利用者の画面の経路はどれもその対象を列挙せず、記録先へ辿り着けない"
pattern: last-mile-missing
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0013（2026-11-07・campaign c-sandbox-p01-simlab-teacher-ext・te-03-meticulous-seminar・コース 1bad7d9f・
    episteme-graph 720e2786）。te-03 の資格で document ce667c63 の 13 ノードの台帳の支える主張・assumption-atlas（80 点）・
    open-assumptions（83 行）を読み、claim 9c458bf5（M_max=2.06 の main_result）がどこにも無いことを確かめた（PDF 版 7ef9e487 では
    同じ文の別の主張 36eded94 がノード「Diagnostic / application」の支える主張に出る）。ペルソナ run
    20261106T215618Z-26704 手 3〜5（整合関係の台帳 → 前提の地図 → 戻り）と 20261106T215748Z-27314 手 3〜8（整合関係の台帳 →
    前提の地図 → 未検証合意リスト → 戻り）で te-03 は結果の文を見つけられず、run 2 手 6 で「ここに外部検証を記帳すると対象を
    取り違えます」とノードへの記帳を見送った。候補の判断 run 20261106T215946Z-28074 手 7〜9 でも判断した主張の台帳に届かなかった。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: 検証シミュレーションの管理画面の共有 run の候補（主張ごと）に「この主張の台帳を開く」を置く（IK-1172 と同じ弁・
    台帳の画面は既にある）。または原稿スタジオに論文の結果の文の区画を置き、各文から台帳を開けるようにする。
  landed_in: []
related: [IK-1164, IK-1172, IK-1181]
view_of: []
history: []
---

## 課題

症状: 教員は論文の結果の文（M_max の値の文）の台帳をどの画面からも開けず、外部検証の線を記帳する先が主張ではなく
ノードになるか、記帳そのものを見送る。共有された実行の候補を判断しても、判断の結果をその主張の台帳で確かめられない。

原因（仮説）: 教員の台帳を開く経路（ノードの支える主張・前提の地図・未検証合意リスト）がどれも結果の文を列挙せず、
検証シミュレーションの管理画面には台帳への導線が無い（basis）。

## 発見の観点

教員の資格で各経路の一覧を API で読み、対象の主張の有無を突き合わせた（data_inspection）。ペルソナが画面の手順で
探して見つけられないことを 3 run で再現した（reproduction）。

## 解決の観点

未解決。

## 一般化

記録先が利用者ごとに別の画面から選ばれる機能全般で再発しうる。確かめ方: ある利用者が書き込める対象を 1 つ選び、記録を
管理する側の利用者の画面の一覧のどれかにその対象が出るかを見る。
