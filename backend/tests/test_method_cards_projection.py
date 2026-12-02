"""手法のカード — DTO の組み立て・読み出しのテスト（MC4 / MC5 / MC7 / MC11・§6 / §20.2 / §20.5）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import display_projection  # noqa: E402
from core.method_cards import projection, schema, store, vocab  # noqa: E402

SEED = BACKEND / "library_common" / "method_cards.json"


def _rows(review_status: str = "candidate") -> list[dict]:
    """同梱 JSON を ``library_entries`` の行に見立てる。"""
    rows = []
    for i, entry in enumerate(json.loads(SEED.read_text(encoding="utf-8"))):
        rows.append({
            "id": f"00000000-0000-0000-0000-{i:012d}",
            "name": entry["name"],
            "summary": entry["summary"],
            "body": entry["body"],
            "review_status": review_status,
            "status": "active",
            "latest_version_no": 0,
            "candidate_key": entry["seed_key"],
        })
    return rows


def _cards(review_status: str = "candidate") -> dict:
    return {row["card_key"]: row for row in (store.card_row(r) for r in _rows(review_status)) if row}


def _walk_keys(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, f"{path}.{k}"
            yield from _walk_keys(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk_keys(v, f"{path}[{i}]")


class TestStoreRows:
    def test_card_row_derives_card_key_from_candidate_key(self):
        cards = _cards()
        assert len(cards) == 45
        assert "family:approximates" in cards and "kind:approximates.truncate_order" in cards

    def test_rows_without_mc_candidate_key_are_ignored(self):
        assert store.card_row({"candidate_key": "cand|abc", "body": {}}) is None
        assert store.card_row({"candidate_key": None, "body": {}}) is None

    def test_load_cards_reads_active_rows_by_prefix(self):
        captured: dict = {}

        class _Result:
            def mappings(self):
                return self

            def fetchall(self):
                return _rows()

        class _Session:
            def execute(self, stmt, params):
                captured["sql"] = str(stmt)
                captured["params"] = params
                return _Result()

        cards = store.load_cards(_Session())
        assert len(cards) == 45
        assert captured["params"] == {"prefix": "mc|%"}
        assert "status = 'active'" in captured["sql"]
        where = captured["sql"].split("WHERE", 1)[1]
        assert "review_status <> 'dismissed'" in where  # 候補も読む・見送りだけ除く（§22）
        assert "review_status = " not in where

    def test_load_step_material_matches_the_composite_step_id_and_live_rows(self):
        calls: list[tuple[str, dict]] = []
        step_row = {"operation": "approximate", "input_equation_ids": ["e1"], "output_equation_ids": [],
                    "source_evidence_ids": ["v1"]}

        class _Result:
            def __init__(self, rows):
                self._rows = rows

            def mappings(self):
                return self

            def fetchone(self):
                return self._rows[0] if self._rows else None

            def fetchall(self):
                return self._rows

        class _Session:
            def execute(self, stmt, params):
                sql = str(stmt)
                calls.append((sql, params))
                if "knowledge_derivation_steps" in sql:
                    return _Result([step_row])
                if "knowledge_equations_live" in sql:
                    return _Result([{"agent_equation_id": "e1", "label": "2", "latex": "a=b", "plain_text": "",
                                     "defined_symbols": [], "agent_payload": {}}])
                return _Result([{"agent_evidence_id": "v1", "evidence_text": "quote"}])

        material = store.load_step_material(_Session(), "doc", "d1", "s2")
        step_sql, step_params = calls[0]
        assert step_params["agent_step_id"] == "d1:s2" and step_params["step_id"] == "s2"
        assert "superseded_at IS NULL" in step_sql
        assert "superseded_at IS NULL" in calls[2][0]
        assert material["equations"]["e1"]["label"] == "2"
        assert material["evidence"] == {"v1": "quote"}

    @pytest.mark.parametrize("raw, expected", [
        ("d1:s3", ("d1", "s3")),
        ("deriv:a:s3", ("deriv:a", "s3")),
        ("s3", None),
        (":s3", None),
        ("d1:", None),
        ("", None),
    ])
    def test_parse_step_ref(self, raw, expected):
        assert store.parse_step_ref(raw) == expected


class TestCardDto:
    def test_intent_is_never_in_the_dto(self):
        cards = _cards()
        for key in cards:
            dto = projection.build_card_dto(cards, key)
            assert dto["available"] is True
            assert all(k != "intent" for k, _p in _walk_keys(dto))

    def test_fields_and_labels(self):
        dto = projection.build_card_dto(_cards(), "kind:approximates.truncate_order")
        assert dto["name"] == "次数で打ち切る"
        assert dto["mark"] == "n次"
        assert dto["level"] == "kind"
        assert dto["family"] == "approximates"
        assert dto["status_label"] == schema.STATUS_LABEL_CANDIDATE
        assert dto["frozen"] is False
        assert dto["parent_ref"]["card_key"] == "family:approximates"
        assert dto["path_label"].endswith("近似") or "›" in dto["path_label"]
        for field in schema.TEXT_LIMITS:
            assert dto[field]

    def test_confirmed_card_says_teacher_confirmed(self):
        dto = projection.build_card_dto(_cards("confirmed"), "family:defines")
        assert dto["status_label"] == schema.STATUS_LABEL_CONFIRMED

    def test_siblings_are_same_parent_same_level_with_contrast_lines(self):
        cards = _cards()
        dto = projection.build_card_dto(cards, "kind:approximates.take_limit")
        keys = [s["card_key"] for s in dto["siblings"]]
        assert keys == [vocab.card_key_for_kind(r[0]) for r in vocab.kinds_of_family("approximates")]
        assert [s["is_self"] for s in dto["siblings"]].count(True) == 1
        assert all(s["contrast_line"] for s in dto["siblings"])

    def test_family_card_lists_its_kinds_and_group_siblings(self):
        dto = projection.build_card_dto(_cards(), "family:approximates")
        assert [c["card_key"] for c in dto["children"]] == [
            vocab.card_key_for_kind(r[0]) for r in vocab.kinds_of_family("approximates")
        ]
        assert {s["card_key"] for s in dto["siblings"]} == {
            "family:normalizes", "family:linearizes", "family:approximates", "family:substitutes",
        }
        assert dto["parent_ref"] is None

    def test_family_without_kinds_has_no_children(self):
        assert projection.build_card_dto(_cards(), "family:linearizes")["children"] == []

    def test_missing_card_is_unavailable_with_a_fact(self):
        dto = projection.build_card_dto({}, "family:defines")
        assert dto["available"] is False
        assert dto["facts"] == [schema.FACT_CARD_UNAVAILABLE]
        assert dto["card_ref"]["card_key"] == "family:defines"

    @pytest.mark.parametrize("key", ["family:other", "kind:nope.nope", "named:Bad Slug", ""])
    def test_unknown_key_is_unavailable(self, key):
        dto = projection.build_card_dto(_cards(), key)
        assert dto["available"] is False
        assert dto["facts"] == [schema.FACT_CARD_KEY_UNKNOWN]

    def test_does_not_mutate_input(self):
        cards = _cards()
        before = json.dumps(cards, sort_keys=True, ensure_ascii=False)
        projection.build_card_dto(cards, "family:defines")
        assert json.dumps(cards, sort_keys=True, ensure_ascii=False) == before

    def test_teacher_projection_keeps_latex_and_sketch_verbatim(self):
        cards = _cards()
        for key in cards:
            dto = projection.build_card_dto(cards, key)
            projected = display_projection.project_for_teacher(dto)
            for field in ("general_form", "sketch", "picture"):
                assert projected.get(field) == dto.get(field)

    def test_sketch_labels_are_slot_value_pairs(self):
        cards = _cards()
        dto = projection.build_card_dto(cards, "kind:approximates.take_limit")
        stored = cards["kind:approximates.take_limit"]["method_card"]["card"]["sketch"]
        assert dto["sketch"]["type"] == stored["type"]
        assert {item["slot"]: item["value"] for item in dto["sketch"]["labels"]} == stored["labels"]
        # 欄の名前 limit が表示投影の禁止キーに当たっても値が落ちない。
        projected = display_projection.project_for_teacher(dto)
        assert projected["sketch"] == dto["sketch"]

    def test_no_forbidden_numeric_keys(self):
        cards = _cards()
        for key in cards:
            dto = projection.build_card_dto(cards, key)
            keys = {k for k, _p in _walk_keys(dto)}
            assert not keys & set(display_projection.FORBIDDEN_KEYS_TEACHER)


class TestStepContext:
    def _material(self):
        return {
            "step": {
                "operation": "approximate",
                "input_equation_ids": ["eq_1"],
                "output_equation_ids": ["eq_2", "eq_missing"],
                "source_evidence_ids": ["ev_1", "ev_2", "ev_3", "ev_empty"],
            },
            "equations": {
                "eq_1": {"label": "3", "source_extraction": {"latex": "x_{step_1} = a"}},
                "eq_2": {"label": "", "source_extraction": {"latex": "y \\approx b"},
                         "must_not_treat_as_source_extracted": True},
            },
            "evidence": {"ev_1": "We expand to first order.", "ev_2": "Higher terms are dropped.",
                         "ev_3": "third", "ev_empty": ""},
        }

    def test_formulas_and_two_quotes(self):
        ctx = projection.build_step_context(self._material())
        assert ctx["available"] is True
        assert [e["label"] for e in ctx["step_formulas"]["inputs"]] == ["式 (3)"]
        outputs = ctx["step_formulas"]["outputs"]
        assert len(outputs) == 1 and outputs[0]["latex"] == "y \\approx b"
        assert outputs[0]["reconstructed_mark"]
        assert [q["quote"] for q in ctx["evidence"]] == ["We expand to first order.", "Higher terms are dropped."]
        assert ctx["facts"] == []

    def test_latex_survives_the_teacher_projection(self):
        ctx = projection.build_step_context(self._material())
        projected = display_projection.project_for_teacher({"context": ctx})
        assert projected["context"]["step_formulas"]["inputs"][0]["latex"] == "x_{step_1} = a"

    def test_missing_material_is_a_fact(self):
        ctx = projection.build_step_context(None)
        assert ctx["available"] is False
        assert ctx["facts"] == [schema.FACT_STEP_NOT_FOUND]

    def test_empty_step_says_so(self):
        ctx = projection.build_step_context({"step": {}, "equations": {}, "evidence": {}})
        assert ctx["facts"] == [schema.FACT_NO_EQUATIONS, schema.FACT_NO_EVIDENCE]


class TestCatalog:
    def test_catalog_lists_groups_families_kinds(self):
        catalog = projection.build_catalog(_cards())
        groups = catalog["groups"]
        assert [g["group"] for g in groups] == ["place", "transform", "reduce", "check"]
        all_kinds = [k["card_key"] for g in groups for f in g["families"] for k in f["kinds"]]
        assert all_kinds == [vocab.card_key_for_kind(k) for k in vocab.kind_keys()]
        assert all(f["card_ref"]["available"] for g in groups for f in g["families"])

    def test_catalog_marks_unloaded_cards(self):
        catalog = projection.build_catalog({})
        assert not any(f["card_ref"]["available"] for g in catalog["groups"] for f in g["families"])


class TestStepContextReadability:
    """実機確認（2026-11-30）で見つけた 2 点: 生の TeX を根拠の欄に出さない・式の上に「番号なし」を出さない。"""

    def test_tex_evidence_is_not_quoted_and_is_not_reported_missing(self):
        ctx = projection.build_step_context({
            "step": {"source_evidence_ids": ["e1"]},
            "equations": {},
            "evidence": {"e1": r"\begin{aligned} \delta(t,x) := \frac{\rho-\bar\rho}{\bar\rho}. \end{aligned}"},
        })
        assert ctx["evidence"] == []
        assert schema.FACT_NO_EVIDENCE not in ctx["facts"]

    def test_unnumbered_formula_has_no_heading(self):
        items = projection._equation_items(["q"], {"q": {"latex": r"a = b + c", "_latex": r"a = b + c"}})
        assert items and items[0]["latex"]
        assert not items[0]["label"].startswith("番号なし")
