---
id: IK-1177
title: "教員の Copilot が、承認と台帳・外部結果の記帳の関係についての問いに、別の画面（検証シミュレーション・グラフレビュー）の操作説明を再掲して答えない"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/admin_assistant_design.md"
  - "docs/features/assistant_screen_adapter_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
feature_context:
  realizing: "教員が確定・承認・外部結果の記帳の後に、学生に何が見えるか・承認と台帳は照合されるかを Copilot に尋ねる"
  layers: [admin_copilot, help_kb]
classification:
  axes:
    processing: [unknown]
    structure: [none]
    connection: [information]
    governance: [unknown]
  axis_confidence:
    processing: low
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 接続軸 information — 操作 KB に層をまたぐ関係（C 層の承認と D 層の台帳は別の記録・外部結果の置き場が無い）の記述が無く、検索は画面ごとのマニュアルに当たり、それを再掲する。3 問目が 1
    問目と同文だったことから、問いの違いが検索に効いていない可能性もある（処理軸 unknown）。統制軸 unknown。確定に要る確認: 3 問の検索で引かれた KB のチャンクと、関係の記述が KB にあるか。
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
  perspective: [pending]
  note: >-
    未解決。KB に層をまたぐ関係（承認と検証記録は別・明示的合意の数え方・外部結果の置き場が無いこと）の項目を足す候補。検索の文脈ログで原因を確かめてから。
  landed_in: []
related: [IK-1170, IK-1173]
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
---

## 課題

症状: 承認と台帳・外部結果についての問いに、Copilot が別画面のマニュアルを繰り返す。

原因（仮説）: KB に層をまたぐ関係の記述が無い（basis）。

## 発見の観点

教員の資格で 3 問を送り、答えを読んだ（reproduction）。

## 解決の観点

未解決。検索ログで引かれたチャンクを確かめるのが先。

## 一般化

画面単位の知識源を持つ助手全般で再発しうる。確かめ方: 二つの画面の関係を問う質問をし、どちらかの画面の説明の再掲で終わらないかを見る。
