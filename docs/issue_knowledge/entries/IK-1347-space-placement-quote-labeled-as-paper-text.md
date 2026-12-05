---
id: IK-1347
title: "知識の空間の分野の行で、位置づけの根拠の引用（解析がまとめた主張・再構成文からの引用）に「論文の文」の札を付けた"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [meaning]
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
    接続軸 meaning — 位置づけの根拠の引用は、配置の生成が材料（解析がまとめた主張・論文全体の再構成文）に対して逐語を確かめたもので、論文の原文に対してではない。知識ランドスケープの層は出所の印（論文の主張からの引用 / 再構成文からの引用 / 原文の逐語とは限らない）を自分で持っているのに、空間は「逐語を確かめた引用」を「論文の逐語」と読み替えて札を付けた（sources.load_placements）。同じ周回で攻略の読み取りの行に同じ型（IK-1333）を直したが、分野の行は別の読み取り関数で、直しが及んでいなかった。処理・構造・統制は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "「逐語を確かめた」という検査の相手が原文か中間の生成物かを区別せずに、原文の札を付ける"
pattern: projection-mistaken-for-source
discovery:
  perspective: [symptom_report, data_inspection]
  note: "第 3 周の懐疑派の再演で、空間の分野の行の札と、位置づけの画面が同じ文に付けている出所の印が食い違うと指摘された。"
resolution:
  perspective: [canonical_source, single_point_fix]
  note: "分野の行の引用は「論文の文」と言わず、知識ランドスケープの出所の印（landscape.schema.evidence_source_label）をそのまま札にする。あわせて、攻略の読み取りの行で段落しか取れないときは、段落の中に見つかった当の文（逐語の切り出し）を出し、段落の頭で切って別の文が根拠に見えるのを防ぐ（derive.pick_source_quote が sentence を返す）。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/sources.py"
    - "backend/core/knowledge_space/builder.py"
    - "backend/core/attack_patterns/derive.py"
    - "backend/tests/test_knowledge_space_wave2.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "手法の行の札（型の読み取りの根拠が論文の文か解析の要約か）の判定は、今回の見直しの対象にしていない"
related: [IK-1333, IK-1315]
view_of: []
history: []
---

## 課題

分野の行に添える引用を「論文の文」と呼んでいたが、引用の相手は論文の原文ではなく、解析がまとめた主張や再構成文だった。

## 発見の観点

第 3 周の懐疑派の再演で、空間の札と、位置づけの画面の出所の印が同じ文で食い違うと指摘された。

## 解決の観点

出所の印は、その引用を作った層が持っている印をそのまま使う。空間の側で言い換えない。

## 一般化

同じ型を 1 つの読み取り関数で直したら、同じ欄に流れ込むほかの読み取り関数も同じ規則で見直す。
