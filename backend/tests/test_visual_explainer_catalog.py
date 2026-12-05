"""論文の図解 — 絵の部品ライブラリの目録（``core/visual_explainer/catalog.py``）と API。

契約: 絵の部品ライブラリ（設計書 ``docs/features/paper_visual_explainer_design.md`` §20）。固定すること:

1. 全 38 型（絵の型 32 + 文の箱 6）が目録にあり、グループ・ラベル・描かれるもの・使いどころ・上限が導かれている。
2. 見本の正本 ``catalog_samples.json`` の全見本（札の見本を含む）が validator を通る。
3. 部品キー（keys）が、見本の仕様から ``enumerate_targets`` が列挙するキーの形と一致する。
4. ``tests/fixtures/visual_explainer/picture_plates.json`` が正本の写し（絵の型だけ）と一致する。
5. 使いどころの表がプロンプトの型の目安と同じ型を全部持つ（二重管理にしない）。
6. 舞台の横長の配置（``WIDE_LAYOUT_TYPES``）が描画側の ``registerPicture(type, fn, {wide: true})`` と一致する
   （描画側の宣言が入るまで落ちてよい）。
7. API の権限（TEACHER 以上）と形・数値の点数や内部 ID を含まない・教員向けの射影で内容が変わらない。
8. 純粋性（FastAPI / sqlalchemy / LLM を import しない）と Docker イメージへの同梱。
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.visual_explainer_testkit import tiny_material

from core import display_projection
from core.display_projection import INTERNAL_ID_TOKEN_RE
from core.visual_explainer import catalog, prompt, schema, targets
from core.visual_explainer.validator import validate_plates

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "backend" / "tests" / "fixtures" / "visual_explainer" / "picture_plates.json"
JS_DIR = ROOT / "frontend" / "public" / "js"


def _types() -> dict[str, dict]:
    return {t["plate_type"]: t for t in catalog.build_catalog()["types"]}


class TestCatalogShape:
    def test_every_type_is_in_the_catalog(self):
        types = _types()
        assert list(types) == list(schema.PLATE_TYPES)
        assert len(types) == 38

    def test_groups_come_from_the_schema_sets(self):
        types = _types()
        for plate_type, entry in types.items():
            if plate_type in schema.TEXT_PLATE_TYPES:
                assert entry["group"] == "text" and entry["is_picture"] is False
            elif plate_type in schema.SPACE_PLATE_TYPES:
                assert entry["group"] == "space"
            elif plate_type in schema.MATTER_PLATE_TYPES:
                assert entry["group"] == "matter"
            else:
                assert entry["group"] == "chart"
        assert sum(1 for e in types.values() if e["group"] == "chart") == 12

    def test_each_entry_has_the_contract_fields(self):
        for plate_type, entry in _types().items():
            assert set(entry) >= {"plate_type", "label", "group", "is_picture", "drawn", "use_when", "cosmic",
                                  "particle", "limits", "fields", "keys", "supports_wide", "sample"}
            assert entry["label"], plate_type
            assert entry["use_when"], plate_type
            assert entry["fields"]["type"] == "object"
            assert set(entry["sample"]) == {"spec", "title", "overlay"}
            assert entry["sample"]["spec"], plate_type
            assert entry["drawn"] == schema.PICTURE_DRAWN_CONTENT.get(plate_type, "")
            assert entry["cosmic"] == (plate_type in schema.COSMIC_PLATE_TYPES)
            assert entry["particle"] == (plate_type in schema.PARTICLE_PLATE_TYPES)
            assert entry["keys"] == list(targets.PICTURE_KEY_SHAPES.get(plate_type, ()))

    def test_limits_come_from_the_constants(self):
        types = _types()
        assert types["question_fork"]["limits"]["per_video"] == schema.MAX_QUESTION_FORK_PLATES
        assert types["model_knobs"]["limits"]["per_video"] == schema.MAX_MODEL_KNOBS_PLATES
        assert types["scene"]["limits"]["per_video"] == 1
        for plate_type in schema.SINGLE_USE_PLATE_TYPES:
            assert types[plate_type]["limits"]["per_video"] == 1, plate_type
        assert types["apparatus"]["limits"]["per_video"] == schema.MAX_SAME_TYPE_WITH_OVERLAY
        assert types["range"]["limits"]["per_video"] is None

    def test_top_level_vocabularies(self):
        cat = catalog.build_catalog()
        assert [r["role"] for r in cat["roles"]] == list(schema.PLATE_ROLES)
        assert [s["section"] for s in cat["sections"]] == list(schema.PLATE_SECTIONS)
        assert cat["overlay"]["kinds"] == list(schema.OVERLAY_KINDS)
        assert [t["tag"] for t in cat["overlay"]["tags"]] == list(schema.OVERLAY_TAGS)
        assert cat["overlay"]["note"]
        assert {s["overlay"]["kind"] for s in cat["overlay"]["samples"]} == {"scope", "pins"}
        assert re.fullmatch(r"pv-[0-9a-f]{10}", cat["version"])
        assert catalog.catalog_version() == cat["version"]


class TestSamples:
    def _drafts(self, plates):
        m = tiny_material()
        handle = m["table"]["S"][0]["handle"]
        return m, [dict(copy.deepcopy(p), source_handles=[handle], evidence_quotes=[], notes=[]) for p in plates]

    def test_every_sample_passes_the_validator(self):
        m, drafts = self._drafts(catalog.sample_plates())
        assert sorted(d["plate_type"] for d in drafts) == sorted(schema.PLATE_TYPES)
        for draft in drafts:
            passed, dropped = validate_plates([draft], m)
            assert dropped == [] and passed, draft["plate_type"]

    def test_overlay_samples_pass_and_keep_their_overlay(self):
        samples = catalog.load_samples()["overlay_samples"]
        m, drafts = self._drafts([dict(s, narration="", caption="", general_note="") for s in samples])
        for draft, sample in zip(drafts, samples):
            passed, dropped = validate_plates([draft], m)
            assert dropped == []
            assert passed[0]["overlay"]["kind"] == sample["overlay"]["kind"]
            assert len(passed[0]["overlay"]["items"]) == len(sample["overlay"]["items"])

    def test_keys_match_the_enumeration_of_the_samples(self):
        for plate in catalog.picture_sample_plates():
            shapes = set(targets.PICTURE_KEY_SHAPES[plate["plate_type"]])
            for key in targets.target_keys(plate["plate_type"], plate["spec"]):
                assert targets.key_shape(key) in shapes, (plate["plate_type"], key)

    def test_fixture_is_a_copy_of_the_samples(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        assert fixture == catalog.picture_sample_plates()


class TestUseWhen:
    def test_every_object_image_type_comes_from_the_prompt_guide(self):
        derived = catalog.object_image_use_when()
        for plate_type in schema.OBJECT_IMAGE_PLATE_TYPES:
            assert derived.get(plate_type), plate_type
            assert "→ " + plate_type in prompt.RULE_OBJECT_IMAGE_GUIDE
        assert catalog.use_when_table()["curved_space"] == derived["curved_space"]

    def test_table_covers_every_type(self):
        table = catalog.use_when_table()
        assert set(table) == set(schema.PLATE_TYPES)
        assert all(table.values())


class TestWideLayout:
    def _declared_wide(self) -> set[str]:
        found: set[str] = set()
        for path in sorted(JS_DIR.glob("paper-plates*.js")):
            src = path.read_text(encoding="utf-8")
            for m in re.finditer(r'registerPicture\(\s*"([a-z_]+)"\s*,\s*[A-Za-z0-9_]+\s*,\s*\{([^}]*)\}', src):
                if re.search(r"\bwide\s*:\s*true\b", m.group(2)):
                    found.add(m.group(1))
        return found

    def test_backend_table_matches_the_renderer_declaration(self):
        assert set(catalog.WIDE_LAYOUT_TYPES) <= set(schema.PICTURE_PLATE_TYPES)
        assert self._declared_wide() == set(catalog.WIDE_LAYOUT_TYPES)


class TestNoScoresOrIds:
    def _strings(self, value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for k, v in value.items():
                yield str(k)
                yield from self._strings(v)
        elif isinstance(value, list):
            for v in value:
                yield from self._strings(v)

    def test_no_internal_ids_or_score_keys(self):
        cat = catalog.build_catalog()
        for text in self._strings({k: v for k, v in cat.items() if k != "version"}):
            assert not INTERNAL_ID_TOKEN_RE.search(text), text
        keys = set()

        def _keys(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    keys.add(k)
                    _keys(x)
            elif isinstance(v, list):
                for x in v:
                    _keys(x)

        _keys(cat)
        assert not keys & {"score", "confidence", "similarity", "weight", "load_score"}

    def test_teacher_projection_leaves_the_catalog_unchanged(self):
        cat = catalog.build_catalog()
        assert display_projection.project_for_teacher(copy.deepcopy(cat)) == cat


class TestPurity:
    def test_catalog_module_imports(self):
        import ast

        tree = ast.parse((ROOT / "backend" / "core" / "visual_explainer" / "catalog.py").read_text(encoding="utf-8"))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
        for name in names:
            assert not name.startswith(("fastapi", "sqlalchemy", "openai", "core.llm", "core.postgres")), name

    def test_samples_live_under_core_which_the_image_copies(self):
        assert catalog.SAMPLES_PATH.parent == ROOT / "backend" / "core" / "visual_explainer"
        assert "COPY backend/core/ /app/core/" in (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


import sys  # noqa: E402

for _p in (str(ROOT / "backend"), str(ROOT / "backend" / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _headers(role: str):
    import jwt

    payload = {"sub": "55555555-5555-5555-5555-555555555555", "role": role, "username": "u1", "email": "u1@test.com"}
    return {"Authorization": "Bearer " + jwt.encode(payload, "test-secret-key", algorithm="HS256")}


@pytest.fixture()
def client():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from api.main import app

    return TestClient(app)


class TestCatalogApi:
    def test_teacher_gets_the_catalog(self, client):
        resp = client.get("/api/admin/visual-plates/catalog", headers=_headers("TEACHER"))
        assert resp.status_code == 200
        body = resp.json()
        assert [t["plate_type"] for t in body["types"]] == list(schema.PLATE_TYPES)
        lanes = next(t for t in body["types"] if t["plate_type"] == "lanes")
        assert lanes["sample"]["spec"]["formula"]["latex"] == "B = 2.75\\,\\alpha A + 125"

    def test_student_is_rejected(self, client):
        assert client.get("/api/admin/visual-plates/catalog", headers=_headers("STUDENT")).status_code == 403
        assert client.get("/api/admin/visual-plates/catalog").status_code in (401, 403)

    def test_route_is_declared_and_uses_require_teacher(self):
        src = (ROOT / "backend" / "api" / "routes" / "visual_explainer.py").read_text(encoding="utf-8")
        block = src[src.index('@router.get("/visual-plates/catalog")'):]
        block = block[: block.index("@router.", 10)]
        assert "Depends(_require_teacher)" in block
        assert "get_session" not in block and "generate_" not in block
        guard = (ROOT / "backend" / "tests" / "test_indicator_catalog_guardrails.py").read_text(encoding="utf-8")
        assert '"/api/admin/visual-plates/catalog"' in guard
