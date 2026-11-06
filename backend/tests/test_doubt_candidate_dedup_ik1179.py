"""IK-1179: 台帳の LLM 候補列（scope_candidates / falsification_candidates）の再抽出で、
同じ内容の候補を ``||`` で重ねて追記しない。

内容（提案の欄を正規化した文）の hash で、既存（却下済みを含む）と同じ追記の中の重複を除く。
candidate_id は uuid4 のまま（システム採番）。DB も LLM も使わない。
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from core.doubt.candidate_dedup import (  # noqa: E402
    FALSIFICATION_CANDIDATE_CONTENT_FIELDS,
    SCOPE_CANDIDATE_CONTENT_FIELDS,
    candidate_content_key,
    new_candidates_only,
)
from core.doubt.falsification_conditions import worker as fc_worker  # noqa: E402
from core.doubt.schema import ScopeCandidate  # noqa: E402
from core.doubt.scope_candidates import worker as scope_worker  # noqa: E402

_DOC = "aaaaaaaa-0000-0000-0000-000000001179"


class _Result:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _Session:
    def __init__(self, existing):
        self.existing = existing
        self.calls: list[tuple[str, dict]] = []
        self.committed = 0

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self.calls.append((sql, dict(params or {})))
        if sql.strip().startswith("SELECT"):
            return _Result([(self.existing,)])
        return _Result([])

    def commit(self):
        self.committed += 1


def _scope(condition, *, status="candidate", quote="q"):
    data = ScopeCandidate(condition=condition, evidence_quote=quote, reason="r", confidence=0.6).model_dump()
    data["status"] = status
    return data


def _updates(session):
    return [c for c in session.calls if "UPDATE epistemic_ledger" in c[0]]


def test_content_key_ignores_ids_wording_noise_and_reason():
    a = {"candidate_id": str(uuid.uuid4()), "condition": "低エネルギー極限で", "reason": "x", "confidence": 0.9}
    b = {"candidate_id": str(uuid.uuid4()), "condition": "  低エネルギー極限で。 ", "reason": "y", "confidence": 0.1}
    assert candidate_content_key(a, SCOPE_CANDIDATE_CONTENT_FIELDS) == candidate_content_key(b, SCOPE_CANDIDATE_CONTENT_FIELDS)
    c = {"condition": "高エネルギー極限で"}
    assert candidate_content_key(a, SCOPE_CANDIDATE_CONTENT_FIELDS) != candidate_content_key(c, SCOPE_CANDIDATE_CONTENT_FIELDS)
    # 同じ文でも欄が違えば別の提案。
    assert candidate_content_key({"domain": "低エネルギー極限で"}, SCOPE_CANDIDATE_CONTENT_FIELDS) != \
        candidate_content_key(a, SCOPE_CANDIDATE_CONTENT_FIELDS)


def test_new_candidates_only_skips_existing_including_dismissed_and_batch_duplicates():
    existing = [_scope("A", status="dismissed"), _scope("B")]
    new = [_scope("a"), _scope("C"), _scope("C "), _scope("")]
    kept, skipped = new_candidates_only(json.dumps(existing), new, SCOPE_CANDIDATE_CONTENT_FIELDS)
    assert [k["condition"] for k in kept] == ["C", ""]  # 全欄空は比べず残す
    assert skipped == 2


def test_scope_worker_appends_only_new_content_and_keeps_system_ids():
    first = [_scope("低エネルギー極限で"), _scope("一次摂動の精度で")]
    session = _Session(existing=first)
    rerun = [_scope("低エネルギー極限で"), _scope("水素原子系で")]
    appended, skipped = scope_worker._append_candidates(
        session, "claim", "c1", rerun, document_id=_DOC
    )
    assert (appended, skipped) == (1, 1)
    [update] = _updates(session)
    written = json.loads(update[1]["new"])
    assert [w["condition"] for w in written] == ["水素原子系で"]
    # candidate_id はシステムが振った uuid4 のまま。
    assert uuid.UUID(written[0]["candidate_id"]).version == 4
    assert "scope_candidates = scope_candidates ||" in update[0]


def test_scope_worker_writes_nothing_when_everything_is_a_duplicate():
    session = _Session(existing=[_scope("A")])
    assert scope_worker._append_candidates(session, "claim", "c1", [_scope("A")], document_id=_DOC) == (0, 1)
    assert _updates(session) == []


def test_falsification_worker_dedups_by_statement_and_kind():
    existing = [{"candidate_id": "x", "statement": "質量が 1% ずれたら覆る", "kind": "observation_value", "status": "dismissed"}]
    session = _Session(existing=existing)
    new = [
        {"candidate_id": str(uuid.uuid4()), "statement": "質量が 1% ずれたら覆る。", "kind": "observation_value"},
        {"candidate_id": str(uuid.uuid4()), "statement": "質量が 1% ずれたら覆る", "kind": "auxiliary_hypothesis"},
    ]
    appended, skipped = fc_worker._append_candidates(session, "claim", "c1", new, document_id=_DOC)
    assert (appended, skipped) == (1, 1)
    written = json.loads(_updates(session)[0][1]["new"])
    assert [w["kind"] for w in written] == ["auxiliary_hypothesis"]
    assert FALSIFICATION_CANDIDATE_CONTENT_FIELDS == ("statement", "kind")
