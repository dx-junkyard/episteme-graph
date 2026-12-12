# 論文のライセンス（Paper License — arXiv の利用条件を論文と一緒に持つ）

> **状態: 実装済み（v1）**（2026-12-13 起票・同日に実装。実装記録は §8）。
> 要求の出どころ: オーナー指示（2026-12-12）「arXiv から論文を取得する際、ライセンスを確認する機能をつけよ。
> 既存の取得論文についてもライセンス情報を取得し、論文と一緒にデータ管理せよ」。きっかけは、周回記録と
> テスト用 fixture に論文由来の文が入っており、外へ出してよいかを判断する材料がシステムに無かったこと。
> 関連: [論文ディスカバリー層](paper_discovery_design.md)（PD1〜PD8）/ [論文レーダー](paper_radar_design.md) §14 /
> [URL 指定による教材取得](url_material_upload_design.md)（UF1〜UF6）/ [知識の転用層](knowledge_transfer_design.md)（束の持ち出し）。

## 1. 何をするか

- arXiv から論文を取得するたびに、その論文のライセンスを arXiv に 1 回問い合わせ、論文の行に残す。
- 既存の論文は、後付けの操作で同じ問い合わせをして埋める。
- 教材管理の行に「ライセンス: CC BY 4.0」のように 1 行で出す。束（export）の来歴にも載せる。

このシステムの中で論文を読み、解析し、議論する分にはライセンスは妨げにならない。効くのは**外へ出すとき**
（束の持ち出し・リポジトリへの fixture の同梱・画面の写しの公開）で、そのときに判断の材料が手元にあるようにする。

## 2. 取得口

arXiv の検索 API（Atom）はライセンスを返さない。ライセンスは OAI-PMH の `metadataPrefix=arXiv` の記録にだけ載る。

```
GET https://oaipmh.arxiv.org/oai?verb=GetRecord&identifier=oai:arXiv.org:{id}&metadataPrefix=arXiv
→ <license>http://creativecommons.org/licenses/by/4.0/</license>
```

実機で 1 回確かめた（2407.01221 → CC BY 4.0。旧 `export.arxiv.org/oai2` はここへ転送される）。
返るのは最新版のライセンスで、版ごとの違いは持たない（キーは version 抜きの arXiv ID）。

## 3. 不変条項

| ID | 内容 |
|---|---|
| LC-1 | **保存するのは arXiv が返した URL だけ**。種別・日本語の名前・再配布についての 1 文は URL から読み時に導く（`core/paper_discovery/license.py`・語彙は `label_vocab` の 3 表）。画面に語彙の表を持たない |
| LC-2 | **論文の行に持つ**（`documents.license_url` / `license_checked_at` / `license_arxiv_id`・migration 113）。取得と同じ INSERT で記帳する |
| LC-3 | **外部の行儀**（PD7 継承）: 宛先は定数ホスト・1 回の確認 = HTTP 1 回・リトライなし・最小間隔 3 秒・429 を受けたら窓の間は出さない。取得に失敗した論文のライセンスは確かめない |
| LC-4 | **取得を止めない**。確かめられなければ「未確認」で受理し、後付けで埋める。失敗は書かない（「確かめたが記載なし」と取り違えない） |
| LC-5 | **未確認も事実として出す**。知らないライセンス・未確認・記載なしを「再配布できる」側に倒さない |
| LC-6 | **後付けは明示の操作**（`POST /api/admin/discovery/licenses/backfill`）。1 回の要求で問い合わせる本数に上限・同じ論文の別の取り込みが確かめ済みなら問い合わせずに写す・429 で止めて確かめた分だけ残す |
| LC-7 | **束に載せる**。export の `provenance.source_licenses` に論文ごとのライセンスを載せる（未確認も載せる） |

条文の要約（`terms_note`）は法的な助言ではない。判断が要るときは URL の原文を読む。

## 4. データ

| 列 | 読み方 |
|---|---|
| `license_checked_at` が NULL | まだ確かめていない |
| 時刻あり・`license_url` が空 | 確かめたが arXiv の記録に記載が無い |
| 時刻あり・`license_url` あり | arXiv が返した URL（逐語） |
| `license_arxiv_id` | 問い合わせた arXiv ID。`source_url` 由来かファイル名からの推定かは `source_url` の有無から読める |

キーは 12 語（`cc_by` / `cc_by_sa` / `cc_by_nc` / `cc_by_nc_sa` / `cc_by_nd` / `cc_by_nc_nd` / `cc0` /
`arxiv_nonexclusive` / `arxiv_assumed` / `other` / `not_stated` / `unchecked`）。再配布は 4 段
（`allowed` / `allowed_with_conditions` / `not_allowed` / `unknown`）。

## 5. 経路

- 取得: `api/source_resolution.py::fetch_arxiv_source` が本体の取得（最大 2 回）に成功したあと `lookup_license` を 1 回呼び、
  `ResolvedSource.license` に載せる。3 つの取り込み口（URL から取得・arXiv から探す / レーダーの取り込み・キューの worker）が
  `_accept_material_source(license_fact=)` へ渡す。**arXiv の論文 1 本の取り込みで外へ出る回数は最大 3 回**（本体 2 + ライセンス 1・別ホスト）。
- 表示: `MaterialOut.license`（7 キー）→ `admin.js::materialLicenseChipHtml`。事実の表示なので `data-ui-anchor` は付けない。
- 後付け: 自分の論文（管理者は全員分）。arXiv ID は `source_url` から、無ければファイル名からの推定（曖昧なら推定しない）。
  arXiv の論文として読めない教材は未確認のまま残る。監査は `AUDIT_ENTITY_PAPER_DISCOVERY`（`license_recorded`）。
- 設定: `ARXIV_LICENSE_CHECK_ENABLED`（既定 true）/ `ARXIV_LICENSE_BACKFILL_PER_CALL`（既定 10）。

## 6. 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 外部を 1 回多く呼ぶ | `external-budget-exceeded` | 1 論文 1 回・取得成功の後だけ・429 の窓・後付けは上限つきで既知は写す（LC-3・LC-6） |
| 確かめられなかったのに「記載なし」と残る | `failure-reported-as-success` | 失敗は書かない。OAI のエラー応答はパースの失敗にする（LC-4） |
| 取り込み口が 3 つある | `condition-not-propagated` | 確認は解決器の 1 箇所・3 口が同じ引数で渡すことをテストで固定 |
| 語彙を画面にも書く | `duplicate-canonical-sources` | 表示名と要約はサーバが解決済みで返し、JS に表を持たないことをテストで固定（LC-1） |
| 作った列が使われない | `available-but-unwired` | 教材行と束の来歴の 2 つの読み手を同時に配線（LC-5・LC-7） |

## 7. 非スコープ（v1）

- ライセンスによる取り込み・公開・束の持ち出しの**制止**（v1 は事実を出すだけ。制止するかはオーナー判断 — 推奨: 束の持ち出しに事実文を出す所まで）
- 後付けの画面のボタン（v1 は API）/ 学習者向けの表示 / arXiv 以外の出所のライセンス / 版ごとのライセンス / 定期の確かめ直し

## 8. 実装記録（2026-12-13）

- migration `backend/db/113_document_license.sql`（列 3 つ + 部分索引・冪等・シードなし）。
- core `backend/core/paper_discovery/license.py`（純関数）/ `license_client.py`（HTTP）/ `license_store.py`（SQL）、語彙 `label_vocab.PAPER_LICENSE_*`。
- api `source_resolution.py` / `routes/admin.py` / `routes/paper_discovery.py`（後付け）/ `ingest_worker.py` / `routes/export.py`。
- テスト `backend/tests/test_paper_license.py`（fixture は実機の応答から要旨を除いたもの）。
- 既存の論文への後付けの結果と、確かめていない範囲は課題ナレッジの該当エントリに残す。
