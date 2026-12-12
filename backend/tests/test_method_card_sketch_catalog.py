"""手法のカードの下絵 — 目録（``method_cards_design.md`` §24 SK2 / SK3 / SK5 / SK7）。

固定すること:

1. 目録は契約の全 30 型を契約の並びで持ち、名前・描かれるもの・いつ使うか・欄（種類つき）・選択肢が契約と同じ。
2. 見本の正本 ``sketch_samples.json`` は全 30 型を持ち、全見本と選択肢の値ごとの見本（variants）が検査を通る。
3. ``used_by`` は同梱のカードの名前の列挙（数を出さない）・``in_use`` は使われているかの事実。
4. ``visual_explainer.catalog.build_catalog()`` の ``sketches`` に合流し、``groups`` に ``sketch`` がある。
   既存の ``types``（38 型）は変わらない・下絵は ``types`` に混ざらない。
5. 契約を変えると目録の版も変わる。
6. 教員向けの表示投影で目録が変わらない（欄の名前 ``limit`` などが禁止キーに当たって落ちない）。
7. ``sketch_catalog`` は ``schema`` を import しない・FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import display_projection  # noqa: E402
from core.display_projection import INTERNAL_ID_TOKEN_RE  # noqa: E402
from core.method_cards import schema, sketch_catalog, sketch_contract  # noqa: E402
from core.visual_explainer import catalog as ve_catalog  # noqa: E402
from core.visual_explainer import schema as ve_schema  # noqa: E402

CONTRACT = json.loads((BACKEND / "core" / "method_cards" / "sketch_contract.json").read_text(encoding="utf-8"))
SAMPLES = json.loads((BACKEND / "core" / "method_cards" / "sketch_samples.json").read_text(encoding="utf-8"))


def _as_sketch(dto: dict) -> dict:
    return {"type": dto["type"], "labels": {i["slot"]: i["value"] for i in dto["labels"]}, "options": dto["options"]}


class TestSamples:
    def test_all_thirty_types_have_a_sample_in_contract_order(self):
        assert [s["type"] for s in SAMPLES["samples"]] == [t["type"] for t in CONTRACT["types"]]

    def test_every_sample_and_variant_passes_the_check(self):
        for sample in SAMPLES["samples"]:
            schema.Sketch.model_validate({k: sample[k] for k in ("type", "labels", "options")})
            for variant in sample.get("variants") or []:
                schema.Sketch.model_validate(
                    {"type": sample["type"], "labels": sample["labels"], "options": {**sample["options"], **variant["options"]}}
                )

    def test_samples_fill_every_slot(self):
        by_type = {t["type"]: t for t in CONTRACT["types"]}
        for sample in SAMPLES["samples"]:
            assert set(sample["labels"]) == set(by_type[sample["type"]]["slots"]), sample["type"]

    def test_variants_cover_every_option_value(self):
        by_type = {t["type"]: t for t in CONTRACT["types"]}
        for sample in SAMPLES["samples"]:
            options = by_type[sample["type"]].get("options") or {}
            got = {(k, v) for variant in sample.get("variants") or [] for k, v in variant["options"].items()}
            want = {(k, v) for k, vals in options.items() for v in vals}
            assert got == want, sample["type"]

    def test_samples_have_no_domain_words_or_internal_ids(self):
        text = json.dumps(SAMPLES, ensure_ascii=False)
        for word in ("宇宙", "粒子", "重力", "量子", "銀河", "テイラー"):
            assert word not in text, word
        assert not INTERNAL_ID_TOKEN_RE.search(text)


class TestSketchCatalog:
    def test_types_follow_the_contract(self):
        cat = sketch_catalog.build_sketch_catalog()
        assert cat["renderer"] == "MCSketch"
        assert cat["canvas"] == CONTRACT["canvas"]
        assert cat["label_limits"] == {"text": schema.SKETCH_LABEL_MAX, "math": schema.SKETCH_LABEL_MATH_MAX}
        assert cat["schematic_notice"]
        assert [t["type"] for t in cat["types"]] == [t["type"] for t in CONTRACT["types"]]
        for entry, spec in zip(cat["types"], CONTRACT["types"]):
            assert entry["label"] == spec["label"]
            assert entry["draws"] == spec["draws"]
            assert entry["use_when"] == spec["use_when"]
            assert [s["slot"] for s in entry["slots"]] == list(spec["slots"])
            for slot in entry["slots"]:
                kind = sketch_contract.slot_kind(spec, slot["slot"])
                assert slot["kind"] == kind
                assert slot["is_list"] is (kind == "list")
                assert slot["description"] == spec["slots"][slot["slot"]]
            assert [o["option"] for o in entry["options"]] == list(spec.get("options") or {})
            for opt in entry["options"]:
                assert opt["values"] == spec["options"][opt["option"]]

    def test_samples_and_variants_in_catalog_pass_the_check(self):
        for entry in sketch_catalog.build_sketch_catalog()["types"]:
            schema.Sketch.model_validate(_as_sketch(entry["sample"]))
            for variant in entry["variants"]:
                sketch = _as_sketch(variant["sketch"])
                schema.Sketch.model_validate(sketch)
                assert sketch["options"][variant["option"]] == variant["value"]

    def test_used_by_lists_bundled_card_names(self):
        usage: dict[str, list[str]] = {}
        for name in sketch_catalog.BUNDLE_FILES:
            for e in json.loads((BACKEND / "library_common" / name).read_text(encoding="utf-8")):
                sk = e["body"]["method_card"]["card"].get("sketch")
                if sk and e["name"] not in usage.setdefault(sk["type"], []):
                    usage[sk["type"]].append(e["name"])
        for entry in sketch_catalog.build_sketch_catalog()["types"]:
            assert entry["used_by"] == usage.get(entry["type"], [])
            assert entry["in_use"] is bool(entry["used_by"])
            assert all(isinstance(n, str) for n in entry["used_by"])
        # 使われていない型があってもなくてもよい（2026-12-05 に全型が同梱のカードで使われた）。使われ方は同梱の事実と一致する。
        assert {e["type"] for e in sketch_catalog.build_sketch_catalog()["types"] if e["in_use"]} == set(usage)

    def test_no_counts_in_the_catalog(self):
        cat = sketch_catalog.build_sketch_catalog()
        for entry in cat["types"]:
            for key in entry:
                assert "count" not in key and not key.startswith("n_"), key

    def test_module_is_pure_and_does_not_import_schema(self):
        src = (BACKEND / "core" / "method_cards" / "sketch_catalog.py").read_text(encoding="utf-8")
        code = "\n".join(line for line in src.splitlines() if line.startswith(("import ", "from ")))
        for word in ("fastapi", "sqlalchemy", "core.llm", "method_cards.schema", "method_cards import schema"):
            assert word not in code, word


class TestMergedIntoPictureCatalog:
    def test_sketches_and_group(self):
        cat = ve_catalog.build_catalog()
        assert cat["sketches"] == sketch_catalog.build_sketch_catalog()
        groups = [g["group"] for g in cat["groups"]]
        assert groups[-1] == "sketch" and groups[:-1] == list(ve_catalog.GROUPS)
        assert cat["groups"][-1]["label"] == "手法の下絵"

    def test_picture_types_are_unchanged(self):
        cat = ve_catalog.build_catalog()
        assert [t["plate_type"] for t in cat["types"]] == list(ve_schema.PLATE_TYPES)
        assert len(cat["types"]) == 38
        sketch_types = set(sketch_contract.sketch_type_names())
        assert not sketch_types & {t["plate_type"] for t in cat["types"]}
        assert not sketch_types & set(ve_schema.PLATE_TYPES)

    def test_version_changes_with_the_contract(self, monkeypatch):
        before = ve_catalog.catalog_version()
        changed = copy.deepcopy(CONTRACT)
        changed["types"][0]["label"] = changed["types"][0]["label"] + "（改）"
        monkeypatch.setattr(sketch_contract, "load_contract", lambda: copy.deepcopy(changed))
        assert ve_catalog.catalog_version() != before

    def test_teacher_projection_leaves_the_catalog_unchanged(self):
        cat = ve_catalog.build_catalog()
        assert display_projection.project_for_teacher(copy.deepcopy(cat)) == cat


class TestOptionsAndVariantsAreNotRepeated:
    """選択肢の値・variants・説明を繰り返さない（2026-12-05 実機の確認）。"""

    def test_variants_are_unique_per_option_value(self):
        for t in sketch_catalog.build_sketch_catalog()["types"]:
            keys = [(v["option"], json.dumps(v["value"])) for v in t["variants"]]
            assert len(keys) == len(set(keys)), t["type"]
            for opt in t["options"]:
                assert len(opt["values"]) == len(set(map(str, opt["values"]))), (t["type"], opt["option"])

    def test_each_option_has_its_own_note(self):
        for t in sketch_catalog.build_sketch_catalog()["types"]:
            notes = [o["note"] for o in t["options"]]
            if len(notes) > 1:
                assert len(set(notes)) == len(notes), t["type"]
            for o in t["options"]:
                # 他の選択肢の値の説明が混ざらない（説明は自分の値から始まる）。
                if o["note"]:
                    assert any(o["note"].startswith(str(v)) for v in o["values"]), (t["type"], o["option"], o["note"][:40])

    def test_split_option_note(self):
        notes = sketch_catalog.split_option_note("shape: a = x / b = y。anchor: c = z", ["shape", "anchor"])
        assert notes == {"shape": "a = x / b = y", "anchor": "c = z"}
        assert sketch_catalog.split_option_note("a = x", ["one"]) == {"one": "a = x"}
        # 切る位置が無ければ全文を 1 つ目にだけ付ける（行ごとに同じ全文を繰り返さない）。
        assert sketch_catalog.split_option_note("a = x", ["p", "q"]) == {"p": "a = x", "q": ""}
