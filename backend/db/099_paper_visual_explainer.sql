-- Migration 099: 論文の図解（Paper Visual Explainer, PV層）
-- 正本: docs/features/paper_visual_explainer_design.md §8（保存）・§9.2（音声キャッシュ）
--
-- 変更概要:
--   1. element_explanations.role の CHECK に 'visual_plate' を追加する（列は足さない — PV4）。
--      1 行 = 図 1 枚。element_type='document' / kind='contextual' / role='visual_plate'。
--      図の仕様・原稿・出所は evidence に持つ（backend/core/visual_explainer/schema.py の保存形）。
--      既存の 062 は編集しない。「制約の定義に visual_plate が含まれないときだけ DROP → ADD」の
--      形にする（制約名の存在確認だけでは語彙が広がらない）。
--   2. 新表 document_plate_audio_cache: 図 1 枚ぶんの読み上げ音声のキャッシュ。
--      explanation_id は element_explanations.id を指すが FK は張らない（図の編集は新しい行を
--      作って旧行を倒すため、古い音声はキーの上でも配信対象から外れる）。配信は text_hash が
--      いまの原稿のハッシュと一致するときだけ（二重の歯止め・§9.2）。教材の物理削除は
--      documents への FK の CASCADE で消える。users への FK は張らない。
--
-- このファイルが正本。適用は `backend/core/migrations.py` のランナーが起動時に行う
-- （冪等・毎起動再実行）。

-- ----------------------------------------------------------------------------
-- 1. role の CHECK 差し替え（'visual_plate' を追加）
-- ----------------------------------------------------------------------------
-- 旧定義（backend/db/062_discuss_opening_explanations.sql）:
--   CHECK (role IS NULL OR role IN ('discussion_seed'))
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'element_explanations_role_check'
          AND pg_get_constraintdef(oid) NOT LIKE '%visual_plate%'
    ) THEN
        ALTER TABLE element_explanations
            DROP CONSTRAINT element_explanations_role_check;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'element_explanations_role_check'
    ) THEN
        ALTER TABLE element_explanations
            ADD CONSTRAINT element_explanations_role_check
            CHECK (role IS NULL OR role IN ('discussion_seed', 'visual_plate'));
    END IF;
END $$;

-- ----------------------------------------------------------------------------
-- 2. 図の読み上げ音声のキャッシュ
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS document_plate_audio_cache (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    explanation_id  UUID NOT NULL,
    voice           TEXT NOT NULL,
    language        TEXT NOT NULL DEFAULT 'ja',
    text_hash       TEXT NOT NULL,
    audio_data      BYTEA NOT NULL,
    duration_ms     INTEGER,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (explanation_id, voice)
);

CREATE INDEX IF NOT EXISTS idx_document_plate_audio_cache_document
    ON document_plate_audio_cache(document_id);
