---
id: IK-1190
title: "出典カードの参照で学習チャットに渡った台帳の事実文が 1 往復で消え、次の手で AI が前の答えの probe-agent・人の判断を「根拠なく付け加えた」と撤回する"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/assistant_screen_adapter_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が出典カードの検証の記録について続けて尋ねても、AI が前の答えで使った台帳の事実を保ったまま答える"
  layers: [rag_chat, doubt_d]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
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
    接続軸 information — 画面文脈（kind verification）は送られた往復でだけ解決され、assistant の手にも持ち越しにも残らなかった。
    IK-1160 の持ち越しは前の手が引用したチャンクだけを運び、画面文脈の事実は運ばない。手 10 は画面文脈が無く（chat_context_screen の
    screen_context_sent が false）、前の答えにある probe-agent・人の判断の根拠が文脈に無かった。処理・構造・統制は none（各段は単体で
    正しく、運ぶ段が無かった）。
generalization:
  level: repo_pattern
  general_form: "往復ごとに材料を組み直す対話で、前の手だけに渡した事実が次の手に運ばれず、前の答えを根拠の無いものとして撤回する（sim-sandbox K-0004「前の答えの根拠を値が見える形で次の手に運ぶ」の画面文脈版）"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0018（修正後・3cc94884 の砂場・campaign c-sandbox-p01-ledger-reading）の run 20261107T015303Z-71647。手 9 で AI が
    「実行主体 probe-agent」「人の判断『採用（K235）』」を正しく使い、手 10（「配線なし」の問い）で「前の回答の probe-agent や
    『採用（K235）』は、提示された記録にはなく、根拠なく付け加えてしまいました」と撤回した。api-server の chat_context_screen ログで、
    手 9 は has_ledger: true、手 10 は screen_context_sent: false を確かめた（data_inspection）。
resolution:
  perspective: [carry_through, guardrail_fix]
  note: >-
    サーバが手ごとにブロックに載った出典カードの台帳の参照を assistant の手のメタ screen_ledger_refs に焼き込み（学習者向けの履歴 GET
    からは外す・sources 付きで送り返す手にも保存済みから戻す）、次の手で最大 3 手まで遡って参照を台帳の投影から引き直し、
    BLOCK_HEADER_LEARNING_CARRIED のブロックで今の手の画面文脈の後ろに置く（recorded の行だけ・grounding の論文の中・上限
    MAX_LEARNING_VERIFICATION_FACTS・今の手の参照と重複除去・elicit / casual では運ばない）。運んだときは SL1 の拘束も付ける。
    chat_context の carry.screen_ledger に内訳を残す。持ち越しの有無・上限・重複除去・ログ・履歴の配管をテストで固定した。
  landed_in:
    - "backend/api/routes/learning.py"
    - "backend/core/assistant_context/schema.py"
    - "backend/core/assistant_context/resolvers/learning.py"
    - "backend/tests/test_ik1190_carry_screen_ledger_facts.py"
  verification:
    methods: [guardrail]
    unverified:
      - "再ビルドした砂場で、続きの問いの手の chat_context の carry.screen_ledger に参照が入り、撤回が無いこと（E-0018 の再計測）"
related: [IK-1160, IK-1188, IK-1189]
view_of: []
history: []
---

## 課題

症状: 出典カードの台帳の事実を使って答えた次の手で、AI がその事実を「記録に無い」と撤回する。

原因: 画面文脈の事実がその往復でしか解決されず、次の手に運ぶ段が無かった（basis）。

## 発見の観点

E-0018 の手 9・10 を読み（reproduction）、chat_context_screen ログで手 10 に画面文脈が無いことを確かめた（data_inspection）。

## 解決の観点

参照を assistant の手に焼き込み、次の手で台帳から引き直して運んだ（carry_through）。持ち越しの有無・上限・重複除去・ログを
テストで固定した（guardrail_fix）。

## 一般化

往復ごとに材料を組み直す対話全般（検索のチャンク・画面文脈・道具の結果）。確かめ方: ある手だけに渡した事実を使わせ、その事実を
渡さない手で同じ事実に触れる問いを送り、撤回しないかを見る（K-0004）。
