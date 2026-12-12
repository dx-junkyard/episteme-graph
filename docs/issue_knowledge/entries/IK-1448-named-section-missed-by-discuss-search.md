---
id: IK-1448
title: "議論の検索が論文にある章・式を取りこぼした — TeX 経路で書誌だけのチャンクが本文の章より上に来て、問いが章の題や式のラベルを名指ししてもその箇所を引く段が無かった"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学習者が論文の章の題や式のラベルを名指しして問うたとき、その箇所を根拠に議論する"
  layers: [rag_chat, discuss]
classification:
  axes:
    processing: [logic]
    structure: [none]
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
    処理軸 logic — 非本文の除外を見出しの述語で判定していたが、TeX 経路は参考文献を最後の節にぶら下げるため、書誌だけのチャンクが
    見出しでは落ちず、書誌の題名が問いに一致して本文の章より上に来た。接続軸 information — 問いが章の題や式のラベルを名指ししても
    その箇所を引く段が無く、採用の判定も類似度の上位 5 件しか見なかったため、名指しの箇所が回答の材料に届かなかった。
generalization:
  level: repo_pattern
  general_form: "対象の範囲を見出しのような代理の信号で決めると、組版の経路が変わったとき範囲外のものが混ざり、名指しの手がかりを使わない検索は似た語の多い範囲外の行に負ける"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [symptom_report, data_inspection]
  note: "LQG 周回: 入門講義の Master Constraint の問いで本文の章が採られず、書誌の行が上位に来た。EPRL の章名・ラベル名を名指ししても該当箇所が採用されなかった。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: >-
    services._BACK_MATTER_ONLY_FILTER_SQL で書誌だけのチャンクを本文の検索から外す。named_section_titles / named_label_tokens が問いの中の
    章の題・式のラベルを拾い、_named_location_rows がその箇所の行を引く（行に named_location の印）。core/retrieval_adoption.py は判定の候補に
    名指しの行を足し、類似度の下限への落とし先でも採用する。routes/learning.py の keep_ids が焦点の優先で名指しの行を落とさない。
  landed_in:
    - "backend/api/services.py"
    - "backend/core/retrieval_adoption.py"
    - "backend/api/routes/learning.py"
    - "backend/tests/test_search_named_location.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実際の対話の応答（LLM が名指しの箇所を根拠に答えるか）は確かめていない（検索関数の実測だけ）"
      - "日本語に訳した章名で名指ししたとき（英語の章の題と一致しない）"
      - "PDF 経路の教材（式のラベルが無いので名指しのラベルは効かない）"
related: [IK-1440]
view_of: []
history: []
---

## 課題

議論の検索が、論文にある章・式を取りこぼした。TeX 経路では書誌だけのチャンクが見出しの述語で落ちず本文の章より上に来た。問いが章の題や
式のラベルを名指ししても、その箇所を引く段が無く、採用の判定も類似度の上位 5 件しか見なかった。

## 発見の観点

LQG 周回の症状報告から、実機の検索関数の結果（書誌の行が上位・名指しの章が不在）を読んで原因を 2 つに分けた。

## 解決の観点

書誌だけのチャンクを本文の検索から外し、名指しの章・ラベルの箇所を別に引いて印を付け、採用の判定と焦点の優先で落とさない。
実測: 入門講義の Master Constraint の問いに Current approaches の章が入り書誌が消えた。EPRL の章名とラベル名の名指しに印が付いた。

## 一般化

範囲を代理の信号で決めると経路が変わったとき範囲外が混ざる。名指しの手がかりを使わない検索は、似た語の多い範囲外の行に負ける。
