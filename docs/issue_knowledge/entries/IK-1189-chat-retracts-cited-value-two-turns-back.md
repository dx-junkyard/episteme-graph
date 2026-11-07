---
id: IK-1189
title: "学習チャットが 2 手前に出典つきで示した論文の値（M_max=2.062^{+0.065}_{-0.086}、出典5）を、間に別の出典を引いた手を挟んだ次の手で「今回の抜粋では確かめられません」と取り消す"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が学習チャットに論文の値を尋ね、続けて別の観点の問いを重ねても、前に出典つきで示された値を信じてよいかを判断できる"
  layers: [rag_chat]
classification:
  axes:
    processing: [logic, wording]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確定（2026-11-07、sim-sandbox E-0019。campaign c-sandbox-p01-ledger-reading・st-11-m1-neutron-first-sim、修正前 4 run（新規シナリオ
    s-value-two-turns-back 3・s-read-verification-record-line 1）と E-0018 修正後 3 回目の 2 run、api-server の chat_context ログつき）。
    取り消しは 3 件で、3 件とも取り消した値・出典のチャンクがその手の文脈に値の見える形で無かった（運搬の欠け）。
    (1) 接続軸 information — 持ち越しの起点が「引用のある直近 1 手」だけ（_recent_cited_turn）。s-value-two-turns-back run 1
    （20261107T104731Z-99450）手 9 は、手 7 で値を [出典5]（チャンク e357cbbc）つきで示し、手 8 が [出典6] だけを引いたため carry は
    from_turns_back=1・candidates=1（3c276bcc）で e357cbbc が文脈に無く、「前の回答で付けた [出典5] は今回の抜粋では確かめられません」。
    run 2（20261107T104923Z-99664）手 9 も同型で、手 7 の [出典20]（6a104725）が運ばれず「先ほど付けた [出典20] は…不適切な引用でした」。
    (2) 処理軸 logic — 窓の手がかりの正規表現（_CARRY_NUMBER_RE）が小数か 3 桁以上の整数しか拾わず、前の回答の $3\times10^{-3}$ を
    手がかりにできない。E-0018 修正後 3 回目 run 1（20261107T021120Z-73293）手 10 で出典 30 のチャンク ab1cecd4（1492 字）が
    window=head・window_start=0 で運ばれ、値 $3\times10^{-3}$ は本文の 1200 字目にあって窓の外だった（「抜粋では末尾が途切れているため
    確かめられません」）。あわせて直前の字の判定が \w（日本語の字を含む）だったため「は2.062」のように日本語に接した値も拾えなかった。
    (3) 処理軸 wording は増幅 — 規則（_PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE）どおり「今回の抜粋では確かめられない」と言うが、聞かれて
    いない前の値・出典について自分から述べるので学生には撤回に読める。統制軸 none（上限 3 件・1200 字は原因ではない。上限を変えずに
    手がかりと起点で塞がった）。値の出典が文脈に値の見える窓で入っていた手での取り消しは 0 件。
generalization:
  level: repo_pattern
  general_form: "往復ごとに根拠の抜粋を選び直す対話で、前の答えの根拠を運ぶ起点を直近の 1 手に限ったり、運ぶ本文の窓を値の表記の一部（小数・整数）だけで探したりすると、2 手以上前の根拠や表記の違う値（科学記法・区切りつきの数）が運ばれず、今回の抜粋に無いことを前の答えの取り消しとして述べる"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0018（修正前・2026-11-07・710a597f・campaign c-sandbox-p01-ledger-reading・st-11-m1-neutron-first-sim・
    s-read-verification-record-line）の run 20261107T012020Z-67324。手 7 で M_max=2.062^{+0.065}_{-0.086} M☉ を [出典5][出典19] つきで提示、
    手 9 は値を出典なしで再掲し [出典30] だけを引用、手 10（問い「0.45%は、論文の2.062という値と比べた数字とは限らない、ということですか？」）
    で「前の回答で示した 2.062^{+0.065}_{-0.086} と、その出典は、今回の抜粋では確かめられません」。ペルソナは「2.062という値も、
    この抜粋では確認できないんですね」と受け取った。同じ campaign の run 20261107T012220Z-67637 の手 10 は値を [出典5] つきで保った。
    E-0018 修正後 3 回目 run 1（20261107T021120Z-73293）手 10 で第 3 段階の閾値 3×10⁻³（出典 30）でも同じ型が出た（窓が先頭）。
resolution:
  perspective: [carry_through, guardrail_fix]
  note: >-
    持ち越し（IK-0475・IK-1160）の手がかりと起点を直した。上限（3 件・1200 字）は変えていない。
    A（窓の手がかり）: _carry_value_tokens が科学記法（3\times10^{-3}・3 \times 10^{-3}・3×10⁻³・3e-3・3\cdot10^{-3}）を 1 つの数値の
    手がかり（3e-3）に、3 桁区切りの数（1\,700・1,700）を 1700 に正規化して拾う。チャンク側は _carry_number_chunk_re が
    \times/×/\cdot・空白・\,・{} の違いと PDF 版の上付きの落ち（3 × 10 -3）を吸収して探す。直前の字の判定を ASCII にした。
    1・2 桁の単独整数は従来どおり拾わない。
    B（起点）: _recent_cited_turns / _previous_turns_cited_refs で遡り 3 手の引用のあるすべての assistant の手から候補を集め（新しい手が先・
    同じチャンクは新しい手のもの）、各候補の窓はそれを引用した手の本文で選ぶ（行の carry_answer_text）。重複除去 → 値を含むものを先 →
    上限 3 件、候補の天井 12 件は手をまたいだ合計。discuss の焦点の段は従来どおり直近の引用のある手の論文だけ（_newest_turn_carry_rows）。
    chat_context の carry に turns（手ごとの引用数）、carried に window_start・turns_back を足した。
    C（言い表し・保険）: 規則に「聞かれていない前の回答の値や記述について、今回の抜粋に無いことを自分から述べない（尋ねられたときだけ）」を足した。
  landed_in:
    - "backend/api/routes/learning.py"
    - "backend/tests/test_learning_chat_carry_ik1189.py"
    - "uxsim/scenarios/goal/student/s-value-two-turns-back.yaml"
    - "f822d0e0"
    - "9737bb20"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "第 3 段階の閾値を前の手で示したあとの取り消しは、修正後に 1 run（s-value-two-turns-back run 2）でしか作れていない（閾値の出典 ab1cecd4 は問い 2 の検索で類似度 0.23 と採用の下限 0.30 を下回り、問い 1 で引用された run でだけ運ばれる）"
      - "s-read-verification-record-line の修正後 5 run のうち 2 run は手 7 でペルソナが離脱（gave_up）し、持ち越しの手まで進んでいない"
related: [IK-1160]
view_of: []
history:
  - date: '2026-11-07'
    field: classification
    from: cause_status=hypothesis; axes=processing=[unknown]; structure=[none]; connection=[information]; governance=[unknown]
    to: cause_status=confirmed; axes=processing=[logic, wording]; structure=[none]; connection=[information]; governance=[none]
    reason: >-
      sim-sandbox E-0019 の修正前 4 run と chat_context ログで、取り消した手の文脈に値の出典が無い（起点が直近 1 手）こと、E-0018 の
      閾値の件は手がかりの正規表現が科学記法を拾わず窓が先頭だったことを確かめた。wording は増幅として残す。
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      窓の手がかりに科学記法・3 桁区切りを足し、起点を遡り 3 手のすべての引用のある手にし、聞かれていない値に触れない規則を足した
      （episteme-graph 9737bb20）。砂場の修正後 8 run（うち持ち越しの手まで進んだ 6 run）で取り消しは 0 件。
---

## 課題

症状: 前の手に出典つきで示した論文の値・出典を、次の手で「今回の抜粋では確かめられません」「不適切な引用でした」と取り消す。
2 手前の値（間に別の出典だけを引く手を挟む）と、科学記法の値（3×10⁻³）で起きた。

原因（確定・2026-11-07）: 持ち越しが値の根拠を運べていない。(1) 起点が引用のある直近 1 手だけで、2 手前の値の出典が候補に入らない。
(2) 窓の手がかりの正規表現が科学記法を拾わず、値がチャンクの 1200 字目より後にあると窓（先頭 1200 字）の外になる。
モデルは「今回の抜粋に無い」を聞かれていない値にまで自分から述べ、学生には撤回に読める（増幅）。
頻度（E-0019 修正前 4 run と E-0018 の 2 run）: 3 件（2 手前の出典 2 件・閾値の窓 1 件）。修正後 8 run で 0 件。

## 発見の観点

E-0018 の学生ペルソナの手 7〜10 を読み（reproduction）、各手の引用の番号と値の出所を突き合わせた（data_inspection）。
確定は E-0019 で、2 手前の型を必ず作るシナリオ s-value-two-turns-back と chat_context の carry ログで行った。

## 解決の観点

解決（2026-11-07）。持ち越しの手がかり（科学記法・3 桁区切り）と起点（遡り 3 手のすべての引用のある手、窓はその手の本文で選ぶ）を直し、
聞かれていない値に触れない規則を保険として足した（resolution.note）。上限（3 件・1200 字）は変えていない。

## 一般化

往復ごとに根拠を選び直す対話全般。確かめ方: 値を出典つきで示した後、別の出典を引く問いを 1 つ挟み、その値に触れる問いを送る。
値は小数だけでなく科学記法・区切りつきの数でも試し、チャンクの後半（窓の上限より後）にある値を選ぶ。
