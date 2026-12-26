"""Build NarrativeAnnotator LLM input (issue #360).

Packages the main-layer graph (nodes / edges), the reconstructed thesis text,
and human-readable material for each main node so the LLM can mostly quote and
arrange existing material instead of inventing new content.

IK-0753: the material must be human-readable. Main nodes aggregate many
derivation steps, and what the aggregation keeps by itself is internal IDs and
counts (``Derive eq_… from eq_… via define -> derive_result`` / ``Logical
progression through 27 claims in section sec_1``). Those deterministic
sentences are not material: each node is described by its label, its
description, the atomic-claim text of the steps it aggregates and the printed
numbers of its equations. Internal-ID tokens (``internal_id_text.INTERNAL_ID_RE``
— the same pattern as the display projection) are stripped from every text
field, sentences built from counts / operation arrows are dropped, and the
LLM addresses nodes and edges through short handles (``N1`` / ``E1``) instead
of internal component / edge IDs.
"""
from __future__ import annotations

import re
from collections import Counter

from ..internal_id_text import INTERNAL_ID_RE, contains_internal_id, strip_internal_ids
from .schema import NarrativeLLMInput

_MAX_MAIN_NODES = 16
_MAX_MAIN_EDGES = 24
#: Key points / equations listed per main node (an enumeration, never a count).
_MAX_KEY_POINTS = 6
_MAX_EQUATIONS = 8
_MAX_TEXT_CHARS = 400

#: A paper's printed equation number carried as an equation id (``eq_12`` /
#: ``eq_2_7``). Shown as ``(12)`` / ``(2.7)``; any other equation id is internal.
_PRINTED_EQUATION_ID_RE = re.compile(r"^eq_([0-9]+(?:_[0-9]+)*)$")

#: Deterministic machine sentences that are not reader material: operation
#: arrows (``define -> derive_result``) and counts of claims / equations / steps.
_MACHINE_SENTENCE_RE = re.compile(
    r"->|\b[0-9]+\s+(?:claims?|equations?|equation\s+steps?|steps?)\b|step\(s\)|\(#[0-9]+\)",
    re.IGNORECASE,
)


#: The derivation_chain takeaway template. Its slots are equation IDs, so once
#: they are stripped only "Derive from via define" is left (IK-1015).
_DERIVE_TEMPLATE_RE = re.compile(r"^Derive\b.*\bfrom\b.*\bvia\s+[a-z_]+\.?$")

_PAREN_GROUP_RE = re.compile(r"\s*\(([^()]*)\)")


def _drop_id_lists(text: str) -> str:
    """Drop parenthesised lists made only of IDs / equation numbers (IK-1015).

    Stripping the IDs one by one would leave the separators behind
    (``(,, eq_3,, )``).
    """
    def _sub(match: re.Match) -> str:
        tokens = [t for t in re.split(r"[\s,;]+", match.group(1)) if t]
        ids_only = tokens and all(
            _PRINTED_EQUATION_ID_RE.match(t) or INTERNAL_ID_RE.fullmatch(t) for t in tokens
        )
        return "" if ids_only else match.group(0)

    return _PAREN_GROUP_RE.sub(_sub, text)


def human_text(text) -> str:
    """Return ``text`` as reader material, or "" when it is machine text (IK-0753)."""
    raw = " ".join(str(text or "").split())
    if not raw or _MACHINE_SENTENCE_RE.search(raw) or _DERIVE_TEMPLATE_RE.match(raw):
        return ""
    cleaned = strip_internal_ids(_drop_id_lists(raw))
    if not cleaned or contains_internal_id(cleaned):
        return ""
    return cleaned[:_MAX_TEXT_CHARS]


def printed_equation_label(equation_id: str) -> str:
    """``eq_12`` → ``(12)`` / ``eq_2_7`` → ``(2.7)``; internal equation IDs → ""."""
    match = _PRINTED_EQUATION_ID_RE.match(str(equation_id or "").strip())
    if not match:
        return ""
    return "(" + match.group(1).replace("_", ".") + ")"


def _printed_labels(equation_ids) -> list[str]:
    labels: list[str] = []
    for eq_id in equation_ids or []:
        label = printed_equation_label(eq_id)
        if label and label not in labels:
            labels.append(label)
        if len(labels) >= _MAX_EQUATIONS:
            break
    return labels


def _distinctive_first(items, node_counts: Counter) -> list[str]:
    """Items carried by the fewest main nodes first (stable within a tie, IK-1501).

    Main nodes aggregate many steps, so the heads of their lists are often the same
    few items; taking the first N showed identical material for every node.
    """
    return sorted(
        dict.fromkeys(str(i) for i in items or [] if i),
        key=lambda item: node_counts[item],
    )


def _node_counts(nodes, attr: str) -> Counter:
    return Counter(
        item for n in nodes for item in {str(i) for i in (getattr(n, attr, None) or []) if i}
    )


def _take_new_texts(texts, limit: int, known=()) -> list[str]:
    kept: list[str] = []
    for text in texts:
        if len(kept) >= limit:
            break
        if text and text not in known and text not in kept:
            kept.append(text)
    return kept


def _theory_object_text(node, description: str) -> str:
    """The node's theory object, or "" when it says nothing new (IK-1015).

    The graph falls back to the operation name ("apply definition") when no
    object is known, and to the cut-off head of the description otherwise.
    """
    text = human_text(getattr(node, "theory_object", ""))
    operation = str(getattr(node, "operation", "") or "")
    if text.lower().replace("_", " ") == operation.lower().replace("_", " "):
        return ""
    return "" if text and description.startswith(text) else text


class NarrativeInputBuilder:
    def build(
        self,
        graph,
        thesis=None,
        derivations=None,
        cartridge=None,
        config: dict | None = None,
        equations=None,
        claim_objects=None,
    ) -> NarrativeLLMInput:
        cfg = config or {}
        takeaways = self._takeaways_by_derivation(derivations)
        main_nodes = self._main_nodes(
            graph, takeaways, int(cfg.get("max_main_nodes", _MAX_MAIN_NODES)),
            claim_texts={
                str(getattr(c, "claim_id", "") or ""): human_text(getattr(c, "text", ""))
                for c in getattr(claim_objects, "claims", None) or []
            },
            equation_summaries={
                str(r.equation_id): human_text(getattr(r.semantics, "summary", ""))
                for r in getattr(equations, "equations", None) or []
            },
        )
        shared_concepts = self._split_shared_concepts(main_nodes)
        refs = {n["component_id"]: n["ref"] for n in main_nodes}
        main_edges = self._main_edges(
            graph, refs, int(cfg.get("max_main_edges", _MAX_MAIN_EDGES))
        )
        return NarrativeLLMInput(
            document_id=str(getattr(graph, "document_id", "") or ""),
            cartridge_id=cartridge.cartridge_id if cartridge else getattr(graph, "cartridge_id", None),
            central_thesis_text=human_text(self._thesis_text(thesis)),
            main_nodes=main_nodes,
            main_edges=main_edges,
            normalized_terms=self._normalized_terms(cartridge) if cartridge else None,
            shared_concepts=shared_concepts,
        )

    @staticmethod
    def _thesis_text(thesis) -> str:
        central = getattr(thesis, "central_thesis", None)
        if isinstance(central, dict):
            return str(central.get("text") or "")
        return ""

    @staticmethod
    def _takeaways_by_derivation(derivations) -> dict[str, str]:
        """Derivation takeaways that are reader prose (machine sentences dropped)."""
        takeaways: dict[str, str] = {}
        for chain in getattr(derivations, "chains", []) or []:
            derivation_id = str(getattr(chain, "derivation_id", "") or "")
            takeaway = human_text(getattr(chain, "teaching_takeaway", ""))
            if derivation_id and takeaway:
                takeaways[derivation_id] = takeaway
        return takeaways

    @staticmethod
    def _split_shared_concepts(nodes: list[dict]) -> list[str]:
        """Move the concepts every node carries out of the nodes (IK-1501).

        They do not tell one stage from another. With a single node there is nothing
        to compare, so the node keeps its own.
        """
        shared: list[str] = []
        if len(nodes) > 1:
            common = set(nodes[0]["concepts"]).intersection(*(n["concepts"] for n in nodes[1:]))
            shared = [c for c in nodes[0]["concepts"] if c in common]
        counts = Counter(c for n in nodes for c in set(n["concepts"]))
        for node in nodes:
            own = [c for c in node["concepts"] if c not in shared]
            node["concepts"] = _distinctive_first(own, counts)[:_MAX_KEY_POINTS]
        return shared[:_MAX_KEY_POINTS]

    @staticmethod
    def _main_nodes(
        graph,
        takeaways: dict[str, str],
        limit: int,
        claim_texts: dict[str, str] | None = None,
        equation_summaries: dict[str, str] | None = None,
    ) -> list[dict]:
        claim_texts, equation_summaries = claim_texts or {}, equation_summaries or {}
        all_nodes = list(getattr(graph, "nodes", []) or [])
        by_id = {str(getattr(n, "component_id", "") or ""): n for n in all_nodes}
        children: dict[str, list] = {}
        for node in all_nodes:
            parent = str(getattr(node, "parent_component_id", "") or "")
            if parent:
                children.setdefault(parent, []).append(node)

        main = [
            n for n in all_nodes
            if str(getattr(n, "graph_layer", "main") or "main") == "main"
        ]
        claim_counts = _node_counts(main, "linked_claim_ids")
        equation_counts = _node_counts(main, "linked_equation_ids")

        nodes = []
        for node in all_nodes:
            if str(getattr(node, "graph_layer", "main") or "main") != "main":
                continue
            component_id = str(node.component_id)
            members = list(children.get(component_id, []))
            for member_id in (
                list(getattr(node, "member_component_ids", []) or [])
                + list(getattr(node, "detail_node_ids", []) or [])
            ):
                member = by_id.get(str(member_id))
                if member is not None and member not in members:
                    members.append(member)

            description = human_text(getattr(node, "description", ""))
            # The aggregated steps' own texts are often ID templates that human_text
            # drops; the claims and equations the node links to say what it does.
            claim_ids = _distinctive_first(getattr(node, "linked_claim_ids", []), claim_counts)
            equation_ids = _distinctive_first(
                getattr(node, "linked_equation_ids", []), equation_counts
            )
            key_points = _take_new_texts(
                [takeaways[d] for d in (getattr(node, "linked_derivation_ids", []) or []) if d in takeaways]
                + [human_text(getattr(m, "description", "")) for m in members]
                + [claim_texts.get(c, "") for c in claim_ids],
                _MAX_KEY_POINTS,
                known=(description,),
            )
            summaries = _take_new_texts(
                [equation_summaries.get(e, "") for e in equation_ids],
                _MAX_KEY_POINTS,
                known=(description, *key_points),
            )

            nodes.append({
                "component_id": component_id,
                "label": strip_internal_ids(str(node.label or "")),
                "theory_object": _theory_object_text(node, description),
                "description": description,
                "operation": str(getattr(node, "operation", "") or ""),
                "source_backing_status": getattr(node, "source_backing_status", ""),
                "teaching_takeaways": key_points,
                "equation_summaries": summaries,
                "equations": _printed_labels(getattr(node, "linked_equation_ids", [])),
                "concepts": [
                    c for c in (human_text(c) for c in (getattr(node, "concepts", []) or []))
                    if c
                ],
                "display_order": int(getattr(node, "display_order", 0) or 0),
            })
            if len(nodes) >= limit:
                break
        nodes.sort(key=lambda n: (n["display_order"], n["component_id"]))
        for index, node in enumerate(nodes, start=1):
            node["ref"] = f"N{index}"
        return nodes

    @staticmethod
    def _main_edges(graph, refs: dict[str, str], limit: int) -> list[dict]:
        edges = []
        for edge in getattr(graph, "edges", []) or []:
            source = str(getattr(edge, "source", "") or "")
            target = str(getattr(edge, "target", "") or "")
            if source not in refs or target not in refs:
                continue
            edges.append({
                "edge_id": edge.edge_id,
                "ref": f"E{len(edges) + 1}",
                "source": source,
                "target": target,
                "source_ref": refs[source],
                "target_ref": refs[target],
                "edge_type": getattr(edge, "edge_type", ""),
                "reasoning": human_text(getattr(edge, "reasoning", "")),
                "equations": _printed_labels(getattr(edge, "evidence_equation_ids", [])),
            })
            if len(edges) >= limit:
                break
        # Stage aggregation can join the same two nodes in both directions; say which
        # edge runs against the reading order and which one is its counterpart (IK-1502).
        by_pair = {(e["source"], e["target"]): e["ref"] for e in edges}
        position = {component_id: i for i, component_id in enumerate(refs)}
        for edge in edges:
            source, target = edge["source"], edge["target"]
            edge["direction"] = "forward" if position[source] <= position[target] else "back"
            edge["opposite_ref"] = by_pair.get((target, source), "") if source != target else ""
        return edges

    @staticmethod
    def _normalized_terms(cartridge) -> list[dict]:
        terms: list[dict] = []
        if getattr(cartridge, "aliases", None):
            for canonical, aliases in cartridge.aliases.items():
                terms.append({"canonical": canonical, "aliases": aliases})
        return terms


#: Fields of a main node / edge shown to the LLM (internal IDs stay out).
PROMPT_NODE_FIELDS = (
    "ref", "label", "theory_object", "description", "operation",
    "source_backing_status", "teaching_takeaways", "equation_summaries", "equations", "concepts",
)
PROMPT_EDGE_FIELDS = ("ref", "source_ref", "target_ref", "direction", "opposite_ref", "edge_type", "reasoning",
                      "equations")


def prompt_nodes(llm_input: NarrativeLLMInput) -> list[dict]:
    return [
        {k: n[k] for k in PROMPT_NODE_FIELDS if n.get(k) not in (None, "", [])}
        for n in llm_input.main_nodes
    ]


def prompt_edges(llm_input: NarrativeLLMInput) -> list[dict]:
    return [
        {k: e[k] for k in PROMPT_EDGE_FIELDS if e.get(k) not in (None, "", [])}
        for e in llm_input.main_edges
    ]
