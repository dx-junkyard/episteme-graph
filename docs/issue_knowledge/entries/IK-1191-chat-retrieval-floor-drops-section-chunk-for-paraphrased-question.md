---
id: IK-1191
title: "学習チャットの検索が、問いの節のチャンク（四段階学習の第 3 段階の閾値 3×10⁻³、ab1cecd4）を類似度 0.23 で返しながら採用下限 0.30 で落とし、「今回の抜粋では確かめられない」と答える"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-08
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が学習チャットに論文の特定の節の手順と基準の値を日本語で尋ね、その節の記述を根拠つきで受け取る"
  layers: [rag_chat]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [none]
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
    確定（2026-11-07、sim-sandbox E-0020。api-server 内で search_chunks_with_metadata を直接呼んだ類似度の探りと、campaign
    c-sandbox-p01-ledger-reading・st-11 の s-value-two-turns-back 修正前 6 run（E-0019 の流用）・修正後 3 run、s-ask-section-in-japanese
    修正前 3 run・修正後 3 run の chat_context ログ）。
    (1) 接続軸 information（主）— 英語の論文に対する日本語の言い換えの問いが、節の英語の語（four-phase training・Phase 3）を持たない。
    四段階学習の節 ab1cecd4 の類似度: ペルソナの言い換え 0.234（2 位、1 位は別論文 0.235）、手 10 の言い換え 0.236（5 位）、固定の問い
    （four-phase training つき）0.346（1 位）、英語の問い 0.422（1 位）、言い換え＋「Four-phase training, Phase 3」0.363（1 位）、
    言い換え＋論文題名 0.569（5 位、全チャンクが 0.57〜0.59 に上がり見分けがつかない）。言い換えだけでは正しい節も無関係な論文も
    0.23 前後に並ぶ。修正前後の s-value-two-turns-back 問い 2 で ab1cecd4 は 0.230〜0.234（9 run とも不採用）。
    別の節でも同型: χEFT との整合の結果の節 e357cbbc は「学習の損失に入れていない理論の帯と、結果は整合していますか？」で 0.268、
    ペルソナの言い換え（「論文の結果の節…出典つきで」を足す）で 0.271〜0.299、6 run とも不採用。AI は同じ趣旨の考察の節（別チャンク）を
    出典つきで引いて答え、結果の節の具体は「今回の抜粋では確かめられない」と答えた（6 run 中 4 run）。音速の軟化の節 945de6ff は
    固定の問いで 0.246 だが、ペルソナが「論文」「結果の節」を足すと 0.324〜0.338 に上がり 6 run とも採用（型は出ない）。
    (2) 処理軸 logic（修正の届かなさ）— 本命の修正（意図分類の出力に英語の検索語を相乗り）は分類の LLM を通る往復にしか効かないが、
    「論文」「理論」などの内容語を含む問いは非LLM の一次判定（core/learning_stance/heuristic.prejudge、LC5）が DOMAIN_RAG を先に決めて
    分類を呼ばない。修正後 21 往復のうち 18 往復が prejudged、分類を通ったのは自由な追問の 3 往復（検索語を添えたのは 1 往復）。
    さらに分類を通しても fast モデルは論文の語を知らず「四段階/第3段階」を four-stage / Stage 3 と訳し、ab1cecd4 は 9 試行中 2 試行
    （0.311・0.308）しか 0.30 を越えない（e357cbbc は 6 試行とも 0.336〜0.39 で 1 位）。
    統制軸 none — 採用下限 0.30 は妥当（下げると無関係な論文が入る。言い換えだけでは見分けがつかない）。起票時の budget は外す。
generalization:
  level: repo_pattern
  general_form: "多言語の検索付きチャットで、資料の言語と違う言語で言い換えた問いは節の固有の語を持たず、正しい節も無関係な資料も類似度が採用下限の手前に並ぶ。問いの側に資料の言語の語を足す手当ては、その語を作る処理を通る往復にしか効かず、作り手が資料の語彙を知らなければ別の訳語になる"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0019（2026-11-07）。IK-1189 の計測で、取り消しではない「確かめられない」として分離した。chat_context ログの
    chunks[].score と origin/chars の突き合わせ（E-0019-data/{before,after}/carry_analysis.txt）。
resolution:
  perspective: [representation_change, guardrail_fix]
  note: >-
    解決（2026-11-08、sim-sandbox E-0021・第 9 周 第 2 版 936aeb75）: 資料の側に学習者の言語の鍵を持たせ、言語の橋渡しを焦点の論文の中に
    閉じた。取り込みの段 source_summary_ja が各チャンクの日本語の要約（fast・中身の無い一節は NONE で持たない）と埋め込みを
    chunks.summary_ja / embedding_ja（migration 098）に持ち、search_chunks_with_metadata は prefer_document_ids（焦点の論文と版の兄弟）の
    行だけ GREATEST(本文, 要約) で測り、焦点の外は本文の類似度だけ（SQL 1 本・問いの埋め込み 1 回・下限 0.30・top_k・FD3 は不変）。
    探り（8 文書・prefer=焦点）: ab1cecd4 は (i) 0.354・(ii) 0.342 で 1 位、英語 0.419 で 1 位、945de6ff は 2 位 0.371（1 位は同じ論文の
    PDF 版 1bd659e1 で同じ事実を含む）、e357cbbc は 3 位 0.346。無関係な論文の 0.30 以上は 5 問いとも 0 件（最高 0.266・本文）。
    実機 6 run: s-value-two-turns-back の問い 2 で ab1cecd4 を 3/3 run 採用（0.327〜0.339・summary_ja）し、3×10⁻³ を出典つきで 3/3 run 回答、
    続く手でも値の取り消しなし（IK-1189 の退行なし）。s-ask-section-in-japanese で 945de6ff・e357cbbc を 3/3 run 採用し、
    「15 回すべて」・χEFT との整合を 3/3 run 回答。焦点の外の論文の採用は 0 件。
    経緯（2026-11-07、E-0020）: 一部を入れた: 意図分類（_classify_intent・fast・1 回）の出力の 2 行目に、問いが論文の特定の箇所を指す
    ときの英語の検索語（最大 5 語）を書かせ、分類が DOMAIN_RAG を返した往復だけ検索の問い文に添える（_retrieval_query_with_terms。
    検索 1 回・LLM 呼び出しの回数・下限 0.30・top_k・焦点の規則は不変。chat_context に retrieval_query）。分類を通る往復では効く
    （固定の問い A: 0.246 → 0.33〜0.44、問い B: 0.268 → 0.336〜0.374 で 1 位）が、この課題の問いは一次判定で分類を通らないので
    修正後の 6 run で対象チャンクの採用は 0 件のまま。次点の「前の回答が引用したチャンクの冒頭の英語を添える」は探りで退けた
    （論文の英語を足すと焦点の論文の全チャンクと別論文が一緒に 0.30 を越え、下限が効かなくなる。12 件中 5〜6 件が焦点外）。
    解くには次のどれかの判断が要る: (a) 一次判定で DOMAIN_RAG が決まった往復でも検索語のために fast を 1 回呼ぶ（LC5 の
    「LLM 回数を増やさない」を緩める。探りでは e357cbbc は 1 位で採用、ab1cecd4 は 9 試行中 2 試行のみ）、(b) 論文の英語の節名・
    固有語を取り込み時に日本語と対にした語彙として持ち（決定論で問いに添える）、分類に論文の語彙を渡す、(c) 回答の生成側で
    採用できなかった上位の節の見出しを示して聞き直させる。
    追記（2026-11-08、sim-sandbox 第 9 周・設計 (b)）: 取り込み時に各チャンクの日本語の要約（fast・150〜300 字）と埋め込みを持ち
    （migration 098・段 source_summary_ja・埋め戻し 386/386）、検索の score を GREATEST(本文, 要約) にした（75dd1705・f4f1fc86）。
    探り（search_chunks_with_metadata を直接）: ab1cecd4 は問い (i) 0.234→0.355・(ii) 0.236→0.352 でともに 1 位、英語の問いは 0.419
    で不変。しかし日本語どうしの類似度は同じ分野の要約で底が 0.30 前後まで上がり、無関係な論文の要約が下限 0.30 を越える
    （(i) 1 件・(ii) 2 件、音速の軟化の問い (iv) 12 件・χEFT の帯の問い (v) 32 件／上位 40 件）。(iv) の 945de6ff は 2 位→22 位（0.292）、
    (v) の e357cbbc は 2 位→8 位（0.339、1 位は別論文 0.365）に下がった。中身の乏しい断片の要約（「数式の断片で読み取れない」）が
    どの問いにも寄る分もあるが、それを除いても (v) で無関係 51 件が 0.30 を越える。正しい節と無関係な論文を 1 本の絶対下限で
    分けられないので、計画どおり実機（ペルソナ run）には進まず止めた。要約の側の類似度には別の下限・相対の幅（同じ問いの本文側の
    最高との差など）か、要約を焦点の論文の中だけで使う規則が要る。
  landed_in:
    - "backend/api/routes/learning.py"
    - "backend/tests/test_learning_chat_retrieval_terms_ik1191.py"
    - "uxsim/scenarios/goal/student/s-ask-section-in-japanese.yaml"
    - "7d31f8fd"
    - "backend/db/098_chunk_summary_ja.sql"
    - "backend/core/document_pipeline/chunk_summary.py"
    - "backend/scripts/backfill_chunk_summaries_ja.py"
    - "backend/api/services.py"
    - "75dd1705"
    - "f4f1fc86"
    - "936aeb75"
related: [IK-1189, IK-1160]
view_of: []
history:
  - date: '2026-11-07'
    field: classification
    from: axes=processing=[none]; connection=[information]; governance=[budget]
    to: axes=processing=[logic]; connection=[information]; governance=[none]
    reason: >-
      sim-sandbox E-0020 の類似度の探りで、下限 0.30 は妥当（言い換えだけでは正しい節も別論文も 0.23 前後）で、原因は問いの側に節の
      英語の語が無いことと確かめた（budget を外す）。本命の修正が届かない理由（一次判定が分類を省く・fast が論文の訳語を知らない）を
      processing logic として足した。
  - date: '2026-11-08'
    field: resolution
    from: 意図分類の検索語の相乗りのみ（届かない）
    to: 取り込み時の日本語の要約を入れたが、探りで無関係な論文の要約が下限を越えて止めた（open のまま）
    reason: >-
      sim-sandbox 第 9 周。ab1cecd4 は 1 位で 0.35 に届いたが、日本語どうしの類似度の底が上がり、別の節の問い 2 つで順位が下がり
      無関係な論文が 0.30 を大量に越えた。
  - date: '2026-11-08'
    field: status
    from: open
    to: resolved
    reason: >-
      sim-sandbox E-0021。要約の一致を焦点の論文の中に閉じ（936aeb75）、探りで無関係な論文の 0.30 以上が 0 件、実機 6 run で対象チャンクの
      採用と節の値・結果の回答が全 run で揃った。
---

## 課題

症状: 英語の論文の節の手順・基準・結果を日本語で言い換えて尋ねると、その節のチャンクが検索で返っているのに採用下限 0.30 を下回って
文脈に入らず、AI が「今回の抜粋では確かめられない」と答える（四段階学習の第 3 段階の閾値 3×10⁻³: 修正前後 9 run の問い 2 で採用 0 件、
答えられたのは前の手からの持ち越しがあった run だけ。χEFT との整合の結果の節: 6 run で採用 0 件、AI は考察の節で答えつつ結果の節の具体は
「確かめられない」）。

原因（確定・2026-11-07）: 問いに節の英語の語が無く、言い換えだけでは正しい節も無関係な論文も類似度 0.23〜0.30 に並ぶ（下限は妥当）。
英語の節名を添えると正しい節が 1 位で下限を越える。問いの側に英語の語を足す本命の修正は、分類の LLM を通る往復にしか効かず、
この課題の問いは非LLM の一次判定で分類を省かれる。分類を通しても fast は論文の訳語を知らない（four-stage / Stage 3）。

## 発見の観点

E-0019 の計測で、前の手の値の取り消し（IK-1189）と区別して数えた（reproduction）。chat_context ログの score と origin を読んだ（data_inspection）。

## 解決の観点

経緯（2026-11-07）: 分類の出力に英語の検索語を相乗りさせる修正（7d31f8fd）は入れたが、この課題の問いには届かない（resolution.note）。
解くには LLM 回数の約束（LC5）を緩めるか、論文の語彙の対訳を取り込み時に持つか、の判断が要る。

追記（2026-11-08）: 取り込み時の日本語の要約（設計 (b)）を入れた。四段階学習の節は 1 位で 0.35 になったが、日本語の要約どうしの
類似度の底が上がり、別の節の問いでは無関係な論文の要約が下限 0.30 を大量に越えて順位も下がった（resolution.note）。
要約の側の類似度を本文と同じ絶対下限で扱えないことが分かった。

解決（2026-11-08・第 2 版）: 要約の一致を焦点の論文（と版の兄弟）の中だけで使い、焦点の外は英語の本文の類似度だけで測る
（無関係な論文の本文の類似度は日本語の問いに対して 0.30 未満なので下限がそのまま効く）。中身の無い一節には要約を持たない。
探りで無関係な論文の 0.30 以上が 0 件、実機 6 run で対象の節の採用と回答が全 run で揃い、焦点の外の採用は 0 件。
残る限界: 焦点の論文が決まっていない往復では日本語の言い換えは従来どおり届かない。

## 一般化

多言語の検索付きチャット全般。確かめ方: 論文の節の固有の語を含む問いと、それを他言語で言い換えた問いで、同じチャンクの score と採否を比べる。
問いの側に語を足す手当てを入れたら、その手当てを作る処理を実際に何割の往復が通るか（一次判定などの近道の有無）を chat_context で数える。
