---
id: IK-1164
title: "論文の数値結果（量）が観測系の主張として同定されないため、学習者が自分のシミュレーションで確かめた量の記帳先が台帳に無く、無関係な主張に結び付けた候補が立ち、教員の確定も量と主張の対応を問わずに検証スコープを足して学生向けの主張の一行に「検証の記録」として出す"
status: resolved
recorded_at: 2026-11-06
resolved_at: 2026-11-07
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/architecture/data-model.md"
feature_context:
  realizing: "学習者が自分のコードで論文の結果の量（最大質量）を再現して共有し、教員が台帳の候補を確定して主張の検証状態に反映する"
  layers: [simulation_bridge_sb, doubt_d]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [meaning, target]
    governance: [review]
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
    構造軸 representation — 観測系の主張は observation_claim_targets の 3 経路（DSL の MEASURES・theory
    stage・claim_type）で同定され、論文の数値結果（M_max = 2.062 M☉ の文）はどの経路にも入らない。run
    の比較が持つ「量（出力の記号・記載値）」を主張の側で受ける表現が無いので、量を確かめた結果に正しい記帳先が無い。接続軸 meaning / target — run
    の観測系の主張は学習者が一覧から選ぶだけで、比較した記号と主張の内容の対応は検査されず（E-0011 run 2 で χEFT の 1–2ρ₀ の自己整合の主張に M_max の run
    が付いた）、確定（store.decide_ledger_candidate）は condition = 入力・system = 配線名だけのスコープを足して unknown → indirectly_supported
    に上げる。スコープに出力の記号も比べた記載値も無いため、学生向けの主張の一行は「検証の記録（記録された条件: 入力 Gamma=2.0…）があります」となり、何を確かめたかが読めない。統制軸 review —
    対応の判断は教員の確定に委ねられているが、確定の画面と事実文は対応を問う材料（どの量を比べたか）を候補の文に出していない（IK-1165 と連鎖）。処理軸は none（各段は仕様どおりに動いている）。
generalization:
  level: repo_pattern
  general_form: "結果を受け止める側の項目が、結果の種類（量）を表す形で同定されないため、確かめた結果が無関係な項目に結び付けられ、その結び付きが検査されないまま上位の状態を上げる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0011（2026-11-06・campaign
    c-sandbox-p01-simlab・st-11-m1-neutron-first-sim・s-sim-own-code-share・コース 1bad7d9f・対象版 820ca694） の run
    1（20261106T135341Z-86178）で観測系の主張の一覧が χEFT の 4 件だけと確かめ、run 2（20261106T140444Z-87643）で回避策として claim ea819881
    に結び付けて共有 → 候補 c84784ac（run cc7dfb4d）。sim-sandbox E-0012（2026-11-06・campaign
    c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版 820ca694）
    の機構の確認（20261106T142730Z-90196・run d5b1d425・候補 2e728ed5 を確定）で ea819881 が indirectly_supported
    になり、学生（st-11）の主張の一行に入力条件が「検証の記録」として出た（E-0012-data/learner-ledger-ea819881-after-probe-confirm.json）。教員 run
    1（20261106T141256Z-88619）は同じ候補を理由付きで見送った。
resolution:
  perspective: [representation_change, carry_through]
  note: >-
    ①〜③を入れて解決（①は 6e96c234、②③は 22a0b640）。① 観測系の主張の同定に第 4 段 D（identified_via=result_claim）を足した:
    claim_type ∈ {result, main_result, result_claim, comparison} で本文が「記号 = 数値」（TeX 形式を含む。下付きの無い 1 文字と
    整数の組 N=15・z=0 は数えない）を含む主張で、取り出した記号を result_quantities に持ち、atomic の子がある親は外す（A>B>C>D・
    IK-1057 の除外はそのまま）。D は一覧を膨らませるので include_result_claims=True の呼び出しだけが求め（支持線 SL-3 と既定の
    呼び出しは含めない）、学習者の選択肢・実行・共有は D をプログラムの出力 / run の比べた記号に同じ量（quantity.same_quantity —
    書体命令と _{}^ を除き綴りのギリシャ文字名を文字に寄せた鍵の一致。部分一致では当てない）で当たるものだけ出して
    「この論文の結果の文（M_max）」を添える。教員の「観測を仮に倒す」の一覧は D も返し identified_via で見分ける。
    砂場 DB（読みのみ）で TeX 版 ce667c63 の D は 3 件（M_max・R_1.4・Λ_1.4 の atomic の文。親 fab8e885 は外れる）、
    出力 M_max の学習者の選択肢には 9c458bf5 だけが「この論文の結果の文（M_max）」として加わる。
    以下は①の前の記録。候補: ①結果の量（出力の記号＋記載値）を観測系の主張として同定する経路（結果の文の claim_type か theory stage の結果ノード）を足す。②run
    の比較した記号と主張の本文の対応を共有・確定の前に事実文で示す（対応が無ければ候補に「比べた量はこの主張に現れない」を出す）。③確定のスコープに比べた記号と記載値の出所を残し、学生向けの一行は「何を何と比べた記録か」を言う。①が根本、②③は誤った結び付きの弁。
    ②③を入れた（22a0b640）: 量の運搬と照合は core/simulation_bridge/quantity.py の 1 か所。③ 共有で立つ台帳候補が
    compared（symbol・reference_value・obtained_value・relative_diff・unit・axis）と module_label を持ち、D層 API の候補表現と
    スコープ表現に compared を出す。教員の確定でスコープの precision =「M_max: 出力 2.07138 と記載値 2.07（相対差 0.45%）」（量ごとの句を
    「・」でつなぐ）・domain =「理論モジュール『…』」（condition = 入力・system = 配線名は従来どおり）。学生向けの一行は compared のある
    スコープで「この内容には検証の記録があります（M_max の出力を記載値と比べ、相対差 0.45%。記録された条件: 入力 Gamma=2.0…）。」
    （記号・相対差・入力条件だけ。内部 ID・記帳者なし = KT7。compared の無い旧スコープの文は不変）。② 比べた記号が主張の本文・
    正規化文・概念名（大文字小文字を区別しない・TeX の書体命令を除いた形・M_max→maximum mass / 最大質量 等の小さな別名表）のどれにも
    現れなければ、候補の facts の先頭に「比べた量（M_max）はこの主張の本文に現れません。」、学習者の共有の応答に主張の本文の先頭で
    名指しした同じ文を出す（共有も確定も止めない。主張の本文が引けないときは出さない）。
    ①の調べ（砂場 DB・読みのみ）: TeX 版 ce667c63 には M_max の結果の文が main_result の主張として在る（9c458bf5 atomic_rewrite
    「…maximum mass is $M_\mathrm{max}=2.06^{+0.07}_{-0.09}$ (68% CI)」と親の fab8e885 claim_object）。theory の main 層には結果の
    段のノードが無い（Theory basis・Consistency relation の 2 つだけ）が、DSL には Result ノード n10「M_max, R_1.4, Lambda_1.4 with
    68% CI over 15 seeds」（値は持たない）があり、PRODUCES 辺 n1→n10 の evidence_refs.claim_ids が 9c458bf5（M_max）と R_1.4 の文を
    指す。観測系の主張の同定（A=MEASURES・B=観測の段・C=observable_definition/diagnostic_claim）はどれもこれを拾わない。
  landed_in:
    - "backend/core/simulation_bridge/quantity.py"
    - "backend/core/simulation_bridge/store.py"
    - "backend/core/simulation_bridge/service.py"
    - "backend/core/simulation_bridge/comparator.py"
    - "backend/api/routes/doubt.py"
    - "backend/api/routes/simulation_lab.py"
    - "backend/tests/test_simulation_bridge_quantity_ik1164.py"
    - "22a0b640"
    - "backend/core/doubt/observation_targets.py"
    - "6e96c234"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "砂場での共有 → 教員の確定 → 学生の一行の実機確認（docker の画面操作）は未実施。砂場 DB では D 段の同定と出力の記号による絞り込みを読みで確かめただけ"
      - "学習者の画面（simulation-lab.js）の結果の文の絞り込み・添え書きと、教員の「観測を仮に倒す」の添え書きは JS を実行して確かめていない"
      - "教員の検証シミュレーション画面（admin simulation bridge の一覧）は D 段を出さない（従来どおり A〜C）"
related: [IK-1165, IK-1172]
view_of: []
history:
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      ①（論文の結果の量の文を観測系の主張の第 4 段 D として同定し、出力の記号で絞って記帳先に出す）を入れた
      （episteme-graph 6e96c234）。②③（22a0b640）と合わせて、量を確かめた run の正しい記帳先が選べ、誤った結び付きには
      事実文が出て、確定は何を比べたかを残す。実機の確認は未実施（verification.unverified）。
  - date: '2026-11-07'
    field: resolution
    from: 未解決（候補①②③）
    to: ②③を実装（①は未実装・status は open のまま）
    reason: >-
      誤った結び付きの弁として、比べた量を台帳候補・確定スコープ・学生向けの一行まで運び（③）、比べた量が主張の本文に現れないことを
      候補と共有の応答の事実文で示した（②・episteme-graph 22a0b640）。①は砂場 DB で結果の文の在りか（main_result の主張と
      DSL の PRODUCES→Result 辺）を確かめたところまで。
---

## 課題

症状: 学生（P-01）は自分の TOV で M_max を確かめたが、台帳に記帳先が無く、回避策として χEFT の主張に結び付けた。教員が確定すると
χEFT の主張が「間接的な支持あり」になり、その主張を読む学生にポリトロープの入力条件が「検証の記録」として出る。

原因（確定）: 観測系の主張の同定が結果の量を受けない表現であることと、量と主張の対応がどの段でも検査されないこと（basis）。

## 発見の観点

ペルソナの通し（reproduction）で、正直な指定では記帳先が無く、回避策でだけ候補が立つことを見た。砂場 DB と API の台帳の前後
（data_inspection）で、確定が対応を問わずに検証状態を上げ、学生向けの一行に入力条件だけが出ることを確かめた。

## 解決の観点

未解決（resolution.note の①〜③）。何が分かれば解けるか: 論文の結果の文（数値＋記号）が theory 成果物のどこに残っているか
（結果ノード・claim_type）と、それを観測系の主張の候補に入れたときに既存の観測論文（DCF 等）の一覧が膨らまないか。

## 一般化

結果を外から持ち帰って台帳・評価に記帳する機能全般（外部実験・再現実行・査読コメント）で再発しうる。確かめ方: 結果の量を持つ
実行を共有し、記帳先の候補一覧にその量を述べる項目があるか、無関係な項目に付けたときに確定まで止まらないかを見る。
