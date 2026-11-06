---
id: IK-1180
title: "配線の改訂提案で add する部品の slot 名を LLM の案から採っていたため、配線の辺・set_param・保存された配線が指す名前が LLM の気分で決まる"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/simulation_bridge_design.md §5.4"
feature_context:
  realizing: "教員・学習者が比較結果から配線の改訂案を求め、部品を足した候補の配線を確定して run する"
  layers: [simulation_bridge_sb]
classification:
  axes:
    processing: [none]
    structure: [responsibility]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 responsibility — backend/core/simulation_bridge/revision.py の propose_revision は add の slot を LLM の出力から取り、
    空・既存と衝突・_SLOT_RE に合わないときだけ _new_slot(entry_type) で振り直していた。それ以外は LLM の案（任意の英数字名）が
    instrument_wirings.parts[].slot と edges の from_slot / to_slot になり、後の set_param・remove・run の参照名になる。
    名前を振る責務が LLM にあり、同じ提案でも呼ぶたびに名前が変わり得た。処理軸 none（衝突・形の検査は正しく働いていた）。
    接続軸 none・統制軸 none。
generalization:
  level: repo_pattern
  general_form: "生成器に新しい要素の名前も付けさせ、検査に通れば採るため、後から参照される名前が生成のたびに揺れる"
pattern: id-not-stable-across-versions
discovery:
  perspective: [inventory, invariant_audit]
  note: >-
    利用者の規則（2026-11-07）に照らした LLM 生成物の識別子・名前の棚卸しで、改訂の add の slot が LLM の案を採っていることを
    見つけた（revision.py の add 分岐）。同じファイルの _new_slot が既にシステムの採番を持っていた。
resolution:
  perspective: [responsibility_move, guardrail_fix]
  note: >-
    add の slot は LLM の案を読まず常に _new_slot（{entry_type}_{n}・既存と衝突しない最小の n）で振る。プロンプトに「add では slot を
    書かない（システムが付ける）」と書いた。remove / set_param の slot は既存の配線の slot を指す参照で、配線に無ければ従来どおり
    落とす。structured output のモデル（_Change.slot は既定 ""）は変えていない。revision.py 以外の simulation_bridge のファイルには
    触れていない。
  landed_in:
    - "a8ebe15b"
    - "backend/core/simulation_bridge/revision.py"
    - "backend/tests/test_simulation_bridge_revision_slot_ik1180.py"
    - "docs/features/simulation_bridge_design.md §5.4"
  verification:
    methods: [guardrail]
    unverified:
      - "実 LLM での改訂提案（プロンプトの指示で add の slot を空にするかは見ていない。空でなくても読まない）"
related: [IK-1178]
view_of: []
history:
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      add の slot を常に _new_slot で振るようにした（episteme-graph a8ebe15b）。
---

## 課題

症状: 改訂案で足した部品の slot 名が、LLM が付けた任意の名前（`my_smoother` など）になり、同じ提案でも呼ぶたびに変わり得る。
その名前が配線の辺・後の set_param・run の参照名になる。

原因（確定）: add の slot を LLM の出力から採り、検査に落ちたときだけシステムが振っていた。

## 発見の観点

LLM 生成物の識別子・名前の棚卸し（inventory）で、利用者の規則と突き合わせた（invariant_audit）。

## 解決の観点

名前を振る責務を LLM からシステムへ移した（responsibility_move）。テストで LLM の slot を無視すること・2 件の add が別の名前に
なること・プロンプトの指示を固定した（guardrail_fix）。

## 一般化

LLM API で何かを作るとき、後から参照される名前は LLM に付けさせず、システムが決定論で振る。LLM が既存の名前を指す（参照する）
ときは、一覧にあるものだけを受ける。確かめ方: 同じ提案を 2 回処理し、新しい要素の名前が同じになるかを見る。
