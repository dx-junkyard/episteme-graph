"""作業台の store（``core/workbench/store.py``）のテスト（実 DB 不使用・記録セッション）。

持ち主・読める論文の絞り込みが **SQL の中**にあること（原理
``enforce-condition-in-query-with-required-argument``）と、UUID でない id・空の読める集合では
SQL を出さずに ``None`` / 空になることを確かめる。
"""

from __future__ import annotations

import inspect
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.workbench import share as wb_share  # noqa: E402
from core.workbench import store  # noqa: E402

OWNER = "user-a"
FRAME = str(uuid.UUID(int=1))
NODE = str(uuid.UUID(int=2))
DOC = str(uuid.UUID(int=3))
OTHER_DOC = str(uuid.UUID(int=4))
PART = str(uuid.UUID(int=5))


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class RecordingSession:
    def __init__(self, responses=None):
        self.calls: list[tuple[str, dict]] = []
        self.responses = list(responses or [])

    def execute(self, sql, params=None):
        self.calls.append((str(sql), dict(params or {})))
        rows = self.responses.pop(0) if self.responses else []
        return _Result(rows)


def _frame_row(**over):
    row = {
        "id": FRAME, "owner_id": OWNER, "title": "t", "question": "", "scope_mode": "all_visible",
        "scope_document_ids": [], "status": "active", "revision": 3, "origin": "self",
        "rival_of_frame_id": None, "created_at": None, "updated_at": None,
    }
    row.update(over)
    return row


class TestOwnerIsRequiredEverywhere:
    def test_every_public_function_takes_owner_id_as_required_keyword(self):
        exempt = {"allowed_set", "normalize_interface", "WorkbenchStateError"}
        for name in store.__all__:
            if name in exempt:
                continue
            params = inspect.signature(getattr(store, name)).parameters
            assert "owner_id" in params, name
            p = params["owner_id"]
            assert p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty, name

    def test_document_touching_functions_require_allowed_ids(self):
        for name in ("list_placements", "set_self_placement", "upsert_vector_placements",
                     "add_instance", "list_instances", "create_challenge"):
            p = inspect.signature(getattr(store, name)).parameters["allowed_document_ids"]
            assert p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty, name

    def test_empty_owner_is_rejected(self):
        with pytest.raises(store.WorkbenchStateError):
            store.list_frames(RecordingSession(), owner_id="")


class TestSqlFiltersByOwner:
    def test_get_frame_filters_owner_in_sql(self):
        s = RecordingSession([[_frame_row()]])
        assert store.get_frame(s, owner_id=OWNER, frame_id=FRAME)["id"] == FRAME
        sql, params = s.calls[0]
        assert "f.owner_id = :owner_id" in sql and params["owner_id"] == OWNER

    def test_get_frame_of_other_owner_is_none(self):
        s = RecordingSession([[]])
        assert store.get_frame(s, owner_id="someone", frame_id=FRAME) is None

    def test_non_uuid_id_is_none_without_sql(self):
        s = RecordingSession()
        assert store.get_frame(s, owner_id=OWNER, frame_id="not-a-uuid") is None
        assert store.get_part(s, owner_id=OWNER, part_id="../x") is None
        assert s.calls == []

    @pytest.mark.parametrize("fn,kwargs", [
        (store.list_nodes, {"frame_id": FRAME}),
        (store.list_fits, {"frame_id": FRAME}),
        (store.list_challenges, {"frame_id": FRAME}),
        (store.load_node_embeddings, {"frame_id": FRAME}),
    ])
    def test_child_tables_join_the_frame_owner(self, fn, kwargs):
        s = RecordingSession([[]])
        fn(s, owner_id=OWNER, **kwargs)
        sql, params = s.calls[0]
        assert "JOIN workbench_frames f" in sql and "f.owner_id = :owner_id" in sql
        assert params["owner_id"] == OWNER


class TestReadableDocuments:
    def test_empty_allowed_set_returns_nothing_without_sql(self):
        s = RecordingSession()
        assert store.list_placements(s, owner_id=OWNER, frame_id=FRAME, allowed_document_ids=[]) == []
        assert store.list_instances(s, owner_id=OWNER, part_id=PART, allowed_document_ids=[]) == []
        assert store.upsert_vector_placements(
            s, owner_id=OWNER, frame_id=FRAME, rows=[{"document_id": DOC}], allowed_document_ids=[], frame_revision=1
        ) == 0
        assert s.calls == []

    def test_list_placements_filters_documents_in_sql(self):
        s = RecordingSession([[]])
        store.list_placements(s, owner_id=OWNER, frame_id=FRAME, allowed_document_ids=[DOC])
        sql, params = s.calls[0]
        assert "= ANY(CAST(:allowed AS text[]))" in sql and params["allowed"] == [DOC]

    def test_self_placement_on_unreadable_document_is_none(self):
        s = RecordingSession([[_frame_row()]])
        assert store.set_self_placement(
            s, owner_id=OWNER, frame_id=FRAME, document_id=OTHER_DOC, action="overflow", allowed_document_ids=[DOC]
        ) is None
        assert not any("INSERT" in sql for sql, _ in s.calls)

    def test_add_instance_on_unreadable_document_is_none(self):
        s = RecordingSession()
        assert store.add_instance(
            s, owner_id=OWNER, part_id=PART, document_id=OTHER_DOC, element_type="passage", allowed_document_ids=[DOC]
        ) is None
        assert s.calls == []


class TestVectorUpsertKeepsSelfRows:
    def test_conflict_update_is_guarded_by_source(self):
        s = RecordingSession([[("x",)]])
        written = store.upsert_vector_placements(
            s, owner_id=OWNER, frame_id=FRAME, rows=[{"document_id": DOC, "node_id": NODE, "nearness": "near"},
                                                     {"document_id": OTHER_DOC, "node_id": NODE, "nearness": "near"}],
            allowed_document_ids=[DOC], frame_revision=4,
        )
        assert written == 1  # 読めない論文は SQL を出さない
        sql, params = s.calls[0]
        assert "WHERE p.source <> 'self'" in sql
        assert "f.owner_id = :owner_id" in sql
        assert params["frame_revision"] == 4

    def test_overflow_rows_drop_the_node(self):
        s = RecordingSession([[("x",)]])
        store.upsert_vector_placements(
            s, owner_id=OWNER, frame_id=FRAME, rows=[{"document_id": DOC, "node_id": NODE, "nearness": None}],
            allowed_document_ids=[DOC], frame_revision=1,
        )
        assert s.calls[0][1]["node_id"] is None


class TestRevision:
    def test_create_node_bumps_revision(self):
        node_row = {"id": NODE, "frame_id": FRAME, "kind": "region", "label": "L", "description": "",
                    "parent_id": None, "order_index": 0, "status": "active", "has_embedding": False,
                    "embedding_source_hash": None, "created_at": None, "updated_at": None}
        s = RecordingSession([[_frame_row()], [(0,)], [node_row], [(4,)]])
        out = store.create_node(s, owner_id=OWNER, frame_id=FRAME, kind="region", label="L")
        assert out["id"] == NODE
        assert any("revision = revision + 1" in sql for sql, _ in s.calls)

    def test_update_frame_bumps_revision_only_on_scope_change(self):
        s = RecordingSession([[_frame_row()], [_frame_row(title="new")]])
        store.update_frame(s, owner_id=OWNER, frame_id=FRAME, title="new")
        assert s.calls[-1][1]["scope_changed"] is False
        s2 = RecordingSession([[_frame_row()], [_frame_row(scope_mode="selected")]])
        store.update_frame(s2, owner_id=OWNER, frame_id=FRAME, scope_mode="selected", scope_document_ids=[DOC])
        assert s2.calls[-1][1]["scope_changed"] is True

    def test_vocabulary_is_checked(self):
        with pytest.raises(store.WorkbenchStateError):
            store.create_frame(RecordingSession(), owner_id=OWNER, title="t", scope_mode="everything")
        with pytest.raises(store.WorkbenchStateError):
            store.create_part(RecordingSession(), owner_id=OWNER, layer="theorem", name="x")


class TestChallenges:
    def test_response_requires_a_note(self):
        with pytest.raises(store.WorkbenchStateError):
            store.respond_challenge(RecordingSession(), owner_id=OWNER, challenge_id=FRAME,
                                    status="dismissed", response_note="  ")

    def test_cannot_reopen(self):
        with pytest.raises(store.WorkbenchStateError):
            store.respond_challenge(RecordingSession(), owner_id=OWNER, challenge_id=FRAME,
                                    status="open", response_note="x")


class TestShare:
    def _part(self, **over):
        row = {"id": PART, "owner_id": OWNER, "layer": "procedure", "name": "繰り込み", "statement": "s",
               "interface": {"inputs": ["a"]}, "status": "active", "shared_entry_id": None, "shared_at": None,
               "created_at": None, "updated_at": None}
        row.update(over)
        return row

    def test_creates_candidate_entry_with_manual_curation(self, monkeypatch):
        part = self._part()
        monkeypatch.setattr(wb_share.store, "get_part", lambda s, **k: part if k["owner_id"] == OWNER else None)
        monkeypatch.setattr(wb_share.store, "list_instances", lambda s, **k: [{"document_id": DOC}])
        monkeypatch.setattr(wb_share.store, "mark_part_shared",
                            lambda s, **k: dict(part, shared_entry_id=k["entry_id"]))
        created, audits = [], []

        def _create(**kwargs):
            created.append(kwargs)
            return {"id": str(uuid.UUID(int=77)), **kwargs}

        out = wb_share.share_part(object(), owner_id=OWNER, part_id=PART, allowed_document_ids=[DOC],
                                  record_audit=lambda **k: audits.append(k), create_entry=_create,
                                  get_entry_by_candidate_key=lambda key: None)
        kw = created[0]
        assert kw["review_status"] == "candidate"
        assert kw["mapping_justification"] == "manual_curation"
        assert kw["entry_type"] == "method"
        assert kw["created_by"] == OWNER
        assert kw["candidate_key"] == f"cand|wb|{PART}"
        assert kw["source_document_ids"] == [DOC]
        assert out["created"] is True
        assert audits and audits[0]["entity_type"] == "workbench"

    def test_other_owner_gets_none(self, monkeypatch):
        monkeypatch.setattr(wb_share.store, "get_part", lambda s, **k: None)
        assert wb_share.share_part(object(), owner_id="x", part_id=PART, allowed_document_ids=[],
                                   record_audit=lambda **k: None, create_entry=lambda **k: {},
                                   get_entry_by_candidate_key=lambda key: None) is None

    def test_dismissed_candidate_is_not_reproposed(self, monkeypatch):
        monkeypatch.setattr(wb_share.store, "get_part", lambda s, **k: self._part())
        with pytest.raises(wb_share.WorkbenchShareError):
            wb_share.share_part(object(), owner_id=OWNER, part_id=PART, allowed_document_ids=[],
                                record_audit=lambda **k: None, create_entry=lambda **k: {},
                                get_entry_by_candidate_key=lambda key: {"id": "e", "review_status": "dismissed"})

    def test_layer_mapping_targets_existing_entry_types(self):
        from core.schema import LIBRARY_ENTRY_TYPES
        from core.workbench import schema

        assert set(schema.PART_LAYER_TO_ENTRY_TYPE) == set(schema.PART_LAYERS)
        assert set(schema.PART_LAYER_TO_ENTRY_TYPE.values()) <= set(LIBRARY_ENTRY_TYPES)
