---
id: IK-1178
title: "rhetorical_role の span_id を LLM が block ごとに span_001 から振っていたため、span_id とそれから作る agent claim_id（claim_span_007）が 1 論文の中でも一意でなく、下流は解決器・宛先の 3 段・legacy_ids の block 付きキーで穴を埋め続けていた"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/focus_document_design.md §追補「主張の宛先」"
  - "docs/features/knowledge_objects_design.md"
feature_context:
  realizing: "論文の本文を役割付きの span に分け、span から主張を作って保存し、教材・グラフ・台帳から主張を一意に指す"
  layers: [pipeline_a, knowledge_objects, course_builder]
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
    構造軸 responsibility — 識別子の採番を LLM に負わせていた。rhetorical_role/prompt.py の出力スキーマが
    "span_id": "span_001" を示し、repair.py の _parse_block_annotation が LLM の span_id をそのまま採った（無ければ
    block 内の連番 span_{i:03d}）。LLM は block ごとに span_001 から数えるので、span_id も claim_object_builder の
    _make_claim_id（claim_{safe(span_id)}）も論文内で反復した。位置（block_id・char_start・char_end）は validator が本文と
    逐語一致を確かめた値として既にシステム側にあり、採番の材料は揃っていた。接続軸 none — 下流は ID を不透明な文字列として
    受け渡しており、運ぶ情報・契約の欠落ではなく、ID が生まれた時点で一意でないことが原因（下流の block 付きキー・解決器は
    正しく穴を埋めていた）。処理軸 none（各関数は与えられた ID に対して正しい）。統制軸 none（順序・予算・手続の問題ではない）。
generalization:
  level: general
  general_form: "生成器に中身と一緒に識別子も作らせるため、識別子が生成器の見ている範囲の中でしか一意でなく、再実行で揺れ、後段の読み手が範囲を足した合成キーと曖昧さの解決器で補い続ける"
pattern: id-unique-only-within-inner-scope
discovery:
  perspective: [inventory, invariant_audit]
  note: >-
    利用者の規則（2026-11-07「LLM API で作るとき、変わってはならない識別子・個別の名前は LLM に作り直させず、システムが別に
    振って持つ」）に照らした LLM 生成の安定 ID・名称の棚卸しで、rhetorical_role の span_id が LLM 採番のまま残っていることを
    見つけた。equation_semantics/repair.py と claim_qualification/agent.py（決定論 reject）は入力の正本 ID で上書きしており、
    同じ層の良い例と食い違っていた。IK-0930 の ClaimRefResolvers・course_content_builder の宛先の 3 段・persistence の
    claim_span_key がすべてこの非一意を前提に書かれていることを辿った。
resolution:
  perspective: [responsibility_move, representation_change]
  note: >-
    span_id の採番を LLM からシステムへ移した。出力スキーマから span_id を外し、本文で位置を確かめた後に
    system_span_id が span_{start:05d}_{end:05d}_{block_id} と振る（同じ本文・同じ範囲なら再実行でも同じ・block_id を含むので
    論文内で一意・同じ範囲の重複は _d2… で残す）。LLM の答えに span_id が紛れても読まない。agent は最後に文書全体で振り直す
    ので、同じ block_id が 2 度ある入力や旧 checkpoint の span_001 も一意になる（LLM は呼び直さない）。位置を先頭に置き
    [A-Za-z0-9_] だけにしたのは、span_<数字> / claim_span_<数字> を捕まえる既存の内部 ID の網をそのまま効かせ、
    claim_{safe(span_id)} を span_id そのものに保ち、{block_id}:{span_id} の : 区切りと衝突させないため。ハッシュ案は位置が
    validator で確かめられているので採らなかった（位置の方が読めて、並びも本文順に揃う）。claim_qualification も LLM が写した
    span_id・block_id・section_id・atomic の source_span_id を読まず入力の値を使い、出力スキーマからも外した（d856e008）。
    equation_semantics の linked_text_spans は候補に S1..Sn の handle を付け、LLM は handle を返し、システムが span_id に
    引き直す（d856e008）。
    span_001 形の旧行・旧教材のために legacy_ids・ClaimRefResolver・宛先の 3 段・id_canonicalization の本文照合は残した。
  landed_in:
    - "692a72cf"
    - "d856e008"
    - "src/episteme_graph/agents/rhetorical_role/repair.py"
    - "src/episteme_graph/agents/rhetorical_role/prompt.py"
    - "src/episteme_graph/agents/rhetorical_role/agent.py"
    - "src/episteme_graph/agents/claim_qualification/repair.py"
    - "src/tests/agents/rhetorical_role/test_system_span_id.py"
    - "backend/tests/test_span_id_system_assigned_ik1178.py"
    - "docs/features/focus_document_design.md §追補「主張の宛先」"
  verification:
    methods: [guardrail]
    unverified:
      - "実 LLM での役割判定の再実行（新しい span_id での run・永続化・教材の freeze は流していない）"
      - "既存 run の再永続化で旧行（span_001）と新行が同じ論文に混ざったときの画面上の表示"
related: [IK-0930]
view_of: []
history:
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      span_id を LLM の出力から外し、システムが block_id と位置から振るようにした（episteme-graph 692a72cf）。
  - date: '2026-11-07'
    field: resolution.landed_in
    from: "692a72cf"
    to: "692a72cf, d856e008"
    reason: >-
      span_id を LLM に写させる残り 2 経路を閉じた。equation_semantics の linked_text_spans は候補に S1..Sn の handle を付けて
      LLM には handle を返させ、システムが span_id / block_id に引き直す（一覧外の handle は落とした数を warning に残す）。
      claim_qualification の出力スキーマから span_id / block_id / section_id / source_span_id と写させる指示を外した。
---

## 課題

症状: 同じ論文の中で `claim_span_007` が複数の主張に当たり、教材の ⚓ が「特定できません」になる（第 17 周）。
主張参照の読み手はどれも、block を足したキー（`{block_id}:{span_id}`）・曖昧さの解決器（IK-0930 の `ClaimRefResolvers`）・
宛先の 3 段（course_content_builder）で補っていた。

原因（確定）: rhetorical_role の出力スキーマが `span_id` を LLM に書かせ、LLM は block ごとに `span_001` から番号を振っていた。
識別子の採番が LLM の見ている範囲（1 block）に閉じていたため、span_id も、それから作る agent claim_id も論文内で一意でなかった。

## 発見の観点

利用者の規則（2026-11-07）に照らして LLM 生成物の識別子を棚卸しした（inventory）。同じ層の equation_semantics・
claim_qualification が入力の正本 ID で LLM の値を上書きしているのと突き合わせ、rhetorical_role だけが LLM 採番のままと分かった（invariant_audit）。

## 解決の観点

採番の責務を LLM からシステムへ移した（responsibility_move）。ID の形を block_id と本文上の位置から作る形に変えた
（representation_change）。LLM には本文と範囲・役割だけを返させ、位置を確かめた後に振る。旧行は legacy_ids と解決器で
従来どおり解決し、旧形と新形の両方が解決することをテストで固定した。

## 一般化

利用者の規則: LLM API で何かを作るとき、変わってはならない識別子・個別の名前は LLM に作り直させず、システムが別に振って持つ。
LLM はそれに紐づく中身だけを返す。例外は理由を書く。確かめ方: LLM の出力スキーマに ID・名前の欄があれば、その値を
後段が採っているかを辿り、採っているなら入力の正本か、確かめた位置・本文から決定論で振る形に置き換える。
