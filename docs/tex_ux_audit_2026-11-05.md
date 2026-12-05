# 処理済みTeX論文のUX・構造化結果監査（2026-11-05）

## 対象と方法

ローカル環境の urakawa アカウントで教材一覧とグラフレビューを操作し、同アカウントの読み取りAPIで全9教材を確認した。採用runの成果物は `_load_analysis_artifacts` で取得し、本文・主張・コンポーネント・参照検証結果を照合した。認証情報は記録しない。

全9件がTeX tar.gzで、一覧のstatusはcompleted。うち7件は保存コンポーネントとグラフがあり、2件は両方とも0件。採用成果物に記録されたexport検証は8件がfailed_validation、1件がneeds_reviewであった。これは今回検証器を再実行した結果ではなく、保存済みの検証結果である。

主張の照合は要旨・中心命題・主要な数値や前提を対象とした標本調査。全数式の数学的妥当性、全claim、全edgeの意味的正確性を保証するものではない。Two-loop、Kurtosis、Kinetic、Trispectrum、Post-Newtonian、semileptonicの6件はMinIO原TeXも確認。DESI、Mpc、FoGの3件は保存document_structureのTeX由来本文とraw.latexに照合した。

## 全件の結果

ノード・辺数はAPIの全層合計で、主グラフの表示数とは異なる。

| arXiv | 論文（略称） | 保存component | ノード / 辺 | 保存検証error | 主な所見 |
|---|---|---:|---:|---:|---|
| 2610.13867v1 | Redshift-Space Power Spectrum at Two-Loop Order | 0 | 0 / 0 | 10 | assembly timeout、component/graph保存見送り |
| 2610.21235v1 | DESI DR1 LRG2 varying shape | 22 | 341 / 367 | 11 | 主張・数値・事前条件は概ね整合。式ラベル欠落 |
| 2610.08751v2 | Mpc units and prior-volume effects | 21 | 192 / 237 | 11 | 緩和効果と留保を保持。数式候補34に対し解決30 |
| 2609.35757v1 | Can Fingers of God be Resummed? | 24 | 464 / 5451 | 3 | 機構は再現。中心命題で原文のpotentiallyの留保が弱い |
| 2610.19001v1 | Kinetic Theory: Halo-based Approach | 40 | 180 / 278 | 21 | 数値と解釈は再現。中心命題のclaim参照3件とも不在 |
| 2610.08908v1 | Full-Shape Galaxy Trispectrum | 25 | 252 / 582 | 20 | 模型・検証構成は再現。導出端点・DSL根拠参照が欠落 |
| 2610.20589v1 | Post-Newtonian theory in de Sitter and anti-de Sitter spacetimes | 26 | 135 / 283 | 10 | 主要手順と次元条件は保持。手組み表題の抽出失敗 |
| 2407.01221v2 | Kurtosis consistency relation | 0 | 0 / 0 | 17 | assembly timeout。中心となる整合関係式のラベルがregistryにない |
| 2508.06322v2 | b→c semileptonic sum rule: Current status and prospects | 23 | 47 / 168 | 0（needs_review） | 概略は再現。手組み表題抽出失敗、thesis coverage到達0/67 |

## 重要な所見

### 完了していてもレビュー対象がない

Two-loop（document `4ab24c55-42de-486a-a602-90595edf2417`）とKurtosis（`3ae398d3-60d4-41eb-bb9d-e91d74acfba8`）は、component assemblyが330秒タイムアウト。代替候補12件ずつと操作グラフはrun artifactに残るが、`persist_claims_components_graph.components_skipped` と `graph_skipped` がtrueで、利用者向けの保存component/graphは空だった。候補を品質確認なしに本保存すべきとは判断していない。

画面は「解析パイプラインの完了後に開き直してください」と案内しており、すでに完了した利用者が次の確認に進めなかった。この文言を、グラフが表示できない事実と、教材一覧の解析状況・「⋯」→「検出要素」の確認案内に修正した。パイプラインのtimeout原因や保存データ自体を修復したわけではない。

### 内容の要約と、根拠へたどれる構造は別

- Two-loopの中心命題は、モデル適用範囲の拡張とσ8制約が大幅には改善しない限界を原要旨どおり保持。
- Kurtosisは2本の独立したkurtosis整合関係と非線形バイアス消去を文章では保持。一方、原TeXに存在する `kurtosis-consistency-1` / `kurtosis-consistency-2` が式registryのラベルにない。ラベル欠落と式本文全体の欠落は区別して追加調査すべきである。
- DESIはPlanck事前条件下の差<1/20σ、fσ8=0.444（+0.050/-0.047）を再現。原文内の残差定義の符号不一致もcomponentで保留しており、無理に整合させない良い例だった。
- Mpcはh依存のprior-volume効果、Mpc定義priorによる緩和、固定h診断、理想化実験の留保を保持。
- FoGはSPCFの環境応答、平均場近似の限界、λの自由関数、Poisson雑音の非減衰を保持。ただし原要旨の「potentially」に比べ中心命題は断定寄りで、条件・留保の保持を再確認する必要がある。
- Kineticの95%・85%・70%と降着・非等方性の解釈、Trispectrumのtree-level模型とP+B+T合同検証は概ね再現。

保存thesis coverageではKineticが30/56、Trispectrumが25/43、Post-Newtonianが21/33、semileptonicが0/67。これらは意味的正解率ではなく、成果物内の参照到達・裏付けの検査結果。Kinetic/Trispectrumにはそれぞれ導出端点欠落10件、DSL根拠参照切れ10件が記録され、実際にclaim_object_builderに参照先がない例を確認した。

### 表題とグラフの読みやすさ

表題未抽出2件は原TeXに表題が存在するが、通常の `\\title` ではなくcenter/titlepage内に手組みされている。一覧はarXiv IDだけになり教材を識別しにくい。

FoGは詳細層を含めると464ノード・5451辺だが主層は5ノード。DESIは主層6、Mpcは5。全層の件数だけで画面の過密さを断定しない。一部componentは同文summaryをoperationごとに分割しており、再利用単位の区別が利用者に伝わるか追加UX評価が必要。

## 修正と検証

- 変更: `frontend/public/js/admin-graph-review.js` の空状態案内。
- 回帰検証: `backend/tests/test_graph_review_ui_static.py`、119 passed / 2 skipped（論文解析品質の合格を意味しない）。`git diff --check` 成功。
- 再解析、承認、既存claim/componentの書換えは行っていない。
- ローカル反映: frontend再ビルドはベースイメージ取得待ちで中断。変更した静的JSを稼働中コンテナへコピーし、HTTP配信内容に新文言があり旧文言がないことを確認。ソース変更も保持しているが、Dockerイメージ自体の再ビルドは未完了。

## 残課題の優先順

1. component/graph保存見送りの理由を教材一覧から把握できる状態表示。
2. 原TeX→式registryのラベル対応、claim IDの正規化・伝達、導出端点欠落をそれぞれ原因別に修正。推測で参照を補わず検証を緩めない。
3. timeoutの入力量・実行条件を調べ、既存の人手判断を守れる再解析経路で回復を検証。
4. 主張の条件・留保を保つ抽出と手組み表題の抽出。

総合評価: 概略を読む用途では有用な成果があるが、「重要主張から原論文の式・導出・根拠へ確実にたどれる」学習UXとして問題なしとは判断できない。
