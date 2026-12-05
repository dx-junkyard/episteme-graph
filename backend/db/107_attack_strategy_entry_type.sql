-- Migration 107: 攻略の型のライブラリ — ライブラリの種別 'strategy'（攻略の型）を語彙表に足す
-- 正本: docs/features/attack_pattern_library_design.md §5.1（置き場）/ §15（Phase 1）
--
-- 前提: migration 082（概念レジストリ — 語彙表 knowledge_entry_types と library_entries.entry_type の FK）。
--
-- 変更概要（シードのみ）:
--   1. 語彙表 knowledge_entry_types に 'strategy'（攻略の型）をシードする。
--      コード側の正本は backend/core/schema.py::LIBRARY_ENTRY_TYPES、日本語名は
--      backend/core/library/schema.py::ENTRY_TYPE_LABELS（一致は test_concept_registry_vocab.py が固定）。
--
-- 補足:
--   - 新しい表・列は作らない。攻略の型のカードは library_entries の 1 行（entry_type='strategy'・
--     domain_key='unassigned'・candidate_key = 'ak|{slug}'・本文は body.attack_card）。
--     同梱の原案 backend/library_common/attack_cards.json は起動時のシード取込が候補で入れ、凍結しない。
--   - 論文での現れ方（攻略の読み取り）の表は Phase 2 の migration で足す（本ファイルでは作らない）。
--   - 行を消さない（AK8）。本ファイルにも DELETE 文は無い。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動・番号順に全ファイルを再実行）。

INSERT INTO knowledge_entry_types (entry_type, label) VALUES
    ('strategy', '攻略の型')
ON CONFLICT (entry_type) DO NOTHING;
