---
id: IK-1440
title: "1 通に問いが複数あると、問い全体の埋め込み 1 本の検索で残りの問いの章が採用件数に入らず、AI が「抜粋に見当たりません」と答えた"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/backend/rag-chat.md"
  - "docs/features/focus_document_design.md"
feature_context:
  realizing: "学習者が 1 通に複数の問いを書いても、それぞれの問いに当たる論文の箇所を根拠に答える"
  layers: [rag_chat, discuss]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 検索の問いを発話全体の埋め込み 1 本で表していたため、複数の問いの区別を表せず、最初の問いに近い箇所が上位を占めた
    （単独の問いなら面積演算子の章のチャンクは 1 位で採れる — 検索関数の単体の実測）。接続軸 information — 2 つ目以降の問いの箇所が
    検索 → 焦点の優先（prefer_focus の limit=8）の段で落ち、回答の材料に届かなかった。処理軸は medium の none（各関数は仕様どおり）。
generalization:
  level: repo_pattern
  general_form: "複数の要求を 1 つの表現（埋め込み・キー）に畳んで検索すると、最初の要求に近いものだけが上限の内に残り、残りの要求の材料が黙って落ちる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, reproduction]
  note: "LQG 周回 FINDINGS D2: 入門講義に 3 問を 1 通で送ると、面積演算子の問いに AI が「抜粋に見当たりません」と答えた。単独の問いでは同じチャンクが 1 位で採れることを確かめた。"
resolution:
  perspective: [representation_change, carry_through]
  note: >-
    services.split_question_parts で発話を問いに分け、search_chunks_with_metadata(query_parts=) が問いごとにも検索して、
    問いごとの上位行を _keep_question_part_rows で top_k の中に残す。焦点の優先 prefer_focus(keep_ids=) は、控えた行が採用できる
    焦点の行であるかぎり limit で落とさない（席は limit の半分まで・並べ替えと除外の規則は不変）。
  landed_in:
    - "backend/api/services.py"
    - "backend/core/focus_document.py"
    - "backend/api/routes/learning.py"
    - "backend/tests/test_search_question_parts.py"
    - "backend/tests/test_focus_document_guardrails.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "議論の実応答（LLM が面積演算子の問いに答えるか）は確かめていない（検索関数の単体の実測だけ）"
      - "問いの分け方が当たらない発話（疑問符の無い列挙・英語の複数の問い）"
      - "問いごとの検索で増える埋め込みの回数と往復の遅延"
related: []
view_of: []
history: []
---

## 課題

1 通に問いが複数あると、問い全体の埋め込み 1 本の検索では最初の問いの箇所が上位を占め、残りの問いの章が採用件数に入らず、
AI が「抜粋に見当たりません」と答えた。

## 発見の観点

LQG 周回（FINDINGS D2）の症状報告から遡り、同じチャンクが単独の問いでは 1 位で採れることを再現で確かめた。

## 解決の観点

問いを分けて問いごとにも検索し、その上位行を検索の上限と焦点の優先（keep_ids）の切り詰めで落とさない。
実測: 入門講義に 3 問を 1 通で送ると、面積演算子の章のチャンクが採用件数に入った。

## 一般化

複数の要求を 1 つの表現に畳んで検索すると、最初の要求に近いものだけが上限の内に残り、残りの要求の材料が黙って落ちる。
