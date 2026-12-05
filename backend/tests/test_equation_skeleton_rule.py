"""規則 ⑦（式の骨格の一致）と CL4（近さは根拠にしない）— shared_library_vision_design.md §4.2・§4.3。

fake session で ``core/library/identity_candidates.py::run_equation_skeleton_rule`` と、
一覧の route の CL4 の既定（近さだけの候補を外す）を見る。DB・LLM・embedding に触らない。

固定するもの:

- 別の論文どうしで骨格が一致した式 → 式のエントリ（``equation``・``cand|eq|...``・仮の名前）+
  同一性リンク候補（``equation``・``skeleton_match``）。evidence にその式自身の記号表と一致の段
- 同じ論文の別の版（取り込み直し）は数えない（CL3）
- 自明な骨格は候補にしない
- 見送り済みの形・既にリンクを持つ式は再提案しない（KR7）
- 復元由来の式は候補にするが、evidence と reason に印を運ぶ
- 上限は別枠で、超過は ``coverage_equations``
- 近さだけで立った旧候補は消さず、一覧の既定から外す（``proximity_only_hidden``）
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.library import identity_candidates as ic  # noqa: E402
from core.library import equation_groups as eg  # noqa: E402
from core.library import schema as library_schema  # noqa: E402

DOC = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
TWIN = "33333333-3333-3333-3333-333333333333"

DENSITY_A = r"\delta(t,x) := \frac{\rho(t,x)-\bar\rho(t)}{\bar\rho(t)}"
DENSITY_B = r"\delta(\tau,\mathbf{r}) \equiv \frac{n(\tau,\mathbf r)-\bar n(\tau)}{\bar n(\tau)}"

RECONSTRUCTED_PAYLOAD = {
    "latex": DENSITY_B,
    "reconstruction": {"status": "reconstructed", "latex": DENSITY_B},
    "source_extraction": {"latex": "garbled text layer"},
}


def _eq(doc, eid, latex, *, label="", defined=None, payload=None):
    return (doc, eid, latex, "", label, list(defined or []), dict(payload or {}))


def _doc(did, title, url=""):
    return (did, title, "", url, "")


class FakeSession:
    def __init__(self, *, equations=(), documents=(), linked=()):
        self.equations = list(equations)
        self.documents = list(documents)
        self.linked = list(linked)
        self.statements: list[str] = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append(sql)
        if sql.lstrip().upper().startswith("UPDATE"):
            rows = []
        elif "FROM documents" in sql:
            rows = self.documents
        elif "knowledge_equations_live" in sql:
            rows = self.equations
        elif "library_entries" in sql:
            rows = []
        elif "FROM element_identity_links" in sql:
            rows = list(self.linked)
        else:
            rows = []
        return _Result(rows)


def _linked(doc, eid, entry_id="e-other", status="candidate", decided_by=None, evidence=None):
    """``_existing_equation_links`` が読む行の形（7 列）。"""
    return (doc, eid, entry_id, status, decided_by, f"link-{doc[:4]}-{eid}", list(evidence or []))


class _Result:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


@pytest.fixture
def env(monkeypatch):
    state: dict = {"entries": [], "links": [], "by_key": {}}

    def _create_entry(**kwargs):
        entry = {
            "id": f"entry-{len(state['entries'])}",
            "review_status": kwargs["review_status"],
            **kwargs,
        }
        state["entries"].append(kwargs)
        state["by_key"][kwargs["candidate_key"]] = entry
        return entry

    monkeypatch.setattr(ic.library_store, "create_entry", _create_entry)
    monkeypatch.setattr(
        ic.library_store, "get_entry_by_candidate_key", lambda key: state["by_key"].get(key)
    )

    def _create_candidate(ref, shared_part_id, **kwargs):
        state["links"].append({"ref": ref, "shared_part_id": shared_part_id, **kwargs})
        return {"id": f"link-{len(state['links'])}", "status": "candidate"}

    monkeypatch.setattr(ic._identity_links, "create_candidate", _create_candidate)
    return state


def _group_key(a, b):
    from core.library import equation_skeleton as es

    digest = min(es.skeleton(a).digest, es.skeleton(b).digest)
    return f"cand|eq|g|{digest}"


def _run(session, limit=10):
    return ic.run_equation_skeleton_rule(session, document_id=DOC, limit=limit, domain_key="cosmo")


class TestSkeletonRule:
    def test_cross_paper_skeleton_match_makes_an_equation_candidate(self, env):
        session = FakeSession(
            equations=[
                _eq(DOC, "eq_tex_1", DENSITY_A, label="2", defined=["\\delta"]),
                _eq(OTHER, "eq_tex_9", DENSITY_B, label="5"),
            ],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        stats = _run(session)
        assert stats["equation_entries_created"] == 1
        assert stats["equation_links_created"] == 2
        entry = env["entries"][0]
        assert entry["entry_type"] == library_schema.ENTRY_TYPE_EQUATION == "equation"
        assert entry["mapping_justification"] == library_schema.JUSTIFICATION_SKELETON
        assert entry["review_status"] == library_schema.REVIEW_STATUS_CANDIDATE
        assert entry["candidate_key"].startswith("cand|eq|")
        # §12.5: 名前は「何を定める式か」から付け、仮であることは body の印で示す。
        assert entry["name"] == "δ を定める式"
        assert entry["body"]["name_provisional"] is True
        assert entry["summary"].startswith(eg.PROVISIONAL_SUMMARY)
        assert "kurtosis" not in entry["name"].lower()
        assert sorted(entry["source_document_ids"]) == sorted([DOC, OTHER])
        for link in env["links"]:
            assert link["ref"].element_type == "equation"
            assert link["mapping_justification"] == library_schema.JUSTIFICATION_SKELETON
            ev = link["evidence"][0]
            assert ev["stage"] == "skeleton"
            assert ev["basis"] == "skeleton"
            assert ev["symbols"]  # その式自身の記号表
            # 相手の論文の記号を自分の行に焼き込まない（KR10）
            own = {row["symbol"] for row in ev["symbols"]}
            if link["ref"].document_id == DOC:
                assert "n" not in own and "\\tau" not in own
            # 骨格の文字列・ハッシュは evidence に出さない（CL6）
            assert "V1" not in str(ev) or all("placeholder" in r for r in ev["symbols"])
            assert "digest" not in ev and "skeleton" not in {k for k in ev if k != "basis"}
        by_doc = {l["ref"].document_id: l for l in env["links"]}
        assert by_doc[DOC]["evidence"][0]["symbols"][1] == {"placeholder": "V2", "symbol": "t"}
        assert by_doc[OTHER]["evidence"][0]["symbols"][1] == {"placeholder": "V2", "symbol": "\\tau"}

    def test_same_paper_reingest_is_not_counted(self, env):
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", DENSITY_A), _eq(TWIN, "eq_blk_3", DENSITY_B)],
            documents=[
                _doc(DOC, "Kurtosis consistency relation in large-scale structure"),
                _doc(TWIN, "Kurtosis consistency relation in large-scale structure"),
            ],
        )
        stats = _run(session)
        assert stats["equation_links_created"] == 0
        assert env["entries"] == []

    def test_trivial_skeleton_is_not_a_candidate(self, env):
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", "x = y"), _eq(OTHER, "eq_2", "a = b")],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        stats = _run(session)
        assert stats["equation_links_created"] == 0
        assert stats["coverage_equations"]["population"] == 0

    def test_different_shapes_are_not_paired(self, env):
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", DENSITY_A), _eq(OTHER, "eq_2", r"w(a) = w_0 + w_a(1-a)")],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        assert _run(session)["equation_links_created"] == 0

    def test_dismissed_shape_is_not_reproposed(self, env):
        from core.library import equation_skeleton as es

        key = _group_key(DENSITY_A, DENSITY_B)
        env["by_key"][key] = {
            "id": "e-old", "review_status": library_schema.REVIEW_STATUS_DISMISSED, "decided_by": "u1",
        }
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", DENSITY_A), _eq(OTHER, "eq_2", DENSITY_B)],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        assert _run(session)["equation_links_created"] == 0
        assert env["links"] == []

    def test_already_linked_equation_is_skipped(self, env):
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", DENSITY_A), _eq(OTHER, "eq_2", DENSITY_B)],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
            linked=[_linked(DOC, "eq_1", status="confirmed", decided_by="u1")],
        )
        assert _run(session)["equation_links_created"] == 0

    def test_existing_entry_gains_the_new_paper(self, env):
        from core.library import equation_skeleton as es

        key = _group_key(DENSITY_A, DENSITY_B)
        env["by_key"][key] = {"id": "e-old", "review_status": library_schema.REVIEW_STATUS_CANDIDATE}
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", DENSITY_A), _eq(OTHER, "eq_2", DENSITY_B)],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
            linked=[_linked(OTHER, "eq_2", entry_id="e-old")],
        )
        stats = _run(session)
        assert stats["equation_entries_created"] == 0
        assert [l["ref"].document_id for l in env["links"]] == [DOC]
        assert env["links"][0]["shared_part_id"] == "e-old"

    def test_reconstructed_equation_carries_the_mark(self, env):
        session = FakeSession(
            equations=[
                _eq(DOC, "eq_1", DENSITY_A),
                _eq(OTHER, "eq_blk_2", DENSITY_B, payload=RECONSTRUCTED_PAYLOAD),
            ],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        _run(session)
        by_doc = {l["ref"].document_id: l for l in env["links"]}
        assert by_doc[OTHER]["evidence"][0]["reconstructed"] is True
        assert ic.EQUATION_RECONSTRUCTED_NOTE in by_doc[OTHER]["reason"]
        assert by_doc[DOC]["evidence"][0]["reconstructed"] is False

    def test_limit_is_reported(self, env):
        session = FakeSession(
            equations=[_eq(DOC, "eq_1", DENSITY_A), _eq(OTHER, "eq_2", DENSITY_B)],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        stats = _run(session, limit=0)
        assert stats["equation_links_created"] == 0
        assert stats["coverage_equations"]["population"] == 1
        assert "equation_candidate_limit_is_zero" in stats["coverage_equations"]["reasons"]

    def test_numbers_that_differ_are_said(self, env):
        session = FakeSession(
            equations=[
                _eq(DOC, "eq_1", r"\omega_b = \Omega_b h^2 + \frac{a}{b} = 0.0223"),
                _eq(OTHER, "eq_2", r"\omega_c = \Omega_c k^2 + \frac{p}{q} = 0.12"),
            ],
            documents=[_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")],
        )
        _run(session)
        assert env["links"]
        for link in env["links"]:
            assert link["evidence"][0]["numbers_match"] is False
            assert ic.EQUATION_NUMBERS_DIFFER_NOTE in link["reason"]


class TestProximityOnlyPredicate:
    def test_vector_only_candidate_is_proximity_only(self):
        entry = {"review_status": "candidate", "mapping_justification": "vector_similarity"}
        assert library_schema.is_proximity_only_candidate(entry)
        assert library_schema.is_proximity_only_candidate(
            entry, [{"mapping_justification": "vector_similarity"}]
        )

    def test_any_shape_link_keeps_the_candidate(self):
        entry = {"review_status": "candidate", "mapping_justification": "vector_similarity"}
        assert not library_schema.is_proximity_only_candidate(
            entry, [{"mapping_justification": "skeleton_match"}]
        )

    def test_decided_entries_are_never_hidden(self):
        for status in ("confirmed", "dismissed"):
            entry = {"review_status": status, "mapping_justification": "vector_similarity"}
            assert not library_schema.is_proximity_only_candidate(entry)

    def test_fact_has_no_numbers(self):
        assert not any(ch.isdigit() for ch in library_schema.PROXIMITY_ONLY_HIDDEN_FACT)


class TestRouteDefaults:
    """一覧の既定は近さだけの候補を外し、外した事実を真偽値と事実文で返す（行は消さない）。"""

    def _entries(self):
        return [
            {"id": "e1", "name": "近さだけ", "review_status": "candidate",
             "mapping_justification": "vector_similarity", "domain_key": "unassigned",
             "entry_type": "theory", "source_document_ids": []},
            {"id": "e2", "name": "形の一致", "review_status": "candidate",
             "mapping_justification": "skeleton_match", "domain_key": "unassigned",
             "entry_type": "equation", "source_document_ids": []},
        ]

    def _patch(self, monkeypatch):
        from api.routes import library as route

        monkeypatch.setattr(route.library_store, "list_entries", lambda **kw: self._entries())
        monkeypatch.setattr(route, "_apply_candidate_visibility", lambda entries, uid: (entries, 0))
        monkeypatch.setattr(route, "_display_entries", lambda entries: list(entries))
        return route

    def test_list_entries_hides_proximity_only_by_default(self, monkeypatch):
        route = self._patch(monkeypatch)
        out = route.list_entries(
            domain_key=None, entry_type=None, q=None, include_retired=False,
            include_candidates=True, include_proximity_only=False, current_user={"id": "u"},
        )
        assert [e["id"] for e in out["entries"]] == ["e2"]
        assert out["proximity_only_hidden"] is True
        assert library_schema.PROXIMITY_ONLY_HIDDEN_FACT in out["facts"]

    def test_list_entries_can_include_proximity_only(self, monkeypatch):
        route = self._patch(monkeypatch)
        out = route.list_entries(
            domain_key=None, entry_type=None, q=None, include_retired=False,
            include_candidates=True, include_proximity_only=True, current_user={"id": "u"},
        )
        assert [e["id"] for e in out["entries"]] == ["e1", "e2"]
        assert out["proximity_only_hidden"] is False


CPL_A = r"w(a) = w_0 + w_a(1-a)"
CPL_PHI = r"w_\phi(a) = w_0+w_a(1-a)\,."
HS_A = r"f(R) = -m^2\frac{c_1(R/m^2)^n}{1+c_2(R/m^2)^n},"
HS_B = r"f(R) = -m^2 \frac{c_1\left(-R/m^2\right)^n} {c_2\left(-R/m^2\right)^n + 1},"
PS_A = r"\langle \delta_g(\mathbf k)\delta_g(\mathbf k')\rangle = (2\pi)^3 \delta_D(\mathbf k+\mathbf k') P_g(\mathbf k)"
PS_B = r"\Braket{\tilde\delta_L(\bm k)\tilde\delta_L(\bm k')}_c = (2\pi)^3 \delta_D(\bm k + \bm k') P_L(\bm k) + Q"
DOCS = [_doc(DOC, "Paper one about kurtosis"), _doc(OTHER, "Another unrelated paper")]


class TestMatchTiers:
    """§12.4: 段つきの照合。段は evidence の match_tier と reason で言い分ける。"""

    def _tiers(self, env):
        return [l["evidence"][0]["match_tier"] for l in env["links"]]

    def test_symbol_unit_tier(self, env):
        _run(FakeSession(equations=[_eq(DOC, "e1", CPL_PHI), _eq(OTHER, "e2", CPL_A)], documents=DOCS))
        assert set(self._tiers(env)) == {library_schema.MATCH_TIER_SYMBOL_UNIT}
        key = env["entries"][0]["candidate_key"]
        assert key.startswith("cand|eq|g|")  # §12.5: 段ではなく式の集まりで 1 行
        assert env["entries"][0]["mapping_justification"] == library_schema.JUSTIFICATION_SKELETON
        for link in env["links"]:
            assert link["reason"].startswith(
                library_schema.EQUATION_MATCH_TIER_REASONS[library_schema.MATCH_TIER_SYMBOL_UNIT]
            )

    def test_sign_insensitive_tier_is_said_weakly(self, env):
        _run(FakeSession(equations=[_eq(DOC, "e1", HS_A), _eq(OTHER, "e2", HS_B)], documents=DOCS))
        assert set(self._tiers(env)) == {library_schema.MATCH_TIER_SIGN_INSENSITIVE}
        assert "分かりません" in env["links"][0]["reason"]

    def test_exact_form_when_symbols_and_numbers_agree(self, env):
        _run(FakeSession(equations=[_eq(DOC, "e1", CPL_A), _eq(OTHER, "e2", CPL_A + ".")], documents=DOCS))
        assert set(self._tiers(env)) == {library_schema.MATCH_TIER_EXACT_FORM}

    def test_subexpression_tier_carries_only_the_own_side(self, env):
        _run(FakeSession(equations=[_eq(DOC, "e1", PS_A), _eq(OTHER, "e2", PS_B)], documents=DOCS))
        assert set(self._tiers(env)) == {library_schema.MATCH_TIER_SUBEXPRESSION}
        entry = env["entries"][0]
        assert entry["candidate_key"].startswith("cand|eq|g|")
        assert entry["name"].endswith("を定める式の一部")
        assert " ^ " not in entry["name"]  # 字句を区切った LaTeX を名前に入れない
        assert "$" in entry["summary"]
        by_doc = {l["ref"].document_id: l["evidence"][0] for l in env["links"]}
        assert "P_{g}" in by_doc[DOC]["subexpression"] and "P_{L}" not in by_doc[DOC]["subexpression"]
        assert "P_{L}" in by_doc[OTHER]["subexpression"]
        mine = {row["symbol"] for row in by_doc[DOC]["symbols"]}
        assert "P_{L}" not in mine  # 相手の論文の記号を自分の行に焼き込まない（KR10）
        assert "式全体が同じとは限りません" in env["links"][0]["reason"]

    def test_one_subexpression_per_equation(self, env):
        _run(FakeSession(equations=[_eq(DOC, "e1", PS_A), _eq(OTHER, "e2", PS_B)], documents=DOCS))
        assert len(env["entries"]) == 1
        assert len([l for l in env["links"] if l["ref"].document_id == DOC]) == 1

    def test_subexpression_can_be_switched_off(self, env, monkeypatch):
        monkeypatch.setattr(ic, "EQUATION_SUBEXPRESSION_ENABLED", False)
        stats = _run(FakeSession(equations=[_eq(DOC, "e1", PS_A), _eq(OTHER, "e2", PS_B)], documents=DOCS))
        assert stats["equation_links_created"] == 0


class TestTierVocabulary:
    def test_every_tier_has_a_label_and_a_reason_without_numbers(self):
        for tier in library_schema.EQUATION_MATCH_TIERS:
            assert library_schema.EQUATION_MATCH_TIER_LABELS[tier]
            reason = library_schema.EQUATION_MATCH_TIER_REASONS[tier]
            assert reason and not any(ch.isdigit() for ch in reason)

    def test_key_rejects_unknown_tier(self):
        with pytest.raises(ValueError):
            library_schema.build_equation_candidate_key("abc", "made_up")
