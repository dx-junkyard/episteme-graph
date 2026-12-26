---
id: IK-1372
title: "分野の地図を凍結した直後、arXiv 分野購読のキーフレーズ候補が日本語の地図ラベル（「ホロノミー」等）だけで、検索語として使えなかった"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §27"
feature_context:
  realizing: "凍結した分野の地図の概念から、arXiv の分野購読とレーダーの検索語の候補を供給する"
  layers: [paper_discovery, paper_radar, field_atlas_s]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 骨格の概念は学習者向けの日本語のラベルしか持たず、英語の検索語を置く場所が無かった。接続軸 contract —
    供給側（vocab の骨格供給・レーダー段②）がラベルをそのまま渡し、後段の arXiv の検索語としての契約（英字を含む句）を確かめていなかった。
    同じラベルの読み出しが 2 経路にあった。処理・統制は見たが要素なし。
generalization:
  level: general
  general_form: "利用者向けの表示ラベルを、別の言語・別の契約を持つ外部検索の語としてそのまま流用する"
pattern: contract-changed-one-side
discovery:
  perspective: [symptom_report]
  note: "LQG の周回で教員役 T1 が分野の地図を凍結し「arXivから探す」を開くと、候補 31 件が日本語の地図ラベルで、英語で効くのは手で登録した別名 3 件だけだった（uxsim/runs/lqg_loop/r1/T1.md 所見 2）。"
resolution:
  perspective: [representation_change, canonical_source]
  note: >-
    骨格の概念に任意の欄 search_terms（英語の検索語）を足し、骨格の生成（AI）が draft に候補として書く（確定は凍結 = 人）。供給は正本
    core.atlas.concept_search_terms（search_terms → 英語のラベル → ラベルの括弧内の英語）1 本に寄せ、分野購読とレーダー段②が通る。
    英字を含まない語は全供給元で候補に出さず、英語の検索語も英語の確定別名も無い概念は missing_english_note で事実として言う。
  landed_in:
    - "backend/core/atlas.py"
    - "backend/core/atlas_generator.py"
    - "backend/core/paper_discovery/vocab.py"
    - "backend/core/paper_discovery/radar.py"
    - "backend/api/routes/paper_discovery.py"
    - "frontend/public/js/admin-paper-discovery.js"
    - "backend/tests/test_paper_discovery_supply_terms.py"
  verification:
    methods: [guardrail]
    unverified:
      - "AI が骨格の生成で search_terms を実際に書くか（LLM 未呼び出し）"
      - "既存の凍結骨格（astrophysics・particle_physics・loop_quantum_gravity）は search_terms を持たない — 英語の別名の登録か次版の draft で足すまで、事実文が出るだけ"
      - "画面の事実文の表示（実機未確認・再起動後）"
      - "骨格の JSON エディタ以外の編集経路（AI アシストの JSON Patch）で search_terms を直せるか"
related: [IK-1373]
view_of: []
history: []
---

## 課題

凍結直後の分野購読のキーフレーズ候補が「ホロノミー」「スピンネットワーク」「インタートワイナー（節点の SU(2) 不変テンソル）」等の
日本語の地図ラベル 30 件で、arXiv の検索語として使えなかった。論文レーダーの段②（確認済みの配置の骨格ノード）も同じラベルを渡していた。

## 発見の観点

T1 の画面の所見と `GET …/keyphrase-candidates` の応答（source: skeleton 30 件・alias 3 件）。

## 解決の観点

骨格に英語の検索語の欄を持たせ、供給を 1 つの関数に寄せた。ラベルの括弧内の英語（「密度化三脚場（densitized triad）」）は決定論で取り出す。
括弧の外の英字の断片（「EPRL 模型」の EPRL・「LOST 定理」の LOST）は主語を失った断片なので取らない。

## 一般化

表示のための語（利用者の言語）と、外部の仕組みに渡す語（別の言語・別の契約）は別の欄に持ち、流用しない。
