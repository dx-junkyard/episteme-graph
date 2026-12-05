---
id: IK-1172
title: "検証シミュレーションの画面から判断した観測系の主張の台帳へ辿る導線が無く、その主張は原稿スタジオの支える主張にも前提の地図にも出ないため、教員が確定の結果（検証状態の変化）をどの画面でも確かめられない"
status: resolved
recorded_at: 2026-11-06
resolved_at: 2026-11-07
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
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 target — 候補の判断の画面は主張の台帳への参照（リンク）を出さない。観測系の主張（ea819881）は原稿スタジオのノードの「支える主張」に入っておらず、台帳行は course_id ''
    のため前提の地図（コースの台帳の散布図）にも出ない。台帳は API では読めるが、画面の経路がどこからも届かない。確定に要る確認:
    観測系の主張がスタジオの支える主張に入らない理由（主グラフのノードに紐付かない主張か）と、台帳行の course_id が空になる経路（共有で作った行にコースが入らない）。
    確定（2026-11-07・解決時）: 導線が無いことは確定。course_id の仮説は棄却 — 前提の地図（assumption-atlas）・未検証合意リスト
    （open-assumptions）は IK-0852 以降コースの教材の document 集合で範囲を取り、台帳行の course_id 列では絞らない（コード読み）。
    ea819881 が前提の地図に出ないのは course_id ではなく母集団の規則（load_score のある高負荷の点と確定した前提だけ — IK-1182）。
    共有の経路は run の course_id を ensure_ledger_row に渡しているが、行が既にあれば ON CONFLICT DO NOTHING で既存の空の
    course_id が残る（E-0011 の行は共有より前に教員の実行などで作られていたとみられる）。範囲に効かないので変えていない。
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
  perspective: [canonical_source, guardrail_fix]
  note: >-
    IK-1182 と同じ着地。検証シミュレーションの管理画面の区画 4「台帳の候補（学習者が共有した実行）」の主張ごとに
    ［この主張の台帳を開く］を置き、その行の下に前提の地図と同じ台帳の区画（検証状態・スコープ・根拠の線）を描く。判断済みの
    主張の行にも出し、確定・見送りのあとは開いている台帳を読み直すので、判断の結果（検証状態）をその場で確かめられる。
    区画 3 の観測系の主張の各行にも［台帳を開く］を置いた。「共有で台帳行を作るときに run の course_id を入れる」は行わない
    （basis の確定のとおり、course_id 列は前提の地図・未検証合意リストの範囲に効かない）。
    実機確認（2026-11-07）: 運転側の内蔵ブラウザで ura-dev 4e29d407 を再ビルドした砂場を開き、区画 3 に観測系の主張 7 件と各行の［台帳を開く］、区画 4 に［この主張の台帳を開く］が出て、M_max の結果の文の台帳の区画が描かれ根拠の線の種別に外部検証が出た。教員ペルソナの再演 sim-sandbox E-0016（te-03・runs 20261106T231116Z-54522 / 20261106T231322Z-54719）で、2 run とも手 5 の［この主張の台帳を開く］の一操作で結果の文の台帳に届いた（既存の外部検証の線と同内容と判断して記帳は見送った）。
  landed_in:
    - "5b0df78f"
    - "129a2f37"
    - "frontend/public/js/admin-simulation-bridge.js"
    - "uxsim/runner/simlab_exec.py"
    - "docs/manual/teacher/27-admin-simulation-bridge.md#simulation-open-claim-ledger"
  verification:
    methods: [guardrail, manual_ui, reproduction_rerun]
    unverified:
      - "判断の直後に開いている台帳が読み直されて検証状態が変わって見えるか（E-0016 の共有 run の候補は判断済みで、判断の手は通していない）"
      - "原稿スタジオの支える主張に観測系の主張が入らない理由（解決に要らないため調べていない）"
related: [IK-1164, IK-1171, IK-1182]
view_of: []
history:
  - date: '2026-11-07'
    field: classification.cause_status
    from: hypothesis
    to: confirmed
    reason: >-
      basis の頭の「仮説:」を外した（確定に合わせる。本文は残し、確定の段落を末尾に足した）。導線が無いことを確定し、course_id の仮説は棄却した（前提の地図・未検証合意リストは台帳行の course_id 列で絞らない — IK-0852）。
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      検証シミュレーションの管理画面の候補の主張から台帳を開く導線を置いた（episteme-graph 5b0df78f / uxsim 129a2f37・IK-1182 と同じ着地）。
  - date: '2026-11-07'
    field: resolution.verification
    from: "methods [guardrail]"
    to: "methods [guardrail, manual_ui, reproduction_rerun]"
    reason: >-
      運転側の内蔵ブラウザでの実機確認（4e29d407 を再ビルド）と、sim-sandbox E-0016 の教員ペルソナ 2 run（判断済みの共有 run を読んだあと、手 5 で一操作で届いた）を足し、unverified から
      実機の描画とペルソナの再演の項目を外した。
---

## 課題

症状: 教員は確定・見送りの後、主張の検証状態の変化をどの画面でも見つけられない。

原因（仮説）: 判断の画面から台帳への導線が無く、観測系の主張がスタジオ・前提の地図の経路に乗っていない（basis）。

## 発見の観点

教員ペルソナの通しで画面を探した（reproduction）。台帳行の course_id を読んだ（data_inspection）。

## 解決の観点

台帳の画面を新しく作らず、前提の地図の台帳の区画を正本としてその場で呼んだ（canonical_source）。先に確かめるとしていた
course_id は、前提の地図の範囲に効かないことをコードで確かめ、直さなかった。静的テストと uxsim の行為で導線を固定した
（guardrail_fix）。

## 一般化

ある画面の判断が別の層の記録を書く仕組み全般で再発しうる。確かめ方: 判断の直後に、判断が書いた記録の画面へ一操作で行けるかを見る。
