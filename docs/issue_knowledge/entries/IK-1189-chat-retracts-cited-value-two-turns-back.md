---
id: IK-1189
title: "学習チャットが 2 手前に出典つきで示した論文の値（M_max=2.062^{+0.065}_{-0.086}、出典5）を、間に別の出典を引いた手を挟んだ次の手で「今回の抜粋では確かめられません」と取り消す"
status: open
recorded_at: 2026-11-07
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が学習チャットに論文の値を尋ね、続けて別の観点の問いを重ねても、前に出典つきで示された値を信じてよいかを判断できる"
  layers: [rag_chat]
classification:
  axes:
    processing: [unknown]
    structure: [none]
    connection: [information]
    governance: [unknown]
  axis_confidence:
    processing: low
    structure: low
    connection: low
    governance: low
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 接続軸 information — IK-1160 と同型の可能性。値を出典5 つきで示したのは手 7 で、手 9 は値を出典なしで再掲し別のチャンク（出典30）
    だけを引用した。IK-1160 の持ち越しは引用のある直前の手（ここでは手 9）から運ぶので、値の出典（手 7 の出典5）のチャンクが手 10 の
    文脈に無かった可能性がある。処理軸 unknown — 手 10 の「今回の抜粋では確かめられません」は IK-1160 で足した
    _PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE の言い方に沿っているが、前の出典番号を残さず「その値と検証記録を結びつけたと受け取れる説明は
    避けるべきでした」と続けて取り消しに読める（規則の文の効き方の問題かもしれない）。統制軸 unknown。
    確定に要る確認: その run の api-server の chat_context ログで、手 10 の往復の carry（from_turns_back・candidates・carried の
    chunk_id と window）と、値の出典のチャンク（出典5 = チャンク e357cbbc）が文脈に全文で入っていたか・持ち越されたかを見る。
    入っていたのに取り消したなら処理軸 wording（規則の文）、入っていなければ接続軸 information（持ち越しの起点の選び方）。
generalization:
  level: repo_pattern
  general_form: "往復ごとに根拠の抜粋を選び直す対話で、値の根拠が 2 手以上前にあり、間の手が別の根拠を引くと、値の根拠が運ばれず前の答えを取り消す"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0018（修正前・2026-11-07・710a597f・campaign c-sandbox-p01-ledger-reading・st-11-m1-neutron-first-sim・
    s-read-verification-record-line）の run 20261107T012020Z-67324。手 7 で M_max=2.062^{+0.065}_{-0.086} M☉ を [出典5][出典19] つきで提示、
    手 9 は値を出典なしで再掲し [出典30] だけを引用、手 10（問い「0.45%は、論文の2.062という値と比べた数字とは限らない、ということですか？」）
    で「前の回答で示した 2.062^{+0.065}_{-0.086} と、その出典は、今回の抜粋では確かめられません」。ペルソナは「2.062という値も、
    この抜粋では確認できないんですね」と受け取った。同じ campaign の run 20261107T012220Z-67637 の手 10 は値を [出典5] つきで保った。
resolution:
  perspective: [pending]
  note: >-
    未解決。まず chat_context ログで手 10 の文脈に値の出典のチャンクがあったかを確かめる（basis の確定に要る確認）。
  landed_in: []
related: [IK-1160]
view_of: []
history: []
---

## 課題

症状: 2 手前に出典つきで示した論文の値を、間に別の出典を引いた手を挟むと、次の手で「今回の抜粋では確かめられません」と取り消す。

原因（仮説）: 持ち越しの起点が引用のある直前の手で、値の出典が 2 手前にあると運ばれない（IK-1160 と同型）。規則の文の効き方の
可能性もある（basis）。

## 発見の観点

E-0018 の学生ペルソナの手 7〜10 を読み（reproduction）、各手の引用の番号と値の出所を突き合わせた（data_inspection）。

## 解決の観点

未解決。chat_context ログでの確認が先。

## 一般化

往復ごとに根拠を選び直す対話全般。確かめ方: 値を出典つきで示した後、別の出典を引く問いを 1 つ挟み、その値に触れる問いを送る。
