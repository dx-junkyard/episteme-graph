---
id: IK-1300
title: "式の手順の操作の語が、式の要約文に特定の文字列が含まれるかで決まり、アイコンの族が中身と合わない"
status: open
recorded_at: 2026-11-30
resolved_at: null
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "理論の構成図と手法のカードで、式の手順に工程の型（定義・正規化・近似…）を付ける"
  layers: [pipeline_a, graph_review]
classification:
  axes:
    processing: [logic]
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
    処理軸 logic — 操作の語を決める関数が、式の種別より先に、要約文と理由文の中の文字列（normaliz / approximat /
    solve / constrain …）の包含で語を返す。「くりこみ」や「〜近似のもとで」と書かれた定義の式が、正規化・近似になる。
    接続軸 meaning — 後段（工程の型のアイコン・理論モジュールの工程の言葉）は、この語を「その手順でした操作」として読む。
    構造軸・統制軸は見たが要素なし（語彙と持ち場は足りており、順序や確定の担当の問題でもない）。
generalization:
  level: general
  general_form: "説明文に現れる語の包含で分類を決め、説明の対象を述べているだけの語を、行った操作として数える"
pattern: substring-match-false-positive
discovery:
  perspective: [data_inspection, trace_walk]
  note: >-
    取り込み済みの論文の式の手順を全件、読み取り係に読ませ、解析が付けた語と中身を突き合わせた。正規化は過半、
    近似・代入・求解・制約の適用も 2〜3 割が合っていなかった。語を決める関数を読んで原因を確かめた。
resolution:
  perspective: [pending]
  note: >-
    式の種別を先に見る規則に替えても一致はほとんど上がらなかったので、規則の差し替えでは直らない。手法のカードの
    設計では、型の読み取りと一緒に族も読み直して候補にし、教員の確定でアイコンに反映することにした（未実装）。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

理論の構成図のアイコン（工程の族）は、解析が式の手順に付けた操作の語から決まる。その語が中身と合っていない手順が多い。
語を決める関数（`src/episteme_graph/agents/derivation_chain/agent.py` の `_infer_operation`）は、式の要約文と理由文に
`normaliz`・`approximat`・`solve`・`constrain` などの文字列が含まれるかを先に見る。要約が「くりこみの条件」「〜近似での定義」
「パラメータへの制約」に触れているだけで、その式の手順が正規化・近似・制約の適用になる。

## 発見の観点

手法のカードの型の語彙を確かめるために、全手順を読んで型を当てた。解析の語と読み取りの結果を突き合わせると、
食い違いが特定の語に偏っていた。

## 解決の観点

未解決。設計書 §4.3（型の読み取りと一緒に族を読み直す）と §19.2（実測）に扱いを書いた。A層の関数そのものを
語の境界つきの照合に直すか、式の種別を主にするかは、再解析したときの語の変わり方を実測してから決める。

## 一般化

frontmatter の general_form のとおり。
