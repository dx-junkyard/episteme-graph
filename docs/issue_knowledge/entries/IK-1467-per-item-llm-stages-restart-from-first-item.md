---
id: IK-1467
title: "主張の採否と式の意味づけの段に途中経過の保存が無く、中断した run を再開すると判定済みの span・式も全部 LLM に出し直す"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "span や式ごとに LLM を呼ぶ解析の段を、中断のあとに続きから再開する"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [decomposition]
    connection: [none]
    governance: [resume]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    コードで確認した。再開の単位は段の artifact で、artifact は段の完了時にだけ書かれる。役割判定の段だけが段の中の途中経過を持ち
    （IK-0710）、同じ形で項目ごとに LLM を呼ぶ 2 つの段には広げられていなかった。IK-0710 の未確認の欄に「役割判定以外の LLM の段の
    中断費用」と書かれていたものに当たる。
generalization:
  level: general
  general_form: "長い処理の再開単位が内部の呼び出し単位より大きく、中断のたびに完了済みの呼び出しをやり直して費用が重なる"
pattern: unit-of-work-undefined
discovery:
  perspective: [data_inspection, trace_walk]
  note: "IK-1459 で依頼の控えを span ごとに束ねたとき、同じ span の再出題の残りが、中断して段の先頭からやり直した run だと分かった。再開の経路を読み、式の段も同じ形だと確かめた。"
resolution:
  perspective: [order_and_budget, first_class_state]
  note: >-
    役割判定と同じ置き場（run の stage_outputs の途中経過）に、項目ごとの検証済みの結果を入力の内容ハッシュをキーにして残す。
    agent には前回の状態と保存の呼び出し口を受け取る省略可能な引数だけを足し、DB は触らせない。代替の記録は残さない。式の候補 ID は
    実行ごとに変わる乱数入りで、本文中の式では式の ID とプロンプトにも入るため、照合と保存では置き換え記号にして復元時に今回の ID へ戻す
    （これをしないと本文中の式だけ毎回照合が外れる）。作り直し（start_stage）は途中経過を最初に空にする。
  landed_in:
    - "src/episteme_graph/agents/item_checkpoint.py"
    - "src/episteme_graph/agents/claim_qualification/agent.py"
    - "src/episteme_graph/agents/equation_semantics/agent.py"
    - "backend/core/document_pipeline/orchestrator.py"
    - "src/tests/agents/test_item_checkpoint_resume.py"
    - "backend/tests/test_item_stage_checkpoint.py"
    - "docs/pipeline/overview.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実 DB・実 LLM での中断と再開（走行中に止め、同じ span・式の依頼が再来しないこと）"
      - "項目を終えるたびに途中経過の全体を書き直すことの DB 負荷と、行が大きくなる量"
      - "PDF 経路で切り抜いた式の画像が再開時に同じバイト列になること（ならなければ、その式は呼び直しになるだけ）"
      - "中断と再開のあいだに使用モデルを変えた場合（照合に含めないので、前のモデルの結果が残る）"
      - "ほかの項目ごとに LLM を呼ぶ段（チャンクの要約・二層説明・図の解析）の中断費用"
      - "2026-12-26 の再開で途中経過が使われたかどうか（bridge の応答の再利用と区別できない）"
related: [IK-0710, IK-1459, IK-1446]
view_of: []
history: []
---

## 課題

解析が主張の採否の途中で止まり、再開すると、判定済みの span も最初から LLM に出し直していた。式の意味づけの段も同じ形だった。

## 発見の観点

依頼の控えで同じ span が再び来ることを見て（`data_inspection`）、再開の経路を辿った（`trace_walk`）。

## 解決の観点

再開の単位を、LLM を呼ぶ単位まで下げた（`order_and_budget`）。項目ごとの結果を run の作業状態として持たせた（`first_class_state`）。

## 一般化

同じ形の段が複数あるとき、1 つの段だけを直すと残りが次の費用になる。照合のキーに、実行ごとに変わる ID が混ざっていないかは、
初回の入力と保存から戻した入力の両方でキーを作り、一致するかを見て確かめる。

## 2026-12-26 の流し直しでの確認

確かめられなかった。主張の採否では、再開のあと、応答の無かった span（seq 24688・24696・24691・24699）から続きが出され（24798・24805・24799・24803）、
応答済みの span は出し直されなかった。ただし bridge の中継には、同じ文面の要求に前の応答をそのまま返す仕組みがあり、要求ファイルを作らずに
答える。控えだけでは、製品の途中経過と中継の再利用を分けられない。

式の意味づけは逆の側の証拠になった。c19ed75a では、別行の式は出し直されず、判定済みの本文中の式（24541・24580 ほか）は出し直された
（24705・24709 ほか）。本文中の式は ID に乱数が入り文面が毎回変わるので、中継の再利用が効かない。途中経過があれば復元される項目なので、
この再開では使われていない。前の運転の記録はこの是正より前のコードが作ったもので、途中経過を持っていなかったと読める（推定）。
8b71d15a の式が全部出し直されたのは、プロンプトの文面を IK-1457 で変えたため（同上）。

再開のあとの運転の中では中断が見当たらず、是正後のコードで作った途中経過からの再開は一度も起きていない。確かめるには、中継の再利用を
切った状態で、走行中に止めて再開する必要がある。
