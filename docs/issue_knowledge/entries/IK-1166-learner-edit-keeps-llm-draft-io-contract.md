---
id: IK-1166
title: "学習者が自分のコードに置き換えても io_contract が生成時の LLM 下書きのまま写されるため、入出力欄がコードの実際の入力・出力と食い違う"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
feature_context:
  realizing: "学習者が生成された下書きを自分のコードで置き換え、入出力欄を見ながら値を入れて実行する"
  layers: [simulation_bridge_sb, learner_experience_b]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [version]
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
    接続軸 version — edit は新しい版の source_code を保存するが、io_contract は前の版から写す（simulation_lab.py edit）。io_contract
    はsource_code の派生物なのに、元が変わっても作り直されない。E-0011 では入力欄が ε_0 等・出力が「—」のまま、実際の入力（K・Gamma
    等）と出力（M_max・R_1.4）と食い違った。生成のたびに LLM の io_contract が変わる（run 1 は入力 3、run 2 は入力 2＋パラメータ
    N_c）ことも同じ派生物の揺れ。処理軸・構造軸・統制軸は none（契約を補う関数 complete_contract_from_source は生成側にあり、edit に配線されていない）。
generalization:
  level: repo_pattern
  general_form: "正本（コード）を利用者が差し替えても、その派生物（入出力の宣言）が前の版から写されて作り直されず、画面が古い宣言を出し続ける"
pattern: stale-derivative-served
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0011（2026-11-06・campaign
    c-sandbox-p01-simlab・st-11-m1-neutron-first-sim・s-sim-own-code-share・コース 1bad7d9f・対象版 820ca694） の run 1・2 の手
    10（edit 後の応答）で、入出力欄が生成時の io_contract のままだった。学習者のコード（sim-sandbox sims/p01-tov/simlab_program.py）は入力を補助関数
    _value(inputs, params, "K") で読み、simulate が dict リテラルで M_max 等を返す。
resolution:
  perspective: [pending]
  note: >-
    未解決（設計の素描）。edit で io_contract をコードから作り直し、provenance に io_contract_origin = learner_edit を残す。出力は simulate の
    return の dict リテラルの文字列キー、入力・パラメータは ast_guard.required_keys（inputs["k"] / inputs.get("k",
    既定)）。ただし学習者のコードは補助関数経由で読む書き方が普通にあり（E-0011 のコードは required_keys で入力 0 件）、補助関数の呼び出しに inputs / params
    と文字列定数を渡す形を拾う解析を足すか、学習者が入出力を宣言する欄を置くかの判断が要る。前の版と同じ記号の単位・種類は引き継ぐ。このため本周では直さず、判断材料として残す。
  landed_in: []
related: [IK-1168]
view_of: []
history: []
---

## 課題

症状: 自分のコードに置き換えた後も、入出力欄は生成時の LLM 下書きの記号（ε_0 等）と「出力 —」を出し続ける。

原因（確定）: edit が io_contract を前の版から写すだけで、コードから作り直さない（basis）。

## 発見の観点

ペルソナの通しで edit 後の入出力欄と学習者のコードの入出力を突き合わせた（reproduction・data_inspection）。

## 解決の観点

未解決。素描は resolution.note。補助関数経由の読み取りをどこまで解析するか、学習者に宣言させるかが決まれば実装は小さい。

## 一般化

利用者がコード・設定の正本を差し替えられる機能全般で、派生の宣言（スキーマ・入出力・目次）を写す箇所に再発しうる。確かめ方:
正本を全く別の中身に差し替え、派生の表示が新しい正本に従うかを見る。
