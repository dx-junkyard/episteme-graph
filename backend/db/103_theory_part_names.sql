-- Migration 103: 理論モジュールの部品の短い名前（AI の候補 → 教員の確定）
-- 正本: docs/features/theory_architecture_diagram_design.md §12（PN1〜PN7）
--
-- 変更概要（新しい表を 1 つ足すだけ。既存の表は変えない = PN6）:
--   theory_part_names — 構成図の部品（外枠モジュール・内側のまとまり・母線・結果の吸い込み口）に付ける
--                       短い名前。候補で始まり、教員の操作で確定する。作り直しで倒すのは candidate だけ。
--
-- part_key はモジュール = module_key / 母線 = eq:{equation_id} / 吸い込み口 = sink:{出力の式の ID を昇順に連結}。
-- 再解析で式が変わるとキーも変わり、古い名前はどの部品にも付かなくなる（行は残す。対応は推測しない）。
-- created_by / decided_by は TEXT（users への FK を張らない）。行削除の API は作らない（PN5）。
-- シードしない。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動再実行）。

CREATE TABLE IF NOT EXISTS theory_part_names (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id  UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    part_key     TEXT NOT NULL,
    part_kind    TEXT NOT NULL
                 CHECK (part_kind IN ('module', 'inner', 'bus', 'sink')),
    name         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'candidate'
                 CHECK (status IN ('candidate', 'approved', 'dismissed', 'superseded')),
    origin       TEXT NOT NULL DEFAULT 'ai'
                 CHECK (origin IN ('ai', 'teacher')),
    basis        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by   TEXT,
    decided_by   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_theory_part_names_document
    ON theory_part_names (document_id, status);

-- live（candidate / approved）は (document_id, part_key) で 1 つ。
CREATE UNIQUE INDEX IF NOT EXISTS uq_theory_part_names_live
    ON theory_part_names (document_id, part_key)
    WHERE status IN ('candidate', 'approved');
