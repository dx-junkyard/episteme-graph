"""論文の図解（PV層）— builder（生成 + 検査 + 照合 + 保存）と独立照合。

設計: ``docs/features/paper_visual_explainer_design.md`` §6・§7。LLM は live で呼ばない
（``core.visual_explainer.builder.generate_text_with_structured_output`` を差し替える）。
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from tests.visual_explainer_testkit import picture_drafts, sample_drafts, sample_material, tiny_material

from core.visual_explainer import builder, prompt, schema, store, verify  # noqa: E402


class FakeSession:
    def __init__(self):
        self.committed = 0
        self.rolled_back = 0
        self.closed = False

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed = True


class FakeLLM:
    """``response_format`` で生成と照合を見分ける差し替え関数。"""

    def __init__(self, generations, findings=None, verify_error=False, findings_seq=None):
        self.generations = list(generations)
        self.findings = findings or []
        #: 照合ごとに返す指摘の列（与えたときは findings より優先・尽きたら findings）。
        self.findings_seq = list(findings_seq or [])
        self.verify_error = verify_error
        self.calls = []

    def __call__(self, messages, response_format, model=None, **_kw):
        self.calls.append({"messages": messages, "format": response_format, "model": model})
        if response_format is schema.ReviewLLMWire:
            if self.verify_error:
                raise RuntimeError("verify down")
            findings = self.findings_seq.pop(0) if self.findings_seq else self.findings
            return schema.ReviewLLMOutput.model_validate({"findings": findings})
        item = self.generations.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, dict):  # 結論の 1 文・鍵の用語つきの出力
            return schema.PlatesLLMOutput.model_validate(item)
        return schema.PlatesLLMOutput.model_validate({"plates": item})

    def kinds(self):
        return ["verify" if c["format"] is schema.ReviewLLMWire else "generate" for c in self.calls]


@pytest.fixture
def env(monkeypatch):
    state = {"session": FakeSession(), "saved": [], "existing": [], "material": sample_material()}

    monkeypatch.setattr(builder, "get_session", lambda: state["session"])
    monkeypatch.setattr(builder, "build_material", lambda session, document_id: state["material"])
    monkeypatch.setattr(store, "list_plates", lambda session, document_id, statuses=None: list(state["existing"]))

    def fake_save(session, document_id, plates, **kwargs):
        state["saved"].append({"document_id": document_id, "plates": plates, **kwargs})
        return [f"id-{i}" for i, _ in enumerate(plates)]

    monkeypatch.setattr(store, "save_candidates", fake_save)
    # このファイルは本体の図の流れを確かめる。「この論文ならではの概念」の図（§21）は
    # test_visual_explainer_concepts.py が確かめるので、ここでは作らない（上限 0）。
    monkeypatch.setattr(builder, "_max_concepts", lambda: 0)
    return state


def _run(fake, **kwargs):
    with patch("core.visual_explainer.builder.generate_text_with_structured_output", fake):
        return builder.build_and_store_plates("doc-1", user_id="u-1", **kwargs)


def _with_pictures(material) -> list[dict]:
    """作り直しに回らない構成（7 枚）: 見本の glance・range + 絵の型 5 枚（舞台は対象の像 apparatus・分かれ道あり）。

    文の箱の型は glance の 1 枚（v4 の上限ちょうど・range は数えない）。
    """
    keep = {"glance", "range"}
    return [d for d in sample_drafts(material) if d["plate_type"] in keep] + picture_drafts(
        material, ("apparatus", "question_fork", "elimination", "peaks", "mix_separate")
    )


QUOTE = "the consistency relations only include b_1, model parameters, skewness, and kurtosis"


def _finding(order, kind="omission"):
    return {"kind": kind, "plate_order": order, "quoted_text": "残る", "source_quote": QUOTE, "suggestion": "直す"}


class TestBuilderFlow:
    def test_saves_without_findings_in_two_calls(self, env):
        fake = FakeLLM([_with_pictures(env["material"])])
        out = _run(fake)
        assert out["status"] == "saved"
        assert out["saved_ids"] == [f"id-{i}" for i in range(7)]
        assert fake.kinds() == ["generate", "verify"]
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert types[0] == "apparatus" and types[-1] == "glance"

    def test_findings_trigger_one_revision_and_reverification(self, env):
        drafts = _with_pictures(env["material"])
        fake = FakeLLM(
            [drafts, drafts],
            findings=[
                _finding(2),
                {"kind": "error", "plate_order": 2, "quoted_text": "x", "source_quote": "not in the paper", "suggestion": ""},
            ],
        )
        out = _run(fake)
        assert out["status"] == "saved"
        assert out["saved_ids"] == [f"id-{i}" for i in range(7)]
        assert out["verification_ran"] is True
        assert out["notice"] == builder.NOTICE_SAVED
        # 生成・照合・指摘による作り直し・再照合（同数なら後の版）。
        assert fake.kinds() == ["generate", "verify", "generate", "verify"]
        revision_text = fake.calls[2]["messages"][-1]["content"]
        assert prompt.REVISE_WITH_FINDINGS_HEADER in revision_text and "前回の図" in revision_text
        saved = env["saved"][0]
        assert saved["created_by"] == "visual_explainer"
        assert saved["source_fingerprint"] == "fp-sample"
        assert saved["language"] == "ja"
        assert saved["verification_ran"] is True
        assert [f["kind"] for f in saved["review_findings"]] == ["omission"]  # 逐語でない指摘は捨てる
        assert [p["order"] for p in saved["plates"]] == list(range(7))
        assert env["session"].committed == 1 and env["session"].closed

    def test_revision_with_more_flagged_plates_is_discarded(self, env):
        first = _with_pictures(env["material"])
        second = [dict(d, title=d["title"] + "（改）") for d in first]
        fake = FakeLLM([first, second], findings_seq=[[_finding(2)], [_finding(1), _finding(3)]])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "verify", "generate", "verify"]
        titles = [p["title"] for p in env["saved"][0]["plates"]]
        assert not any(t.endswith("（改）") for t in titles)
        assert [f["plate_order"] for f in env["saved"][0]["review_findings"]] == [2]

    def test_revision_with_fewer_flagged_plates_is_kept(self, env):
        first = _with_pictures(env["material"])
        second = [dict(d, title=d["title"][:30] + "改") for d in first]
        fake = FakeLLM([first, second], findings_seq=[[_finding(1), _finding(3)], []])
        out = _run(fake)
        assert out["status"] == "saved"
        assert all(p["title"].endswith("改") for p in env["saved"][0]["plates"])
        assert env["saved"][0]["review_findings"] == []

    def test_revision_failure_keeps_first_version(self, env):
        first = _with_pictures(env["material"])
        fake = FakeLLM([first, RuntimeError("down")], findings=[_finding(2)])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "verify", "generate"]
        assert [f["plate_order"] for f in env["saved"][0]["review_findings"]] == [2]

    def test_too_few_pictures_repairs_once(self, env):
        material = env["material"]
        fake = FakeLLM([sample_drafts(material), _with_pictures(material)])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "generate", "verify"]
        repair_text = fake.calls[1]["messages"][-1]["content"]
        assert "絵の型の図が" in repair_text
        # 前回の出力を添えて、当てはまる図だけを直させる（IK-1466）。
        assert "# 前回の出力" in repair_text and '"plate_type"' in repair_text
        assert "文の箱の型" in repair_text  # 見本は文の箱が 5 枚 — 同じ 1 回の作り直しに理由を合流する
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert "apparatus" in types and "elimination" in types

    def test_too_many_text_boxes_repairs_once(self, env):
        material = env["material"]
        boxes = [d for d in sample_drafts(material) if d["plate_type"] in ("chain", "lanes")]
        fake = FakeLLM([_with_pictures(material) + boxes, _with_pictures(material)])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "generate", "verify"]
        repair_text = fake.calls[1]["messages"][-1]["content"]
        assert "文の箱の型" in repair_text and "絵の型の図が" not in repair_text
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert "chain" not in types and "lanes" not in types

    def test_composition_issues_repair_once_and_survive(self, env):
        material = env["material"]
        violating = _with_pictures(material)
        # 舞台を scene にし、同じ絵の型を 3 枚にする（構成の違反 2 種）。
        violating = [d for d in violating if d["plate_type"] not in ("apparatus", "elimination")] + picture_drafts(
            material, ("scene",)
        )
        extra = picture_drafts(material, ("inflow",))[0]
        violating += [dict(extra, title=f"流れ込み {i}") for i in range(3)]
        fake = FakeLLM([violating, violating])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "generate", "verify"]
        repair_text = fake.calls[1]["messages"][-1]["content"]
        assert "同じ絵の型が 1 本に 2 枚を超えて" in repair_text
        assert "舞台（stage）の図が、対象そのものの像になっていませんでした" in repair_text
        assert "絵の型の図が" not in repair_text and "文の箱の型" not in repair_text
        # 作り直しても残る違反では図を落とさない。
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert types.count("inflow") == 3 and "scene" in types

    def test_excess_single_use_type_is_dropped_after_repair(self, env):
        material = env["material"]
        twice = _with_pictures(material) + [dict(picture_drafts(material, ("scale_layers",))[0], title=f"層 {i}")
                                            for i in range(2)]
        twice = [d for d in twice if d["plate_type"] != "elimination"]
        fake = FakeLLM([twice, twice])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "generate", "verify"]
        assert "scale_layers が 1 本に 1 枚を超えて" in fake.calls[1]["messages"][-1]["content"]
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert types.count("scale_layers") == 1
        assert any("scale_layers" in d["reason"] for d in out["dropped"])

    def test_composition_repair_is_taken_when_it_fixes_the_issues(self, env):
        material = env["material"]
        violating = [d for d in _with_pictures(material) if d["plate_type"] != "apparatus"] + picture_drafts(
            material, ("scene",)
        )
        fake = FakeLLM([violating, _with_pictures(material)])
        out = _run(fake)
        assert out["status"] == "saved"
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert types[0] == "apparatus" and "scene" not in types

    def test_too_few_pictures_keeps_first_when_repair_is_worse(self, env):
        material = env["material"]
        one_picture = sample_drafts(material) + picture_drafts(material, ("scene",))
        fake = FakeLLM([one_picture, sample_drafts(material)])
        out = _run(fake)
        assert out["status"] == "saved"
        types = [p["plate_type"] for p in env["saved"][0]["plates"]]
        assert "scene" in types

    def test_at_most_five_llm_calls(self, env):
        material = env["material"]
        fake = FakeLLM(
            [sample_drafts(material), _with_pictures(material), _with_pictures(material)],
            findings=[_finding(2)],
        )
        _run(fake)
        assert fake.kinds() == ["generate", "generate", "verify", "generate", "verify"]
        assert len(fake.calls) == builder.MAX_LLM_CALLS_PER_OPERATION

    def test_findings_plate_count(self):
        assert builder.findings_plate_count([]) == 0
        assert builder.findings_plate_count([_finding(1), _finding(1), _finding(2)]) == 2
        assert builder.findings_plate_count([{"plate_order": None}, _finding(1)]) == 2

    def test_messages_are_user_only(self, env):
        fake = FakeLLM([sample_drafts(env["material"])])
        _run(fake)
        for call in fake.calls:
            assert all(m["role"] == "user" for m in call["messages"])

    def test_skips_without_material(self, env):
        env["material"] = {"has_material": False, "skipped_reason": "no_source_material"}
        fake = FakeLLM([])
        out = _run(fake)
        assert out["status"] == "skipped"
        assert out["notice"] == builder.NOTICE_SKIPPED_NO_MATERIAL
        assert fake.calls == [] and env["saved"] == []
        assert env["session"].closed

    def test_all_dropped_repairs_once_then_fails(self, env):
        bad = [{**d, "source_handles": ["Z1"], "plate_type": "chain"} for d in sample_drafts(env["material"])[1:2]]
        fake = FakeLLM([bad, bad])
        out = _run(fake)
        assert out["status"] == "failed"
        assert out["notice"] == builder.NOTICE_ALL_DROPPED
        assert fake.kinds() == ["generate", "generate"]
        assert env["saved"] == []
        assert out["dropped"] and set(out["dropped"][0]) == {"title", "reason"}
        repair_text = fake.calls[1]["messages"][-1]["content"]
        assert "機械検査で落ちました" in repair_text

    def test_repair_success_uses_three_calls(self, env):
        drafts = sample_drafts(env["material"])
        bad = [{**drafts[1], "caption": "未検証の結果です。"}]
        fake = FakeLLM([bad, drafts[:2] + picture_drafts(env["material"])])
        out = _run(fake)
        assert out["status"] == "saved"
        assert fake.kinds() == ["generate", "generate", "verify"]

    def test_llm_exception_fails_without_saving(self, env):
        fake = FakeLLM([RuntimeError("boom")])
        out = _run(fake)
        assert out["status"] == "failed"
        assert out["notice"] == builder.NOTICE_LLM_FAILED
        assert env["saved"] == [] and env["session"].closed

    def test_verification_failure_still_saves(self, env):
        fake = FakeLLM([sample_drafts(env["material"])], verify_error=True)
        out = _run(fake)
        assert out["status"] == "saved"
        assert out["verification_ran"] is False
        assert out["notice"] == builder.NOTICE_SAVED_WITHOUT_VERIFICATION
        assert env["saved"][0]["verification_ran"] is False
        assert env["saved"][0]["review_findings"] == []

    def test_dismissed_same_type_and_title_is_removed(self, env):
        drafts = sample_drafts(env["material"])
        env["existing"] = [
            {"status": "dismissed", "evidence": {"plate_type": "chain", "title": drafts[1]["title"]}}
        ]
        out = _run(FakeLLM([drafts]))
        plates = env["saved"][0]["plates"]
        assert "chain" not in [p["plate_type"] for p in plates]
        assert [p["order"] for p in plates] == list(range(5))
        assert any(d["title"] == drafts[1]["title"] for d in out["dropped"])

    def test_use_findings_adds_previous_findings(self, env):
        env["existing"] = [
            {
                "status": "candidate",
                "evidence": {"review_findings": [{"kind": "overstatement", "plate_order": 1, "quoted_text": "前回の文言", "source_quote": "", "suggestion": "直し方"}]},
            }
        ]
        fake = FakeLLM([sample_drafts(env["material"])])
        _run(fake, use_findings=True)
        text = fake.calls[0]["messages"][0]["content"]
        assert prompt.PREVIOUS_FINDINGS_HEADER in text and "前回の文言" in text
        fake2 = FakeLLM([sample_drafts(env["material"])])
        _run(fake2, use_findings=False)
        assert "前回の文言" not in fake2.calls[0]["messages"][0]["content"]

    def test_all_reconstructed_adds_no_numeric_rule(self, env):
        env["material"] = tiny_material(reconstructed=True)
        env["material"]["all_equations_reconstructed"] = True
        fake = FakeLLM([[], []])
        _run(fake)
        assert prompt.RULE_NO_NUMERIC_PLATES in fake.calls[0]["messages"][0]["content"]

    def test_model_passed_through(self, env):
        fake = FakeLLM([sample_drafts(env["material"])])
        _run(fake, model="m-x")
        assert {c["model"] for c in fake.calls} == {"m-x"}

    def test_save_failure_rolls_back(self, env, monkeypatch):
        def boom(*_a, **_k):
            raise ValueError("bad spec")

        monkeypatch.setattr(store, "save_candidates", boom)
        out = _run(FakeLLM([sample_drafts(env["material"])]))
        assert out["status"] == "failed"
        assert out["notice"] == builder.NOTICE_SAVE_FAILED
        assert env["session"].rolled_back >= 1 and env["session"].closed

    def test_validation_runs_before_save(self, env, monkeypatch):
        order = []
        real = builder.validate_plates

        def spy(*a, **k):
            order.append("validate")
            return real(*a, **k)

        monkeypatch.setattr(builder, "validate_plates", spy)
        orig_save = store.save_candidates

        def save_spy(*a, **k):
            order.append("save")
            return orig_save(*a, **k)

        monkeypatch.setattr(store, "save_candidates", save_spy)
        _run(FakeLLM([sample_drafts(env["material"])]))
        assert order == ["validate", "save"]


class TestVerify:
    def test_filter_findings(self):
        m = tiny_material()
        plates = [{"order": 0}, {"order": 1}]
        raw = [
            {"kind": "error", "plate_order": 0, "quoted_text": "a", "source_quote": "B depends linearly on A", "suggestion": "s"},
            {"kind": "error", "plate_order": 0, "quoted_text": "a", "source_quote": "invented", "suggestion": ""},
            {"kind": "unsupported", "plate_order": 1, "quoted_text": "b", "source_quote": "", "suggestion": ""},
            {"kind": "omission", "plate_order": 1, "quoted_text": "c", "source_quote": "", "suggestion": ""},
            {"kind": "error", "plate_order": 7, "quoted_text": "d", "source_quote": "B depends linearly on A"},
            {"kind": "score", "plate_order": 0},
        ]
        kept = verify.filter_findings(raw, plates, m)
        assert [(f["kind"], f["plate_order"]) for f in kept] == [("error", 0), ("unsupported", 1)]

    def test_run_verification_failure_returns_empty(self):
        def boom(**_k):
            raise RuntimeError("down")

        findings, ran = verify.run_verification(
            [{"order": 0, "title": "t", "spec": {}}], tiny_material(), document_id="d", user_id="u", structured_fn=boom
        )
        assert (findings, ran) == ([], False)

    def test_run_verification_uses_feature_and_visible_text_only(self):
        seen = {}

        def fake(messages, response_format, model=None):
            from core.llm_usage.context import current_usage_context

            seen["feature"] = getattr(current_usage_context(), "feature", None)
            seen["content"] = messages[0]["content"]
            return schema.ReviewLLMOutput(findings=[])

        plate = {"order": 0, "title": "題", "spec": {"question": "問い"}, "caption": "説明", "narration": "原稿", "notes": [], "flags": {"secret": True}}
        findings, ran = verify.run_verification([plate], tiny_material(), document_id="d", user_id="u", structured_fn=fake)
        assert ran is True and findings == []
        assert seen["feature"] == verify.FEATURE_VERIFY
        assert "問い" in seen["content"] and "secret" not in seen["content"]


def test_revision_that_drops_limits_keeps_the_previous_version(env):
    """照合の指摘による作り直しで限界の図が外れたら、前の版を残す（11 周目）。"""
    material = env["material"]
    scope = {"kind": "scope", "items": [{"target": "", "tag": "outside", "label": "扱っていない範囲", "line": ""}]}
    with_limits = [
        dict(d, section="limits", overlay=scope) if d["plate_type"] == "range" else d for d in _with_pictures(material)
    ]
    without = [d for d in _with_pictures(material)]
    fake = FakeLLM([with_limits, without], findings_seq=[[_finding(1)], []])
    first_sections = [p.get("section") for p in builder.validate_plates(with_limits, material)[0]]
    assert "limits" in first_sections
    out = _run(fake)
    assert out["status"] == "saved"
    sections = [p.get("section") for p in env["saved"][0]["plates"]]
    assert "limits" in sections



def test_revision_that_shows_fewer_plates_to_learners_is_discarded(env):
    """作り直し後の版のほうが学習者に出せる図が少ないなら、前の版を採る（13 周目の収束の保険）。"""
    material = env["material"]
    first = _with_pictures(material)
    second = _with_pictures(material)
    fake = FakeLLM(
        [first, second],
        findings_seq=[[_finding(1)], [_finding(1), _finding(2), _finding(3)]],
    )
    out = _run(fake)
    assert out["status"] == "saved"
    orders = sorted({f["plate_order"] for f in env["saved"][0]["review_findings"]})
    assert orders == [1]


def test_clarity_findings_do_not_reduce_learner_plates(env):
    material = env["material"]
    clarity = dict(_finding(2), kind="clarity", source_quote="")
    fake = FakeLLM([_with_pictures(material), _with_pictures(material)],
                   findings_seq=[[clarity], [_finding(1)]])
    out = _run(fake)
    assert out["status"] == "saved"
    kinds = [f["kind"] for f in env["saved"][0]["review_findings"]]
    assert kinds == ["clarity"]  # error を 1 つ増やす作り直しは採らない


def test_remaining_relation_conflict_is_saved_as_an_error_finding(env):
    """作り直しのあとも relation と原稿が食い違う図は、機械の指摘（error）つきで保存され、学習者には出ない。"""
    material = env["material"]
    plates = _with_pictures(material)
    for d in plates:
        if d["plate_type"] == "peaks":
            d["spec"]["peaks"][0]["relation"] = "baseline"
            d["spec"]["peaks"][1]["relation"] = "shifted_lower"
            d["narration"] = d["narration"] + " 2 つ目の山は大きい側にずれます。"
    fake = FakeLLM([plates, plates, plates])
    out = _run(fake)
    assert out["status"] == "saved"
    machine = [f for f in env["saved"][0]["review_findings"] if f["quoted_text"].startswith(builder.MACHINE_FINDING_PREFIX)]
    assert machine and machine[0]["kind"] == "clarity"


def _section_json(text: str, header: str) -> dict:
    import json

    body = text[text.index(header):]
    start = body.index("```json") + len("```json")
    return json.loads(body[start : body.index("\n```", start)])


CORE = {"core_message": "量 B は量 A から決まる。", "key_terms": ["量 A", "量 B"]}
OLD_NOTE = "結論: 量 B は量 A から決まる。／鍵の用語: 量 A・量 B"


def test_first_repair_carries_the_previous_core_message(env):
    """作り直しの要求に、前回の結論の 1 文と鍵の用語が入る（IK-1506）。"""
    drafts = _with_pictures(env["material"])
    fake = FakeLLM([{**CORE, "plates": drafts[:1]}, {**CORE, "plates": drafts}])
    _run(fake)
    sent = _section_json(fake.calls[1]["messages"][-1]["content"], "# 前回の出力")
    assert {k: sent[k] for k in CORE} == CORE
    assert [p["title"] for p in sent["plates"]] == [drafts[0]["title"]]


def test_full_repair_carries_the_previous_core_message(env):
    drafts = _with_pictures(env["material"])
    broken = [dict(drafts[0], spec={})]
    fake = FakeLLM([{**CORE, "plates": broken}, {**CORE, "plates": drafts}])
    _run(fake)
    text = fake.calls[1]["messages"][-1]["content"]
    assert "すべて機械検査で落ちました" in text
    assert _section_json(text, "# 前回の出力")["key_terms"] == CORE["key_terms"]


def _run_revision(env, second_core):
    """作り直しが 2 回走る列（鍵の用語の検査で 1 回・照合の指摘で 1 回）と、指摘による作り直しの要求。"""
    drafts = _with_pictures(env["material"])
    fake = FakeLLM(
        [{**CORE, "plates": drafts}, {**CORE, "plates": drafts}, {**second_core, "plates": drafts}],
        findings_seq=[[_finding(2)], []],
    )
    _run(fake)
    assert fake.kinds() == ["generate", "generate", "verify", "generate", "verify"]
    sent = _section_json(fake.calls[3]["messages"][-1]["content"], "# 前回の図")
    return sent, env["saved"][0]["plates"]


def test_revision_carries_the_core_once_and_keeps_order_out_of_the_plate(env):
    new = {"core_message": "量 C が決まる。", "key_terms": ["量 C"]}
    sent, saved = _run_revision(env, new)
    assert {k: sent[k] for k in CORE} == CORE
    # 機械が足した notes の行は渡さない（写されると新しい結論と並んで残る）。
    assert not any("結論: " in n for p in sent["plates"] for n in p["plate"]["notes"])
    # order は出力の形に無いキー。図の中に混ぜると写されて出力が丸ごと形に合わなくなる（IK-1511）。
    assert [p["plate_order"] for p in sent["plates"]] == list(range(len(sent["plates"])))
    assert all(set(p["plate"]) <= set(schema.PlateDraftLLMWire.model_fields) for p in sent["plates"])
    assert [n for n in saved[0]["notes"] if n.startswith("結論: ")] == ["結論: 量 C が決まる。／鍵の用語: 量 C"]


def test_revision_without_core_keeps_the_previous_core_note(env):
    _, saved = _run_revision(env, {})
    assert OLD_NOTE in saved[0]["notes"]
