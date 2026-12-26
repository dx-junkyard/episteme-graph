---
id: IK-1457
title: "同じ式の意味づけが繰り返し依頼されるのは修復で、補助欄の語彙違反だけで式全体を出し直し、復元しようのない式には架空の式を書かせていた"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "論文の式ごとに役割を LLM で判定し、語彙の外の出力だけを直させる"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [budget]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    依頼の控えを論文と式 ID で突き合わせた。再送はすべて末尾に検証エラーを持つ修復で、同一入力の再送・ブロックと行内の二重列挙・別ブロックの同じ ID は無かった。接続軸 contract — プロンプトは復元できない式を「latex なし・unknown・低確度」で返せと言い、検査はその形を誤りにしていた（seq 24352 → 24360 → 24367 で、三度目に代用記号の式が書かれた）。統制軸 budget — 補助欄（副種別・本文との関係）の語彙違反を主の欄と同じ重さで扱い、式全体の呼び出しを使った（seq 24531・24536・24549・24559・24569 ほか。24559 は前回と同じ値を返した）。
generalization:
  level: general
  general_form: "生成と検査の間で許す形が食い違う、または補助の欄の違反を主の欄と同じ重さで扱うため、やり直しが呼び出しを使い、正直な『できない』が作り話に置き換わる"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection, trace_walk]
  note: "論文の取り込み（2026-12-24）で同じ式の依頼が何度も出ていた。『検証エラーが無い』という見立ては、エラーが依頼文の末尾にあって見落とされたもの。"
resolution:
  perspective: [explicit_contract, order_and_budget]
  note: >-
    補助欄の語彙外の値は決定論で外し、元の値を記録と warning に残す（主の欄は従来どおり修復）。理由つきの「復元できない」は検査が warning で受け、プロンプトにも同じ形を書いた。理由の無い省略は誤りのまま。
  landed_in:
    - "src/episteme_graph/agents/equation_semantics/repair.py"
    - "src/episteme_graph/agents/equation_semantics/validator.py"
    - "src/episteme_graph/agents/equation_semantics/schema.py"
    - "src/episteme_graph/agents/equation_semantics/prompt.py"
    - "src/tests/agents/equation_semantics/test_repair_budget.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実機で論文を解析し直して呼び出しが減ること"
      - "復元できないと申告する式が増えすぎないか（安易な申告）"
      - "結果が永続化・画面まで届いたときの見え方"
      - "補助欄の語彙外の値を落として通す経路（2026-12-26 の運転では、応答に語彙外の値が一つも現れず、この経路は通っていない）"
related: [IK-1398, IK-0803]
view_of: []
history: []
---

## 課題

式の意味づけの依頼が同じ式について二度三度と出ていた。控えを突き合わせると、二度目以降はすべて修復の依頼で、末尾に検証エラーが
付いていた。多くは「副種別が語彙に無い」「本文との関係が語彙に無い」という補助欄の違反だった。項が図だけで文字層に残っていない式では、
指示どおり「復元できない」と返した出力が誤りとされ、三度目に代用の記号で式が書かれた。

## 発見の観点

依頼の控えを論文と式 ID で束ね、二つ目以降の末尾を読んだ（`data_inspection`）。

## 解決の観点

生成側と検査側が同じ形を許すようにし、補助欄の違反には呼び出しを使わない。控えに残る最初の応答を新しい解釈と検査に
通し（式の本文は仮の値に置き換えた）、修復に回っていた式がエラーなしで通ることを見た。実際の解析は流し直していない。

## 一般化

やり直しの条件を欄の重さで分けないと、結論に効かない違反が予算を使う。「できない」を返す形を検査が受けないと、やり直しが作り話を生む。

## 2026-12-26 の流し直しでの確認

式の修復の出し直しは出なかった。式の意味づけの要求（seq 24705〜25207）に、前回の出力と検証エラーを付けた要求が無い。前の運転で
三度目まで出し直された同じ式（seq 24352 → 24360 → 24367）は、今回は 1 回の要求（24824）で「復元できない・理由つき」のまま通った。
「)」だけの断片（24834・24930・24966）と図だけの式（24857・24863）も、要求に「復元できないときは理由を書き、式を作らない」の指示が
入っていて、応答は式を書かず、出し直されていない。復元できないと申告されたのは、図で書かれた式と、文字層に断片しか残っていない式だった。

確かめられなかったこと: 補助欄の語彙違反は今回の応答に無く、修復が無くなった理由のうち、語彙外の値を決定論で外す側が効いたとは言えない。
申告された式が保存と画面にどう出るかも、要求の控えからは見えない。
