"""論文のライセンス（paper_license_design.md・migration 113）。

純関数（URL → キー・表示・OAI 応答のパース）、問い合わせクライアントの行儀、
取得経路での合流、後付けの API、ガードレールをまとめて固定する。
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core import label_vocab
from core.paper_discovery import license as lic
from core.paper_discovery import license_client, license_store

BACKEND = Path(__file__).resolve().parents[1]
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
FIXTURE = BACKEND / "tests" / "fixtures" / "paper_license" / "oai_2407_01221.xml"


# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


class TestLicenseKey:
    @pytest.mark.parametrize(
        "url,key",
        [
            ("http://creativecommons.org/licenses/by/4.0/", "cc_by"),
            ("https://creativecommons.org/licenses/by-sa/4.0/", "cc_by_sa"),
            ("http://creativecommons.org/licenses/by-nc-sa/4.0/", "cc_by_nc_sa"),
            ("http://creativecommons.org/licenses/by-nc-nd/4.0/", "cc_by_nc_nd"),
            ("http://creativecommons.org/licenses/by-nc-sa/3.0/", "cc_by_nc_sa"),
            ("http://creativecommons.org/publicdomain/zero/1.0/", "cc0"),
            ("http://arxiv.org/licenses/nonexclusive-distrib/1.0/", "arxiv_nonexclusive"),
            ("http://arxiv.org/licenses/assumed-1991-2003/", "arxiv_assumed"),
            ("https://example.org/some-license", "other"),
            ("", "not_stated"),
            (None, "not_stated"),
        ],
    )
    def test_url_to_key(self, url, key):
        assert lic.license_key(url) == key

    def test_unchecked_ignores_url(self):
        assert lic.license_key("http://creativecommons.org/licenses/by/4.0/", checked=False) == "unchecked"

    def test_every_key_has_label_note_and_redistribution(self):
        assert set(lic.LICENSE_KEYS) == set(label_vocab.PAPER_LICENSE_LABELS)
        assert set(lic.LICENSE_KEYS) == set(label_vocab.PAPER_LICENSE_TERMS_NOTES)
        for key in lic.LICENSE_KEYS:
            assert lic.redistribution(key) in label_vocab.PAPER_LICENSE_REDISTRIBUTION_LABELS

    def test_unknown_and_unchecked_never_claim_redistribution(self):
        """知らないライセンス・未確認・記載なしを「再配布できる」側に倒さない。"""
        for key in ("other", "unchecked", "not_stated", "arxiv_nonexclusive", "arxiv_assumed"):
            assert lic.redistribution(key) in ("unknown", "not_allowed")
        assert lic.redistribution("no-such-key") == "unknown"

    def test_non_http_and_oversized_urls_are_dropped(self):
        assert lic.clean_license_url("javascript:alert(1)") == ""
        assert lic.clean_license_url("http://x/" + "a" * 400) == ""
        assert lic.clean_license_url('http://x/"><script>') == ""


class TestLicenseDto:
    def test_cc_by_with_version(self):
        dto = lic.license_dto(
            "http://creativecommons.org/licenses/by/4.0/", datetime(2026, 12, 13, tzinfo=timezone.utc)
        )
        assert dto["key"] == "cc_by"
        assert dto["label"] == "CC BY 4.0"
        assert dto["redistribution"] == "allowed_with_conditions"
        assert dto["checked_at"].startswith("2026-12-13")
        assert set(dto) == {
            "key", "label", "url", "terms_note", "redistribution", "redistribution_label", "checked_at",
        }

    def test_unchecked_is_returned_as_a_fact(self):
        dto = lic.license_dto(None, None)
        assert dto["key"] == "unchecked"
        assert dto["url"] == ""
        assert dto["checked_at"] is None
        assert dto["redistribution"] == "unknown"

    def test_checked_but_not_stated(self):
        dto = lic.license_dto("", datetime(2026, 1, 1, tzinfo=timezone.utc))
        assert dto["key"] == "not_stated"
        assert dto["redistribution"] == "not_allowed"


class TestParseOaiRecord:
    def test_reads_license_from_real_response(self):
        fact = lic.parse_oai_record(FIXTURE.read_text(encoding="utf-8"), "2407.01221")
        assert fact.arxiv_id == "2407.01221"
        assert fact.license_url == "http://creativecommons.org/licenses/by/4.0/"

    def test_record_without_license_is_not_stated(self):
        payload = re.sub(r"<license>[^<]*</license>", "", FIXTURE.read_text(encoding="utf-8"))
        assert lic.parse_oai_record(payload, "2407.01221").license_url == ""

    def test_error_response_is_not_read_as_not_stated(self):
        payload = (
            '<?xml version="1.0"?><OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
            '<error code="idDoesNotExist">x</error></OAI-PMH>'
        )
        with pytest.raises(lic.LicenseParseError):
            lic.parse_oai_record(payload, "9999.99999")

    def test_non_xml_raises(self):
        with pytest.raises(lic.LicenseParseError):
            lic.parse_oai_record("<html>busy", "2407.01221")

    def test_fixture_carries_no_abstract(self):
        """fixture に要旨（著作物）を入れない。"""
        assert "(omitted)" in FIXTURE.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# クライアントの行儀
# ---------------------------------------------------------------------------


class _Resp:
    def __init__(self, status, text=""):
        self.status_code = status
        self.text = text


class TestLicenseClient:
    def setup_method(self):
        license_client.reset_throttle()

    def teardown_method(self):
        license_client.reset_throttle()

    def test_one_get_to_fixed_host(self, monkeypatch):
        calls = []

        def fake_get(url, params=None, timeout=None):
            calls.append((url, params, timeout))
            return _Resp(200, FIXTURE.read_text(encoding="utf-8"))

        monkeypatch.setattr(license_client.requests, "get", fake_get)
        fact = license_client.fetch_license("https://arxiv.org/abs/2407.01221v2")
        assert fact.license_url.endswith("/by/4.0/")
        assert len(calls) == 1
        url, params, timeout = calls[0]
        assert url == "https://oaipmh.arxiv.org/oai"
        assert params["identifier"] == "oai:arXiv.org:2407.01221"
        assert params["metadataPrefix"] == "arXiv"
        assert timeout

    def test_429_opens_window_and_next_call_sends_nothing(self, monkeypatch):
        calls = []

        def fake_get(url, params=None, timeout=None):
            calls.append(url)
            return _Resp(429)

        monkeypatch.setattr(license_client.requests, "get", fake_get)
        monkeypatch.setattr(license_client, "_MIN_INTERVAL_SECONDS", 0.0)
        with pytest.raises(license_client.LicenseRateLimitedError):
            license_client.fetch_license("2407.01221")
        with pytest.raises(license_client.LicenseRateLimitedError):
            license_client.fetch_license("2407.01221")
        assert len(calls) == 1, "窓の中では HTTP を出さない"

    def test_unreadable_reference_sends_nothing(self, monkeypatch):
        monkeypatch.setattr(
            license_client.requests, "get", lambda *a, **k: pytest.fail("HTTP を出してはいけない")
        )
        with pytest.raises(license_client.LicenseLookupError):
            license_client.fetch_license("not-an-arxiv-id")

    def test_no_retry_loop_and_three_second_interval(self):
        src = (BACKEND / "core" / "paper_discovery" / "license_client.py").read_text(encoding="utf-8")
        assert "while " not in src, "リトライループを持たない"
        assert re.search(r"_MIN_INTERVAL_SECONDS\s*=\s*3(\.0)?\b", src)
        assert 'ARXIV_OAI_HOST = "oaipmh.arxiv.org"' in src
        assert src.count("requests.get(") == 1


# ---------------------------------------------------------------------------
# 取得経路
# ---------------------------------------------------------------------------


class TestSourceResolutionHook:
    def _resolved(self):
        import source_resolution as sr

        return sr.ResolvedSource(
            fetched=MagicMock(), source_url="https://arxiv.org/src/2407.01221",
            effective_format="tex",
        )

    def test_disabled_by_default_in_tests_and_never_calls(self, monkeypatch):
        import source_resolution as sr

        monkeypatch.setattr(
            sr.license_client, "fetch_license", lambda *_a, **_k: pytest.fail("呼ばない")
        )
        assert sr.lookup_license("2407.01221") is None

    def test_license_attached_after_successful_fetch(self, monkeypatch):
        import source_resolution as sr
        from core.config import get_settings

        monkeypatch.setattr(get_settings(), "arxiv_license_check_enabled", True, raising=False)
        monkeypatch.setattr(sr, "_fetch_arxiv_source_bytes", lambda *a, **k: self._resolved())
        monkeypatch.setattr(
            sr.license_client, "fetch_license",
            lambda ref: lic.LicenseFact(arxiv_id="2407.01221", license_url="http://creativecommons.org/licenses/by/4.0/"),
        )
        resolved = sr.fetch_arxiv_source("2407.01221", source_format="tex", allowed_domains=["arxiv.org"])
        assert resolved.license.license_url.endswith("/by/4.0/")

    def test_lookup_failure_does_not_stop_ingest(self, monkeypatch):
        import source_resolution as sr
        from core.config import get_settings

        monkeypatch.setattr(get_settings(), "arxiv_license_check_enabled", True, raising=False)
        monkeypatch.setattr(sr, "_fetch_arxiv_source_bytes", lambda *a, **k: self._resolved())

        def boom(_ref):
            raise license_client.LicenseRateLimitedError("x")

        monkeypatch.setattr(sr.license_client, "fetch_license", boom)
        resolved = sr.fetch_arxiv_source("2407.01221", source_format="tex", allowed_domains=["arxiv.org"])
        assert resolved.license is None

    def test_fetch_failure_does_not_look_up_license(self, monkeypatch):
        import source_resolution as sr
        from core import url_fetch

        def fail(*_a, **_k):
            raise url_fetch.UrlFetchError("x")

        monkeypatch.setattr(sr, "_fetch_arxiv_source_bytes", fail)
        monkeypatch.setattr(sr, "lookup_license", lambda *_a: pytest.fail("取得に失敗したら確かめない"))
        with pytest.raises(url_fetch.UrlFetchError):
            sr.fetch_arxiv_source("2407.01221", source_format="tex", allowed_domains=["arxiv.org"])

    def test_all_three_ingest_paths_pass_the_fact(self):
        for rel in ("api/routes/admin.py", "api/routes/paper_discovery.py", "api/ingest_worker.py"):
            src = (BACKEND / rel).read_text(encoding="utf-8")
            assert "license_fact=resolved.license" in src, rel


# ---------------------------------------------------------------------------
# 保存の層
# ---------------------------------------------------------------------------


class TestLicenseStore:
    def test_arxiv_id_prefers_source_url_then_filename(self):
        assert license_store.arxiv_id_for_document("https://arxiv.org/src/0804.2622v1", "x.tar.gz") == "0804.2622"
        assert license_store.arxiv_id_for_document("", "arXiv-2407.01221v2.tar.gz") == "2407.01221"
        assert license_store.arxiv_id_for_document("", "lecture-notes.pdf") == ""
        # 相異なる ID が 2 つあるファイル名は推定しない
        assert license_store.arxiv_id_for_document("", "2407.01221_vs_2301.00001.pdf") == ""

    def test_store_never_deletes_and_never_writes_failures(self):
        src = (BACKEND / "core" / "paper_discovery" / "license_store.py").read_text(encoding="utf-8")
        assert "DELETE FROM" not in src.upper().replace("\n", " ")
        assert src.count("UPDATE documents") == 1

    def test_record_writes_three_columns(self):
        session = MagicMock()
        license_store.record(session, "11111111-1111-1111-1111-111111111111",
                             lic.LicenseFact(arxiv_id="2407.01221", license_url="u"))
        sql, params = session.execute.call_args[0]
        assert "license_url" in str(sql) and "license_checked_at = now()" in str(sql)
        assert params["arxiv_id"] == "2407.01221" and params["url"] == "u"


# ---------------------------------------------------------------------------
# 後付けの API
# ---------------------------------------------------------------------------


class TestBackfillRoute:
    def _run(self, monkeypatch, rows, known, fetch):
        from routes import paper_discovery as route

        session = MagicMock()
        monkeypatch.setattr(route, "_pg_session", lambda: session)
        monkeypatch.setattr(license_store, "unchecked_documents", lambda s, owner_id, limit: rows)
        monkeypatch.setattr(license_store, "known_for_arxiv_ids", lambda s, ids: dict(known))
        recorded = []
        monkeypatch.setattr(license_store, "record", lambda s, did, fact: recorded.append((did, fact)))
        monkeypatch.setattr(license_client, "fetch_license", fetch)
        monkeypatch.setattr(route, "record_review_event", lambda **_k: None)
        out = route.backfill_paper_licenses(current_user={"id": "u1", "role": "TEACHER"})
        return out, recorded

    def test_copies_known_without_calling_and_records_new(self, monkeypatch):
        calls = []

        def fetch(arxiv_id):
            calls.append(arxiv_id)
            return lic.LicenseFact(arxiv_id=arxiv_id, license_url="http://arxiv.org/licenses/nonexclusive-distrib/1.0/")

        rows = [
            {"document_id": "d1", "title": "A", "arxiv_id": "1111.11111"},
            {"document_id": "d2", "title": "A (again)", "arxiv_id": "1111.11111"},
            {"document_id": "d3", "title": "B", "arxiv_id": "2222.22222"},
            {"document_id": "d4", "title": "notes", "arxiv_id": ""},
        ]
        out, recorded = self._run(monkeypatch, rows, {"2222.22222": "http://creativecommons.org/licenses/by/4.0/"}, fetch)
        assert calls == ["1111.11111"], "同じ論文は 1 回・既知は 0 回"
        assert [d for d, _ in recorded] == ["d1", "d2", "d3"]
        assert out["remaining"] is False and out["arxiv_blocked"] is False
        assert any("arXiv の論文として読めない" in n for n in out["notes"])
        assert out["recorded"][2]["license"]["key"] == "cc_by"

    def test_rate_limit_stops_and_keeps_recorded(self, monkeypatch):
        calls = []

        def fetch(arxiv_id):
            calls.append(arxiv_id)
            if len(calls) == 2:
                raise license_client.LicenseRateLimitedError("x")
            return lic.LicenseFact(arxiv_id=arxiv_id, license_url="")

        rows = [{"document_id": f"d{i}", "title": str(i), "arxiv_id": f"1000.0000{i}"} for i in range(4)]
        out, recorded = self._run(monkeypatch, rows, {}, fetch)
        assert len(calls) == 2, "429 のあとは問い合わせない"
        assert len(recorded) == 1
        assert out["arxiv_blocked"] is True and out["remaining"] is True

    def test_per_call_cap(self, monkeypatch):
        from routes import paper_discovery as route

        settings = MagicMock()
        settings.arxiv_license_backfill_per_call = 2
        monkeypatch.setattr(route, "get_settings", lambda: settings)
        calls = []

        def fetch(arxiv_id):
            calls.append(arxiv_id)
            return lic.LicenseFact(arxiv_id=arxiv_id, license_url="")

        rows = [{"document_id": f"d{i}", "title": str(i), "arxiv_id": f"1000.0000{i}"} for i in range(5)]
        out, recorded = self._run(monkeypatch, rows, {}, fetch)
        assert len(calls) == 2 and len(recorded) == 2
        assert out["remaining"] is True and out["arxiv_blocked"] is False

    def test_lookup_failure_is_not_written(self, monkeypatch):
        def fetch(_arxiv_id):
            raise license_client.LicenseLookupError("x")

        rows = [{"document_id": "d1", "title": "A", "arxiv_id": "1000.00001"}]
        out, recorded = self._run(monkeypatch, rows, {}, fetch)
        assert recorded == [] and out["failed"] == [{"title": "A"}]


# ---------------------------------------------------------------------------
# ガードレール
# ---------------------------------------------------------------------------


class TestGuardrails:
    def test_migration_is_idempotent_and_additive(self):
        sql = (BACKEND / "db" / "113_document_license.sql").read_text(encoding="utf-8")
        body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        assert body.count("ADD COLUMN IF NOT EXISTS") == 3
        assert "CREATE INDEX IF NOT EXISTS" in body
        assert "DROP" not in body.upper() and "INSERT" not in body.upper()

    def test_pure_module_imports_no_io(self):
        src = (BACKEND / "core" / "paper_discovery" / "license.py").read_text(encoding="utf-8")
        for banned in ("import requests", "import sqlalchemy", "from sqlalchemy", "import fastapi",
                       "from fastapi", "from core.llm", "import core.llm"):
            assert banned not in src

    def test_worker_still_does_not_import_arxiv_search_client(self):
        src = (BACKEND / "api" / "ingest_worker.py").read_text(encoding="utf-8")
        assert "import arxiv_client" not in src
        assert "from core.paper_discovery.arxiv_client" not in src

    def test_frontend_has_no_license_vocabulary(self):
        js = (BACKEND.parent / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
        assert "materialLicenseChipHtml" in js
        for label in label_vocab.PAPER_LICENSE_LABELS.values():
            assert label not in js, f"表示名はサーバが返す: {label}"

    def test_export_carries_source_licenses(self):
        src = (BACKEND / "api" / "routes" / "export.py").read_text(encoding="utf-8")
        assert '"source_licenses": _source_licenses(document_ids)' in src
