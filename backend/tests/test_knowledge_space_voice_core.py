"""知識の空間の声 — core（``docs/features/knowledge_space_voice_design.md`` §6.2・§7・§9）。

聞き取りの手がかり（名前だけ・決定論・上限・読める論文の名前だけ・索引に無い ref は空）と写り込みの判定。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures_voice", Path(__file__).with_name("test_knowledge_space_core.py")
)
fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures)

from core.knowledge_space import builder, schema, voice  # noqa: E402


def _index(visible=(fixtures.D1, fixtures.D2, fixtures.D3)):
    return builder.build_index(fixtures._material(visible=visible))


def _parts(hint: str) -> list[str]:
    return [p for p in hint.split(voice.HINT_SEPARATOR) if p]


def test_hint_starts_with_center_and_includes_neighbors_and_aliases():
    index = _index()
    hint = voice.build_transcription_hint(index, schema.paper_ref(fixtures.D2))
    parts = _parts(hint)
    assert parts[0] == "論文2"
    assert "計量の式" in parts  # 1 つ先（[T1] の接頭辞は落ちる）
    assert "密度ゆらぎ" in parts and "density fluctuation" in parts  # 別名も入る
    assert len(parts) == len({p.casefold() for p in parts})  # 重複なし


def test_hint_is_deterministic():
    a = voice.build_transcription_hint(_index(), schema.paper_ref(fixtures.D1))
    b = voice.build_transcription_hint(_index(), schema.paper_ref(fixtures.D1))
    assert a and a == b


def test_hint_has_only_names_no_ids_or_math_marks():
    index = _index()
    for ref in list(index["nodes"]):
        hint = voice.build_transcription_hint(index, ref)
        assert "$" not in hint and "\\" not in hint
        assert "paper:" not in hint and "entry:" not in hint and "field:" not in hint
        for doc in (fixtures.D1, fixtures.D2, fixtures.D3, fixtures.HIDDEN):
            assert doc not in hint


def test_hint_only_contains_readable_papers():
    """KV8: 索引は読める論文だけで組む。読めない論文の題は手がかりに入らない。"""
    ref = schema.entry_ref(fixtures.E_KIND)
    full = voice.build_transcription_hint(_index(), ref)
    narrow = voice.build_transcription_hint(_index(visible=(fixtures.D1, fixtures.D2)), ref)
    assert "論文3" in full
    assert "論文3" not in narrow
    hidden = voice.build_transcription_hint(_index(), schema.entry_ref(fixtures.E_PART))
    assert "論文9" not in hidden  # 材料に紛れた読めない論文


def test_hint_respects_char_limit(monkeypatch):
    index = _index()
    ref = schema.paper_ref(fixtures.D2)
    monkeypatch.setattr(voice, "HINT_MAX_CHARS", 12)
    hint = voice.build_transcription_hint(index, ref)
    assert 0 < len(hint) <= 12
    # 名前の途中では切らない（切れた後の各部分は索引の名前そのもの）
    for part in _parts(hint):
        assert part in index_names(index)


def index_names(index) -> set[str]:
    names: set[str] = set()
    for node in index["nodes"].values():
        names.add(voice._clean_name(node.get("name")))
        names.update(voice._clean_name(a) for a in node.get("_aliases") or [])
    return names


def test_hint_is_empty_for_unknown_ref():
    index = _index()
    assert voice.build_transcription_hint(index, "entry:aaaaaaaa-0000-0000-0000-0000000000ff") == ""
    assert voice.build_transcription_hint(index, "") == ""
    assert voice.build_transcription_hint({}, schema.paper_ref(fixtures.D1)) == ""


def test_hint_drops_dollar_and_control_chars():
    assert voice._clean_name("$\\Lambda$CDM\x1b[0m の式") == "LambdaCDM の式"


# ---------------------------------------------------------------------------
# 写り込みの判定
# ---------------------------------------------------------------------------

HINT = "宇宙論的摂動論の論文、密度ゆらぎ、density fluctuation、計量の式、次数で打ち切る"


def test_echo_of_whole_hint_or_prefix_is_detected():
    assert voice.is_hint_echo(HINT, HINT)
    assert voice.is_hint_echo("宇宙論的摂動論の論文、密度ゆらぎ", HINT)
    assert voice.is_hint_echo("密度ゆらぎ density fluctuation", HINT)  # 区切り・空白の違いは吸収


def test_short_utterances_are_kept():
    for text in ("戻って", "一つ目へ", "密度ゆらぎ", "計量の式"):
        assert not voice.is_hint_echo(text, HINT), text


def test_saying_one_long_name_is_kept():
    """名前を 1 つだけ言った発話（その場所へ行きたい）は、長くても写り込みにしない。"""
    assert not voice.is_hint_echo("宇宙論的摂動論の論文", HINT)


def test_real_question_is_kept():
    assert not voice.is_hint_echo("密度ゆらぎと計量の式はどうつながっていますか", HINT)


def test_echo_with_empty_hint_is_false():
    assert not voice.is_hint_echo("なにか長い文がここに入っています", "")
    assert not voice.is_hint_echo("", HINT)


def test_voice_core_does_not_import_fastapi_or_llm():
    src = (BACKEND / "core" / "knowledge_space" / "voice.py").read_text(encoding="utf-8")
    assert "fastapi" not in src
    assert "core.llm" not in src and "openai" not in src
