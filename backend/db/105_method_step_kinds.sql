-- Migration 105: 式の手順の「型」の読み取り（AI の候補 → 教員の確定）
-- 正本: docs/features/method_cards_design.md §21（Phase 2 の実装の契約）/ §4.3
--
-- 変更概要（新しい表を 1 つ足すだけ。既存の表は変えない = MC10）:
--   method_step_kinds — 式の手順 1 つに付ける「族」と「型」の読み取り。候補で始まり、教員の操作で確定する。
--                       確定した読み取りだけが構成図の族（アイコン）とカードの行き先を変える。
--
-- step_id は knowledge_derivation_steps.id（FK なし。再解析で手順が置き換わった行は live の手順に結べず、
-- 表示に出ない。行は残し、付け替えない）。family / kind_key の語彙は CHECK ではなくコードで検査する
-- （語彙から外した型の行を残すため。正本は backend/core/method_cards/vocab.py）。
-- created_by / decided_by は TEXT（users への FK を張らない）。行削除の API は作らない（MC9）。
-- シードしない。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動再実行）。

CREATE TABLE IF NOT EXISTS method_step_kinds (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id      UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    step_id          UUID NOT NULL,
    family           TEXT NOT NULL,
    kind_key         TEXT NOT NULL DEFAULT '',
    analysis_family  TEXT NOT NULL DEFAULT '',
    evidence_quote   TEXT NOT NULL DEFAULT '',
    origin           TEXT NOT NULL DEFAULT 'ai'
                     CHECK (origin IN ('ai', 'teacher')),
    status           TEXT NOT NULL DEFAULT 'candidate'
                     CHECK (status IN ('candidate', 'confirmed', 'dismissed', 'superseded')),
    basis            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by       TEXT,
    decided_by       TEXT,
    decided_at       TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_method_step_kinds_document
    ON method_step_kinds (document_id, status);

CREATE INDEX IF NOT EXISTS idx_method_step_kinds_step
    ON method_step_kinds (step_id);

-- 生きている行（candidate / confirmed）は手順 1 つにつき 1 つ。
CREATE UNIQUE INDEX IF NOT EXISTS uq_method_step_kinds_live
    ON method_step_kinds (step_id)
    WHERE status IN ('candidate', 'confirmed');
