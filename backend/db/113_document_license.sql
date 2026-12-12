-- Migration 113: 論文のライセンス（arXiv が公開している利用条件の写し）
--
-- 設計正本: docs/features/paper_license_design.md（LC-1〜LC-7）。
-- このファイルが DDL の正本。適用は `backend/core/migrations.py` のランナーが起動時に
-- 行う（冪等・毎起動・番号順に再実行）。すべて IF NOT EXISTS で冪等。
--
-- 何を保存するか:
--   arXiv が論文 1 本について公開しているライセンスの URL と、それを確かめた時刻、
--   問い合わせに使った arXiv ID。論文（documents）の行に持たせる — ライセンスは論文に
--   付く事実で、取得のたびに論文と一緒に管理する（オーナー指示 2026-12-12）。
--
-- 列の読み方:
--   license_checked_at IS NULL            … まだ確かめていない（未確認）
--   license_checked_at あり・license_url '' … 確かめたが arXiv の記録に記載が無い
--   license_checked_at あり・license_url あり … arXiv が返した URL（逐語）
--   license_arxiv_id                       … 問い合わせた arXiv ID（version 抜き）。
--                                            source_url 由来かファイル名からの推定かは
--                                            source_url の有無から読める。
--
-- 設計上の要点:
--   1. 保存するのは arXiv が返した URL だけ。種別（CC BY 等）・日本語の名前・再配布の
--      可否の文は URL から読み時に導く（core/paper_discovery/license.py）。語彙を足しても
--      行を書き換えなくてよい。
--   2. 取得の失敗は書かない（085 と同じ）。失敗は「未確認」のまま残り、後付けで埋まる。
--   3. シードしない・行を消さない・FK を足さない。

ALTER TABLE documents ADD COLUMN IF NOT EXISTS license_url TEXT NULL;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS license_checked_at TIMESTAMPTZ NULL;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS license_arxiv_id TEXT NULL;

-- 後付けの対象（未確認の行）を引くための部分索引。
CREATE INDEX IF NOT EXISTS idx_documents_license_unchecked
    ON documents (created_at)
    WHERE license_checked_at IS NULL;
