"""Internal US-01 LLM proposals and source-backed SO arbitration.

This is not a Parser format or a second Product State. LLM output is untrusted;
the existing Parser independently consumes the original text, and only SO's
evidenced decisions may be passed to the existing Matrix/State machinery.
"""

from typing import Annotated, Literal
from uuid import UUID

from jewelai_domain.clarification_state import StrictEvidenceModel
from jewelai_domain.dictionary import DictionaryCategory
from jewelai_parser.knowledge_matcher import KnowledgeLibraryMatcher
from pydantic import Field, StringConstraints, model_validator

VERSION = "jewelai.us01.semantic-proposal/1.0.0"
Short = Annotated[str, StringConstraints(strict=True, max_length=160)]


class SourceSpan(StrictEvidenceModel):
    start: int = Field(strict=True, ge=0, le=2000)
    end: int = Field(strict=True, gt=0, le=2000)
    text: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2000)]

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("Source span must be nonempty and ordered")
        return self


class SemanticChange(StrictEvidenceModel):
    proposal_id: Short
    target: Short
    value: str | int | float
    operation: Literal["set", "keep", "remove"] = "set"
    component: Literal["product", "product_body", "stone", "center_stone", "side_stones", "unknown"]
    disposition: Literal["selection", "question", "recommendation", "uncertain", "rejected"]
    source: SourceSpan | None = None
    source_phrase: (
        Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2000)] | None
    ) = None
    selection_index: int | None = Field(default=None, strict=True, ge=0, le=0)
    quantity_scope: Literal["EACH", "PAIR", "TOTAL"] | None = None
    unit: Short | None = None

    @model_validator(mode="after")
    def one_source(self):
        if (
            sum(
                value is not None
                for value in (self.source, self.source_phrase, self.selection_index)
            )
            != 1
        ):
            raise ValueError("Exactly one raw span or typed selection source is required")
        return self


class SemanticProposal(StrictEvidenceModel):
    contract_version: Literal["jewelai.us01.semantic-proposal/1.0.0"] = VERSION
    based_on_revision: UUID
    intent: Literal["creation", "information", "greeting", "uncertain"]
    changes: tuple[SemanticChange, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({c.proposal_id for c in self.changes}) != len(self.changes):
            raise ValueError("Proposal identities must be unique")
        return self


class ArbitrationDecision(StrictEvidenceModel):
    proposal_id: str
    outcome: Literal["ACCEPT", "CLARIFY", "NO_COMMIT"]
    reason: Literal[
        "source_mismatch",
        "not_a_selection",
        "source_not_selected",
        "scope_unresolved",
        "unsupported_target",
        "unqualified_term",
        "interpreter_disagreement",
        "protected_state",
        "existing_value",
        "explicit_source",
        "competing_values",
        "invalid_revision",
        "matrix_blocked",
    ]
    parser_candidate_ids: tuple[str, ...] = ()
    mapping_ids: tuple[str, ...] = ()
    source_span: SourceSpan | None = None


# These are existing canonical initial-creation bindings, not inferred bindings
# from Policy.effect or from arbitrary concept kinds. Stone groups are not made.
_BINDINGS = {
    "jewelry_type": ("product", DictionaryCategory.JEWELRY_TYPE, "jewelry_type"),
    "metal.material": ("product_body", DictionaryCategory.METAL_MATERIAL, "metal_material"),
    "metal.color": ("product_body", DictionaryCategory.METAL_COLOR, "metal_color"),
}


def source_target_matches(model_target, parser_target):
    """Compare lexical gemstone evidence without adopting Parser attachment hints."""
    return model_target == parser_target or (
        model_target == "stone.material"
        and parser_target in {"center_stone.material", "side_stones.{group_id}.stones.material"}
    )


def _qualified_mapping(change, dictionary, runtime, locale):
    """A DIRECT release mapping or existing Dictionary supplies lexical meaning.

    Core conversation does not require complete professional Knowledge coverage.
    A missing source term remains unresolved; no external/future catalog fallback.
    """
    if runtime is not None:
        match = KnowledgeLibraryMatcher(runtime).match(
            change.source.text, locale=locale, allowed_concept_ids=(str(change.value),)
        )
        concepts = {c.concept_id: c.kind for c in runtime.domain_knowledge}
        if (
            match.outcome == "resolved"
            and match.candidate.mapping_mode == "DIRECT"
            and concepts.get(str(change.value)) == _BINDINGS[change.target][2]
        ):
            return (match.candidate.mapping_id,)
    try:
        entry = dictionary[str(change.value)]
    except KeyError:
        return ()
    if entry.category != _BINDINGS[change.target][1]:
        return ()
    from jewelai_domain.dictionary import DictionaryLocale, normalize_dictionary_text

    requested = DictionaryLocale(locale)
    terms = (entry.canonical_terms.for_locale(requested), *entry.synonyms.for_locale(requested))

    if normalize_dictionary_text(change.source.text) in {
        normalize_dictionary_text(t) for t in terms
    }:
        return (f"dictionary:{entry.domain_id}",)
    return ()


def _source_conflicts(change, text, parsed):
    """Find same-object contradictions outside the model's chosen source span.

    Parser target hints alone cannot attach component metal to the body. Reuse
    its original-offset ownership boundaries/anchors, and compare adjacent
    material/color pairs as a conjunction: rejecting yellow gold does not reject
    white gold. No negative candidate becomes a positive update or a winner.
    """
    from jewelai_parser import ownership_context, source_governance

    if parsed is None or change.target not in _BINDINGS:
        return (), ()

    def body_scope(candidate):
        span = candidate.evidence
        left, right, anchors = ownership_context(text, span.start, span.end)
        return not any(
            left <= a < b <= right and owner not in {"product", "product_body"}
            for a, b, owner, _ in anchors
        )

    def qualifiers(span, classification):
        import re

        other_target = {
            "metal.material": "metal.color",
            "metal.color": "metal.material",
        }.get(change.target)
        values = set()
        if other_target is None:
            return values
        colors = {}
        for other in parsed.candidates:
            if (
                other.target != other_target
                or other.subject != "product_body"
                or other.classification not in classification
                or other.certainty != "explicit"
                or not body_scope(other)
            ):
                continue
            colors[(other.evidence.start, other.evidence.end)] = other.normalized_values
            # Only immediate pre-material color / post-color material. A color
            # elsewhere in the assertion must not qualify this prohibition.
            start, end = (
                (other.evidence.end, span.start)
                if change.target == "metal.material"
                else (span.end, other.evidence.start)
            )
            if start < end and text[start:end].isspace():
                values.update(other.normalized_values)
        if change.target == "metal.material":
            # A coordinated modifier list shares its material: "no white and
            # yellow gold" prohibits both, not just the nearest yellow token.
            boundary = span.start
            adjacent = True
            for (start, end), normalized in sorted(colors.items(), reverse=True):
                if end >= boundary:
                    continue
                gap = text[end:boundary]
                if not (
                    gap.isspace()
                    if adjacent
                    else re.fullmatch(r"\s*(?:and|or|и|или|,)\s*", gap, re.I)
                ):
                    break
                values.update(normalized)
                boundary, adjacent = start, False
        return values

    with source_governance(parsed.parse_version):
        positive_qualifiers = (
            qualifiers(change.source, {"requirement", "preference"})
            if change.source is not None
            else set()
        )
        conflicts = []
        competing = []
        for candidate in parsed.candidates:
            if (
                candidate.target != change.target
                or candidate.subject != _BINDINGS[change.target][0]
                or not body_scope(candidate)
            ):
                continue
            # The model may omit a second value entirely. It cannot thereby
            # choose the first value, even across a sentence/semicolon boundary.
            # A rejected other value or a component's metal is not competition.
            if candidate.classification in {"requirement", "preference"} and set(
                candidate.normalized_values
            ) - {str(change.value)}:
                competing.append(candidate)
            if (
                candidate.classification != "prohibition"
                or candidate.certainty != "explicit"
                or str(change.value) not in candidate.normalized_values
            ):
                continue
            negative_qualifiers = qualifiers(candidate.evidence, {"prohibition"})
            if (
                len(positive_qualifiers) == 1
                and negative_qualifiers
                and positive_qualifiers.isdisjoint(negative_qualifiers)
            ):
                continue
            conflicts.append(candidate)
        return tuple(conflicts), tuple(competing)


def arbitrate(
    proposal,
    *,
    text,
    parsed,
    revision,
    dictionary,
    runtime=None,
    locale="en",
    selections=(),
    _legacy_source_proof=False,
    _cross_span_checks=True,
    _source_value_checks=True,
):
    """Compare actual independent evidence; agreement is not consent or authority.

    A missing Parser candidate can be accepted by a direct source/mapping proof.
    A guessed entity, count scope or unsupported target requires clarification.
    Only existing approved first-creation targets can reach the Matrix in US-01.
    """
    from .first_turn import (
        _CREATION,
        CreationFact,
        _complete_nominal_tail,
        _creation_assertion_end,
        _direct_creation_subject,
        _professional_creation_subject,
        creation_body_ownership,
    )

    # Historical modes reproduce a complete historical proof, never a hybrid
    # with current gemstone peer mapping. These switches are read-only internals.
    _source_value_checks = _source_value_checks and _cross_span_checks and not _legacy_source_proof

    # Offsets are SO evidence, not model arithmetic. A compact model may quote
    # a phrase; only a UNIQUE exact occurrence can establish its source span.
    # Repeated or missing quotes remain unresolved, never an arbitrary first hit.
    anchored = []
    import re

    for change in proposal.changes:
        if change.source_phrase is not None:
            hits = tuple(re.finditer(re.escape(change.source_phrase), text))
            if len(hits) == 1:
                match = hits[0]
                start, end, phrase = match.start(), match.end(), match.group()
                if (
                    change.target == "jewelry_type"
                    and change.component == "product"
                    and change.disposition == "selection"
                    and parsed is not None
                ):
                    # A model may quote a modifier-rich noun phrase rather than
                    # just the product noun. The unique independent Parser noun
                    # owns jewelry_type; metal/color spans retain their own
                    # separate ownership and must never be smuggled into it.
                    nouns = {
                        (c.evidence.start, c.evidence.end, c.evidence.text)
                        for c in parsed.candidates
                        if c.target == "jewelry_type"
                        and c.normalized_values == (change.value,)
                        and c.subject == "product"
                        and c.certainty == "explicit"
                        and c.classification in {"requirement", "preference"}
                        and start <= c.evidence.start < c.evidence.end <= end
                    }
                    if len(nouns) == 1:
                        start, end, phrase = next(iter(nouns))
                change = change.model_copy(
                    update={
                        "source": SourceSpan(start=start, end=end, text=phrase),
                        "source_phrase": None,
                    }
                )
            elif (
                change.target == "jewelry_type"
                and change.component == "product"
                and change.disposition == "selection"
                and parsed is not None
            ):
                # The model sometimes skips intervening modifiers when quoting
                # "pair of earrings" from "pair of 18K white gold earrings".
                # Rebind ONLY to one independently proven exact Parser noun.
                # A missing, repeated, or invented quote never gains authority.
                nouns = tuple(
                    c
                    for c in parsed.candidates
                    if c.target == "jewelry_type"
                    and c.normalized_values == (change.value,)
                    and c.subject == "product"
                    and c.certainty == "explicit"
                    and c.classification in {"requirement", "preference"}
                    and re.search(
                        r"(?<!\w)" + re.escape(c.evidence.text) + r"(?!\w)",
                        change.source_phrase,
                        re.I,
                    )
                )
                spans = {(c.evidence.start, c.evidence.end, c.evidence.text) for c in nouns}
                if len(spans) == 1:
                    start, end, noun = next(iter(spans))
                    # A compressed quote must preserve its word order locally;
                    # otherwise a fabricated product mention is rejected.
                    phrase_words = re.findall(r"[\w-]+", change.source_phrase.casefold())
                    original_words = re.findall(
                        r"[\w-]+", text[max(0, start - 85) : end].casefold()
                    )
                    position = 0
                    for word in original_words:
                        if position < len(phrase_words) and word == phrase_words[position]:
                            position += 1
                    if position == len(phrase_words):
                        change = change.model_copy(
                            update={
                                "source": SourceSpan(start=start, end=end, text=noun),
                                "source_phrase": None,
                            }
                        )
        anchored.append(change)
    proposal = proposal.model_copy(update={"changes": tuple(anchored)})

    results = []
    products = [c for c in proposal.changes if c.target == "jewelry_type"]
    product = products[0] if len(products) == 1 else None
    if not _legacy_source_proof and products and len({c.value for c in products}) == 1:
        # A matching widget and raw phrase name the same product. Use a raw
        # occurrence to verify body ownership, while each proposal keeps its
        # original, separately checked source in the retained evidence.
        product = next((c for c in products if c.source is not None), products[0])
        if product.selection_index is not None and parsed is not None:
            peers = [
                c
                for c in parsed.candidates
                if c.target == "jewelry_type"
                and c.normalized_values == (product.value,)
                and c.certainty == "explicit"
                and c.classification in {"requirement", "preference"}
            ]
            spans = {(c.evidence.start, c.evidence.end, c.evidence.text) for c in peers}
            if len(spans) == 1:
                start, end, phrase = next(iter(spans))
                candidate = product.model_copy(
                    update={
                        "source": SourceSpan(start=start, end=end, text=phrase),
                        "selection_index": None,
                    }
                )
                if _qualified_mapping(candidate, dictionary, runtime, locale):
                    product = candidate
    predicate = _CREATION.match(text)
    if not _legacy_source_proof and predicate is None:
        # A nominal initial design idea needs no imperative boilerplate. The
        # same complete nominal grammar still rejects questions, alternatives,
        # informational heads and unsupported actions; model intent is checked
        # independently for every change below.
        predicate = re.match(r"^\s*", text)
    source_selected = bool(
        parsed is not None
        and product is not None
        and product.source is not None
        and predicate is not None
        and (_legacy_source_proof or text[_creation_assertion_end(text, predicate) :][:1] != "?")
        and (
            _direct_creation_subject(
                parsed,
                CreationFact(
                    target="jewelry_type",
                    value=str(product.value),
                    candidate_id=product.proposal_id,
                    start=product.source.start,
                    end=product.source.end,
                    text=product.source.text,
                    mapping_ids=(),
                ),
                predicate,
            )
            or _professional_creation_subject(
                parsed,
                CreationFact(
                    target="jewelry_type",
                    value=str(product.value),
                    candidate_id=product.proposal_id,
                    start=product.source.start,
                    end=product.source.end,
                    text=product.source.text,
                    mapping_ids=(),
                ),
                predicate,
            )
        )
    )
    literal_selection = False
    literal_materials, literal_colors = [], []
    if product is not None and product.selection_index is not None and selections:
        # A separately retained dropdown can accompany a bare literal metal
        # phrase. Require full raw-span coverage: no hidden question, negation,
        # alternative, information noun or unrelated owner can be skipped.
        remaining = list(text)
        for change in proposal.changes:
            if (
                change.source is not None
                and change.target in {"metal.material", "metal.color"}
                and change.disposition == "selection"
                and change.operation == "set"
                and text[change.source.start : change.source.end] == change.source.text
                and (
                    _legacy_source_proof
                    or change.component == "product_body"
                    and _qualified_mapping(change, dictionary, runtime, locale)
                )
            ):
                remaining[change.source.start : change.source.end] = " " * (
                    change.source.end - change.source.start
                )
        import re

        source_selected = not re.sub(r"[\s.!]", "", "".join(remaining))
        literal_selection = source_selected
        if not _legacy_source_proof:
            # With a typed product, prove the body phrase at the start of the
            # original text. Stone adjuncts may follow, but cannot borrow that
            # phrase's body ownership. Nothing is erased on the model's say-so.
            def literal_sources(target):
                return tuple(
                    c.source
                    for c in proposal.changes
                    if c.target == target
                    and c.source is not None
                    and c.component == "product_body"
                    and c.disposition == "selection"
                    and c.operation == "set"
                    and text[c.source.start : c.source.end] == c.source.text
                    and _qualified_mapping(c, dictionary, runtime, locale)
                )

            for material in literal_sources("metal.material"):
                for color in (None, *literal_sources("metal.color")):
                    start = material.start
                    if color is not None:
                        if color.end > material.start or text[color.end : material.start].strip():
                            continue
                        start = color.start
                    end = len(text.rstrip(" \t\r\n.!"))
                    if (
                        not text[:start].strip()
                        and parsed is not None
                        and _complete_nominal_tail(parsed, material.end, end)
                    ):
                        literal_materials.append(material)
                        if color is not None:
                            literal_colors.append(color)
            source_selected = literal_selection = bool(literal_materials)

    def verified_sources(target):
        return tuple(
            c.source
            for c in proposal.changes
            if c.target == target
            and c.source is not None
            and text[c.source.start : c.source.end] == c.source.text
            and _qualified_mapping(c, dictionary, runtime, locale)
        )

    materials = verified_sources("metal.material")
    colors = (None, *verified_sources("metal.color"))
    for c in proposal.changes:
        # Ownership belongs to this exact source occurrence, not the first
        # same-valued material/color proposal elsewhere in the utterance.
        body_owned = (
            literal_selection and (_legacy_source_proof or c.source in literal_materials)
        ) or any(
            creation_body_ownership(text, product.source if product else None, c.source, color)[0]
            for color in colors
        )
        color_owned = (
            literal_selection and (_legacy_source_proof or c.source in literal_colors)
        ) or any(
            creation_body_ownership(text, product.source if product else None, material, c.source)[
                1
            ]
            for material in materials
        )
        peers = (
            tuple(
                p
                for p in parsed.candidates
                if c.source is not None
                and p.evidence.start < c.source.end
                and c.source.start < p.evidence.end
                and (
                    source_target_matches(c.target, p.target)
                    if _source_value_checks
                    else p.target == c.target
                )
            )
            if parsed
            else ()
        )
        prohibitions, alternatives = (
            _source_conflicts(c, text, parsed) if _cross_span_checks else ((), ())
        )
        ids = tuple(dict.fromkeys(p.candidate_id for p in (*peers, *prohibitions, *alternatives)))
        mappings = ()
        if proposal.based_on_revision != revision.revision_id:
            outcome, reason = "NO_COMMIT", "invalid_revision"
        elif c.source is not None and (
            c.source.end > len(text) or text[c.source.start : c.source.end] != c.source.text
        ):
            outcome, reason = "NO_COMMIT", "source_mismatch"
        elif c.source is None and c.selection_index is None:
            outcome, reason = "CLARIFY", "source_mismatch"
        elif proposal.intent != "creation" or c.disposition != "selection" or c.operation != "set":
            outcome, reason = "NO_COMMIT", "not_a_selection"
        elif prohibitions:
            outcome, reason = "CLARIFY", "interpreter_disagreement"
        elif alternatives:
            outcome, reason = "CLARIFY", "competing_values"
        elif c.selection_index is not None:
            selected = (
                selections[c.selection_index] if len(selections) > c.selection_index else None
            )
            if (
                selected is None
                or c.target != "jewelry_type"
                or selected.value != c.value
                or c.component != "product"
            ):
                outcome, reason = "NO_COMMIT", "source_mismatch"
            else:
                from .natural_turn import product_options

                options = product_options(runtime, locale) if runtime is not None else ()
                mappings = tuple(o["mapping_id"] for o in options if o["value"] == c.value)
                competing = (
                    tuple(
                        p
                        for p in parsed.candidates
                        if p.target == "jewelry_type"
                        and p.normalized_values
                        and p.normalized_values != (c.value,)
                    )
                    if parsed
                    else ()
                )
                outcome, reason = (
                    ("CLARIFY", "competing_values")
                    if competing
                    else ("ACCEPT", "explicit_source")
                    if mappings
                    else ("CLARIFY", "unqualified_term")
                )
        elif any(
            p.classification not in {"requirement", "preference"} or p.certainty != "explicit"
            for p in peers
        ):
            outcome, reason = "CLARIFY", "interpreter_disagreement"
        elif (
            _source_value_checks
            and c.target not in _BINDINGS
            and any(p.normalized_values and str(c.value) not in p.normalized_values for p in peers)
        ):
            # Unallocated is not synonymous with source-backed. Preserve the
            # model proposal, but identify a contradictory gemstone explicitly.
            outcome, reason = "CLARIFY", "interpreter_disagreement"
        elif c.target not in _BINDINGS:
            outcome, reason = (
                "CLARIFY",
                "scope_unresolved" if "stone" in c.target else "unsupported_target",
            )
        elif c.component != _BINDINGS[c.target][0] or c.quantity_scope is not None or c.unit:
            outcome, reason = "CLARIFY", "scope_unresolved"
        elif not source_selected:
            outcome, reason = "CLARIFY", "source_not_selected"
        elif (
            c.target == "metal.material"
            and not body_owned
            or c.target == "metal.color"
            and not color_owned
        ):
            outcome, reason = "CLARIFY", "scope_unresolved"
        elif not (mappings := _qualified_mapping(c, dictionary, runtime, locale)):
            outcome, reason = "CLARIFY", "unqualified_term"
        elif any(p.normalized_values and str(c.value) not in p.normalized_values for p in peers):
            outcome, reason = "CLARIFY", "interpreter_disagreement"
        else:
            old = revision.design
            for key in c.target.split("."):
                old = getattr(old, key)
            if old is not None and getattr(old, "value", None) != c.value:
                outcome, reason = (
                    "NO_COMMIT",
                    "protected_state" if old.locked or old.confirmed else "existing_value",
                )
            else:
                outcome, reason = "ACCEPT", "explicit_source"
        if outcome == "ACCEPT":
            old = revision.design
            for key in c.target.split("."):
                old = getattr(old, key)
            if old is not None and getattr(old, "value", None) != c.value:
                outcome, reason = (
                    "NO_COMMIT",
                    "protected_state" if old.locked or old.confirmed else "existing_value",
                )
        results.append(
            ArbitrationDecision(
                proposal_id=c.proposal_id,
                outcome=outcome,
                reason=reason,
                parser_candidate_ids=ids,
                mapping_ids=mappings,
                source_span=c.source
                if c.source is not None
                and c.source.end <= len(text)
                and text[c.source.start : c.source.end] == c.source.text
                else None,
            )
        )
    # Both interpreters agreeing does not select one of two incompatible facts.
    conflicting = {
        c.target
        for c in proposal.changes
        if len(
            {
                str(other.value)
                for other in proposal.changes
                if other.target == c.target and other.disposition == "selection"
            }
        )
        > 1
    }
    return tuple(
        d.model_copy(update={"outcome": "CLARIFY", "reason": "competing_values"})
        if c.target in conflicting and d.outcome == "ACCEPT"
        else d
        for c, d in zip(proposal.changes, results, strict=True)
    )
