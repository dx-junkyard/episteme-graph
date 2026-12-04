"""ロールと権能の正本（``core/role_policy.py``）— 研究者ロール RC2 / §5。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import role_policy as rp  # noqa: E402


class TestVocabulary:
    def test_four_roles_and_eight_capabilities(self):
        assert rp.ROLES == ("STUDENT", "RESEARCHER", "TEACHER", "SYSTEM_ADMIN")
        assert len(rp.CAPABILITIES) == 8
        assert set(rp.CAPABILITY_LABELS) == set(rp.CAPABILITIES)
        assert set(rp.CAPABILITY_DENIED_TEXTS) == set(rp.CAPABILITIES)
        assert set(rp.ROLE_LABELS) == set(rp.ROLES)
        assert set(rp.ROLE_CAPABILITIES) == set(rp.ROLES)

    def test_every_declared_capability_is_in_vocabulary(self):
        for role, held in rp.ROLE_CAPABILITIES.items():
            assert held <= set(rp.CAPABILITIES), role


class TestTable:
    """設計書 §5 の表そのもの。"""

    def test_student_has_nothing(self):
        assert rp.capabilities_for("STUDENT") == []

    def test_researcher_has_only_research(self):
        assert rp.capabilities_for("RESEARCHER") == [
            "research.read", "research.work", "research.confirm",
        ]

    def test_researcher_never_reaches_teaching_learners_or_accounts(self):
        # RC4 / RC5 / RC6
        for cap in ("teach", "learner.insight", "accounts.students", "shared.freeze", "operate"):
            assert not rp.has_capability("RESEARCHER", cap), cap

    def test_teacher_has_everything_but_operate(self):
        assert set(rp.capabilities_for("TEACHER")) == set(rp.CAPABILITIES) - {"operate"}

    def test_admin_has_everything(self):
        assert rp.capabilities_for("SYSTEM_ADMIN") == list(rp.CAPABILITIES)

    def test_teacher_keeps_every_researcher_capability(self):
        # RC1: 教員から見えるものは 1 つも減らない。
        assert set(rp.capabilities_for("RESEARCHER")) <= set(rp.capabilities_for("TEACHER"))


class TestFailClosed:
    def test_unknown_role_and_unknown_capability_are_false(self):
        assert not rp.has_capability("VISITOR", "research.read")
        assert not rp.has_capability("", "research.read")
        assert not rp.has_capability(None, "research.read")
        assert not rp.has_capability("TEACHER", "research.everything")
        assert rp.capabilities_for("VISITOR") == []
        assert rp.role_rank("VISITOR") == -1

    def test_rank_is_derived_and_ordered(self):
        ranks = [rp.role_rank(r) for r in rp.ROLES]
        assert ranks == sorted(ranks) and len(set(ranks)) == len(ranks)

    def test_denied_text_names_whose_account(self):
        assert "教員" in rp.denied_text("teach")
        assert "研究者" in rp.denied_text("research.work")
        assert "管理者" in rp.denied_text("operate")
        assert rp.denied_text("no.such") == rp.denied_text("teach")


class TestDbMapping:
    def test_round_trip(self):
        for role in rp.ROLES:
            assert rp.app_role_for_db_role(rp.db_role_for_app_role(role)) == role

    def test_unknown_values_fall_back_to_learner(self):
        assert rp.app_role_for_db_role("???") == "STUDENT"
        assert rp.db_role_for_app_role("???") == "learner"

    def test_migration_check_matches_db_roles(self):
        sql = (BACKEND / "db" / "111_researcher_role.sql").read_text(encoding="utf-8")
        match = re.search(r"CHECK \(role IN \(([^)]*)\)\)", sql)
        assert match, "users.role の CHECK が見つかりません"
        declared = {v.strip().strip("'") for v in match.group(1).split(",")}
        assert declared == set(rp.DB_ROLES)

    def test_migration_does_not_delete(self):
        sql = (BACKEND / "db" / "111_researcher_role.sql").read_text(encoding="utf-8")
        body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        assert "DELETE" not in body.upper()

    def test_db_roles_with(self):
        assert rp.db_roles_with("teach") == ("instructor", "admin")
        assert rp.db_roles_with("research.work") == ("researcher", "instructor", "admin")


class TestPurity:
    def test_role_policy_and_tables_do_not_import_web_or_db(self):
        for name in ("role_policy.py", "route_capabilities.py", "ui_capabilities.py"):
            source = (BACKEND / "core" / name).read_text(encoding="utf-8")
            for module in ("fastapi", "sqlalchemy", "openai", "core.llm", "core.postgres"):
                assert f"import {module}" not in source, (name, module)
                assert f"from {module}" not in source, (name, module)

    def test_dependencies_reexport_the_same_constants(self):
        import dependencies as d

        assert d.ROLE_TEACHER is rp.ROLE_TEACHER
        assert d.ROLE_RESEARCHER == "RESEARCHER"
        assert d._pg_role_to_app_role("researcher") == "RESEARCHER"
        assert d._app_role_to_pg_role("RESEARCHER") == "researcher"
