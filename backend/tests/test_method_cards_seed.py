"""手法のカード — 同梱カードとシード取込のテスト（§10.2 / §20.1 / §20.5）。

- 同梱 JSON（``backend/library_common/method_cards.json``）が見本から作り直した結果と一致する（手で二重管理しない）。
- 同梱カードは候補（``review_status='candidate'``）で入り、凍結されない。
- ``seed_key`` のある件は ``candidate_key`` の一致で既存行を見分ける（名前を直されても二重にしない）。
- ``seed_key`` の無い既存の同梱部品の取込（名前・分野・種別の一致・初版凍結）は変わらない。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src"), str(BACKEND / "scripts")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.library import seed as library_seed  # noqa: E402
from core.method_cards import schema, vocab  # noqa: E402

SEED = BACKEND / "library_common" / "method_cards.json"


def _entries() -> list[dict]:
    return json.loads(SEED.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 同梱 JSON
# ---------------------------------------------------------------------------


def test_seed_json_is_regenerated_from_samples():
    import build_method_card_seed as builder

    entries, problems = builder.build_entries()
    assert problems == []
    assert builder.render(entries) == SEED.read_text(encoding="utf-8")


def test_every_bundled_card_is_a_candidate_method_entry():
    for entry in _entries():
        assert entry["review_status"] == "candidate"
        assert entry["entry_type"] == "method"
        assert entry["seed_key"].startswith(vocab.SEED_KEY_PREFIX)
        method_card = entry["body"]["method_card"]
        assert entry["summary"] == method_card["card"]["one_line"]
        assert method_card["card"]["origin"] == schema.ORIGIN_BUNDLED
        assert "examples" not in method_card
        assert set(entry) == {"seed_key", "review_status", "entry_type", "name", "summary", "body"}


def test_every_bundled_card_passes_the_schema():
    for entry in _entries():
        method_card = entry["body"]["method_card"]
        schema.validate_card_name(method_card["level"], entry["name"])
        assert schema.validate_method_card_body(method_card) == method_card


def test_kind_cards_point_to_their_family_card():
    keys = {e["body"]["method_card"]["key"] for e in _entries()}
    for entry in _entries():
        mc = entry["body"]["method_card"]
        if mc["level"] == vocab.LEVEL_KIND:
            assert mc["parent"] == vocab.card_key_for_family(mc["family"])
            assert mc["parent"] in keys
        else:
            assert mc["parent"].startswith("group:")


def test_schema_rejects_internal_ids_and_numbers():
    body = json.loads(json.dumps(_entries()[0]["body"]["method_card"]))
    body["card"]["one_line"] = "eq_op_3 を使う。"
    with pytest.raises(ValueError):
        schema.validate_method_card_body(body)
    body["card"]["one_line"] = "誤差は 3% に収まる。"
    with pytest.raises(ValueError):
        schema.validate_method_card_body(body)


def test_schema_rejects_long_fields_and_both_pictures():
    body = json.loads(json.dumps(_entries()[0]["body"]["method_card"]))
    body["card"]["one_line"] = "あ" * 71
    with pytest.raises(ValueError):
        schema.validate_method_card_body(body)
    body = json.loads(json.dumps(_entries()[0]["body"]["method_card"]))
    body["card"]["picture"] = {"plate_type": "elimination", "spec": {}}
    with pytest.raises(ValueError):
        schema.validate_method_card_body(body)


# ---------------------------------------------------------------------------
# シード取込（core/library/seed.py）
# ---------------------------------------------------------------------------


class _Session:
    """seed が自前で開くセッション。名前の一致判定と candidate_key の一致判定を分けて記録する。"""

    def __init__(self) -> None:
        self.existing_names: set[tuple[str, str, str]] = set()
        self.existing_keys: set[str] = set()
        self.queries: list[dict] = []

    def execute(self, _stmt, params=None):
        params = dict(params or {})
        self.queries.append(params)
        if "candidate_key" in params:
            hit = params["candidate_key"] in self.existing_keys
        else:
            hit = (
                str(params.get("domain_key") or ""),
                str(params.get("name") or ""),
                str(params.get("entry_type") or ""),
            ) in self.existing_names

        class _Result:
            def fetchone(self_inner):
                return (1,) if hit else None

        return _Result()

    def close(self) -> None:
        pass


@pytest.fixture
def common_dir(tmp_path, monkeypatch):
    """共通部品の置き場を一時ディレクトリにし、cartridge は空にする。"""
    import core.cartridges as cartridges_module

    monkeypatch.setattr(cartridges_module, "list_cartridges", lambda: [])
    directory = tmp_path / "library_common"
    directory.mkdir()
    monkeypatch.setattr(library_seed, "LIBRARY_COMMON_DIR", directory)
    session = _Session()
    monkeypatch.setattr(library_seed, "get_session", lambda: session)
    return directory, session


def _patch_store(monkeypatch, *, listed=None):
    calls: dict[str, list] = {"create": [], "freeze": []}

    def _create(**kwargs):
        calls["create"].append(kwargs)
        return {"id": f"entry-{len(calls['create'])}"}

    def _freeze(entry_id, **kwargs):
        calls["freeze"].append(entry_id)
        return {"version_no": 1}

    monkeypatch.setattr(library_seed.store, "create_entry", _create)
    monkeypatch.setattr(library_seed.store, "freeze_entry", _freeze)
    monkeypatch.setattr(library_seed.store, "list_entries", lambda **kw: list(listed or []))
    return calls


def _write(directory: Path, name: str, data) -> None:
    (directory / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_seed_key_entry_is_created_as_candidate_and_not_frozen(common_dir, monkeypatch):
    directory, _session = common_dir
    _write(directory, "method_cards.json", _entries()[:2])
    calls = _patch_store(monkeypatch)

    result = library_seed.import_bundled_library()

    assert result == {"imported": 2, "skipped": 0, "frozen": 0, "freeze_failed": 0}
    assert calls["freeze"] == []
    for kwargs, entry in zip(calls["create"], _entries()[:2]):
        assert kwargs["candidate_key"] == entry["seed_key"]
        assert kwargs["review_status"] == "candidate"
        assert kwargs["domain_key"] == "unassigned"
        assert kwargs["entry_type"] == "method"


def test_seed_key_entry_is_matched_by_candidate_key_not_by_name(common_dir, monkeypatch):
    directory, session = common_dir
    entry = _entries()[0]
    _write(directory, "method_cards.json", [entry])
    # 教員がカードの名前を直した: 名前では一致しないが candidate_key では一致する → 作らない。
    session.existing_keys.add(entry["seed_key"])
    calls = _patch_store(monkeypatch)

    result = library_seed.import_bundled_library()

    assert calls["create"] == []
    assert result["imported"] == 0 and result["skipped"] == 1
    assert any(q.get("candidate_key") == entry["seed_key"] for q in session.queries)


def test_seed_key_entry_is_not_suppressed_by_a_same_name_row(common_dir, monkeypatch):
    directory, session = common_dir
    entry = _entries()[0]
    _write(directory, "method_cards.json", [entry])
    session.existing_names.add(("unassigned", entry["name"], "method"))
    calls = _patch_store(monkeypatch)

    library_seed.import_bundled_library()

    assert len(calls["create"]) == 1


def test_entries_without_seed_key_keep_the_old_behaviour(common_dir, monkeypatch):
    directory, session = common_dir
    _write(directory, "parts.json", [{"entry_type": "instrument_model", "name": "検出器", "summary": "s"}])
    calls = _patch_store(monkeypatch)

    result = library_seed.import_bundled_library()

    assert result == {"imported": 1, "skipped": 0, "frozen": 1, "freeze_failed": 0}
    kwargs = calls["create"][0]
    assert "candidate_key" not in kwargs and "review_status" not in kwargs
    assert calls["freeze"] == ["entry-1"]
    assert all("candidate_key" not in q for q in session.queries)


def test_existing_instrument_parts_file_is_untouched_by_the_seed_key_path():
    parts = json.loads((BACKEND / "library_common" / "instrument_parts.json").read_text(encoding="utf-8"))
    items = parts if isinstance(parts, list) else [parts]
    assert all("seed_key" not in p and "review_status" not in p for p in items)


def test_backfill_does_not_freeze_seed_key_rows(common_dir, monkeypatch):
    # 教員が候補を確定した（confirmed・版ゼロ）同梱カードを、次の起動のバックフィルが勝手に凍結しない。
    listed = [
        {"id": "card-1", "created_by": "bundled_import", "latest_version_no": 0, "status": "active",
         "candidate_key": "mc|family|defines"},
        {"id": "part-1", "created_by": "bundled_import", "latest_version_no": 0, "status": "active",
         "candidate_key": None},
    ]
    calls = _patch_store(monkeypatch, listed=listed)

    library_seed.import_bundled_library()

    assert calls["freeze"] == ["part-1"]


def test_invalid_review_status_is_skipped(common_dir, monkeypatch):
    directory, _session = common_dir
    entry = dict(_entries()[0], review_status="approved_by_ai")
    _write(directory, "method_cards.json", [entry])
    calls = _patch_store(monkeypatch)

    result = library_seed.import_bundled_library()

    assert calls["create"] == []
    assert result["skipped"] == 1
