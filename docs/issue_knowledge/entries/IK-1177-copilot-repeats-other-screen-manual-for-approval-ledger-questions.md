---
id: IK-1177
title: "教員の Copilot が、承認と台帳・外部結果の記帳の関係についての問いに、別の画面（検証シミュレーション・グラフレビュー）の操作説明を再掲して答えない"
status: resolved
recorded_at: 2026-11-06
resolved_at: 2026-11-07
sources:
  - "docs/features/admin_assistant_design.md"
  - "docs/features/assistant_screen_adapter_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/admin_operations/doubt.md"
feature_context:
  realizing: "教員が確定・承認・外部結果の記帳の後に、学生に何が見えるか・承認と台帳は照合されるかを Copilot に尋ねる"
  layers: [admin_copilot, help_kb]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 操作 KB（docs/admin_operations）と教員マニュアルに層をまたぐ関係（C 層の承認と D 層の台帳は別の記録・
    研究室の外の結果の置き場・台帳の記帳の学生からの見え方）の節も、それを指す capability も無く、分類は最も近い手順の項目
    （検証状態の記帳・同一性の候補・コースの公開）に落ち、その howto の節が逐語で素通しされる（生成しない設計 P4）。開いている
    台帳の対象は画面文脈に載らず（screen_context はタブだけ）、学生向けの一行の投影（learner_ledger_line）は Copilot から
    呼ばれていなかった。
    確定（2026-11-07）: 砂場の API（episteme-graph eb21e6d2・te-03）に 4 問を 2 回ずつ送り、LLM の分類で q1→doubt.record_verification_status
    の節（2 回）、q2→同じ項目の locate（2 回）、q3→同じ項目の節 / library.identity_candidates の節、q4→course.publish の節（2 回）を
    確かめた。語の重なりだけ（allow_llm=False）では q1 / q2 は「どこ」で clarify・項目なし、q3→library.identity_candidates、
    q4→course.publish。どの経路でも関係の節は KB に無く、引かれたのは doubt.md#record-verification-status・
    materials.md#simulation-bridge・27-admin-simulation-bridge.md#simulation-open-claim-ledger など画面ごとの節だった
    （scratch e0017/before）。処理軸は none（分類器は与えられた候補から最も近いものを選んでおり、候補に答えが無かった）。
generalization:
  level: repo_pattern
  general_form: "層をまたぐ関係についての問いに、層ごとの説明しか持たない知識源から近い説明を返し、問いに答えない"
pattern: available-but-unwired
discovery:
  perspective: [reproduction]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の (e)（直接 API・te-03・3 問）。1 問目は検証シミュレーションのマニュアルの再掲（学生に見える状態は正しく答えた）、2 問目はグラフレビューの操作説明、3 問目は 1 問目と同文。
    再現: sim-sandbox E-0013（2026-11-07・episteme-graph 720e2786）の run 20261106T215748Z-27314 手 9。te-03 が「外部検証」の根拠の線が
    学生にどの言葉で見え、外部文献と区別されるかを問うと、検証シミュレーションのマニュアル（4 区画・確定と見送りの見え方・配線なしの数値）を再掲し、外部検証・外部文献には触れなかった。
    再現: sim-sandbox E-0016（2026-11-07・episteme-graph 4e29d407）の 2 run の手 7。te-03 が結果の文の台帳を開いたあと「この主張の台帳の外部検証は学生にどう見えるか・論文の引用と区別されるか」を問うと、run 20261106T231116Z-54522 では前提の地図での検証状態の記帳手順、run 20261106T231322Z-54719 ではコースの公開手順を返し、学生の一行（evidence_lines_fact は外部検証を「研究室の外の実行による確認」と論文の引用と別の言葉で出している）には触れなかった。
resolution:
  perspective: [explicit_contract, carry_through]
  note: >-
    関係を宣言する節を KB に置き、項目から指した。docs/admin_operations/doubt.md に #approval-vs-ledger（承認と台帳の記帳は別の
    記録で、現在は承認で検証状態・明示的合意は変わらない。明示的合意が数えるのは部品の説明への承認だけ。学生の一行に承認は出ない）・
    #external-verification（研究室の外の結果は根拠の線の種類「外部検証」に道具・実行の参照・条件・結果の要約で記帳。論文の引用は
    「外部文献」）・#learner-view（出典カードの事実の一行の形・検証状態の札の語・根拠の線の一行・共有した学生の判断の文。見送りの
    理由・記帳者・内部 ID は出ない）を足し、教員マニュアル 18 / 27 に同じ事実の節を足した。capability doubt.approval_vs_ledger /
    doubt.record_external_result / doubt.learner_view（点灯先なし・語つき）を登録し、点灯先の無い項目は「どこ」の問いでも説明で
    答える。語の重なりで関係の項目に解決したときは LLM の精緻化が手順の項目へ寄せても関係の項目を残す。開いている台帳の参照
    （種類・対象・論文）を前提の地図と検証シミュレーションの画面から selection.ledger_target で運び、doubt.learner_view では
    教員の台帳 GET と同じ閲覧ゲートを通して学生の台帳 GET と同じ投影から「[学生に見える一行] 対象／検証状態の札／出典カードの
    一行／根拠の線の一行（学習画面には現在描かれていません）」を節の前に置く（決定論・LLM なし・保存しない）。往復ごとの文脈ログ
    assistant_chat_context を足した。
    解決中に分かった事実: 学習者向けの台帳の一行の evidence_lines_fact（外部検証の「研究室の外の実行による確認があります」を
    含む）は API の応答にはあるが、学習画面（app.js の出典カード）は fact_line しか描かず、学習チャットの画面文脈
    （resolve_verification）にも入っていない。KB はこの現状をそのまま書き、テストで固定した（描くようにしたら KB を直す）。
    別課題の候補。
    修正後の測定（オフライン・同じ 4 問・e0017/after）: 語の重なりだけで q1→approval_vs_ledger、q2→record_external_result、
    q3 / q4→learner_view（すべて guidance・関係の節を素通し）。LLM の精緻化（ローカルの設定の鍵・2 回ずつ）でも同じ項目で、
    LLM 単独では q3 の 1 回が approval_vs_ledger を選び、寄せ戻しで learner_view になった。
  landed_in:
    - "d299e4ce"
    - "7a274fdc"
    - "9e515f39"
    - "backend/api/routes/admin_assistant.py"
    - "backend/core/admin_assistant/capabilities.py"
    - "backend/core/admin_assistant/intent.py"
    - "docs/admin_operations/doubt.md#approval-vs-ledger"
    - "docs/admin_operations/doubt.md#external-verification"
    - "docs/admin_operations/doubt.md#learner-view"
    - "docs/manual/teacher/18-admin-doubt-atlas.md#learner-view"
    - "docs/manual/teacher/27-admin-simulation-bridge.md#simulation-learner-view"
    - "frontend/public/js/doubt-atlas.js"
    - "frontend/public/js/admin-simulation-bridge.js"
    - "frontend/public/js/admin-assistant.js"
    - "uxsim/runner/actions_exec.py"
    - "backend/tests/test_admin_assistant_cross_layer.py"
    - "uxsim/tests/test_ik1177_copilot_ledger_context.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "再ビルドした砂場の api-server での 4 問の再送（修正後の測定は route の関数をオフラインで呼んだもの。DB を読まないため学生に見える一行は仮の投影で形だけを確かめた）"
      - "画面の Copilot から selection.ledger_target が実際に送られること（前提の地図・検証シミュレーションの台帳を開いた状態。JS は構文検査と静的テストだけ）"
      - "教員ペルソナの再演（te-03）で答えが問いに当たるか"
      - "砂場のモデル設定での LLM の分類（修正後の LLM の測定はローカルの設定のモデル）"
related: [IK-1170, IK-1173, IK-1182, IK-1184]
view_of: []
history:
  - date: '2026-11-07'
    field: discovery.note
    from: "sim-sandbox E-0012 の (e) の 3 問だけ"
    to: "E-0013 run 20261106T215748Z-27314 手 9 の再現を追記"
    reason: >-
      疑義台帳の外部検証（第 3 周）の後でも、台帳・外部検証の問いに検証シミュレーションのマニュアルを返した（ペルソナ te-03・
      campaign c-sandbox-p01-simlab-teacher-ext）。status は open のまま。
  - date: '2026-11-07'
    field: discovery.note
    from: "E-0012 の (e) と E-0013 run 20261106T215748Z-27314 手 9"
    to: "E-0016 runs 20261106T231116Z-54522 / 20261106T231322Z-54719 手 7 の再現を追記"
    reason: >-
      IK-1182 の着地（結果の文の台帳を開ける）の後でも、外部検証の学生からの見え方の問いに、検証状態の記帳手順 / コースの公開手順を
      返した（ペルソナ te-03・campaign c-sandbox-p01-simlab-teacher-ext）。status は open のまま。
  - date: '2026-11-07'
    field: classification.cause_status
    from: hypothesis
    to: confirmed
    reason: >-
      砂場の API への 4 問 × 2 回と、分類・KB 検索のオフライン測定で、関係の節が KB に無く手順の節が素通しされることを確かめた。
      basis の頭の「仮説:」を外し、測定の段落を足した。処理軸・統制軸の unknown を none にした。
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      関係の節と項目・開いている台帳の学生に見える一行の解決・文脈ログを足した（episteme-graph d299e4ce / 7a274fdc / 9e515f39）。
  - date: '2026-11-07'
    field: related
    from: "[IK-1170, IK-1173, IK-1182]"
    to: "[IK-1170, IK-1173, IK-1182, IK-1184]"
    reason: >-
      解決中に分かった「学習画面が evidence_lines_fact を描いていない」を IK-1184 として起票し解決した。KB の
      #learner-view・教員マニュアル 18・Copilot の一行の「学習画面には描かれていません」は「出典カードで事実の一行の次の行に
      出る」に直した（本課題の resolution.note の当時の記述は残す）。
---

## 課題

症状: 承認と台帳・外部結果についての問いに、Copilot が別画面のマニュアルを繰り返す。

原因: KB に層をまたぐ関係の節もそれを指す項目も無く、分類が近い手順の項目に落ちてその節が素通しされる。開いている台帳は
画面文脈に載らず、学生に見える一行の投影は Copilot から呼ばれていなかった（basis）。

## 発見の観点

教員の資格で 3 問を送り、答えを読んだ（reproduction）。

## 解決の観点

関係そのものを KB の節として宣言し（承認と台帳は別の記録・外部結果の置き場・学生に見える文）、項目から指した
（explicit_contract）。開いている台帳の参照を画面から運び、学生向けの投影の正本をそのまま呼んで一行を示す（carry_through）。
節の文はコードの学生向けの固定の文とテストで一致させた。

## 一般化

画面単位の知識源を持つ助手全般で再発しうる。確かめ方: 二つの画面の関係を問う質問をし、どちらかの画面の説明の再掲で終わらないかを見る。
