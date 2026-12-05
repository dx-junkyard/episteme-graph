-- Migration 098: チャンクごとの日本語の要約と、その埋め込み（IK-1191・sim-sandbox 第 9 周）
--
-- 英語の論文の節を日本語の言い換えで尋ねると、問いと本文の埋め込みの類似度が無関係な論文と
-- 同じ 0.23 前後になり、採用下限 0.30 に届かない（下限は妥当。問いの側に論文の英語の語が無い）。
-- 取り込み時に各チャンクの日本語の要約（150〜300 字・論文固有の英語の語は括弧で残す）を
-- 段 source_summary_ja で作り、その埋め込みを embedding_ja に持つ。検索
-- （api/services.py::search_chunks_with_metadata）は本文と要約の類似度の大きい方で並べる。
-- 要約は検索の鍵であって、AI に渡す本文・出典表示は従来どおり chunks.text。
--
-- 既存行は NULL のまま（埋め戻しは backend/scripts/backfill_chunk_summaries_ja.py）。
-- 要約の無い行は本文の埋め込みだけで引く（従来と同じ）。
-- HNSW 索引は init.sql の idx_chunks_embedding と同じ halfvec(3072) のキャスト
-- （vector 型の HNSW は 2000 次元が上限のため）。
--
-- このファイルが正本。適用は `backend/core/migrations.py` のランナーが起動時に行う（冪等・毎起動再実行）。

ALTER TABLE chunks ADD COLUMN IF NOT EXISTS summary_ja TEXT;
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_ja vector(3072);

CREATE INDEX IF NOT EXISTS idx_chunks_embedding_ja ON chunks
    USING hnsw ((embedding_ja::halfvec(3072)) halfvec_cosine_ops);
