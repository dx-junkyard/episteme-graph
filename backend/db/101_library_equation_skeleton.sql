-- Migration 101: 共通ライブラリの「式」の層（骨格の一致による同一性候補）
-- 正本: docs/features/shared_library_vision_design.md §4.3・§12
--
-- 前提: migration 082（概念レジストリ — 語彙表 knowledge_entry_types /
-- knowledge_mapping_justifications と element_identity_links の instance 型 CHECK。
-- 'equation' は 048 の時点から instance 型に入っているので CHECK は張り直さない）。
--
-- 何をするか:
--   1. 語彙表 knowledge_entry_types に 'equation'（式）をシードする。
--   2. 語彙表 knowledge_mapping_justifications に 'skeleton_match'（記号を読み替えた形の一致）を
--      シードする。
--   いずれも ON CONFLICT DO NOTHING なので毎起動の再実行で何も起きない。値と文言は
--   core/schema.py::LIBRARY_ENTRY_TYPES / MAPPING_JUSTIFICATIONS と
--   core/library/schema.py::ENTRY_TYPE_LABELS / JUSTIFICATION_LABELS（admin.js の逐語ミラー）に
--   同じものを足す（一致は backend/tests/test_concept_registry_vocab.py が固定）。
--
-- 設計上の要点:
--   - 新しい表・列は作らない。式のエントリは library_entries の 1 行（entry_type='equation'）、
--     論文の式との対応は element_identity_links（instance_element_type='equation'・
--     instance_element_id は agent の式 ID・instance_document_id で論文を区別）。
--   - 行を消さない（CL9）。本ファイルにも DELETE 文は無い。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動・番号順に全ファイルを再実行）。

INSERT INTO knowledge_entry_types (entry_type, label) VALUES
    ('equation', '式')
ON CONFLICT (entry_type) DO NOTHING;

INSERT INTO knowledge_mapping_justifications (justification, label) VALUES
    ('skeleton_match', '記号を読み替えた形の一致')
ON CONFLICT (justification) DO NOTHING;
