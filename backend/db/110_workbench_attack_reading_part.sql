-- Migration 110: 作業台の部品の種別「攻略の読み」（attack_reading）
-- 正本: docs/features/attack_pattern_library_design.md §11（学習者と作業台・Phase 3）/
--       docs/features/workbench_design.md（WB1〜WB8）
--
-- 前提: migration 102（作業台 — workbench_parts）。
--
-- 変更概要:
--   1. workbench_parts.layer の CHECK に 'attack_reading' を足す（102 の 5 語はすべて残す・
--      086 / 106 と同じ冪等な張り替え）。コード側の正本は backend/core/workbench/schema.py::PART_LAYERS_ALL。
--   2. workbench_parts.attack_reading JSONB（攻略の読みの本文
--      {document_id, obstacle_kind, strategy_key, strategy_name, concession_kind, note}）。
--      ほかの種別の部品では空のオブジェクト。document_id は読める論文の中だけ（WB3 — 検査はコード側）。
--
-- 補足:
--   - 新しい表は作らない。持ち主は従来どおり owner_id（本人のみ — WB1）。
--   - 攻略の読みは共通ライブラリの部品ではないので、共有（候補に出す）の対象にしない（コード側で 409）。
--   - 教員が確定した読み取り（paper_attack_readings・migration 108）には結ばない。並べて見るのは読み時だけ。
--   - シードしない。行を消さない（WB7）。本ファイルにも DELETE 文は無い。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動・番号順に全ファイルを再実行）。

ALTER TABLE workbench_parts
    ADD COLUMN IF NOT EXISTS attack_reading JSONB NOT NULL DEFAULT '{}'::jsonb;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'workbench_parts_layer_check'
          AND pg_get_constraintdef(oid) NOT LIKE '%attack_reading%'
    ) THEN
        ALTER TABLE workbench_parts DROP CONSTRAINT workbench_parts_layer_check;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'workbench_parts_layer_check'
    ) THEN
        ALTER TABLE workbench_parts
            ADD CONSTRAINT workbench_parts_layer_check
            CHECK (layer IN ('term', 'equation', 'procedure', 'assumption', 'verification', 'attack_reading'));
    END IF;
END $$;
