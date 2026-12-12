---
id: IK-1445
title: "グラフレビューの中心命題が 200 字で切られ、結論の手前（「…Bekenstein」）で終わっていた"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "要点の帯・詳細ペインで論文の中心命題を結論まで読める"
  layers: [graph_paper_layer, graph_review]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 一覧向けの抜粋（200 字の snippet）を、全文を読ませる面（要点の帯・詳細・吸い込み口）にもそのまま渡し、
    結論の部分が画面に届かなかった。構造軸は low の none（抜粋と全文の 2 欄を分けなかったことを表現の欠落と見るか迷った）。
generalization:
  level: repo_pattern
  general_form: "一覧向けに切り詰めた抜粋を、全文を読ませる面にも流用し、文の肝心な後半が黙って欠ける"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "LQG 周回 第 4 周: 若手が中心命題の文が「…Bekenstein」で切れていると報告。"
resolution:
  perspective: [carry_through]
  note: >-
    論文層 DTO の central_thesis に full_text（上限 CENTRAL_THESIS_FULL_MAX）を足し、admin-graph-review.js の 3 箇所
    （要点の帯・詳細・吸い込み口）が full_text を使う。snippet は一覧向けに残す。admin.html の ?v= を上げた。
  landed_in:
    - "backend/core/graph_paper_layer/schema.py"
    - "backend/core/graph_paper_layer/builder.py"
    - "frontend/public/js/admin-graph-review.js"
    - "frontend/public/admin.html"
  verification:
    methods: [manual_ui]
    unverified:
      - "上限を超える長い中心命題（上限で切れる）"
      - "学習者向けの面（論文層は教員の面だけ）"
related: []
view_of: []
history: []
---

## 課題

中心命題が 200 字で切られ、結論の手前で終わっていた。

## 発見の観点

LQG 周回 第 4 周の若手の報告。

## 解決の観点

論文層に `central_thesis.full_text` を持たせ、全文を読ませる 3 箇所がそれを使う。実機: 若手 3 名が「切れずに読める」と報告。

## 一般化

一覧向けの抜粋を全文の面に流用すると、文の後半が黙って欠ける。
