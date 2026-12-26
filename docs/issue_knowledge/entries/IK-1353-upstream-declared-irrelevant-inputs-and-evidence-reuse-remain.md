---
id: IK-1353
title: "式の手順に、構造の手掛かりでは見分けられない無関係な入力（上流の宣言・直前にある同名の別物の定義）と、根拠の文の使い回しが残る"
status: open
recorded_at: 2026-12-05
resolved_at: null
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §8"
feature_context:
  realizing: "論文の式どうしの導出のつながりと根拠の文を、手法の型・攻略の読み取りの材料にする"
  layers: [pipeline_a, theory_artifacts]
classification:
  axes:
    processing: [unknown]
    structure: [unknown]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: low
    structure: low
    connection: medium
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 無関係な入力は、式の意味づけの段（LLM）が前向きに宣言した入力と、直前にある同名の別物の定義で、構造の手掛かり
    （順・直前の定義・循環）では見分けられない。根拠の文の使い回しは、手順に根拠の文を割り当てる段が、冒頭の枠組みの文や定義の文を多くの手順に
    共通に付けている。どちらも出どころの段（宣言を作るプロンプトか、根拠を割り当てる規則か）を特定していないので、全軸 unknown。
    手順ごとに宣言の元（equation_semantics の出力）と根拠の割り当ての経路を辿れば確定する。
generalization:
  level: repo_pattern
  general_form: "生成器が宣言した関係・同じ名前の別物どうしの関係と、共通の文を多くの項目に割り当てた根拠が、構造の検査では見分けられずに材料として残る"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: >-
    shared_symbol の是正のあとに残った指摘のうち、上流の宣言（derivation_step）由来のものは前向きで内容だけが無関係、
    shared_symbol 由来のものは直前の定義だが別の文脈の同名の記号だった。
    再点検で、冒頭の枠組みの文や定義の文が多くの手順の根拠に使い回されている論文が残っていた（557e7ed5・06b3d852 は本文の文が根拠に無い）。
resolution:
  perspective: [pending]
  note: >-
    未解決。式の是正（IK-1350）は上流の宣言の中身を変えない方針で、根拠の文の割り当ては範囲外だった。
  landed_in: []
related: [IK-1350, IK-1352]
view_of: []
history: []
---

## 課題

- 上流の AI が前向きに（定義が前にある向きで）宣言した入力のうち、内容が無関係なものが残る。文書の順・循環では見分けられない。
- `shared_symbol` でも、使う式の直前にある定義だが別の文脈の同名の記号は残る（557e7ed5 のブレーンワールドの K がホルンデスキの
  ラグランジアンの入力に付く・e117161b の図の殻の位置の手順に Zel'dovich 速度が付く・83d927b7 の A・β の取り違え）。
- 手順の根拠の文に、冒頭の枠組みの文や定義の文が何度も使い回される。根拠が式の LaTeX だけで本文の文が無い論文もある。

型を読み取る AI は根拠の文を手掛かりにするので、使い回された文からは手順ごとの違いが読めない。

原因は仮説の段階で（出どころの段を特定していない）、分類（`pattern`）は仮置き。原因が確定したら付け直す。

## 発見の観点

再点検（`data_inspection`）で、shared_symbol の是正で消えなかった指摘を出所ごとに分けた。

## 解決の観点

未解決。何が分かれば解けるか: 宣言を作る段（式の意味づけ）の入力に何が渡っているか、根拠を手順に割り当てる経路がどこで
共通の文を選んでいるか。後者は、手順の入出力の式の前後の文を根拠にする案がある（再点検の提案）。

## 一般化

構造の検査は形の誤り（順・循環）しか拾えない。生成器が宣言した関係の中身の誤りと、共通の文の使い回しは、原文との突き合わせで
しか見えない。読み取りの材料にする前に原文と並べる。
