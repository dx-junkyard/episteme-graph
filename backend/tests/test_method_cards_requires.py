"""手法のカード — 前提（関係の語 ``requires``）のテスト（Phase 4・§9.2・migration 109・実 DB 不使用）。

- 語彙: コードの列挙・日本語表・migration 109 のシード・admin.js のミラーが一致。
- 有向（``broader`` と同じく端点を並べ替えない）。
- カードの「先に知っておくこと」は確定済みの 1 段だけ（SQL が ``status = 'confirmed'``・連鎖をたどらない）。
- 先がカードを持てば参照、持たなければ名前だけ。学習者には凍結版の名前しか出さない。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.library import schema as library_schema  # noqa: E402
from core.method_cards import learner, store  # noqa: E402
from core.schema import CONCEPT_RELATION_KINDS  # noqa: E402

MIGRATION = BACKEND / "db" / "109_relation_kind_requires.sql"
KIND_KEY = "kind:approximates.truncate_order"


def test_vocabulary_has_requires_everywhere():
    assert "requires" in CONCEPT_RELATION_KINDS
    assert library_schema.RELATION_KIND_LABELS["requires"] == "前提"
    sql = MIGRATION.read_text(encoding="utf-8")
    assert re.search(r"INSERT INTO knowledge_relation_kinds \(kind, label\) VALUES\s*\('requires', '前提'\)", sql)
    assert "ON CONFLICT (kind) DO NOTHING" in sql
    assert "DELETE" not in sql.upper().replace("DELETE 文", "")
    js = (ROOT / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
    assert 'requires: "前提"' in js


def test_requires_is_directed_like_broader():
    assert "requires" not in library_schema.SYMMETRIC_RELATION_KINDS
    a, b = "aaaaaaaa-0000-0000-0000-000000000000", "bbbbbbbb-0000-0000-0000-000000000000"
    assert library_schema.build_relation_key("requires", b, a) == f"rel|requires|{b}|{a}"
    assert library_schema.relation_direction_line("requires", viewer_is_subject=True, counterpart_name="X")
    assert library_schema.relation_kind_label_for_viewer("requires", viewer_is_subject=False) != "前提"


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def fetchall(self):
        return self._rows


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def execute(self, stmt, params=None):
        self.queries.append((str(stmt), params or {}))
        return _Result(self.rows)


def test_load_requires_reads_confirmed_one_hop_only():
    session = _Session([
        {"object_id": "o1", "draft_name": "テイラー展開", "candidate_key": "mc|kind|approximates.truncate_order",
         "latest_version_no": 1, "frozen_name": "次数で打ち切る"},
        {"object_id": "o2", "draft_name": "級数", "candidate_key": None, "latest_version_no": 0, "frozen_name": None},
    ])
    rows = store.load_requires(session, "cccccccc-0000-0000-0000-000000000000")
    sql = session.queries[0][0]
    assert "r.kind = 'requires'" in sql and "r.status = 'confirmed'" in sql
    assert "subject_entry_id" in sql
    assert rows[0]["card_key"] == KIND_KEY
    assert rows[1]["card_key"] == "" and rows[1]["frozen_name"] == ""


def test_load_requires_with_a_bad_id_issues_no_sql():
    session = _Session([])
    assert store.load_requires(session, "nope") == []
    assert session.queries == []


def test_prerequisites_dto_learner_vs_teacher():
    rows = [
        {"card_key": KIND_KEY, "draft_name": "下書きの名前", "frozen_name": ""},
        {"card_key": "", "draft_name": "級数（下書き）", "frozen_name": "級数"},
        {"card_key": "", "draft_name": "凍結なし", "frozen_name": ""},
    ]
    frozen = {KIND_KEY: {"card_key": KIND_KEY, "name": "次数で打ち切る", "method_card": {}}}
    out = learner.prerequisites_dto(rows, frozen, learner=True)
    assert out[0]["name"] == "次数で打ち切る" and out[0]["card_ref"]["card_key"] == KIND_KEY
    assert out[1] == {"name": "級数", "card_ref": None}
    assert len(out) == 2  # 凍結版の無い概念は学習者に出さない
    teacher = learner.prerequisites_dto(rows, {}, learner=False)
    assert [p["name"] for p in teacher] == ["下書きの名前", "級数（下書き）", "凍結なし"]
    assert all(p["card_ref"] is None for p in teacher)
