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
        node = _node(
            ref, schema.TYPE_STRATEGY, "", str(entry.get("name") or ""),
            line=str(body.get("move_line") or entry.get("summary") or ""), extra=extra,
            open_target={"kind": "strategy_card", "strategy_key": card_key},
            card_key=card_key, **common,
        )
        node["_concession"] = "" if sref.get("concession_varies") else str(sref.get("concession") or "")
        return node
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


def _note_item(text: Any, kind: Any, role_label: str = "", scope: Any = "", kind_label: Any = "") -> dict | None:
    """線に添える文 1 つ（``{role_label, text, kind[, scope][, kind_label]}``）。空・語彙外の種別は捨てる。

    ``kind_label`` は、出どころの層が自分の出所の印を持つとき（位置づけの引用）にだけ渡す。
    """
    value = " ".join(str(text or "").split())
    kind = str(kind or "")
    if not value or kind not in (schema.NOTE_KIND_PAPER, schema.NOTE_KIND_ANALYSIS):
        return None
    item = {"role_label": role_label, "text": value, "kind": kind}
    if str(kind_label or "").strip():
        item["kind_label"] = str(kind_label).strip()
    if kind == schema.NOTE_KIND_PAPER and str(scope or "") == schema.NOTE_SCOPE_PARAGRAPH:
        item["scope"] = schema.NOTE_SCOPE_PARAGRAPH
    return item


def _is_name_repeat(text: str, *names: Any) -> bool:
    """添える文が点の名前の繰り返しでしかないか（正規化して比べる・第 1 周 B3）。"""
    from core.knowledge_space.search import normalize

    value = normalize(schema.display_name(text))
    return bool(value) and any(value == normalize(schema.display_name(n)) for n in names if str(n or "").strip())


def _add_note(notes: list[dict], note: Mapping[str, Any]) -> None:
    """線に添える文を 1 つ足す。空白・大文字小文字・末尾の句点だけ違う同じ文は 1 つに畳む（第 2 周 X2）。

    畳むとき、片方が論文の文ならそちらを残す。役の名前が違う同じ文は役ごとに残す（攻略の読み取りの
    妨げと手放したものの同一は ``sources.merge_attack_notes`` が役の名前でまとめる）。
    """
    key = (str(note.get("role_label") or ""), schema.note_identity(note.get("text")))
    for i, cur in enumerate(notes):
        if (str(cur.get("role_label") or ""), schema.note_identity(cur.get("text"))) == key:
            if cur.get("kind") != schema.NOTE_KIND_PAPER and note.get("kind") == schema.NOTE_KIND_PAPER:
                notes[i] = dict(note)
            return
    notes.append(dict(note))


class _Edges:
    def __init__(self) -> None:
        self._edges: dict[tuple[str, str, str], dict] = {}

    def add(self, rel: str, a: str, b: str, *, sure: bool, notes: list[dict] | None = None,
            perspective: str = "", concession: str = "", step: str = "") -> None:
        if a == b:
            return
        key = (rel, a, b)
        cur = self._edges.get(key)
        if cur is None:
            cur = {"rel": rel, "a": a, "b": b, "sure": bool(sure), "notes": [],
                   "perspectives": [], "concessions": [], "step": ""}
            self._edges[key] = cur
        elif sure and not cur["sure"]:
            cur["sure"] = True
            # 確定の行の文を候補の行の文より先に（確定の行に文があれば置き換える）。
            if notes:
                cur["notes"] = []
        for note in notes or []:
            _add_note(cur["notes"], note)
        if perspective and perspective not in cur["perspectives"]:
            cur["perspectives"].append(perspective)
        if concession and concession not in cur["concessions"]:
            cur["concessions"].append(concession)
        if step and not cur["step"]:
            cur["step"] = step

    def values(self) -> list[dict]:
        return list(self._edges.values())


def build_index(material: Mapping[str, Any]) -> dict:
    """材料 → 索引 ``{nodes: {ref: node}, adj: {ref: [link]}, parent_of: {ref: ref}}``。"""
    from core.attack_patterns import resolve as ak_resolve
    from core.method_cards import vocab as mc_vocab

    visible = {str(d).lower() for d in material.get("visible_document_ids") or []}
    nodes: dict[str, dict] = {}
    edges = _Edges()

    # 論文（読めるものだけ）。題の見分けと「同じ論文の別の取り込み」は既存の正本を呼ぶ（第 1 周 B2）。
    titles, paper_key = _paper_titles_and_keys(material, visible)
    for doc_id, title in titles.items():
        ref = schema.paper_ref(doc_id)
        node = _node(ref, schema.TYPE_PAPER, "", title or schema.UNTITLED_PAPER,
                     solid=True, provenance=schema.PROVENANCE_PAPER,
                     open_target={"kind": "graph_review", "document_id": doc_id,
                                  "title": title or schema.UNTITLED_PAPER})
        node["fill"] = schema.PAPER_FILL
        node["_paper_key"] = paper_key.get(doc_id, doc_id)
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
            rnode["_where"] = schema.EXTRA_DOMAIN.format(name=domain_name)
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
                cnode["_where"] = schema.SEARCH_WHERE_SEP.join(
                    [schema.EXTRA_DOMAIN.format(name=domain_name), schema.EXTRA_REGION.format(name=rlabel)])
                nodes[cref] = cnode
                edges.add(schema.REL_CONTAINS, rref, cref, sure=True)

    # 現れる（エントリ → 論文）
    for app in material.get("appearances") or []:
        a = schema.entry_ref(app.get("entry_id"))
        b = schema.paper_ref(app.get("document_id"))
        if a in nodes and b in nodes:
            edges.add(schema.REL_APPEARS, a, b, sure=bool(app.get("sure")),
                      notes=_appearance_notes(app, nodes[a]),
                      concession=str(app.get("concession_kind") or ""))
    for app in material.get("method_appearances") or []:
        a = method_by_card.get(str(app.get("card_key") or ""))
        b = schema.paper_ref(app.get("document_id"))
        if a and b in nodes:
            edges.add(schema.REL_APPEARS, a, b, sure=bool(app.get("sure")),
                      notes=_appearance_notes(app, nodes[a]), step=str(app.get("step") or ""))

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
            edges.add(schema.REL_PLACED, a, b, sure=bool(placement.get("sure")),
                      notes=_appearance_notes(placement, nodes[a]),
                      perspective=str(placement.get("perspective") or ""))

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
        common = {"rel": edge["rel"], "sure": edge["sure"], "notes": list(edge["notes"]),
                  "perspectives": list(edge["perspectives"]), "concessions": list(edge["concessions"]),
                  "step": edge["step"]}
        adj[edge["a"]].append({"other": edge["b"], "dir": schema.DIR_OUT, **common})
        adj[edge["b"]].append({"other": edge["a"], "dir": schema.DIR_IN, **common})

    _compute_fill(nodes, adj)
    for ref, links in adj.items():
        if any(l["rel"] in (schema.REL_FAMILY, schema.REL_CONTAINS) and l["dir"] == schema.DIR_OUT for l in links):
            nodes[ref]["has_children"] = True
    return {"nodes": nodes, "adj": adj, "parent_of": parent_of}


def _paper_titles_and_keys(material: Mapping[str, Any], visible: set[str]) -> tuple[dict[str, str], dict[str, str]]:
    """``({document_id: 画面の題}, {document_id: 同じ論文の代表 document_id})``（読める論文だけ）。

    ``document_rows`` があれば、題は ``core.workbench.titles.display_titles``（重なるときだけ形式と
    取り込み日を添える）、同じ論文は ``core.document_refs.representative_document_ids``（論文の海・
    カテゴリギャップと同じ規則）。無ければ ``documents`` の題のまま・各論文が自分の代表。
    """
    rows = [r for r in material.get("document_rows") or [] if str(r.get("id") or "").lower() in visible]
    if rows:
        from core.document_refs import representative_document_ids
        from core.workbench.titles import display_titles

        norm = [dict(r, id=str(r.get("id") or "").lower()) for r in rows]
        arxiv_titles = {str(r.get("arxiv_id") or ""): str(r.get("arxiv_title") or "")
                        for r in norm if r.get("arxiv_id") and r.get("arxiv_title")}
        shown = display_titles(norm, arxiv_titles)
        titles = {doc: " ".join(str(t or "").split()) for doc, t in shown.items()}
        reps = representative_document_ids([
            {"document_id": r["id"], "source_url": r.get("source_url"), "filename": r.get("filename"),
             "title": r.get("title")}
            for r in norm
        ])
        return titles, reps
    titles = {}
    for doc_id, title in (material.get("documents") or {}).items():
        doc_id = str(doc_id).lower()
        if doc_id in visible:
            titles[doc_id] = str(title or "").strip()
    return titles, {d: d for d in titles}


def _appearance_notes(app: Mapping[str, Any], node: Mapping[str, Any]) -> list[dict]:
    """読み取りの行 → 線に添える文の列（名前の繰り返しは落とす）。"""
    raw = app.get("notes")
    items: list[dict] = []
    if isinstance(raw, list) and raw:
        for n in raw:
            if isinstance(n, Mapping):
                item = _note_item(n.get("text"), n.get("kind"), str(n.get("role_label") or ""), n.get("scope"))
                if item:
                    items.append(item)
    else:
        item = _note_item(app.get("note"), app.get("note_kind") or schema.NOTE_KIND_PAPER,
                          kind_label=app.get("note_kind_label"))
        if item:
            items.append(item)
    names = [node.get("name"), *(node.get("_aliases") or [])]
    return [i for i in items if not _is_name_repeat(i["text"], *names)]


def _compute_fill(nodes: dict[str, dict], adj: dict[str, list[dict]]) -> None:
    for ref, node in nodes.items():
        if node["type"] == schema.TYPE_PAPER:
            continue
        # 同じ論文の別の取り込み（PDF 版と TeX 版など）は 1 本と数える（第 1 周 B2）。
        if node["type"] == schema.TYPE_FIELD:
            papers = {_paper_key(nodes, l["other"]) for l in adj[ref] if l["rel"] == schema.REL_PLACED}
            node["fill"] = schema.field_fill(len(papers))
            continue
        confirmed = {_paper_key(nodes, l["other"]) for l in adj[ref] if l["rel"] == schema.REL_APPEARS and l["sure"]}
        candidate = {_paper_key(nodes, l["other"]) for l in adj[ref] if l["rel"] == schema.REL_APPEARS} - confirmed
        node["fill"] = schema.entry_fill(len(confirmed), len(candidate))
    # 下の最も濃い段まで上げる（名前のある手法 → 型 → 族・概念 → 領域）。段は高々 3。
    for _ in range(3):
        for ref, links in adj.items():
            for link in links:
                if link["rel"] in (schema.REL_FAMILY, schema.REL_CONTAINS) and link["dir"] == schema.DIR_OUT:
                    child = nodes[link["other"]]
                    if child["fill"] > nodes[ref]["fill"]:
                        nodes[ref]["fill"] = child["fill"]


def _paper_key(nodes: Mapping[str, Mapping[str, Any]], ref: str) -> str:
    return str((nodes.get(ref) or {}).get("_paper_key") or ref)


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


def _note_dto(note: Mapping[str, Any], limit: int = schema.NOTE_MAX_CHARS) -> dict:
    kind = str(note.get("kind") or schema.NOTE_KIND_NONE)
    return {"role_label": str(note.get("role_label") or ""),
            "text": schema.clip(note.get("text"), limit),
            "kind": kind,
            "kind_label": str(note.get("kind_label") or "")
            or schema.note_kind_label(kind, str(note.get("scope") or ""))}


def _context_facts(index: Mapping[str, Any], center: str, link: Mapping[str, Any]) -> list[str]:
    """線ごとの文脈の事実（観点・この論文の手放すもの）。"""
    from core.attack_patterns import vocab as ak_vocab
    from core.landscape.schema import perspective_label

    facts: list[str] = []
    perspectives = [perspective_label(p) for p in link.get("perspectives") or [] if p]
    if perspectives:
        facts.append(schema.CONTEXT_PERSPECTIVE.format(names="・".join(perspectives)))
    nodes = index["nodes"]
    other = nodes[link["other"]]
    if nodes[center]["type"] == schema.TYPE_PAPER and other["type"] == schema.TYPE_STRATEGY:
        card = str(other.get("_concession") or "")
        for kind in link.get("concessions") or []:
            name = ak_vocab.concession_name(kind)
            if not name:
                continue
            if card and card != kind and ak_vocab.concession_name(card):
                facts.append(schema.CONTEXT_CONCESSION_HERE_DIFFERS.format(
                    name=name, card=ak_vocab.concession_name(card)))
            else:
                facts.append(schema.CONTEXT_CONCESSION_HERE.format(name=name))
    return facts


def _item_open(index: Mapping[str, Any], center: str, link: Mapping[str, Any]) -> dict | None:
    """行き先を開くときの文脈（中心が論文で、手法・攻略の型のカードを開くときだけ論文と手順を渡す）。"""
    nodes = index["nodes"]
    if nodes[center]["type"] != schema.TYPE_PAPER:
        return None
    target = nodes[link["other"]].get("_open") or {}
    if target.get("kind") not in ("method_card", "strategy_card"):
        return None
    out = dict(target)
    out["document_id"] = center.split(":", 1)[1]
    if link.get("step") and target.get("kind") == "method_card":
        # 番地のキーは step_ref（"step" は表示投影で内部 ID として置き換わる）。
        out["step_ref"] = link["step"]
    return out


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
                           "notes": [] if folded else list(link.get("notes") or []), "folded": folded,
                           "perspectives": list(link.get("perspectives") or []),
                           "concessions": list(link.get("concessions") or []),
                           "step": "" if folded else str(link.get("step") or "")}
            order.append(key)
            continue
        if link["sure"] and not cur["sure"]:
            cur["sure"] = True
        for field in ("perspectives", "concessions"):
            for value in link.get(field) or []:
                if value not in cur[field]:
                    cur[field].append(value)
        if not folded:
            cur["folded"] = False
            for note in link.get("notes") or []:
                _add_note(cur["notes"], note)
            if link.get("step") and not cur["step"]:
                cur["step"] = str(link["step"])
    return [merged[k] for k in order]


def build_neighborhood(index: Mapping[str, Any], ref: str, *, note_limit: int = schema.NOTE_MAX_CHARS,
                       origin: str | None = None) -> dict | None:
    """1 つの点と、その 1 つ先（まとまりごと・40 件まで）と予告。点が無ければ ``None``（route は 404）。

    ``note_limit`` = 線に添える文の上限（画面 160 字・対話の材料 400 字）。``origin`` = 来た元の論文の参照
    （中心も論文のときだけ ``shared_with_origin`` を足す。存在しない参照の扱いは route が決める）。
    """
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
            notes = [_note_dto(n, note_limit) for n in link.get("notes") or []]
            first = notes[0] if notes else None
            kind = first["kind"] if first else schema.NOTE_KIND_NONE
            item = {
                "node": node_dto(index, link["other"]),
                "sure": bool(link["sure"]),
                "status_label": schema.status_label(rel, bool(link["sure"])),
                "note": first["text"] if first else "",
                "note_kind": kind,
                "note_kind_label": first["kind_label"] if first else schema.note_kind_label(kind),
                "notes": notes,
                "context_facts": _context_facts(index, ref, link),
                "folded": bool(link["folded"]),
                "preview": _preview(index, link["other"], shown),
            }
            fact = _row_fact(index, ref, link, kind)
            if fact:
                item["note_fact"] = fact
            open_ctx = _item_open(index, ref, link)
            if open_ctx is not None:
                item["open"] = open_ctx
            out_items.append(item)
        groups.append({
            "key": schema.group_key(rel, direction, split),
            "rel": rel,
            "label": schema.group_label(rel, direction, split),
            "truncated": truncated,
            "items": out_items,
        })
    dto = {"center": center, "groups": groups, "legend": schema.legend()}
    shared = shared_with_origin(index, ref, origin) if origin else None
    if shared is not None:
        dto["shared_with_origin"] = shared
    return dto


def _row_fact(index: Mapping[str, Any], center: str, link: Mapping[str, Any], note_kind: str) -> str:
    """注記の無い行の事実文（中心が部品で相手が論文の行だけ — 第 2 周 X6）。"""
    nodes = index["nodes"]
    if note_kind != schema.NOTE_KIND_NONE:
        return ""
    if nodes[center]["type"] in (schema.TYPE_PAPER, schema.TYPE_FIELD):
        return ""
    if link.get("rel") != schema.REL_APPEARS or nodes[link["other"]]["type"] != schema.TYPE_PAPER:
        return ""
    return schema.FACT_ROW_NO_PAPER_TEXT


#: 重なりを数える 1 つ先の種類（論文どうしは重なりと言わない）。
_SHARED_TYPES: tuple[str, ...] = (schema.TYPE_FIELD, schema.TYPE_STRATEGY, schema.TYPE_METHOD,
                                  schema.TYPE_EQUATION, schema.TYPE_PART)


def shared_with_origin(index: Mapping[str, Any], center: str, origin: str) -> dict | None:
    """来た元の論文 ``origin`` と、いまの論文 ``center`` の 1 つ先で重なる点（名前の列挙・数を出さない — 第 2 周 X7）。

    どちらかが論文でない・同じ論文・索引に無いときは ``None``。重なり = 両方の 1 つ先（名前のある手法は
    親の型へ畳んだあと）に在る分野・攻略の型・手法・式の形・そのほかの部品。``sure`` は両方の線が確定のとき。
    """
    nodes = index.get("nodes") or {}
    if (center == origin or center not in nodes or origin not in nodes
            or nodes[center]["type"] != schema.TYPE_PAPER or nodes[origin]["type"] != schema.TYPE_PAPER):
        return None
    mine = {l["other"]: l["sure"] for l in _folded_links(index, center)}
    theirs = {l["other"]: l["sure"] for l in _folded_links(index, origin)}
    both = [r for r in mine if r in theirs and nodes[r]["type"] in _SHARED_TYPES]
    both.sort(key=lambda r: (_SHARED_TYPES.index(nodes[r]["type"]), 0 if (mine[r] and theirs[r]) else 1,
                             nodes[r]["name"], r))
    truncated = len(both) > schema.SHARED_LIMIT
    items = [{"ref": r, "name": nodes[r]["name"], "type_label": nodes[r]["type_label"],
              "sure": bool(mine[r] and theirs[r])} for r in both[: schema.SHARED_LIMIT]]
    origin_name = nodes[origin]["name"]
    if not items:
        fact = schema.SHARED_FACT_NONE.format(origin=origin_name)
    elif all(i["sure"] for i in items):
        fact = schema.SHARED_FACT.format(origin=origin_name)
    else:
        fact = schema.SHARED_FACT_CANDIDATE.format(origin=origin_name)
    return {"origin_ref": origin, "origin_name": origin_name, "items": items, "truncated": truncated, "fact": fact}


def appearance_in_paper(index: Mapping[str, Any], ref: str, paper: str) -> str:
    """点 ``ref`` が論文 ``paper`` に現れるか（``"sure"`` / ``"candidate"`` / ``""``）。名前のある手法は親へ畳む。"""
    if ref == paper:
        return ""
    best = ""
    for link in _folded_links(index, paper):
        if link["other"] == ref:
            if link["sure"]:
                return "sure"
            best = "candidate"
    return best


def same_field_papers(index: Mapping[str, Any], paper: str, *, exclude: Iterable[str] = ()) -> list[tuple[str, str]]:
    """論文 ``paper`` と同じ分野（領域・概念）に位置づく論文 ``[(paper_ref, field_name)]``（決定論の順・2 つ先）。

    同じ論文の別の取り込みは 1 つにまとめる（``_paper_key``）。順は 確定の位置づけ → 分野の名前 → 論文の名前。
    """
    nodes = index.get("nodes") or {}
    if nodes.get(paper, {}).get("type") != schema.TYPE_PAPER:
        return []
    skip = set(exclude) | {paper}
    skip_keys = {_paper_key(nodes, r) for r in skip if r in nodes}
    found: dict[str, tuple] = {}
    fields = sorted((l for l in index["adj"].get(paper) or [] if l["rel"] == schema.REL_PLACED),
                    key=lambda l: (0 if l["sure"] else 1, nodes[l["other"]]["name"], l["other"]))
    for fl in fields:
        field = fl["other"]
        for pl in index["adj"].get(field) or []:
            other = pl["other"]
            if pl["rel"] != schema.REL_PLACED or other in skip or nodes[other]["type"] != schema.TYPE_PAPER:
                continue
            key = _paper_key(nodes, other)
            if key in skip_keys:
                continue
            rank = (0 if (fl["sure"] and pl["sure"]) else 1, nodes[field]["name"], nodes[other]["name"], other)
            if key not in found or rank < found[key][0]:
                found[key] = (rank, other, nodes[field]["name"])
    ordered = sorted(found.values())
    return [(other, field_name) for _rank, other, field_name in ordered[: schema.SAME_FIELD_PAPER_LIMIT]]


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
            dto["sure"] = bool(link["sure"])
            out.append(dto)
        if len(out) >= schema.PREVIEW_LIMIT:
            break
    return out


__all__ = ["appearance_in_paper", "build_index", "build_neighborhood", "node_dto", "preview_dto",
           "same_field_papers", "shared_with_origin"]
