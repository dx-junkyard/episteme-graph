"""検索語の供給の是正（論文レーダー設計書 §27・IK-1370〜1373）。

1. 題名の文書の種類の語（``A Short Review of …`` / ``Zakopane lectures on …``）を句にしない
2. 所有格の名前（``Einstein's smooth continuum``）・ダッシュで割れた複合名の断片を 1 語の固有名にしない
3. 地図の概念は英語の検索語（``search_terms`` / 英語のラベル / 括弧内の英語）だけを供給し、
   英語の検索語を持たない概念は事実文で言う
4. arXiv への接続の失敗の直後は、同じ操作の流れで次の呼び出しを出さない
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core import atlas  # noqa: E402
from core import atlas_generator  # noqa: E402
from core.paper_discovery import arxiv_client, radar, vocab  # noqa: E402

# 実物（uxsim/runs/lqg_loop/r1/seed_review.json・2104.04394 の arXiv 要旨）。
LQG_REVIEW_TITLE = "A Short Review of Loop Quantum Gravity"
LQG_REVIEW_SUMMARY = (
    "An outstanding open issue in our quest for physics beyond Einstein is the unification of "
    "general relativity (GR) and quantum physics. Loop quantum gravity (LQG) is a leading "
    "approach toward this goal. At its heart is the central lesson of GR: Gravity is a "
    "manifestation of spacetime geometry. Thus, the approach emphasizes the quantum nature of "
    "geometry and focuses on its implications in extreme regimes -- near the big bang and "
    "inside black holes -- where Einstein's smooth continuum breaks down. We present a brief "
    "overview of the main ideas underlying LQG and highlight a few recent advances. This report "
    "is addressed to non-experts."
)
# 実物の中心命題は日本語（paper_skeleton の問い・目的）。英語の句は無い。
LQG_REVIEW_THESIS = (
    "重力は時空幾何の現れであるという一般相対論の教訓から出発して、幾何の量子的性質をどう定式化するか。"
)


def _texts(pairs):
    return [text for text, _source in pairs]


# ---------------------------------------------------------------------------
# 1. 文書の種類の語
# ---------------------------------------------------------------------------


class TestDocumentGenreWords:
    def test_lqg_review_seed_does_not_supply_short_review_or_einstein(self):
        texts = _texts(
            radar.title_thesis_keyphrases(
                LQG_REVIEW_TITLE, LQG_REVIEW_THESIS, summary=LQG_REVIEW_SUMMARY
            )
        )
        assert "Loop Quantum Gravity" in texts
        assert "Short Review" not in texts
        assert "Einstein" not in texts
        assert all("review" not in t.casefold() for t in texts)

    def test_lectures_title_keeps_the_subject_only(self):
        texts = _texts(radar.title_thesis_keyphrases("Zakopane lectures on loop gravity", ""))
        assert "loop gravity" in texts
        assert all("lectures" not in t.casefold() for t in texts)

    @pytest.mark.parametrize(
        "phrase",
        ["Short Review", "Lecture Notes", "Brief Overview", "Status Report", "review", "Lectures"],
    )
    def test_genre_only_phrases_are_not_quality_keyphrases(self, phrase):
        assert radar.is_document_genre_phrase(phrase)
        assert not radar.is_quality_keyphrase(phrase)

    @pytest.mark.parametrize(
        "phrase",
        ["Galaxy Surveys", "summary statistics", "Loop Quantum Gravity", "status quo bias"],
    )
    def test_subject_phrases_are_kept(self, phrase):
        # survey / summary / status は分野の主題語になり得るので区切りにしない。
        assert not radar.is_document_genre_phrase(phrase)
        assert radar.is_quality_keyphrase(phrase)


# ---------------------------------------------------------------------------
# 2. 1 語の固有名
# ---------------------------------------------------------------------------


class TestProperNounOccurrences:
    def test_possessive_occurrence_is_not_counted(self):
        assert radar.proper_noun_keyphrases(["where Einstein's smooth continuum breaks"]) == []

    def test_non_possessive_occurrence_still_counts(self):
        assert radar.proper_noun_keyphrases(["models of Horndeski are compared"]) == ["Horndeski"]

    def test_en_dash_compound_name_is_kept_whole(self):
        # ``Press–Schechter`` の ``Press`` / ``Schechter`` を 1 語の検索語にしない。
        text = "この分布を全密度場の極限として Press–Schechter の枠組みに通す"
        assert radar.strip_tex_for_phrases(text).count("Press-Schechter") == 1
        assert radar.proper_noun_keyphrases([radar.strip_tex_for_phrases(text)]) == []

    def test_name_before_japanese_suffix_is_kept(self):
        # ``Euclid 型`` の ``型`` は接尾辞で、文字だけでは名詞と見分けられない（落とさない）。
        assert radar.proper_noun_keyphrases(["予測では Euclid 型で約2σ と見積もる"]) == ["Euclid"]


# ---------------------------------------------------------------------------
# 3. 地図の概念の英語の検索語
# ---------------------------------------------------------------------------


class TestAtlasSearchTerms:
    @pytest.mark.parametrize(
        "label, expected",
        [
            ("ホロノミー", []),
            ("密度化三脚場（densitized triad）", ["densitized triad"]),
            ("インタートワイナー（節点の SU(2) 不変テンソル）", []),
            ("EPRL 模型", []),
            ("LOST 定理", []),
            ("Spin network", ["Spin network"]),
            ("有効ダイナミクス（修正フリードマン方程式）", []),
        ],
    )
    def test_label_english_terms(self, label, expected):
        assert atlas.label_english_terms(label) == expected

    def test_concept_search_terms_prefers_explicit_terms(self):
        concept = atlas.SkeletonConcept(
            id="spin_network",
            label="スピンネットワーク",
            search_terms=("spin network", "スピン", "spin networks"),
        )
        assert atlas.concept_search_terms(concept) == ["spin network", "spin networks"]

    def test_parse_and_serialize_round_trip(self):
        data = {
            "cartridge": "x",
            "generated_by": "t",
            "regions": [
                {
                    "id": "r1",
                    "label": "領域",
                    "concepts": [
                        {"id": "c1", "label": "ホロノミー", "search_terms": ["holonomy"]},
                        {"id": "c2", "label": "フラックス"},
                    ],
                }
            ],
        }
        skeleton = atlas.parse_skeleton(data)
        assert skeleton.regions[0].concepts[0].search_terms == ("holonomy",)
        out = atlas.skeleton_to_dict(skeleton)
        out = out.get("atlas_skeleton", out)
        concepts = out["regions"][0]["concepts"]
        assert atlas.parse_skeleton(atlas.skeleton_to_dict(skeleton)) == skeleton
        assert concepts[0]["search_terms"] == ["holonomy"]
        # 空のときはキーを書かない（既存の凍結版のバイト列を変えない）。
        assert "search_terms" not in concepts[1]

    def test_parse_rejects_non_list(self):
        with pytest.raises(atlas.SkeletonParseError):
            atlas.parse_skeleton(
                {"regions": [{"id": "r", "concepts": [{"id": "c", "search_terms": "holonomy"}]}]}
            )

    def test_learner_view_does_not_expose_search_terms(self):
        skeleton = atlas.AtlasSkeleton(
            cartridge="x",
            status=atlas.STATUS_FROZEN,
            version="1",
            reviewed_by=("t",),
            regions=(
                atlas.SkeletonRegion(
                    id="r",
                    label="領域",
                    concepts=(
                        atlas.SkeletonConcept(id="c", label="ホロノミー", search_terms=("holonomy",)),
                    ),
                ),
            ),
        )
        view = atlas.learner_view(skeleton)
        assert "search_terms" not in view["regions"][0]["concepts"][0]

    def test_validator_warns_on_unusable_terms(self):
        skeleton = atlas.AtlasSkeleton(
            cartridge="x",
            generated_by="t",
            regions=(
                atlas.SkeletonRegion(
                    id="r",
                    label="領域",
                    concepts=(
                        atlas.SkeletonConcept(id="c", label="ホロノミー", search_terms=("ホロノミー",)),
                    ),
                ),
            ),
        )
        report = atlas.validate_skeleton(skeleton)
        assert report.ok
        assert any("search_terms" in w for w in report.warnings)

    def test_generator_keeps_english_terms_only_as_draft_candidates(self):
        generated = atlas_generator.GeneratedSkeleton(
            regions=[
                atlas_generator.GeneratedRegion(
                    id="r", label="領域", x=0.1, y=0.1, w=0.3, h=0.3,
                    concepts=[
                        atlas_generator.GeneratedConcept(
                            id="holonomy", label="ホロノミー", x=0.5, y=0.5,
                            search_terms=["holonomy", "ホロノミー", "holonomy"],
                        )
                    ],
                )
            ]
        )
        prompt = atlas_generator.build_generation_prompt_from_meta(name="分野")
        assert "search_terms" in prompt
        skeleton = atlas_generator.normalize_generated(generated, cartridge_id="x", generated_by="t")
        concept = skeleton.regions[0].concepts[0]
        assert concept.search_terms == ("holonomy",)
        assert skeleton.status == atlas.STATUS_DRAFT


def _skeleton_with(*concepts):
    return atlas.AtlasSkeleton(
        cartridge="lqg",
        status=atlas.STATUS_FROZEN,
        version="2026.1",
        reviewed_by=("t",),
        regions=(atlas.SkeletonRegion(id="r", label="量子幾何", concepts=tuple(concepts)),),
    )


class TestVocabSupply:
    @pytest.fixture
    def patched(self, monkeypatch):
        from core import atlas_store
        from core.atlas_vectors import store as av_store

        state = {
            "skeleton": _skeleton_with(
                atlas.SkeletonConcept(id="holonomy", label="ホロノミー"),
                atlas.SkeletonConcept(id="triad", label="密度化三脚場（densitized triad）"),
                atlas.SkeletonConcept(id="spin_network", label="スピンネットワーク",
                                      search_terms=("spin network",)),
                atlas.SkeletonConcept(id="area", label="面積演算子"),
            ),
            "aliases": {"area": ["area operator"]},
        }
        monkeypatch.setattr(
            atlas_store, "load_learner_skeleton", lambda key, session=None: state["skeleton"]
        )
        monkeypatch.setattr(
            av_store, "confirmed_aliases_by_node", lambda session, key: state["aliases"]
        )
        monkeypatch.setattr(vocab, "_cartridge_phrases", lambda key: ["ループ量子重力", "LQG"])
        monkeypatch.setattr(vocab, "_component_phrases", lambda session, key: [])
        return state

    def test_skeleton_supplies_english_terms_only(self, patched):
        assert vocab._skeleton_phrases(None, "lqg") == ["densitized triad", "spin network"]

    def test_candidates_never_contain_text_without_ascii_letters(self, patched):
        texts = [c["text"] for c in vocab.keyphrase_candidates(None, "lqg")]
        assert texts == ["densitized triad", "spin network", "LQG", "area operator"]
        assert all(vocab._has_ascii_letter(t) for t in texts)

    def test_missing_english_excludes_concepts_with_english_aliases(self, patched):
        assert vocab.skeleton_concepts_missing_english(None, "lqg") == ["ホロノミー"]

    def test_missing_english_note_has_no_counts(self):
        labels = [f"概念{chr(0x4e00 + i)}" for i in range(10)]
        note = vocab.missing_english_note(labels)
        assert note.startswith(vocab.NOTE_MISSING_ENGLISH_HEAD)
        assert "ほか" in note
        assert not any(ch.isdigit() for ch in note)
        assert vocab.missing_english_note([]) == ""


class TestRadarPlacementTerms:
    def test_confirmed_placements_supply_english_terms_only(self, monkeypatch):
        from core import atlas_store

        skeleton = _skeleton_with(
            atlas.SkeletonConcept(id="holonomy", label="ホロノミー"),
            atlas.SkeletonConcept(id="spin_network", label="スピンネットワーク",
                                  search_terms=("spin network",)),
        )
        monkeypatch.setattr(
            atlas_store, "load_learner_skeleton", lambda key, session=None: skeleton
        )

        class _Session:
            def execute(self, *_args, **_kwargs):
                return SimpleNamespace(
                    fetchall=lambda: [
                        ("lqg", "holonomy", "concept"),
                        ("lqg", "spin_network", "concept"),
                        ("lqg", "r", "region"),
                    ]
                )

        assert radar._confirmed_placement_phrases(_Session(), "doc") == ["spin network"]


# ---------------------------------------------------------------------------
# 4. 接続の失敗のあとの短い抑制
# ---------------------------------------------------------------------------


class _FakeTime:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class TestConnectFailureBackoff:
    @pytest.fixture(autouse=True)
    def _reset(self):
        arxiv_client.reset_throttle()
        yield
        arxiv_client.reset_throttle()

    def _install(self, monkeypatch, *, cooldown: float = 600.0):
        fake = _FakeTime()
        monkeypatch.setattr(arxiv_client, "time", fake)
        monkeypatch.setattr(arxiv_client, "_throttle", lambda: None)
        monkeypatch.setattr(arxiv_client, "_cooldown_seconds", lambda: cooldown)
        calls: list[dict] = []

        def _get(url, params=None, timeout=None):
            calls.append(dict(params or {}))
            raise arxiv_client.requests.ConnectionError("refused")

        monkeypatch.setattr(arxiv_client.requests, "get", _get)
        return fake, calls

    def test_second_call_after_connect_failure_makes_no_request(self, monkeypatch):
        _fake, calls = self._install(monkeypatch)
        with pytest.raises(arxiv_client.ArxivApiError):
            arxiv_client.search("cat:gr-qc")
        assert len(calls) == 1
        # 同じ操作の流れ（seed のメタデータ取得など）は HTTP を出さない。
        with pytest.raises(arxiv_client.ArxivApiError) as excinfo:
            arxiv_client.fetch_by_ids(["1102.3660"])
        assert len(calls) == 1
        assert not isinstance(excinfo.value, arxiv_client.ArxivRateLimitedError)
        # 429 の目印（アクセス制限中）は立てない。
        assert arxiv_client.cooldown_active() is False
        assert arxiv_client.connect_backoff_active() is True

    def test_window_closes(self, monkeypatch):
        fake, calls = self._install(monkeypatch)
        with pytest.raises(arxiv_client.ArxivApiError):
            arxiv_client.search("cat:gr-qc")
        fake.now += arxiv_client.CONNECT_FAILURE_BACKOFF_SECONDS + 1
        assert arxiv_client.connect_backoff_active() is False
        with pytest.raises(arxiv_client.ArxivApiError):
            arxiv_client.search("cat:gr-qc")
        assert len(calls) == 2

    def test_zero_cooldown_disables_the_window(self, monkeypatch):
        _fake, calls = self._install(monkeypatch, cooldown=0.0)
        for _ in range(2):
            with pytest.raises(arxiv_client.ArxivApiError):
                arxiv_client.search("cat:gr-qc")
        assert len(calls) == 2


def test_discovery_ui_passes_missing_english_note_through():
    js = (BACKEND.parent / "frontend/public/js/admin-paper-discovery.js").read_text(encoding="utf-8")
    assert "missing_english_note" in js
    html = (BACKEND.parent / "frontend/public/admin.html").read_text(encoding="utf-8")
    assert "admin-paper-discovery.js?v=paper-discovery-20261210-2" in html
