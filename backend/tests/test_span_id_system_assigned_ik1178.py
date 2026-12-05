"""IK-1178: rhetorical_role の span_id をシステムが位置から振るようになった後も、
旧データ（LLM が振った ``span_001`` 形）と新データ（``span_{start}_{end}_{block_id}`` 形）の
主張参照が**どちらも**解決することを固定する。

旧行の ``legacy_ids`` / ``ClaimRefResolver`` / ``id_canonicalization`` の旧経路は消さない
（保存済みの行・教材・グラフは ``span_001`` / ``claim_span_001`` で主張を指している）。
新しい ID は文書内で一意なので、同じ論文に旧行と新行が混ざっても取り違えない。DB も LLM も使わない。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
_SRC = _BACKEND.parent / "src"
for p in (str(_BACKEND), str(_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.document_pipeline.persistence import _claim_legacy_keys  # noqa: E402
from core.knowledge_objects.claim_refs import ClaimRefResolver  # noqa: E402
from episteme_graph.agents.id_canonicalization import (  # noqa: E402
    canonical_claim_id_for_span,
)
from episteme_graph.agents.rhetorical_role.repair import system_span_id  # noqa: E402

_DOC = "aaaaaaaa-0000-0000-0000-000000000178"
_OLD_UUID = "dddddddd-0000-0000-0000-000000000001"
_NEW_UUID = "dddddddd-0000-0000-0000-000000000002"
_OTHER_OLD_UUID = "dddddddd-0000-0000-0000-000000000003"

OLD_SPAN = "span_001"
NEW_SPAN = system_span_id("tex_b8", 0, 37)  # span_00000_00037_tex_b8


class _Result:
    def __init__(self, rows):
        self._rows = list(rows or [])

    def fetchall(self):
        return list(self._rows)


class _Session:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "FROM theory_claims_live" in sql and "agent_claim_id" in sql:
            return _Result(self.rows)
        return _Result([])

    def rollback(self):
        pass


def _row(uuid, agent_id, span_id, block_id, text):
    legacy = sorted(_claim_legacy_keys({"span_id": span_id, "block_id": block_id}))
    return (uuid, agent_id, text, {"span_id": span_id, "block_id": block_id, "legacy_ids": legacy})


def _resolver():
    rows = [
        # 旧行: LLM が block ごとに振った span_001（tex_b7 と tex_b9 の両方にある）。
        _row(_OLD_UUID, "claim_span_001", OLD_SPAN, "tex_b7", "旧い主張"),
        _row(_OTHER_OLD_UUID, "claim_span_001_2", OLD_SPAN, "tex_b9", "別 block の旧い主張"),
        # 新行: システムが位置から振った span_id。
        _row(_NEW_UUID, f"claim_{NEW_SPAN}", NEW_SPAN, "tex_b8", "新しい主張"),
    ]
    return ClaimRefResolver(_Session(rows), _DOC, artifact_claim_texts={})


def test_new_span_id_legacy_keys_are_plain_and_block_qualified():
    keys = _claim_legacy_keys({"span_id": NEW_SPAN, "block_id": "tex_b8"})
    # safe() で形が変わらないので claim_{span_id} がそのまま agent claim_id になる。
    assert keys == {NEW_SPAN, f"claim_{NEW_SPAN}", f"tex_b8:{NEW_SPAN}"}


def test_old_and_new_style_refs_both_resolve():
    r = _resolver()
    # 新形: どの綴りでも新行に着地する。
    for ref in (f"claim_{NEW_SPAN}", NEW_SPAN, f"tex_b8:{NEW_SPAN}", f"claim:tex_b8:{NEW_SPAN}"):
        assert r.uuid_for(ref) == _NEW_UUID, ref
    # 旧形: block 付きの綴りは従来どおりその block の旧行に着地する。
    assert r.uuid_for("tex_b7:span_001") == _OLD_UUID
    assert r.uuid_for("claim:tex_b9:span_001") == _OTHER_OLD_UUID
    assert r.uuid_for("claim_span_001") == _OLD_UUID  # agent_claim_id の完全一致
    assert r.label_for(f"claim_{NEW_SPAN}") == "新しい主張"


def test_new_style_id_never_hits_an_old_row():
    r = _resolver()
    # 新形は block_id と位置を含むので、旧行の素の ``span_001`` と取り違えない。
    assert r.uuid_for(NEW_SPAN) not in {_OLD_UUID, _OTHER_OLD_UUID}
    assert r.uuid_for(system_span_id("tex_b7", 0, 37)) == ""


def _claim(claim_id, span_id, section_id, text):
    return types.SimpleNamespace(
        claim_id=claim_id, source_span_ids=[span_id], section_id=section_id, text=text,
        normalized_text=text, parent_claim_id=None, subclaim_ids=[], atomicity="atomic",
    )


def test_canonical_claim_id_for_old_and_new_spans():
    claims = types.SimpleNamespace(claims=[
        _claim("claim_span_001", OLD_SPAN, "sec_1", "old text"),
        _claim(f"claim_{NEW_SPAN}", NEW_SPAN, "sec_1", "new text"),
    ])
    old_span = types.SimpleNamespace(span_id=OLD_SPAN, block_id="tex_b7", section_id="sec_1", text="old text")
    new_span = types.SimpleNamespace(span_id=NEW_SPAN, block_id="tex_b8", section_id="sec_1", text="new text")
    assert canonical_claim_id_for_span(old_span, claims) == "claim_span_001"
    assert canonical_claim_id_for_span(new_span, claims) == f"claim_{NEW_SPAN}"
