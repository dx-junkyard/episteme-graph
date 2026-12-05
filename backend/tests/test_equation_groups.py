"""式の候補の r10（shared_library_vision_design.md §12.5）— 集まりでまとめる・一般形を外す・旧行の整理。

DB・LLM に触らない。導出は純関数 ``equation_groups.derive_equation_groups`` を直接、DB 側の
整理（``retire_unproduced`` / ``revive_*``）は SQL を記録する fake session で見る。
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.library import equation_groups as eg  # noqa: E402
from core.library import equation_skeleton as es  # noqa: E402
from core.library import identity_candidates as ic  # noqa: E402
from core.library import schema as library_schema  # noqa: E402

KURT_TEX = "d-kurt-tex"
KURT_ABS = "d-kurt-abs"
BOX = "d-box"
HORN = "d-horn"
MITI = "d-miti"
MERC = "d-merc"
FOG = "d-fog"
CUT = "d-cut"
SIM = "d-sim"
RSD = "d-rsd"

PS_KURT = r"\Braket{\tilde{\delta}_{\rm L}({\bm{k}})\tilde{\delta}_{\rm L}({\bm{k}}^\prime)}_c =(2\pi)^3\delta_{\rm D} ({\bm{k}}+{\bm{k}}^\prime)P_{\rm L}(k)"
PS_BOX = r"\left\langle \delta(\vec{k})\,\delta^*(\vec{k}')\right\rangle = (2\pi)^3 \delta_D(\vec{k}-\vec{k}') P(k)"
PS_HORN = r"\expval{\delta(\vb{k})\delta^*(\vb{k'})} = (2\pi)^3 \delta^{(3)}(\vb k - \vb k') P_\text{m}(k),"
CPL = r"w(a) = w_0 + w_a(1-a)"
CPL_PHI = r"w_\phi(a) = w_0+w_a(1-a)\,."
B1W = r"R_\delta = \frac{\langle b_1^L(M) W(M)\rangle}{\langle W(M)\rangle} \langle b_1^L(M) W(M) \rangle"
GAMMA = r"X = \langle \gamma_{q}^{\lambda}(\tau)\gamma_{q'}^{\lambda'}(\tau) \rangle + Y Z"
POLY_SIM = r"P_F^{\rm st}(k,\mu) = P_{\rm shot}\,(a_0 + a_2\mu^2 + a_4\mu^4) + Q(k)"
POLY_RSD = r"P_{gg}^{\rm stoch}(k,z) = \frac{1}{\bar n}\left( k^4 (a_{1,2} + a_{2,2}\mu^2 + a_{3,2}\mu^4)\right) + S"
KIN_A = r"\alpha_K = 2X(K_X + 2X K_{XX} - 2G_{3\phi} - 2X G_{3\phi X})"
KIN_B = r"H^2 M^2 \alpha_K = 2\bar X(G_{2X} + 2\bar X G_{2XX} - 2G_{3\phi} - 2\bar X G_{3\phi X})"
DECOMP_A = r"P_\mathrm{m}(k) = P_\mathrm{m}^{(\Lambda)}(k) + P_\mathrm{m}^{(B)}(k)"
DECOMP_B = r"P_{\rm lin}(k) = P_{\rm nw}(k) + P_{\rm w}(k)\,,"

DOCS = {
    KURT_TEX: {"title": "Kurtosis consistency relation in large-scale structure", "source_url": "https://arxiv.org/src/2407.01221"},
    KURT_ABS: {"title": "Kurtosis consistency relation in large-scale structure", "source_url": "https://arxiv.org/abs/2407.01221"},
    BOX: {"title": "The box within the Universe"},
    HORN: {"title": "Horndeski Gravity as an Effective Dark Energy Fluid"},
    MITI: {"title": "Mitigating prior-volume effects in galaxy clustering"},
    MERC: {"title": "Mercury (Hg): a relativistic N-body simulation"},
    FOG: {"title": "Can Fingers of God be Resummed?"},
    CUT: {"title": "Inhomogeneous Cutoff Regularization of Loops"},
    SIM: {"title": "Simulation-Based Priors and BAO Shifts"},
    RSD: {"title": "The Redshift-Space Galaxy Power Spectrum at Two-Loop Order"},
}


def _eq(doc, eid, latex, defined=None):
    return ic._equation_row((doc, eid, latex, "", "", list(defined or []), {}))


def _derive(eqs):
    paper_of = eg.paper_keys(DOCS, ic.same_paper)

    def subs(eq):
        if "subs" not in eq:
            eq["subs"] = es.subexpressions(eq["latex"], eq["plain_text"])
        return eq["subs"]

    return eg.derive_equation_groups(
        eqs, paper_of=paper_of, subexpressions_of=subs, is_substantial=es.is_substantial,
        readable=es.readable_symbol,
    )


def _papers(group):
    return sorted({eq["document_id"] for eq, _m, _f in group.members})


class TestGenericForms:
    def test_coefficient_polynomials_are_generic(self):
        groups = _derive([_eq(SIM, "s1", POLY_SIM), _eq(RSD, "r1", POLY_RSD)])
        assert groups == []

    def test_expectation_of_two_function_values_is_generic(self):
        groups = _derive([_eq(FOG, "f1", B1W), _eq(CUT, "c1", GAMMA)])
        assert groups == []

    def test_generic_decomposition_is_not_a_whole_match(self):
        assert es.is_generic_equation(DECOMP_A) and es.is_generic_equation(DECOMP_B)
        assert _derive([_eq(HORN, "h1", DECOMP_A), _eq(BOX, "b1", DECOMP_B)]) == []

    def test_cpl_and_the_kinetic_coefficient_are_not_generic(self):
        assert not es.is_generic_equation(CPL)
        groups = _derive([_eq(HORN, "h1", KIN_A), _eq(MERC, "m1", KIN_B)])
        assert len(groups) == 1

    def test_report_says_generic_forms_were_skipped(self):
        _subs, skipped = es.subexpressions_with_report(POLY_SIM)
        assert skipped is True


class TestGrouping:
    def test_two_point_definitions_become_one_group(self):
        groups = _derive([
            _eq(KURT_TEX, "k1", PS_KURT, defined=[{"symbol": r"P_{\rm L}(k)"}]),
            _eq(BOX, "b1", PS_BOX),
            _eq(HORN, "h1", PS_HORN, defined=[{"symbol": r"P_\text{m}(k)"}]),
        ])
        assert len(groups) == 1
        assert _papers(groups[0]) == sorted([KURT_TEX, BOX, HORN])
        tiers = {eq["document_id"]: m.tier for eq, m, _f in groups[0].members}
        # 箱と Horndeski は式全体が同じ形・Kurtosis は右辺の部分式で同じ集まりに入る。
        assert tiers[KURT_TEX] == library_schema.MATCH_TIER_SUBEXPRESSION

    def test_one_equation_per_paper_including_other_versions(self):
        groups = _derive([
            _eq(KURT_TEX, "k1", PS_KURT),
            _eq(KURT_ABS, "k1", PS_KURT),
            _eq(BOX, "b1", PS_BOX),
        ])
        assert len(groups) == 1
        docs = _papers(groups[0])
        assert len(docs) == 2 and BOX in docs
        assert len({d for d in docs if d.startswith("d-kurt")}) == 1

    def test_same_paper_alone_is_not_a_group(self):
        assert _derive([_eq(KURT_TEX, "k1", PS_KURT), _eq(KURT_ABS, "k1", PS_KURT)]) == []

    def test_whole_tiers_join_in_one_group(self):
        groups = _derive([_eq(MITI, "m1", CPL), _eq(HORN, "h1", CPL + "."), _eq(MERC, "c1", CPL_PHI)])
        assert len(groups) == 1
        tiers = {eq["document_id"]: m.tier for eq, m, _f in groups[0].members}
        assert tiers[MERC] == library_schema.MATCH_TIER_SYMBOL_UNIT

    def test_order_does_not_matter(self):
        eqs = [
            _eq(KURT_TEX, "k1", PS_KURT), _eq(BOX, "b1", PS_BOX), _eq(HORN, "h1", PS_HORN),
            _eq(MITI, "m1", CPL), _eq(HORN, "h2", CPL), _eq(MERC, "c1", CPL_PHI),
        ]
        first = [(g.key, _papers(g), g.name) for g in _derive([dict(e) for e in eqs])]
        rng = random.Random(7)
        for _ in range(5):
            shuffled = [dict(e) for e in eqs]
            rng.shuffle(shuffled)
            assert [(g.key, _papers(g), g.name) for g in _derive(shuffled)] == first

    def test_key_is_in_the_group_namespace(self):
        groups = _derive([_eq(MITI, "m1", CPL), _eq(HORN, "h1", CPL)])
        assert groups[0].key.startswith("cand|eq|g|")


class TestNames:
    def test_name_comes_from_the_defined_symbol(self):
        groups = _derive([
            _eq(MITI, "m1", CPL, defined=[{"symbol": "w(a)"}]), _eq(HORN, "h1", CPL),
        ])
        assert groups[0].name == "w(a) を定める式"

    def test_name_has_no_spaced_latex(self):
        groups = _derive([_eq(KURT_TEX, "k1", PS_KURT), _eq(BOX, "b1", PS_BOX)])
        name = groups[0].name
        assert " ^ " not in name and "\\" not in name and "{" not in name
        assert name.endswith("を定める式の一部")

    def test_summary_carries_the_formula_and_the_provisional_note(self):
        groups = _derive([_eq(MITI, "m1", CPL), _eq(HORN, "h1", CPL)])
        assert groups[0].summary.startswith(eg.PROVISIONAL_SUMMARY)
        assert "$" in groups[0].summary

    def test_readable_symbol(self):
        assert es.readable_symbol(r"\mathrm{SNR}_a") == "SNR_a"
        assert es.readable_symbol(r"d s ^ { 2 }") == "ds²"
        assert es.readable_symbol(r"P_\text{m}(k)") == "P_m(k)"


class _Recorder:
    def __init__(self, entries=(), links=()):
        self.entries = list(entries)
        self.links = list(links)
        self.updates: list[tuple[str, dict]] = []

    def execute(self, statement, params=None):
        sql = str(statement)
        if sql.lstrip().upper().startswith("UPDATE"):
            self.updates.append((sql, dict(params or {})))
            return _Rows([])
        if "FROM library_entries" in sql:
            return _Rows(self.entries)
        if "FROM element_identity_links" in sql:
            return _Rows(self.links)
        return _Rows([])


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return list(self._rows)


class TestRetireAndRevive:
    def _groups(self):
        return _derive([_eq(MITI, "m1", CPL), _eq(HORN, "h1", CPL)])

    def test_unproduced_machine_candidates_are_retired_without_delete(self):
        groups = self._groups()
        session = _Recorder(
            entries=[("old-entry", "cand|eq|subexpression|abc"), ("kept", groups[0].key)],
            links=[
                ("l-old", "cand|eq|subexpression|abc", "d-x", "eq_9"),
                ("l-kept", groups[0].key, MITI, "m1"),
            ],
        )
        out = eg.retire_unproduced(session, groups)
        assert out == {"entries_retired": True, "links_retired": True}
        entry_update = [u for u in session.updates if "library_entries" in u[0]][0]
        assert entry_update[1]["ids"] == ["old-entry"]
        assert entry_update[1]["note"] == eg.MACHINE_RETIRED_NOTE
        link_update = [u for u in session.updates if "element_identity_links" in u[0]][0]
        assert link_update[1]["ids"] == ["l-old"]
        assert all("DELETE" not in u[0].upper() for u in session.updates)

    def test_retire_only_touches_undecided_rows(self):
        source = (BACKEND / "core" / "library" / "equation_groups.py").read_text(encoding="utf-8")
        body = source[source.index("def retire_unproduced"):source.index("def _machine_mark_json")]
        assert body.count("decided_by IS NULL") >= 4
        assert "l.decided_by IS NOT NULL" in body  # 人が判断したリンクを持つエントリは倒さない

    def test_machine_marks_are_distinct_from_human_decisions(self):
        machine = {"review_status": "dismissed", "decided_by": None, "review_note": eg.MACHINE_RETIRED_NOTE}
        human = {"review_status": "dismissed", "decided_by": "u1", "review_note": "別の式です"}
        assert eg.is_machine_retired_entry(machine)
        assert not eg.is_machine_retired_entry(human)
        link = {"status": "rejected", "decided_by": None, "evidence": [{"basis": eg.MACHINE_RETIRED_BASIS}]}
        assert eg.is_machine_retired_link(link)
        assert not eg.is_machine_retired_link({**link, "decided_by": "u1"})

    def test_machine_retired_entry_is_revived_when_produced_again(self, monkeypatch):
        groups = self._groups()
        retired = {
            "id": "e-old", "review_status": "dismissed", "decided_by": None,
            "review_note": eg.MACHINE_RETIRED_NOTE,
        }
        monkeypatch.setattr(ic.library_store, "get_entry_by_candidate_key", lambda key: retired if key == groups[0].key else None)
        monkeypatch.setattr(ic._identity_links, "create_candidate", lambda *a, **k: {"id": "l", "status": "candidate"})
        revived: list[str] = []
        monkeypatch.setattr(eg, "revive_entry", lambda session, entry_id: revived.append(entry_id))
        monkeypatch.setattr(ic, "derive_corpus_equation_groups", lambda session: (groups, False))
        ic.run_equation_skeleton_rule(_Recorder(), document_id=MITI, limit=10)
        assert revived == ["e-old"]

    def test_human_dismissed_entry_is_not_reproposed(self, monkeypatch):
        groups = self._groups()
        human = {"id": "e-h", "review_status": "dismissed", "decided_by": "u1", "review_note": "x"}
        monkeypatch.setattr(ic.library_store, "get_entry_by_candidate_key", lambda key: human)
        created: list = []
        monkeypatch.setattr(ic._identity_links, "create_candidate", lambda *a, **k: created.append(a) or {})
        monkeypatch.setattr(ic, "derive_corpus_equation_groups", lambda session: (groups, False))
        stats = ic.run_equation_skeleton_rule(_Recorder(), document_id=MITI, limit=10)
        assert created == [] and stats["equation_links_created"] == 0

    def test_rules_version_is_r10(self):
        assert ic.IDENTITY_RULES_VERSION == "r10-equation-groups"
        assert eg.EQUATION_GROUP_RULE_VERSION == "r10"
