"""研究者ロール — API（``docs/features/researcher_role_design.md`` §8 / §9.1 / §11 / §12）。

実 app + ``TestClient`` + ``_pg_session`` のフェイク差し替え（``test_account_lifecycle_api.py`` の流儀）。
DB には接続しない。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

try:
    import fastapi  # noqa: F401
    _HAS_FASTAPI = True
except ImportError:  # pragma: no cover
    _HAS_FASTAPI = False

pytestmark = pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI not installed")

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

_ADMIN = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
_TEACHER = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
_STUDENT = "cccccccc-cccc-cccc-cccc-cccccccccccc"
_RESEARCHER = "dddddddd-dddd-dddd-dddd-dddddddddddd"
_BOOTSTRAP = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"


def _user(uid, name, role):
    return (
        uid, name, f"{name}@example.com", role, "active",
        "2026-08-01T00:00:00+00:00", None, None, "", None, "",
    )


class _Result:
    def __init__(self, rows=(), rowcount=0):
        self._rows = list(rows)
        self.rowcount = rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeSession:
    def __init__(self, *, owns_course=False):
        self.users = {
            _STUDENT: _user(_STUDENT, "gakusei", "learner"),
            _TEACHER: _user(_TEACHER, "kyoin", "instructor"),
            _RESEARCHER: _user(_RESEARCHER, "kenkyu", "researcher"),
            _ADMIN: _user(_ADMIN, "kanri", "admin"),
            _BOOTSTRAP: _user(_BOOTSTRAP, "Administrator", "admin"),
        }
        self.owns_course = owns_course
        self.calls: list[tuple[str, dict]] = []
        self.commits = 0

    def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        params = dict(params or {})
        self.calls.append((sql, params))
        if sql.startswith("SELECT id FROM users WHERE"):
            return _Result([])
        if sql.startswith("SELECT COUNT(*) FROM users"):
            return _Result([(len(self._filtered(params, sql)),)])
        if "FROM users WHERE id = CAST(:uid AS uuid)" in sql:
            row = self.users.get(str(params.get("uid")))
            return _Result([row] if row else [])
        if sql.startswith("SELECT id::text, display_name"):
            return _Result(self._filtered(params, sql))
        if sql.startswith("SELECT 1 FROM learning_courses"):
            return _Result([(1,)] if self.owns_course else [])
        return _Result(rowcount=1)

    def _filtered(self, params, sql):
        rows = list(self.users.values())
        if "role = :role" in sql:
            rows = [r for r in rows if r[3] == params.get("role")]
        return rows

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        pass

    def find(self, prefix):
        return [(sql, p) for sql, p in self.calls if sql.startswith(prefix)]


@pytest.fixture
def env(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    from dependencies import _create_token
    import routes.admin as routes

    state: dict = {"session": FakeSession(), "audits": [], "invalidated": []}
    monkeypatch.setattr(routes, "_pg_session", lambda: state["session"])
    monkeypatch.setattr(routes, "record_review_event", lambda *args: state["audits"].append(args))
    monkeypatch.setattr(
        routes.account_status, "invalidate", lambda uid: state["invalidated"].append(str(uid)),
    )
    monkeypatch.setattr(routes, "_hash_password", lambda pw: "hashed")
    state["client"] = TestClient(app)
    state["routes"] = routes

    def headers(uid, role):
        return {"Authorization": "Bearer " + _create_token(uid, "u", "u@example.com", role)}

    state["admin"] = headers(_ADMIN, "SYSTEM_ADMIN")
    state["teacher"] = headers(_TEACHER, "TEACHER")
    state["researcher"] = headers(_RESEARCHER, "RESEARCHER")
    state["student"] = headers(_STUDENT, "STUDENT")
    return state


_NEW_USER = {"username": "new-researcher", "email": "nr@example.com", "password": "password-123"}


class TestCapabilitiesEndpoint:
    def test_each_role_gets_its_row_of_the_table(self, env):
        got = {}
        for name in ("student", "researcher", "teacher", "admin"):
            res = env["client"].get("/api/me/capabilities", headers=env[name])
            assert res.status_code == 200, name
            got[name] = res.json()
        assert got["student"]["capabilities"] == []
        assert got["researcher"]["capabilities"] == [
            "research.read", "research.work", "research.confirm",
        ]
        assert got["researcher"]["role_label"] == "研究者"
        assert "teach" in got["teacher"]["capabilities"]
        assert "operate" in got["admin"]["capabilities"]

    def test_screen_hints_come_from_the_server(self, env):
        body = env["client"].get("/api/me/capabilities", headers=env["researcher"]).json()
        assert body["admin_tabs"] == ["materials", "knowledge-library", "atlas", "groups"]
        assert "knowledge-library.detail-freeze" in body["denied_anchors"]
        assert "教員" in body["denied_anchors"]["knowledge-library.detail-freeze"]
        teacher = env["client"].get("/api/me/capabilities", headers=env["teacher"]).json()
        assert teacher["denied_anchors"] == {}
        assert "course-management" in teacher["admin_tabs"]

    def test_requires_login(self, env):
        assert env["client"].get("/api/me/capabilities").status_code in (401, 403)


class TestCreateResearcher:
    def test_admin_creates_researcher(self, env):
        res = env["client"].post("/api/admin/users/researcher", json=_NEW_USER, headers=env["admin"])
        assert res.status_code == 201, res.text
        assert res.json()["role"] == "RESEARCHER"
        inserts = env["session"].find("INSERT INTO users")
        assert inserts and inserts[0][1]["role"] == "researcher"

    @pytest.mark.parametrize("who", ["teacher", "researcher", "student"])
    def test_only_admin_can_create(self, env, who):
        res = env["client"].post("/api/admin/users/researcher", json=_NEW_USER, headers=env[who])
        assert res.status_code == 403
        assert not env["session"].find("INSERT INTO users")


class TestAccountsStayClosedToResearcher:
    @pytest.mark.parametrize("method,path", [
        ("get", "/api/admin/users"),
        ("post", "/api/admin/users/student"),
        ("post", f"/api/admin/users/{_STUDENT}/suspend"),
        ("post", f"/api/admin/users/{_STUDENT}/restore"),
    ])
    def test_researcher_cannot_touch_accounts(self, env, method, path):
        res = getattr(env["client"], method)(
            path, headers=env["researcher"], **({} if method == "get" else {"json": {"reason": "x", **_NEW_USER}}),
        )
        assert res.status_code == 403
        assert "教員" in res.json()["detail"]

    def test_teacher_list_never_shows_researchers(self, env):
        res = env["client"].get("/api/admin/users?role=researcher", headers=env["teacher"])
        assert res.status_code == 200
        assert {u["role"] for u in res.json()["users"]} == {"STUDENT"}

    def test_admin_can_filter_researchers(self, env):
        res = env["client"].get("/api/admin/users?role=researcher", headers=env["admin"])
        assert res.status_code == 200
        assert [u["role"] for u in res.json()["users"]] == ["RESEARCHER"]

    def test_teacher_cannot_suspend_researcher(self, env):
        res = env["client"].post(
            f"/api/admin/users/{_RESEARCHER}/suspend", json={"reason": "x"}, headers=env["teacher"],
        )
        assert res.status_code == 403


class TestRoleChange:
    def test_admin_promotes_student_to_researcher(self, env):
        res = env["client"].post(
            f"/api/admin/users/{_STUDENT}/role", json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 200, res.text
        assert res.json()["role"] == "RESEARCHER"
        updates = env["session"].find("UPDATE users SET role")
        assert updates and updates[0][1]["role"] == "researcher"
        assert "token_generation = token_generation + 1" in updates[0][0]  # RC8
        assert env["invalidated"] == [_STUDENT]
        assert env["audits"], "ロールの変更は監査に残す"
        metadata = env["audits"][0][-1]
        assert metadata["action"] == "role_change"
        assert metadata["old_role"] == "learner" and metadata["new_role"] == "researcher"

    @pytest.mark.parametrize("who", ["teacher", "researcher", "student"])
    def test_only_admin_can_change(self, env, who):
        res = env["client"].post(
            f"/api/admin/users/{_STUDENT}/role", json={"role": "researcher"}, headers=env[who],
        )
        assert res.status_code == 403
        assert not env["session"].find("UPDATE users SET role")

    def test_admin_role_is_out_of_scope(self, env):
        for body in ({"role": "admin"}, {"role": "owner"}, {"role": ""}):
            res = env["client"].post(
                f"/api/admin/users/{_STUDENT}/role", json=body, headers=env["admin"],
            )
            assert res.status_code == 422
        res = env["client"].post(
            f"/api/admin/users/{_BOOTSTRAP}/role", json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 422
        assert not env["session"].find("UPDATE users SET role")

    def test_cannot_change_own_role(self, env):
        res = env["client"].post(
            f"/api/admin/users/{_ADMIN}/role", json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 422

    def test_demoting_teacher_with_courses_is_blocked(self, env):
        env["session"] = FakeSession(owns_course=True)
        res = env["client"].post(
            f"/api/admin/users/{_TEACHER}/role", json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 409
        assert "移管" in res.json()["detail"]
        assert not env["session"].find("UPDATE users SET role")

    def test_demoting_teacher_without_courses_passes(self, env):
        res = env["client"].post(
            f"/api/admin/users/{_TEACHER}/role", json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 200
        assert env["invalidated"] == [_TEACHER]

    def test_same_role_is_a_no_op(self, env):
        res = env["client"].post(
            f"/api/admin/users/{_RESEARCHER}/role", json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 200
        assert not env["session"].find("UPDATE users SET role")
        assert env["invalidated"] == [] and env["audits"] == []

    def test_unknown_user_is_404(self, env):
        res = env["client"].post(
            "/api/admin/users/ffffffff-ffff-ffff-ffff-ffffffffffff/role",
            json={"role": "researcher"}, headers=env["admin"],
        )
        assert res.status_code == 404


class TestTransferDestination:
    def test_researcher_is_not_a_transfer_destination(self, env):
        routes = env["routes"]
        assert "researcher" in routes._ELEVATED_DB_ROLES
        assert "researcher" not in routes._TRANSFER_DESTINATION_DB_ROLES


class TestPublicVisibility:
    def test_researcher_cannot_publish_a_paper(self, env):
        res = env["client"].put(
            "/api/admin/materials/m-1/visibility", json={"visibility": "public"},
            headers=env["researcher"],
        )
        assert res.status_code == 403
        assert "公開" in res.json()["detail"]
        assert not env["session"].find("UPDATE documents")

    def test_private_is_not_blocked_by_the_role_gate(self, env):
        res = env["client"].put(
            "/api/admin/materials/m-1/visibility", json={"visibility": "private"},
            headers=env["researcher"],
        )
        assert res.status_code != 403


class TestUploadQuota:
    def test_only_accounts_without_teach_are_counted(self, env, monkeypatch):
        routes = env["routes"]
        from core.llm_worker.cost_gate import CostGate
        from fastapi import HTTPException

        monkeypatch.setattr(routes, "_researcher_upload_gate", CostGate())

        class _Settings:
            researcher_upload_max_per_day = 2

        monkeypatch.setattr(routes, "get_settings", lambda: _Settings())
        researcher = {"id": _RESEARCHER, "role": "RESEARCHER"}
        routes.consume_researcher_upload_quota(researcher)
        routes.consume_researcher_upload_quota(researcher)
        with pytest.raises(HTTPException) as exc:
            routes.consume_researcher_upload_quota(researcher)
        assert exc.value.status_code == 429
        assert not any(ch.isdigit() for ch in exc.value.detail)  # 数を出さない
        for _ in range(5):
            routes.consume_researcher_upload_quota({"id": _TEACHER, "role": "TEACHER"})

    def test_upload_routes_call_the_quota(self):
        source = (BACKEND / "api" / "routes" / "admin.py").read_text(encoding="utf-8")
        assert source.count("consume_researcher_upload_quota(current_user)") == 2
        discovery = (BACKEND / "api" / "routes" / "paper_discovery.py").read_text(encoding="utf-8")
        assert "consume_researcher_upload_quota(current_user, count=len(items))" in discovery


class TestSeminarBriefWithoutLearnerSignals:
    def test_flag_removes_handoff_and_stumble(self, monkeypatch):
        from core.doubt import seminar_brief as sb

        source = (BACKEND / "core" / "doubt" / "seminar_brief.py").read_text(encoding="utf-8")
        assert "if include_learner_signals:\n        _attach_stumble_axes(document_id, fragile)" in source
        assert 'brief.pop("learner_handoff", None)' in source
        assert sb.LEARNER_SIGNALS_WITHHELD_NOTE.endswith("教員のアカウントで読みます。")


class TestTeachOnlyInsideOpenedRoutes:
    def test_annotation_commit_kinds(self):
        import routes.deliberation as delib

        assert delib._TEACH_ONLY_COMMIT_KINDS == {"interpretation", "standardization"}
        source = (BACKEND / "api" / "routes" / "deliberation.py").read_text(encoding="utf-8")
        assert "existing.get(\"kind\") in _TEACH_ONLY_COMMIT_KINDS or existing[\"scope\"] != SCOPE_DOCUMENT" in source

    def test_library_entry_from_researcher_is_always_a_candidate(self):
        source = (BACKEND / "api" / "routes" / "library.py").read_text(encoding="utf-8")
        assert "payload.as_candidate or not _has_capability(current_user, CAP_SHARED_FREEZE)" in source

    def test_learning_unclear_trace_uses_the_table(self):
        source = (BACKEND / "api" / "routes" / "method_cards_learning.py").read_text(encoding="utf-8")
        assert "has_capability(current_user.get(\"role\"), CAP_TEACH)" in source
