-- Migration 100: 論文の図解の音声解説つき動画（PV層の拡張）
-- 正本: docs/features/paper_visual_explainer_design.md §17.4
--
-- 新表 document_plate_videos: 1 論文につき動画 1 本（派生キャッシュ。作り直しは上書き）。
--   - 配信は status='ready' かつ content_hash が「いまの承認済みの図の列」から計算した値と
--     一致するときだけ（古い動画を出さない歯止めは読み時の突き合わせ）。
--   - direction は演出（読み上げの文ごとに図のどこを強調するか）の JSON。
--   - 教材の物理削除は documents への FK の CASCADE で消える。users への FK は張らない
--     （created_by は TEXT）。
--
-- このファイルが正本。適用は `backend/core/migrations.py` のランナーが起動時に行う
-- （冪等・毎起動再実行）。

CREATE TABLE IF NOT EXISTS document_plate_videos (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id   UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    status        TEXT NOT NULL DEFAULT 'rendering'
                  CHECK (status IN ('rendering', 'ready', 'failed')),
    content_hash  TEXT NOT NULL DEFAULT '',
    language      TEXT NOT NULL DEFAULT 'ja',
    direction     JSONB NOT NULL DEFAULT '{}'::jsonb,
    video_data    BYTEA,
    duration_ms   INTEGER,
    degraded      BOOLEAN NOT NULL DEFAULT FALSE,
    notice        TEXT NOT NULL DEFAULT '',
    created_by    TEXT NOT NULL DEFAULT '',
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    UNIQUE (document_id)
);
