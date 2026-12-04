---
id: IK-1320
title: "攻略の型のカード・攻略の表・2 本の論文の比較が確定した読み取りだけを見て、候補しか無い論文では何も出なかった（空間は候補も見せていた）"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "攻略の型のライブラリの教員の面（カードの現れる論文・攻略の表・同じ妨げの別の攻略・2 本の論文の比較の攻略）"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [responsibility]
    connection: [condition]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 condition — 学習者向けの規則（AK-O1 = 学習者に届くのは確定だけ）が、教員の面の読み出し（load_confirmed_readings）にも
    条件として渡っていた。同じ読み取りを空間は候補も含めて見せるため、画面ごとに「現れる論文」が食い違った。
    構造軸 responsibility — 確定だけに絞る判断が、宛先（学習者 / 教員）ではなく store の関数名の側に置かれていた。
    処理・統制の軸は見たが要素なし（集計・遷移は正しい）。
generalization:
  level: repo_pattern
  general_form: "ある宛先向けの絞り込み規則を共有の読み出し関数に焼き込むと、別の宛先の面にも同じ絞り込みがかかり、隣の面と食い違う"
pattern: condition-not-propagated
discovery:
  perspective: [boundary_walk, symptom_report]
  note: "ペルソナ周回で、空間では候補として並ぶ論文がカード・比較・攻略の表では消える（P1 P3 P4 P6）ことを突き合わせた。"
resolution:
  perspective: [first_class_state, guardrail_fix]
  note: >-
    store に状態を引数で受ける load_readings を足し（確定だけの load_confirmed_readings は学習者向けの wrapper として残す）、
    教員の面は確定と候補を分けて取り、候補は「候補（未確認）」の段として確定の段の下に分けて並べる（確定の段に出た論文は繰り返さない）。
    確定の例が無く候補だけがあるときは、事実文で「候補はあります」と言う。学習者向けの経路が候補を読まないことはガードレールで固定。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/readings_store.py"
    - "backend/core/attack_patterns/derive.py"
    - "backend/core/attack_patterns/projection.py"
    - "backend/api/routes/attack_patterns.py"
    - "backend/core/paper_compare/__init__.py"
    - "frontend/public/js/method-card.js"
    - "frontend/public/js/admin-paper-compare.js"
    - "backend/tests/test_attack_patterns_teacher_candidates.py"
  verification:
    methods: [guardrail]
    unverified:
      - "稼働中の API・実機の画面では確かめていない（反映には api-server の再起動と frontend の再ビルドが要る）"
related: [IK-1317]
view_of: []
history: []
---

## 課題

攻略の型のカードの「現れる論文」、攻略の表、「同じ妨げに別の攻略を当てた論文」、2 本の論文の比較の「攻略」は、確定した読み取りだけを
読んでいた。AI の読み取りが候補のまま残る段階では、どの論文にも何も出ず、同じ候補を並べる知識の空間と食い違った。

## 発見の観点

同じ読み取りを、空間・カード・比較・表の 4 つの面で突き合わせた。

## 解決の観点

確定だけに絞るのは宛先（学習者）の規則として wrapper に残し、教員の面は状態を引数で選んで、確定と候補を別の段に並べる。

## 一般化

宛先ごとの絞り込みは、共有の読み出しに焼き込まず、宛先の側で選ぶ。宛先を越えないことはガードレールで固定する。
