---
id: IK-1400
title: "グラフ全体の AI 対話が、同じ画面の構成図・論文の順に出ている式を「グラフには現れていません」と答えた"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/graph_dialogue_review_design.md §19"
feature_context:
  realizing: "教員がグラフレビューで論文の理論構造を見ながら、AI と論文全体について対話する"
  layers: [graph_review, deliberation_w]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 論文層（章ごとの式・二層説明）と理論モジュール（外へ出す式・結果の式）は同じ画面に出ていたが、
    グラフ全体対話の grounding（graph_grounding_to_text）は主グラフの段の箱・関係・読み方だけを渡し、式の層を一度も渡していなかった。
    開発 DB の LQG 3 本で grounding を組み直し、式（a_j=√(j(j+1))・Z_C・修正フリードマン方程式）が材料に 1 つも無いことを確かめた。
    構造は medium（主グラフが段の固定語彙に集約される設計 #308 そのものは正しい）。
generalization:
  level: repo_pattern
  general_form: "画面が見せている層と、同じ画面の AI 対話に渡す材料の層が一致せず、AI が見えている物を「無い」と答える"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report, data_inspection]
  note: "ループ量子重力の論文を読む若手研究者役 3 名が共通して、構成図・論文の順に出ている式についてグラフ全体対話に聞き「このグラフには現れていません」と返された。"
resolution:
  perspective: [carry_through, explicit_contract]
  note: >-
    route が論文層を 1 ターン 1 回だけ組み（画面文脈の解決と共有・artifact は理論モジュールに渡して読み直さない）、
    graph_dialogue.build_equation_digest が既存の表示ラベル（equation_display_label 済み）と LaTeX の短い形・章・説明の 1 文を
    予算（コード定数）の中で選んで論文の事実の区画「この論文の式」に載せる。優先は 理論モジュールの外へ出す式・結果の式 → 印字番号 →
    章の代表。載せきれないときは「ほかにも式があります」の 1 行（数なし）。プロンプトに「材料に無い式は『渡された材料には見当たりません』
    と述べ、論文に無いとは言わない」を足した（既存の契約フレーズは逐語のまま）。
  landed_in:
    - "backend/core/deliberation/graph_dialogue.py"
    - "backend/api/routes/deliberation.py"
    - "backend/api/routes/theory_components.py"
    - "backend/tests/test_graph_dialogue_equations.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "実機の LLM 応答（live 呼び出しをしていない）"
      - "学習側の論文との議論で同じ式を「論文に無い」と答えた経路（根が別 — 本文の検索に当該チャンクが入らなかった可能性。未是正）"
      - "式の多い論文で 1 ターンの応答時間・メモリが増えないこと（論文層は以前も画面文脈付きのターンで組んでいた）"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "式の読み手を新しく書かず、論文層 DTO（表示ラベルの正本）を grounding に通した。"
related: []
view_of: []
history: []
---

## 課題

グラフレビューの「グラフ全体」の AI 対話が、同じ画面の構成図（理論モジュール）や「論文の順」に出ている式について聞かれると
「このグラフには現れていません」と答えた。主グラフは段の名前の箱 4〜数個で、式は 1 つも材料に入っていなかった。

## 発見の観点

開発 DB（読み取りのみ）から 3 本の graph_json・論文層・理論モジュールを取り出し、`build_graph_grounding` → `graph_grounding_to_text` を
そのまま組んで中身を読んだ（式の区画が無い・式詳細層は「展開していません」の 1 行だけ）。

## 解決の観点

論文層の `equations` 表と被覆の式を、論文の事実の区画に載せた。教員が画面で見ている層と AI の材料の層を揃えた。

## 一般化

画面に AI 対話を置くとき、AI に渡す材料はその画面が見せている層と揃える。画面に出ている物を材料に入れていなければ、AI は見えている物を
「無い」と答える。材料の予算で切るときは、切った事実を数なしの 1 行で言う。
