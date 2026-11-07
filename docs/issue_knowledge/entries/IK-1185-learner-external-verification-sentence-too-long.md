---
id: IK-1185
title: "学習者向けの根拠の線の一行（_learner_evidence_lines_fact）が外部検証の条件と結果の要約を全文で含み、出典カードと Copilot の「学生に見える一行」が数百字になる"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/knowledge_transfer_design.md"
  - "docs/admin_operations/doubt.md#learner-view"
feature_context:
  realizing: "教員が記帳した外部検証を、論文を読む学生が出典カードで一行で知る"
  layers: [doubt_d, frontend_learning_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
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
    処理軸 input_handling — 自由記述の長さ（境界値）を学習者向けの投影が扱っていなかった。構造・接続・統制は none（情報は
    正しく運ばれ、長さだけが決まっていなかった）。学習者向けの外部検証の文は「研究室の外の実行による確認があります（{tool}: {conditions} → {result_summary}）。」で、
    教員が記帳した条件と結果の要約を切らずに埋め込んでいた。砂場の主張 9c458bf5 の線は result_summary に probe-agent の
    目的・variant・判断・数値を全文で持ち、一行が数百字になった（sim-sandbox E-0017 (b) の手 7 の Copilot の答え・
    運転側の学生画面）。投影が文の長さを決めず、記帳の自由記述の長さがそのまま学生の一行の長さになっていた。
generalization:
  level: repo_pattern
  general_form: "人の自由記述を利用者向けの定型文に埋め込むとき長さを決めず、記帳の書き方次第で一行が段落になる"
pattern: wording-mismatch
discovery:
  perspective: [reproduction]
  note: >-
    sim-sandbox E-0017 (b)（2026-11-07・episteme-graph 42920dab・te-03・runs 20261107T005034Z-64315 /
    20261107T005137Z-64561）の手 7 で、Copilot の「[学生に見える一行]」の根拠の線の一行が probe-agent の要約の全文
    （目的・スナップショット・variant・判断）を含んだ。運転側が学生画面の出典カードでも同じ一行を確かめた。
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    学習者向けの外部検証の文を「研究室の外の実行による確認があります（{tool}: {result}）。」とし、result は結果の要約の
    先頭 1 文（文末記号を外し、「…」込みで最大 120 字。切り詰めは core.text_excerpt の唯一の実装）、条件は出さない。
    文言と字数は core/doubt/schema.py の定数（LEARNER_EXTERNAL_VERIFICATION_SENTENCE・LEARNER_EXTERNAL_RESULT_MAX_CHARS）と
    関数 learner_external_verification_sentence に置いた。教員の台帳の表示は全文のまま。出典カード・学習チャットの画面文脈・
    Copilot の「[学生に見える一行]」はどれもこの投影を通るので同時に短くなる。KB #learner-view・#external-verification・
    教員マニュアル 18・設計書の文を合わせ、固定文言のテストを直した。要約の先頭の文が「目的: …」のように結果でない書き方の
    記帳では、その文がそのまま出る（記帳の書き方の案内はしていない）。
  landed_in:
    - "backend/core/doubt/schema.py"
    - "backend/api/routes/doubt.py"
    - "backend/tests/test_doubt_citation_vocab_guardrails.py"
    - "backend/tests/test_doubt_citation_vocab_api.py"
    - "docs/admin_operations/doubt.md#learner-view"
    - "docs/manual/teacher/18-admin-doubt-atlas.md#learner-view"
    - "docs/features/knowledge_transfer_design.md"
  verification:
    methods: [guardrail]
    unverified:
      - "再ビルドした砂場で、主張 9c458bf5 の出典カードと Copilot の一行が短くなること"
      - "砂場の線の要約は先頭の文が「目的: …」なので、学生に結果ではなく目的の文が出る（記帳の書き方の問題として残る）"
related: [IK-1184, IK-1177]
view_of: []
history: []
---

## 課題

症状: 外部検証を記帳した主張の、学生向けの根拠の線の一行が数百字になり、出典カードと Copilot の答えを占める。

原因: 学習者向けの定型文が、記帳の条件と結果の要約を長さを決めずに埋め込んでいた（basis）。

## 発見の観点

E-0017 (b) の教員ペルソナの再走で、Copilot が示した学生の一行を読んだ（reproduction）。

## 解決の観点

学習者に出す部分（道具と結果の先頭 1 文・最大字数）を定数と関数で宣言し（explicit_contract）、固定文言と字数をテストで固定した
（guardrail_fix）。

## 一般化

自由記述を定型文に埋め込む投影全般で再発しうる。確かめ方: 記帳欄に長い文を入れ、利用者向けの一行の長さを見る。
