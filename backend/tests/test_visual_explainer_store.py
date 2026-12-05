"""論文の図解（PV層）— 保存（``core/visual_explainer/store.py``）と投影（``projection.py``）。

正本: ``docs/features/paper_visual_explainer_design.md`` §8（保存）・§9.3（配信）・§10.1。
実 DB に触らない。``element_explanations`` の SQL 面（role 列込み）を模倣するインメモリの
フェイクセッションをここに置き、API / 開幕のテストからも import して使う。
"""

from __future__ import annotations

import copy
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import element_explanations as ee  # noqa: E402
from core.label_vocab import (  # noqa: E402
    PLATE_FINDING_KIND_LABELS,
    VISUAL_PLATE_APPROVED_LABEL,
    VISUAL_PLATE_UNREVIEWED_NOTICE,
    VISUAL_PLATE_CANDIDATE_LABEL,
)
from core.visual_explainer import projection, schema, store  # noqa: E402
from tests.guardrail_helpers import assert_source_does_not_import, assert_source_forbids  # noqa: E402

FIXTURE = BACKEND / "tests" / "fixtures" / "visual_explainer" / "arxiv_2407_01221_plates.json"
DOC = "22222222-2222-2222-2222-222222222222"
OTHER_DOC = "33333333-3333-3333-3333-333333333333"
FP = "f" * 64


# ---------------------------------------------------------------------------
# フェイクセッション（role 列込み）
# ---------------------------------------------------------------------------


class _Result:
    def __init__(self, rows=None):
        self._rows = rows or []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakePlateSession:
    """``core.element_explanations`` と ``store`` が発行する SQL だけを模倣する。"""

    _BASE = datetime(2026, 11, 13, tzinfo=timezone.utc)

    def __init__(self):
        self.rows: list[dict] = []
        self.statements: list[str] = []
        self._tick = 0
        self.committed = 0
        self.rolled_back = 0
        self.closed = 0

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed += 1

    def _now(self):
        self._tick += 1
        return self._BASE + timedelta(seconds=self._tick)

    @staticmethod
    def _tuple(row):
        return (
            row["id"], row["document_id"], row["element_type"], row["element_id"], row["kind"],
            row["body"], row["evidence"], row["status"], row["created_by"], row["reviewed_by"],
            row["reviewed_at"], row["created_at"], row["role"],
        )

    def add(self, **row):
        base = {
            "id": str(uuid.uuid4()),
            "document_id": DOC,
            "element_type": "document",
            "element_id": DOC,
            "kind": "contextual",
            "body": "body",
            "evidence": {},
            "status": "candidate",
            "created_by": "pipeline",
            "reviewed_by": None,
            "reviewed_at": None,
            "created_at": self._now(),
            "role": None,
        }
        base.update(row)
        self.rows.append(base)
        return base

    def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        params = dict(params or {})
        self.statements.append(sql)
        if sql.startswith("INSERT INTO element_explanations"):
            evidence = params.get("evidence")
            evidence = json.loads(evidence) if isinstance(evidence, str) else (evidence or {})
            reviewed_at = params.get("reviewed_at")
            row = self.add(
                document_id=params["document_id"],
                element_type=params["element_type"],
                element_id=params["element_id"],
                kind=params["kind"],
                body=params["body"],
                evidence=evidence,
                status=params["status"],
                created_by=params["created_by"],
                reviewed_by=params.get("reviewed_by"),
                reviewed_at=datetime.fromisoformat(reviewed_at) if reviewed_at else None,
                role=params.get("role"),
            )
            return _Result([self._tuple(row)])
        if sql.startswith("UPDATE element_explanations SET status = :superseded WHERE document_id"):
            for row in self.rows:
                if (
                    row["document_id"] == params["document_id"]
                    and row["element_type"] == params["element_type"]
                    and row["element_id"] == params["element_id"]
                    and row["kind"] == params["kind"]
                    and row["role"] == params["role"]
                    and row["status"] == params["candidate"]
                ):
                    row["status"] = params["superseded"]
            return _Result([])
        if sql.startswith("UPDATE element_explanations SET status = :superseded WHERE id"):
            for row in self.rows:
                if row["id"] == params["id"] and row["status"] == params["current_status"]:
                    row["status"] = params["superseded"]
                    return _Result([(row["id"],)])
            return _Result([])
        if sql.startswith("UPDATE element_explanations SET status = :new_status WHERE id = CAST"):
            for row in self.rows:
                if row["id"] == params["id"] and row["status"] == params["candidate"]:
                    row["status"] = params["new_status"]
                    row["reviewed_by"] = params["user_id"]
                    row["reviewed_at"] = self._now()
                    return _Result([self._tuple(row)])
            return _Result([])
        if sql.startswith("SELECT") and sql.endswith("WHERE id = CAST(:id AS uuid)"):
            return _Result([self._tuple(r) for r in self.rows if r["id"] == params["id"]][:1])
        if sql.startswith("SELECT") and "ORDER BY created_at DESC" in sql:
            rows = [r for r in self.rows if r["document_id"] == params["document_id"]]
            for key in ("element_type", "status", "kind", "role"):
                if key in params:
                    rows = [r for r in rows if r[key] == params[key]]
            rows.sort(key=lambda r: r["created_at"], reverse=True)
            return _Result([self._tuple(r) for r in rows])
        raise AssertionError(f"unhandled SQL: {sql!r}")

    def by_status(self, status, *, role=ee.ROLE_VISUAL_PLATE):
        return [r for r in self.rows if r["status"] == status and r["role"] == role]


def fixture_plates() -> list[dict]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return copy.deepcopy(data["plates"])


def save_fixture(session, **overrides):
    kwargs = {
        "created_by": "teacher-1",
        "source_fingerprint": FP,
        "language": "ja",
        "review_findings": [],
        "verification_ran": True,
    }
    kwargs.update(overrides)
    return store.save_candidates(session, DOC, fixture_plates(), **kwargs)


# ---------------------------------------------------------------------------
# 保存 → 読み出しの往復
# ---------------------------------------------------------------------------


class TestRoundTrip:
    def test_six_fixture_plates_round_trip(self):
        session = FakePlateSession()
        ids = save_fixture(session)
        assert len(ids) == 6

        rows = store.list_plates(session, DOC)
        assert [r["id"] for r in rows] == ids
        source = fixture_plates()
        for row, plate in zip(rows, source):
            ev = row["evidence"]
            assert row["role"] == "visual_plate"
            assert row["element_type"] == "document" and row["element_id"] == DOC
            assert row["kind"] == "contextual" and row["status"] == "candidate"
            assert ev["plate_type"] == plate["plate_type"]
            assert ev["order"] == plate["order"]
            assert ev["title"] == plate["title"]
            assert ev["spec"] == plate["spec"]
            assert ev["narration"] == plate["narration"]
            assert ev["notes"] == plate["notes"]
            assert ev["source_fingerprint"] == FP
            assert ev["language"] == "ja"
            assert ev["flags"]["verification_ran"] is True
            assert set(schema.EVIDENCE_KEYS) <= set(ev)

    def test_empty_caption_stores_title_and_projects_empty(self):
        session = FakePlateSession()
        save_fixture(session)
        rows = store.list_plates(session, DOC)
        glance = rows[0]
        assert glance["evidence"]["plate_type"] == "glance"
        assert glance["body"] == glance["evidence"]["title"]
        assert glance["evidence"]["flags"][store.FLAG_CAPTION_IS_TITLE] is True
        chain = rows[1]
        assert chain["evidence"]["flags"][store.FLAG_CAPTION_IS_TITLE] is False

        session_rows = [dict(r, status="approved") for r in rows]
        learner = projection.project_plates_for_learner(session_rows, audio_flags={})
        by_type = {p["plate_type"]: p for p in learner}
        assert by_type["glance"]["caption"] == ""
        assert by_type["premises"]["caption"] == ""
        assert by_type["chain"]["caption"] == fixture_plates()[1]["caption"]

    def test_list_excludes_superseded_and_orders_by_order(self):
        session = FakePlateSession()
        session.add(role="visual_plate", status="approved", evidence={"order": 2, "title": "b"})
        session.add(role="visual_plate", status="superseded", evidence={"order": 0, "title": "x"})
        session.add(role="visual_plate", status="candidate", evidence={"order": 1, "title": "a"})
        session.add(role="discussion_seed", status="approved", evidence={})
        rows = store.list_plates(session, DOC)
        assert [r["evidence"]["title"] for r in rows] == ["a", "b"]
        approved = store.approved_plates_for_document(session, DOC)
        assert [r["evidence"]["title"] for r in approved] == ["b"]

    def test_get_plate_rejects_other_roles(self):
        session = FakePlateSession()
        seed = session.add(role="discussion_seed")
        plate = session.add(role="visual_plate")
        assert store.get_plate(session, seed["id"]) is None
        assert store.get_plate(session, plate["id"])["id"] == plate["id"]


# ---------------------------------------------------------------------------
# 作り直し（PV6）
# ---------------------------------------------------------------------------


class TestRegeneration:
    def test_rebuild_supersedes_only_candidates(self):
        session = FakePlateSession()
        approved = session.add(role="visual_plate", status="approved",
                               evidence={"plate_type": "chain", "title": "承認済みの図", "order": 1})
        dismissed = session.add(role="visual_plate", status="dismissed",
                                evidence={"plate_type": "lanes", "title": "見送った図", "order": 2})
        old_candidate = session.add(role="visual_plate", status="candidate",
                                    evidence={"plate_type": "range", "title": "古い候補", "order": 3})
        seed_candidate = session.add(role="discussion_seed", status="candidate", body="問い？")
        seed_approved = session.add(role="discussion_seed", status="approved", body="問い2？")

        save_fixture(session)

        assert approved["status"] == "approved"
        assert dismissed["status"] == "dismissed"
        assert old_candidate["status"] == "superseded"
        assert seed_candidate["status"] == "candidate"
        assert seed_approved["status"] == "approved"
        assert len(session.by_status("candidate")) == 6

    def test_dismissed_same_type_and_title_is_not_revived(self):
        session = FakePlateSession()
        plates = fixture_plates()
        chain = plates[1]
        spaced_title = " ".join(chain["title"])  # 空白の違いは同じ題として扱う
        session.add(role="visual_plate", status="dismissed",
                    evidence={"plate_type": "chain", "title": spaced_title, "order": 1})
        # 型が違えば同じ題でも外さない
        session.add(role="visual_plate", status="dismissed",
                    evidence={"plate_type": "glance", "title": plates[2]["title"], "order": 9})

        ids = save_fixture(session)
        assert len(ids) == 5
        titles = [r["evidence"]["title"] for r in session.by_status("candidate")]
        assert chain["title"] not in titles
        assert plates[2]["title"] in titles

    def test_zero_plates_issue_no_sql(self):
        session = FakePlateSession()
        session.add(role="visual_plate", status="candidate", evidence={"order": 0, "title": "t"})
        session.statements.clear()
        assert store.save_candidates(
            session, DOC, [], created_by="t", source_fingerprint=FP, language="ja",
            review_findings=[], verification_ran=False,
        ) == []
        assert session.statements == []
        assert session.by_status("candidate")

    def test_all_dismissed_writes_nothing(self):
        session = FakePlateSession()
        existing = session.add(role="visual_plate", status="candidate",
                               evidence={"order": 0, "title": "t"})
        for plate in fixture_plates():
            session.add(role="visual_plate", status="dismissed",
                        evidence={"plate_type": plate["plate_type"], "title": plate["title"]})
        assert save_fixture(session) == []
        assert existing["status"] == "candidate"
        assert not any(s.startswith(("INSERT", "UPDATE")) for s in session.statements)

    def test_invalid_spec_raises_and_writes_nothing(self):
        session = FakePlateSession()
        plates = fixture_plates()
        plates[1]["spec"] = {"nodes": []}
        with pytest.raises(ValueError):
            store.save_candidates(
                session, DOC, plates, created_by="t", source_fingerprint=FP, language="ja",
                review_findings=[], verification_ran=True,
            )
        assert session.rows == []

    def test_findings_are_distributed_by_plate_order(self):
        session = FakePlateSession()
        findings = [
            {"kind": "overstatement", "plate_order": 2, "quoted_text": "q2", "source_quote": "s2"},
            {"kind": "error", "plate_order": None, "quoted_text": "全体", "source_quote": "s"},
            {"kind": "omission", "plate_order": 99, "quoted_text": "無い図"},
            {"kind": "bogus", "plate_order": 1},
        ]
        save_fixture(session, review_findings=findings)
        by_order = {r["evidence"]["order"]: r["evidence"]["review_findings"]
                    for r in session.by_status("candidate")}
        assert [f["quoted_text"] for f in by_order[2]] == ["q2"]
        assert [f["quoted_text"] for f in by_order[0]] == ["全体"]
        for order in (1, 3, 4, 5):
            assert by_order[order] == []

    def test_flags_from_builder_are_kept(self):
        session = FakePlateSession()
        plates = fixture_plates()
        plates[2]["flags"] = {"counts_need_check": True, "reconstructed": True}
        store.save_candidates(
            session, DOC, plates, created_by="t", source_fingerprint=FP, language="en",
            review_findings=[], verification_ran=False,
        )
        rows = store.list_plates(session, DOC)
        flags = rows[2]["evidence"]["flags"]
        assert flags["counts_need_check"] is True and flags["reconstructed"] is True
        assert flags["verification_ran"] is False
        assert rows[0]["evidence"]["flags"]["counts_need_check"] is False
        assert rows[0]["evidence"]["language"] == "en"


# ---------------------------------------------------------------------------
# 編集（新しい行 + 旧行 superseded）
# ---------------------------------------------------------------------------


class TestUpdatePlateText:
    def test_returns_new_id_and_supersedes_old(self):
        session = FakePlateSession()
        ids = save_fixture(session)
        old = ids[1]
        new = store.update_plate_text(session, old, narration="新しい原稿です。", user_id="t2")
        assert new["id"] != old
        assert store.get_plate(session, old)["status"] == "superseded"
        assert new["status"] == "candidate"
        assert new["evidence"]["narration"] == "新しい原稿です。"
        assert new["evidence"]["spec"] == fixture_plates()[1]["spec"]
        assert new["body"] == fixture_plates()[1]["caption"]
        assert new["role"] == "visual_plate"
        assert new["created_by"] == "t2"

    def test_body_edit_and_clearing_caption(self):
        session = FakePlateSession()
        ids = save_fixture(session)
        edited = store.update_plate_text(session, ids[1], body="直した説明文", user_id="t")
        assert edited["body"] == "直した説明文"
        assert edited["evidence"]["flags"][store.FLAG_CAPTION_IS_TITLE] is False
        cleared = store.update_plate_text(session, edited["id"], body="", user_id="t")
        assert cleared["body"] == cleared["evidence"]["title"]
        plate = projection.project_plates_for_learner([dict(cleared, status="approved")], audio_flags={})[0]
        assert plate["caption"] == ""

    def test_glance_body_edit_shows_caption(self):
        session = FakePlateSession()
        ids = save_fixture(session)
        edited = store.update_plate_text(session, ids[0], body="一枚の説明", user_id="t")
        plate = projection.project_plates_for_learner([dict(edited, status="approved")], audio_flags={})[0]
        assert plate["caption"] == "一枚の説明"

    def test_approved_stays_approved(self):
        session = FakePlateSession()
        row = session.add(role="visual_plate", status="approved", reviewed_by="t1",
                          evidence={"order": 0, "title": "t", "narration": "a"})
        new = store.update_plate_text(session, row["id"], narration="b", user_id="t2")
        assert new["status"] == "approved" and new["reviewed_by"] == "t1"

    def test_rejects_other_roles_and_bad_input(self):
        session = FakePlateSession()
        seed = session.add(role="discussion_seed")
        with pytest.raises(ValueError):
            store.update_plate_text(session, seed["id"], body="x", user_id="t")
        plate = session.add(role="visual_plate", evidence={"title": "t"})
        with pytest.raises(ValueError):
            store.update_plate_text(session, plate["id"], user_id="t")
        with pytest.raises(ValueError):
            store.update_plate_text(session, plate["id"], narration="あ" * (schema.NARRATION_MAX_CHARS + 1), user_id="t")
        with pytest.raises(ValueError):
            store.update_plate_text(session, plate["id"], body="x")
        assert store.update_plate_text(session, str(uuid.uuid4()), body="x", user_id="t") is None

    def test_dismissed_cannot_be_edited(self):
        session = FakePlateSession()
        plate = session.add(role="visual_plate", status="dismissed", evidence={"title": "t"})
        with pytest.raises(ee.ElementExplanationError):
            store.update_plate_text(session, plate["id"], body="x", user_id="t")


class TestNarrationHash:
    def test_deterministic_sha256_of_raw_text(self):
        import hashlib

        text = "結論から言います。κ はカッパです。"
        assert store.narration_hash(text) == hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert store.narration_hash(text) == store.narration_hash(text)
        assert store.narration_hash(text) != store.narration_hash(text + " ")
        assert store.narration_hash(None) == store.narration_hash("")


# ---------------------------------------------------------------------------
# 投影
# ---------------------------------------------------------------------------


def _walk_keys(node, out=None):
    out = set() if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            out.add(k)
            _walk_keys(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk_keys(v, out)
    return out


class TestProjection:
    def _rows(self, findings=None):
        session = FakePlateSession()
        save_fixture(session, review_findings=findings or [
            {"kind": "overstatement", "plate_order": 1, "quoted_text": "q", "source_quote": "s"}
        ])
        for row in session.rows:
            row["evidence"]["confidence"] = 0.9
        return store.list_plates(session, DOC)

    def test_learner_projection_tells_reconstructed_as_a_fact(self):
        """復元由来の式に拠る図は、印だけでなく事実文も学習者に渡す（PV5）。"""
        rows = [dict(r, status="approved") for r in self._rows()]
        rows[2] = dict(rows[2], evidence=dict(rows[2]["evidence"], flags={"reconstructed": True}))
        plates = projection.project_plates_for_learner(rows, audio_flags={})
        marked = [p for p in plates if p["reconstructed"]]
        assert len(marked) == 1
        assert marked[0]["reconstructed_notice"] == projection.RECONSTRUCTED_NOTICE
        assert all("reconstructed_notice" not in p for p in plates if not p["reconstructed"])

    def test_learner_projection_is_a_whitelist(self):
        rows = [dict(r, status="approved") for r in self._rows()]
        plates = projection.project_plates_for_learner(rows, audio_flags={rows[1]["id"]: True})
        assert len(plates) == 6
        for plate in plates:
            assert set(plate) == {
                "plate_id", "plate_type", "order", "title", "caption", "narration",
                schema.SPEC_KEY, "sources", "notes", "reconstructed", "has_audio", "label",
                "language", "section", "section_label",
            }
            # v1 の行（section 欠落・general_note なし・文の箱の型）は空の section と注記なし。
            assert plate["section"] == "" and plate["section_label"] == ""
            assert plate["language"] == "ja"
            assert plate["label"] == VISUAL_PLATE_APPROVED_LABEL
        assert plates[1]["has_audio"] is True and plates[0]["has_audio"] is False
        keys = _walk_keys(plates)
        for forbidden in ("review_findings", "source_fingerprint", "confidence", "status",
                          "created_by", "flags", "reviewed_by"):
            assert forbidden not in keys
        assert FP not in repr(plates)
        assert set(plates[1]["sources"][0]) == {"section_title", "equation_labels", "evidence_quote"}

    def test_learner_projection_shows_unreviewed_candidates_with_label_and_notice(self):
        """PV-O1「見せる」: 承認前の図は出所ラベルと事実文を付けて出す。音声は付かない。"""
        rows = self._rows(findings=[{"kind": "overstatement", "plate_order": 99,
                                     "quoted_text": "q", "source_quote": "s"}])
        rows = [dict(r, evidence=dict(r["evidence"], review_findings=[])) for r in rows]
        rows[0] = dict(rows[0], status="approved")
        flags = {r["id"]: True for r in rows}
        plates = projection.project_plates_for_learner(rows, audio_flags=flags)
        assert len(plates) == 6
        assert plates[0]["label"] == VISUAL_PLATE_APPROVED_LABEL
        assert "unreviewed_notice" not in plates[0] and plates[0]["has_audio"] is True
        for plate in plates[1:]:
            assert plate["label"] == VISUAL_PLATE_CANDIDATE_LABEL
            assert plate["unreviewed_notice"] == VISUAL_PLATE_UNREVIEWED_NOTICE
            assert plate["has_audio"] is False
        keys = _walk_keys(plates)
        for forbidden in ("review_findings", "source_fingerprint", "status", "flags", "created_by"):
            assert forbidden not in keys

    def test_learner_projection_withholds_flagged_candidates_and_dismissed(self):
        """照合の指摘が付いた候補・見送り済み・図でない行は学習者に出さない。"""
        rows = self._rows()  # 既定の fixture は指摘つき
        flagged = [r for r in rows if r["evidence"].get("review_findings")]
        assert flagged
        plates = projection.project_plates_for_learner(rows, audio_flags={})
        shown = {p["plate_id"] for p in plates}
        assert not shown & {r["id"] for r in flagged}
        clean = [dict(r, evidence=dict(r["evidence"], review_findings=[])) for r in rows]
        clean[1] = dict(clean[1], status="dismissed")
        clean[2] = dict(clean[2], status="superseded")
        clean[3] = dict(clean[3], role="discussion_seed")
        plates = projection.project_plates_for_learner(clean, audio_flags={})
        assert {p["plate_id"] for p in plates} == {clean[i]["id"] for i in (0, 4, 5)}
        # 照合が行われなかった候補は出さない
        unverified = [dict(r, evidence=dict(r["evidence"], flags=dict(r["evidence"]["flags"], verification_ran=False)))
                      for r in clean]
        assert [p["plate_id"] for p in projection.project_plates_for_learner(unverified, audio_flags={})] == []
        # 指摘つきでも、教員が承認した図は出る
        approved = [dict(r, status="approved") for r in rows]
        assert len(projection.project_plates_for_learner(approved, audio_flags={})) == 6

    def test_teacher_projection(self):
        rows = self._rows()
        rows[0] = dict(rows[0], status="approved")
        rows[2] = dict(rows[2], status="dismissed")
        stale = projection.stale_plate_ids(rows, "0" * 64)
        plates = projection.project_plates_for_teacher(rows, audio_flags={}, stale_ids=stale)
        assert plates[0]["label"] == VISUAL_PLATE_APPROVED_LABEL
        assert plates[0]["status_label"] == "承認済み"
        assert plates[1]["label"] == VISUAL_PLATE_CANDIDATE_LABEL
        assert plates[1]["status_label"] == "候補"
        assert plates[2]["status_label"] == "見送り"
        assert all(p["stale"] is True for p in plates)
        assert plates[0]["stale_notice"] == projection.STALE_NOTICE
        finding = plates[1]["review_findings"][0]
        assert finding["kind_label"] == PLATE_FINDING_KIND_LABELS["overstatement"]
        assert plates[1]["flags"]["verification_ran"] is True
        assert "verification_notice" not in plates[1]
        assert plates[1]["audio_notice"] == projection.AUDIO_NOTICE
        keys = _walk_keys(plates)
        assert "confidence" not in keys and "source_fingerprint" not in keys
        assert "created_by" not in keys

    def test_teacher_notices_follow_flags(self):
        session = FakePlateSession()
        plates = fixture_plates()
        plates[2]["flags"] = {"counts_need_check": True}
        store.save_candidates(session, DOC, plates, created_by="t", source_fingerprint="",
                              language="ja", review_findings=[], verification_ran=False)
        rows = store.list_plates(session, DOC)
        out = projection.project_plates_for_teacher(rows, audio_flags={}, stale_ids=set())
        assert out[2]["counts_notice"] == projection.COUNTS_NOTICE
        assert "counts_notice" not in out[1]
        assert out[0]["verification_notice"] == projection.VERIFICATION_NOTICE
        assert out[0]["stale"] is False and "stale_notice" not in out[0]

    def test_stale_needs_a_current_fingerprint(self):
        rows = self._rows()
        assert projection.stale_plate_ids(rows, None) == set()
        assert projection.stale_plate_ids(rows, FP) == set()
        assert projection.stale_plate_ids(rows, "1" * 64) == {r["id"] for r in rows}

    def test_learner_spec_survives_display_projection(self):
        from core.display_projection import project_for_learner, project_for_teacher

        rows = [dict(r, status="approved") for r in self._rows()]
        plates = projection.project_plates_for_learner(rows, audio_flags={})
        # LaTeX の添字に内部 ID の形が入っても素通しになること
        plates[2][schema.SPEC_KEY]["formula"]["latex"] = r"x_{step_1} + \kappa"
        learner = project_for_learner({"visual_plates": plates})["visual_plates"]
        teacher = project_for_teacher({"visual_plates": plates})["visual_plates"]
        for out in (learner, teacher):
            assert [p[schema.SPEC_KEY] for p in out] == [p[schema.SPEC_KEY] for p in plates]
            assert [p["plate_id"] for p in out] == [p["plate_id"] for p in plates]
        range_spec = learner[4][schema.SPEC_KEY]
        assert range_spec["axes"][0]["symbol"] == "\\kappa"
        assert range_spec["axes"][0]["low"] == 0.8


# ---------------------------------------------------------------------------
# 構造のガードレール
# ---------------------------------------------------------------------------


class TestGuardrails:
    @pytest.mark.parametrize("name", ["store.py", "projection.py"])
    def test_no_fastapi_and_no_row_deletion(self, name):
        src = (BACKEND / "core" / "visual_explainer" / name).read_text(encoding="utf-8")
        assert_source_does_not_import(src, ["fastapi"], context=name)
        assert_source_forbids(src, ["DELETE FROM"], context=name)

    def test_role_comes_from_the_store_vocabulary(self):
        assert schema.ROLE == ee.ROLE_VISUAL_PLATE
