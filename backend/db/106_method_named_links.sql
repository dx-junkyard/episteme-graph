-- Migration 106: 式の手順を「名前のある手法」のカードへ結ぶ（同一性リンクの instance 型に derivation_step を足す）
-- 正本: docs/features/method_cards_design.md §22（Phase 3 の実装の契約）/ §4.2
--
-- 変更概要（CHECK の張り替え 1 つだけ。新しい表は作らない）:
--   element_identity_links.instance_element_type の CHECK に 'derivation_step' を足す。
--   instance_element_id = knowledge_derivation_steps.id（live 行の UUID）、shared_part_id = 名前のある手法の
--   library_entries（entry_type='method'・candidate_key = 'mc|named|…'）。
--
-- 設計上の要点:
--   - コード側の正本は core/deliberation/schema.py::IDENTITY_LINKABLE_ELEMENT_TYPES（集合の一致はテストで固定）。
--     W層 ElementRef の要素型（ELEMENT_TYPES）には足さない（symbol / theory_module と同じく、同一性リンクの
--     instance 型としてだけ使う）。
--   - 旧定義は 086 が 'theory_module' 入りで張り直したもの。086 の DROP ガードは「定義に theory_module が無いとき
--     だけ」、082 のガードは「symbol が無いときだけ」なので、ここで張る定義（両方を含む）をそれらが毎起動に
--     壊すことはない（往復しない）。既存の値はすべて残す。
--   - 行を消さない。DELETE 文は無い。シードしない。
--   - SQL 本文は psql で読める plain SQL で書く（LIKE のパーセント記号は 1 個）。psycopg2 向けの二重化は
--     ランナー core/migrations.py::escape_percent_for_driver が 1 箇所で行う。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う（冪等・毎起動再実行）。

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'element_identity_links_instance_element_type_check'
          AND pg_get_constraintdef(oid) NOT LIKE '%derivation_step%'
    ) THEN
        ALTER TABLE element_identity_links
            DROP CONSTRAINT element_identity_links_instance_element_type_check;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'element_identity_links_instance_element_type_check'
    ) THEN
        ALTER TABLE element_identity_links
            ADD CONSTRAINT element_identity_links_instance_element_type_check
            CHECK (instance_element_type IN (
                'figure', 'theory_component', 'theory_claim', 'equation', 'symbol',
                'theory_module', 'derivation_step'
            ));
    END IF;
END $$;
