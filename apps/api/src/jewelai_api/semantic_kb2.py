"""Versioned typed, group-aware source proposals for the KB2-only first turn.

The model proposes meaning; this module retains explicit source decisions. No
proposal is a State mutation or professional approval.
"""

from typing import Literal

from jewelai_domain.clarification_state import StrictEvidenceModel
from pydantic import Field, JsonValue

from .semantic_proposal import SemanticChange, SemanticProposal, SourceSpan


class SemanticChangeV2(SemanticChange):
    value: JsonValue
    group_sources: tuple[str, ...] = Field(default=(), max_length=8)


class SemanticProposalV2(SemanticProposal):
    contract_version: Literal["jewelai.us01.semantic-proposal/2.0.0"] = (
        "jewelai.us01.semantic-proposal/2.0.0"
    )
    changes: tuple[SemanticChangeV2, ...] = Field(default=(), max_length=64)


class CandidateOutcome(StrictEvidenceModel):
    proposal_id: str
    source: SourceSpan | None
    proposed_target: str | None
    canonical_target: str | None
    group_id: str | None = None
    group_sources: tuple[SourceSpan, ...] = ()
    normalized_value: JsonValue = None
    outcome: Literal["SAVED", "KEPT", "UNRESOLVED", "NO_COMMIT"]
    reason: str
    qualification: dict
    matrix: dict | None = None


def anchored(change, text):
    from .clarification_policy import source_span

    return source_span(change, text)


def canonical_category(target):
    """Lexical category of existing canonical typed field families, never a target allowlist."""
    if target == "jewelry_type":
        return "jewelry_type"
    if target.startswith("metal."):
        return {"material": "metal_material", "color": "metal_color", "purity": "metal_purity"}.get(
            target.split(".")[-1]
        )
    if target.startswith(("stone.", "center_stone.", "side_stones.", "stone_groups.")):
        return {
            "material": "gemstone_material",
            "shape": "stone_shape",
            "cut": "stone_cut",
            "setting": "stone_setting",
        }.get(target.split(".")[-1])
    if target.startswith("construction."):
        return "construction"
    if target.startswith("style"):
        return "style"
    return None


def typed_source_value(target, text):
    """Exact typed literal admission; no conversion, unit default, or guessed quantity."""
    import re

    from jewelai_domain.models import KaratPurity

    if target == "metal.purity":
        match = re.fullmatch(
            r"\s*(\d{1,2}(?:[.,]\d+)?)\s*(?:k|kt|karats?|карат(?:а|ов)?)\s*", text, re.I
        )
        if match:
            try:
                return KaratPurity(value=float(match.group(1).replace(",", "."))).model_dump(
                    mode="json"
                )
            except ValueError:
                return None
    return None


def source_question(text, span):
    """A source clause phrased as a question cannot authorize a selection."""
    import re

    left = max((m.end() for m in re.finditer(r"[.!?;\n]", text[: span.start])), default=0)
    boundary = re.search(r"[.!?;\n]", text[span.end :])
    right = span.end + boundary.end() if boundary else len(text)
    clause = text[left:right]
    return clause.rstrip().endswith(("?", "？")) or bool(
        re.match(r"\s*(?:keep|preserve|retain|остав|сохран|не меня)[\w]*\b", clause, re.I)
    )


def source_groups(parsed, lexicon, text):
    """Associate independently recognized modifiers with their explicit nominal noun.

    Coordinated shape phrases before one material noun are separate neutral groups;
    an OR relation or intervening product/material noun cannot manufacture association.
    No center/side role, count or missing stone property is supplied here.
    """
    import re

    from jewelai_domain.clarification_state import evidence_hash

    def category(candidate):
        if len(candidate.normalized_values) != 1:
            return None
        try:
            return lexicon[candidate.normalized_values[0]].category.value
        except KeyError:
            return None

    candidates = tuple(parsed.candidates) if parsed else ()
    materials = [
        c
        for c in candidates
        if category(c) == "gemstone_material"
        and not source_question(text, c.evidence)
        and c.certainty == "explicit"
        and c.classification in {"requirement", "preference"}
    ]
    shapes = [
        c
        for c in candidates
        if category(c) == "stone_shape"
        and not source_question(text, c.evidence)
        and c.certainty == "explicit"
        and c.classification in {"requirement", "preference"}
    ]
    products = [c for c in candidates if category(c) == "jewelry_type"]
    groups = []
    previous_end = 0
    for material in materials:
        m = material.evidence
        prefix = text[previous_end : m.start]
        boundaries = list(re.finditer(r"[.!?;\n]", prefix))
        left = previous_end + (boundaries[-1].end() if boundaries else 0)
        modifiers = [
            c
            for c in shapes
            if left <= c.evidence.start
            and c.evidence.end <= m.start
            and not any(c.evidence.end <= p.evidence.start < m.start for p in products)
        ]
        if len(modifiers) > 1 and any(
            not re.search(r"\b(?:and|и)\b", text[a.evidence.end : b.evidence.start], re.I)
            or re.search(r"\b(?:or|или|либо)\b", text[a.evidence.end : b.evidence.start], re.I)
            for a, b in zip(modifiers, modifiers[1:], strict=False)
        ):
            previous_end = m.end
            continue
        for shape in modifiers or [None]:
            spans = [m.model_dump(mode="json")]
            if shape:
                spans.append(shape.evidence.model_dump(mode="json"))
            spans.sort(key=lambda s: s["start"])
            groups.append(
                dict(
                    group_id="source_" + evidence_hash(spans)[:16],
                    material=material,
                    shape=shape,
                    sources=tuple(SourceSpan.model_validate(s) for s in spans),
                    left=left,
                )
            )
        previous_end = m.end
    return tuple(groups)


def associate_group(change, span, groups, text):
    import re

    candidates = []
    for group in groups:
        material, shape = group["material"], group["shape"]
        if change.group_sources:
            quotes = change.group_sources
            if not all(text.count(quote) == 1 for quote in quotes):
                continue
            intervals = [(text.index(q), text.index(q) + len(q)) for q in quotes]
            if not all(
                any(a <= s.start and s.end <= b for a, b in intervals) for s in group["sources"]
            ):
                continue
        attr = change.target.split(".")[-1]
        if attr == "material":
            if span.start == material.evidence.start and span.end == material.evidence.end:
                candidates.append(group)
        elif attr == "shape":
            if shape and span.start == shape.evidence.start and span.end == shape.evidence.end:
                candidates.append(group)
        elif group["left"] <= span.start and span.end <= material.evidence.end:
            if shape:
                # A conjunction separates this modifier from the other shape's phrase.
                gap = text[
                    min(span.end, shape.evidence.end) : max(span.start, shape.evidence.start)
                ]
                if re.search(r"\b(?:and|or|и|или)\b", gap, re.I):
                    continue
            candidates.append(group)
    return candidates[0] if len(candidates) == 1 else None


def typed_source_binding(change, peer, target, group, text):
    """Typed shape is not target authority: retain the Parser's subject/binding.

    The sole existing alias is an unlocated stone attribute into its independently
    source-associated neutral group. A named center/side owner cannot use that alias.
    Product/component dimensions without a writable Parser binding stay unresolved.
    """
    from jewelai_parser import ownership_context, source_governance
    from jewelai_parser.full_message import _SUBJECT_PATTERNS

    update = peer.parser_update
    if (
        update is None
        or update.value.kind in {"term", "dimensions_scale"}
        or peer.certainty != "explicit"
        or peer.classification not in {"requirement", "preference"}
        or peer.target != update.target.value
    ):
        return False
    source_component = "product" if peer.subject == "overall_design" else peer.subject
    if target == update.concrete_target:
        return source_component == change.component
    if (
        group is None
        or not change.target.startswith("stone.")
        or update.target.value != "center_stone." + change.target.removeprefix("stone.")
        or peer.subject != "center_stone"
    ):
        return False
    with source_governance("1.3.0"):
        left, right, _ = ownership_context(text, peer.evidence.start, peer.evidence.end)
    return all(
        left <= source.start < source.end <= right for source in group["sources"]
    ) and not any(
        _SUBJECT_PATTERNS[owner].search(text, left, right)
        for owner in ("center_stone", "side_stones")
    )


def evaluate_input(meaning, *, text, parsed, revision, runtime, locale, selections=()):
    """Retain every proposal plus recognized Parser evidence missing from the model."""
    import json

    from jewelai_domain.lock_protection import state_fields
    from jewelai_domain.models_v1_1 import DesignV1_2

    from .kb2_runtime import LexicalEntry
    from .semantic_proposal import _source_conflicts

    groups = source_groups(parsed, runtime.lexicon, text)
    outcomes = []
    used = set()
    fields = state_fields(DesignV1_2.model_validate(revision.design.model_dump(mode="json")))
    for change in meaning.changes:
        span = anchored(change, text)
        if span is not None and isinstance(change.value, str):
            exact = [
                c
                for c in (parsed.candidates if parsed else ())
                if span.start <= c.evidence.start
                and c.evidence.end <= span.end
                and c.normalized_values == (change.value,)
            ]
            if len(exact) == 1:
                span = SourceSpan.model_validate(exact[0].evidence.model_dump(mode="json"))
        result = dict(
            proposal_id=change.proposal_id,
            source=span,
            proposed_target=change.target,
            canonical_target=change.target,
            normalized_value=change.value,
            outcome="UNRESOLVED",
            reason="source_unresolved",
            qualification=dict(lookup_performed=False, claim_coverage="not_looked_up"),
        )
        if meaning.based_on_revision != revision.revision_id:
            outcomes.append(CandidateOutcome(**dict(result, reason="stale_meaning")))
            continue
        if change.selection_index is not None:
            if (
                change.selection_index >= len(selections)
                or change.target != "jewelry_type"
                or selections[change.selection_index].value != change.value
            ):
                outcomes.append(CandidateOutcome(**result))
                continue
        elif span is None:
            outcomes.append(CandidateOutcome(**result))
            continue
        peers = [
            c
            for c in (parsed.candidates if parsed else ())
            if span and span.start <= c.evidence.start and c.evidence.end <= span.end
        ]
        # A mismatched typed proposal must not consume the independently parsed
        # intended target; retain it as a missing proposal in the outcome ledger.
        used.update(
            c.candidate_id
            for c in peers
            if c.parser_update is None or c.parser_update.value.kind == "term"
        )
        if (
            meaning.intent != "creation"
            or change.disposition != "selection"
            or change.operation != "set"
        ):
            outcomes.append(
                CandidateOutcome(
                    **dict(result, outcome="NO_COMMIT", reason="not_explicit_selection")
                )
            )
            continue
        if (span is not None and source_question(text, span)) or any(
            c.classification in {"question", "prohibition", "preservation"}
            or c.certainty == "ambiguous"
            for c in peers
        ):
            outcomes.append(CandidateOutcome(**dict(result, reason="source_not_selected")))
            continue
        if span and change.target in {"jewelry_type", "metal.material", "metal.color"}:
            checked = change.model_copy(update={"source": span, "source_phrase": None})
            if any(_source_conflicts(checked, text, parsed)):
                outcomes.append(CandidateOutcome(**dict(result, reason="source_scope_conflict")))
                continue
        expected_component = (
            "stone"
            if change.target.startswith("stone.")
            else "product_body"
            if change.target.startswith("metal.")
            else "center_stone"
            if change.target.startswith("center_stone.")
            else "side_stones"
            if change.target.startswith("side_stones.")
            else "product"
        )
        if change.component != expected_component:
            outcomes.append(CandidateOutcome(**dict(result, reason="component_unresolved")))
            continue
        if span and change.target.startswith(("metal.", "center_stone.", "side_stones.")):
            from jewelai_parser import ownership_context, source_governance

            with source_governance("1.3.0"):
                left, right, anchors = ownership_context(text, span.start, span.end)
            owners = {owner for a, b, owner, _ in anchors if left <= a < b <= right}
            if change.target.startswith("metal.") and owners - {"product", "product_body"}:
                outcomes.append(
                    CandidateOutcome(**dict(result, reason="component_source_mismatch"))
                )
                continue
            from jewelai_parser.full_message import _SUBJECT_PATTERNS

            named = _SUBJECT_PATTERNS.get(expected_component)
            if change.target.startswith(("center_stone.", "side_stones.")) and (
                named is None or named.search(text, left, right) is None
            ):
                outcomes.append(
                    CandidateOutcome(**dict(result, reason="explicit_location_missing"))
                )
                continue
        target = change.target
        group = None
        if target.startswith("stone."):
            group = associate_group(change, span, groups, text)
            if group is None:
                outcomes.append(
                    CandidateOutcome(
                        **dict(
                            result, canonical_target=None, reason="group_relationship_unresolved"
                        )
                    )
                )
                continue
            suffix = target.removeprefix("stone.")
            target = (
                f"stone_groups.{group['group_id']}.quantity"
                if suffix == "count"
                else f"stone_groups.{group['group_id']}.stones.{suffix}"
            )
            result.update(
                canonical_target=target, group_id=group["group_id"], group_sources=group["sources"]
            )
        elif tuple(target.split(".")) not in fields:
            outcomes.append(CandidateOutcome(**dict(result, reason="canonical_target_unavailable")))
            continue
        value = typed_source_value(target, span.text) if span else None
        typed_values = []
        typed_peers = [
            peer
            for peer in peers
            if peer.parser_update is not None and peer.parser_update.value.kind != "term"
        ]
        for peer in typed_peers:
            update = peer.parser_update
            if not typed_source_binding(change, peer, target, group, text):
                continue
            used.add(peer.candidate_id)
            if update.value.kind == "style_terms":
                # Reuse the existing typed Parser collection contract. No string is
                # coerced into a canonical collection and no unsupported term is added.
                if update.target.value == target:
                    matches = [
                        runtime.lexicon.normalize(term, locale=locale, category="style")
                        for term in update.value.terms
                    ]
                    if all(match.outcome == "resolved" for match in matches):
                        typed_values.append([match.candidate.domain_id for match in matches])
            else:
                typed_values.append(update.value.model_dump(mode="json").get("value"))
        if value is None and typed_peers and not typed_values:
            outcomes.append(
                CandidateOutcome(**dict(result, reason="typed_source_binding_mismatch"))
            )
            continue
        if value is None and len(typed_values) == 1:
            value = typed_values[0]
        category = canonical_category(change.target)
        if value is not None:
            if change.value != value:
                outcomes.append(CandidateOutcome(**dict(result, reason="typed_value_disagreement")))
                continue
            unit = value.get("unit") if isinstance(value, dict) else None
            qualification = (
                runtime.qualify("karat", locale="en")
                if unit == "karat"
                else dict(
                    outcome="typed_source", lookup_performed=False, claim_coverage="not_looked_up"
                )
            )
            qualification["normalization_authority"] = "exact_typed_literal"
            if isinstance(value, list):
                qualification = dict(
                    outcome="source_normalized_collection",
                    normalization_authority="parser_typed_collection",
                    items=[runtime.qualify(item, locale=locale) for item in value],
                    lookup_performed=True,
                )
        elif isinstance(change.value, str):
            if category is None and not any(
                c.target == target and c.certainty == "explicit" for c in peers
            ):
                outcomes.append(
                    CandidateOutcome(
                        **dict(
                            result,
                            reason="canonical_lexical_binding_unavailable",
                            qualification=runtime.qualify(
                                change.value,
                                locale=locale,
                                source_text=span.text if span else None,
                            ),
                        )
                    )
                )
                continue
            source_term = span.text if span else change.value
            if change.selection_index is not None and change.value in runtime.lexicon:
                # The validated widget carries a canonical ID, not localized user text.
                # Resolve its governed label; retain qualification and Matrix authority.
                source_term = getattr(runtime.lexicon[change.value].canonical_terms, locale)
            match = runtime.lexicon.normalize(source_term, locale=locale, category=category)
            if match.outcome != "resolved" or match.candidate.domain_id != change.value:
                qualification = runtime.qualify(
                    change.value, locale=locale, source_text=span.text if span else None
                )
                outcomes.append(
                    CandidateOutcome(
                        **dict(
                            result, reason="source_value_unresolved", qualification=qualification
                        )
                    )
                )
                continue
            value = match.candidate.domain_id
            qualification = runtime.qualify(value, locale=locale)
            entry = runtime.lexicon[value]
            qualification["normalization_authority"] = (
                "published_kb2_term" if isinstance(entry, LexicalEntry) else "dictionary_lexical"
            )
        else:
            outcomes.append(CandidateOutcome(**dict(result, reason="typed_source_unresolved")))
            continue
        result.update(normalized_value=value, qualification=qualification)
        # Exact existing Dictionary/typed literals retain their prior source authority.
        # KB2-only terminology must be reviewed; claims are not a blanket user-fact veto.
        if (
            qualification.get("normalization_authority") == "published_kb2_term"
            and qualification["outcome"] != "reviewed_user_normalization"
        ):
            outcomes.append(CandidateOutcome(**dict(result, reason=qualification["outcome"])))
            continue
        outcomes.append(CandidateOutcome(**dict(result, reason="source_eligible")))
    competing = {}
    for result in outcomes:
        if result.reason == "source_eligible":
            competing.setdefault(result.canonical_target, set()).add(
                json.dumps(result.normalized_value, sort_keys=True)
            )
    outcomes = [
        r.model_copy(update={"reason": "conflicting_values"})
        if len(competing.get(r.canonical_target, ())) > 1
        else r
        for r in outcomes
    ]
    for candidate in parsed.candidates if parsed else ():
        if candidate.candidate_id not in used and candidate.target is not None:
            outcomes.append(
                CandidateOutcome(
                    proposal_id="parser:" + candidate.candidate_id,
                    source=SourceSpan.model_validate(candidate.evidence.model_dump(mode="json")),
                    proposed_target=candidate.target,
                    canonical_target=None,
                    outcome="UNRESOLVED",
                    reason="missing_model_proposal",
                    normalized_value=list(candidate.normalized_values),
                    qualification=dict(lookup_performed=False, claim_coverage="not_looked_up"),
                )
            )
    return tuple(outcomes)
