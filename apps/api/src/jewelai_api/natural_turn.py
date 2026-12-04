"""KB2-only initial conversation: sourced typed input → Matrix → immutable State.

HTTP schema2 is unchanged. Retained evidence contract3 explicitly retires old
Knowledge1 receipts without reinterpreting, loading, or mutating them.
"""

import hashlib
import json
from copy import copy
from datetime import UTC
from typing import Annotated, Literal
from uuid import UUID

from jewelai_domain.clarification_state import StrictEvidenceModel, evidence_hash
from jewelai_domain.lock_protection import state_fields
from jewelai_domain.models import KnownValue, MessageSource
from jewelai_domain.models_v1_1 import (
    DesignRevisionV1_2,
    DesignV1_2,
    migrate_design_revision_to_v1_2,
    validate_design_revision,
)
from jewelai_domain.revisions import revise_design
from jewelai_domain.state_policy import (
    CANONICAL_POLICY_EVALUATION_VERSION,
    RuntimeProvenance,
    RuntimeSemanticState,
    RuntimeStateProposal,
    evaluate_source_selection,
)
from jewelai_parser import parse_full_message
from pydantic import Field, StringConstraints, model_validator

from .conversation_model import ConversationContext, UntrustedConversationDraft
from .first_turn_knowledge import FirstTurnKnowledge
from .kb2_reply import REPLY_VERSION, brief, check_reply, fallback
from .kb2_runtime import Kb2Runtime, RetiredKnowledgeContract
from .semantic_kb2 import CandidateOutcome, SemanticProposalV2, evaluate_input

CONTRACT = "jewelai.us01.first-turn/3.0.0"
SEMANTIC_VERSION = "jewelai.us01.meaning/2.0.0"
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


def input_options(service, sid, oid, *, model_configured=False):
    from jewelai_domain.dictionary import DictionaryCategory

    from .kb2_runtime import Kb2Runtime

    bound = service._for_session(sid, oid)
    session = bound.repository.get_design_session(sid, oid)
    runtime = Kb2Runtime.load(bound.first_turn_knowledge, bound.artifacts.dictionary)
    options = []
    for entry in runtime.lexicon.values():
        if entry.category != DictionaryCategory.JEWELRY_TYPE:
            continue
        qualification = runtime.qualify(entry.domain_id, locale=session.locale)
        if qualification["outcome"] == "reviewed_user_normalization":
            options.append(
                dict(
                    target="jewelry_type",
                    value=entry.domain_id,
                    label=getattr(entry.canonical_terms, session.locale),
                )
            )
    return dict(
        schema_version="2.0.0",
        model_configured=model_configured,
        locale=session.locale,
        options=sorted(options, key=lambda item: item["value"]),
        knowledge_binding=runtime.binding.model_dump(mode="json"),
    )


def _hash_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def retained_runtime(service, binding=None):
    knowledge = service.first_turn_knowledge
    if binding is not None:
        knowledge = FirstTurnKnowledge(
            knowledge.api, binding["release_id"], binding["manifest_checksum"]
        )
    runtime = Kb2Runtime.load(knowledge, service.artifacts.dictionary)
    if binding is not None and runtime.binding.model_dump(mode="json") != binding:
        raise ValueError("Retained KB2/Dictionary identity differs")
    return runtime


def _set(payload, target, value):
    keys = target.split(".")
    cursor = payload
    for key in keys[:-1]:
        while isinstance(cursor, dict) and cursor.get("availability") == "value":
            cursor = cursor["value"]
        if isinstance(cursor, list):
            cursor = next(
                item
                for item in cursor
                if key in (item.get("group_id"), item.get("component_id"), item.get("element_id"))
            )
        else:
            cursor = cursor[key]
    cursor[keys[-1]] = value


def transition(parent, source, candidates, runtime):
    """Existing exact type/LOCK/precedence kernel, plus additive neutral group containers."""
    payload = DesignV1_2.model_validate(parent.design.model_dump(mode="json")).model_dump(
        mode="json"
    )
    existing_ids = {g["group_id"] for g in payload["stone_groups"]}
    for candidate in candidates:
        if (
            candidate.reason == "source_eligible"
            and candidate.group_id
            and candidate.group_id not in existing_ids
        ):
            payload["stone_groups"].append(
                dict(group_id=candidate.group_id, stones={}, quantity=None)
            )
            existing_ids.add(candidate.group_id)
    design = DesignV1_2.model_validate(payload)
    view = DesignRevisionV1_2.model_validate(
        dict(
            parent.model_dump(mode="json"),
            schema_version="1.2.0",
            design=design.model_dump(mode="json"),
        )
    )
    outcomes = []
    for candidate in candidates:
        if candidate.reason != "source_eligible":
            outcomes.append(candidate)
            continue
        target = candidate.canonical_target
        current = state_fields(design).get(tuple(target.split(".")))
        if current is not None and (
            isinstance(current, KnownValue) or current.confirmed or current.locked
        ):
            outcomes.append(
                candidate.model_copy(update=dict(outcome="KEPT", reason="preserve_accepted_state"))
            )
            continue
        proposal = RuntimeStateProposal(
            target=target,
            value=candidate.normalized_value,
            semantic_state=RuntimeSemanticState.NORMALIZED,
            provenance=RuntimeProvenance.NORMALIZED_FROM_USER,
            source_id=candidate.proposal_id,
        )
        try:
            matrix = evaluate_source_selection(
                view.model_copy(update={"design": design}),
                proposal,
                expected_revision_id=parent.revision_id,
                # The release pins professional claim-policy identities, but an
                # explicit user choice invokes canonical Matrix2 precedence only.
                # Do not mislabel every published claim policy as applicable.
                policy_ids=(),
            )
        except ValueError:
            outcomes.append(candidate.model_copy(update=dict(reason="canonical_type_rejected")))
            continue
        if matrix.outcome != "APPLIED":
            outcomes.append(
                candidate.model_copy(
                    update=dict(
                        outcome="NO_COMMIT",
                        reason="matrix_" + matrix.reason,
                        matrix=matrix.model_dump(mode="json"),
                    )
                )
            )
            continue
        payload = design.model_dump(mode="json")
        _set(
            payload,
            target,
            dict(
                availability="value",
                origin="explicit",
                value=matrix.result.value,
                source=source.model_dump(mode="json"),
                confirmed=False,
                locked=False,
            ),
        )
        design = DesignV1_2.model_validate(payload)
        outcomes.append(
            candidate.model_copy(
                update=dict(
                    outcome="SAVED", reason="matrix_applied", matrix=matrix.model_dump(mode="json")
                )
            )
        )
    # Containers have no independent authority; retain only groups with a committed leaf.
    accepted_groups = {c.group_id for c in outcomes if c.outcome == "SAVED"}
    original_groups = {g.group_id for g in getattr(parent.design, "stone_groups", ())}
    design = design.model_copy(
        update={
            "stone_groups": tuple(
                g for g in design.stone_groups if g.group_id in accepted_groups | original_groups
            )
        }
    )
    return design, tuple(outcomes)


def _model_runtime(model):
    config = getattr(model, "config", None)
    return dict(
        provider=getattr(config, "provider", "qwen"),
        model=getattr(config, "model", None),
        model_sha256=getattr(config, "model_sha256", None),
        runtime_build=getattr(config, "runtime_build", None),
        sampling=model.sampling_snapshot() if hasattr(model, "sampling_snapshot") else None,
    )


def _context(
    session,
    message_id,
    request,
    revision,
    runtime,
    *,
    parsed=None,
    meaning=None,
    outcomes=(),
    input_hash=None,
):
    from jewelai_domain.models_v1_1 import StoneV1_1

    targets = [".".join(path) for path in state_fields(DesignV1_2())]
    targets += ["stone." + field for field in StoneV1_1.model_fields] + ["stone.count"]
    field_data = dict(
        targets=targets,
        values=[
            dict(
                value=e.domain_id,
                category=e.category.value,
                label=getattr(e.canonical_terms, session.locale),
            )
            for e in runtime.lexicon.values()
        ],
        typed_values=dict(
            purity={"value": "exact stated numeric karat", "unit": "karat"},
            quantity={
                "value": "positive integer",
                "scope": "explicit per_side/per_item/per_pair only",
            },
        ),
    )
    return ConversationContext(
        message_id=message_id,
        original_text=request.original_text,
        locale=session.locale,
        role_id=session.role_id,
        committed_revision_json=revision.model_dump_json(),
        source_parse_json=json.dumps(
            parsed.model_dump(mode="json") if parsed else None, sort_keys=True
        ),
        knowledge_binding_json=runtime.binding.model_dump_json(),
        turn_binding_json=json.dumps(
            dict(
                contract_version=CONTRACT,
                input_hash=input_hash,
                revision_id=str(revision.revision_id),
                revision_hash=evidence_hash(revision),
            ),
            sort_keys=True,
        ),
        semantic_evidence_json=json.dumps(
            dict(
                contract_version=CONTRACT,
                field_data=field_data,
                typed_selections=[s.model_dump(mode="json") for s in request.selections],
                meaning=meaning.model_dump(mode="json") if meaning else None,
                candidate_outcomes=[o.model_dump(mode="json") for o in outcomes],
            ),
            ensure_ascii=False,
            sort_keys=True,
        ),
        safe_reply_options_json=json.dumps(
            [fallback(revision, outcomes, session.locale)], ensure_ascii=False
        ),
    )


def _evaluate_record(service, repo, sid, oid, record):
    from jewelai_persistence import EnrichmentIntegrityError

    p = record["input"]
    if p.get("contract_version") != CONTRACT:
        raise RetiredKnowledgeContract(
            "Historical first-turn proof requires a retired Knowledge contract"
        )
    try:
        if p["matrix_version"] != CANONICAL_POLICY_EVALUATION_VERSION:
            raise ValueError("Canonical Matrix evaluation version mismatch")
        request = NaturalTurnRequest.model_validate(p["request"])
        session = repo.get_design_session(sid, oid)
        parent = repo.get_revision(sid, request.expected_revision_id, oid)
        result = repo.get_revision(sid, UUID(p["result_revision_id"]), oid)
        message = repo.get_message(sid, UUID(p["message_id"]), oid)
        source = MessageSource(
            message_id=str(message.message_id),
            recorded_at=message.created_at.replace(tzinfo=UTC)
            if message.created_at.tzinfo is None
            else message.created_at,
        )
        if (
            message.content != request.original_text
            or message.actor != "user"
            or p["message_sha256"] != _hash_text(message.content)
            or p["role_id"] != session.role_id
            or p["locale"] != session.locale
            or p["parent_hash"] != evidence_hash(parent)
            or p["result_hash"] != evidence_hash(result)
        ):
            raise ValueError("Source/session/revision provenance mismatch")
        runtime = retained_runtime(service, p["knowledge_binding"])
        parsed = (
            parse_full_message(message.content, locale=session.locale, dictionary=runtime.lexicon)
            if message.content.strip()
            else None
        )
        if p["parsed"] != (parsed.model_dump(mode="json") if parsed else None):
            raise ValueError("Recorded Parser evidence mismatch")
        meaning = SemanticProposalV2.model_validate(p["meaning"])
        candidates = evaluate_input(
            meaning,
            text=message.content,
            parsed=parsed,
            revision=parent,
            runtime=runtime,
            locale=session.locale,
            selections=request.selections,
        )
        design, outcomes = transition(parent, source, candidates, runtime)
        if [o.model_dump(mode="json") for o in outcomes] != p["candidate_outcomes"]:
            raise ValueError("Source/KB2/Matrix outcome mismatch")
        wrote = any(o.outcome == "SAVED" for o in outcomes)
        upgrade_id = p["upgrade_revision_id"]
        base = parent
        if wrote and parent.schema_version != "1.2.0":
            if upgrade_id is None:
                raise ValueError("Missing exact additive upgrade")
            base = repo.get_revision(sid, UUID(upgrade_id), oid)
            expected = migrate_design_revision_to_v1_2(
                parent,
                revision_id=base.revision_id,
                created_at=source.recorded_at,
                source=source,
                reason="Admit State1.2 for explicit first-turn values",
            )
            if base != expected:
                raise ValueError("Lossless upgrade mismatch")
        elif upgrade_id is not None:
            raise ValueError("Unexpected upgrade")
        if wrote:
            if (
                result.design != design
                or result.parent_revision_id != base.revision_id
                or result.revision != base.revision + 1
                or result.event.source != source
                or result.event.action != "edit"
                or result.created_at != source.recorded_at
            ):
                raise ValueError("Canonical committed transition mismatch")
            # Re-run canonical lock/type transition, ignoring only the fresh random revision ID.
            expected = revise_design(
                base,
                design,
                expected_revision_id=base.revision_id,
                source=source,
                created_at=source.recorded_at,
                reason=result.event.reason,
            )
            if expected.model_copy(update={"revision_id": result.revision_id}) != result:
                raise ValueError("Canonical history mismatch")
        elif result != parent:
            raise ValueError("No-write input altered State")
        return session, request, result, parsed, runtime, meaning, outcomes
    except (ValueError, KeyError, TypeError) as exc:
        raise EnrichmentIntegrityError("KB2 initial source/State verification failed") from exc


def read(service, sid, oid):
    from jewelai_persistence import EnrichmentIntegrityError

    with service.repository.read_enrichment_history(sid, oid) as repo:
        record = repo.get_initial_conversation_turn(sid, oid)
        session, request, revision, parsed, runtime, meaning, outcomes = _evaluate_record(
            service, repo, sid, oid, record
        )
        context = _context(
            session,
            UUID(record["input"]["message_id"]),
            request,
            revision,
            runtime,
            parsed=parsed,
            meaning=meaning,
            outcomes=outcomes,
            input_hash=record["input_hash"],
        )
        reply = record["reply"]
        if reply is not None:
            if (
                reply["contract_version"] != REPLY_VERSION
                or reply["prompt_version"] != REPLY_VERSION
                or reply["input_hash"] != record["input_hash"]
                or reply["revision_id"] != str(revision.revision_id)
                or reply["context_hash"] != evidence_hash(context.__dict__)
            ):
                raise EnrichmentIntegrityError("KB2 delivered reply binding mismatch")
            try:
                if reply["origin"] == "model":
                    check_reply(
                        UntrustedConversationDraft(
                            text=reply["text"],
                            provider=reply["provider"],
                            model=reply["model"],
                            prompt_version=reply["prompt_version"],
                        ),
                        revision=revision,
                        runtime=runtime,
                        locale=session.locale,
                        outcomes=outcomes,
                        original_text=request.original_text,
                        model_runtime=record["input"]["model_runtime"],
                    )
                elif (
                    reply["origin"] != "fallback"
                    or reply["provider"] is not None
                    or reply["model"] is not None
                    or reply["text"] != fallback(revision, outcomes, session.locale)
                ):
                    raise ValueError("Fallback evidence mismatch")
            except ValueError as exc:
                raise EnrichmentIntegrityError("KB2 delivered reply claims mismatch") from exc
        current = repo.get_current_revision(sid, oid)
        return NaturalTurnRead(
            delivery_status="delivered" if reply else "pending",
            evidence=record["input"],
            input_hash=record["input_hash"],
            delivered_reply=reply,
            current_revision=current.model_dump(mode="json"),
            current_brief=brief(current, runtime, session.locale),
            is_current_revision=current.revision_id == revision.revision_id,
        )


def execute(service, sid, oid, request, model):
    from jewelai_persistence import NotFoundError, StaleRevisionError
    from jewelai_persistence.models import MessageRow

    from .conversation_qwen import ConversationProviderError

    service = service._for_session(sid, oid)
    repo = service.repository
    try:
        existing = repo.get_initial_conversation_turn(sid, oid)
    except NotFoundError:
        existing = None
    if existing:
        if existing["input"].get("contract_version") != CONTRACT:
            raise RetiredKnowledgeContract("Retired initial proof")
        if existing["input"]["request"] != request.model_dump(mode="json"):
            raise StaleRevisionError("First turn already exists with another input identity")
        retained = read(service, sid, oid)
        return (
            deliver_pending(service, sid, oid, request, model, created=False)
            if retained.delivery_status == "pending"
            else (retained, False)
        )
    repo.require_native_workflow(sid, oid)
    session = repo.get_design_session(sid, oid)
    if session.current_revision_id != request.expected_revision_id:
        raise StaleRevisionError("Current Product State changed")
    parent = repo.get_current_revision(sid, oid)
    runtime = retained_runtime(service)
    allowed = {o["value"] for o in input_options(service, sid, oid)["options"]}
    if any(s.value not in allowed for s in request.selections):
        raise ValueError("Unqualified product selection")
    message_id, now = service._uuid(), service._clock()
    context = _context(session, message_id, request, parent, runtime)
    origin, failure = "model", None
    try:
        if model is None:
            raise ConversationProviderError("not_configured")
        meaning = SemanticProposalV2.model_validate(model.interpret(context))
    except (ConversationProviderError, ValueError) as exc:
        origin, failure = "unavailable", getattr(exc, "code", "invalid_semantics")
        meaning = SemanticProposalV2(based_on_revision=parent.revision_id, intent="uncertain")
    parsed = (
        parse_full_message(request.original_text, locale=session.locale, dictionary=runtime.lexicon)
        if request.original_text.strip()
        else None
    )
    candidates = evaluate_input(
        meaning,
        text=request.original_text,
        parsed=parsed,
        revision=parent,
        runtime=runtime,
        locale=session.locale,
        selections=request.selections,
    )
    source = MessageSource(message_id=str(message_id), recorded_at=now)
    design, outcomes = transition(parent, source, candidates, runtime)
    upgrade = None
    revision = parent
    if any(o.outcome == "SAVED" for o in outcomes):
        if parent.schema_version != "1.2.0":
            upgrade = migrate_design_revision_to_v1_2(
                parent,
                revision_id=service._uuid(),
                created_at=now,
                source=source,
                reason="Admit State1.2 for explicit first-turn values",
            )
        base = upgrade or parent
        revision = revise_design(
            base,
            design,
            expected_revision_id=base.revision_id,
            source=source,
            reason="KB2-bound Matrix-validated explicit first-turn requirements",
            created_at=now,
        )
    payload = dict(
        contract_version=CONTRACT,
        session_id=str(sid),
        organization_id=str(oid),
        role_id=session.role_id,
        locale=session.locale,
        design_id=str(parent.design_id),
        message_id=str(message_id),
        message_sha256=_hash_text(request.original_text),
        request=request.model_dump(mode="json"),
        parsed=parsed.model_dump(mode="json") if parsed else None,
        parent_hash=evidence_hash(parent),
        result_revision_id=str(revision.revision_id),
        result_hash=evidence_hash(revision),
        upgrade_revision_id=str(upgrade.revision_id) if upgrade else None,
        matrix_version=CANONICAL_POLICY_EVALUATION_VERSION,
        knowledge_binding=runtime.binding.model_dump(mode="json"),
        meaning=meaning.model_dump(mode="json"),
        candidate_outcomes=[o.model_dump(mode="json") for o in outcomes],
        model_runtime=_model_runtime(model),
        meaning_origin=origin,
        meaning_failure_code=failure,
    )

    def verify(reader):
        bound = copy(service)
        bound.repository = reader
        read(bound, sid, oid)

    created = repo.commit_initial_conversation_turn(
        sid=sid,
        oid=oid,
        expected_revision_id=parent.revision_id,
        revision=revision,
        preceding_revisions=(upgrade,) if upgrade else (),
        message=MessageRow(
            message_id=message_id,
            session_id=sid,
            actor="user",
            content=request.original_text,
            created_at=now,
        ),
        payload=payload,
        verify=verify,
    )
    return deliver_pending(service, sid, oid, request, model, created=created is not False)


def deliver_pending(service, sid, oid, request, model, *, created):
    from jewelai_persistence import StaleRevisionError

    from .conversation_qwen import ConversationProviderError

    committed = read(service, sid, oid)
    if committed.delivery_status == "delivered":
        return committed, created
    if not committed.is_current_revision:
        raise StaleRevisionError("Pending first reply has superseded State")
    p = committed.evidence
    session = service.repository.get_design_session(sid, oid)
    revision = validate_design_revision(committed.current_revision)
    runtime = retained_runtime(service, p["knowledge_binding"])
    meaning = SemanticProposalV2.model_validate(p["meaning"])
    outcomes = tuple(CandidateOutcome.model_validate(o) for o in p["candidate_outcomes"])
    from jewelai_parser import read_full_message_parse_result

    parsed = read_full_message_parse_result(p["parsed"]) if p["parsed"] else None
    context = _context(
        session,
        UUID(p["message_id"]),
        request,
        revision,
        runtime,
        parsed=parsed,
        meaning=meaning,
        outcomes=outcomes,
        input_hash=committed.input_hash,
    )
    if model is not None and _model_runtime(model) != p["model_runtime"]:
        raise StaleRevisionError("Pending reply requires retained runtime")
    origin, failure, provider, model_id = (
        "model",
        None,
        p["model_runtime"]["provider"],
        p["model_runtime"]["model"],
    )
    try:
        if model is None or p["meaning_origin"] != "model":
            raise ConversationProviderError("not_configured")
        draft = model.draft_reply(context)
        text = check_reply(
            draft,
            revision=revision,
            runtime=runtime,
            locale=session.locale,
            outcomes=outcomes,
            original_text=request.original_text,
            model_runtime=p["model_runtime"],
        )
    except (ConversationProviderError, ValueError) as exc:
        origin, failure, provider, model_id = (
            "fallback",
            getattr(exc, "code", "invalid_reply"),
            None,
            None,
        )
        text = fallback(revision, outcomes, session.locale)
    reply = dict(
        contract_version=REPLY_VERSION,
        origin=origin,
        text=text,
        provider=provider,
        model=model_id,
        prompt_version=REPLY_VERSION,
        context_hash=evidence_hash(context.__dict__),
        input_hash=committed.input_hash,
        revision_id=str(revision.revision_id),
        failure_code=failure,
    )

    def verify(reader):
        bound = copy(service)
        bound.repository = reader
        read(bound, sid, oid)

    try:
        service.repository.commit_initial_conversation_reply(
            sid=sid, oid=oid, input_hash=committed.input_hash, reply=reply, verify=verify
        )
    except StaleRevisionError:
        winner = read(service, sid, oid)
        if winner.delivery_status == "delivered":
            return winner, False
        raise
    return read(service, sid, oid), created
