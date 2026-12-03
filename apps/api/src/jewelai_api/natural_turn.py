"""US-01 first-turn SO functions; one canonical State, untrusted model proposals.

No clarification/coverage/IFP workflow is started here. Legacy first-turn1 and its
recorded Parser governance remain intact. Network work occurs outside repository
transactions; a write-once delivered reply is distinct from the committed input.
"""

import hashlib
import json
import re
from copy import copy
from datetime import UTC
from types import SimpleNamespace
from typing import Annotated, Literal
from uuid import UUID

from jewelai_domain.clarification_state import StrictEvidenceModel, evidence_hash
from jewelai_domain.knowledge_policy import RuntimeProvenance, RuntimeSemanticState
from jewelai_domain.knowledge_runtime import bind_verified_release
from jewelai_domain.models import Explicit, KnownValue, MessageSource
from jewelai_domain.revisions import revise_design
from jewelai_parser import parse_full_message
from jewelai_prompts import EnrichmentProposal, enrich_prompt_with_active_release
from jewelai_prompts.final_prompt import FinalPromptDesignFact
from jewelai_prompts.review_description import render_review_description
from jewelai_prompts.revision_projection import project_revision
from pydantic import Field, StringConstraints, model_validator

from .conversation_model import ConversationContext
from .first_turn import CreationFact
from .semantic_proposal import ArbitrationDecision, SemanticProposal, arbitrate

CONTRACT = "jewelai.us01.first-turn/2.0.0"
SEMANTIC_VERSION = "jewelai.us01.meaning/1.0.0"
REPLY_VERSION = "jewelai.us01.reply/1.0.0"
RawText = Annotated[str, StringConstraints(strict=True, max_length=2000)]


class ProductSelection(StrictEvidenceModel):
    target: Literal["jewelry_type"] = "jewelry_type"
    value: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,79}$")]


class TranscriptSource(StrictEvidenceModel):
    kind: Literal["editable_transcript"]
    user_edited: bool


class NaturalTurnRequest(StrictEvidenceModel):
    schema_version: Literal["2.0.0"]
    turn_id: UUID
    expected_revision_id: UUID
    original_text: RawText = ""
    selections: tuple[ProductSelection, ...] = Field(default=(), max_length=1)
    transcript: TranscriptSource | None = None

    @model_validator(mode="after")
    def valid_input(self):
        if not self.original_text.strip() and not self.selections:
            raise ValueError("First turn requires text or a typed product selection")
        if self.transcript and not self.original_text.strip():
            raise ValueError("Transcript provenance requires actual editable text")
        return self


class SemanticObservation(StrictEvidenceModel):
    source_ref: str
    kind: Literal["term", "stone", "count", "unresolved"]
    text: str
    start: int
    end: int
    normalized_values: tuple[str, ...] = ()
    count: int | None = None
    attachment: None = None
    quantity_scope: None = None
    classification: str


def _hash_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def product_options(runtime, locale):
    """Only qualified compiled product terminology; never a hand-written UI enum."""
    concepts = {c.concept_id for c in runtime.domain_knowledge if c.kind == "jewelry_type"}
    return tuple(
        {"value": m.concept_id, "label": m.canonical_term, "mapping_id": m.mapping_id}
        for m in sorted(runtime.language_mappings, key=lambda m: m.mapping_id)
        if m.concept_id in concepts and m.locale == locale and m.mapping_mode == "DIRECT"
    )


def source_evidence(request, parsed, runtime, locale):
    """Recognized terms/counts are evidence, not automatically addressable stone groups."""
    observations = []
    for c in parsed.candidates if parsed else ():
        span = c.evidence
        stone = any(
            k.concept_id in c.normalized_values and k.kind == "gemstone_material"
            for k in runtime.domain_knowledge
        )
        observations.append(
            SemanticObservation(
                source_ref=c.candidate_id,
                kind="stone" if stone else "term" if c.normalized_values else "unresolved",
                text=span.text,
                start=span.start,
                end=span.end,
                normalized_values=c.normalized_values,
                classification=c.classification.value,
            )
        )
    # Bounded count normalization of actual raw spans only. It does not reuse a
    # Parser's center/side hint as attachment or guess EACH/PAIR/TOTAL.
    numbers = {
        "two": 2,
        "двумя": 2,
        "два": 2,
        "две": 2,
        "three": 3,
        "тремя": 3,
        "три": 3,
        "four": 4,
        "четырьмя": 4,
        "четыре": 4,
    }
    for match in re.finditer(
        r"\b(?:two|three|four|двумя|два|две|тремя|три|четырьмя|четыре|[2-4])\b",
        request.original_text,
        re.I,
    ):
        following = [o for o in observations if o.kind == "stone" and o.start >= match.end()]
        if not following or request.original_text[match.end() : following[0].start].strip():
            continue
        word = match.group().casefold()
        observations.append(
            SemanticObservation(
                source_ref=f"count:{match.start()}:{match.end()}",
                kind="count",
                text=match.group(),
                start=match.start(),
                end=match.end(),
                count=int(word) if word.isdigit() else numbers[word],
                classification=following[0].classification,
            )
        )
    choices = {o["value"]: o for o in product_options(runtime, locale)}
    for index, selection in enumerate(request.selections):
        if selection.value not in choices:
            raise ValueError("Product selection is not in the qualified release")
        observations.append(
            SemanticObservation(
                source_ref=f"selection:{index}",
                kind="term",
                text="",
                start=0,
                end=0,
                normalized_values=(selection.value,),
                classification="requirement",
            )
        )
    return tuple(observations)


def decided_facts(meaning, decisions):
    accepted = {d.proposal_id: d for d in decisions if d.outcome == "ACCEPT"}
    return tuple(
        CreationFact(
            target=c.target,
            value=str(c.value),
            candidate_id=c.proposal_id,
            start=accepted[c.proposal_id].source_span.start
            if accepted[c.proposal_id].source_span
            else 0,
            end=accepted[c.proposal_id].source_span.end
            if accepted[c.proposal_id].source_span
            else 0,
            text=accepted[c.proposal_id].source_span.text
            if accepted[c.proposal_id].source_span
            else "",
            mapping_ids=accepted[c.proposal_id].mapping_ids,
        )
        for c in meaning.changes
        if c.proposal_id in accepted
    )


def matrix_transition(service, parent, source, facts, verified):
    """The model can veto/qualify source-backed candidates, never add a value."""
    proposals = tuple(
        EnrichmentProposal(
            target=f.target,
            value=f.value,
            source_id=f.candidate_id,
            semantic_state=RuntimeSemanticState.NORMALIZED,
            provenance=RuntimeProvenance.NORMALIZED_FROM_USER,
        )
        for f in facts
    )
    matrix = enrich_prompt_with_active_release(
        parent,
        service.artifacts.prompts,
        service.artifact_store,
        knowledge_package_id=verified.package_id,
        knowledge_artifact_version=str(verified.artifact_version),
        active_release=service.active_release,
        validation_report=service.validation_report,
        proposals=proposals,
    )
    payload = parent.design.model_dump(mode="json")
    for decision in matrix.decisions:
        if decision.outcome != "APPLIED":
            continue
        keys = decision.target.split(".")
        old = parent.design
        dest = payload
        for key in keys[:-1]:
            old = getattr(old, key)
            dest = dest[key]
        current = getattr(old, keys[-1])
        if isinstance(current, KnownValue):
            if current.value != decision.result.value:
                raise ValueError("Initial conversation cannot replace existing accepted values")
            continue  # Compatible facts retain original provenance/confirmation/locks.
        if current is not None and (current.locked or current.confirmed):
            continue
        dest[keys[-1]] = Explicit[str](value=decision.result.value, source=source).model_dump(
            mode="json"
        )
    design = type(parent.design).model_validate(payload)
    return design, matrix


def matrix_arbitration(decisions, matrix):
    blocked = {d.proposal.source_id for d in matrix.decisions if d.outcome == "BLOCKED"}
    return tuple(
        d.model_copy(update={"outcome": "NO_COMMIT", "reason": "matrix_blocked"})
        if d.outcome == "ACCEPT" and d.proposal_id in blocked
        else d
        for d in decisions
    )


def current_brief(service, revision, locale, runtime):
    """Reuse canonical projection and existing readable rendering; no final handoff."""
    projection = project_revision(revision)
    facts = tuple(
        FinalPromptDesignFact(
            target=e.concrete_target,
            applicability=e.applicability,
            value=e.value,
            origin=e.origin,
            confirmed=e.confirmed,
            locked=e.locked,
            semantic_state=RuntimeSemanticState.EXPLICIT,
            provenance=RuntimeProvenance.USER_EXPLICIT_LATEST,
            source_ids=(),
        )
        for e in projection.specification_entries
    )
    snapshot = SimpleNamespace(
        locale=locale,
        enrichment_result=SimpleNamespace(availability_overlay=None),
        constraint_evidence=(),
    )

    class QualifiedTerms:
        def __getitem__(self, concept_id):
            try:
                return service.artifacts.dictionary[concept_id]
            except KeyError:
                # Presentation-only qualified terminology, not a new Dictionary
                # artifact, inference rule or authority to accept a parameter.
                def for_locale(requested):
                    terms = {
                        m.canonical_term
                        for m in runtime.language_mappings
                        if m.concept_id == concept_id
                        and m.locale == requested.value
                        and m.mapping_mode == "DIRECT"
                    }
                    if len(terms) != 1:
                        raise KeyError(concept_id)
                    return next(iter(terms))

                return SimpleNamespace(canonical_terms=SimpleNamespace(for_locale=for_locale))

    return render_review_description(snapshot, facts, (), (), dictionary=QualifiedTerms()).text


def reply_options(brief, observations, locale):
    """Explicit fallback wording from State and retained source-only evidence.

    This is not the successful model path or a menu for model selection. The
    adapter authors new natural wording, checked separately by checked_reply.
    """
    ru = locale == "ru"
    unresolved = [o for o in observations if o.kind in {"stone", "count", "unresolved"}]
    note = ""
    if unresolved:
        terms = ", ".join(dict.fromkeys("«" + o.text + "»" for o in unresolved))
        qualifier = (
            (
                "Расположение камней и распределение количества пока не определены."
                if ru
                else "Stone attachment and quantity scope remain unresolved."
            )
            if any(o.kind in {"stone", "count"} for o in unresolved)
            else ""
        )
        note = (
            f"Вы также упомянули {terms}. "
            f"Эти сведения сохранены отдельно и не приняты как параметры. {qualifier}"
            if ru
            else f"You also mentioned {terms}. "
            f"These details are retained separately, not accepted as parameters. {qualifier}"
        ).strip()
    openings = (
        ("Понял ваш замысел.", "Спасибо, начнём с сохранённых деталей.")
        if ru
        else ("I understand your idea.", "Thanks, let's start with the details you provided.")
    )
    degraded = (
        "Резервный ответ без языковой модели." if ru else "Fallback reply without a language model."
    )
    return tuple(
        "\n\n".join(s for s in (degraded, opening, brief, note) if s) for opening in openings
    )


def _checked_saved_assertions(text):
    """Check complete save assertions, without depending on subject/verb order.

    Negation belongs to its quantifier or save predicate; an unrelated denial
    cannot exempt another assertion. Return only qualified/negative universal
    token spans, so "every accepted fact" is not confused with stone allocation.
    Actual named facts and authority are still checked against State below.
    """
    universal = r"\b(?:all|every|each|everything|все|всё|кажд\w*)\b"
    boundary = re.compile(
        r"[.!?;\n]+|\b(?:but|however|но|однако)\b|"
        r"\b(?:and|и)\b(?=\s+(?:(?:not|не)\s+)?" + universal + ")",
        re.I,
    )
    predicates = re.compile(
        r"\b(?:saved|accepted|selected|recorded|сохран\w*|принят\w*|выбран\w*|записан\w*)\b",
        re.I,
    )
    qualifier = re.compile(
        r"(?:all|every|each)\s+(?:accepted|verified|committed|supported)\b|"
        r"(?:все|всё|кажд\w*)\s+(?:принят\w*|проверенн\w*|подтвержд[её]нн\w*)\b",
        re.I,
    )
    result = []
    start = 0
    for end in (*tuple(m.start() for m in boundary.finditer(text)), len(text)):
        clause = text[start:end]
        for quantifier in re.finditer(universal, clause, re.I):
            qualified = qualifier.match(clause, quantifier.start())
            verbs = tuple(
                v
                for v in predicates.finditer(clause)
                if not (qualified and quantifier.end() <= v.start() < qualified.end())
            )
            if not verbs:
                continue
            negative_quantifier = re.search(r"\b(?:not|не)\s+$", clause[: quantifier.start()], re.I)
            for verb in verbs:
                negative_predicate = re.search(
                    r"\b(?:not|never|не|никогда)\s+(?:(?:yet|been|be|ещ[её]|были|был|была)\s+)*$",
                    clause[: verb.start()],
                    re.I,
                )
                if not qualified and not negative_quantifier and not negative_predicate:
                    raise ValueError("Reply globally claims unresolved source facts were saved")
            result.append((start + quantifier.start(), start + quantifier.end()))
        # The next clause begins after this boundary, not at the boundary text.
        match = boundary.match(text, end)
        start = match.end() if match is not None else end
    return tuple(result)


def checked_reply(
    draft,
    options,
    *,
    service=None,
    revision=None,
    runtime=None,
    locale=None,
    observations=(),
    expected_model=None,
    new_delivery=False,
    expected_provider="qwen",
):
    """Critical fact checking, not a neutral-word vocabulary or template selector.

    Free conversational wording is retained. The current independent Parser and
    explicit raw quantity evidence check jewelry claims and component ownership;
    unseen values, false saved claims and unsupported numeric allocations fail
    closed. This bounded check is not general professional-advice qualification.
    """
    from jewelai_parser.full_message import (
        _parse_recorded_message,
        _sentence_bounds,
        _source_governance,
    )

    from .conversation_model import UntrustedConversationDraft

    if (
        not isinstance(draft, UntrustedConversationDraft)
        or not 1 <= len(draft.text) <= 6000
        or expected_provider not in {"qwen", "llama_cpp", "openai"}
        or draft.provider != expected_provider
        or draft.prompt_version != REPLY_VERSION
        or expected_model is not None
        and draft.model != expected_model
    ):
        raise ValueError("Model reply provenance/size mismatch")
    if service is None or revision is None:
        raise ValueError("Reply requires actual committed State")
    parsed = _parse_recorded_message(
        draft.text,
        parse_version="1.3.0",
        locale=locale,
        dictionary=service.artifacts.dictionary,
        knowledge_runtime=runtime,
    )
    known = {
        e.concrete_target: e
        for e in project_revision(revision).specification_entries
        if e.applicability == "value"
    }
    # A fluent reply in the wrong language or an empty-State claim against
    # actual saved facts cannot satisfy the user's first-turn contract.
    if locale == "en" and re.search(r"[\u0400-\u052F]", draft.text):
        raise ValueError("Reply language does not match session locale")
    if locale == "ru" and not re.search(r"[\u0400-\u052F]", draft.text):
        raise ValueError("Reply language does not match session locale")
    if known and re.search(
        r"(?:\bno design (?:details|facts) (?:have been |were )?saved\b|"
        r"\bnothing (?:has been |was )?saved\b|"
        r"пока параметры не сохранены|принятых сведений пока нет)",
        draft.text,
        re.I,
    ):
        raise ValueError("Reply contradicts committed State")
    mentions = {v for o in observations for v in o.normalized_values}
    counts = {o.count for o in observations if o.kind == "count"}
    # A model can produce a spelled-out number absent from the user's text.
    # Numeric digit validation below does not catch "two sapphires".
    # Normalize count words independently of model proposals and reject
    # unsupported quantities, regardless of question/uncertainty phrasing.
    count_words = {
        "two": 2,
        "three": 3,
        "four": 4,
        "два": 2,
        "две": 2,
        "двумя": 2,
        "три": 3,
        "тремя": 3,
        "четыре": 4,
        "четырьмя": 4,
    }
    for word in re.finditer(
        r"(?<![-\w])(?:two|three|four|два|две|двумя|три|тремя|четыре|четырьмя)(?![-\w])",
        draft.text,
        re.I,
    ):
        if count_words[word.group().casefold()] not in counts:
            raise ValueError("Reply contains unchecked numeric facts")
    # A generic "everything was saved" claim cannot be verified by checking
    # only the three writable initial targets. Stone/count observations remain
    # unresolved in US-01 even when the jewelry/body-metal facts are committed.
    unresolved_source = any(o.kind in {"stone", "count", "unresolved"} for o in observations)
    scoped_quantifiers = _checked_saved_assertions(draft.text) if unresolved_source else ()
    covered = []
    acknowledged = set()
    for c in parsed.candidates:
        if not c.normalized_values and c.raw_value is None:
            continue
        if (
            c.target is None
            and c.normalized_values
            and any(
                other.target is not None
                and other.evidence == c.evidence
                and other.normalized_values == c.normalized_values
                for other in parsed.candidates
            )
        ):
            continue  # Generic lexical duplicate; the owned candidate is checked below.
        with _source_governance("1.3.0"):
            left, right = _sentence_bounds(draft.text, c.evidence.start, c.evidence.end)
        sentence = draft.text[left:right]
        questioned = (
            draft.text[right : right + 1] == "?"
            or "?" in sentence
            or bool(
                re.match(
                    r"\s*(?:как|сколько|какие|какой|how|which|are|is|should)\b", sentence, re.I
                )
            )
        )
        assertion = sentence
        if new_delivery:
            assertion, questioned = _reply_assertion_scope(
                draft.text, c.evidence.start, c.evidence.end
            )
        uncertain = questioned or bool(
            re.search(
                r"\b(?:unresolved|unconfirmed|unclear|not yet|not saved|not accepted|mentioned|"
                r"consider(?:ing)?|thinking about|asked about|asking about|wondering about|"
                r"request includes|request mentions|уточн\w*|не определ\w*|не сохран\w*|"
                r"не принят\w*|упомян\w*|рассматрива\w*|интересу\w*|спросил\w*)\b",
                assertion,
                re.I,
            )
        )
        if c.normalized_values:
            entry = known.get(str(c.target))
            committed = entry is not None and tuple(c.normalized_values) == (entry.value,)
            if committed:
                if c.classification == "prohibition" and not questioned:
                    raise ValueError("Reply contradicts committed State")
                if not questioned:
                    acknowledged.add(str(c.target))
            else:
                # A source reference is not a commitment. "Mentioned" or a
                # nearby question cannot authorize a false saved/selected claim.
                claimed_commit = any(
                    not re.search(r"\b(?:not|never|не)\s+(?:yet\s+)?$", sentence[: m.start()], re.I)
                    for m in re.finditer(
                        r"\b(?:saved|accepted|selected|recorded|сохран\w*|принят\w*|выбран\w*|записан\w*)\b",
                        sentence,
                        re.I,
                    )
                )
                if claimed_commit or not (uncertain and set(c.normalized_values) <= mentions):
                    raise ValueError("Reply asserts uncommitted or ungrounded jewelry facts")
        elif c.raw_value is not None and isinstance(c.raw_value, (int, float, dict)):
            # Structured measurements are not unallocated stone counts. The
            # initial slice cannot turn source mentions into saved dimensions,
            # weights or professional estimates, even if a count is also two.
            if isinstance(c.raw_value, dict) or not uncertain or c.raw_value not in counts:
                raise ValueError("Reply invents a measurement or quantity allocation")
        covered.append((c.evidence.start, c.evidence.end))
    # Any bare numeric claim must be backed by retained source quantity and
    # explicitly unresolved/questioned. No inferred weights, units or dimensions.
    for m in re.finditer(r"(?<!\w)\d+(?:[.,]\d+)?", draft.text):
        if not any(a <= m.start() < m.end() <= b for a, b in covered):
            with _source_governance("1.3.0"):
                left, right = _sentence_bounds(draft.text, m.start(), m.end())
            questioned = (
                _reply_assertion_scope(draft.text, m.start(), m.end())[1]
                if new_delivery
                else "?" in draft.text[left : right + 1]
            )
            if float(m.group().replace(",", ".")) not in counts or not questioned:
                raise ValueError("Reply contains unchecked numeric facts")
    if counts and not any(o.kind == "stone" for o in observations):
        raise ValueError("Unresolved count lost its source entity")
    required = {
        target for target in known if target in {"jewelry_type", "metal.material", "metal.color"}
    }
    if not required <= acknowledged:
        raise ValueError("Reply does not acknowledge the actual committed critical facts")
    for sentence in re.split(r"(?<=[.!?])\s+|\n", draft.text):
        if "?" in sentence:
            continue
        if re.search(r"\b(?:unlocked|разблокир\w*)\b", sentence, re.I):
            raise ValueError("An initial reply cannot claim to revoke protection")
        if re.search(r"\b(?:locked|заблокир\w*)\b", sentence, re.I) and not (
            required and all(known[t].locked for t in required)
        ):
            raise ValueError("Reply claims protection absent from committed State")
        if re.search(r"\b(?:confirmed|подтвержд[её]н\w*)\b", sentence, re.I) and not (
            required and all(known[t].confirmed for t in required)
        ):
            raise ValueError("Reply claims confirmation absent from committed State")
    if counts:
        if not re.search(
            r"\b(?:pair|each|total|allocat\w*|scope|распред\w*|пару|кажд\w*|всего)\b",
            draft.text,
            re.I,
        ):
            raise ValueError("Reply did not address the unresolved quantity scope")
        # A question about EACH/PAIR/TOTAL is fine; affirming an allocation is
        # not. A question elsewhere in the reply cannot qualify this sentence.
        allocation = r"each|per|every|total|кажд\w*|всего"
        if new_delivery:
            allocation += r"|pairs?|пар[аыуе]"
        for match in re.finditer(rf"\b(?:{allocation})\b", draft.text, re.I):
            if match.span() in scoped_quantifiers:
                continue  # Universal over saved facts, not allocation over stone instances.
            with _source_governance("1.3.0"):
                left, right = _sentence_bounds(draft.text, match.start(), match.end())
            questioned = (
                _reply_assertion_scope(draft.text, match.start(), match.end())[1]
                if new_delivery
                else "?" in draft.text[left : right + 1]
            )
            if not questioned:
                raise ValueError("Reply asserts an unresolved quantity scope")
    # With unresolved stone scope, a response must actually ask/retain uncertainty;
    # it cannot silently present a guessed distribution as an accepted design.
    if any(o.kind in {"stone", "count"} for o in observations) and not re.search(
        r"\?|\b(?:unresolved|unclear|уточн\w*|не определ\w*)\b", draft.text, re.I
    ):
        raise ValueError("Reply omitted consequential source uncertainty")
    if new_delivery:
        stone_ids = {
            c.concept_id for c in runtime.domain_knowledge if c.kind == "gemstone_material"
        }
        product_terms = [
            c
            for c in parsed.candidates
            if c.target in known and c.normalized_values == (known[c.target].value,)
        ]
        metal_phrases = []
        for material in product_terms:
            if material.target != "metal.material":
                continue
            start, end = material.evidence.start, material.evidence.end
            for color in product_terms:
                if (
                    color.target == "metal.color"
                    and color.evidence.end < start
                    and draft.text[color.evidence.end : start].isspace()
                ):
                    start = color.evidence.start
            metal_phrases.append(draft.text[start:end])
        # The lexical checks above already verified these concrete facts against
        # State or an explicitly qualified source mention. A later stone in the
        # same clause must not turn "product made from metal" into stone origin.
        # Mask only an adjacent, Parser-owned product composition, preserving
        # offsets and every remaining stone/property assertion for the guard.
        claim_text = list(draft.text)
        for material in parsed.candidates:
            if (
                material.target != "metal.material"
                or material.subject != "product_body"
                or not material.normalized_values
            ):
                continue
            start, end = material.evidence.start, material.evidence.end
            for color in parsed.candidates:
                if (
                    color.target == "metal.color"
                    and color.subject == "product_body"
                    and color.normalized_values
                    and color.evidence.end < start
                    and draft.text[color.evidence.end : start].isspace()
                ):
                    start = color.evidence.start
            for product in parsed.candidates:
                if (
                    product.target == "jewelry_type"
                    and product.normalized_values
                    and product.evidence.end < start
                    and re.fullmatch(
                        r"\s+(?:made\s+)?(?:from|из)\s+",
                        draft.text[product.evidence.end : start],
                        re.I,
                    )
                ):
                    claim_text[product.evidence.end : end] = " " * (end - product.evidence.end)
        check_new_reply_claims(
            "".join(claim_text),
            stone_phrases=tuple(
                c.evidence.text
                for c in parsed.candidates
                if stone_ids.intersection(c.normalized_values)
            ),
            product_phrases=tuple(
                c.evidence.text for c in product_terms if c.target == "jewelry_type"
            ),
            metal_phrases=tuple(metal_phrases),
            color_phrases=tuple(
                c.evidence.text for c in product_terms if c.target == "metal.color"
            ),
            source_has_stone=any(o.kind == "stone" for o in observations),
        )
    return draft


def _separate_reply_parentheticals(text):
    """Keep enclosing syntax intact while isolating nested question scope.

    Spaces preserve offsets and join the subject/predicate around an aside.
    Return only outermost asides; the caller checks their nested scopes in turn.
    """
    pairs = {"(": ")", "[": "]"}
    stack, spans = [], []
    for match in re.finditer(r"[()\[\]]", text):
        mark = match.group()
        if mark in pairs:
            if not stack:
                start = match.start()
            stack.append(pairs[mark])
        else:
            if not stack or stack.pop() != mark:
                raise ValueError("Reply has unbalanced parenthetical scope")
            if not stack:
                spans.append((start, match.end()))
    if stack:
        raise ValueError("Reply has unbalanced parenthetical scope")
    outer = list(text)
    for start, end in spans:
        outer[start:end] = " " * (end - start)
    return "".join(outer), [(start, text[start + 1 : end - 1]) for start, end in spans]


# Reply-only syntax; never change Parser1.3 or retained-reply verification.
# Keep decimal dots inside their assertion, and bound adjacent questions even
# when punctuation has no following whitespace.
_REPLY_SENTENCE_BOUNDARY = r"(?<=[.!?;])(?<!\d\.)\s*|(?<=\.)(?!\d)\s*|\n"


def _reply_assertion_scope(text, start, end):
    """Return the enclosing assertion's text and question status for a span.

    A parenthetical is an independent scope in both directions. Use the same
    offset-preserving projection for parsed facts, numeric evidence and quantity
    scope tokens, rather than adding allocation words to a property vocabulary.
    This is a new-delivery check only: historical replies keep their old proof.
    """
    while True:
        outer, asides = _separate_reply_parentheticals(text)
        child = next(
            ((at, inner) for at, inner in asides if at < start and end <= at + len(inner) + 1),
            None,
        )
        if child is None:
            break
        at, text = child
        start, end = start - at - 1, end - at - 1

    left, right = 0, len(outer)
    for boundary in re.finditer(_REPLY_SENTENCE_BOUNDARY, outer):
        if boundary.end() <= start:
            left = boundary.end()
        elif boundary.start() >= end:
            right = boundary.start()
            break

    # Independent clauses cannot borrow a later question or uncertainty. Keep
    # alternatives with a shared predicate ("for the pair or for each earring")
    # together; a new subject/interrogative begins its own assertion.
    clause_boundary = (
        r"(?<!\d),(?!\d)|:|\b(?:but|however|although|though|whereas|но|однако|хотя)\b|"
        r"\b(?:and|or|и|или)\b(?=\s+(?:are|is|should|how|which|they|their|"
        r"как|сколько|какие|какой|они|их)\b)"
    )
    breaks = [
        (left + m.start(), left + m.end())
        for m in re.finditer(clause_boundary, outer[left:right], re.I)
    ]
    for at, after in breaks:
        if after <= start:
            left = after
        elif at >= end:
            right = at
            break

    # "Two per earring (origin unknown?) Are they ...?" has two questions,
    # neither of which asks about the preceding allocation assertion. An
    # enclosing explicit question ("Are two ... (origin unknown?) per ...?")
    # can still continue around an aside.
    question_head = re.match(
        r"\s*(?:как|сколько|какие|какой|how|which|are|is|should)\b", outer[left:right], re.I
    )
    if not question_head:
        for at, inner in asides:
            if end <= at < right and "?" in inner:
                right = at
    scope = outer[left:right]
    return scope, bool(question_head or "?" in scope)


def check_new_reply_claims(
    text,
    *,
    stone_phrases=(),
    product_phrases=(),
    metal_phrases=(),
    color_phrases=(),
    source_has_stone=False,
):
    """Close generic-entity/pronoun gaps in the lexical jewelry fact checker.

    In ST-01 only type/body metal/color can be committed. A generic reference
    ("the stones", "they") must not smuggle in placement/origin/measurement
    assertions that a Dictionary-based parser cannot bind to a gemstone ID.
    Apply at delivery only: a stricter authoring check cannot invalidate an
    immutable historical reply. This remains a bounded check, not a general
    professional-knowledge or linguistic truth oracle.
    """
    generic = re.compile(r"\b(?:stones?|gems?|камн\w*|камень|самоцвет\w*)\b", re.I)
    pronoun = re.compile(r"\b(?:they|their|они|их|у\s+них)\b", re.I)
    property_claim = re.compile(
        r"\b(?:origin|dimensions?|size|length|width|height|depth|weight|carats?|"
        r"colou?r|shape|treatment|natural|synthetic|heated|sit|lie|placed|position\w*|"
        r"along|around|from|come|measure\w*|weigh\w*|tiny|small|large|"
        r"происхожд\w*|размер\w*|длин\w*|ширин\w*|высот\w*|глубин\w*|вес\w*|"
        r"карат\w*|цвет\w*|форм\w*|обработ\w*|натуральн\w*|синтетическ\w*|"
        r"добы\w*|размещ\w*|располож\w*|вдоль|вокруг|из|небольш\w*)\b",
        re.I,
    )
    # Split independent assertions before evaluating uncertainty. An unrelated
    # question/negative in the same response cannot qualify a positive claim.
    uncertainty = re.compile(
        r"\b(?:unresolved|unspecified|unclear|unknown|unconfirmed|"
        r"not\s+(?:yet\s+)?(?:set|specified|determined|assigned|allocated|saved|accepted)|"
        r"не\s+(?:определ\w*|указан\w*|извест\w*|задан\w*|сохран\w*|принят\w*)|"
        r"неизвест\w*|требу\w*\s+уточнен\w*)\b",
        re.I,
    )
    # Uncertainty qualifies a property phrase, not its entire clause. Restrict
    # the complement to property nouns: "unknown origin" must leave "sit along
    # the rim" visible, and "расположение неизвестно" must not mask "расположены".
    property_noun = (
        r"\b(?:origin|placements?|positions?|dimensions?|size|length|width|height|"
        r"depth|weight|carats?|colou?r|shape|treatment|quantity|count|"
        r"происхождени\w*|расположени\w*|размещени\w*|размер\w*|длин[аыуеой]+|"
        r"ширин\w*|высот\w*|глубин\w*|вес[а-яё]*|карат\w*|цвет\w*|форм\w*|"
        r"обработк\w*|количеств\w*)\b"
    )
    property_list = property_noun + (
        rf"(?:\s+(?:and|or|и|или)\s+(?:(?:their|их)\s+)?{property_noun})*"
    )
    stone_owner = (
        "(?:"
        + "|".join(
            [generic.pattern] + [r"(?<!\w)" + re.escape(p) + r"(?!\w)" for p in stone_phrases]
        )
        + ")"
    )
    uncertain_properties = re.compile(
        rf"(?:{uncertainty.pattern})\s+{property_list}|"
        rf"{property_list}(?:\s+(?:of\s+)?(?:the\s+)?{stone_owner})?"
        rf"\s+(?:(?:is|are|remains?)\s+)?(?:{uncertainty.pattern})",
        re.I,
    )

    def first_mention(phrases, clause):
        matches = (re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", clause, re.I) for p in phrases)
        return min((m for m in matches if m is not None), key=lambda m: m.start(), default=None)

    # Punctuation bounds question scope even without following whitespace.
    # Keep a dot between digits inside its sentence (e.g. a decimal in a question).
    pending = [(text, None, False)]
    for scope, antecedent, inherited_entity in pending:
        scope, parentheticals = _separate_reply_parentheticals(scope)
        # Capture separators so an aside inherits the entity of its enclosing
        # clause, never that clause's question mark or uncertainty qualifier.
        sentences = re.split(f"({_REPLY_SENTENCE_BOUNDARY})", scope)
        offset = 0
        for index in range(0, len(sentences), 2):
            sentence, sentence_offset = sentences[index], offset
            separator = sentences[index + 1] if index + 1 < len(sentences) else ""
            offset += len(sentence) + len(separator)
            # Entity scope survives coordination/ellipsis, but uncertainty does not.
            # Keep shared-predicate lists ("origin and placement are unknown") whole.
            # Concessive clauses also carry independent assertions: "although their
            # origin is unknown" cannot qualify an earlier placement assertion.
            # Colons and semicolons separate assertions even without whitespace;
            # neither can lend an adjacent clause's uncertainty to a stone claim.
            # Split a conjunction after a completed uncertainty predicate or before
            # a fresh pronoun/predicate, including omitted subjects ("and sit ...").
            clauses = []
            start = 0
            uncertain_spans = tuple(m.span() for m in uncertain_properties.finditer(sentence))
            for join in re.finditer(
                r"[,:;]|\b(?:and|or|but|however|although|though|whereas|"
                r"и|или|но|однако|хотя|несмотря\s+на\s+то\s+что|тогда\s+как)\b",
                sentence,
                re.I,
            ):
                if any(a <= join.start() < join.end() <= b for a, b in uncertain_spans):
                    continue  # A property list shares its own uncertainty modifier.
                left, right = sentence[start : join.start()], sentence[join.end() :]
                if (
                    join.group().casefold() not in {"and", "or", "и", "или"}
                    or uncertainty.search(left)
                    or pronoun.match(right.lstrip())
                    or re.search(
                        r"\b(?:is|are|sit|lie|come|placed|measure\w*|weigh\w*|"
                        r"along|around|вдоль|вокруг|размещены|расположены|добыты)\b",
                        left,
                        re.I,
                    )
                    and (property_claim.search(right) or pronoun.search(right))
                ):
                    clauses.append((left, start))
                    start = join.end()
            clauses.append((sentence[start:], start))
            entity_context = inherited_entity
            for clause, clause_start in clauses:
                named_stone = bool(generic.search(clause) or first_mention(stone_phrases, clause))
                product_reference = first_mention(product_phrases, clause)
                property_reference = property_claim.search(clause)
                if named_stone:
                    antecedent = "stone"
                elif product_reference is not None and (
                    property_reference is None
                    or product_reference.start() < property_reference.start()
                ):
                    # A product named after a property ("they are made from gold
                    # for earrings") is not the subject of that property.
                    antecedent = "product"
                entity_context = entity_context or bool(named_stone or pronoun.search(clause))
                checked_clause = clause
                if antecedent == "product" and not named_stone:
                    # A product pronoun may repeat its State-verified composition.
                    # Mask only that complement, not the clause: placement/origin
                    # assertions still fail independently, including coordination.
                    for phrase in metal_phrases:
                        checked_clause = re.sub(
                            r"\b(?:from|из)\s+" + re.escape(phrase) + r"(?!\w)",
                            lambda match: " " * len(match.group()),
                            checked_clause,
                            flags=re.I,
                        )
                    if first_mention(color_phrases, clause):
                        checked_clause = re.sub(
                            r"\b(?:colou?r|цвет\w*)\b",
                            lambda match: " " * len(match.group()),
                            checked_clause,
                            flags=re.I,
                        )
                checked_clause = uncertain_properties.sub(
                    lambda match: " " * len(match.group()), checked_clause
                )
                if "?" not in clause and (
                    generic.search(clause)
                    and not uncertainty.search(clause)
                    and not source_has_stone
                    or entity_context
                    and property_claim.search(checked_clause)
                ):
                    raise ValueError("Reply asserts an uncommitted generic stone property")
                clause_end = sentence_offset + clause_start + len(clause)
                if clause_start + len(clause) == len(sentence):
                    # Sentence separators consume whitespace, including a masked
                    # aside after punctuation. That aside still needs checking.
                    clause_end += len(separator)
                for position, inner in parentheticals:
                    if sentence_offset + clause_start <= position < clause_end:
                        # A later question after the aside cannot reach back
                        # through its question boundary to qualify an assertion.
                        prefix = checked_clause[: position - sentence_offset - clause_start]
                        if (
                            "?" in inner
                            and "?" not in prefix
                            and entity_context
                            and property_claim.search(prefix)
                        ):
                            raise ValueError("Reply asserts an uncommitted generic stone property")
                        pending.append(
                            (inner, antecedent, entity_context or antecedent is not None)
                        )


class NaturalTurnRead(StrictEvidenceModel):
    schema_version: Literal["2.0.0"] = "2.0.0"
    commit_status: Literal["committed"] = "committed"
    delivery_status: Literal["pending", "delivered"]
    evidence: dict
    input_hash: str
    delivered_reply: dict | None
    current_revision: dict
    current_brief: str
    is_current_revision: bool


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _context(
    session,
    message_id,
    request,
    revision,
    parsed,
    binding,
    observations,
    *,
    turn_binding=None,
    options=(),
    meaning=None,
    decisions=(),
):
    return ConversationContext(
        message_id=message_id,
        original_text=request.original_text,
        locale=session.locale,
        role_id=session.role_id,
        committed_revision_json=revision.model_dump_json(),
        source_parse_json=_json(parsed.model_dump(mode="json") if parsed else None),
        knowledge_binding_json=binding.model_dump_json(),
        turn_binding_json=_json(turn_binding or {}),
        semantic_evidence_json=_json(
            {
                "observations": [o.model_dump(mode="json") for o in observations],
                "typed_selections": [s.model_dump(mode="json") for s in request.selections],
                "meaning": meaning.model_dump(mode="json") if meaning is not None else None,
                "decisions": [d.model_dump(mode="json") for d in decisions],
            }
        ),
        safe_reply_options_json=_json(options),
    )


def input_options(service, sid, oid, *, model_configured=False):
    bound = service._for_session(sid, oid)
    if not bound._is_f04:
        raise ValueError("US-01 requires retained F artifacts")
    session = bound.repository.get_design_session(sid, oid)
    runtime = bound._load_release()
    return {
        "schema_version": "2.0.0",
        "model_configured": model_configured,
        "locale": session.locale,
        "options": product_options(runtime.compiled_runtime, session.locale),
    }


def _evaluate_record(service, repo, sid, oid, record):
    """Replay one retained source/Matrix proof, not a model or entire chat history."""
    from jewelai_parser.full_message import _parse_recorded_message
    from jewelai_persistence import EnrichmentIntegrityError

    p = record["input"]
    try:
        if p["contract_version"] != CONTRACT:
            raise ValueError("Unsupported US-01 contract")
        request = NaturalTurnRequest.model_validate(p["request"])
        session = repo.get_design_session(sid, oid)
        parent = repo.get_revision(sid, request.expected_revision_id, oid)
        result = repo.get_revision(sid, UUID(p["result_revision_id"]), oid)
        message = repo.get_message(sid, UUID(p["message_id"]), oid)
        if (
            message.content != request.original_text
            or message.actor != "user"
            or p["message_sha256"] != _hash_text(message.content)
        ):
            raise ValueError("Raw source mismatch")
        if (
            p["role_id"] != session.role_id
            or p["locale"] != session.locale
            or p["parent_hash"] != evidence_hash(parent)
            or p["result_hash"] != evidence_hash(result)
        ):
            raise ValueError("Revision or session provenance mismatch")
        verified = service._load_release()
        binding = bind_verified_release(
            service.artifact_store,
            verified.package_id,
            str(verified.artifact_version),
            active_release=service.active_release,
            validation_report=service.validation_report,
        )
        if binding.model_dump(mode="json") != p["knowledge_binding"]:
            raise ValueError("Pinned Knowledge release mismatch")
        parsed = (
            _parse_recorded_message(
                message.content,
                parse_version="1.3.0",
                locale=session.locale,
                dictionary=service.artifacts.dictionary,
                knowledge_runtime=verified.compiled_runtime,
            )
            if message.content.strip()
            else None
        )
        if p["parsed"] != (parsed.model_dump(mode="json") if parsed else None):
            raise ValueError("Recorded Parser evidence mismatch")
        observed = source_evidence(request, parsed, verified.compiled_runtime, session.locale)
        if [o.model_dump(mode="json") for o in observed] != p["observations"]:
            raise ValueError("Source meaning evidence mismatch")
        meaning = SemanticProposal.model_validate(p["meaning"])
        source = MessageSource(
            message_id=str(message.message_id),
            recorded_at=message.created_at.replace(tzinfo=UTC)
            if message.created_at.tzinfo is None
            else message.created_at,
        )
        # Historical receipts keep the exact conservative pilot decisions.
        # Each proof path must reproduce the WHOLE retained arbitration,
        # Matrix and State, never just a hash or an ACCEPT subset. No new
        # payload fields, schema versions or historical rewrites are needed.
        # Retain the pre-correction ST-01 proof as well as the original pilot.
        # These fallbacks verify historical bytes only; writers always check
        # contradictions across the complete source.
        for legacy, cross_span, source_values in (
            (False, True, True),
            (False, True, False),
            (False, False, False),
            (True, False, False),
        ):
            decisions = arbitrate(
                meaning,
                text=request.original_text,
                parsed=parsed,
                revision=parent,
                dictionary=service.artifacts.dictionary,
                runtime=verified.compiled_runtime,
                locale=session.locale,
                selections=request.selections,
                _legacy_source_proof=legacy,
                _cross_span_checks=cross_span,
                _source_value_checks=source_values,
            )
            facts = decided_facts(meaning, decisions)
            if [f.model_dump(mode="json") for f in facts] != p["eligible_facts"]:
                continue
            design, matrix = matrix_transition(service, parent, source, facts, verified)
            decisions = matrix_arbitration(decisions, matrix)
            if (
                [d.model_dump(mode="json") for d in decisions] == p["arbitration"]
                and design == result.design
                and p["matrix"] == matrix.model_dump(mode="json")
            ):
                break
        else:
            raise ValueError("SO/Matrix/State proof mismatch")
        if result.revision_id != parent.revision_id and (
            result.parent_revision_id != parent.revision_id or result.event.source != source
        ):
            raise ValueError("Source ancestry mismatch")
        if result.revision_id == parent.revision_id and design != parent.design:
            raise ValueError("Uncommitted proposed State")
        return session, request, result, parsed, binding, observed, verified
    except (ValueError, KeyError, TypeError) as exc:
        raise EnrichmentIntegrityError("US-01 source/State verification failed") from exc


def read(service, sid, oid):
    from jewelai_persistence import EnrichmentIntegrityError

    with service.repository.read_enrichment_history(sid, oid) as repo:
        record = repo.get_initial_conversation_turn(sid, oid)
        session, request, revision, parsed, binding, observed, verified = _evaluate_record(
            service, repo, sid, oid, record
        )
        original_brief = current_brief(service, revision, session.locale, verified.compiled_runtime)
        options = reply_options(original_brief, observed, session.locale)
        context = _context(
            session,
            UUID(record["input"]["message_id"]),
            request,
            revision,
            parsed,
            binding,
            observed,
            turn_binding={
                "input_hash": record["input_hash"],
                "revision_id": str(revision.revision_id),
                "revision_hash": evidence_hash(revision),
            },
            options=options,
            meaning=SemanticProposal.model_validate(record["input"]["meaning"]),
            decisions=tuple(
                ArbitrationDecision.model_validate(d) for d in record["input"]["arbitration"]
            ),
        )
        reply = record["reply"]
        if reply is not None:
            if (
                set(reply)
                != {
                    "contract_version",
                    "origin",
                    "text",
                    "provider",
                    "model",
                    "prompt_version",
                    "context_hash",
                    "input_hash",
                    "revision_id",
                    "failure_code",
                }
                or reply["contract_version"] != REPLY_VERSION
                or reply["input_hash"] != record["input_hash"]
                or reply["revision_id"] != str(revision.revision_id)
                or reply["context_hash"] != evidence_hash(context.__dict__)
            ):
                raise EnrichmentIntegrityError("US-01 delivered reply provenance/claims mismatch")
            if reply["origin"] == "model":
                from .conversation_model import UntrustedConversationDraft

                try:
                    checked_reply(
                        UntrustedConversationDraft(
                            text=reply["text"],
                            provider=reply["provider"],
                            model=reply["model"],
                            prompt_version=reply["prompt_version"],
                        ),
                        options,
                        service=service,
                        revision=revision,
                        runtime=verified.compiled_runtime,
                        locale=session.locale,
                        observations=observed,
                        expected_model=record["input"]["model_runtime"]["model"],
                        expected_provider=record["input"]["model_runtime"]["provider"],
                    )
                except ValueError as exc:
                    raise EnrichmentIntegrityError("US-01 model provenance mismatch") from exc
            elif (
                reply["origin"] != "fallback"
                or reply["provider"] is not None
                or reply["model"] is not None
                or reply["text"] not in options
            ):
                raise EnrichmentIntegrityError("US-01 fallback provenance mismatch")
        current = repo.get_current_revision(sid, oid)
        return NaturalTurnRead(
            delivery_status="delivered" if reply else "pending",
            evidence=record["input"],
            input_hash=record["input_hash"],
            delivered_reply=reply,
            current_revision=current.model_dump(mode="json"),
            current_brief=current_brief(
                service, current, session.locale, verified.compiled_runtime
            ),
            is_current_revision=current.revision_id == revision.revision_id,
        )


def execute(service, sid, oid, request, model):
    """SO: source→bounded meaning→Matrix→atomic State→verified model→write-once delivery."""
    from jewelai_persistence import NotFoundError, StaleRevisionError
    from jewelai_persistence.models import MessageRow

    from .conversation_qwen import ConversationProviderError

    service = service._for_session(sid, oid)
    if not service._is_f04:
        raise ValueError("US-01 requires retained F artifacts")
    repo = service.repository
    try:
        existing = repo.get_initial_conversation_turn(sid, oid)
    except NotFoundError:
        existing = None
    if existing:
        if existing["input"]["request"] != request.model_dump(mode="json"):
            raise StaleRevisionError("First turn already exists with another input identity")
        retained = read(service, sid, oid)
        if retained.delivery_status == "pending":
            return deliver_pending(service, sid, oid, request, model, created=False)
        return retained, False
    repo.require_native_workflow(sid, oid)
    session = repo.get_design_session(sid, oid)
    if session.current_revision_id != request.expected_revision_id:
        raise StaleRevisionError("Current Product State changed")
    parent = repo.get_current_revision(sid, oid)
    # New turns must read KB2 explicitly. Existing receipts return above and
    # never depend on today's KB2 configuration or availability (issue #204).
    knowledge = service.first_turn_knowledge
    if knowledge is None:
        from jewelai_domain.kb_contract import KnowledgeKbError

        raise KnowledgeKbError("release_not_found", "first-turn KB2 is not configured")
    knowledge.require_published()
    verified = service._load_release()
    binding = bind_verified_release(
        service.artifact_store,
        verified.package_id,
        str(verified.artifact_version),
        active_release=service.active_release,
        validation_report=service.validation_report,
    )
    message_id, now = service._uuid(), service._clock()
    # Validate typed input eligibility before paying for either interpreter.
    # This checks explicit widget values only; raw text is not pre-interpreted.
    source_evidence(request, None, verified.compiled_runtime, session.locale)
    # Primary interpretation gets original user input/State, not Parser output.
    interpretation_context = _context(
        session,
        message_id,
        request,
        parent,
        None,
        binding,
        (),
        turn_binding={
            "session_id": str(sid),
            "organization_id": str(oid),
            "turn_id": str(request.turn_id),
        },
    )
    # Only the pure independent Parser runs in a worker. Model admission,
    # controller fencing and all database work stay on the request thread.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="st01-parser") as pool:
        parsed_future = (
            pool.submit(
                parse_full_message,
                request.original_text,
                locale=session.locale,
                dictionary=service.artifacts.dictionary,
                knowledge_runtime=verified.compiled_runtime,
            )
            if request.original_text.strip()
            else None
        )
        meaning_origin, failure = "model", None
        try:
            if model is None:
                raise ConversationProviderError("not_configured")
            meaning = SemanticProposal.model_validate(model.interpret(interpretation_context))
        except (ConversationProviderError, ValueError) as exc:
            meaning_origin, failure = "unavailable", getattr(exc, "code", "invalid_semantics")
            # No Parser-as-primary fallback: failed interpretation cannot authorize values.
            meaning = SemanticProposal(based_on_revision=parent.revision_id, intent="uncertain")
        parsed = parsed_future.result() if parsed_future is not None else None
    if getattr(getattr(model, "config", None), "provider", None) == "openai":
        from .conversation_openai import refine_metal_sources

        meaning = refine_metal_sources(
            meaning,
            text=request.original_text,
            parsed=parsed,
            runtime=verified.compiled_runtime,
            locale=session.locale,
        )
    observed = source_evidence(request, parsed, verified.compiled_runtime, session.locale)
    release, qualified_sources = knowledge.validate_sources(
        meaning,
        text=request.original_text,
        parsed=parsed,
        dictionary=service.artifacts.dictionary,
        locale=session.locale,
    )
    # The retained receipt/reply context still reconstructs exact 1.x bytes.
    # KB2 advice in that context needs the versioned pin/replay contract (#204);
    # do not hide extra model inputs behind its existing context_hash.
    from .first_turn_knowledge import source_diagnostics
    from .middleware import configure_json_logger

    configure_json_logger("jewelai.knowledge").info(
        "First-turn published Knowledge read completed",
        extra={
            "jewelai_fields": {
                "event": "first_turn_knowledge_read",
                "message_id": str(message_id),
                **source_diagnostics(release, qualified_sources),
            }
        },
    )
    decisions = arbitrate(
        meaning,
        text=request.original_text,
        parsed=parsed,
        revision=parent,
        dictionary=service.artifacts.dictionary,
        runtime=verified.compiled_runtime,
        locale=session.locale,
        selections=request.selections,
    )
    facts = decided_facts(meaning, decisions)
    conflict = any(d.outcome == "CLARIFY" for d in decisions)
    config = getattr(model, "config", None)
    model_runtime = {
        "provider": getattr(config, "provider", "qwen"),
        "model": getattr(config, "model", None),
        "model_sha256": getattr(config, "model_sha256", None),
        "runtime_build": getattr(config, "runtime_build", None),
        "sampling": model.sampling_snapshot() if hasattr(model, "sampling_snapshot") else None,
    }
    source = MessageSource(message_id=str(message_id), recorded_at=now)
    design, matrix = matrix_transition(service, parent, source, facts, verified)
    decisions = matrix_arbitration(decisions, matrix)
    revision = (
        revise_design(
            parent,
            design,
            expected_revision_id=parent.revision_id,
            source=source,
            reason="US-01 Matrix-validated explicit first-turn requirements",
            created_at=now,
        )
        if design != parent.design
        else parent
    )
    payload = {
        "contract_version": CONTRACT,
        "session_id": str(sid),
        "organization_id": str(oid),
        "role_id": session.role_id,
        "locale": session.locale,
        "design_id": str(parent.design_id),
        "message_id": str(message_id),
        "message_sha256": _hash_text(request.original_text),
        "request": request.model_dump(mode="json"),
        "parsed": parsed.model_dump(mode="json") if parsed else None,
        "parent_hash": evidence_hash(parent),
        "result_revision_id": str(revision.revision_id),
        "result_hash": evidence_hash(revision),
        "knowledge_binding": binding.model_dump(mode="json"),
        "observations": [o.model_dump(mode="json") for o in observed],
        "eligible_facts": [f.model_dump(mode="json") for f in facts],
        "conflicted": conflict,
        "meaning": meaning.model_dump(mode="json"),
        "arbitration": [d.model_dump(mode="json") for d in decisions],
        "model_runtime": model_runtime,
        "meaning_origin": meaning_origin,
        "meaning_failure_code": failure,
        "matrix": matrix.model_dump(mode="json"),
    }

    def verify_input(reader):
        bound = copy(service)
        bound.repository = reader
        read(bound, sid, oid)

    created = repo.commit_initial_conversation_turn(
        sid=sid,
        oid=oid,
        expected_revision_id=parent.revision_id,
        revision=revision,
        message=MessageRow(
            message_id=message_id,
            session_id=sid,
            actor="user",
            content=request.original_text,
            created_at=now,
        ),
        payload=payload,
        verify=verify_input,
    )
    return deliver_pending(service, sid, oid, request, model, created=created is not False)


_REPLY_REWRITE_FEEDBACK = {
    "Reply globally claims unresolved source facts were saved": (
        "Name only actual saved facts; do not say all details were saved."
    ),
    "Reply asserts uncommitted or ungrounded jewelry facts": (
        "Keep saved facts in a separate sentence; introduce source-only terms as mentioned."
    ),
    "Reply contradicts committed State": "Acknowledge the saved values without negating them.",
    "Reply language does not match session locale": (
        "Regenerate the reply exclusively in the session locale, preserving "
        "only source-backed jewelry facts."
    ),
    "Reply does not acknowledge the actual committed critical facts": (
        "Explicitly acknowledge each saved jewelry type and body metal material/color."
    ),
    "Reply invents a measurement or quantity allocation": (
        "Omit measurements; ask about the mentioned count without assigning it."
    ),
    "Reply contains unchecked numeric facts": (
        "Use a number only when explicitly present in original_text; "
        "otherwise ask about stone arrangement without any count."
    ),
    "Reply did not address the unresolved quantity scope": (
        "The original user input specifies a count. Ask whether this count is "
        "for the PAIR or EACH earring; do not ask only about stone placement."
    ),
    "Reply asserts an unresolved quantity scope": (
        "Put pair/each alternatives only in a separate direct question ending in '?'."
    ),
    "Reply omitted consequential source uncertainty": (
        "Ask about unresolved stone attachment/quantity; do not choose it."
    ),
    "Reply asserts an uncommitted generic stone property": (
        "Remove stone properties/placement; only acknowledge mentions and ask about quantity."
    ),
    "Reply claims protection absent from committed State": "Do not claim any fact is locked.",
    "Reply claims confirmation absent from committed State": "Do not claim any fact is confirmed.",
}


def _validated_model_reply(model, context, options, **checks):
    draft = model.draft_reply(context)
    try:
        return checked_reply(draft, options, **checks)
    except ValueError as exc:
        # Only enumerated factual failures authorize one rewrite. Provenance,
        # upstream errors and unknown failures still fail closed immediately.
        feedback = _REPLY_REWRITE_FEEDBACK.get(str(exc))
        if (
            checks.get("expected_provider") != "openai"
            or feedback is None
            or not hasattr(model, "rewrite_reply")
        ):
            raise
    return checked_reply(model.rewrite_reply(context, feedback=feedback), options, **checks)


def deliver_pending(service, sid, oid, request, model, *, created):
    """Explicit same-turn POST may finish delivery, never interpretation/State again.

    GET never regenerates. Concurrent deliveries may each produce an untrusted
    draft; only the first write-once result is returned, never an unsaved loser.
    """
    from jewelai_domain.knowledge_runtime import KnowledgeReleaseBinding
    from jewelai_domain.models_v1_1 import validate_design_revision
    from jewelai_parser import read_full_message_parse_result
    from jewelai_persistence import StaleRevisionError

    from .conversation_qwen import ConversationProviderError

    repo = service.repository
    committed = read(service, sid, oid)
    if committed.delivery_status == "delivered":
        return committed, created
    if not committed.is_current_revision:
        raise StaleRevisionError("Cannot deliver a pending reply for superseded State")
    p = committed.evidence
    session = repo.get_design_session(sid, oid)
    revision = validate_design_revision(committed.current_revision)
    parsed = read_full_message_parse_result(p["parsed"]) if p["parsed"] is not None else None
    binding = KnowledgeReleaseBinding.model_validate(p["knowledge_binding"])
    observed = tuple(SemanticObservation.model_validate(o) for o in p["observations"])
    meaning = SemanticProposal.model_validate(p["meaning"])
    decisions = tuple(ArbitrationDecision.model_validate(d) for d in p["arbitration"])
    verified = service._load_release()
    message_id = UUID(p["message_id"])
    model_runtime = p["model_runtime"]
    brief = committed.current_brief
    options = reply_options(brief, observed, session.locale)
    context = _context(
        session,
        message_id,
        request,
        revision,
        parsed,
        binding,
        observed,
        turn_binding={
            "input_hash": committed.input_hash,
            "revision_id": str(revision.revision_id),
            "revision_hash": evidence_hash(revision),
        },
        options=options,
        meaning=meaning,
        decisions=decisions,
    )
    # A pending old turn cannot be silently completed by a different runtime.
    # Delivered historical receipts are read above without any current-model dependency.
    if model is not None:
        config = getattr(model, "config", None)
        actual = {
            "provider": getattr(config, "provider", "qwen"),
            "model": getattr(config, "model", None),
            "model_sha256": getattr(config, "model_sha256", None),
            "runtime_build": getattr(config, "runtime_build", None),
            "sampling": model.sampling_snapshot() if hasattr(model, "sampling_snapshot") else None,
        }
        if actual != model_runtime:
            raise StaleRevisionError("Pending reply requires its originally committed runtime")
    origin, failure, provider, model_id, text = "model", None, model_runtime["provider"], None, None
    try:
        if p["meaning_origin"] != "model":
            # No successful semantic interpretation means the first turn is
            # degraded even if a later wording call could produce fluent text.
            raise ConversationProviderError(p["meaning_failure_code"] or "invalid_semantics")
        if model is None:
            raise ConversationProviderError("not_configured")
        draft = _validated_model_reply(
            model,
            context,
            options,
            service=service,
            revision=revision,
            runtime=verified.compiled_runtime,
            locale=session.locale,
            observations=observed,
            expected_model=model_runtime["model"],
            new_delivery=True,
            expected_provider=model_runtime["provider"],
        )
        model_id, text = draft.model, draft.text
    except (ConversationProviderError, ValueError) as exc:
        origin, failure, provider, text = (
            "fallback",
            getattr(exc, "code", "invalid_reply"),
            None,
            options[0],
        )
    reply = {
        "contract_version": REPLY_VERSION,
        "origin": origin,
        "text": text,
        "provider": provider,
        "model": model_id,
        "prompt_version": REPLY_VERSION,
        "context_hash": evidence_hash(context.__dict__),
        "input_hash": committed.input_hash,
        "revision_id": str(revision.revision_id),
        "failure_code": failure,
    }

    def verify_delivery(reader):
        bound = copy(service)
        bound.repository = reader
        read(bound, sid, oid)

    try:
        repo.commit_initial_conversation_reply(
            sid=sid, oid=oid, input_hash=committed.input_hash, reply=reply, verify=verify_delivery
        )
    except StaleRevisionError:
        winner = read(service, sid, oid)
        if winner.delivery_status == "delivered":
            return winner, False
        raise
    return read(service, sid, oid), created
