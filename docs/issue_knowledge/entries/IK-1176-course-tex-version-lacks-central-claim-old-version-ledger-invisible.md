---
id: IK-1176
title: "コースの教材の TeX 版に、旧版にある論文の中心の主張（3 つのサブ母集団）が抽出されておらず、主張のある旧版に台帳を記帳すると旧版はコースの教材ではないため学生には 404 で見えず、旧版の台帳は論文名を「題名を引けない論文」と出す"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/pipeline/overview.md"
  - "docs/architecture/data-model.md"
feature_context:
  realizing: "教員が論文の中心の主張に検証の記録を残し、コースでその論文を読む学生に見せる"
  layers: [pipeline_a, doubt_d, versioning_v]
classification:
  axes:
    processing: [unknown]
    structure: [none]
    connection: [version]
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
    仮説: 接続軸 version — 台帳は文書の版ごとの主張に付き、コースの教材は TeX 版 d82c5f0a。中心の主張 58757200 は旧版 7954db7d
    にしか無く、旧版の台帳はコースの学生の経路（learning ledger API）から 404。版をまたいで同じ主張を引き継ぐ対応が無いので、記録が教材の版に届かない。処理軸 unknown — TeX
    版で主張が抽出されない理由（抽出の欠落か、分割の違いで別の文になったか）を見ていない。統制軸 unknown。確定に要る確認: d82c5f0a の主張・チャンクに「three different
    sub-populations」の文があるか、E-0004 の chunk との突き合わせ。
generalization:
  level: repo_pattern
  general_form: "記録を付けた版と利用者が読む版が別で、版をまたいで同じ対象を引き継ぐ対応が無いため、記録が読み手に届かない"
pattern: id-not-stable-across-versions
discovery:
  perspective: [data_inspection, reproduction]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の (d)。DB で TeX 版 d82c5f0a に 3 サブ母集団の主張が無いことを確かめ、旧版 7954db7d の 58757200 に記帳。学生 st-12 のGET
    /api/learning/courses/1bad7d9f/ledger/claim/58757200 は 404。機構の確認（20261106T142730Z-90196）手 9
    で旧版の台帳の対象が「題名を引けない論文」。
resolution:
  perspective: [pending]
  note: >-
    未解決。まず TeX 版で主張が欠ける原因（抽出か分割か）を確かめる。版をまたぐ台帳の引き継ぎは別の判断。
  landed_in: []
related: [IK-1173]
view_of: []
history: []
---

## 課題

症状: 論文の中心の主張がコースの教材の版に無く、旧版に記帳した検証の記録は学生から見えない。旧版の台帳は論文名を引けない。

原因（仮説）: 版ごとの主張に台帳が付き、版をまたぐ対応が無い。TeX 版で主張が欠ける理由は未確認（basis）。

## 発見の観点

DB で版ごとの主張を読み（data_inspection）、学生の資格で台帳 API を叩いた（reproduction）。

## 解決の観点

未解決。抽出の欠落か分割の違いかの確認が先。

## 一般化

同じ論文の複数の版を並行して持つ仕組み全般で再発しうる。確かめ方: 旧版の主張に記録を付け、教材の版を読む利用者から見えるかを見る。
