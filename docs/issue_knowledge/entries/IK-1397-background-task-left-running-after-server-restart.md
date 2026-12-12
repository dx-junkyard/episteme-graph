---
id: IK-1397
title: "サーバの再起動で background_tasks に実行中の行が残り、同じ教材のパイプライン再実行が 409 のままになった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
feature_context:
  realizing: "教材のパイプラインを教員がいつでも再実行できるようにする（前の実行が終わっていれば受け付ける）"
  layers: [pipeline_a, shared_infra]
classification:
  axes:
    processing: [resource]
    structure: [none]
    connection: [none]
    governance: [completion]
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
    統制軸 completion — 「実行中」の正本は background_tasks の status だが、実際に進めるのはプロセス内のスレッドで、
    プロセスが終わっても status が実行中のまま残り、完了の定義と実体が食い違った。処理軸 resource — 再起動時の後始末が無かった。
    構造・接続は見たが要素なし。
generalization:
  level: general
  general_form: "実行の主体（プロセス内スレッド）より長生きする永続の「実行中」印を、主体が消えたときに倒す手続が無く、後続の受付を塞ぎ続ける"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [symptom_report, data_inspection]
  note: "同じ教材の POST /api/admin/materials/{id}/document-pipeline/run が「Another material task is already running」(409) を返し続け、background_tasks に pending / processing の行が 14 行残っていた。"
resolution:
  perspective: [state_transition, single_point_fix]
  note: >-
    services.fail_orphaned_background_tasks が pending / processing の行を failed に倒し、事実文 ORPHANED_TASK_MESSAGE を
    error_message に残す（行は消さない）。lifespan で migration と管理者アカウントの後に 1 回呼び、失敗は warning に落として起動を止めない。
    起動直後はどのスレッドも走っていないので、残った行はすべて孤児とみなせる。
    2026-12-11 追記: 同じ関数が、取り残された解析の run（document_analysis_runs の running → failed・完了時刻と理由を残す）と
    教材（documents の processing → failed）も倒す（教材一覧が解析中のまま動かなかった — LQG 周回）。
  landed_in:
    - "backend/api/services.py"
    - "backend/api/main.py"
    - "backend/tests/test_orphaned_background_tasks.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実 DB・再起動した実機での確認（docker・DB 書き込み禁止のため未実施）"
      - "複数の api-server プロセスが同じ DB を共有する構成では、別プロセスが走らせている行も倒してしまう（現行は 1 プロセス前提）"
related: []
view_of: []
history:
  - date: '2026-12-11'
    field: resolution.landed_in
    from: background_tasks の行だけを倒す
    to: background_tasks に加え document_analysis_runs（running）と documents（processing）も失敗に倒す
    reason: 再起動後に教材一覧が解析中のまま動かず、走っていない run が running と出ていた（LQG 周回・同じ根）
---

## 課題

バックグラウンドのタスクはプロセス内のスレッドで走るが、状態は DB の `background_tasks` に持つ。サーバを再起動すると
`pending` / `processing` の行だけが残り、誰も進めないのに「実行中」と数えられて、同じ教材の再実行が 409 のままになった。

## 発見の観点

再実行が 409 を返し続けた症状から、`background_tasks` の行を読んで実行中の行が 14 行残っていることを確かめた。

## 解決の観点

起動時に 1 回、残った実行中の行を失敗に倒し、理由を事実文で残す（状態遷移。行は消さない）。

## 一般化

実行の主体より長生きする「実行中」の印は、主体が消える境界（再起動）で倒す手続を持たせる。
