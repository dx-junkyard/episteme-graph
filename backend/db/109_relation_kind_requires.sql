-- Migration 109: 概念レジストリの関係の語 'requires'（先に知っておくこと）
-- 正本: docs/features/method_cards_design.md §9.2（前提）/ §10.1 / Phase 4
--
-- 前提: migration 082（概念レジストリ — 語彙表 knowledge_relation_kinds と
--       library_entry_relations.kind の FK）。
--
-- 変更概要（シードのみ）:
--   1. 語彙表 knowledge_relation_kinds に 'requires'（前提）をシードする。
--      コード側の正本は backend/core/schema.py::CONCEPT_RELATION_KINDS、日本語名は
--      backend/core/library/schema.py::RELATION_KIND_LABELS（一致は test_concept_registry_vocab.py が固定）。
--
-- 補足:
--   - 'requires' は有向（'broader' と同じ扱い）。subject = カード（先に知っておくことを要する側）、
--     object = 先に知っておくこと。relation_key は rel|requires|{subject}|{object} の順を保つ
--     （core/library/schema.py::build_relation_key — 対称の kind だけ端点を並べ替える）。
--   - 候補 → 確定は既存の decide_relation。カードに出すのは確定済みの 1 段だけ（連鎖を自動でたどらない）。
--   - 新しい表・列は作らない。行を消さない（MC9）。本ファイルにも DELETE 文は無い。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動・番号順に全ファイルを再実行）。

INSERT INTO knowledge_relation_kinds (kind, label) VALUES
    ('requires', '前提')
ON CONFLICT (kind) DO NOTHING;
