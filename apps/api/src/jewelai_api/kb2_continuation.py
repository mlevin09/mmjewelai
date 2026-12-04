"""Existing native operations on exact, published KB2 source evidence.

This is the KB2 source variant of the existing routes, not an L/F replay engine.
GET derives a frame without admission or writes. New commands append explicitly
tagged immutable cycle evidence inside the existing session-first transaction.
"""

import hashlib
import json
import re
from contextlib import contextmanager
from copy import copy
from datetime import UTC
from typing import Literal
from uuid import UUID

from jewelai_domain.clarification_state import Sha256, StrictEvidenceModel, evidence_hash
from jewelai_domain.kb2_source import (
    SOURCE_CONTRACT,
    Kb2Answer,
    Kb2Binding,
    Kb2Command,
    Kb2CommandResponse,
    Kb2Complete,
    Kb2CompletionRead,
    Kb2Frame,
    Kb2InlineAnswer,
    Kb2InlineCommand,
    Kb2InlineComplete,
    Kb2InlineResume,
    Kb2InlineSource,
    Kb2Output,
    Kb2Resume,
    Kb2State,
)
from jewelai_domain.lock_protection import state_fields
from jewelai_domain.models import MessageSource
from jewelai_domain.revisions import revise_design
from jewelai_domain.state_policy import (
    CANONICAL_POLICY_EVALUATION_VERSION,
    RuntimeProvenance,
    RuntimeSemanticState,
    RuntimeStateProposal,
    evaluate_source_selection,
)
from jewelai_parser import parse_full_message
from jewelai_persistence import EnrichmentIntegrityError, NotFoundError, StaleRevisionError
from jewelai_persistence import kb2_source as storage
from jewelai_prompts import project_revision
from pydantic import AwareDatetime

from .clarification_round import ClarificationRounds, _eligible, _normal
from .continuation_preview import ContinuationReadError
from .kb2_runtime import RetiredKnowledgeContract
from .natural_turn import _set, brief, retained_runtime
from .semantic_kb2 import CandidateOutcome, SemanticChangeV2, SemanticProposalV2, evaluate_input


class Event(StrictEvidenceModel):
    source_contract: Literal["jewelai.kb2.native/1.0.0"]
    cycle_id: UUID
    session_id: UUID
    organization_id: UUID
    sequence: int
    kind: Literal["CORRECTION", "ANSWER", "ADMISSION", "RESUME", "COMPLETE"]
    request: dict
    principal_id: UUID
    knowledge_binding: Kb2Binding
    artifact_hashes: dict[str, Sha256]
    candidate_hash: Sha256
    matrix_version: str
    completion_registry: dict | None
    source_message_sha256: Sha256
    created_at: AwareDatetime
    parsed: dict | None
    outcomes: tuple[CandidateOutcome, ...]
    outcome: str
    result_revision_id: UUID
    result_revision_sha256: Sha256
    protection: tuple[dict, ...]
    pending: tuple[dict, ...]
    question_closed: bool
    content_hash: Sha256


class Prefix:
    _kb2_native_prefix = True

    def __init__(self, repo, revision):
        self.repo, self.revision = repo, revision

    def __getattr__(self, name):
        return getattr(self.repo, name)

    def get_current_revision(self, sid, oid):
        self.repo.get_design_session(sid, oid)
        return self.revision

    @contextmanager
    def read_enrichment_history(self, sid, oid):
        self.repo.get_design_session(sid, oid)
        yield self


def eligible(repo, sid, oid):
    try:
        record = repo.get_initial_conversation_turn(sid, oid)
    except NotFoundError:
        return False
    return record["input"].get("contract_version") == "jewelai.us01.first-turn/3.0.0"


def source(message):
    at = message.created_at
    return MessageSource(
        message_id=str(message.message_id),
        recorded_at=at.replace(tzinfo=UTC) if at.tzinfo is None else at,
    )


def _scope(wording):
    # Existing approved whole-center / center-shape binding, on current Parser evidence.
    shape = (
        r"(?:keep|preserve|do\s+not\s+change)\s+(?:the\s+)?(?:original\s+)?"
        r"center[- ]stone\s+shape(?:\s+unchanged)?|не\s+менять\s+форм\w*\s+"
        r"центральн\w+\s+кам\w*"
    )
    if re.fullmatch(shape, wording.strip(), re.I):
        return ("center_stone.shape",)
    whole = (
        r"\s*(?:(?:keep|preserve|do\s+not\s+change)\s+(?:the\s+)?(?:original\s+)?"
        r"center[- ]stone(?:\s+(?:unchanged|exactly\s+as\s+specified))?|"
        r"(?:сохранить|не\s+менять)\s+(?:существующ\w+\s+)?центральн\w+\s+кам\w*"
        r"(?:\s+без\s+изменений)?)\s*[.!]?\s*"
    )
    if re.fullmatch(whole, wording, re.I):
        from jewelai_domain.models_v1_1 import StoneV1_1

        return tuple("center_stone." + name for name in sorted(StoneV1_1.model_fields))
    return ()


def constraints(parsed, message, revision, existing=()):
    roots = list(existing)
    for c in parsed.candidates if parsed else ():
        if c.classification != "preservation" or c.certainty != "explicit":
            continue
        targets = _scope(c.evidence.text) if c.semantic_subject == "component.center_stone" else ()
        p = dict(
            source=source(message).model_dump(mode="json"),
            span=c.evidence.model_dump(mode="json"),
            target=c.semantic_subject,
            scope_targets=list(targets),
            source_revision_id=str(revision.revision_id),
        )
        p["id"] = evidence_hash(p)
        if not any(r["id"] == p["id"] for r in roots):
            roots.append(p)
    return tuple(roots)


def _meaning(parsed, before):
    changes = []
    for c in parsed.candidates:
        update = c.parser_update
        if update is None or c.certainty != "explicit":
            continue
        value = update.value
        if value.kind == "term":
            if len(c.normalized_values) != 1:
                continue
            normalized = c.normalized_values[0]
        elif value.kind == "style_terms":
            normalized = list(value.terms)
        elif hasattr(value, "value"):
            normalized = (
                value.value.model_dump(mode="json")
                if hasattr(value.value, "model_dump")
                else value.value
            )
        else:
            continue
        changes.append(
            SemanticChangeV2(
                proposal_id=c.candidate_id,
                target=update.concrete_target,
                value=normalized,
                component=c.subject.value,
                disposition="selection",
                source=c.evidence.model_dump(mode="json"),
            )
        )
    return SemanticProposalV2(
        based_on_revision=before.revision_id, intent="creation", changes=tuple(changes)
    )


def correction(before, message, runtime, locale, protection, *, bind_constraints=True):
    parsed = parse_full_message(message.content, locale=locale, dictionary=runtime.lexicon)
    candidates = evaluate_input(
        _meaning(parsed, before),
        text=message.content,
        parsed=parsed,
        revision=before,
        runtime=runtime,
        locale=locale,
    )
    design = before.design
    outcomes, pending = [], []
    # Explicit KEEP in this same source protects the existing value as well.
    # A contradictory change must wait for scoped consent, not win by statement order.
    if bind_constraints:
        protection = constraints(parsed, message, before, protection)
    protected = {t for root in protection for t in root["scope_targets"]}
    changes = []
    for c in candidates:
        if c.reason != "source_eligible":
            outcomes.append(c)
            continue
        target = c.canonical_target
        current = state_fields(design).get(tuple(target.split(".")))
        if current is not None and getattr(current, "value", None) == c.normalized_value:
            outcomes.append(c.model_copy(update=dict(outcome="KEPT", reason="already_current")))
            continue
        proposal = RuntimeStateProposal(
            target=target,
            value=c.normalized_value,
            semantic_state=RuntimeSemanticState.EXPLICIT,
            provenance=RuntimeProvenance.USER_EXPLICIT_LATEST,
            source_id=c.proposal_id,
        )
        matrix = evaluate_source_selection(
            before.model_copy(update={"design": design}),
            proposal,
            expected_revision_id=before.revision_id,
            policy_ids=(),
        )
        if matrix.outcome != "APPLIED":
            outcomes.append(
                c.model_copy(
                    update=dict(
                        outcome="NO_COMMIT",
                        reason="matrix_" + matrix.reason,
                        matrix=matrix.model_dump(mode="json"),
                    )
                )
            )
            continue
        if target in protected:
            p = dict(
                target=target,
                value=c.normalized_value,
                source_message_id=str(message.message_id),
                candidate=c.model_dump(mode="json"),
                root_ids=[r["id"] for r in protection if target in r["scope_targets"]],
            )
            p["intent_id"] = evidence_hash(p)
            pending.append(p)
            outcomes.append(
                c.model_copy(
                    update=dict(
                        outcome="NO_COMMIT",
                        reason="preserve_keep",
                        matrix=matrix.model_dump(mode="json"),
                    )
                )
            )
        else:
            changes.append((c, matrix))
    # Existing native semantics: a KEEP-overlapping batch never partially changes State.
    if not pending:
        for c, matrix in changes:
            payload = design.model_dump(mode="json")
            _set(
                payload,
                c.canonical_target,
                dict(
                    availability="value",
                    origin="explicit",
                    value=matrix.result.value,
                    confirmed=False,
                    locked=False,
                    source=source(message).model_dump(mode="json"),
                ),
            )
            design = type(design).model_validate(payload)
            outcomes.append(
                c.model_copy(
                    update=dict(
                        outcome="SAVED",
                        reason="matrix_applied",
                        matrix=matrix.model_dump(mode="json"),
                    )
                )
            )
    else:
        outcomes.extend(
            c.model_copy(update=dict(outcome="NO_COMMIT", reason="keep_batch_deferred"))
            for c, _ in changes
        )
        if len(pending) + len(changes) != 1:
            pending = []
    # Dataclass KB2 evidence may contain tuples inside an untyped qualification
    # object. Compare/replay the exact JSON form that the durable container stores.
    normalized = tuple(CandidateOutcome.model_validate(o.model_dump(mode="json")) for o in outcomes)
    return design, parsed.model_dump(mode="json"), normalized, protection, tuple(pending)


def _root(service, repo, sid, oid, events):
    session = repo.get_design_session(sid, oid)
    if session.knowledge_package_id is not None:
        raise RetiredKnowledgeContract("Historical native proofs are not a KB2 source")
    if not eligible(repo, sid, oid):
        raise RetiredKnowledgeContract("A delivered KB2 contract3 receipt is required")
    revision = (
        repo.get_revision(sid, UUID(events[0]["request"]["expected_head"]["revision_id"]), oid)
        if events
        else repo.get_current_revision(sid, oid)
    )
    prefix = Prefix(repo, revision)
    bound = copy(service)
    bound.repository = prefix
    rounds = ClarificationRounds(bound, service.kb2_candidate)
    initial, revision, records, closed = rounds._snapshot(sid, oid, repository=prefix)
    if any(r["delivery"] is None for r in records):
        raise StaleRevisionError("Clarification delivery must finish before native continuation")
    binding = Kb2Binding.model_validate(initial.evidence["knowledge_binding"])
    raw = repo.get_initial_conversation_turn(sid, oid)
    hashes = tuple(
        evidence_hash(dict(input=r["input_hash"], delivery=evidence_hash(r["delivery"])))
        for r in records
    )
    frame = Kb2Frame(
        first_turn_hash=initial.input_hash,
        round_hashes=hashes,
        revision_id=revision.revision_id,
        revision_sha256=evidence_hash(revision),
        native_cycle_id=None,
        sequence=0,
        history_root_sha256=evidence_hash(
            dict(
                contract=SOURCE_CONTRACT,
                initial=initial.input_hash,
                reply=raw["reply_hash"],
                rounds=hashes,
                revision=evidence_hash(revision),
                binding=binding,
                artifacts=dict(
                    service._for_session(sid, oid, repository=repo).artifacts.artifact_hashes
                ),
                candidate=service.kb2_candidate.content_hash,
                matrix=CANONICAL_POLICY_EVALUATION_VERSION,
            )
        ),
    )
    original = repo.get_message(sid, UUID(initial.evidence["message_id"]), oid)
    parsed = parse_full_message(
        original.content,
        locale=session.locale,
        dictionary=retained_runtime(service, binding.model_dump(mode="json")).lexicon,
    )
    roots = constraints(parsed, original, revision)
    projection = rounds._projection(initial, revision, records, closed)
    return (
        session,
        initial,
        revision,
        frame,
        binding,
        roots,
        projection["question"],
        closed,
        (initial.evidence["message_id"], *(r["input"]["message_id"] for r in records)),
    )


def _frame(previous, event, revision):
    return Kb2Frame(
        first_turn_hash=previous.first_turn_hash,
        round_hashes=previous.round_hashes,
        revision_id=revision.revision_id,
        revision_sha256=evidence_hash(revision),
        native_cycle_id=event.cycle_id,
        sequence=event.sequence,
        history_root_sha256=evidence_hash(
            dict(previous=previous.history_root_sha256, event=event.content_hash)
        ),
    )


def _decode_request(event):
    # Select the new transport explicitly. Never add default fields to a retained
    # message_id-only request or reinterpret its original payload/hash spelling.
    legacy, inline = {
        "ANSWER": (Kb2Answer, Kb2InlineAnswer),
        "COMPLETE": (Kb2Complete, Kb2InlineComplete),
        "RESUME": (Kb2Resume, Kb2InlineResume),
        "ADMISSION": (Kb2Command, Kb2InlineCommand),
        "CORRECTION": (Kb2Command, Kb2InlineCommand),
    }[event.kind]
    cls = inline if "source_mode" in event.request else legacy
    return cls.model_validate(event.request)


def _assign(before, target, value, message):
    proposal = RuntimeStateProposal(
        target=target,
        value=value,
        semantic_state=RuntimeSemanticState.EXPLICIT,
        provenance=RuntimeProvenance.USER_EXPLICIT_LATEST,
        source_id=str(message.message_id),
    )
    result = evaluate_source_selection(
        before, proposal, expected_revision_id=before.revision_id, policy_ids=()
    )
    if result.outcome != "APPLIED":
        return before.design
    payload = before.design.model_dump(mode="json")
    _set(
        payload,
        target,
        dict(
            availability="value",
            origin="explicit",
            value=result.result.value,
            confirmed=False,
            locked=False,
            source=source(message).model_dump(mode="json"),
        ),
    )
    return type(before.design).model_validate(payload)


def _question_view(question, frame):
    if question is None:
        return None
    return dict(question, id=evidence_hash(dict(question=question, frame=frame)))


def _offer(pending, frame):
    return evidence_hash(dict(intent=pending, frame=frame))


def declined_intents(history):
    intents, declined = {}, {}
    for event, _, _ in history:
        intents.update((p["intent_id"], p) for p in event.pending)
        if event.kind == "ANSWER" and event.request["offer_id"]:
            frame = Kb2Frame.model_validate(event.request["expected_head"])
            for identity, intent in intents.items():
                if _offer(intent, frame) == event.request["offer_id"]:
                    if event.request["decision"] == "REJECT":
                        declined[identity] = intent
                    else:
                        declined.pop(identity, None)
        if event.kind == "RESUME" and event.request["resume_kind"] == "KEEP_RELEASE":
            declined.pop(event.request["cause_id"], None)
    return tuple(declined.values())


def _evaluate(
    kind,
    request,
    before,
    message,
    runtime,
    locale,
    roots,
    pending,
    question,
    closed,
    *,
    candidate,
    frame,
    repo,
    sid,
    oid,
    completion_registry=None,
    artifacts=None,
    history=(),
):
    if kind == "CORRECTION":
        design, parsed, outcomes, roots, new_pending = correction(
            before, message, runtime, locale, roots
        )
        outcome = (
            "DEFERRED" if new_pending else "APPLIED" if design != before.design else "NO_CHANGE"
        )
        return design, parsed, outcomes, roots, (*pending, *new_pending), closed, outcome
    if kind == "ANSWER":
        if request.offer_id is not None:
            if (
                request.question_id is not None
                or request.selected_option_id is not None
                or request.decision not in {"ACCEPT", "REJECT"}
            ):
                raise ContinuationReadError(
                    422, "invalid_clarification_answer", "Invalid KEEP answer"
                )
            matches = [p for p in pending if _offer(p, frame) == request.offer_id]
            if len(matches) != 1:
                raise StaleRevisionError("KEEP offer changed")
            intent = matches[0]
            remaining = tuple(p for p in pending if p != intent)
            if request.decision == "REJECT":
                return before.design, None, (), roots, remaining, closed, "REJECTED"
            original = repo.get_message(sid, UUID(intent["source_message_id"]), oid)
            # Re-evaluate the original source against the current Parser/KB2/Matrix;
            # consent releases only the exact offered target, never a LOCK or another KEEP.
            released = tuple(
                dict(r, scope_targets=[t for t in r["scope_targets"] if t != intent["target"]])
                for r in roots
            )
            design, parsed, outcomes, _, again = correction(
                before, original, runtime, locale, released, bind_constraints=False
            )
            fields_before, fields_after = state_fields(before.design), state_fields(design)
            changed = {p for p in fields_after if fields_after[p] != fields_before.get(p)}
            if again or changed != {tuple(intent["target"].split("."))}:
                raise StaleRevisionError("Protected intent is no longer applicable")
            # Retain immutable source roots. The release is an exact decision in this event;
            # future different values still require a fresh offer.
            return design, parsed, outcomes, roots, remaining, closed, "APPLIED"
        if pending or request.decision in {"ACCEPT", "REJECT"}:
            raise ContinuationReadError(
                409, "clarification_conflict", "Select the current scoped offer"
            )
        view = None if closed else _question_view(question, frame)
        if view is None or request.question_id != view["id"]:
            raise StaleRevisionError("Active KB2 question changed")
        field = next(f for f in candidate.fields if f["target"] == question["target"])
        if request.decision in {"SKIP", "UNKNOWN"}:
            if request.selected_option_id is not None:
                raise ContinuationReadError(
                    422, "invalid_clarification_answer", "Skip has no option"
                )
            return before.design, None, (), roots, (), True, request.decision
        options = {o["option_id"]: o["value"] for o in candidate.options(field, locale)}
        value = options.get(request.selected_option_id)
        typed = candidate.answer(field, message.content, locale)
        unknown = _normal(message.content) in {
            _normal(t) for t in candidate.payload["unknown_terms"][locale]
        }
        if unknown and request.selected_option_id is None:
            return before.design, None, (), roots, (), True, "UNKNOWN"
        if (
            request.selected_option_id is not None
            and value is None
            or typed is None
            or value is not None
            and typed != value
            or not _eligible(before, field)
        ):
            return before.design, None, (), roots, (), closed, "CLARIFY"
        if field["target"] in {t for r in roots for t in r["scope_targets"]}:
            return before.design, None, (), roots, (), closed, "CLARIFY"
        design = _assign(before, field["target"], typed, message)
        return (
            design,
            None,
            (),
            roots,
            (),
            design != before.design,
            ("APPLIED" if design != before.design else "CLARIFY"),
        )
    if kind == "COMPLETE":
        allowed = {"YES": {"yes", "да"}, "NO": {"no", "нет"}}[request.anything_else]
        if message.content.strip().casefold() not in allowed or completion_registry is None:
            raise ContinuationReadError(
                422, "invalid_completion_intent", "An explicit YES/NO source is required"
            )
        if request.anything_else == "NO":
            from jewelai_prompts.completion import CompletionRegistry

            from .kb2_completion import project as completion_project

            registry = CompletionRegistry.model_validate(completion_registry)
            context = dict(
                revision=before,
                session=repo.get_design_session(sid, oid),
                initial=None,
                protection=roots,
                pending=pending,
                verified=history,
                candidate=candidate,
            )
            # Initial evidence is already verified by this same read transaction.
            # The caller supplies the retained initial evidence without reinterpreting it.
            context["initial"] = read_initial(repo, sid, oid)
            try:
                completion_project(context, artifacts, registry, source(message).recorded_at)
            except ValueError as exc:
                raise ContinuationReadError(
                    409, str(exc), "Completion requires resolution of governed decisions"
                ) from None
        return (
            before.design,
            None,
            (),
            roots,
            pending,
            closed,
            "FINAL" if request.anything_else == "NO" else "EDITING",
        )
    if kind == "RESUME":
        if request.resume_kind == "NATIVE":
            if not question or request.cause_id != question["id"]:
                raise StaleRevisionError("The retained native question is not resumable")
            field = next(f for f in candidate.fields if f["target"] == question["target"])
            if not _eligible(before, field):
                raise StaleRevisionError("The retained detail is already resolved or protected")
            return before.design, None, (), roots, pending, False, "RESUMED"
        matches = [p for p in declined_intents(history) if p["intent_id"] == request.cause_id]
        if len(matches) != 1:
            raise StaleRevisionError("The declined KEEP intent is not resumable")
        return before.design, None, (), roots, (*pending, matches[0]), closed, "RESUMED"
    if kind == "ADMISSION":
        return before.design, None, (), roots, pending, closed, "ADMITTED"
    raise ValueError("Unsupported exact KB2 native operation")


def read_initial(repo, sid, oid):
    from types import SimpleNamespace

    return SimpleNamespace(evidence=repo.get_initial_conversation_turn(sid, oid)["input"])


def load(service, repo, sid, oid):
    if not eligible(repo, sid, oid):
        raise RetiredKnowledgeContract("A delivered KB2 contract3 receipt is required")
    data = storage.rows(repo, sid, oid)
    session, initial, revision, frame, binding, roots, question, closed, retained_messages = _root(
        service, repo, sid, oid, data
    )
    runtime = retained_runtime(service, binding.model_dump(mode="json"))
    pending = ()
    verified = []
    for index, payload in enumerate(data, 1):
        event = Event.model_validate(payload)
        request = _decode_request(event)
        if (
            event.source_contract != SOURCE_CONTRACT
            or event.sequence != index
            or request.expected_head != frame
            or event.knowledge_binding != binding
            or event.artifact_hashes
            != dict(service._for_session(sid, oid, repository=repo).artifacts.artifact_hashes)
            or event.candidate_hash != service.kb2_candidate.content_hash
            or event.matrix_version != CANONICAL_POLICY_EVALUATION_VERSION
        ):
            raise EnrichmentIntegrityError("KB2 frame, release or sequence mismatch")
        message = repo.get_message(sid, request.message_id, oid)
        if (
            message.actor != "user"
            or event.source_message_sha256 != hashlib.sha256(message.content.encode()).hexdigest()
            or isinstance(request, Kb2InlineSource)
            and (
                message.content != request.content
                or source(message).recorded_at != event.created_at
            )
        ):
            raise EnrichmentIntegrityError("KB2 native source Message mismatch")
        design, parsed, outcomes, new_roots, new_pending, new_closed, outcome = _evaluate(
            event.kind,
            request,
            revision,
            message,
            runtime,
            session.locale,
            roots,
            pending,
            question,
            closed,
            candidate=service.kb2_candidate,
            frame=frame,
            repo=repo,
            sid=sid,
            oid=oid,
            completion_registry=event.completion_registry,
            artifacts=service._for_session(sid, oid, repository=repo).artifacts,
            history=verified,
        )
        actual = repo.get_revision(sid, event.result_revision_id, oid)
        if design == revision.design:
            expected = revision
        else:
            expected = revise_design(
                revision,
                design,
                expected_revision_id=revision.revision_id,
                source=source(message),
                reason="KB2 native " + event.kind,
                created_at=event.created_at,
            )
            expected = expected.model_copy(update={"revision_id": actual.revision_id})
        checks = dict(
            revision=actual == expected,
            revision_hash=event.result_revision_sha256 == evidence_hash(actual),
            parser=event.parsed == parsed,
            outcomes=event.outcomes == outcomes,
            protection=event.protection == new_roots,
            pending=event.pending == new_pending,
            closed=event.question_closed == new_closed,
            outcome=event.outcome == outcome,
        )
        if not all(checks.values()):
            failed = ", ".join(k for k, valid in checks.items() if not valid)
            raise EnrichmentIntegrityError("KB2 native replay mismatch: " + failed)

        roots, pending, closed, revision = new_roots, new_pending, new_closed, actual
        frame = _frame(frame, event, revision)
        verified.append((event, frame, revision))
    if repo.get_current_revision(sid, oid) != revision:
        raise EnrichmentIntegrityError("Canonical revision changed outside verified KB2 history")
    return dict(
        session=session,
        initial=initial,
        revision=revision,
        frame=frame,
        binding=binding,
        runtime=runtime,
        candidate=service.kb2_candidate,
        protection=roots,
        pending=pending,
        question=active_question(question, revision, service.kb2_candidate, closed),
        root_question=question,
        retained_messages=retained_messages,
        closed=closed,
        verified=verified,
    )


def active_question(question, revision, candidate, closed):
    if not closed and question:
        field = next(f for f in candidate.fields if f["target"] == question["target"])
        if _eligible(revision, field):
            return question
    return None


def state(service, sid, oid, repository=None):
    repo = repository or service.repository
    with repo.read_enrichment_history(sid, oid) as reader:
        context = load(service, reader, sid, oid)
        return project(service, context)


def round_questions_enabled(service, session):
    if not getattr(service, "kb2_rounds_enabled", False):
        return False
    cutoff = getattr(service, "kb2_rounds_cutoff", None)
    created = session.created_at
    created = created.replace(tzinfo=UTC) if created.tzinfo is None else created
    return cutoff is None or created >= cutoff


def resumable(context, candidate, service):
    keep = tuple(
        dict(cause_id=p["intent_id"], resume_kind="KEEP_RELEASE", target=p["target"])
        for p in declined_intents(context["verified"])
    )
    question = context["root_question"]
    if context["closed"] and question and round_questions_enabled(service, context["session"]):
        field = next(f for f in candidate.fields if f["target"] == question["target"])
        if _eligible(context["revision"], field):
            return (
                *keep,
                dict(cause_id=question["id"], resume_kind="NATIVE", target=field["target"]),
            )
    return keep


def current_question(service, context):
    if not round_questions_enabled(service, context["session"]):
        return None
    question = None if context["pending"] else _question_view(context["question"], context["frame"])
    if question is not None and question["origin"] == "model" and context["verified"]:
        root = context["verified"][0][0].request["expected_head"]["revision_id"]
        if str(context["revision"].revision_id) != root:
            # The retained wording was verified against the frozen root revision.
            # Never present it as newly model-verified after a design correction.
            field = next(
                f for f in service.kb2_candidate.fields if f["target"] == question["target"]
            )
            question = dict(
                question, text=field["question"][context["session"].locale], origin="policy"
            )
    return question


def input_outcomes(context):
    """Current unaccepted sources, with exact consent-to-original-source ownership."""
    active = {}
    for outcome in context["initial"].evidence["candidate_outcomes"]:
        active[(context["initial"].evidence["message_id"], outcome["proposal_id"])] = outcome
    history = context.get("verified", ())
    for index, (event, _, _) in enumerate(history):
        mid = event.request["message_id"]
        if event.kind == "ANSWER" and event.request["offer_id"]:
            before_pending = history[index - 1][0].pending if index else ()
            frame = Kb2Frame.model_validate(event.request["expected_head"])
            intent = next(
                p for p in before_pending if _offer(p, frame) == event.request["offer_id"]
            )
            mid = intent["source_message_id"]
            if event.request["decision"] == "REJECT":
                active.pop((mid, intent["candidate"]["proposal_id"]), None)
        for outcome in event.outcomes:
            active[(mid, outcome.proposal_id)] = outcome.model_dump(mode="json")
    fields = state_fields(context["revision"].design)
    applicable = {
        f["target"]: all(
            getattr(fields.get(tuple(k.split("."))), "value", None) == v
            for k, v in f["applies_when"].items()
        )
        for f in context["candidate"].fields
    }
    result = []
    for (mid, _), outcome in active.items():
        if outcome["outcome"] not in {"UNRESOLVED", "NO_COMMIT"}:
            continue
        target = outcome["canonical_target"]
        if outcome["reason"] == "not_explicit_selection" and (
            getattr(fields.get(tuple(target.split("."))) if target else None, "availability", None)
            == "value"
            or applicable.get(target) is False
        ):
            continue
        result.append(dict(outcome, source_message_id=mid))
    return tuple(result)


def project(service, context):
    revision = context["revision"]
    locale = context["session"].locale
    candidate = service.kb2_candidate
    details = tuple(
        dict(
            target=e.concrete_target,
            label=candidate.payload.get("labels", {})
            .get(e.concrete_target, {})
            .get(locale, e.concrete_target),
            value=e.value,
            **ClarificationRounds(service, candidate)._display(e.value, locale),
        )
        for e in project_revision(revision).specification_entries
        if e.origin == "explicit" and e.applicability == "value"
    )
    unresolved = input_outcomes(dict(context, candidate=candidate))
    question = current_question(service, context)
    return Kb2State(
        current_frame=context["frame"],
        knowledge_binding=context["binding"],
        revision=revision,
        saved_details=details,
        question=question,
        description=brief(revision, context["runtime"], locale),
        unresolved=unresolved,
        protection=context["protection"],
        pending=tuple(dict(p, offer_id=_offer(p, context["frame"])) for p in context["pending"]),
        resumable=resumable(context, candidate, service),
        capabilities=dict(
            correct=True,
            clarify=question is not None or bool(context["pending"]),
            resume=True,
            final_output=True,
            complete=getattr(service, "kb2_completion_registry", None) is not None,
        ),
    )


def execute(service, sid, oid, request, principal_id, kind="CORRECTION"):
    def operation(db, repo, session):
        context = load(service, repo, sid, oid)
        for index, (event, frame, revision) in enumerate(context["verified"]):
            if event.request["request_id"] == str(request.request_id):
                if (
                    event.request != request.model_dump(mode="json")
                    or event.kind != kind
                    or event.principal_id != principal_id
                ):
                    raise StaleRevisionError(
                        "KB2 request identity has different input or principal"
                    )
                past = dict(
                    context,
                    revision=revision,
                    frame=frame,
                    protection=event.protection,
                    pending=event.pending,
                    question=active_question(
                        context["root_question"],
                        revision,
                        service.kb2_candidate,
                        event.question_closed,
                    ),
                    closed=event.question_closed,
                    verified=context["verified"][: index + 1],
                )
                return Kb2CommandResponse(
                    command_kind=kind,
                    outcome=event.outcome,
                    committed_frame=frame,
                    current_state=project(service, past),
                    replayed=True,
                )
        if request.expected_head != context["frame"]:
            raise StaleRevisionError("KB2 source frame changed")
        if any(
            e.request["message_id"] == str(request.message_id) for e, _, _ in context["verified"]
        ):
            raise StaleRevisionError("Source Message already has a native decision")
        at = service._clock()
        message = (
            storage.inline_message(db, sid, request.message_id, request.content, at)
            if isinstance(request, Kb2InlineSource)
            else repo.get_message(sid, request.message_id, oid)
        )
        if message.actor != "user":
            raise ContinuationReadError(
                422, "invalid_source_message", "A scoped user Message is required"
            )
        if str(message.message_id) in context["retained_messages"]:
            raise StaleRevisionError("A retained Submit cannot be reinterpreted as a new command")
        before = context["revision"]
        design, parsed, outcomes, roots, pending, closed, outcome = _evaluate(
            kind,
            request,
            before,
            message,
            context["runtime"],
            session.locale,
            context["protection"],
            context["pending"],
            context["root_question"],
            context["closed"],
            candidate=service.kb2_candidate,
            frame=context["frame"],
            repo=repo,
            sid=sid,
            oid=oid,
            completion_registry=(
                service.kb2_completion_registry.model_dump(mode="json")
                if kind == "COMPLETE" and getattr(service, "kb2_completion_registry", None)
                else None
            ),
            artifacts=service._for_session(sid, oid, repository=repo).artifacts,
            history=context["verified"],
        )
        revision = (
            before
            if design == before.design
            else revise_design(
                before,
                design,
                expected_revision_id=before.revision_id,
                source=source(message),
                reason="KB2 native " + kind,
                created_at=at,
            )
        )
        cycle = service._uuid()
        p = dict(
            source_contract=SOURCE_CONTRACT,
            cycle_id=str(cycle),
            session_id=str(sid),
            organization_id=str(oid),
            sequence=context["frame"].sequence + 1,
            kind=kind,
            request=request.model_dump(mode="json"),
            principal_id=str(principal_id),
            knowledge_binding=context["binding"].model_dump(mode="json"),
            artifact_hashes=dict(
                service._for_session(sid, oid, repository=repo).artifacts.artifact_hashes
            ),
            candidate_hash=service.kb2_candidate.content_hash,
            matrix_version=CANONICAL_POLICY_EVALUATION_VERSION,
            completion_registry=(
                service.kb2_completion_registry.model_dump(mode="json")
                if kind == "COMPLETE" and getattr(service, "kb2_completion_registry", None)
                else None
            ),
            source_message_sha256=hashlib.sha256(message.content.encode()).hexdigest(),
            created_at=at.isoformat().replace("+00:00", "Z"),
            parsed=parsed,
            outcomes=[o.model_dump(mode="json") for o in outcomes],
            outcome=outcome,
            result_revision_id=str(revision.revision_id),
            result_revision_sha256=evidence_hash(revision),
            protection=roots,
            pending=pending,
            question_closed=closed,
        )
        p["content_hash"] = evidence_hash(p)
        event = Event.model_validate(p)
        storage.append(db, session, repo, p, revision)
        verified = load(service, repo, sid, oid)
        response = Kb2CommandResponse(
            command_kind=kind,
            outcome=outcome,
            committed_frame=verified["frame"],
            current_state=project(service, verified),
            replayed=False,
        )
        return Kb2CommandResponse.model_validate_json(response.model_dump_json())

    return storage.transaction(service.repository, sid, oid, principal_id, operation)


def output(service, sid, oid, if_match):
    with service.repository.read_enrichment_history(sid, oid) as repo:
        context = load(service, repo, sid, oid)
        return output_from_context(service, context, repo, sid, oid, if_match)


def output_from_context(service, context, repo, sid, oid, if_match):
    view = project(service, context)
    if if_match not in {
        context["frame"].history_root_sha256,
        '"' + context["frame"].history_root_sha256 + '"',
    }:
        raise ContinuationReadError(
            409, "stale_clarification_plan", "Current KB2 frame If-Match is required"
        )
    decision = service._for_session(sid, oid, repository=repo).artifacts.rules.evaluate(
        context["revision"], context["session"].role_id
    )
    readiness = (
        "BLOCKED"
        if decision.decision != "ready"
        or context["pending"]
        or any(not r["scope_targets"] for r in context["protection"])
        else "READY_WITH_UNRESOLVED"
        if view.unresolved
        else "READY"
    )
    effective = context["revision"]
    assumptions, omitted, policy = (), (), None
    if context["verified"] and context["verified"][-1][0].outcome == "FINAL":
        from jewelai_prompts.completion import CompletionRegistry

        from .kb2_completion import project as completion_project

        event = context["verified"][-1][0]
        registry = CompletionRegistry.model_validate(event.completion_registry)
        assumptions, effective, omitted = completion_project(
            context,
            service._for_session(sid, oid, repository=repo).artifacts,
            registry,
            event.created_at,
        )
        policy = registry.model_dump(mode="json")
        readiness = "READY_WITH_UNRESOLVED" if omitted else "READY"
    lines = ["JEWELAI INTERNAL FINAL PROMPT 7.0.0", "CURRENT VERIFIED CANONICAL DESIGN"]
    lines.extend(
        f"{d.target}: {json.dumps(d.value, ensure_ascii=False, sort_keys=True)}"
        for d in view.saved_details
    )
    if assumptions:
        lines.append("APPROVED COMPLETION OVERLAY — NOT COMMITTED TO CANONICAL STATE")
        lines.extend(
            json.dumps(a.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
            for a in assumptions
        )
    if omitted:
        lines.append("LEFT UNSPECIFIED — DO NOT INVENT")
        lines.extend(sorted(omitted))
    lines.append("ACTIVE SOURCE CONSTRAINTS")
    lines.extend(r["span"]["text"] for r in context["protection"])
    lines.append("Do not invent unspecified values, stone counts or placement.")
    p = dict(
        source_frame=context["frame"],
        knowledge_binding=context["binding"],
        canonical_revision=context["revision"],
        description=view.description,
        specification=view.saved_details,
        constraints=context["protection"],
        unresolved=view.unresolved,
        rule_decision=decision.model_dump(mode="json"),
        readiness=readiness,
        effective_revision=effective,
        completion_policy=policy,
        completion_policy_sha256=registry.sha256 if policy else None,
        assumptions=tuple(a.model_dump(mode="json") for a in assumptions),
        omitted_targets=tuple(sorted(omitted)),
        prompt_text="\n".join(lines),
    )
    return Kb2Output(**p, content_hash=evidence_hash(p))


def frozen_rounds(service, sid, oid):
    repo = service.repository
    if not eligible(repo, sid, oid) or not storage.rows(repo, sid, oid):
        return None
    with repo.read_enrichment_history(sid, oid) as reader:
        context = load(service, reader, sid, oid)
    root = context["verified"][0][0].request["expected_head"]["revision_id"]
    bound = copy(service)
    bound.repository = Prefix(repo, repo.get_revision(sid, UUID(root), oid))
    return ClarificationRounds(bound, service.kb2_candidate)


def completion_current(service, sid, oid):
    with service.repository.read_enrichment_history(sid, oid) as repo:
        context = load(service, repo, sid, oid)
        last = context["verified"][-1] if context["verified"] else None
        event = last[0] if last and last[0].kind == "COMPLETE" else None
        command = (
            Kb2CommandResponse(
                command_kind="COMPLETE",
                outcome=event.outcome,
                committed_frame=context["frame"],
                current_state=project(service, context),
                replayed=True,
            )
            if event
            else None
        )
        final = (
            output_from_context(
                service, context, repo, sid, oid, context["frame"].history_root_sha256
            )
            if event and event.outcome == "FINAL"
            else None
        )
        return Kb2CompletionRead(
            status="FINAL" if final else "EDITING",
            current_frame=context["frame"],
            command=command,
            final_output=final,
        )
