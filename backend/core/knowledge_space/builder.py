"""知識の空間 — 読み取った行 → 近傍の DTO（純関数・``docs/features/knowledge_space_design.md`` §3 / §4.1）。

- ``build_index(material)`` が ``sources.load_space_material`` の戻り値から点と線の索引を組む
  （画面へ全体を返す関数ではない — 索引は近傍と検索の材料で、DTO にはしない = KS2）。
- ``build_neighborhood(index, ref)`` が 1 つの点と、その 1 つ先（と 2 つ先の予告 3 件）だけを返す。
- 濃さ（``fill``）は材料に入っている読める論文の中だけで数える（KS3）。数そのものは DTO に出さない（KS4）。
- 畳み: 中心が親でないとき、名前のある手法との ``appears`` / ``serves`` は親の点として返す（``folded``）。

FastAPI / sqlalchemy / LLM を import しない。入力を mutate しない。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from core.knowledge_space import schema

#: 索引の内部キー（DTO に出さない）。
_PRIVATE_PREFIX = "_"


def _label(name: str) -> str:
    from core.theory_modules.schema import canvas_math

    try:
        return canvas_math(name).strip() or name
    except Exception:  # noqa: BLE001 — 整形できなければ名前のまま
        return name


def _node(ref: str, node_type: str, sub: str, name: str, *, solid: bool, provenance: str,
          line: str = "", extra: list[str] | None = None, open_target: dict | None = None,
          entry_type: str = "", aliases: Iterable[str] = (), card_key: str = "") -> dict:
    shown = schema.display_name(name)
    return {
        "ref": ref,
        "type": node_type,
        "sub": sub,
        "type_label": schema.type_label(node_type, sub, entry_type),
        "name": shown,
        "label": _label(shown),
        "level": schema.LEVELS[node_type],
        "fill": 0,
        "solid": bool(solid),
        "provenance": provenance,
        "provenance_label": schema.PROVENANCE_LABELS[provenance],
        "line": schema.clip(line, schema.LINE_MAX_CHARS),
        "extra": list(extra or []),
        "has_children": False,
        "_open": open_target,
        "_aliases": [schema.display_name(a) for a in aliases if str(a or "").strip()],
        "_card_key": card_key,
        "_lifecycle": "active",
    }


def _entry_node(entry: Mapping[str, Any]) -> dict:
    from core.attack_patterns import resolve as ak_resolve
    from core.method_cards import vocab as mc_vocab

    entry_id = str(entry.get("entry_id") or "")
    ref = schema.entry_ref(entry_id)
    entry_type = str(entry.get("entry_type") or "")
    confirmed = str(entry.get("review_status") or "") == "confirmed"
    provenance = schema.PROVENANCE_CONFIRMED if confirmed else schema.PROVENANCE_AI_DRAFT
    common = {"solid": confirmed, "provenance": provenance, "aliases": entry.get("aliases") or ()}
    method_row = entry.get("method_card") if isinstance(entry.get("method_card"), Mapping) else None
    attack_row = entry.get("attack_card") if isinstance(entry.get("attack_card"), Mapping) else None
    if method_row:
        card_key = str(method_row.get("card_key") or "")
        parsed = mc_vocab.parse_card_key(card_key)
        sub = parsed[0] if parsed else ""
        body = method_row.get("method_card") if isinstance(method_row.get("method_card"), Mapping) else {}
        card = body.get("card") if isinstance(body.get("card"), Mapping) else {}
        return _node(
            ref, schema.TYPE_METHOD, sub, str(entry.get("name") or ""),
            line=str(card.get("one_line") or entry.get("summary") or ""),
            open_target={"kind": "method_card", "card_key": card_key},
            card_key=card_key, **common,
        )
    if attack_row:
        card_key = str(attack_row.get("card_key") or "")
        extra: list[str] = []
        sref = ak_resolve.strategy_ref(attack_row) or {}
        if sref.get("concession_varies"):
            extra.append(schema.EXTRA_CONCESSION_VARIES)
        elif sref.get("concession_name"):
            extra.append(schema.EXTRA_CONCESSION.format(name=sref["concession_name"]))
        obstacles = [o.get("name") for o in sref.get("obstacles") or [] if o.get("name")]
        if obstacles:
            extra.append(schema.EXTRA_OBSTACLES.format(names="・".join(obstacles)))
        body = attack_row.get("attack_card") if isinstance(attack_row.get("attack_card"), Mapping) else {}
        return _node(
            ref, schema.TYPE_STRATEGY, "", str(entry.get("name") or ""),
            line=str(body.get("move_line") or entry.get("summary") or ""), extra=extra,
            open_target={"kind": "strategy_card", "strategy_key": card_key},
            card_key=card_key, **common,
        )
    library_open = {"kind": "library_entry", "entry_id": entry_id}
    if entry_type == "strategy":
        node_type = schema.TYPE_STRATEGY
    elif entry_type == "method":
        node_type = schema.TYPE_METHOD
    elif entry_type == "equation":
        node_type = schema.TYPE_EQUATION
    else:
        node_type = schema.TYPE_PART
    return _node(
        ref, node_type, "", str(entry.get("name") or ""),
        line=str(entry.get("summary") or ""), open_target=library_open,
        entry_type=entry_type if node_type == schema.TYPE_PART else "", **common,
    )


def _entry_visible(entry: Mapping[str, Any], visible: set[str]) -> bool:
    """未確定のエントリは、出どころの論文が 1 本も読めなければ出さない（概念レジストリの是正 ① と同じ規則）。"""
    if str(entry.get("review_status") or "") == "confirmed":
        return True
    sources = [str(d).lower() for d in entry.get("source_document_ids") or [] if d]
    return not sources or any(d in visible for d in sources)


class _Edges:
    def __init__(self) -> None:
        self._edges: dict[tuple[str, str, str], dict] = {}

    def add(self, rel: str, a: str, b: str, *, sure: bool, note: str = "") -> None:
        if a == b:
            return
        key = (rel, a, b)
        cur = self._edges.get(key)
        note = str(note or "").strip()
        if cur is None:
            self._edges[key] = {"rel": rel, "a": a, "b": b, "sure": bool(sure), "note": note}
            return
        if sure and not cur["sure"]:
            cur["sure"] = True
            if note:
                cur["note"] = note
        elif note and not cur["note"]:
            cur["note"] = note

    def values(self) -> list[dict]:
        return list(self._edges.values())


def build_index(material: Mapping[str, Any]) -> dict:
    """材料 → 索引 ``{nodes: {ref: node}, adj: {ref: [link]}, parent_of: {ref: ref}}``。"""
    from core.attack_patterns import resolve as ak_resolve
    from core.method_cards import vocab as mc_vocab

    visible = {str(d).lower() for d in material.get("visible_document_ids") or []}
    nodes: dict[str, dict] = {}
    edges = _Edges()

    # 論文（読めるものだけ）
    for doc_id, title in (material.get("documents") or {}).items():
        doc_id = str(doc_id).lower()
        if doc_id not in visible:
            continue
        ref = schema.paper_ref(doc_id)
        node = _node(ref, schema.TYPE_PAPER, "", str(title or "").strip() or schema.UNTITLED_PAPER,
                     solid=True, provenance=schema.PROVENANCE_PAPER,
                     open_target={"kind": "graph_review", "document_id": doc_id,
                                  "title": str(title or "").strip() or schema.UNTITLED_PAPER})
        node["fill"] = schema.PAPER_FILL
        nodes[ref] = node

    # エントリ
    method_by_card: dict[str, str] = {}
    strategy_by_card: dict[str, str] = {}
    method_rows: dict[str, dict] = {}
    for entry in material.get("entries") or []:
        if not entry.get("entry_id") or not _entry_visible(entry, visible):
            continue
        node = _entry_node(entry)
        nodes[node["ref"]] = node
        if node["type"] == schema.TYPE_METHOD and node["_card_key"]:
            method_by_card[node["_card_key"]] = node["ref"]
            method_rows[node["_card_key"]] = dict(entry.get("method_card") or {})
        elif node["type"] == schema.TYPE_STRATEGY and node["_card_key"]:
            strategy_by_card[node["_card_key"]] = node["ref"]

    # 分野（凍結済みの地図）
    resolvers: dict[str, Any] = {}
    for item in material.get("maps") or []:
        domain_key = str(item.get("domain_key") or "")
        skeleton = item.get("skeleton")
        if not domain_key or skeleton is None:
            continue
        resolvers[domain_key] = item.get("resolver")
        from core import label_vocab

        name = str(item.get("domain_name") or "").strip()
        domain_name = name if name and name != domain_key else label_vocab.ATLAS_DOMAIN_UNNAMED_LABEL
        retired = str(item.get("lifecycle") or "active") == "retired"
        for region in getattr(skeleton, "regions", ()) or ():
            rid = str(getattr(region, "id", "") or "").strip()
            if not rid:
                continue
            rlabel = str(getattr(region, "label", "") or "").strip() or domain_name
            rref = schema.field_ref(domain_key, rid)
            rnode = _node(rref, schema.TYPE_FIELD, schema.SUB_REGION, rlabel, solid=True,
                          provenance=schema.PROVENANCE_FROZEN_MAP,
                          line=schema.EXTRA_DOMAIN.format(name=domain_name),
                          open_target={"kind": "atlas", "domain_key": domain_key, "node_id": rid})
            rnode["_lifecycle"] = "retired" if retired else "active"
            nodes[rref] = rnode
            for concept in getattr(region, "concepts", ()) or ():
                cid = str(getattr(concept, "id", "") or "").strip()
                if not cid:
                    continue
                cref = schema.field_ref(domain_key, cid)
                cnode = _node(cref, schema.TYPE_FIELD, schema.SUB_CONCEPT,
                              str(getattr(concept, "label", "") or "").strip() or rlabel,
                              solid=True, provenance=schema.PROVENANCE_FROZEN_MAP,
                              line=schema.EXTRA_REGION.format(name=rlabel),
                              extra=[schema.EXTRA_DOMAIN.format(name=domain_name)],
                              open_target={"kind": "atlas", "domain_key": domain_key, "node_id": cid})
                cnode["_lifecycle"] = rnode["_lifecycle"]
                nodes[cref] = cnode
                edges.add(schema.REL_CONTAINS, rref, cref, sure=True)

    # 現れる（エントリ → 論文）
    for app in material.get("appearances") or []:
        a = schema.entry_ref(app.get("entry_id"))
        b = schema.paper_ref(app.get("document_id"))
        if a in nodes and b in nodes:
            edges.add(schema.REL_APPEARS, a, b, sure=bool(app.get("sure")), note=app.get("note") or "")
    for app in material.get("method_appearances") or []:
        a = method_by_card.get(str(app.get("card_key") or ""))
        b = schema.paper_ref(app.get("document_id"))
        if a and b in nodes:
            edges.add(schema.REL_APPEARS, a, b, sure=bool(app.get("sure")), note=app.get("note") or "")

    # 位置づく（分野 → 論文・現行の凍結版へ読み替えたノードだけ）
    for placement in material.get("placements") or []:
        domain_key = str(placement.get("domain_key") or "")
        resolver = resolvers.get(domain_key)
        if resolver is None:
            continue
        current = resolver.resolve(str(placement.get("node_id") or "")).get("current_node_id")
        if not current:
            continue
        a = schema.field_ref(domain_key, current)
        b = schema.paper_ref(placement.get("document_id"))
        if a in nodes and b in nodes:
            edges.add(schema.REL_PLACED, a, b, sure=bool(placement.get("sure")), note=placement.get("note") or "")

    # 仕える（攻略の型 → 手法）・親子（族 → 型 → 名前のある手法）
    parent_of: dict[str, str] = {}
    for card_key, mref in method_by_card.items():
        for strategy_key in ak_resolve.effective_serves(method_rows, card_key):
            sref = strategy_by_card.get(strategy_key)
            if sref:
                edges.add(schema.REL_SERVES, sref, mref, sure=False)
        parsed = mc_vocab.parse_card_key(card_key)
        if parsed is None:
            continue
        parent_key = ""
        if parsed[0] == mc_vocab.LEVEL_KIND:
            row = mc_vocab.kind_row(parsed[1])
            parent_key = mc_vocab.card_key_for_family(row[1]) if row else ""
        elif parsed[0] == mc_vocab.LEVEL_NAMED:
            body = method_rows[card_key].get("method_card") or {}
            parent_key = str(body.get("parent") or "") if isinstance(body, Mapping) else ""
        pref = method_by_card.get(parent_key)
        if pref:
            edges.add(schema.REL_FAMILY, pref, mref, sure=True)
            parent_of[mref] = pref

    adj: dict[str, list[dict]] = {ref: [] for ref in nodes}
    for edge in edges.values():
        adj[edge["a"]].append({"other": edge["b"], "rel": edge["rel"], "dir": schema.DIR_OUT,
                               "sure": edge["sure"], "note": edge["note"]})
        adj[edge["b"]].append({"other": edge["a"], "rel": edge["rel"], "dir": schema.DIR_IN,
                               "sure": edge["sure"], "note": edge["note"]})

    _compute_fill(nodes, adj)
    for ref, links in adj.items():
        if any(l["rel"] in (schema.REL_FAMILY, schema.REL_CONTAINS) and l["dir"] == schema.DIR_OUT for l in links):
            nodes[ref]["has_children"] = True
    return {"nodes": nodes, "adj": adj, "parent_of": parent_of}


def _compute_fill(nodes: dict[str, dict], adj: dict[str, list[dict]]) -> None:
    for ref, node in nodes.items():
        if node["type"] == schema.TYPE_PAPER:
            continue
        if node["type"] == schema.TYPE_FIELD:
            papers = {l["other"] for l in adj[ref] if l["rel"] == schema.REL_PLACED}
            node["fill"] = schema.field_fill(len(papers))
            continue
        confirmed = {l["other"] for l in adj[ref] if l["rel"] == schema.REL_APPEARS and l["sure"]}
        candidate = {l["other"] for l in adj[ref] if l["rel"] == schema.REL_APPEARS} - confirmed
        node["fill"] = schema.entry_fill(len(confirmed), len(candidate))
    # 下の最も濃い段まで上げる（名前のある手法 → 型 → 族・概念 → 領域）。段は高々 3。
    for _ in range(3):
        for ref, links in adj.items():
            for link in links:
                if link["rel"] in (schema.REL_FAMILY, schema.REL_CONTAINS) and link["dir"] == schema.DIR_OUT:
                    child = nodes[link["other"]]
                    if child["fill"] > nodes[ref]["fill"]:
                        nodes[ref]["fill"] = child["fill"]


# ---------------------------------------------------------------------------
# DTO
# ---------------------------------------------------------------------------


def node_dto(index: Mapping[str, Any], ref: str, *, center: bool = False) -> dict | None:
    """点の DTO（内部キーを落とす）。中心だけ ``facts`` と ``open`` を持つ。"""
    node = (index.get("nodes") or {}).get(ref)
    if node is None:
        return None
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in node.items() if not k.startswith(_PRIVATE_PREFIX)}
    if center:
        out["facts"] = _facts(node)
        out["open"] = dict(node["_open"]) if node.get("_open") else None
    return out


def preview_dto(index: Mapping[str, Any], ref: str) -> dict | None:
    node = (index.get("nodes") or {}).get(ref)
    if node is None:
        return None
    return {k: node[k] for k in ("ref", "type", "sub", "type_label", "label", "level", "fill", "solid")}


def _facts(node: Mapping[str, Any]) -> list[str]:
    facts: list[str] = []
    if node["type"] == schema.TYPE_FIELD:
        if node["fill"] == 0:
            facts.append(schema.FACT_FIELD_NO_PAPER)
        if node.get("_lifecycle") == "retired":
            facts.append(schema.FACT_FIELD_RETIRED)
    elif node["type"] != schema.TYPE_PAPER and node["fill"] == 0:
        facts.append(schema.FACT_ENTRY_NO_EXAMPLE)
    return facts


def _rank(index: Mapping[str, Any], link: Mapping[str, Any]) -> tuple:
    node = index["nodes"][link["other"]]
    return (0 if link["sure"] else 1, -node["fill"], node["name"], link["other"])


def _folded_links(index: Mapping[str, Any], center: str) -> list[dict]:
    """中心から出る線（名前のある手法を親へ畳み、同じ点は 1 つにまとめる）。"""
    nodes = index["nodes"]
    parent_of = index.get("parent_of") or {}
    merged: dict[tuple[str, str, str], dict] = {}
    order: list[tuple[str, str, str]] = []
    for link in index["adj"].get(center) or []:
        other = link["other"]
        folded = False
        node = nodes[other]
        if (node["type"] == schema.TYPE_METHOD and node["sub"] == schema.SUB_NAMED
                and link["rel"] != schema.REL_FAMILY):
            parent = parent_of.get(other)
            if parent and parent != center:
                other, folded = parent, True
        if other == center:
            continue
        key = (link["rel"], link["dir"], other)
        cur = merged.get(key)
        if cur is None:
            merged[key] = {"other": other, "rel": link["rel"], "dir": link["dir"], "sure": link["sure"],
                           "note": "" if folded else link["note"], "folded": folded}
            order.append(key)
            continue
        if link["sure"] and not cur["sure"]:
            cur["sure"] = True
        if not folded:
            cur["folded"] = False
            if link["note"] and not cur["note"]:
                cur["note"] = link["note"]
    return [merged[k] for k in order]


def build_neighborhood(index: Mapping[str, Any], ref: str) -> dict | None:
    """1 つの点と、その 1 つ先（まとまりごと・40 件まで）と予告。点が無ければ ``None``（route は 404）。"""
    center = node_dto(index, ref, center=True)
    if center is None:
        return None
    links = _folded_links(index, ref)
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for link in links:
        split = schema.split_for(link["rel"], link["dir"], index["nodes"][link["other"]]["type"])
        grouped.setdefault((link["rel"], link["dir"], split), []).append(link)
    groups: list[dict] = []
    shown: set[str] = {ref}
    trimmed: dict[tuple[str, str, str], tuple[list[dict], bool]] = {}
    for key in sorted(grouped, key=lambda k: schema.group_sort_key(*k)):
        items = sorted(grouped[key], key=lambda l: _rank(index, l))
        truncated = len(items) > schema.GROUP_LIMIT
        items = items[: schema.GROUP_LIMIT]
        trimmed[key] = (items, truncated)
        shown.update(l["other"] for l in items)
    for key, (items, truncated) in trimmed.items():
        rel, direction, split = key
        out_items = []
        for link in items:
            out_items.append({
                "node": node_dto(index, link["other"]),
                "sure": bool(link["sure"]),
                "status_label": schema.status_label(rel, bool(link["sure"])),
                "note": schema.clip(link["note"], schema.NOTE_MAX_CHARS),
                "folded": bool(link["folded"]),
                "preview": _preview(index, link["other"], shown),
            })
        groups.append({
            "key": schema.group_key(rel, direction, split),
            "rel": rel,
            "label": schema.group_label(rel, direction, split),
            "truncated": truncated,
            "items": out_items,
        })
    return {"center": center, "groups": groups, "legend": schema.legend()}


def _preview(index: Mapping[str, Any], ref: str, exclude: set[str]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for link in sorted(_folded_links(index, ref), key=lambda l: _rank(index, l)):
        other = link["other"]
        if other in exclude or other in seen:
            continue
        seen.add(other)
        dto = preview_dto(index, other)
        if dto is not None:
            out.append(dto)
        if len(out) >= schema.PREVIEW_LIMIT:
            break
    return out


__all__ = ["build_index", "build_neighborhood", "node_dto", "preview_dto"]
