"""「見る所」の選択肢を論文層の DTO から作る（RP4）。

設計書: ``docs/features/reading_path_design.md`` §3 RP4。論文層 DTO（``core.graph_paper_layer`` の
``paper.sections[]``）の章と式だけを使い、章名・式のラベルを自分で作らない（訳語表を増やさない）。
純関数・FastAPI 非 import。
"""

from __future__ import annotations

from typing import Any

from core.reading_paths.schema import LOOK_EQUATION, LOOK_SECTION
from core.text_hygiene import strip_control_sequences

MAX_SECTIONS = 120
MAX_EQUATIONS_PER_SECTION = 60


def _sections_of(paper_layer: Any) -> list[dict]:
    if not isinstance(paper_layer, dict):
        return []
    paper = paper_layer.get("paper")
    if isinstance(paper, dict) and isinstance(paper.get("sections"), list):
        return [s for s in paper["sections"] if isinstance(s, dict)]
    if isinstance(paper_layer.get("sections"), list):
        return [s for s in paper_layer["sections"] if isinstance(s, dict)]
    return []


def build_look_choices(paper_layer: Any) -> dict:
    """``{available, sections: [{section_id, label, level, equations: [{equation_id, label}]}]}``。"""
    sections_out: list[dict] = []
    for section in _sections_of(paper_layer)[:MAX_SECTIONS]:
        section_id = str(section.get("section_id") or "").strip()
        title = strip_control_sequences(str(section.get("title") or "")).strip()
        if not section_id or not title:
            continue
        equations: list[dict] = []
        for eq in (section.get("equations") or [])[:MAX_EQUATIONS_PER_SECTION]:
            if not isinstance(eq, dict):
                continue
            equation_id = str(eq.get("equation_id") or "").strip()
            label = strip_control_sequences(str(eq.get("display_label") or "")).strip()
            if equation_id and label:
                equations.append({"equation_id": equation_id, "label": label})
        sections_out.append({
            "section_id": section_id,
            "label": title,
            "level": section.get("level") if isinstance(section.get("level"), int) else None,
            "equations": equations,
        })
    return {"available": bool(sections_out), "sections": sections_out}


def resolve_look_at(look_at: dict | None, choices: dict) -> dict | None:
    """クライアントが送った参照を選択肢と突き合わせ、サーバ側のラベルを付ける。

    選択肢に無い参照は ``None``（route は 422 にする）。
    """
    if not look_at:
        return None
    kind = look_at.get("kind")
    for section in choices.get("sections") or []:
        if kind == LOOK_SECTION and section.get("section_id") == look_at.get("section_id"):
            return {"kind": LOOK_SECTION, "section_id": section["section_id"], "label": section["label"]}
        if kind == LOOK_EQUATION:
            if look_at.get("section_id") and section.get("section_id") != look_at.get("section_id"):
                continue
            for eq in section.get("equations") or []:
                if eq.get("equation_id") == look_at.get("equation_id"):
                    return {
                        "kind": LOOK_EQUATION,
                        "section_id": section["section_id"],
                        "equation_id": eq["equation_id"],
                        "label": eq["label"],
                        "section_label": section["label"],
                    }
    return None
