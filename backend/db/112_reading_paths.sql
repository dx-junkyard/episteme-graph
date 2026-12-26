-- Migration 112: 紹介の枠（Reading Path）— 指導者が、読む順と見る所と問いを若手に渡す面
-- 正本: docs/features/reading_path_design.md §4（データモデル）・§3（RP1〜RP8）
--
-- 変更概要（新しい表を 1 つ足すだけ。既存の表は変えない）:
--   reading_paths — 1 行 = 1 本の読む順。items は順序つきの列（段 / 論文の項目）を JSONB で持つ。
--
-- 補足:
--   - owner_id は users(id) への FK（NO ACTION）。AL1 により users 行は消えないので、
--     core/account_lifecycle.py の RETAIN_TABLES に宣言してある。
--   - 宛先は既存の開示範囲の語彙（private / group / public）。既定は private（RP2）。
--   - 退役は status の遷移（active → retired）。行を消さない（RP7）。本ファイルに DELETE 文は無い。
--   - items の語彙・上限の正本は backend/core/reading_paths/schema.py（DB は JSONB の配列であることだけを検査する）。
--   - シードなし。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動・番号順に全ファイルを再実行）。

CREATE TABLE IF NOT EXISTS reading_paths (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id    UUID NOT NULL REFERENCES users(id),
    title       TEXT NOT NULL,
    intro       TEXT NOT NULL DEFAULT '',
    visibility  TEXT NOT NULL DEFAULT 'private'
                    CHECK (visibility IN ('private', 'group', 'public')),
    group_id    UUID REFERENCES groups(id) ON DELETE SET NULL,
    items       JSONB NOT NULL DEFAULT '[]'::jsonb
                    CHECK (jsonb_typeof(items) = 'array'),
    status      TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'retired')),
    revision    INTEGER NOT NULL DEFAULT 1,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_reading_paths_owner ON reading_paths(owner_id);
CREATE INDEX IF NOT EXISTS idx_reading_paths_visibility ON reading_paths(visibility, status);
CREATE INDEX IF NOT EXISTS idx_reading_paths_group ON reading_paths(group_id);
