"""Internal US-01 LLM proposals and source-backed SO arbitration.

This is not a Parser format or a second Product State. LLM output is untrusted;
the existing Parser independently consumes the original text, and only SO's
evidenced decisions may be passed to the existing Matrix/State machinery.
"""

from typing import Annotated, Literal
from uuid import UUID

from jewelai_domain.clarification_state import StrictEvidenceModel
from jewelai_domain.retired_knowledge import retired_knowledge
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


def _source_conflicts(change, text, parsed):
    """Find same-object contradictions outside the model's chosen source span.

    Parser target hints alone cannot attach component metal to the body. Reuse
    its original-offset ownership boundaries/anchors, and compare adjacent
    material/color pairs as a conjunction: rejecting yellow gold does not reject
    white gold. No negative candidate becomes a positive update or a winner.
    """
    from jewelai_parser import ownership_context, source_governance

    if parsed is None:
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
                or candidate.subject != change.component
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


arbitrate = retired_knowledge
