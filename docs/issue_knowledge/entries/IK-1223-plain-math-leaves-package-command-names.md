---
id: IK-1223
title: "構成図の札のプレーンテキスト化がパッケージの命令と詰まった命令を知らず、「vb v」「vb x」や「barW」の残骸を出す"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md §12.7"
feature_context:
  realizing: "理論モジュールの構成図の札に、式の記号をプレーンテキストで載せる"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — theory_modules.schema.plain_math は既知の書体命令だけを剥がし、それ以外の命令は
    バックスラッシュだけを落として名前を地の文に残す。\vb v は「vb v」、\barW は「barW」になった。接続軸 meaning —
    KaTeX の描画経路（IK-1220）とプレーン化の経路で、パッケージ命令の意味の扱いが揃っていなかった。
generalization:
  level: repo_pattern
  general_form: "整形済みの描画とプレーンテキストへの落とし込みが別の規則で原文を読み、片方だけが方言を知る"
pattern: rule-enforced-per-surface
discovery:
  perspective: [symptom_report]
  note: "T2 が構成図の札に「近似: vb v」を見た（uxsim/runs/goal_loop/r1/T2.md 所見 11）。"
resolution:
  perspective: [canonical_source]
  note: >-
    plain_math の先頭で tex_package_macros.expand_package_macros と split_glued_commands（既知の先頭命令 +
    大文字の続きだけを分け直す。\dots・\multimap は壊さない）を通す。A層の正本は関数内 import で使い、
    読めない環境では元のまま（SA層の推移的純粋性検査を壊さない）。canvas_math も plain_math を通るので同時に直る。
  landed_in:
    - "backend/core/theory_modules/schema.py"
    - "src/episteme_graph/agents/tex_package_macros.py"
    - "backend/tests/test_math_macros_core.py"
  verification:
    methods: [guardrail]
    unverified:
      - "構成図の実画面での札の見え方（frontend 再ビルド前・閲覧は未確認）"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "描画とプレーン化が同じ展開規則を使う"
related: [IK-1220, IK-1221, IK-1222]
view_of: []
history: []
---

## 課題

症状: 構成図の札に「vb v」「vb x」が出る。

原因: プレーン化がパッケージの命令を知らず、名前を地の文に残した。

## 発見の観点

ペルソナの所見（symptom_report）。

## 解決の観点

プレーン化の前に描画と同じ展開規則を通す。

## 一般化

同じ原文を複数の形に落とすときは、方言の展開を共通の前処理に置く。
