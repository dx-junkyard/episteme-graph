-- Migration 102: 作業台（Workbench）— 利用者が自分の部品と枠を立て、コーパスにぶつけて鍛える場
-- 正本: docs/features/workbench_design.md §4（データ）・§3（WB1〜WB8）
--
-- 変更概要（新しい表を 7 つ足すだけ。既存の表は変えない = WB8）:
--   1. workbench_frames            — 自分の枠（問い・範囲・revision）
--   2. workbench_frame_nodes       — 枠のノード（軸・領域・概念。当てはまり計算用の embedding）
--   3. workbench_frame_placements  — 論文の置き方（本人 / ベクトル。(frame_id, document_id) 一意）
--   4. workbench_frame_fits        — 当てはまりの記録（追記のみ）
--   5. workbench_parts             — 自分の部品
--   6. workbench_part_instances    — 部品の現れ方
--   7. workbench_challenges        — AI の指摘（反例役。書き込みは後続の AI 実装）
--
-- 所有者の列は owner_id TEXT（users への FK を張らない。検証シミュレーション層と同じ扱い）。
-- 論文は documents への FK（ON DELETE CASCADE。作業台の行は論文の物理削除にだけ従う）。
-- 行削除の API は作らない（WB7: 枠・ノード・部品は状態遷移で退く・記録は追記のみ）。
-- シードしない。
--
-- このファイルが正本。適用は backend/core/migrations.py のランナーが起動時に行う
-- （冪等・毎起動再実行）。

CREATE EXTENSION IF NOT EXISTS vector;

-- ----------------------------------------------------------------------------
-- 1. 枠
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_frames (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id            TEXT NOT NULL,
    title               TEXT NOT NULL DEFAULT '',
    question            TEXT NOT NULL DEFAULT '',
    scope_mode          TEXT NOT NULL DEFAULT 'all_visible'
                        CHECK (scope_mode IN ('all_visible', 'selected')),
    scope_document_ids  JSONB NOT NULL DEFAULT '[]'::jsonb,
    status              TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'archived')),
    revision            INTEGER NOT NULL DEFAULT 1,
    origin              TEXT NOT NULL DEFAULT 'self'
                        CHECK (origin IN ('self', 'ai_rival')),
    rival_of_frame_id   UUID REFERENCES workbench_frames(id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_workbench_frames_owner
    ON workbench_frames (owner_id, updated_at DESC);

-- ----------------------------------------------------------------------------
-- 2. 枠のノード
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_frame_nodes (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    frame_id               UUID NOT NULL REFERENCES workbench_frames(id) ON DELETE CASCADE,
    kind                   TEXT NOT NULL CHECK (kind IN ('axis', 'region', 'concept')),
    label                  TEXT NOT NULL DEFAULT '',
    description            TEXT NOT NULL DEFAULT '',
    parent_id              UUID REFERENCES workbench_frame_nodes(id) ON DELETE SET NULL,
    order_index            INTEGER NOT NULL DEFAULT 0,
    status                 TEXT NOT NULL DEFAULT 'active'
                           CHECK (status IN ('active', 'retired')),
    embedding              vector(3072),
    embedding_source_hash  TEXT,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_workbench_frame_nodes_frame
    ON workbench_frame_nodes (frame_id, order_index);

-- ----------------------------------------------------------------------------
-- 3. 論文の置き方（本人が置いた行 = source 'self' は自動の再計算で上書きしない）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_frame_placements (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    frame_id        UUID NOT NULL REFERENCES workbench_frames(id) ON DELETE CASCADE,
    document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    node_id         UUID REFERENCES workbench_frame_nodes(id) ON DELETE SET NULL,
    source          TEXT NOT NULL DEFAULT 'vector'
                    CHECK (source IN ('self', 'vector')),
    status          TEXT NOT NULL DEFAULT 'proposed'
                    CHECK (status IN ('proposed', 'confirmed', 'rejected')),
    nearness        TEXT CHECK (nearness IS NULL OR nearness IN ('near', 'mid')),
    note            TEXT NOT NULL DEFAULT '',
    frame_revision  INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (frame_id, document_id)
);

CREATE INDEX IF NOT EXISTS idx_workbench_frame_placements_document
    ON workbench_frame_placements (document_id);

-- ----------------------------------------------------------------------------
-- 4. 当てはまりの記録（追記のみ）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_frame_fits (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    frame_id        UUID NOT NULL REFERENCES workbench_frames(id) ON DELETE CASCADE,
    frame_revision  INTEGER NOT NULL DEFAULT 0,
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    placed_count    INTEGER NOT NULL DEFAULT 0,
    overflow_count  INTEGER NOT NULL DEFAULT 0,
    detail          JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_workbench_frame_fits_frame
    ON workbench_frame_fits (frame_id, computed_at DESC);

-- ----------------------------------------------------------------------------
-- 5. 自分の部品
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_parts (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id         TEXT NOT NULL,
    layer            TEXT NOT NULL
                     CHECK (layer IN ('term', 'equation', 'procedure', 'assumption', 'verification')),
    name             TEXT NOT NULL DEFAULT '',
    statement        TEXT NOT NULL DEFAULT '',
    interface        JSONB NOT NULL DEFAULT '{}'::jsonb,
    status           TEXT NOT NULL DEFAULT 'draft'
                     CHECK (status IN ('draft', 'active', 'retired')),
    shared_entry_id  UUID,
    shared_at        TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_workbench_parts_owner
    ON workbench_parts (owner_id, updated_at DESC);

-- ----------------------------------------------------------------------------
-- 6. 部品の現れ方
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_part_instances (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    part_id       UUID NOT NULL REFERENCES workbench_parts(id) ON DELETE CASCADE,
    document_id   UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    element_type  TEXT NOT NULL
                  CHECK (element_type IN ('equation', 'theory_claim', 'theory_component', 'theory_module', 'passage')),
    element_id    TEXT NOT NULL DEFAULT '',
    symbol_map    JSONB NOT NULL DEFAULT '{}'::jsonb,
    quote         TEXT NOT NULL DEFAULT '',
    note          TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_workbench_part_instances_part
    ON workbench_part_instances (part_id, created_at);
CREATE INDEX IF NOT EXISTS idx_workbench_part_instances_document
    ON workbench_part_instances (document_id);

-- ----------------------------------------------------------------------------
-- 7. AI の指摘（反例役）
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS workbench_challenges (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    frame_id        UUID NOT NULL REFERENCES workbench_frames(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL DEFAULT 'counterexample'
                    CHECK (kind IN ('counterexample')),
    document_id     UUID REFERENCES documents(id) ON DELETE SET NULL,
    statement       TEXT NOT NULL DEFAULT '',
    evidence_quote  TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'addressed', 'dismissed')),
    response_note   TEXT NOT NULL DEFAULT '',
    frame_revision  INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_workbench_challenges_frame
    ON workbench_challenges (frame_id, created_at DESC);
