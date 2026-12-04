-- Migration 111: 研究者ロール（users.role の CHECK に 'researcher' を足す）
-- 正本: docs/features/researcher_role_design.md §7
--
-- 前提: init.sql（users.role TEXT NOT NULL DEFAULT 'learner' + インラインの CHECK）。
--
-- 変更概要:
--   1. users.role の CHECK を ('learner', 'researcher', 'instructor', 'admin') に張り替える。
--      既存の行は動かさない（値の追加だけ）。
--
-- 補足:
--   - コード側の正本は backend/core/role_policy.py::DB_ROLES（一致は test_role_policy.py が固定）。
--   - init.sql のインライン CHECK は自動名 users_role_check になる。名前が違う環境でも外せるよう、
--     users の role 列に掛かる CHECK を定義の中身で探して外す。
--   - 新しい表・列は作らない。行を消さない。本ファイルに DELETE 文は無い。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動・番号順に全ファイルを再実行）。

DO $$
DECLARE
    c RECORD;
BEGIN
    FOR c IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'users'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%instructor%'
          AND pg_get_constraintdef(oid) NOT LIKE '%researcher%'
    LOOP
        EXECUTE format('ALTER TABLE users DROP CONSTRAINT %I', c.conname);
    END LOOP;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'users'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%researcher%'
    ) THEN
        ALTER TABLE users
            ADD CONSTRAINT users_role_check
            CHECK (role IN ('learner', 'researcher', 'instructor', 'admin'));
    END IF;
END $$;
