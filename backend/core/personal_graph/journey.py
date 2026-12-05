"""個人知識ネットワークの旅の経路探索（Journey, Phase P-2）。

設計の正本は ``docs/features/personal_knowledge_network_design.md`` §6。
非LLM・決定論的な traversal で、以下の5区間を辿る:

```
本人ノード（起点）
  → [1] 論文ローカルグラフ（theory_component_graphs.graph_json、main layer）
  → [2] element_identity_links（confirmed のみ・PN-6）
  → [3] L層ハブ（library_entries）→ 他インスタンス（当該コース内限定）
  → [4] atlas 骨格 node（topic binding）
  → [5] atlas node 近傍にある本人の別ノード
```

``derive.py`` と同じ流儀で純粋部/DB部を分離する: :func:`build_journey` は
モジュールトップで ``core.personal_graph.schema`` と標準ライブラリのみ import する
純粋関数（fake データだけでユニットテストできる）。:func:`journey_for_node` が
唯一の DB 起点で、``core.personal_graph.queries`` / ``core.personal_graph.derive`` を
関数内で遅延 import する。

境界（PN-5）: ``MAX_FANOUT_PER_SEGMENT`` / ``MAX_STEPS`` で fan-out・深さを固定する。
順序は決定論キー（created_at, id）。乱数・現在時刻に依存しない。

PN-6（リンクは confirmed のみ辿る）: 本モジュールは
``core.deliberation.identity_links.confirmed_links_for_document`` /
``list_for_shared_part``（confirmed のみへ絞り込み済み）を ``queries.py`` 経由でのみ読み、
confirmed 以外の状態にある同一性リンクを traversal の根拠にしない。

**Phase P-2 拡張（コース横断の橋）**: 上記の :func:`build_journey` / :func:`journey_for_node`
は単一コーススコープを一切変更しない（既存テスト保護）。コース横断の旅は別の純粋関数
:func:`build_person_journey` + DB エントリポイント :func:`journey_for_person_node` として
追加する。差分は [3] のフィルタが「当該コース内限定」ではなく「呼び出し側が事前に
閲覧可否で絞り込んだ document 集合」になること、atlas 解決とアンカー完全一致を
本人の**全コース**の個人ネットワークに対して行うことの2点のみ。加えて、単一コース
スコープの :func:`journey_for_node` にも、起点ノードに別コースの同一アンカーが
存在するかどうかだけを伝える薄い ``cross_course_hint``（コース名・件数は伏せる）を追加する。
仕様の正本は ``/Users/Shared/issues/episteme_graph_personal_knowledge_network_ux_proposal.md``
§9 Phase P-2、および本書 §6 の縮退規則。
"""

from __future__ import annotations

from core.personal_graph.schema import (
    ANCHOR_TYPE_COMPONENT,
    ANCHOR_TYPE_TOPIC,
    NODE_KIND_LABELS,
    PersonalNetwork,
    PersonalNode,
)

# ---------------------------------------------------------------------------
# 境界（PN-5）
# ---------------------------------------------------------------------------

MAX_FANOUT_PER_SEGMENT = 5
MAX_STEPS = 12

# structure_anchor 由来の "claim" は core.personal_graph.schema に定数が無く、
# derive.py でも生文字列のまま使われている（_reconstruction_node 参照）ため、ここでも
# 同じ慣例に合わせて生文字列で扱う。
_ANCHOR_CLAIM = "claim"

# [1]〜[3]（論文ローカルグラフ・同一性リンク・L層ハブ）を辿れるのは、起点アンカーが
# 具体的な論文内インスタンス（component/claim）を指しているときだけ。topic 粒度に
# 縮退したアンカーは document を特定できないため、これらの区間を飛ばして [4] へ直行する
# （設計書 §6 の縮退規則）。
_DOCUMENT_LOCAL_ANCHOR_TYPES = (ANCHOR_TYPE_COMPONENT, _ANCHOR_CLAIM)

_FRONTIER_NOTE = "ここから先はまだ道が無い（この要素の同一性リンクが未確定）"

# ---------------------------------------------------------------------------
# 事実文・notice（「いまここの周り」§11 の原理を旅へ水平展開したもの:
# 縮退は主経路・粗い対応は隠さず粗いとラベルして見せる・欠落は事実文 + 出口で
# 行き止まりにしない）。助言・評価・数値は書かない（PN-4/PMN-5）。
# ---------------------------------------------------------------------------

#: 旅の steps が1件も組めなかったときの事実文（``journey_for_person_node`` のみで付く）。
NOTICE_JOURNEY_EMPTY = "この記録からたどれる道は、まだ記録されていません。"

#: [1'] topic 粒度に縮退したアンカーの範囲エントリ（前置き）。1点の帰属を主張しない。
FACT_TOPIC_RANGE_PREAMBLE = (
    "このトピック『{topic_label}』の教材が触れている理論構成をたどります（トピック単位の対応）。"
)
FACT_TOPIC_RANGE_PREAMBLE_NO_LABEL = (
    "このトピックの教材が触れている理論構成をたどります（トピック単位の対応）。"
)

#: [1'] 範囲エントリの各行。
FACT_TOPIC_RANGE_NODE = "論文『{title}』の理論構成『{label}』に触れています。"

#: [1'] の「直前の引用」段（焦点論文 FD1）: トピック⇄claim の対応が引けない痕跡
#: （議論 ``_discussion`` など）で、この問いへの回答が引用した論文の理論構成を範囲として
#: たどる（第 17 周 D1）。どこに触れたかは主張しない（論文単位の対応）。
FACT_CITED_RANGE_PREAMBLE = (
    "この問いへの回答が引用した論文の理論構成をたどります（論文単位の対応）。"
)
FACT_CITED_RANGE_NODE = "論文『{title}』には理論構成『{label}』があります。"

#: [1'] のコース外の論文議論（センチネル ``_doc:``）段（IK-1257）: 議論した 1 論文が対象と
#: 決まっているので、その論文の理論構成をたどる（どこに触れたかは主張しない）。
FACT_DOCUMENT_RANGE_PREAMBLE = (
    "コース外で議論したこの論文の理論構成をたどります（論文単位の対応）。"
)

#: [1'] の後の論文単位の共通部品の糸（IK-1257）。confirmed 同一性リンク → active な部品 →
#: 他の閲覧可能な論文。主語は論文で、この記録の位置は主張しない（帰属の偽装をしない）。
FACT_RANGE_PAPER_SHARED_PART = (
    "論文『{own}』の中の共通部品『{name}』は、論文『{title}』にも現れます（論文どうしの対応です）。"
)

#: 区画（segment）に帰属した問いで、区画の本文に埋め込まれた部品が一意のときの前置き
#: （IK-0920 ④。決定論 — 区画に部品が 1 つだけ埋め込まれている事実だけを言う）。
FACT_SEGMENT_COMPONENT = "教材の選んだ箇所に埋め込まれた部品『{label}』からたどります。"
#: 区画経由の [2] の事実文（主語は問いではなく埋め込まれた部品）。
FACT_SEGMENT_SHARED_PART = "部品『{label}』は共通部品『{name}』の教材での表れとして教員が確かめています"

#: 区画アンカーの型（structure_anchor の語彙。schema に定数が無いので生文字列）。
_ANCHOR_SEGMENT = "segment"

#: タイトルが引けない document のラベル（捏造しない・件数に言及しない）。
_UNTITLED_DOCUMENT_LABEL = "この教材"

# 訳語の正本は schema.NODE_KIND_LABELS（表を複製しない）。旧名は後方互換のため残す。
_NODE_KIND_JA = NODE_KIND_LABELS


def _node_kind_ja(node: PersonalNode) -> str:
    return _NODE_KIND_JA.get(node.node_kind, "要素")


def _sort_key(row: dict) -> tuple:
    """(created_at, id) の決定論順キー（derive.py と同じ規約）。"""
    return (str(row.get("created_at") or ""), str(row.get("id") or ""))


def _main_node_label(node: dict) -> str:
    """学習者に見せる main ノード名（IK-0546: 英語の stage 名を日本語の段名へ）。

    graph_json の ``label`` は #308 の規律で英語の stage 表示名のまま。訳語の正本は
    ``core.element_vocab``（純データ）で、stage に引けないラベルはそのまま返す。
    """
    from core.element_vocab import theory_stage_display_label

    return theory_stage_display_label(node.get("label"))


def _find_main_node(nodes: list[dict], anchor_type: str, anchor_id: str) -> dict | None:
    """anchor（component_id / claim_id）を含む main layer node を探す。

    - component: main node 自身の ``component_id`` が anchor と一致するか、
      anchor が main node の ``member_component_ids``（equation_detail 層の子ノード ID
      群。TheoryOperationGraph は式単位の step を theory stage 単位の main node に集約する
      — CLAUDE.md TheoryOperationGraph 節参照）に含まれる場合に一致とみなす。
    - claim: anchor が main node の ``linked_claim_ids`` に含まれる場合に一致とみなす。

    複数一致しうる場合は決定論順（display_order, component_id）で最初の1件を採用する。
    """
    main_nodes = [n for n in nodes if str(n.get("graph_layer") or "main") == "main"]
    main_nodes.sort(key=lambda n: (int(n.get("display_order") or 0), str(n.get("component_id") or "")))
    for node in main_nodes:
        if anchor_type == ANCHOR_TYPE_COMPONENT:
            if str(node.get("component_id") or "") == anchor_id:
                return node
            member_ids = [str(m) for m in (node.get("member_component_ids") or [])]
            if anchor_id in member_ids:
                return node
        else:
            linked_claims = [str(c) for c in (node.get("linked_claim_ids") or [])]
            if anchor_id in linked_claims:
                return node
    return None


def _adjacent_main_nodes(local_graph: dict, main_id: str, nodes_by_id: dict[str, dict]) -> list[dict]:
    """main_id を持つ main node に 1 hop で隣接する、他の main layer node を決定論順で返す。"""
    edges = local_graph.get("edges") if isinstance(local_graph.get("edges"), list) else []
    neighbor_ids: list[str] = []
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        src = str(edge.get("source_component_id") or edge.get("source") or "")
        tgt = str(edge.get("target_component_id") or edge.get("target") or "")
        if src == main_id and tgt and tgt != main_id and tgt not in neighbor_ids:
            neighbor_ids.append(tgt)
        elif tgt == main_id and src and src != main_id and src not in neighbor_ids:
            neighbor_ids.append(src)
    neighbor_ids.sort()
    result: list[dict] = []
    for node_id in neighbor_ids:
        node = nodes_by_id.get(node_id)
        if node is not None and str(node.get("graph_layer") or "main") == "main":
            result.append(node)
    return result


def _resolved_atlas_node_id(node: PersonalNode, topic_atlas: dict[str, str]) -> str | None:
    """[4]/[5] で使う atlas_node_id の解決。

    アンカー自身が atlas_node_id を持つ場合（topic 粒度に縮退した N1/N3）はそれを使い、
    無ければ ``topic_id`` からコース⇄地図バインディングで解決する（component/claim/構造
    アンカー付きの N2 等、アンカー自体には atlas_node_id が乗らないノードのフォールバック）。
    """
    return node.anchor.atlas_node_id or topic_atlas.get(str(node.topic_id or "")) or None


def _segment_component(anchor_type: str, segment_component: dict | None) -> dict | None:
    """区画アンカーに一意の埋め込み部品が解決されていればその dict（無ければ None）。"""
    if anchor_type != _ANCHOR_SEGMENT or not isinstance(segment_component, dict):
        return None
    if not str(segment_component.get("component_id") or "").strip():
        return None
    return segment_component


def _segment_preamble_step(segment_component: dict, start_node: PersonalNode) -> dict:
    # ref は既存の種別（起点の痕跡）に揃える — 画面の種別ラベル表を増やさない。
    label = str(segment_component.get("label") or "") or "この部品"
    return {
        "fact": FACT_SEGMENT_COMPONENT.format(label=label),
        "ref": {
            "kind": "personal_node",
            "id": start_node.id,
            "label": start_node.label,
            "course_id": start_node.course_id,
        },
    }


def build_journey(
    start_node: PersonalNode,
    network: PersonalNetwork,
    local_graph: dict,
    identity_links: list[dict],
    library_entries: dict[str, dict],
    topic_atlas: dict[str, str],
    course_document_ids: set,
    *,
    segment_component: dict | None = None,
) -> dict:
    """§6 の旅の traversal 本体（純粋関数・非LLM・決定論）。

    ``segment_component``（kw-only・既定 None = 従来どおり）は区画（segment）に帰属した
    起点で、区画の本文に埋め込まれた部品が一意に解決できたときの ``{"component_id",
    "label"}``。このときだけ [2][3] をその部品の確定リンクから辿る（IK-0920 ④）。

    引数はすべて事前に読み込み済みのプレーンなデータ（dict/list/set）で、DB へは一切
    アクセスしない。呼び出し側（:func:`journey_for_node`）の責務:

    - ``local_graph``: 起点アンカーが component/claim のときの、対応する document の
      theory_component_graphs.graph_json（無関係なら ``{}``）。
    - ``identity_links``: 起点要素（component/claim）に対応する confirmed 同一性リンクのみ
      （PN-6。confirmed 以外の状態のものは含まれない）。既に決定論順・fan-out 上限で絞り込み済み
      だが、本関数側でも再度上限を適用する（fake データのみで fan-out の切り詰めを
      ユニットテストできるようにするため）。
    - ``library_entries``: ``identity_links`` に現れる shared_part_id →
      ``{"name": str, "other_documents": [{"document_id": str, "title": str}, ...]}``。
      ``other_documents`` はコース内限定でフィルタ**する前**の候補（コース内限定の
      fail-closed フィルタは本関数が ``course_document_ids`` を使って行う）。
    - ``topic_atlas``: ``queries.fetch_topic_atlas_binding`` と同じ形（topic_id → atlas_node_id）。
    - ``course_document_ids``: 当該コースの sources に含まれる document_id 集合
      （[3] のコース内限定フィルタに使う。§6 の権限規則のサブセット = v1 は当該コース内に限定する）。

    戻り値は ``{"steps": [...], "frontier_note": str | None, "truncated": bool}``。
    """
    steps: list[dict] = []
    frontier_note: str | None = None

    anchor = start_node.anchor
    anchor_type = anchor.anchor_type
    anchor_id = anchor.anchor_id
    kind_ja = _node_kind_ja(start_node)

    # ---- [1] 論文ローカルグラフ -------------------------------------------------
    if anchor_type in _DOCUMENT_LOCAL_ANCHOR_TYPES and isinstance(local_graph, dict):
        all_nodes = [
            n for n in (local_graph.get("nodes") or [])
            if isinstance(n, dict) and n.get("component_id")
        ]
        nodes_by_id = {str(n["component_id"]): n for n in all_nodes}
        main_node = _find_main_node(all_nodes, anchor_type, anchor_id)
        if main_node is not None:
            main_id = str(main_node.get("component_id") or "")
            main_label = _main_node_label(main_node) or main_id
            steps.append({
                "fact": f"この{kind_ja}は理論構成『{main_label}』の一部です",
                "ref": {"kind": "graph_node", "id": main_id, "label": main_label},
            })
            neighbors = _adjacent_main_nodes(local_graph, main_id, nodes_by_id)
            for neighbor in neighbors[:MAX_FANOUT_PER_SEGMENT]:
                n_label = _main_node_label(neighbor) or str(neighbor.get("component_id") or "")
                steps.append({
                    "fact": f"『{main_label}』は『{n_label}』ともつながっています",
                    "ref": {
                        "kind": "graph_node",
                        "id": str(neighbor.get("component_id") or ""),
                        "label": n_label,
                    },
                })

    # ---- [2] 同一性リンク（confirmed のみ・PN-6） + [3] L層ハブ → 他インスタンス ----
    # 区画に帰属した起点は、区画に埋め込まれた部品が一意のときだけその部品から辿る（IK-0920 ④）。
    seg_component = _segment_component(anchor_type, segment_component)
    if seg_component is not None:
        steps.append(_segment_preamble_step(seg_component, start_node))
    if anchor_type in _DOCUMENT_LOCAL_ANCHOR_TYPES or seg_component is not None:
        capped_links = sorted(identity_links, key=_sort_key)[:MAX_FANOUT_PER_SEGMENT]

        shared_part_ids_in_order: list[str] = []
        for link in capped_links:
            shared_part_id = str(link.get("shared_part_id") or "")
            if not shared_part_id:
                continue
            entry = library_entries.get(shared_part_id)
            if entry is None:
                # active な library_entry としてハブ化できなかった shared_part
                # （retired・存在しない）。§6/§10「L層ハブとして使うのは active 行のみ」の
                # 前提条件を満たさないため、この shared_part を経由した hop は一切生成しない
                # （generic な「共通部品」名へのフォールバックもしない）。
                continue
            name = entry.get("name") or "共通部品"
            if seg_component is not None:
                fact_2 = FACT_SEGMENT_SHARED_PART.format(
                    label=str(seg_component.get("label") or "") or "この部品", name=name
                )
            else:
                fact_2 = f"この{kind_ja}は共通部品『{name}』の教材での表れとして確認されています"
            steps.append({
                "fact": fact_2,
                "ref": {"kind": "shared_part", "id": shared_part_id, "label": name},
            })
            if shared_part_id not in shared_part_ids_in_order:
                shared_part_ids_in_order.append(shared_part_id)

        if not shared_part_ids_in_order:
            # 同一性リンク区間から有効な（active な）ハブが1件も得られなかったときだけ、
            # 経路が途切れたことを正直に伝える（リンクが空だった場合と、リンクはあるが
            # すべて retired だった場合の両方をここに集約する。エラー・警告文体にしない。
            # D層「空欄は発見」と同族）。
            frontier_note = _FRONTIER_NOTE

        # [3]: 各 shared_part の他インスタンス。当該コースの sources に含まれる
        # document のみ（fail-closed: コース外は件数にも言及せず省く）。区間全体の
        # fan-out 上限は shared_part をまたいで合算する（1 shared_part あたりではない）。
        hub_hits: list[tuple[str, str, str]] = []  # (shared_part_name, document_id, title)
        for shared_part_id in shared_part_ids_in_order:
            entry = library_entries.get(shared_part_id) or {}
            name = entry.get("name") or "共通部品"
            for doc in entry.get("other_documents") or []:
                if isinstance(doc, dict):
                    doc_id = str(doc.get("document_id") or "")
                    title = str(doc.get("title") or "")
                else:
                    doc_id = str(doc or "")
                    title = ""
                if not doc_id or doc_id not in course_document_ids:
                    continue
                hub_hits.append((name, doc_id, title))
        for name, doc_id, title in hub_hits[:MAX_FANOUT_PER_SEGMENT]:
            label = title or "別の教材"
            steps.append({
                "fact": f"『{name}』は{label}にも現れます",
                "ref": {"kind": "document", "id": doc_id, "label": label},
            })

    # ---- [4] atlas 骨格 node ------------------------------------------------------
    atlas_node_id = _resolved_atlas_node_id(start_node, topic_atlas)
    if atlas_node_id:
        label = anchor.anchor_label or ""
        fact = f"地図の『{label}』にあります" if label else "地図の対応する場所にあります"
        steps.append({
            "fact": fact,
            "ref": {"kind": "atlas_node", "id": str(atlas_node_id), "label": label},
        })

        # ---- [5] atlas node 近傍にある本人の別ノード ------------------------------
        siblings = [
            other for other in network.nodes
            if other.id != start_node.id
            and _resolved_atlas_node_id(other, topic_atlas) == atlas_node_id
        ]
        siblings.sort(key=lambda n: (n.created_at, n.id))
        for sibling in siblings[:MAX_FANOUT_PER_SEGMENT]:
            steps.append({
                "fact": f"あなたの別の{_node_kind_ja(sibling)}『{sibling.label}』もこの近くにあります",
                "ref": {"kind": "personal_node", "id": sibling.id, "label": sibling.label},
            })

    truncated = len(steps) > MAX_STEPS
    if truncated:
        steps = steps[:MAX_STEPS]

    return {"steps": steps, "frontier_note": frontier_note, "truncated": truncated}


def _resolved_atlas_node_id_in_course(
    node: PersonalNode, atlas_by_course: dict[str, dict[str, str]],
) -> str | None:
    """``node.course_id`` に対応する atlas マップで :func:`_resolved_atlas_node_id` を解決する。

    コース横断では topic⇄atlas の binding がコースごとに異なるため、単一の ``topic_atlas``
    ではなく ``{course_id: {topic_id: atlas_node_id}}`` の中から自分のコースの分だけを見る。
    """
    course_topics = atlas_by_course.get(str(node.course_id or ""), {})
    return _resolved_atlas_node_id(node, course_topics)


def _same_non_topic_anchor(a: PersonalNode, b: PersonalNode) -> bool:
    """非 topic アンカーの (anchor_type, anchor_id) 完全一致か判定する（コース横断の同一視）。

    topic アンカーは topic_id が別コースでは無関係な値になり得るため、この関数の対象外
    （atlas 解決一致のみで判定する。呼び出し側が別途 :func:`_resolved_atlas_node_id_in_course`
    の一致を見る）。
    """
    anchor_a = a.anchor
    anchor_b = b.anchor
    return (
        anchor_a.anchor_type != ANCHOR_TYPE_TOPIC
        and bool(anchor_a.anchor_id)
        and anchor_b.anchor_type == anchor_a.anchor_type
        and anchor_b.anchor_id == anchor_a.anchor_id
    )


def _has_cross_course_sibling(
    start_node: PersonalNode,
    person_network: PersonalNetwork,
    atlas_by_course: dict[str, dict[str, str]],
) -> bool:
    """起点ノードに**別コース**の兄弟ノードが1件でも存在するか（純粋関数・真偽のみ）。

    提案書 §3.2-B「コース外の情報を完全に隠さず『以前の学習につながる道があります』と
    静かに提示し、本人が開いたときだけコース外へ移動する」の判定ロジック。
    :func:`journey_for_node` の ``cross_course_hint`` と :func:`_has_cross_course_sibling`
    自体のユニットテストの両方から呼ばれる。

    判定条件（いずれか）:
    - 非 topic アンカーの (anchor_type, anchor_id) 完全一致（:func:`_same_non_topic_anchor`）。
    - 解決済み atlas_node_id の一致（両者とも解決できたときのみ）。topic アンカー同士は
      topic_id の生文字列比較をしない——atlas 解決一致のみで判定する（無関係な topic_id が
      別コースで偶然一致しても誤判定しないため）。

    同一コース内の兄弟は対象外（それは単一コーススコープの旅 [5] の役割であり、この関数は
    「コース外に道があるか」だけを answer する）。
    """
    start_course_id = str(start_node.course_id or "")
    own_atlas_node_id = _resolved_atlas_node_id_in_course(start_node, atlas_by_course)

    for other in person_network.nodes:
        if other.id == start_node.id:
            continue
        other_course_id = str(other.course_id or "")
        if other_course_id == start_course_id:
            continue
        if _same_non_topic_anchor(start_node, other):
            return True
        other_atlas_node_id = _resolved_atlas_node_id_in_course(other, atlas_by_course)
        if own_atlas_node_id and other_atlas_node_id and own_atlas_node_id == other_atlas_node_id:
            return True
    return False


def build_person_journey(
    start_node: PersonalNode,
    network: PersonalNetwork,
    local_graph: dict,
    identity_links: list[dict],
    library_entries: dict[str, dict],
    atlas_by_course: dict[str, dict[str, str]],
    course_titles: dict[str, str],
    viewable_document_ids: set,
    *,
    topic_range: dict | None = None,
    segment_component: dict | None = None,
) -> dict:
    """§6 の旅の traversal（コース横断版・Phase P-2「コース横断の橋」）。

    :func:`build_journey`（単一コーススコープ）と全く同じ5区間モデルを、本人の**全コース**
    の個人ネットワーク（:func:`core.personal_graph.derive.derive_person_network` の結果）に
    対して辿る。``build_journey`` 自体は変更しない（既存37テストを保護する）。

    ``build_journey`` との差分は3点のみ:

    - [3] 他インスタンス hop のフィルタは ``course_document_ids``（当該コース限定）ではなく
      ``viewable_document_ids``（呼び出し側が ``can_view_document`` で事前フィルタ済みの
      閲覧可能 document 集合）を使う。コース横断で他コースの教材にも辿れるようにするが、
      閲覧不可な document への hop は黙って除外する（件数にも言及しない・PN-7）。
    - atlas 解決（[4]）は各ノード自身の ``course_id`` に対応する ``atlas_by_course`` の
      マップで行う（コースごとに topic⇄atlas binding が異なるため）。
    - [5] 近傍の本人ノードは**全コースの network.nodes**から探す。判定は「同じ解決済み
      atlas_node_id」または「非 topic アンカーの (anchor_type, anchor_id) 完全一致」の
      いずれか（:func:`_has_cross_course_sibling` と同じ条件セットだが、ここでは候補を
      列挙して事実文を組み立てる）。アンカー完全一致による兄弟は atlas 解決が無くても
      提示できる（[4] の atlas step が省かれる場合でも [5] のアンカー一致分だけは出る）。
      別コースのノードは元のコース文脈と表現を失わないよう、事実文に ``course_titles``
      から引いたコース名を含める（引けなければ「以前の学習」と表記する）。

    ``topic_range``（kw-only・既定 ``None``＝従来どおり）は topic 粒度に縮退した起点
    アンカー専用の [1'] 区間の材料で、``{"topic_label": str, "entries":
    [{"component_id", "label", "document_title"}, ...]}``。呼び出し側
    （:func:`_topic_range_for_node`）が ``topics[].linked_claim_ids`` →
    claim → main 層ノードという**AI 推定ゼロ**の決定論経路で解決したものだけを渡す。

    純粋関数・非LLM・決定論（PN-5）。fake データのみでユニットテストできる。
    """
    steps: list[dict] = []
    frontier_note: str | None = None

    anchor = start_node.anchor
    anchor_type = anchor.anchor_type
    anchor_id = anchor.anchor_id
    kind_ja = _node_kind_ja(start_node)

    # ---- [1'] topic 粒度に縮退したアンカーの範囲エントリ --------------------------
    # topic アンカーは1点の帰属を主張できないため、[1] の「この要素は理論構成『X』の
    # 一部です」ではなく「このトピックの教材が触れている理論構成」を**範囲**として
    # 列挙する（粗い対応を隠さず、粗いとラベルして見せる）。
    # topic では [2][3]（confirmed 同一性リンク → 共通部品ハブ）を実行しない — 粗い
    # トピック単位の対応から確定リンクへ飛ぶと、本人が確定していない帰属を確定の顔で
    # 見せることになる（帰属の偽装）。
    if anchor_type == ANCHOR_TYPE_TOPIC and isinstance(topic_range, dict):
        range_entries = [e for e in (topic_range.get("entries") or []) if isinstance(e, dict)]
        if range_entries:
            topic_label = str(topic_range.get("topic_label") or "")
            cited_basis = topic_range.get("basis") in ("cited", "document")
            if topic_range.get("basis") == "document":
                preamble = FACT_DOCUMENT_RANGE_PREAMBLE
            elif cited_basis:
                preamble = FACT_CITED_RANGE_PREAMBLE
            elif topic_label:
                preamble = FACT_TOPIC_RANGE_PREAMBLE.format(topic_label=topic_label)
            else:
                preamble = FACT_TOPIC_RANGE_PREAMBLE_NO_LABEL
            node_template = FACT_CITED_RANGE_NODE if cited_basis else FACT_TOPIC_RANGE_NODE
            steps.append({
                "fact": preamble,
                "ref": {
                    "kind": "personal_node",
                    "id": start_node.id,
                    "label": start_node.label,
                    "course_id": start_node.course_id,
                },
            })
            for entry in range_entries[:MAX_FANOUT_PER_SEGMENT]:
                entry_label = str(entry.get("label") or "")
                entry_title = str(entry.get("document_title") or "") or _UNTITLED_DOCUMENT_LABEL
                steps.append({
                    "fact": node_template.format(title=entry_title, label=entry_label),
                    "ref": {
                        "kind": "graph_node",
                        "id": str(entry.get("component_id") or ""),
                        "label": entry_label,
                    },
                })
            # 論文単位の共通部品の糸（呼び出し側が閲覧可否で絞り込み済み — IK-1257）。
            for link in (topic_range.get("paper_links") or [])[:MAX_FANOUT_PER_SEGMENT]:
                if not isinstance(link, dict) or not link.get("document_id"):
                    continue
                other_title = str(link.get("title") or "") or _UNTITLED_DOCUMENT_LABEL
                steps.append({
                    "fact": FACT_RANGE_PAPER_SHARED_PART.format(
                        own=str(link.get("own_title") or "") or _UNTITLED_DOCUMENT_LABEL,
                        name=str(link.get("name") or ""),
                        title=other_title,
                    ),
                    "ref": {"kind": "document", "id": str(link["document_id"]), "label": other_title},
                })

    # ---- [1] 論文ローカルグラフ -------------------------------------------------
    if anchor_type in _DOCUMENT_LOCAL_ANCHOR_TYPES and isinstance(local_graph, dict):
        all_nodes = [
            n for n in (local_graph.get("nodes") or [])
            if isinstance(n, dict) and n.get("component_id")
        ]
        nodes_by_id = {str(n["component_id"]): n for n in all_nodes}
        main_node = _find_main_node(all_nodes, anchor_type, anchor_id)
        if main_node is not None:
            main_id = str(main_node.get("component_id") or "")
            main_label = _main_node_label(main_node) or main_id
            steps.append({
                "fact": f"この{kind_ja}は理論構成『{main_label}』の一部です",
                "ref": {"kind": "graph_node", "id": main_id, "label": main_label},
            })
            neighbors = _adjacent_main_nodes(local_graph, main_id, nodes_by_id)
            for neighbor in neighbors[:MAX_FANOUT_PER_SEGMENT]:
                n_label = _main_node_label(neighbor) or str(neighbor.get("component_id") or "")
                steps.append({
                    "fact": f"『{main_label}』は『{n_label}』ともつながっています",
                    "ref": {
                        "kind": "graph_node",
                        "id": str(neighbor.get("component_id") or ""),
                        "label": n_label,
                    },
                })

    # ---- [2] 同一性リンク（confirmed のみ・PN-6） + [3] L層ハブ → 他インスタンス ----
    # 区画に帰属した起点は、区画に埋め込まれた部品が一意のときだけその部品から辿る（IK-0920 ④）。
    seg_component = _segment_component(anchor_type, segment_component)
    if seg_component is not None:
        steps.append(_segment_preamble_step(seg_component, start_node))
    if anchor_type in _DOCUMENT_LOCAL_ANCHOR_TYPES or seg_component is not None:
        capped_links = sorted(identity_links, key=_sort_key)[:MAX_FANOUT_PER_SEGMENT]

        shared_part_ids_in_order: list[str] = []
        for link in capped_links:
            shared_part_id = str(link.get("shared_part_id") or "")
            if not shared_part_id:
                continue
            entry = library_entries.get(shared_part_id)
            if entry is None:
                # active な library_entry としてハブ化できなかった shared_part
                # （retired・存在しない）。§6/§10「L層ハブとして使うのは active 行のみ」の
                # 前提条件を満たさないため、この shared_part を経由した hop は一切生成しない
                # （generic な「共通部品」名へのフォールバックもしない）。
                continue
            name = entry.get("name") or "共通部品"
            if seg_component is not None:
                fact_2 = FACT_SEGMENT_SHARED_PART.format(
                    label=str(seg_component.get("label") or "") or "この部品", name=name
                )
            else:
                fact_2 = f"この{kind_ja}は共通部品『{name}』の教材での表れとして確認されています"
            steps.append({
                "fact": fact_2,
                "ref": {"kind": "shared_part", "id": shared_part_id, "label": name},
            })
            if shared_part_id not in shared_part_ids_in_order:
                shared_part_ids_in_order.append(shared_part_id)

        if not shared_part_ids_in_order:
            frontier_note = _FRONTIER_NOTE

        # [3]: 各 shared_part の他インスタンス。呼び出し側が can_view_document で事前フィルタ
        # 済みの viewable_document_ids のみ（コース横断・fail-closed: 閲覧不可は件数にも
        # 言及せず省く）。区間全体の fan-out 上限は shared_part をまたいで合算する。
        hub_hits: list[tuple[str, str, str]] = []  # (shared_part_name, document_id, title)
        for shared_part_id in shared_part_ids_in_order:
            entry = library_entries.get(shared_part_id) or {}
            name = entry.get("name") or "共通部品"
            for doc in entry.get("other_documents") or []:
                if isinstance(doc, dict):
                    doc_id = str(doc.get("document_id") or "")
                    title = str(doc.get("title") or "")
                else:
                    doc_id = str(doc or "")
                    title = ""
                if not doc_id or doc_id not in viewable_document_ids:
                    continue
                hub_hits.append((name, doc_id, title))
        for name, doc_id, title in hub_hits[:MAX_FANOUT_PER_SEGMENT]:
            label = title or "別の教材"
            steps.append({
                "fact": f"『{name}』は{label}にも現れます",
                "ref": {"kind": "document", "id": doc_id, "label": label},
            })

    # ---- [4] atlas 骨格 node（起点ノード自身のコースの binding） ------------------------
    own_atlas_node_id = _resolved_atlas_node_id_in_course(start_node, atlas_by_course)
    if own_atlas_node_id:
        label = anchor.anchor_label or ""
        fact = f"地図の『{label}』にあります" if label else "地図の対応する場所にあります"
        steps.append({
            "fact": fact,
            "ref": {"kind": "atlas_node", "id": str(own_atlas_node_id), "label": label},
        })

    # ---- [5] atlas node 近傍にある本人の別ノード（全コース横断） -----------------------
    # atlas 解決の有無に関わらず試みる——アンカー完全一致による兄弟は [4] が省かれても出す。
    siblings: list[PersonalNode] = []
    for other in network.nodes:
        if other.id == start_node.id:
            continue
        same_atlas = False
        if own_atlas_node_id:
            other_atlas_node_id = _resolved_atlas_node_id_in_course(other, atlas_by_course)
            same_atlas = bool(other_atlas_node_id) and other_atlas_node_id == own_atlas_node_id
        if same_atlas or _same_non_topic_anchor(start_node, other):
            siblings.append(other)

    siblings.sort(key=lambda n: (n.created_at, n.id))
    for sibling in siblings[:MAX_FANOUT_PER_SEGMENT]:
        sibling_kind_ja = _node_kind_ja(sibling)
        if str(sibling.course_id or "") == str(start_node.course_id or ""):
            # 同一コース: 単一コーススコープの build_journey と同じ文言。
            fact = f"あなたの別の{sibling_kind_ja}『{sibling.label}』もこの近くにあります"
        else:
            # 別コース: 元のコース文脈を失わないよう出所を明示する（提案書 §9 完了条件）。
            course_title = course_titles.get(str(sibling.course_id or "")) or "以前の学習"
            fact = f"あなたが『{course_title}』で残した{sibling_kind_ja}『{sibling.label}』もここにつながっています"
        steps.append({
            "fact": fact,
            "ref": {
                "kind": "personal_node",
                "id": sibling.id,
                "label": sibling.label,
                "course_id": sibling.course_id,
            },
        })

    truncated = len(steps) > MAX_STEPS
    if truncated:
        steps = steps[:MAX_STEPS]

    return {"steps": steps, "frontier_note": frontier_note, "truncated": truncated}


def _segment_index(anchor_id: str) -> int | None:
    """``seg_N`` → N（形が違えば None。``seg_0`` を既定にしない）。"""
    text = str(anchor_id or "")
    if not text.startswith("seg_"):
        return None
    tail = text[4:]
    return int(tail) if tail.isdigit() else None


def _segment_link_inputs(
    queries,
    user_id: str,
    start_node: PersonalNode,
    can_view_document=None,
) -> tuple[dict | None, list[dict], dict[str, dict], set]:
    """区画に帰属した起点の [2][3] 材料（IK-0920 ④。決定論・推測しない）。

    区画の本文（``build_topic_slides`` の区画 = 配信・痕跡帰属と同じ粒度）に埋め込まれた
    部品（``![[component:…]]``）が**ちょうど 1 つ**で、コースの論文の範囲で一意に解決でき、
    その論文を本人が読めるときだけ、その部品の確定リンクを返す。それ以外は
    ``(None, [], {}, set())``（従来どおり）。

    戻り値: ``(segment_component, matched_links, library_entries, other_document_ids)``。
    """
    empty: tuple[dict | None, list[dict], dict[str, dict], set] = (None, [], {}, set())
    anchor = start_node.anchor
    if anchor.anchor_type != _ANCHOR_SEGMENT:
        return empty
    index = _segment_index(anchor.anchor_id)
    course_id = str(start_node.course_id or "")
    topic_id = str(start_node.topic_id or "")
    if index is None or not course_id or not topic_id:
        return empty
    try:
        topic = queries.fetch_topic(course_id, topic_id)
        refs = queries.segment_component_refs(topic, index)
        if len(refs) != 1:
            return empty
        course_document_ids = queries.fetch_course_document_ids(course_id)
        component_id = queries.resolve_course_component(refs[0], set(course_document_ids or set()))
        if not component_id:
            return empty
        document_id = queries.fetch_component_document_id(component_id)
        if not document_id:
            return empty
        if callable(can_view_document) and not can_view_document(user_id, document_id):
            return empty
        matched_links = sorted(
            (
                row for row in queries.fetch_confirmed_identity_links(document_id)
                if row.get("instance_element_type") == "theory_component"
                and str(row.get("instance_element_id") or "") == str(component_id)
            ),
            key=_sort_key,
        )[:MAX_FANOUT_PER_SEGMENT]
        shared_part_ids: list[str] = []
        for row in matched_links:
            shared_part_id = str(row.get("shared_part_id") or "")
            if shared_part_id and shared_part_id not in shared_part_ids:
                shared_part_ids.append(shared_part_id)
        library_entries: dict[str, dict] = {}
        all_other: set = set()
        if shared_part_ids:
            names = queries.fetch_library_entry_names(shared_part_ids)
            per_entry: dict[str, list[str]] = {}
            for shared_part_id in shared_part_ids:
                if shared_part_id not in names:
                    continue
                others = {
                    str(row.get("instance_document_id") or "")
                    for row in queries.fetch_confirmed_links_for_shared_part(shared_part_id)
                }
                others.discard("")
                others.discard(document_id)
                per_entry[shared_part_id] = sorted(others)
                all_other.update(others)
            titles = queries.fetch_document_titles(sorted(all_other))
            for shared_part_id, others in per_entry.items():
                library_entries[shared_part_id] = {
                    "name": names.get(shared_part_id, ""),
                    "other_documents": [
                        {"document_id": d, "title": titles.get(d, "")} for d in others
                    ],
                }
        segment_component = {
            "component_id": str(component_id),
            "label": queries.fetch_component_name(component_id),
        }
        return segment_component, matched_links, library_entries, all_other
    except Exception:  # noqa: BLE001 - 辿れないだけ（従来どおりに縮退）
        return empty


def journey_for_node(
    user_id: str,
    course_id: str,
    node_id: str,
    can_view_document=None,
) -> dict | None:
    """エントリポイント（設計書 §6/§7）。

    本人の個人ネットワークを導出し、``node_id`` が指すノードを起点に旅の traversal を行う。
    ``node_id`` が本人の個人ネットワークに存在しなければ ``None``（呼び出し側が 404 に写像）。

    DB 読み取りはすべて ``core.personal_graph.queries`` 経由（``core.personal_graph`` の中で
    DB を直接知るのはそのファイルだけ、という queries.py 自身の docstring の規約を維持する）。

    ``can_view_document``: ``(user_id, document_id) -> bool`` の権限判定コールバック
    （省略可）。``core/personal_graph/`` は FastAPI / services を import しない規約
    （PN-5・ガードレール）なので、``services.user_can_view_document`` 等の実体は
    呼び出し側（``routes/personal_map.py``）が注入する。起点アンカーから document を
    解決できても、この判定が False を返す場合は document が見つからなかった場合と
    同じ扱い（[1]〜[3] 区間を丸ごと省き topic 粒度相当へ縮退）にする（PN-7: 学習者が
    閲覧できない document への hop は黙って省く）。省略時（None）は後方互換のため
    従来どおり判定をスキップする——呼び出し側は必ず渡すこと。

    戻り値には Phase P-2 拡張として ``cross_course_hint`` キーを追加する（既存キー
    steps/frontier_note/truncated は不変。追加のみ）。値は
    ``{"fact": "以前の学習につながる道があります", "node_id": start_node.id}`` または
    ``None``——起点ノードに**別コース**の同一アンカーの兄弟が1件でも存在するかどうかの
    薄いヒントのみで、コース名・件数・詳細は入れない（本人が実際に開いたときだけ
    :func:`journey_for_person_node` でコース外へ移動する。提案書 §3.2-B）。
    """
    from core.personal_graph import queries  # 遅延 import（derive.py と同じ理由）
    from core.personal_graph.derive import derive_personal_network

    network = derive_personal_network(user_id, course_id)
    start_node = next((n for n in network.nodes if n.id == node_id), None)
    if start_node is None:
        return None

    anchor = start_node.anchor
    local_graph: dict = {}
    matched_links: list[dict] = []
    library_entries: dict[str, dict] = {}

    if anchor.anchor_type in _DOCUMENT_LOCAL_ANCHOR_TYPES:
        if anchor.anchor_type == ANCHOR_TYPE_COMPONENT:
            document_id = queries.fetch_component_document_id(anchor.anchor_id)
        else:
            document_id = queries.fetch_claim_document_id(anchor.anchor_id)

        # PN-7 fail-closed: 起点アンカーが解決した document 自体を学習者が閲覧できなければ、
        # ローカルグラフ・同一性リンクを一切読まず黙って [1]〜[3] を省く（document が
        # 見つからなかった場合と同じ経路。件数にも言及しない）。
        if document_id and callable(can_view_document) and not can_view_document(user_id, document_id):
            document_id = None

        if document_id:
            local_graph = queries.fetch_component_graph(document_id)

            raw_links = queries.fetch_confirmed_identity_links(document_id)
            instance_element_type = (
                "theory_component" if anchor.anchor_type == ANCHOR_TYPE_COMPONENT else "theory_claim"
            )
            matched_links = sorted(
                (
                    row for row in raw_links
                    if row.get("instance_element_type") == instance_element_type
                    and str(row.get("instance_element_id") or "") == str(anchor.anchor_id)
                ),
                key=_sort_key,
            )[:MAX_FANOUT_PER_SEGMENT]

            shared_part_ids: list[str] = []
            for row in matched_links:
                shared_part_id = str(row.get("shared_part_id") or "")
                if shared_part_id and shared_part_id not in shared_part_ids:
                    shared_part_ids.append(shared_part_id)

            if shared_part_ids:
                # fetch_library_entry_names は status='active' の行のみ返す。retired・存在
                # しない shared_part はここで名前が取れず、`library_entries` に一切キーを
                # 積まない（`build_journey` 側は entry が無いことを「active でない＝ハブに
                # しない」の判定に使う。§6/§10 の active-only 前提を journey_for_node と
                # build_journey の双方で守る）。
                names = queries.fetch_library_entry_names(shared_part_ids)
                for shared_part_id in shared_part_ids:
                    if shared_part_id not in names:
                        continue
                    other_doc_ids: set[str] = set()
                    for link_row in queries.fetch_confirmed_links_for_shared_part(shared_part_id):
                        other_doc = str(link_row.get("instance_document_id") or "")
                        if other_doc and other_doc != document_id:
                            other_doc_ids.add(other_doc)
                    for src_doc in queries.fetch_library_entry_source_document_ids(shared_part_id):
                        src_doc = str(src_doc or "")
                        if src_doc and src_doc != document_id:
                            other_doc_ids.add(src_doc)
                    sorted_other = sorted(other_doc_ids)
                    titles = queries.fetch_document_titles(sorted_other)
                    library_entries[shared_part_id] = {
                        "name": names.get(shared_part_id, ""),
                        "other_documents": [
                            {"document_id": d, "title": titles.get(d, "")}
                            for d in sorted_other
                        ],
                    }

    segment_component = None
    if anchor.anchor_type == _ANCHOR_SEGMENT:
        segment_component, matched_links, library_entries, _others = _segment_link_inputs(
            queries, user_id, start_node, can_view_document,
        )

    topic_atlas = queries.fetch_topic_atlas_binding(course_id)
    course_document_ids = queries.fetch_course_document_ids(course_id)

    result = build_journey(
        start_node,
        network,
        local_graph,
        matched_links,
        library_entries,
        topic_atlas,
        course_document_ids,
        segment_component=segment_component,
    )
    result["cross_course_hint"] = _cross_course_hint(user_id, start_node)
    return result


def _cross_course_hint(user_id: str, start_node: PersonalNode) -> dict | None:
    """§3.2-B: 起点ノードに別コースの兄弟が存在するかだけを伝える薄いヒント。

    本人の全コースの個人ネットワークを導出して :func:`_has_cross_course_sibling` に渡す。
    コース横断の導出（``derive_person_network`` / ``fetch_topic_atlas_binding_for_courses``）が
    未実装・DB 未接続の環境でも単一コーススコープの旅（``journey_for_node`` 本体）を
    壊さないよう、この関数自体は例外を外へ漏らさず ``None`` に倒す（PN-7 fail-closed と
    同じ精神——ヒントが出せないことはエラーではない）。
    """
    try:
        from core.personal_graph import queries  # 遅延 import
        from core.personal_graph.derive import derive_person_network

        person_network = derive_person_network(user_id)
        course_ids = sorted({str(n.course_id) for n in person_network.nodes if n.course_id})
        atlas_by_course = (
            queries.fetch_topic_atlas_binding_for_courses(course_ids) if course_ids else {}
        )
        if _has_cross_course_sibling(start_node, person_network, atlas_by_course):
            return {"fact": "以前の学習につながる道があります", "node_id": start_node.id}
    except Exception:
        return None
    return None


def _empty_journey_facts(start_node: PersonalNode | None = None) -> list[str]:
    """空の旅に添える出口案内の事実文（文言の正本は ``nearby.FACT_RANGE_SHARPEN``）。

    「いまここの周り」の unavailable 分岐と**同じ1行**を使う（同義の別文言を増やさない）。
    ``nearby`` は ``queries``（sqlalchemy）を module top で import するため、
    ``build_journey`` / :func:`build_person_journey` の純粋部を sqlalchemy 無しで
    検証できる本モジュールの規約を守るために遅延 import する。解決できないときは
    行を1つ減らすだけに留める（fail-soft。同じ文字列を複製しない）。

    議論（``_discussion``）由来の痕跡には、discuss で実行できる出口
    （``nearby.FACT_DISCUSS_SHARPEN``）を案内する（選べる教材テキストが無いため）。
    """
    try:
        from core.personal_graph.nearby import sharpen_fact_for
    except Exception:
        return []
    return [sharpen_fact_for(start_node)]


def _with_empty_journey_notice(result: dict, start_node: PersonalNode | None = None) -> dict:
    """steps が空のときだけ ``notice`` / ``facts`` を足す（非空なら DTO 完全不変）。

    欠落を無言の空リストで返さず、事実文（何が記録されていないか）と出口案内を添える。
    キーの追加は空のときのみ — 従来の DTO（steps / frontier_note / truncated）に
    キーを増やさない後方互換のため。
    """
    if result.get("steps"):
        return result
    result["notice"] = NOTICE_JOURNEY_EMPTY
    result["facts"] = _empty_journey_facts(start_node)
    return result


def _cited_range_for_node(
    user_id: str,
    start_node: PersonalNode,
    can_view_document=None,
) -> dict | None:
    """[1'] の「直前の引用」段: この問いへの回答が引用した論文の理論構成（第 17 周 D1）。

    「いまここの周り」の範囲モードと同じ焦点論文の段（``queries.fetch_trace_cited_document_ids``
    → ``resolve_focus_document``、スコープ = 痕跡のコース sources ∩ 閲覧可能）を使う。
    どのノードに触れたかは主張せず（touched なし）、論文単位の対応として列挙する。
    ``can_view_document`` が callable でなければ何も返さない（fail-closed）。
    """
    if not callable(can_view_document) or not start_node.course_id:
        return None
    try:
        from core.focus_document import resolve_focus_document
        from core.personal_graph import nearby, queries

        from core.discuss.context import parse_document_context

        course_scope = nearby._documents_for_anchor(
            start_node, can_view_document=can_view_document, user_id=user_id
        )
        cited_docs = queries.fetch_trace_cited_document_ids(start_node.id)
        focus = resolve_focus_document(
            allowed_document_ids=course_scope,
            previous_cited_document_ids=cited_docs,
        )
        document_ids = [d for d in focus.document_ids if can_view_document(user_id, d)]
        basis = "cited"
        sentinel_document_id = parse_document_context(start_node.course_id)
        if not document_ids and sentinel_document_id and can_view_document(user_id, sentinel_document_id):
            # コース外の論文議論は、引用が無くても議論した 1 論文が範囲（IK-1257）。
            document_ids = [sentinel_document_id]
            basis = "document"
        if not document_ids:
            return None
        titles = queries.fetch_document_titles(document_ids)
        entries: list[dict] = []
        for document_id in document_ids:
            graph = queries.fetch_component_graph(document_id)
            if not graph:
                continue
            for node in nearby.main_nodes(graph):
                entries.append({
                    "component_id": str(node.get("component_id") or ""),
                    "label": nearby.node_display_label(node),
                    "document_title": titles.get(document_id, ""),
                })
        if not entries:
            return None
        paper_links: list[dict] = []
        for document_id in document_ids:
            for name, title, other in nearby._shared_part_pairs(
                document_id, center_node=None, can_view_document=can_view_document, user_id=user_id
            ):
                paper_links.append({
                    "own_title": titles.get(document_id, ""),
                    "name": name,
                    "title": title,
                    "document_id": other,
                })
        return {
            "topic_label": "",
            "entries": entries[:MAX_FANOUT_PER_SEGMENT],
            "basis": basis,
            "paper_links": paper_links[: nearby.MAX_SHARED_PART_THREADS],
        }
    except Exception:
        return None


def _topic_range_for_node(
    user_id: str,
    start_node: PersonalNode,
    can_view_document=None,
) -> dict | None:
    """[1'] 範囲エントリを解決する（DB 経路・決定論・非LLM）。

    ``topics[].linked_claim_ids``（``course_content_builder`` がトピック教材生成時に
    component 経由で書き込む既存フィールド）→ claim → main 層ノードという
    **AI 推定ゼロ**の経路のみを使う（「いまここの周り」範囲モードと同じデータ経路）。
    グラフの読み・main 層の抽出・theory stage の日本語訳は
    ``core.personal_graph.nearby`` の読み取り関数（``main_nodes`` /
    ``node_display_label``）と ``MAX_DOCUMENTS_SCANNED`` をそのまま再利用する
    （同じ解決規則を書き写さない）。

    ``can_view_document`` が callable でなければ何も返さない（``journey_for_person_node``
    の [3] と同じ fail-closed。新しい区間なので後方互換のスキップを持たせない）。
    解決できない・例外はすべて ``None``（旅は [4][5] だけで続き、それも空なら
    :func:`_with_empty_journey_notice` が事実文を添える）。
    """
    if not callable(can_view_document):
        return None
    course_id = str(start_node.course_id or "")
    topic_id = str(start_node.anchor.anchor_id or "")
    if not course_id or not topic_id:
        return None
    try:
        # 遅延 import（`_empty_journey_facts` と同じ理由 + derive.py の流儀）。
        from core.personal_graph import nearby, queries

        binding = queries.fetch_topic_claim_binding(course_id, topic_id=topic_id)
        claim_ids = [str(c) for c in (binding.get("claim_ids") or []) if c]
        topic_label = str(binding.get("topic_label") or "")

        doc_to_claims: dict[str, set[str]] = {}
        for claim_id in claim_ids:
            document_id = queries.fetch_claim_document_id(claim_id)
            if document_id:
                doc_to_claims.setdefault(str(document_id), set()).add(claim_id)

        document_ids = [
            d
            for d in sorted(doc_to_claims)[: nearby.MAX_DOCUMENTS_SCANNED]
            if can_view_document(user_id, d)
        ]
        if not document_ids:
            return None

        titles = queries.fetch_document_titles(document_ids)
        entries: list[dict] = []
        for document_id in document_ids:
            graph = queries.fetch_component_graph(document_id)
            if not graph:
                continue
            touched = doc_to_claims[document_id]
            for node in nearby.main_nodes(graph):
                linked = {str(c) for c in (node.get("linked_claim_ids") or []) if c}
                if not touched & linked:
                    continue
                entries.append({
                    "component_id": str(node.get("component_id") or ""),
                    "label": nearby.node_display_label(node),
                    "document_title": titles.get(document_id, ""),
                })
        if not entries:
            return None
        return {
            "topic_label": topic_label,
            "entries": entries[:MAX_FANOUT_PER_SEGMENT],
        }
    except Exception:
        return None


def journey_for_person_node(
    user_id: str,
    node_id: str,
    can_view_document=None,
) -> dict | None:
    """コース横断の旅（Phase P-2「コース横断の橋」）の DB エントリポイント。

    :func:`journey_for_node`（単一コーススコープ）と同じ構造の唯一の DB 起点だが、
    ``course_id`` を受け取らず、:func:`core.personal_graph.derive.derive_person_network`
    で本人の**全コース**の個人ネットワークを導出したうえで :func:`build_person_journey`
    を呼ぶ。``node_id`` がその中に存在しなければ ``None``（呼び出し側が 404 に写像）。

    起点アンカー（component/claim）が解決する document 自体の閲覧可否ゲートは
    :func:`journey_for_node` と全く同じ（``can_view_document`` が False を返せば
    [1]〜[3] を丸ごと省く。省略時は判定をスキップする後方互換動作も同じ）。

    [3] の他インスタンス hop で集める document_id は（:func:`journey_for_node` と異なり）
    コース限定フィルタを行わずそのまま収集し、``can_view_document`` で1件ずつ判定した
    結果だけを ``viewable_document_ids`` として :func:`build_person_journey` に渡す
    （コース横断のため、コース限定の代わりに権限フィルタが最終防衛線になる。PN-7）。
    ``can_view_document`` が callable でない場合は ``viewable_document_ids`` を
    空集合にする——:func:`journey_for_node` の「省略時は判定をスキップ（後方互換）」
    より**厳しい** fail-closed 挙動である点に注意（コース横断は新しい導線であり、
    後方互換を優先する理由が無いため）。呼び出し側（``routes/personal_map.py``）は
    必ず ``can_view_document`` を渡すこと。

    topic 粒度に縮退した起点アンカーは、[1]〜[3] のかわりに [1'] 範囲エントリを
    :func:`_topic_range_for_node` で解決して先頭に置く。steps が1件も組めなかった
    場合は :func:`_with_empty_journey_notice` が ``notice`` / ``facts`` を添える
    （steps が非空なら DTO は従来と完全に同じ）。
    """
    from core.personal_graph import queries  # 遅延 import（derive.py と同じ理由）
    from core.personal_graph.derive import derive_person_network

    network = derive_person_network(user_id)
    start_node = next((n for n in network.nodes if n.id == node_id), None)
    if start_node is None:
        return None

    anchor = start_node.anchor
    local_graph: dict = {}
    matched_links: list[dict] = []
    library_entries: dict[str, dict] = {}
    viewable_document_ids: set = set()

    if anchor.anchor_type in _DOCUMENT_LOCAL_ANCHOR_TYPES:
        if anchor.anchor_type == ANCHOR_TYPE_COMPONENT:
            document_id = queries.fetch_component_document_id(anchor.anchor_id)
        else:
            document_id = queries.fetch_claim_document_id(anchor.anchor_id)

        # PN-7 fail-closed: journey_for_node と同じゲート（省略時は判定をスキップ）。
        if document_id and callable(can_view_document) and not can_view_document(user_id, document_id):
            document_id = None

        if document_id:
            local_graph = queries.fetch_component_graph(document_id)

            raw_links = queries.fetch_confirmed_identity_links(document_id)
            instance_element_type = (
                "theory_component" if anchor.anchor_type == ANCHOR_TYPE_COMPONENT else "theory_claim"
            )
            matched_links = sorted(
                (
                    row for row in raw_links
                    if row.get("instance_element_type") == instance_element_type
                    and str(row.get("instance_element_id") or "") == str(anchor.anchor_id)
                ),
                key=_sort_key,
            )[:MAX_FANOUT_PER_SEGMENT]

            shared_part_ids: list[str] = []
            for row in matched_links:
                shared_part_id = str(row.get("shared_part_id") or "")
                if shared_part_id and shared_part_id not in shared_part_ids:
                    shared_part_ids.append(shared_part_id)

            if shared_part_ids:
                # fetch_library_entry_names は status='active' の行のみ返す（journey_for_node
                # と同じ active-only 前提）。
                names = queries.fetch_library_entry_names(shared_part_ids)
                all_other_doc_ids: set = set()
                per_entry_doc_ids: dict[str, set] = {}
                for shared_part_id in shared_part_ids:
                    if shared_part_id not in names:
                        continue
                    other_doc_ids: set = set()
                    for link_row in queries.fetch_confirmed_links_for_shared_part(shared_part_id):
                        other_doc = str(link_row.get("instance_document_id") or "")
                        if other_doc and other_doc != document_id:
                            other_doc_ids.add(other_doc)
                    for src_doc in queries.fetch_library_entry_source_document_ids(shared_part_id):
                        src_doc = str(src_doc or "")
                        if src_doc and src_doc != document_id:
                            other_doc_ids.add(src_doc)
                    per_entry_doc_ids[shared_part_id] = other_doc_ids
                    all_other_doc_ids.update(other_doc_ids)

                # other_documents 自体はコース限定せず全件保持する（journey_for_node と同じ
                # 収集方針。閲覧可否フィルタは build_person_journey が viewable_document_ids
                # 経由で行う）。
                titles = queries.fetch_document_titles(sorted(all_other_doc_ids))
                for shared_part_id, other_doc_ids in per_entry_doc_ids.items():
                    sorted_other = sorted(other_doc_ids)
                    library_entries[shared_part_id] = {
                        "name": names.get(shared_part_id, ""),
                        "other_documents": [
                            {"document_id": d, "title": titles.get(d, "")}
                            for d in sorted_other
                        ],
                    }

                # viewable_document_ids: コース限定の代わりに can_view_document で個別に
                # fail-closed フィルタする（callable でなければ空集合のまま）。
                if callable(can_view_document):
                    for doc_id in all_other_doc_ids:
                        if can_view_document(user_id, doc_id):
                            viewable_document_ids.add(doc_id)

    segment_component = None
    if anchor.anchor_type == _ANCHOR_SEGMENT:
        segment_component, matched_links, library_entries, segment_others = _segment_link_inputs(
            queries, user_id, start_node, can_view_document,
        )
        # [3] の閲覧可否は component 起点と同じく 1 件ずつ（callable でなければ空 = fail-closed）。
        if callable(can_view_document):
            for doc_id in segment_others:
                if can_view_document(user_id, doc_id):
                    viewable_document_ids.add(doc_id)

    course_ids = sorted({str(n.course_id) for n in network.nodes if n.course_id})
    atlas_by_course = (
        queries.fetch_topic_atlas_binding_for_courses(course_ids) if course_ids else {}
    )
    course_titles = queries.fetch_course_titles(course_ids) if course_ids else {}

    topic_range = None
    if anchor.anchor_type == ANCHOR_TYPE_TOPIC:
        topic_range = _topic_range_for_node(
            user_id, start_node, can_view_document=can_view_document,
        )
        if topic_range is None:
            # 第 17 周 D1: トピック⇄claim の対応が引けない痕跡（議論など）は、この問いへの
            # 回答が引用した論文を範囲の入口にする（nearby と同じ焦点論文の段）。
            topic_range = _cited_range_for_node(
                user_id, start_node, can_view_document=can_view_document,
            )

    result = build_person_journey(
        start_node,
        network,
        local_graph,
        matched_links,
        library_entries,
        atlas_by_course,
        course_titles,
        viewable_document_ids,
        topic_range=topic_range,
        segment_component=segment_component,
    )
    return _with_empty_journey_notice(result, start_node)
