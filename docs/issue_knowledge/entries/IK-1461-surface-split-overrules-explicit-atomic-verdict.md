---
id: IK-1461
title: "主張の採否が「一つの命題・分割不要」と明示した文を、表層の規則が複数命題と判定し直して文の途中で切り、断片が後段の入力に主張として並んだ"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "採択した主張を、読める一つの命題として後段の根拠に使う"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [assignment]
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
    確認済み: 採否の応答（seq 23754 / 23786）は granularity=good・should_split=false・atomic_claims 空で「一つの定量的な結果」と判定していた。ClaimObjectBuilder は atomic_claims が空なら判定の有無を見ずに表層の規則（接続語と動詞の手掛かり）を掛け、名詞の並列と条件節を切った。子は split_required / review_required で確定扱いではないが、dsl_linking が親と一緒に全部を行にしていた（seq 24164）。統制軸 assignment = 分割の判断は採否の段の責務なのに後段が上書きする。接続軸 information = 判定が後段で読まれていない。
generalization:
  level: general
  general_form: "前段の明示の判断を後段が読まず、弱い手掛かりの規則で判断し直して上書きする"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, trace_walk]
  note: "実運転の応答者が、文の途中で切れた子主張と、同じ文の重複した行を注記していた。"
resolution:
  perspective: [responsibility_move, carry_through]
  note: >-
    「分割不要」の明示の判定があれば一つの命題として扱う。判定が無い span と、文が二つ以上ある span は従来どおり review に残す。dsl_linking は atomic な子の無い親を親だけの一行にし、機械分割の断片は親の split_suggestions に残す。
  landed_in:
    - "src/episteme_graph/agents/claim_object_builder/builder.py"
    - "src/episteme_graph/agents/dsl_linking/input_builder.py"
    - "src/tests/agents/claim_object_builder/test_downstream_claims.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "開発スタックでの流し直し（実際の LLM 応答で DSL と部品の根拠が良くなるか）は未実施"
      - "採否の段が複数命題の文を「分割不要」と誤って判定した場合、その主張は一つの命題として根拠に使われる"
      - "二層説明の入力（contextual_explanation_inputs）は非 atomic な子も atomic_subclaim として並べる（担当範囲外・未是正）"
      - "既存の解析成果は再解析するまで変わらない"
      - "判定の誤り（複数命題を分割不要とした場合）の実例での影響"
related: [IK-0797, IK-0807]
view_of: []
history: []
---

## 課題

採否の段は、分割が要らない文では分割の候補を空にして返す。後段はその空を「分割の判断が無い」と読み、接続語を手掛かりにした規則で切り直していた。主結果の主張が断片と「要確認」の親に分かれ、断片も親も入力に並んだ。

## 発見の観点

断片の行から採否の応答まで遡り、明示の判定が後段で読まれていないことを見た（`data_inspection` / `trace_walk`）。

## 解決の観点

判断の持ち主は採否の段なので、判定があるときは従い、規則は判定が無いときの保険に戻した。同じ運転の採択済みの文に当て、規則が切っていた文の多くが名詞の並列や条件節だったことを読んで確かめた。

## 一般化

「空」が「判断の結果として空」なのか「判断が無い」のかを後段が区別しないと、弱い規則が前段の判断を上書きする。

## 2026-12-26 の流し直しでの確認

再開のあとに主張の組み立てを通った論文では効いた。採否の応答が「一つの命題・分割不要」と言った主張は、DSL の要求（seq 24777・24790・25045・
25084・25154・25209）ですべて atomic な一行だった。現行の表層の規則だけなら非 atomic と読む文（23534・23800・24226 の span など）も含む。
非 atomic の行として残ったのは、採否の段が自分で要確認とした主張と、式から組んだ文だった。

一部で再び出たように見えたのは e6a22244 だけで（24708 の tex_b22・tex_b30。応答は 23931・24019）、この論文は今回、主張の組み立てより後の段から
再開していて、是正前の主張を使っている。同じ span を現行コードの判定に通すと atomic になる。

seq 25041・25045・25051・25080 の「is anomaly-free.」（tex_b139）は、この課題の断片ではない。別行の式の直後から始まる段落で、主語が式の側に
あり、span が最初からこの形をしている。採否の応答（24355）は採択・粒度は細かすぎと判定し、主語を補った文を normalized_text_hint に書いた。
この欄は保存されるだけで、後段で読む所が無い（主張の組み立ては別の名前の欄を見る）。現行コードでも同じ結果になる。別の課題。
