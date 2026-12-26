---
id: IK-1459
title: "主張の採否で、不採択と決まった span を補助の軸の語彙違反だけで出し直し、語の無い断片（式番号・組版の残り）にも LLM を使っていた"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "役割の付いた span ごとに主張として採るかを LLM で判定する"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [budget]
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
    依頼の控えを論文・ブロック・本文で突き合わせた。seq 24135 と 24138 は二重の出題ではなく修復で、不採択の結論のまま粒度が語彙外（unclear）だった。同じ span の再出題の残りは、中断して段の先頭からやり直した run と、応答待ちの同一再送で、入力の組み立てに重複は無い。候補でない span が出題されるのは、先行研究と、主張を含み得る reject 候補を残す設計（IK-0803）どおりで、控えでは先行研究の大半が採択されている。語の無い断片（seq 22960・23471・23834）はすべて不採択だった。
generalization:
  level: general
  general_form: "結論が変わらない項目に、補助の欄の違反や中身の無い入力を理由として外部呼び出しを使う"
pattern: gate-position-wrong
discovery:
  perspective: [data_inspection, trace_walk]
  note: "候補でない span・同じ span・箇条書きや式の導入の断片が採否の依頼に来ているという報告を、控えの結果と突き合わせた。"
resolution:
  perspective: [order_and_budget]
  note: >-
    不採択の区分軸の語彙違反は慎重側の値に置き、元の値を残す。役割が不明だけの reject 候補で数式も語も無い span は呼ばずに不採択とし、理由を結果と coverage に残す。箇条書き・式の導入文・指示語で始まる span と図の説明は、控えで採択されて主張を生んだものがあるため落とさない。
  landed_in:
    - "src/episteme_graph/agents/claim_qualification/schema.py"
    - "src/episteme_graph/agents/claim_qualification/input_builder.py"
    - "src/episteme_graph/agents/claim_qualification/agent.py"
    - "src/episteme_graph/agents/claim_qualification/repair.py"
    - "src/tests/agents/claim_qualification/test_llm_call_savings.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機で解析し直して呼び出しが減ること"
      - "中断した run を再開すると、この段の判定済みの span も先頭から出し直される（段の途中の保存は無い・未着手）"
      - "役割判定が主張を含む span を不明の reject 候補にした場合の取りこぼし"
      - "不採択の補助軸の語彙違反と、語の無い断片（2026-12-26 の運転では、どちらに当たる span も来ず、是正の経路を通っていない）"
related: [IK-0803, IK-0714, IK-1446, IK-1457]
view_of: []
history: []
---

## 課題

採否の依頼に、候補でない span・同じ span の再出題・箇条書きの項目や式の導入文が来ているという報告があった。控えを読むと、
原因は一つではなかった。同じ span の再出題は、不採択なのに補助の軸の値が語彙に無いための修復か、中断した run のやり直しだった。
候補でない span の多くは、先行研究を残す設計による。

## 発見の観点

依頼の控えを span ごとに束ね、応答の採否と原子主張の有無を並べた（`data_inspection`）。

## 解決の観点

落としてよいものを控えの結果で決めた。式の導入文と箇条書きは、採択されて主張を生むものが多いので出題に残した。結論が変わらない
やり直しと、語の無い断片だけを呼び出しの前で止めた（`order_and_budget`）。

## 一般化

「無駄に見える出題」は、形ではなく結果で確かめてから落とす。形だけで落とすと、文の残りを式や前の項目が持つ主張を失う。

## 2026-12-26 の流し直しでの確認

確かめられなかった。今回この段を通ったのは 2 本の論文の末尾の span だけで（seq 24798〜24935）、不採択の応答も、式番号や組版の残りだけの
span も来なかった。保留の span（24798・24833）が出し直されていないことは見た。

seq 24854 と 24859 の二重は、この課題の修復ではなく、代名詞で始まる原子主張を一度だけ聞き直す別の仕組みだった。検査は正規化した文
（「It can be argued that …」）の形式主語 it を、指す先の無い代名詞と読む。聞き直しの要求には元の文（「One can argue that …」）だけが
載るので、受け手には直す所が見えず、ほぼ同じ応答が返った。現行コードの検査に 24854 の応答を通して同じ判定になることを確かめた。
形式主語 it の誤判定は前の運転にもある（23482・23636・24054）。この課題では直していない。
