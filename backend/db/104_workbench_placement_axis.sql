-- Migration 104: 作業台の置き方を「論文 × 軸」で 1 行にする
-- 正本: docs/features/workbench_design.md §11.10（2026-11-26 是正・S2-F5「2 軸の枠で論文が 1 ノードにしか置かれない」）
--
-- 変更概要（既存の表に列を 1 つ足し、一意制約を張り替える。行は消さない = WB7）:
--   workbench_frame_placements.axis_key — その置き方が属する軸（軸ノードの id）。
--     軸の外のノード（祖先に軸の無い領域・概念）は 1 つのまとまりとして 00000000-0000-0000-0000-000000000000。
--     既存の行はこの値になる（読み手はノードの属する軸を正とし、軸の無い行だけこの値を見る）。
--   一意制約 (frame_id, document_id) → (frame_id, document_id, axis_key)。
--     2 軸の枠では論文が軸ごとに 1 つずつ置かれ、升目（交差表）の空きが見えるようになる。
--
-- axis_key は軸ノードへの FK を張らない（軸を退いても行は残す。NOT NULL の既定値で軸の外を表す）。
-- シードしない。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動再実行）。

ALTER TABLE workbench_frame_placements
    ADD COLUMN IF NOT EXISTS axis_key UUID NOT NULL DEFAULT '00000000-0000-0000-0000-000000000000';

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'workbench_frame_placements_frame_id_document_id_key'
           AND conrelid = 'workbench_frame_placements'::regclass
    ) THEN
        ALTER TABLE workbench_frame_placements
            DROP CONSTRAINT workbench_frame_placements_frame_id_document_id_key;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'workbench_frame_placements_frame_doc_axis_key'
           AND conrelid = 'workbench_frame_placements'::regclass
    ) THEN
        ALTER TABLE workbench_frame_placements
            ADD CONSTRAINT workbench_frame_placements_frame_doc_axis_key
            UNIQUE (frame_id, document_id, axis_key);
    END IF;
END $$;
