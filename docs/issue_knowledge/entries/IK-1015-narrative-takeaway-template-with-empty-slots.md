---
id: IK-1015
title: "narrative_annotator の入力で主グラフのノードの teaching_takeaways が主語・目的語の欠けた定型文「Derive from via derive_result」になり、theory_object が演算名（define）、concepts に DSL ノード名（結果側の speed of sound softening）がそのまま入る"
status: resolved
recorded_at: 2026-10-27
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/theory-graph.md"
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "理論操作グラフの主グラフに、読み手向けの narrative 注釈と教育上の要点を付ける"
  layers: [pipeline_a, graph_review]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確認: 要点は derivation_chain/agent.py の定型「Derive {出力の式 ID} from {入力の式 ID} via {操作の列}」で、差し込み欄は初めから
    式 ID。narrative_annotator が内部 ID を外すと欄が空になり、操作が 1 つだけの文は機械文の判定（「->」）にも当たらない。
    辺の reasoning の式 ID の括弧も同じ除去で区切りだけが残る（seq 24736・25085・25215）。theory_object は対象が引けないとき
    操作の動詞で埋まる。IK-0753 の是正（内部 ID と件数の機械文の除去）の後に
    残った別の形の機械文。観察: 頭脳 A 4228 で main が 2 ノードのみ・N2 の teaching_takeaways が「Derive from via derive_result」・
    N1 の theory_object が 'define'・concepts に結果側の DSL ノード名。処理軸 wording = 要点の文の組み立て。接続軸 information =
    入力・出力の名前が要点の組み立てまで運ばれない。構造軸 none（確信度 low: 受け皿の不足かは未確認）。統制軸 none。
generalization:
  level: general
  general_form: "定型文の差し込み欄が空でも文を出し、引けなかった名前の代わりに操作名を対象名に入れるため、人向けの要点が意味の無い文になる"
pattern: fallback-fabricates-missing-link
discovery:
  perspective: [data_inspection]
  note: "第 6 周の前の PINN TeX 再解析で、製品頭脳 A が narrative_annotator の入力（4228）の要点・理論対象を所見に残した（出所: uxsim/runs/round25/BRAIN_NOTES_product_A_r6pre.md）。"
resolution:
  perspective: [single_point_fix]
  note: >-
    narrative_annotator の材料の組み立てで、欄が式 ID だけの定型文を出さず、ID だけの括弧は区切りごと外し、辺の式は印字番号の
    一覧で渡す。操作名・説明文の頭と同じ theory_object は出さない。グラフの成果物の側の値は変えていない。
  landed_in:
    - "src/episteme_graph/agents/narrative_annotator/input_builder.py"
    - "src/tests/agents/narrative_annotator/test_empty_template_slots_ik1015.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機での流し直し"
      - "記号の並びの theory_object（「c, r」）と、結果側の DSL ノード名の concepts は残る"
      - "2 つの段が同じ説明文を持つこと（seq 25215）と段の間の往復辺は IK-0844 の集約の問題として残る"
related: [IK-0753, IK-0571, IK-0844]
view_of: []
history:
  - date: '2026-12-26'
    field: classification.cause_status
    from: hypothesis
    to: confirmed
    reason: "定型の組み立て箇所と ID の除去を読み、再発した依頼の実物で確かめて是正した。"
---

## 課題

症状: narrative_annotator が受け取る主グラフの要点が「Derive from via derive_result」、理論対象が「define」で、注釈の材料にならない。

原因: 差し込み欄が式 ID だけの定型文から、後段が ID だけを外す。理論対象は引けないと操作名で埋まる。

再発（2026-12-26）: 辺の説明の「(, eq_3,, eq_25, …)」と「Derive from via define」（seq 24736・24738・25085・25215）。

出所: uxsim/runs/round25/BRAIN_NOTES_product_A_r6pre.md（4228）。

## 発見の観点

LLM 入力の要点・理論対象を、ノードの式・主張と突き合わせた（data_inspection）。

## 解決の観点

ID を外す段で、ID を抜くと意味が残らない文と括弧をまとめて落とした（single_point_fix）。

## 一般化

引けなかった値の代わりに別の欄の値を入れると、人向けの文が根拠のない文になる。IK-0753（内部 ID の機械文）の後に残った別の形。
