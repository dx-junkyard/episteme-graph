---
id: IK-1313
title: "知識の空間に、行き先（グラフレビュー）では開けない論文が出た（空間の「読める論文」がコース経由の開示を含んでいた）"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先までたどる面）"
  layers: [auth_visibility, graph_review]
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
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 condition — 空間は学習者の RAG 用の可視集合（コース経由の開示を含む）を使い、行き先は論文単位の権限で判定していた。同じ「読める」の条件が入口と行き先で違った。構造軸 responsibility — 研究の面の可視集合を宣言する正本が無く、各面が手近な関数を選んでいた。処理・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "入口と行き先が別々の関数で可視性を判定すると、入口で見えて行き先で開けない対象が生まれる"
pattern: entry-scope-mismatch
discovery:
  perspective: [invariant_audit, reproduction]
  note: "ペルソナ周回の審判が、公開テンプレートのコースのソースに入った他の教員の private 論文が空間に出て、グラフレビューでは 404 になるのを DB と API で確かめた。"
resolution:
  perspective: [canonical_source, fail_closed]
  note: "services に研究の面の可視集合 list_research_visible_document_ids（所有・public・グループ・論文の共有だけ）を足し、空間の route は visible_document_ids の 1 か所でそれだけを使う。既存の list_visible_document_ids は学習者の RAG 用として変えない。"
  principles: []
  landed_in:
    - "backend/api/services.py"
    - "backend/api/routes/knowledge_space.py"
    - "backend/tests/test_knowledge_space_api.py"
  verification:
    methods: [guardrail]
    unverified:
      - "攻略の型・ライブラリ・位置づけの面の寄せ替えは別の担当（C）。オーナー判断 Q1 の裁定は未了"
      - "実機の画面での確認はしていない（開発 DB の SELECT で、コース経由だけの 1 本が外れることを確かめた）"
related: []
view_of: []
history: []
---

## 課題

知識の空間で、別の教員の private 論文が点として出た。グラフレビューで開こうとすると 404 になった。

## 発見の観点

ペルソナ周回の審判が、公開テンプレートのコースのソースに入った他の教員の private 論文が空間に出て、グラフレビューでは 404 になるのを DB と API で確かめた。

## 解決の観点

services に研究の面の可視集合 list_research_visible_document_ids（所有・public・グループ・論文の共有だけ）を足し、空間の route は visible_document_ids の 1 か所でそれだけを使う。既存の list_visible_document_ids は学習者の RAG 用として変えない。

## 一般化

研究の面で論文を並べる新しい面は、行き先の権限判定と同じ可視集合（論文単位で開ける論文）を 1 か所の関数から取る。
