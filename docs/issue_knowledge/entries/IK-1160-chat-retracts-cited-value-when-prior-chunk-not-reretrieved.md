---
id: IK-1160
title: "学習チャットが前の回答で出典付きで示した本文の数値を、次の往復の検索でその出典のチャンクが渡らないと「抜粋で確認できない」と撤回し、さらに次の往復で「本文に書かれている、撤回が誤り」と復活させる往復を繰り返す"
status: resolved
recorded_at: 2026-11-03
resolved_at: 2026-11-06
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が学習チャットに論文の数値を尋ね、続けて出所を確かめる質問を重ねながら、前の回答の数値を信じてよいかを判断する"
  layers: [rag_chat]
classification:
  axes:
    processing: [logic, wording]
    structure: [none]
    connection: [information]
    governance: [budget]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確定（2026-11-06、sim-sandbox E-0008。同じ campaign を新規 5・replay 6 の 11 本、api-server の chat_context ログつき）:
    接続軸 information — 撤回 11 回のすべてで、撤回した値の書かれた箇所はその手の文脈に無かった（不在 6 回、持ち越されたが先頭 1200 字の
    切り詰めで値が落ちていた 5 回）。値の箇所が全文で文脈にあった手での撤回は 0 回、復活 4 回はすべて同じチャンクが検索で全文で戻った手。
    よって候補②（抜粋にはあるのに言い表しで撤回）は否定し、①（根拠の運搬の不足）が原因。運搬が欠けた仕組みは 3 つ:
    (a) 処理軸 logic — _carry_previous_cited_sources が exclude_chunk_ids=set() で呼ばれ、引用の出現順の先頭 3 件に切ってから
    今回の検索に既出のものを外すため、数値の出典（後で引用されたチャンク）が枠から落ちる。(b) 統制軸 budget — 持ち越しの本文を
    _CARRIED_CHUNK_MAX_CHARS=1200 で先頭から切る。この論文の結果の値は TeX 版 chunk e357cbbc（document ce667c63・chunk_index 6）の
    1223〜1490 字目（c_s^2(2ρ0)・M_max・P(ρ0)）、PDF 版 9ad13ac0（7ef9e487・chunk_index 6）の 1605〜1660 字目にある。
    (c) 接続軸 information — 直前の 1 手の引用しか運ばないので、直前の手が出典 0 件（前提の逆質問の後の問いが LEARNING_ADVICE に回った）
    か、値を出典なしで再掲した手だと根拠が途切れる。処理軸 wording は原因ではなく増幅 — モデルは全件で「今回の抜粋に無い」を前の回答の撤回に
    言い換えている。構造軸は none（持ち越しの仕組み自体はあり、その上限・切り方・起点の選び方の不良）。
generalization:
  level: repo_pattern
  general_form: "往復ごとに根拠の抜粋を選び直す対話で、前の答えの根拠が次の往復に運ばれず、今回の抜粋に無いことを根拠そのものの不在と取り違えて前の答えを撤回する"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    ペルソナ通し受講（campaign c-sandbox-p01-eos・st-11-m1-neutron-first-sim・s-ask-where-from・コース 1bad7d9f・対象版 5fd05d3c）の手 7〜11。
    手 7 で P(ρ0)=3.03–3.06 MeV/fm^3 を出典 9 付きで提示 → 手 8 で「抜粋に確認できない、撤回」→ 手 9 で「出典 9・13 の本文にある、撤回が誤り」。
    手 10 で M_max=2.062 と c_s^2(2ρ0)=0.241 を撤回 → 手 11 で「出典 9 に明記、撤回が誤り」。砂場 DB の chunks（document 7ef9e487・chunk_index 7）に
    P(ρ0)=3.03-3.06 MeV/fm^3 が実在し、出典 9 のチャンク付近に M_max もあることを確かめた。審判 C は手 7・9・10・11 を confused
    （finding f-20261103T040912Z-81314-0002）。run: uxsim/runs/c-sandbox-p01-eos/20261103T040912Z-81314/report.md・transcript.jsonl。
resolution:
  perspective: [carry_through, order_and_budget]
  note: >-
    原因の 3 つの欠けを、持ち越し（IK-0475）の側で塞いだ。(a) 上限 3 件を、今回の検索に既出のチャンクを除いた後にかける
    （_carry_previous_cited_sources を limit=None で呼んで候補を最大 12 件読み、文脈と突き合わせた後に _select_carried_rows が切る）。
    (b) 持ち越しの本文を先頭 1200 字ではなく、前の回答が示した数値（範囲・単位つきでも数値の核）・添字つきの記号（M_{\max} 等。
    \mathrm・波括弧を無視して照合）・短い引用句を含む 1200 字の窓で切る（_carry_window。窓に入る手がかりが最多の位置、数値は重み 3。
    手がかりが無ければ従来どおり先頭）。(c) 直前の手が出典 0 件なら、引用のある直近の assistant の手を 3 手まで遡って運ぶ
    （_recent_cited_turn）。増幅の側（wording）には、前の回答がある往復の文脈に「前の回答の値が今回の抜粋に見当たらないときは
    撤回せず『今回の抜粋では確かめられない』と述べ、前の出典番号を残す」規則（_PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE）を添えた。
    chat_context ログに carried の window（head / value）・window_start と、往復ごとの carry 要約（from_turns_back・candidates・
    already_in_context・carried）・previous_value_rule を足した。
    追補（820ca694）: 前の手が検索に無いチャンクを 4 件以上引用すると上限 3 件で値の出典が落ちたため、_select_carried_rows は
    重複除去の後、前の回答の値を含むチャンク（window=value）を窓に入る手がかりの重みの多い順に先に、残りを引用順に並べてから
    3 件に切る。carry.carried に chunk_id・window・rank_reason（value / order）を残す。
  landed_in:
    - "backend/api/routes/learning.py"
    - "backend/tests/test_learning_chat_carry_ik1160.py"
    - "35ef8456"
    - "820ca694"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "新規 5 本での撤回回数の比較（確認は 1 run のみ。E-0008「修正後の確認（1 run）」）"
      - "前提の逆質問の後の問いが LEARNING_ADVICE に回る経路（IK-1163）は未修正。持ち越しは遡りで緩和したが、その手自体が出典なしで答えることは残る"
related: [IK-1159]
view_of: []
history:
  - date: '2026-11-06'
    field: classification
    from: cause_status=hypothesis; axes=processing=[wording]; structure=[none]; connection=[information]; governance=[unknown]
    to: cause_status=confirmed; axes=processing=[logic, wording]; structure=[none]; connection=[information]; governance=[budget]
    reason: >-
      sim-sandbox E-0008 の反復 11 本と chat_context ログで、撤回した手の文脈に値の箇所が無い（不在または 1200 字の切り詰め）ことを確かめた。
      上限 3 件を重複除去の前にかける不良を processing.logic、1200 字の上限を governance.budget に置いた。wording は増幅として残す。
      あわせて、第 1 周の出典 9 は document 7ef9e487 ではなく TeX 版 ce667c63 の chunk_index 6（e357cbbc）だったと訂正
      （7ef9e487 の chunk_index 6・7 は PDF 版の同じ箇所）。
  - date: '2026-11-06'
    field: status
    from: open
    to: resolved
    reason: >-
      持ち越しの上限を重複除去の後に・本文を値を含む窓で・起点を引用のある直近の手（3 手まで）にし、撤回しない言い表しの規則を
      足した（episteme-graph 35ef8456）。砂場で 1 run を確かめた（sim-sandbox E-0008 の追記）。
  - date: '2026-11-06'
    field: resolution
    from: 上限 3 件は重複除去の後・引用順
    to: 上限 3 件は重複除去の後・前の回答の値を含むチャンクを優先
    reason: >-
      確認 run で、前の手が検索に無い 5 件を引用した手に値の出典が上限で落ちる穴が残った（撤回は言い表しの規則で防がれた）。
      値を含むチャンクを先に並べる追補（820ca694）を入れた。
---

## 課題

症状: 同じ数値が往復ごとに「撤回」と「復活」を繰り返し、最初の答えを信じる newcomer（P-01 型）は、本文に書いてある数値まで疑うことになる。

原因（確定・2026-11-06）: 前の回答の根拠チャンクを次の往復へ運ぶ持ち越し（IK-0475）が、値の書かれた箇所を運べていない。
(a) 上限 3 件を今回の検索との重複除去の前にかけるので、後で引用された数値の出典が落ちる。(b) 運んだ本文を先頭 1200 字で切るので、
チャンクの後半にある結果の値が落ちる。(c) 直前の 1 手の引用しか運ばないので、出典 0 件の手を挟むと根拠が途切れる。
モデルは「今回の抜粋に無い」を「前の回答の撤回」と言い換える（増幅）。次に検索で同じチャンクが全文で戻ると「撤回は誤り」と復活する。
頻度（同じ campaign の 11 本）: 値・出典の撤回は 9 本・11 回、撤回→復活は 4 本。

## 発見の観点

ペルソナの通し受講で回答の撤回と復活が往復した（reproduction）。砂場 DB のチャンクを読み、撤回された数値が本文に実在することを確かめた（data_inspection）。
原因の確定は、同じ campaign の反復と、往復ごとに文脈へ入れた chunk の構造化ログ（b1563f2a）の突き合わせで行った。

## 解決の観点

解決（2026-11-06）。運搬の 3 つの欠け（上限のかけ方・切り方・起点）を持ち越しの側で塞ぎ、言い表しの規則を保険として足した（resolution.note）。
以下は原因確定の経緯。撤回した往復の文脈ログ（chat_context の origin / truncated）と、撤回した値のチャンク内の字数を突き合わせて、
「運ばれていない／運ばれたが切れている」ことを確かめた（E-0008）。主の解き方は根拠の運搬（上限のかけ方・切り方・起点）で、
言い表しの規則は検索の揺れが残る分の保険として併せて入れる。

## 一般化

根拠を往復ごとに選び直す対話全般（検索付きチャット・質疑）で再発しうる。確かめ方: 数値を出典付きで答えさせた後、別の観点の質問で抜粋を
入れ替え、前の数値を撤回しないか・撤回するなら前の出典を確かめた上かを見る。
