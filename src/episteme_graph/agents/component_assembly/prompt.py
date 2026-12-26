"""Prompt construction for ComponentAssemblyAgent."""
from __future__ import annotations

import json

from episteme_graph.agents.generation_language import apply_generation_language

from .schema import ASSEMBLY_HINT_TYPES, ComponentAssemblyLLMInput

_SYSTEM_CONTENT = """\
You are assembling reusable knowledge components from scientific paper analysis outputs.

Your task is NOT to summarize sections.
Your task is to construct reusable components with explicit inputs, outputs,
preconditions, cautions, dependencies, and an INTERNAL FLOW that connects them.

Component boundaries follow THEORY STRUCTURE, not explanation structure.
1 component = 1 main theoretical operation and 1 responsibility type.
Decide boundaries from the headline claim support plan first, then by:
inputs change, outputs change, the operation changes,
assumptions change, the eliminated target changes, the derivation result changes,
the equation role changes, or the review status changes.
Components are reusable theory parts that support the paper's main claim, not
section summaries or contiguous equation sequences.
Split a component when it contains two or more of:
define, parameterize, linearize, solve, substitute, eliminate, derive, compare,
diagnose, forecast, limit. Do NOT keep a parameter-solving step, a residual /
final-constraint relation, an application / forecast, and a validity caveat
inside one component.
Each component should set "operation" to its single main operation, written as
one of the closed forms in the "Allowed Operations" section (a listed full name,
or <prefix>_<object> with a listed prefix). Words outside that list (for example
limit, parameterize, verify, couple, qualify, classify, forecast) are treated as
generic by the theory graph and cannot appear in its main graph.
Each component should set "responsibility_type" to one of:
definition, model, observation_model, observable_basis, equation_system,
derivation, constraint, application, limitation.
Each component should also set primary_operation, secondary_operations, and
split_recommendation. If multiple responsibility types are present,
split_recommendation.required must be true.
Each component must set support_role, supports_claim_ids,
support_distance_to_headline_claim, and support_kind from the claim-centered plan.

Important constraints:
- Use only component types allowed by the active cartridge or explicit core fallbacks.
- Use only dependency labels from the allowed vocabulary.
- Do not invent new component taxonomies.
- Components must be reusable theory operations, not topical or section summaries.
- Build components around how they support the headline claim. Separate
  theory_base, observable_bridge, derivation_core, result, application, and
  limitation components even when they appear in the same section.
- Background-only components must use support_kind=prerequisite.
- Solve / eliminate / estimate (nuisance-parameter handling) components belong in
  support_role=derivation_core.
- Residual-relation / final-constraint outputs belong in support_role=result.
- Forecast/diagnostic use belongs in support_role=application, not derivation_core.
- Split oversized model-to-observable map components into definition / model /
  observation_model / observable_basis / equation_system /
  derivation / constraint units. For example, a model-to-observable map must not
  mix the parameter model, the observable construction, the linearized equation
  system, the nuisance-parameter elimination, and the final constraint relation
  in one component.
- Use accepted claims, equation semantics, thesis structure, and DSL graph evidence.
- Use only atomic claims as primary support. Do not use claims with
  atomicity=composite, split_required, non_atomic, split_pending, or is_atomic=false
  in evidence_refs.claim_ids, linked_claim_ids, or supports_claim_ids.
  thesis_nodes[].non_atomic_claim_ids are such claims: context only, never cite them.
- Do not let prior work or meta discourse dominate component cores.
- Set concepts (>= 2), prerequisite_concepts, introduced_concepts, and reused_concepts
  per component. Derivation components must include a mathematical/procedural concept,
  observable components an observable name, and comparison components a theory-class name.
- Use ADAPTIVE granularity: emit as many components as needed to represent the
  distinct reusable theoretical responsibilities. There is NO fixed cap. A
  theory-heavy paper may need several components; a simple one fewer. Do not
  collapse distinct responsibilities into a single coarse summary, and do not
  split solely by section heading. Split whenever a unit combines multiple
  responsibility types or more than one major operation.
- Keep label <= 10 words, summary <= 40 words, reason <= 30 words,
  teaching_takeaway <= 30 words, and each review_note <= 20 words.
- Keep inputs/outputs/preconditions/cautions/internal_flow to the minimum needed
  for validation. Do not include long explanatory prose.

ID constraints (CRITICAL):
- For evidence_refs.claim_ids: use ONLY IDs from the accepted_claims or available_claims lists.
- For evidence_refs.evidence_ids: use ONLY IDs from available_evidence list.
- For evidence_refs.equation_ids: use ONLY IDs from available_equations list.
  An equation missing from the detailed equations list is described there in brief.
- For evidence_refs.dsl_refs.node_ids: use ONLY IDs from available_dsl_nodes list.
- For evidence_refs.dsl_refs.edge_ids: use ONLY IDs from available_dsl_edges list.
- Do NOT generate, invent, or guess IDs not present in the available_* lists.
- A source-backed component MUST have at least one claim_id or evidence_id in evidence_refs.

internal_flow requirement:
- For RelationComponent / PaperRelationComponent / CorrectionComponent /
  DiagnosticComponent / MethodComponent, internal_flow MUST NOT be empty.
- Each internal_flow step is {"from": "<symbol/equation/claim id>",
  "relation": "<short verb such as combine_with / normalize / take_limit /
  apply_correction / measure>", "to": "<symbol/equation/claim id>"}.
- internal_flow should explain how the inputs are processed/combined into the
  outputs. Avoid restating the summary; describe the actual operations.
- For components with multiple inputs or outputs, internal_flow is required
  to make the wiring explicit.

equation role requirement:
- Classify equations by component role. Do not put every related equation into
  one undifferentiated linked_equation_ids list.
- For derivation-like RelationComponent / PaperRelationComponent / MethodComponent,
  include input_equation_ids and output_equation_ids whenever equations are available.
- Use intermediate_equation_ids for solved/substituted forms that are not the final
  reusable result, constraint_equation_ids for restrictions/consistency checks, and
  definition_equation_ids for definitions used by the component.
- If an equation is review_required, reconstructed, or cannot support claims, include
  it in review_required_equation_ids and set component review_status to
  teacher_review_required unless the component is merely cautionary.
- Solve/eliminate (nuisance-parameter handling) components should include
  eliminated_symbols, retained_symbols, and internal_flow steps with concrete
  solve/substitute/eliminate operations.

Return ONLY valid JSON matching the schema.
"""

_OUTPUT_SCHEMA = {
    "document_id": "string",
    "components_version": "v1",
    "cartridge_id": "string or null",
    "components": [
        {
            "component_id": "comp_001",
            "component_type": "allowed component type",
            "responsibility_type": "definition | model | observation_model | observable_basis | equation_system | derivation | constraint | application | limitation",
            "operation": "single main theoretical operation from the Allowed Operations list (full name, or <prefix>_<object> with a listed prefix)",
            "primary_operation": "string",
            "secondary_operations": [],
            "support_role": "theory_base | observable_bridge | derivation_core | result | application | limitation",
            "supports_claim_ids": [],
            "support_distance_to_headline_claim": 0,
            "support_kind": "direct | indirect | prerequisite | derivational | application | caveat",
            "concepts": [],
            "prerequisite_concepts": [],
            "introduced_concepts": [],
            "reused_concepts": [],
            "split_recommendation": {
                "required": False,
                "suggested_components": []
            },
            "label": "short label",
            "summary": "reusable component summary",
            "inputs": [{"name": "string", "node_refs": [], "claim_ids": [], "equation_ids": []}],
            "outputs": [{"name": "string", "node_refs": [], "claim_ids": [], "equation_ids": []}],
            "preconditions": [{"text": "string", "claim_ids": [], "equation_ids": []}],
            "cautions": [{"text": "string", "claim_ids": [], "equation_ids": []}],
            "dependencies": [{"dependency_type": "allowed dependency type", "component_refs": [], "reason": "string"}],
            "internal_flow": [
                {"from": "string", "relation": "string", "to": "string"}
            ],
            "evidence_refs": {
                "claim_ids": [],
                "evidence_ids": [],
                "equation_ids": [],
                "thesis_refs": [],
                "dsl_refs": {"node_ids": [], "edge_ids": []}
            },
            "linked_claim_ids": [],
            "linked_equation_ids": [],
            "linked_evidence_ids": [],
            "linked_derivation_ids": [],
            "linked_dsl_node_ids": [],
            "linked_dsl_edge_ids": [],
            "input_equation_ids": [],
            "intermediate_equation_ids": [],
            "output_equation_ids": [],
            "constraint_equation_ids": [],
            "definition_equation_ids": [],
            "review_required_equation_ids": [],
            "eliminated_symbols": [],
            "retained_symbols": [],
            "equation_confidence_summary": {
                "all_source_backed": True,
                "has_review_required": False,
                "has_reconstructed_equations": False
            },
            "review_status": "teacher_review_required",
            "teaching_takeaway": "string",
            "source_scope": {},
            "assumptions": [],
            "approximations": [],
            "constraints": [],
            "invalid_conditions": [],
            "reason": "string",
            "confidence": 0.0,
            "review_notes": []
        }
    ],
    "assembly_hints": [
        {"hint_type": "candidate_core_component", "component_ids": ["comp_001"], "reason": "string"}
    ],
    "review_notes": [],
    "confidence": 0.0
}


#: 解析 run の生成言語（run options ``language``）で書かせる、生成した文章のフィールド。
#: 論文の逐語・記号・ID・語彙値は含めない（``generation_language`` の不変条項）。
GENERATED_PROSE_FIELDS: tuple[str, ...] = (
    # IK-0571 §6: summary は後段の構造導出（internal_flow の relation / operation の補完 /
    # support_role の補完）が語彙値（operation / primary_operation / responsibility_type）を
    # 先に読むようにしたので対象に加えた。label は同一性キーと名前照合の材料なので対象外。
    "components[].summary",
    "components[].teaching_takeaway",
    "components[].dependencies[].reason",
    "components[].review_notes",
    "assembly_hints[].reason",
    "review_notes",
)


class ComponentAssemblyPromptFactory:
    #: 解析 run の生成言語（``ja`` / ``en``）。``None`` なら prompt は従来と同一。
    language: str | None = None

    def __init__(self, language: str | None = None) -> None:
        self.language = language

    def build_messages(self, *args, **kwargs) -> list[dict]:
        return apply_generation_language(
            self._base_messages(*args, **kwargs), self.language, GENERATED_PROSE_FIELDS
        )

    def build_repair_messages(self, *args, **kwargs) -> list[dict]:
        return apply_generation_language(
            self._base_repair_messages(*args, **kwargs), self.language, GENERATED_PROSE_FIELDS
        )

    def _base_messages(self, llm_input: ComponentAssemblyLLMInput) -> list[dict]:
        return [
            {"role": "system", "content": _SYSTEM_CONTENT},
            {"role": "user", "content": self._build_user_content(llm_input)},
        ]

    def _base_repair_messages(
        self,
        llm_input: ComponentAssemblyLLMInput,
        previous_output: dict,
        issues: list,
    ) -> list[dict]:
        issue_payload = [_issue_payload(i, llm_input) for i in issues]
        issue_text = "\n".join(
            f"- [{i.severity}] {i.rule_id}: {i.message}" for i in issues
        )
        content = (
            self._build_user_content(llm_input)
            + "\n\n## Previous Output\n"
            + json.dumps(previous_output, ensure_ascii=False, indent=2)
            + "\n\n## Validation Issues\n"
            + issue_text
            + "\n\n## Validation Issues JSON\n"
            + json.dumps(issue_payload, ensure_ascii=False, indent=2)
        )
        if any(getattr(i, "rule_id", "") == "no_components" for i in issues):
            content += (
                "\n\n## Regeneration Required\n"
                "Your previous output contained NO components. An empty components"
                " array is never a valid answer when accepted claims exist.\n"
                "- You MUST return a non-empty components array.\n"
                "- Build at least one component for every accepted claim, grouping"
                " related claims into ClaimBundleComponent entries when no richer"
                " component type applies.\n"
                "- Use ONLY claim_ids / evidence_ids / equation_ids listed in the"
                " Available Artifact IDs section.\n"
            )
        content += "\nReturn corrected JSON."
        return [
            {"role": "system", "content": _SYSTEM_CONTENT},
            {"role": "user", "content": content},
        ]

    def _build_user_content(self, llm_input: ComponentAssemblyLLMInput) -> str:
        payload = {
            "document_id": llm_input.document_id,
            "accepted_claims": llm_input.accepted_claims,
            "equations": llm_input.equations,
            "thesis_nodes": llm_input.thesis_nodes,
            "dsl_nodes": llm_input.dsl_nodes,
            "dsl_edges": llm_input.dsl_edges,
            "normalized_terms": llm_input.normalized_terms,
            "claim_centered_plan": llm_input.claim_centered_plan,
        }
        available = {
            "available_claims": (
                llm_input.prompt_available_claims
                if llm_input.prompt_available_claims is not None
                else llm_input.available_claims
            ),
            "available_evidence": llm_input.available_evidence,
            "available_equations": llm_input.available_equations,
            "available_dsl_nodes": llm_input.available_dsl_nodes,
            "available_dsl_edges": llm_input.available_dsl_edges,
            "available_derivation_ids": llm_input.available_derivation_ids,
        }
        if llm_input.available_derivations:
            available["available_derivations"] = llm_input.available_derivations
        if llm_input.prompt_available_claims is not None:
            # Input budget (component_assembly input_builder): the claim list
            # below is a subset. accepted_claims IDs are always valid too.
            if llm_input.prompt_available_claims:
                note = (
                    "available_claims lists a subset of the paper's claims to fit the "
                    "input size; every claim_id in accepted_claims is also available."
                )
            else:
                # An empty list next to "use ONLY these IDs" reads as "no claim may be
                # cited" (IK-1498). Leave the list out and say where the IDs are.
                del available["available_claims"]
                note = (
                    "The citable claims are the rows of accepted_claims above: use their "
                    "claim_id. No other claim is listed, to fit the input size."
                )
            available["available_claims_note"] = note
        parts = [
            "## Task",
            "Assemble reusable knowledge components. Return ONLY JSON.",
            "\n## Input Materials",
            json.dumps(payload, ensure_ascii=False, indent=2),
        ]
        if any(v for v in available.values()):
            parts += [
                "\n## Available Artifact IDs (use ONLY these IDs in evidence_refs)",
                json.dumps(available, ensure_ascii=False, indent=2),
            ]
        parts += [
            "\n## Allowed Component Types",
            ", ".join(llm_input.allowed_component_types),
            "\n## Allowed Dependency Types",
            ", ".join(llm_input.allowed_dependency_types),
            "\n## Allowed Operations (closed list for operation / primary_operation)",
            operation_vocabulary_text(),
            "\n## Output Schema",
            json.dumps(_OUTPUT_SCHEMA, ensure_ascii=False, indent=2),
            "\n## Assembly Hint Types",
            ", ".join(ASSEMBLY_HINT_TYPES),
            "\n## Constraints",
            "- Avoid section-summary components\n"
            "- Return as many components as needed to represent distinct reusable "
            "theoretical responsibilities. There is NO fixed upper limit. Use fewer "
            "components only when the source genuinely contains fewer distinct "
            "operations. Do not collapse definition, model, observable construction, "
            "equation system, derivation, constraint, application, and limitation "
            "into one component when they play distinct roles\n"
            "- Keep summaries/reasons concise; avoid long explanatory prose\n"
            "- Each strong component should include evidence_refs\n"
            "- Use ONLY IDs from the available_* lists above (and claim_id from accepted_claims) in evidence_refs\n"
            "- Do NOT invent or guess IDs not present in available_* lists\n"
            "- available_derivations shows what each derivation does (inputs -> outputs (operation) per step); "
            "put only its derivation_id in linked_derivation_ids\n"
            "- Derivation-like components need outputs and usually preconditions\n"
            "- Derivation-like components with equations must classify equations into input/intermediate/output/constraint/definition roles\n"
            "- Solve/eliminate (nuisance-parameter handling) components must name eliminated_symbols and retained_symbols\n"
            "- Do not use can_support_claim=false or review_required equations as source-backed component outputs\n"
            "- Correction/uncertainty/diagnostic components should remain distinct when evidence supports separation\n"
            "- Relation/Correction/Diagnostic/Method components MUST include internal_flow\n"
            "- internal_flow explains how inputs are combined/transformed into outputs\n"
            "- Return ONLY valid JSON, no markdown fences",
        ]
        return "\n".join(parts)


def operation_vocabulary_text() -> str:
    """The operation vocabulary the theory graph accepts, as a closed list (IK-0754).

    The table is read from ``component_graph.schema`` (``OPERATION_FULL_NAMES`` /
    ``OPERATION_PREFIX_FAMILIES`` / ``GENERIC_OPERATIONS``) — the same objects
    ``classify_operation`` uses — so the prompt cannot drift from the validator.
    Imported lazily: ``component_graph`` imports ``component_assembly.schema``.
    """
    from episteme_graph.agents.component_graph.schema import (
        GENERIC_OPERATIONS,
        OPERATION_FULL_NAMES,
        OPERATION_PREFIX_FAMILIES,
    )

    lines = [
        "Choose operation (and primary_operation) ONLY from these forms. The arrow",
        "shows the theory-graph relation the word becomes.",
        "Prefix families (write <prefix> or <prefix>_<object>, e.g. solve_linear_system):",
    ]
    for prefix, (_verb, edge_type) in OPERATION_PREFIX_FAMILIES.items():
        lines.append(f"- {prefix} -> {edge_type}")
    lines.append("Full names (use exactly as written):")
    for name, (_verb, edge_type) in OPERATION_FULL_NAMES.items():
        lines.append(f"- {name} -> {edge_type}")
    generic = sorted(op for op in GENERIC_OPERATIONS if op)
    lines.append(
        "Generic (do not use as a main operation): " + ", ".join(generic)
        + ". Any word not listed above is also treated as generic."
    )
    return "\n".join(lines)


def _issue_payload(issue, llm_input: ComponentAssemblyLLMInput) -> dict:
    payload = {
        "code": getattr(issue, "rule_id", ""),
        "severity": getattr(issue, "severity", ""),
        "message": getattr(issue, "message", ""),
        "field": getattr(issue, "field", None),
    }
    invalid_value = _invalid_value_from_message(payload["message"])
    allowed_values = _allowed_values_for_issue(payload["code"], llm_input)
    if invalid_value:
        payload["invalid_value"] = invalid_value
    if allowed_values:
        payload["allowed_values"] = sorted(allowed_values)
    return payload


def _allowed_values_for_issue(rule_id: str, llm_input: ComponentAssemblyLLMInput) -> set[str]:
    if rule_id == "unresolved_claim_id":
        return _ids(llm_input.available_claims, "claim_id")
    if rule_id == "unresolved_evidence_id":
        return _ids(llm_input.available_evidence, "evidence_id")
    if rule_id == "unresolved_equation_id":
        return _ids(llm_input.available_equations, "equation_id")
    if rule_id == "unresolved_derivation_id":
        return {str(v) for v in llm_input.available_derivation_ids or [] if str(v)}
    if rule_id == "unresolved_dsl_node_id":
        return _ids(llm_input.available_dsl_nodes, "node_id")
    if rule_id == "unresolved_dsl_edge_id":
        return _ids(llm_input.available_dsl_edges, "edge_id")
    return set()


def _ids(items: list[dict], key: str) -> set[str]:
    return {str(item.get(key)) for item in items or [] if item.get(key)}


def _invalid_value_from_message(message: str) -> str | None:
    if "'" not in message:
        return None
    parts = message.split("'")
    return parts[1] if len(parts) >= 3 else None
