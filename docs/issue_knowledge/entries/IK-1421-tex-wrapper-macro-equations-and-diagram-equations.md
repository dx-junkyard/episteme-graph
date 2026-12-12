---
id: IK-1421
title: "TeX 読み取りで、引数で式を包む別名マクロ（\\eq{…} / \\eqs{…}）が開かれず式が地の文に流れ、図だけの「式」と式の中の画像は式として解析に回っていた"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md"
feature_context:
  realizing: "TeX 原稿から式を式ブロックとして切り出し、意味解析・要約の材料にする"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [representation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — 構造の別名の展開が引数なしの \\be 型だけで、\\def\\eq#1{\\begin{equation}#1\\end{equation}} のような包みマクロを開かず、LN5（2611.39722）は式ブロック 0 で式が本文の断片になった（要約の材料が崩れた式）。構造軸 representation — 描画（picture・includegraphics）だけの辺を持つ式を、式として表す以外の受け皿で持っていなかった。
generalization:
  level: general
  general_form: "原稿の構造を決める別名の展開を、引数を取らない形だけに限ったため、引数を取る同じ役割の別名で構造が丸ごと落ちる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, data_inspection]
  note: "頭脳 M5 の報告（F10・mailbox seq 16951・17132・17140・17183・17280・17303・17305）。MinIO の原稿（読み取り）を build_structure_from_tex_archive に通し、LN5 の式ブロック 0 と \\Gamma_5 = [diagram] 型を確かめた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    _expand_structural_aliases に包みマクロ（置き換え先が \\begin/\\end・引数・\\label{#n}・ほかの包みマクロだけ、包む環境は数式系に限る）の展開を足した（LN5 は式ブロック 0 → 67）。式の中の \\includegraphics（\\raisebox 込み）は描画の印に置き、描画だけの辺があり中身の辺が 1 つ以下の式（is_drawing_only_equation）は式として数えず unknown ブロック（raw.drawing_equation・latex を保持）で残す。図を挟んで両辺がある式は式のまま。j^± の因子 j の欠落・μ̄_1 c_3 の添字は原稿そのものの書き方で、読み取りの誤りではない。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_lqg_material_ik1421.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "既存教材への反映（document_structure から作り直す再解析が要る。2611.39722・1102.3660・1004.1780）"
      - "Les Houches（2607.22412）の原稿は取り出していない"
      - "描画の注記ブロック（unknown）を図の一覧に結ぶこと（図として画像化はしていない）"
related: [IK-1380, IK-1384]
view_of: []
history: []
---

## 課題

TeX 読み取りで、引数で式を包む別名マクロ（\\eq{…} / \\eqs{…}）が開かれず式が地の文に流れ、図だけの「式」と式の中の画像は式として解析に回っていた。

## 発見の観点

頭脳 M5 の報告（F10・mailbox seq 16951・17132・17140・17183・17280・17303・17305）。MinIO の原稿（読み取り）を build_structure_from_tex_archive に通し、LN5 の式ブロック 0 と \\Gamma_5 = [diagram] 型を確かめた。

## 解決の観点

_expand_structural_aliases に包みマクロ（置き換え先が \\begin/\\end・引数・\\label{#n}・ほかの包みマクロだけ、包む環境は数式系に限る）の展開を足した（LN5 は式ブロック 0 → 67）。式の中の \\includegraphics（\\raisebox 込み）は描画の印に置き、描画だけの辺があり中身の辺が 1 つ以下の式（is_drawing_only_equation）は式として数えず unknown ブロック（raw.drawing_equation・latex を保持）で残す。図を挟んで両辺がある式は式のまま。j^± の因子 j の欠落・μ̄_1 c_3 の添字は原稿そのものの書き方で、読み取りの誤りではない。

## 一般化

原稿の構造を決める別名の展開を、引数を取らない形だけに限ったため、引数を取る同じ役割の別名で構造が丸ごと落ちる。
