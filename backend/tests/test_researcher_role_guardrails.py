"""研究者ロールのガードレール（``docs/features/researcher_role_design.md`` §8.3）。

- ルート → 権能の宣言（``core/route_capabilities.py``）が実在のルートを指し、語彙の内にある
- 宣言の無いルートは研究者に開かない（RC3）
- 学習者の集約のルート（制度指標カタログから機械的に取る）が研究の権能で開いていない（RC4）
- 研究者のトークンで全ルートを判定すると、通るのは宣言どおりの集合だけ
- 既存の 3 ロールの判定は変わらない（RC1）
- 画面（JS）にロール名 → できること の表が無い（RC2）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import indicator_catalog  # noqa: E402
from core import role_policy as rp  # noqa: E402
from core.route_capabilities import ROUTE_CAPABILITIES, capability_for_endpoint, route_key  # noqa: E402
from core.ui_capabilities import TAB_CAPABILITIES, UI_ANCHOR_CAPABILITIES  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402


def _dependency_names(dependant, acc: set) -> set:
    for sub in dependant.dependencies:
        acc.add(getattr(sub.call, "__name__", str(sub.call)))
        _dependency_names(sub, acc)
    return acc


@pytest.fixture(scope="module")
def routes():
    """登録済みの全ルート: [(method, path, endpoint, 依存の名前の集合)]。"""
    from api.main import app

    out = []
    for route in iter_app_routes(app):
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        names = _dependency_names(dependant, set())
        for method in sorted(route.methods or ()):
            if method in ("HEAD", "OPTIONS"):
                continue
            out.append((method, route.path, route.endpoint, names))
    assert out, "ルートを 1 本も列挙できませんでした"
    return out


@pytest.fixture(scope="module")
def teacher_gated(routes):
    return [r for r in routes if "_require_teacher" in r[3]]


class TestDeclarationTable:
    def test_values_are_in_vocabulary(self):
        for key, capability in ROUTE_CAPABILITIES.items():
            assert capability in rp.CAPABILITIES, key

    def test_teach_is_never_declared(self):
        # 宣言が無い = teach。teach を書き足す必要は無く、書くと「分類した」ように見えて紛れる。
        assert rp.CAP_TEACH not in set(ROUTE_CAPABILITIES.values())
        assert rp.CAP_OPERATE not in set(ROUTE_CAPABILITIES.values())

    def test_every_key_is_a_registered_teacher_gated_route(self, teacher_gated):
        known = {route_key(endpoint) for _m, _p, endpoint, _n in teacher_gated}
        stale = sorted(set(ROUTE_CAPABILITIES) - known)
        assert not stale, f"実在しない（または _require_teacher を通らない）ルートの宣言: {stale}"

    def test_route_keys_are_unique_per_endpoint(self, teacher_gated):
        seen: dict[str, object] = {}
        for _m, _p, endpoint, _n in teacher_gated:
            key = route_key(endpoint)
            assert seen.setdefault(key, endpoint) is endpoint, f"キーが衝突: {key}"

    def test_undeclared_endpoint_requires_teach(self):
        def brand_new_endpoint():  # 宣言の無い新しいルート
            return None

        assert capability_for_endpoint(brand_new_endpoint) == rp.CAP_TEACH
        assert capability_for_endpoint(None) == rp.CAP_TEACH


class TestResearcherReach:
    def test_researcher_passes_exactly_the_declared_research_routes(self, teacher_gated):
        import dependencies as deps
        from fastapi import HTTPException

        class _Request:
            def __init__(self, endpoint):
                self.scope = {"endpoint": endpoint}

        researcher = {"id": "u", "role": rp.ROLE_RESEARCHER}
        opened, expected = set(), set()
        for _m, _p, endpoint, _n in teacher_gated:
            key = route_key(endpoint)
            if ROUTE_CAPABILITIES.get(key) in rp.RESEARCH_CAPABILITIES:
                expected.add(key)
            try:
                deps._require_teacher(researcher, _Request(endpoint))
                opened.add(key)
            except HTTPException as exc:
                assert exc.status_code == 403
        assert opened == expected
        assert opened, "研究者に開くルートが 1 本もありません"

    def test_existing_roles_are_unchanged_on_every_teacher_route(self, teacher_gated):
        # RC1: 教員・管理者は全部通り、学生は全部 403。
        import dependencies as deps
        from fastapi import HTTPException

        class _Request:
            def __init__(self, endpoint):
                self.scope = {"endpoint": endpoint}

        for _m, path, endpoint, _n in teacher_gated:
            for role in (rp.ROLE_TEACHER, rp.ROLE_SYSTEM_ADMIN):
                user = {"id": "u", "role": role}
                assert deps._require_teacher(user, _Request(endpoint)) is user, path
            with pytest.raises(HTTPException):
                deps._require_teacher({"id": "u", "role": rp.ROLE_STUDENT}, _Request(endpoint))

    def test_without_request_the_gate_requires_teach(self):
        import dependencies as deps
        from fastapi import HTTPException

        with pytest.raises(HTTPException):
            deps._require_teacher({"id": "u", "role": rp.ROLE_RESEARCHER})
        teacher = {"id": "u", "role": rp.ROLE_TEACHER}
        assert deps._require_teacher(teacher) is teacher

    def test_system_admin_routes_stay_closed_to_researcher(self, routes):
        import dependencies as deps
        from fastapi import HTTPException

        admin_routes = [r for r in routes if "_require_system_admin" in r[3]]
        assert admin_routes
        with pytest.raises(HTTPException):
            deps._require_system_admin({"id": "u", "role": rp.ROLE_RESEARCHER})

    def test_account_routes_are_not_research(self):
        for key, capability in ROUTE_CAPABILITIES.items():
            if key.startswith("admin.") and ("user" in key.split(".", 1)[1]):
                assert capability == rp.CAP_ACCOUNTS_STUDENTS, key


#: 学習者の集約の計器のうち、ルートそのものは研究者にも開き、**中のルール**で絞るもの。
#: 値は「どの登録簿の項目が、学習者の集約を読める権能を要るか」。
_INDICATOR_ROUTE_EXCEPTIONS = {
    "help-gaps-pending": "manual_help.view_gaps",
}


class TestLearnerInsightStaysClosed:
    """RC4: 学習者の集約のルートは制度指標カタログから機械的に取る。"""

    _LEARNER_GRANULARITIES = (
        indicator_catalog.GRANULARITY_AGGREGATE_K_ANONYMOUS,
        indicator_catalog.GRANULARITY_PER_LEARNER_IDENTIFIED,
    )

    def _learner_indicator_routes(self):
        specs = indicator_catalog.INDICATORS
        specs = specs.values() if hasattr(specs, "values") else specs
        return [
            s for s in specs
            if s.granularity in self._LEARNER_GRANULARITIES
            and s.values_audience == indicator_catalog.AUDIENCE_TEACHER
        ]

    def test_catalog_has_learner_indicators(self):
        assert len(self._learner_indicator_routes()) >= 5

    def test_learner_indicator_routes_are_not_opened_by_research(self, teacher_gated):
        by_path: dict[str, list] = {}
        for _m, path, endpoint, _n in teacher_gated:
            by_path.setdefault(path, []).append(endpoint)
        for spec in self._learner_indicator_routes():
            endpoints = by_path.get(spec.route)
            assert endpoints, f"{spec.id}: ルート {spec.route} が _require_teacher を通っていません"
            for endpoint in endpoints:
                capability = capability_for_endpoint(endpoint)
                if spec.id in _INDICATOR_ROUTE_EXCEPTIONS:
                    continue
                assert capability not in rp.RESEARCH_CAPABILITIES, (
                    f"{spec.id}: 学習者の集約のルートが研究の権能 {capability} で開いています"
                )
                assert not rp.has_capability(rp.ROLE_RESEARCHER, capability), spec.id

    def test_exception_is_filtered_by_the_registry(self):
        from core.admin_assistant import capabilities as caps
        from core.admin_assistant.next_steps import RULE_CATALOG

        for indicator_id, capability_id in _INDICATOR_ROUTE_EXCEPTIONS.items():
            assert not caps.can_access(capability_id, rp.ROLE_RESEARCHER), indicator_id
            assert caps.can_access(capability_id, rp.ROLE_TEACHER), indicator_id
            assert any(rule["capability_id"] == capability_id for rule in RULE_CATALOG.values())

    def test_next_steps_rules_for_researcher_touch_no_course_or_learner_rule(self):
        from core.admin_assistant import capabilities as caps
        from core.admin_assistant.next_steps import RULE_CATALOG

        from core.admin_assistant.next_steps import rule_required_capability

        active = [
            rule_id for rule_id, rule in RULE_CATALOG.items()
            if caps.can_access(rule["capability_id"], rp.ROLE_RESEARCHER)
            and rp.has_capability(rp.ROLE_RESEARCHER, rule_required_capability(rule_id))
        ]
        # 教員には従来どおり全ルールが評価される（RC1）。
        for rule_id, rule in RULE_CATALOG.items():
            if caps.can_access(rule["capability_id"], rp.ROLE_TEACHER):
                assert rp.has_capability(rp.ROLE_TEACHER, rule_required_capability(rule_id))
        assert active, "研究者に出すルールが 1 本もありません"
        for rule_id in active:
            assert not rule_id.startswith(("course.", "manual.", "assistant_kb.")), rule_id

    def test_seminar_brief_route_passes_the_capability_explicitly(self):
        source = (BACKEND / "api" / "routes" / "seminar_brief.py").read_text(encoding="utf-8")
        assert "include_learner_signals=_has_capability(current_user, CAP_LEARNER_INSIGHT)" in source

    def test_ledger_entry_computes_naive_signal_only_with_capability(self):
        source = (BACKEND / "api" / "routes" / "doubt.py").read_text(encoding="utf-8")
        block = source[source.index('"naive_signal": {'):][:400]
        assert "_has_capability(current_user, CAP_LEARNER_INSIGHT)" in block


class TestCopilotRegistry:
    def test_researcher_gets_no_action_and_no_teaching_capability(self):
        from core.admin_assistant import capabilities as caps

        reachable = caps.capabilities_for(rp.ROLE_RESEARCHER)
        assert reachable
        for cap in reachable:
            assert not cap.is_action(), cap.id
            assert cap.screen not in (
                "course-builder", "course-management", "lecture-studio",
                "students", "teachers", "interest-dashboard", "stumbles",
            ), cap.id

    def test_teacher_and_admin_reach_is_unchanged_by_the_table(self):
        from core.admin_assistant import capabilities as caps
        from core.admin_assistant.schema import ROLE_SYSTEM_ADMIN, ROLE_TEACHER

        teacher_ids = {c.id for c in caps.capabilities_for(ROLE_TEACHER)}
        admin_ids = {c.id for c in caps.capabilities_for(ROLE_SYSTEM_ADMIN)}
        for cap in caps._REGISTRY:
            assert cap.id in admin_ids
            assert (cap.id in teacher_ids) == (cap.required_role == ROLE_TEACHER), cap.id

    def test_overrides_point_at_registered_guidance_only_capabilities(self):
        from core.admin_assistant import capabilities as caps

        for capability_id in caps._RESEARCH_CAPABILITY_OVERRIDES:
            cap = caps.get_capability(capability_id)
            assert cap is not None, capability_id
            assert not cap.is_action(), capability_id

    def test_no_second_rank_table(self):
        source = (BACKEND / "core" / "admin_assistant" / "schema.py").read_text(encoding="utf-8")
        assert "_ROLE_RANK = {" not in source


class TestUiTables:
    def test_anchor_keys_exist(self):
        from core.help_kb.admin_ui_anchors import KNOWN_ADMIN_UI_ANCHOR_IDS

        assert not [a for a in UI_ANCHOR_CAPABILITIES if a not in KNOWN_ADMIN_UI_ANCHOR_IDS]

    def test_tab_keys_exist_in_admin_page(self):
        html = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
        js = (ROOT / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
        for tab in TAB_CAPABILITIES:
            assert f'data-tab="{tab}"' in html or f'dataset.tab = "{tab}"' in js, tab

    def test_every_static_tab_is_classified(self):
        html = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
        for tab in set(re.findall(r'data-tab="([a-z-]+)"', html)):
            assert tab in TAB_CAPABILITIES, f"タブ {tab} に権能の宣言がありません"

    def test_researcher_tabs(self):
        from core.ui_capabilities import allowed_tabs, denied_anchors

        assert allowed_tabs(rp.ROLE_RESEARCHER) == ["materials", "knowledge-library", "atlas", "groups"]
        assert allowed_tabs(rp.ROLE_STUDENT) == []
        assert denied_anchors(rp.ROLE_TEACHER) == {}
        assert denied_anchors(rp.ROLE_SYSTEM_ADMIN) == {}
        denied = denied_anchors(rp.ROLE_RESEARCHER)
        assert "knowledge-library.detail-freeze" in denied
        assert all(isinstance(v, str) and v for v in denied.values())

    def test_no_role_to_capability_table_in_frontend(self):
        # RC2: 画面はサーバの応答（/api/me/capabilities）を描くだけ。
        js_dir = ROOT / "frontend" / "public" / "js"
        for path in js_dir.glob("*.js"):
            source = path.read_text(encoding="utf-8")
            assert "RESEARCHER" not in source, f"{path.name}: 画面にロール名 RESEARCHER を書かない"
        module = (js_dir / "admin-capabilities.js").read_text(encoding="utf-8")
        assert "/me/capabilities" in module
        for forbidden in ("TEACHER", "SYSTEM_ADMIN", "STUDENT"):
            assert forbidden not in module

    def test_admin_page_loads_capabilities_before_admin_js(self):
        html = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
        assert html.index("/js/admin-capabilities.js") < html.index("/js/admin.js?")
        js = (ROOT / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
        assert "window.AdminCapabilities.load(apiFetch" in js
        assert "renderCapabilitiesUnavailable()" in js


class TestManualForResearcher:
    def test_declared_files_exist(self):
        from core.help_kb import manual

        folder = ROOT / "docs" / "manual" / "teacher"
        for name in manual.RESEARCHER_TEACHER_FILES:
            assert (folder / name).is_file(), name

    def test_teaching_and_learner_files_are_not_declared(self):
        from core.help_kb import manual

        for name in (
            "12-admin-course-builder.md", "13-admin-course-management.md",
            "14-admin-lecture-studio.md", "16-admin-students.md",
            "20-admin-stumbles.md", "21-admin-interest-dashboard.md",
        ):
            assert name not in manual.RESEARCHER_TEACHER_FILES

    def test_researcher_anchor_help_is_a_subset_and_stays_in_declared_files(self):
        from core.help_kb import manual
        from core.help_kb.admin_ui_anchors import resolve_admin_ui_anchors

        teacher = resolve_admin_ui_anchors("TEACHER")
        researcher = resolve_admin_ui_anchors("RESEARCHER")
        assert researcher and set(researcher) < set(teacher)
        for anchor_id, item in researcher.items():
            audience, rest = item["manual_anchor"].split("/", 1)
            assert audience == "teacher"
            assert rest.split("#", 1)[0] in manual.RESEARCHER_TEACHER_FILES, anchor_id
        assert not any(a.startswith(("course-", "lecture-studio.", "students.")) for a in researcher)

    def test_researcher_manual_search_never_returns_undeclared_teacher_files(self):
        from core.help_kb import manual

        for section in manual._sections_for_audience(manual.RESEARCHER_AUDIENCE):
            audience = section.get("audience")
            if audience == "teacher":
                assert section.get("file") in manual.RESEARCHER_TEACHER_FILES
            else:
                assert audience == "student"
