"""KB2 basis for the existing approved completion projection; no L/F proof adapter."""

from dataclasses import dataclass
from typing import Literal

from jewelai_domain.rules import GapState, analyze_gaps
from jewelai_prompts.completion import _project_completion


@dataclass(frozen=True)
class Target:
    concrete_target: str


@dataclass(frozen=True)
class Root:
    scope_targets: tuple[Target, ...]


@dataclass(frozen=True)
class Protection:
    roots: tuple[Root, ...]


@dataclass(frozen=True)
class Constraint:
    canonical_target: str | None
    status: Literal["active"] = "active"


@dataclass(frozen=True)
class Gap:
    target: str
    blocking: bool
    kind: Literal["information_gap", "unbound_request"]


@dataclass(frozen=True)
class CompletionBasis:
    protection_projection: Protection
    constraint_evidence: tuple[Constraint, ...]
    unresolved_details: tuple[Gap, ...]


def project(context, artifacts, registry, completed_at):
    """Only current governed gaps and existing registry can discharge a gap.

    These are policy inputs, never a synthetic native frame, enrichment result or
    historical record. Canonical State stays unchanged by the effective overlay.
    """
    if registry.review_status != "APPROVED" or context["pending"]:
        raise ValueError("pending_keep_consent")
    decision = artifacts.rules.evaluate(context["revision"], context["session"].role_id)
    if decision.decision == "block":
        raise ValueError("mandatory_decision_unresolved")
    gaps = tuple(
        Gap(g.concrete_target, g.required, "information_gap")
        for g in analyze_gaps(
            context["revision"],
            questions=artifacts.questions,
            required_targets=artifacts.rules.required_targets,
        )
        if g.state != GapState.SATISFIED
    )
    # Source requests that have no accepted canonical binding cannot be silently
    # discharged as ordinary missing dimensions by an explicit NO.
    from .kb2_continuation import input_outcomes

    unresolved = tuple(
        Gap(o["canonical_target"], True, "unbound_request")
        for o in input_outcomes(context)
        if o["reason"] != "not_explicit_selection"
    )
    basis = CompletionBasis(
        Protection(
            tuple(Root(tuple(Target(t) for t in r["scope_targets"])) for r in context["protection"])
        ),
        tuple(
            Constraint(r["target"] if r["scope_targets"] else None) for r in context["protection"]
        ),
        (*gaps, *unresolved),
    )
    return _project_completion(context["revision"], basis, registry, completed_at)
