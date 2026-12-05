---
id: IK-1182
title: "論文の結果の文（main_result・観測系の第 4 段 D）の台帳に、教員画面のどの導線（原稿スタジオのノード→支える主張、前提の地図、未検証合意リスト、検証シミュレーションの管理画面）からも届かず、教員がその文に外部検証の線や判断の結果を記帳・確認できない"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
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
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 target — 結果の文の台帳は API では読み書きでき、学習者の画面（検証シミュレーション・出典）からは選べるが、
    教員の台帳を開く経路はどれもこの文を対象に含まない。原稿スタジオのノードの「支える主張」は式の依存を述べる主張だけを持ち
    結果の文を結び付けていない。前提の地図・未検証合意リストは前提と負荷の計算できた点の一覧で、結果の文は入らない。
    検証シミュレーションの管理画面は候補の見出しに主張の文を出すが、台帳を開く導線を持たない（IK-1172 と同じ弁）。
    確定に要る確認: 支える主張の集合の作り方（ノードと主張の結び付けが結果の文を外す規則か、抽出の欠けか）と、
    前提の地図の点の母集団に main_result の主張が入らない規則。
    確定（2026-11-07・解決時）: 前提の地図（GET /admin/doubt/courses/{id}/assumption-atlas）の点は台帳行のうち
    load_score のある行（前提以外は依存の広がりが high / highest のものだけ）と確定した前提で、負荷の計算に乗らない結果の文は
    規則として入らない（コード読み）。どの経路も結果の文を列挙しないことは E-0013 の API の読みで確かめてある。
    支える主張の集合の作り方は解決に要らないため調べていない（導線を検証シミュレーションの画面に置いた）。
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
  perspective: [canonical_source, guardrail_fix]
  note: >-
    検証シミュレーションの管理画面に、主張の台帳を開く導線を 2 か所置いた。区画 3 の観測系の主張の各行（IK-1183 で結果の文 D 段が
    note つきで並ぶ）に［台帳を開く］、区画 4 の共有された実行の候補の主張ごとに［この主張の台帳を開く］。開くのは前提の地図と同じ
    台帳の区画（doubt-atlas.js renderNodeLedgerSection・対象 claim）で、新しい台帳の画面は作らず既存の区画に委ねた（根拠の線の
    外部検証・検証状態・スコープの記帳はその区画のまま）。台帳の区画はシミュレーションの候補を描かないので、候補の確定・見送りは
    区画 4 の［確定する］［見送る］の 1 つのまま。確定したコードが無く実行の欄が出ないときも主張の一覧と［台帳を開く］を出す
    （教員が自分のコードを持たずに学習者の共有を読む場合）。原稿スタジオに結果の文の区画を置く案は採っていない。
    uxsim に同じ GET を送る行為 admin.simulation.open_claim_ledger（claim_hint）を足し、続く admin.doubt.* が開いた主張に送られる。
    実機確認（2026-11-07）: 運転側の内蔵ブラウザで ura-dev 4e29d407 を再ビルドした砂場を開き、区画 3 に観測系の主張 7 件と各行の［台帳を開く］、区画 4 に［この主張の台帳を開く］が出て、M_max の結果の文の台帳の区画が描かれ根拠の線の種別に外部検証が出た。教員ペルソナの再演 sim-sandbox E-0016（te-03・runs 20261106T231116Z-54522 / 20261106T231322Z-54719）で、2 run とも手 5 の［この主張の台帳を開く］の一操作で結果の文の台帳に届いた（既存の外部検証の線と同内容と判断して記帳は見送った）。
  landed_in:
    - "5b0df78f"
    - "129a2f37"
    - "frontend/public/js/admin-simulation-bridge.js"
    - "backend/core/help_kb/admin_ui_anchors.py"
    - "backend/tests/test_simulation_bridge_ui_static.py"
    - "uxsim/runner/simlab_exec.py"
    - "uxsim/tests/test_ik1182_open_claim_ledger.py"
    - "docs/manual/teacher/27-admin-simulation-bridge.md#simulation-open-claim-ledger"
    - "docs/features/simulation_bridge_design.md §7"
  verification:
    methods: [guardrail, manual_ui, reproduction_rerun]
    unverified:
      - "台帳の区画の記帳フォームの入力が、検証シミュレーションの画面の描き直しのあとも保たれるか"
      - "この導線からの外部検証の線の記帳そのもの（E-0016 のペルソナは 2 run とも既存の線と同内容として記帳を見送った）"
related: [IK-1164, IK-1172, IK-1181, IK-1183]
view_of: []
history:
  - date: '2026-11-07'
    field: classification.cause_status
    from: hypothesis
    to: confirmed
    reason: >-
      basis の頭の「仮説:」を外した（確定に合わせる。本文は残し、確定の段落を末尾に足した）。前提の地図の点の母集団の規則（load_score のある高負荷の点と確定した前提）をコードで確かめた。
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      検証シミュレーションの管理画面に主張の台帳を開く導線を置いた（episteme-graph 5b0df78f / uxsim 129a2f37）。
  - date: '2026-11-07'
    field: resolution.verification
    from: "methods [guardrail]"
    to: "methods [guardrail, manual_ui, reproduction_rerun]"
    reason: >-
      運転側の内蔵ブラウザでの実機確認（4e29d407 を再ビルド）と、sim-sandbox E-0016 の教員ペルソナ 2 run（手 5 で一操作で届いた）を足し、unverified から
      実機の描画とペルソナの再演の項目を外した。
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

台帳の画面を新しく作らず、前提の地図の台帳の区画を正本としてそのまま呼んだ（canonical_source）。導線は結果の文を既に
列挙している唯一の教員画面（検証シミュレーションの観測系の主張の一覧・共有された実行の候補）に置いた。静的テストで
ボタン・区画の差し戻し・マニュアルの節を固定し、uxsim の行為で開いた主張に根拠の線が送られることを固定した（guardrail_fix）。

## 一般化

記録先が利用者ごとに別の画面から選ばれる機能全般で再発しうる。確かめ方: ある利用者が書き込める対象を 1 つ選び、記録を
管理する側の利用者の画面の一覧のどれかにその対象が出るかを見る。
