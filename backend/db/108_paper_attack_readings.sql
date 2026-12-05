-- Migration 108: 論文の攻略の読み取り（AI の候補 → 教員の確定）
-- 正本: docs/features/attack_pattern_library_design.md §7（論文での現れ方）/ §15（Phase 2）
--
-- 変更概要（新しい表を 1 つ足すだけ。既存の表は変えない = AK9）:
--   paper_attack_readings — 「この論文は、この妨げに対して、この攻略の型で進み、これを手放した」の 1 行。
--                           文は持たず、論文の主張・式の手順への参照（stable_key の配列）だけを持つ（AK2）。
--                           候補で始まり、教員の操作で確定する（AK3）。
--
-- 参照（obstacle_claim_keys / concession_claim_keys / step_keys）は stable_key の配列（UUID でも agent ID でもない）。
-- 読むたびに live 行へ解決し、解決できない参照は落として事実文を出す（参照の再係留の表には載せない）。
-- strategy_entry_id は library_entries.id（FK なし・NULL = 型は未定）。about_entry_ids も FK なし。
-- obstacle_kind / concession_kind の語彙は CHECK ではなくコードで検査する（語彙から外した型の行を残すため。
-- 正本は backend/core/attack_patterns/vocab.py）。concession_kind は空 = 攻略の型のカードの手放すもの。
-- reading_key は document + 妨げの型 + 妨げの文の stable_key の集合 + 攻略の型 から作る決定論のキー
-- （正本は backend/core/attack_patterns/readings_store.py::reading_key）。生きている行（candidate / confirmed）は
-- reading_key ごとに 1 つ。見送った reading_key は AI が再提案しない（コードで検査）。
-- created_by / decided_by は TEXT（users への FK を張らない）。行削除の API は作らない（AK8）。
-- _live ビューは作らない（status の列で読み分ける）。D層の台帳・前提には結ばない（AK-O2）。シードしない。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動再実行）。

CREATE TABLE IF NOT EXISTS paper_attack_readings (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id            UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    obstacle_kind          TEXT NOT NULL DEFAULT 'other',
    strategy_entry_id      UUID,
    concession_kind        TEXT NOT NULL DEFAULT '',
    obstacle_claim_keys    JSONB NOT NULL DEFAULT '[]'::jsonb,
    concession_claim_keys  JSONB NOT NULL DEFAULT '[]'::jsonb,
    step_keys              JSONB NOT NULL DEFAULT '[]'::jsonb,
    about_entry_ids        JSONB NOT NULL DEFAULT '[]'::jsonb,
    status                 TEXT NOT NULL DEFAULT 'candidate'
                           CHECK (status IN ('candidate', 'confirmed', 'dismissed', 'superseded')),
    origin                 TEXT NOT NULL DEFAULT 'ai_reading'
                           CHECK (origin IN ('ai_reading', 'teacher')),
    reading_key            TEXT NOT NULL,
    basis                  JSONB NOT NULL DEFAULT '{}'::jsonb,
    decided_by             TEXT,
    decided_at             TIMESTAMPTZ,
    dismiss_reason         TEXT NOT NULL DEFAULT '',
    created_by             TEXT,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_paper_attack_readings_document
    ON paper_attack_readings (document_id, status);

CREATE INDEX IF NOT EXISTS idx_paper_attack_readings_strategy
    ON paper_attack_readings (strategy_entry_id)
    WHERE status = 'confirmed';

CREATE INDEX IF NOT EXISTS idx_paper_attack_readings_key
    ON paper_attack_readings (reading_key);

-- 生きている行（candidate / confirmed）は reading_key ごとに 1 つ。
CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_attack_readings_live
    ON paper_attack_readings (reading_key)
    WHERE status IN ('candidate', 'confirmed');
