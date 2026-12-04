"""Deterministic Knowledge Library runtime state and policy evaluation."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, StrictBool, model_validator

from .knowledge_record_contracts import PolicyTarget
from .knowledge_targets_v1_1 import target_family_from_concrete
from .lock_protection import (
    locked_ancestor,
    require_repeatable_replacement,
    state_fields,
    validate_replacement_value,
)
from .models import (
    Assumed,
    Derived,
    Explicit,
    ImmutableModel,
    NotApplicable,
    Text,
    Unknown,
)
from .models_v1_1 import validate_design_revision
from .retired_knowledge import retired_knowledge

CANONICAL_POLICY_EVALUATION_VERSION = "2.0.0"


def _expanded_target(target):
    # Reuse the frozen grammar, not a second list of legacy scalar/group leaves.
    from .knowledge_record_contracts import _ALLOWED_POLICY_TARGETS

    parts = target.split(".")
    if parts[0] in {"composition", "decorative_elements"} or parts[:2] == [
        "metal",
        "components",
    ]:
        return True
    family = target_family_from_concrete(target)
    return family is not None and family not in _ALLOWED_POLICY_TARGETS


class RuntimeSemanticState(StrEnum):
    EXPLICIT = "EXPLICIT"
    NORMALIZED = "NORMALIZED"
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"
    RECOMMENDED = "RECOMMENDED"
    ACCEPTED = "ACCEPTED"
    ASSUMED = "ASSUMED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class PreservationIntent(StrEnum):
    CHANGE = "CHANGE"
    KEEP = "KEEP"
    LOCKED = "LOCKED"


class RuntimeProvenance(StrEnum):
    USER_CONFIRMED = "USER_CONFIRMED"
    USER_EXPLICIT_LATEST = "USER_EXPLICIT_LATEST"
    USER_ACCEPTED_RECOMMENDATION = "USER_ACCEPTED_RECOMMENDATION"
    NORMALIZED_FROM_USER = "NORMALIZED_FROM_USER"
    KNOWLEDGE_INFERRED = "KNOWLEDGE_INFERRED"
    JEWELAI_RECOMMENDED = "JEWELAI_RECOMMENDED"
    VISUALIZATION_ASSUMPTION = "VISUALIZATION_ASSUMPTION"


PROVENANCE_PRECEDENCE = tuple(RuntimeProvenance)

_ALLOWED_PROPOSAL_PROVENANCE = {
    RuntimeSemanticState.EXPLICIT: frozenset(
        {
            RuntimeProvenance.USER_CONFIRMED,
            RuntimeProvenance.USER_EXPLICIT_LATEST,
        }
    ),
    RuntimeSemanticState.NORMALIZED: frozenset(
        {
            RuntimeProvenance.USER_CONFIRMED,
            RuntimeProvenance.NORMALIZED_FROM_USER,
        }
    ),
    RuntimeSemanticState.AMBIGUOUS: frozenset(
        {
            RuntimeProvenance.NORMALIZED_FROM_USER,
            RuntimeProvenance.KNOWLEDGE_INFERRED,
        }
    ),
    RuntimeSemanticState.RECOMMENDED: frozenset(
        {
            RuntimeProvenance.KNOWLEDGE_INFERRED,
            RuntimeProvenance.JEWELAI_RECOMMENDED,
        }
    ),
    RuntimeSemanticState.ACCEPTED: frozenset({RuntimeProvenance.USER_ACCEPTED_RECOMMENDATION}),
    RuntimeSemanticState.ASSUMED: frozenset(
        {
            RuntimeProvenance.USER_CONFIRMED,
            RuntimeProvenance.VISUALIZATION_ASSUMPTION,
        }
    ),
    RuntimeSemanticState.NOT_APPLICABLE: frozenset({RuntimeProvenance.USER_CONFIRMED}),
}
_KNOWLEDGE_LINEAGE_PROVENANCE = frozenset(
    {
        RuntimeProvenance.KNOWLEDGE_INFERRED,
        RuntimeProvenance.JEWELAI_RECOMMENDED,
        RuntimeProvenance.USER_ACCEPTED_RECOMMENDATION,
    }
)


def validate_proposal_authority(
    semantic_state: RuntimeSemanticState,
    provenance: RuntimeProvenance,
) -> None:
    """Reject proposal state/provenance combinations that misstate their authority."""

    allowed = _ALLOWED_PROPOSAL_PROVENANCE.get(semantic_state, frozenset())
    if provenance not in allowed:
        raise ValueError(
            f"{semantic_state.value} proposal cannot use {provenance.value} provenance"
        )


class RuntimeParameterState(ImmutableModel):
    target: PolicyTarget
    semantic_state: RuntimeSemanticState
    provenance: RuntimeProvenance | None = None
    value: object | None = None
    confirmed: StrictBool = False
    locked: StrictBool = False
    source_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_state(self):
        if self.locked and not self.confirmed:
            raise ValueError("locked runtime state must also be confirmed")
        if self.semantic_state == RuntimeSemanticState.MISSING:
            if self.value is not None or self.provenance is not None:
                raise ValueError("MISSING runtime state cannot carry value or provenance")
        elif self.provenance is None:
            raise ValueError("non-MISSING runtime state requires provenance")
        if (
            self.semantic_state
            in {
                RuntimeSemanticState.AMBIGUOUS,
                RuntimeSemanticState.NOT_APPLICABLE,
            }
            and self.value is not None
        ):
            raise ValueError(f"{self.semantic_state.value} runtime state cannot carry a value")
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("runtime source_ids must be unique")
        return self


class KnowledgeRuntimeState(ImmutableModel):
    package_id: str
    artifact_version: str
    runtime_sha256: str
    existing_group_ids: tuple[str, ...] = ()
    parameters: tuple[RuntimeParameterState, ...] = ()

    @model_validator(mode="after")
    def validate_snapshot(self):
        targets = [item.target for item in self.parameters]
        if len(set(targets)) != len(targets):
            raise ValueError("runtime parameter targets must be unique")
        if targets != sorted(targets):
            raise ValueError("runtime parameters must use stable target order")
        if len(set(self.existing_group_ids)) != len(self.existing_group_ids):
            raise ValueError("existing_group_ids must be unique")
        if self.existing_group_ids != tuple(sorted(self.existing_group_ids)):
            raise ValueError("existing_group_ids must use stable order")
        return self

    def get(self, target: str) -> RuntimeParameterState | None:
        return next((item for item in self.parameters if item.target == target), None)


class RuntimeStateProposal(ImmutableModel):
    target: PolicyTarget
    semantic_state: RuntimeSemanticState
    provenance: RuntimeProvenance
    value: object | None = None
    source_id: Text
    preservation: PreservationIntent = PreservationIntent.CHANGE

    @model_validator(mode="after")
    def validate_proposal(self):
        if self.source_id != self.source_id.strip():
            raise ValueError("runtime proposal source_id must be exact")
        if self.semantic_state == RuntimeSemanticState.MISSING:
            raise ValueError("MISSING is an observed state, not an update proposal")
        if (
            self.semantic_state
            in {
                RuntimeSemanticState.AMBIGUOUS,
                RuntimeSemanticState.NOT_APPLICABLE,
            }
            and self.value is not None
        ):
            raise ValueError(f"{self.semantic_state.value} proposal cannot carry a value")
        validate_proposal_authority(self.semantic_state, self.provenance)
        return self


class PolicyEvaluation(ImmutableModel):
    outcome: Literal["APPLIED", "KEPT", "BLOCKED"]
    reason: Literal[
        "higher_or_equal_precedence",
        "preserve_keep",
        "lower_precedence",
        "locked",
        "preserve_locked",
        "unknown_collection_group",
        "unknown_target",
    ]
    target: PolicyTarget
    current: RuntimeParameterState
    proposed: RuntimeStateProposal
    result: RuntimeParameterState
    applicable_policy_ids: tuple[str, ...]


def _runtime_value(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, tuple):
        return tuple(_runtime_value(item) for item in value)
    return value


def _from_design_state(target: str, state: object | None) -> RuntimeParameterState:
    if state is None or isinstance(state, Unknown):
        return RuntimeParameterState(
            target=target,
            semantic_state=RuntimeSemanticState.MISSING,
        )
    if isinstance(state, NotApplicable):
        return RuntimeParameterState(
            target=target,
            semantic_state=RuntimeSemanticState.NOT_APPLICABLE,
            provenance=RuntimeProvenance.USER_CONFIRMED,
            confirmed=True,
            locked=state.locked,
            source_ids=(state.source.message_id,),
        )
    if isinstance(state, Explicit):
        provenance = (
            RuntimeProvenance.USER_CONFIRMED
            if state.confirmed
            else RuntimeProvenance.USER_EXPLICIT_LATEST
        )
        return RuntimeParameterState(
            target=target,
            semantic_state=RuntimeSemanticState.EXPLICIT,
            provenance=provenance,
            value=_runtime_value(state.value),
            confirmed=state.confirmed,
            locked=state.locked,
            source_ids=(state.source.message_id,),
        )
    if isinstance(state, Derived):
        return RuntimeParameterState(
            target=target,
            semantic_state=(
                RuntimeSemanticState.ACCEPTED
                if state.confirmed
                else RuntimeSemanticState.RECOMMENDED
            ),
            provenance=(
                RuntimeProvenance.USER_ACCEPTED_RECOMMENDATION
                if state.confirmed
                else RuntimeProvenance.KNOWLEDGE_INFERRED
            ),
            value=_runtime_value(state.value),
            confirmed=state.confirmed,
            locked=state.locked,
            source_ids=tuple(
                source.record_id if hasattr(source, "record_id") else source.rule_id
                for source in state.sources
            ),
        )
    if isinstance(state, Assumed):
        return RuntimeParameterState(
            target=target,
            semantic_state=RuntimeSemanticState.ASSUMED,
            provenance=(
                RuntimeProvenance.USER_CONFIRMED
                if state.confirmed
                else RuntimeProvenance.VISUALIZATION_ASSUMPTION
            ),
            value=_runtime_value(state.value),
            confirmed=state.confirmed,
            locked=state.locked,
            source_ids=(state.source.rule_id,),
        )
    raise TypeError(f"unsupported Design state type: {type(state)!r}")


# Old compiled-package projection is a retired execution boundary, not a reader.
build_knowledge_runtime_state = retired_knowledge


KnowledgePolicyEngine = retired_knowledge


def evaluate_parameter_precedence(current, proposal, policy_ids):
    """Shared existing preservation/precedence kernel; no Knowledge package dependency."""
    precedence = {value: index for index, value in enumerate(PROVENANCE_PRECEDENCE)}
    if current.locked:
        return PolicyEvaluation(
            outcome="BLOCKED",
            reason="locked",
            target=proposal.target,
            current=current,
            proposed=proposal,
            result=current,
            applicable_policy_ids=policy_ids,
        )
    if proposal.preservation == PreservationIntent.LOCKED:
        return PolicyEvaluation(
            outcome="BLOCKED",
            reason="preserve_locked",
            target=proposal.target,
            current=current,
            proposed=proposal,
            result=current,
            applicable_policy_ids=policy_ids,
        )
    if proposal.preservation == PreservationIntent.KEEP:
        return PolicyEvaluation(
            outcome="KEPT",
            reason="preserve_keep",
            target=proposal.target,
            current=current,
            proposed=proposal,
            result=current,
            applicable_policy_ids=policy_ids,
        )

    current_rank = (
        precedence[current.provenance] if current.provenance is not None else len(precedence)
    )
    proposed_rank = precedence[proposal.provenance]
    if proposed_rank > current_rank:
        return PolicyEvaluation(
            outcome="KEPT",
            reason="lower_precedence",
            target=proposal.target,
            current=current,
            proposed=proposal,
            result=current,
            applicable_policy_ids=policy_ids,
        )

    result = RuntimeParameterState(
        target=proposal.target,
        semantic_state=proposal.semantic_state,
        provenance=proposal.provenance,
        value=proposal.value,
        confirmed=proposal.provenance == RuntimeProvenance.USER_CONFIRMED,
        locked=False,
        source_ids=(proposal.source_id,),
    )
    return PolicyEvaluation(
        outcome="APPLIED",
        reason="higher_or_equal_precedence",
        target=proposal.target,
        current=current,
        proposed=proposal,
        result=result,
        applicable_policy_ids=policy_ids,
    )


def evaluate_source_selection(revision, proposal, *, expected_revision_id, policy_ids):
    """Canonical Matrix admission for independently verified explicit human input.

    KB2 qualification and source/component/group association are the caller's proof.
    This reuses canonical type/LOCK and the exact existing precedence kernel, without
    loading or translating a Knowledge 1.x package. No professional rule is invented.
    """
    revision = validate_design_revision(revision)
    if revision.revision_id != expected_revision_id:
        raise ValueError("Canonical policy revision identity mismatch")
    proposal = RuntimeStateProposal.model_validate(proposal)
    if proposal.provenance not in {
        RuntimeProvenance.USER_EXPLICIT_LATEST,
        RuntimeProvenance.NORMALIZED_FROM_USER,
    }:
        raise ValueError("This boundary admits explicit human input only")
    fields = state_fields(revision.design)
    path = tuple(proposal.target.split("."))
    if path not in fields:
        current = RuntimeParameterState(
            target=proposal.target, semantic_state=RuntimeSemanticState.MISSING
        )
        return PolicyEvaluation(
            outcome="BLOCKED",
            reason="unknown_target",
            target=proposal.target,
            current=current,
            proposed=proposal,
            result=current,
            applicable_policy_ids=tuple(policy_ids),
        )
    current = _from_design_state(proposal.target, fields[path])
    if locked_ancestor(fields, path) is not None:
        return PolicyEvaluation(
            outcome="BLOCKED",
            reason="locked",
            target=proposal.target,
            current=current,
            proposed=proposal,
            result=current,
            applicable_policy_ids=tuple(policy_ids),
        )
    require_repeatable_replacement(proposal.value)
    value = validate_replacement_value(
        revision.design, path, proposal.value, source=revision.event.source
    )
    proposal = proposal.model_copy(update={"value": _runtime_value(value)})
    return evaluate_parameter_precedence(current, proposal, tuple(policy_ids))
