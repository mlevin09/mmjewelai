"""ST-02 versioned durable continuation of a verified schema-2 first turn.

Policy is pinned data; model proposals and wording have no write authority.
GET is a pure verified projection. POST owns source/CAS and write-once delivery.
"""

import json
import re
from copy import copy
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from jewelai_domain.clarification_state import evidence_hash
from jewelai_domain.lock_protection import locked_ancestor, state_fields
from jewelai_domain.models import Explicit, MessageSource, Unknown
from jewelai_domain.models_v1_1 import (
    DesignV1_2,
    migrate_design_revision_v1_to_v1_1,
    validate_design_revision,
)
from jewelai_domain.revisions import revise_design
from jewelai_parser import parse_full_message
from jewelai_persistence import EnrichmentIntegrityError, StaleRevisionError
from jewelai_persistence import clarification_rounds as storage
from jewelai_persistence.models import MessageRow
from jewelai_prompts.revision_projection import project_revision
from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator
from sqlalchemy.exc import SQLAlchemyError

from .clarification_policy import _contains, _normal, source_span
from .conversation_model import ConversationContext, UntrustedConversationDraft
from .natural_turn import read as read_first_turn
from .semantic_kb2 import SemanticProposalV2
from .semantic_proposal import SemanticProposal

CONTRACT = "jewelai.st02.clarification-round/1.0.0"
REUSE_VERSION = "jewelai.st02.reuse/1.0.0"


class RoundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["1.0.0"]
    request_id: UUID
    expected_revision_id: UUID | None = None
    question_id: StrictStr | None = None
    action: Literal["send", "skip", "admit", "retry_delivery"]
    text: StrictStr = Field(default="", max_length=2000)
    option_id: StrictStr | None = None

    @model_validator(mode="after")
    def command_shape(self):
        if self.action == "retry_delivery":
            if (
                self.expected_revision_id is not None
                or self.question_id
                or self.text
                or self.option_id
            ):
                raise ValueError("Delivery retry takes only the retained request identity")
        elif self.expected_revision_id is None:
            raise ValueError("Expected revision is required")
        if self.action == "admit" and (self.question_id or self.text or self.option_id):
            raise ValueError("Admission consumes only the retained first Submit")
        return self


class SavedDetail(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: str
    label: str
    value: object
    display_value: str | None = None


class RoundOption(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    label: str


class RoundQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    target: str
    text: str
    origin: Literal["policy", "model"]
    options: list[RoundOption]
    can_skip: Literal[True]


class RoundReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str
    origin: Literal["model", "fallback"]


class CatalogPin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: str
    sha256: str


class RoundResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["1.0.0"]
    revision_id: str
    locale: Literal["en", "ru"]
    saved_details: list[SavedDetail]
    question: RoundQuestion | None
    reply: RoundReply | None
    delivery_status: Literal["none", "pending", "delivered"]
    request_id: str | None
    outcome: Literal["APPLIED", "CLARIFY", "SKIPPED", "UNKNOWN", "NO_CHANGE"] | None
    state_changed: bool
    can_continue: Literal[True]
    action_blockers: list[str]
    catalog: CatalogPin
    admission_status: Literal["required", "admitted"]


def _runtime(model):
    config = getattr(model, "config", None)
    return dict(
        provider=getattr(config, "provider", None),
        model=getattr(config, "model", None),
        prompt_version="jewelai.st02.reply/1.0.0",
    )


def _parse(text, *, locale, dictionary):
    return parse_full_message(text, locale=locale, dictionary=dictionary) if text.strip() else None


def _fields(revision):
    return state_fields(DesignV1_2.model_validate(revision.design.model_dump()))


def _eligible(revision, field):
    states, path = _fields(revision), tuple(field["target"].split("."))
    leaf = states.get(path)
    return (
        path in states
        and (leaf is None or isinstance(leaf, Unknown) and not leaf.confirmed)
        and locked_ancestor(states, path) is None
        and all(
            getattr(states.get(tuple(k.split("."))), "value", None) == v
            for k, v in field["applies_when"].items()
        )
    )


def _original_explicit(candidate, initial, revision, meaning=None):
    """New binding of retained explicit source, never reinterpret/backfill ST-01."""
    raw = initial.evidence["request"]["original_text"]
    meaning = meaning or SemanticProposalV2.model_validate(initial.evidence["meaning"])
    found = []
    for field in candidate.fields:
        if not _eligible(revision, field):
            continue
        changes = [c for c in meaning.changes if c.target == field["target"]]
        if len(changes) != 1:
            continue
        c = changes[0]
        span = source_span(c, raw)
        if (
            c.operation != "set"
            or c.disposition != "selection"
            or c.component not in field["components"]
            or span is None
            or raw[span.start : span.end] != span.text
            or candidate.answer(field, span.text, initial.evidence["locale"]) != c.value
        ):
            continue
        # Source span alone cannot erase negation, uncertainty, options, questions or KEEP.
        left = max((m.end() for m in re.finditer(r"[.!?;\n]", raw[: span.start])), default=0)
        end = re.search(r"[.!?;\n]", raw[span.end :])
        right = span.end + end.start() if end else len(raw)
        clause = raw[left:right]
        # Reject questioned/alternative/suggested use even if the model clips its span.
        if raw[right : right + 1] == "?" or meaning.intent != "creation":
            continue
        if re.search(
            r"\b(?:not|no|without|maybe|could|should|recommend\w*|or|keep|unknown|"
            r"consider\w*|suggest\w*|unsure|undecided|instead|avoid|reject\w*)\b|"
            r"не\s|без\s|может|совет|или\s|сохранить|рассматрива|предлага|сомнева|отказ",
            clause,
            re.I,
        ):
            continue
        mentioned = {
            value
            for value in field["options"]
            if any(
                _contains(raw, term)
                for term in (
                    getattr(
                        candidate.dictionary[value].canonical_terms, initial.evidence["locale"]
                    ),
                    *getattr(candidate.dictionary[value].synonyms, initial.evidence["locale"]),
                )
            )
        }
        if mentioned != {c.value}:
            continue
        entry = candidate.dictionary[str(c.value)]
        terms = (
            getattr(entry.canonical_terms, initial.evidence["locale"]),
            *getattr(entry.synonyms, initial.evidence["locale"]),
        )
        if any(_contains(raw[: span.start], t) or _contains(raw[span.end :], t) for t in terms):
            continue  # Repeated/contradictory assertions need clarification, not clipped consent.
        # Parse only the scoped assertion using the existing Parser and candidate Dictionary;
        # the ST-01 receipt/Parser evidence is never reparsed or rewritten.
        parsed = _parse(clause, locale=initial.evidence["locale"], dictionary=candidate.dictionary)
        lexical = [x for x in parsed.candidates if str(c.value) in x.normalized_values]
        if (
            len(lexical) != 1
            or lexical[0].certainty != "explicit"
            or lexical[0].classification not in {"requirement", "preference"}
        ):
            continue
        found.append(
            dict(
                target=field["target"],
                value=c.value,
                source=span.model_dump(mode="json"),
                rule_id=field["rule_id"],
                scoped_parse=parsed.model_dump(mode="json"),
            )
        )
    return found


def _question(candidate, initial, revision, closed, meaning=None):
    if closed:
        return None
    explicit = _original_explicit(candidate, initial, revision, meaning)
    meaning = (
        meaning or SemanticProposalV2.model_validate(initial.evidence["meaning"])
    ).model_copy(update={"based_on_revision": revision.revision_id})
    question = candidate.select(
        revision,
        meaning,
        initial.evidence["request"]["original_text"],
        initial.evidence["locale"],
        suppressed=[v["target"] for v in explicit],
    )
    if question:
        question["id"] = evidence_hash(
            dict(
                question=question,
                revision_id=str(revision.revision_id),
                initial_hash=initial.input_hash,
            )
        )
    return question


def _source_answer(candidate, field, text, locale, meaning, revision):
    value = candidate.answer(field, text, locale)
    if (
        meaning is None
        or meaning.based_on_revision != revision.revision_id
        or len(meaning.changes) != 1
    ):
        return None
    c = meaning.changes[0]
    span = source_span(c, text)
    if (
        value is None
        or c.target != field["target"]
        or c.operation != "set"
        or c.disposition != "selection"
        or c.component not in field["components"]
        or c.value != value
        or span is None
        or candidate.answer(field, span.text, locale) != value
    ):
        return None
    return value


def _decision(candidate, initial, revision, question, request, meaning, *, reuse=False):
    locale = initial.evidence["locale"]
    normalized = _normal(request.text)
    unknown = normalized in {_normal(t) for t in candidate.payload["unknown_terms"][locale]}
    skip = request.action == "skip" or normalized in {
        _normal(t) for t in candidate.payload["skip_terms"][locale]
    }
    result = dict(outcome="NO_CHANGE", binding=None, close=False)
    if request.action == "admit":
        pending = _original_explicit(candidate, initial, revision, meaning)
        if len(pending) == 1:
            return dict(
                outcome="APPLIED",
                close=True,
                binding=dict(pending[0], source_kind="initial_message"),
            )
        return dict(result, outcome="CLARIFY" if len(pending) > 1 else "NO_CHANGE")
    if (skip or unknown) and (
        request.option_id is not None or request.action == "skip" and request.text
    ):
        return dict(result, outcome="CLARIFY")
    if skip or unknown:
        return dict(result, outcome="UNKNOWN" if unknown else "SKIPPED", close=True)
    if question:
        field = next(f for f in candidate.fields if f["target"] == question["target"])
        options = {o["option_id"]: o["value"] for o in question["options"]}
        if request.option_id is not None and request.option_id not in options:
            return dict(result, outcome="CLARIFY")
        value = options.get(request.option_id)
        if request.text.strip():
            typed = _source_answer(candidate, field, request.text, locale, meaning, revision)
            if typed is None or value is not None and typed != value:
                return dict(result, outcome="CLARIFY")
            value = typed
        if value is None or not _eligible(revision, field):
            return dict(result, outcome="CLARIFY")
        return dict(
            outcome="APPLIED",
            close=True,
            binding=dict(
                target=field["target"],
                value=value,
                rule_id=field["rule_id"],
                source_kind="current_message",
            ),
        )
    if request.option_id is not None:
        return dict(result, outcome="CLARIFY")

    if reuse and request.action == "send" and meaning is not None:
        bindings = [
            dict(
                target=field["target"],
                value=value,
                rule_id=field["rule_id"],
                source_kind="current_message",
            )
            for field in candidate.fields
            if _eligible(revision, field)
            and (value := _source_answer(candidate, field, request.text, locale, meaning, revision))
            is not None
        ]
        if len(bindings) == 1:
            return dict(outcome="APPLIED", binding=bindings[0], close=True)
        if any(c.disposition == "selection" for c in meaning.changes):
            return dict(result, outcome="CLARIFY")
    return result


def _fresh_question(candidate, initial, revision, payload):
    """A new explicit Send supplies its own context; old receipts never opt in."""
    if (
        payload.get("reuse_version") != REUSE_VERSION
        or payload["request"]["action"] != "send"
        or payload["question"] is not None
        or payload["decision"]["outcome"] != "NO_CHANGE"
        or not payload["meaning"]
    ):
        return None
    meaning = SemanticProposal.model_validate(payload["meaning"])
    if meaning.based_on_revision != revision.revision_id:
        return None
    question = candidate.select(
        revision, meaning, payload["source_text"], initial.evidence["locale"]
    )
    if question:
        question["id"] = evidence_hash(
            dict(
                question=question,
                revision_id=str(revision.revision_id),
                initial_hash=initial.input_hash,
                message_id=payload["message_id"],
                source_text=payload["source_text"],
                reuse_version=REUSE_VERSION,
            )
        )
    return question


def _delivery_question(candidate, initial, revision, payload):
    if payload["request"]["action"] == "admit" and not payload["decision"]["binding"]:
        return payload["question"]
    return _fresh_question(candidate, initial, revision, payload)


def _current_question(candidate, initial, revision, records, closed):
    # Retained rows are verified in sequence by _snapshot. No new model inference
    # occurs on reads, and an untagged old NO_CHANGE never starts a fresh context.
    for record in reversed(records):
        p = record["input"]
        if p["decision"]["close"]:
            return None
        question = _fresh_question(candidate, initial, revision, p)
        if question:
            return question
    meaning = (
        SemanticProposal.model_validate(records[0]["input"]["meaning"])
        if records and records[0]["input"]["meaning"]
        else None
    )
    return _question(candidate, initial, revision, closed, meaning)


def _revisions(before, decision, initial, message_id, created_at, initial_source):
    binding = decision["binding"]
    if binding is None:
        return ()
    source = MessageSource(message_id=str(message_id), recorded_at=created_at)
    revisions = []
    current = before
    if before.schema_version == "1.0.0":
        current = migrate_design_revision_v1_to_v1_1(
            before,
            revision_id=uuid4(),
            created_at=created_at,
            source=source,
            reason=CONTRACT + "/lossless-admission",
        )
        revisions.append(current)
    if binding["source_kind"] == "initial_message":
        source = initial_source
    payload = current.design.model_dump(mode="json")
    dest = payload
    path = binding["target"].split(".")
    for part in path[:-1]:
        dest = dest[part]
    dest[path[-1]] = Explicit[str](value=binding["value"], source=source).model_dump(mode="json")
    revisions.append(
        revise_design(
            current,
            payload,
            expected_revision_id=current.revision_id,
            source=source,
            reason=CONTRACT + "/" + binding["rule_id"],
            created_at=created_at,
        )
    )
    return tuple(revisions)


class ClarificationRounds:
    def __init__(self, service, candidate):
        self.service, self.candidate = service, candidate

    def _context(self, initial, revision, mid, text, evidence, parsed=None):
        return ConversationContext(
            message_id=mid,
            original_text=text,
            locale=initial.evidence["locale"],
            role_id=initial.evidence["role_id"],
            committed_revision_json=revision.model_dump_json(),
            source_parse_json=parsed.model_dump_json() if parsed else "{}",
            knowledge_binding_json=json.dumps(initial.evidence["knowledge_binding"]),
            turn_binding_json=json.dumps(
                dict(
                    contract=CONTRACT,
                    revision_id=str(revision.revision_id),
                    revision_hash=evidence_hash(revision),
                    catalog_hash=self.candidate.content_hash,
                )
            ),
            semantic_evidence_json=json.dumps(evidence),
            safe_reply_options_json=json.dumps(
                [
                    dict(
                        target=f["target"],
                        components=f["components"],
                        options=self.candidate.options(f, initial.evidence["locale"]),
                    )
                    for f in self.candidate.fields
                ]
            ),
        )

    def _snapshot(self, sid, oid, repository=None):
        repo = repository or self.service.repository
        with repo.read_enrichment_history(sid, oid) as reader:
            service = copy(self.service)
            service.repository = reader
            initial = read_first_turn(service, sid, oid)
            if initial.delivery_status != "delivered":
                raise StaleRevisionError("First-turn reply must be delivered")
            if not getattr(reader, "_kb2_native_prefix", False):
                from jewelai_persistence import kb2_source

                if kb2_source.rows(reader, sid, oid):
                    # This also executes in the write transaction's verify callback.
                    # A no-State-change native admission must fence an in-flight round.
                    raise StaleRevisionError(
                        "KB2 native continuation owns the current source frame"
                    )
            message = reader.get_message(sid, UUID(initial.evidence["message_id"]), oid)
            initial_source = MessageSource(
                message_id=str(message.message_id),
                recorded_at=message.created_at.replace(tzinfo=UTC)
                if message.created_at.tzinfo is None
                else message.created_at,
            )
            records = storage.history(reader, sid, oid)
            previous = UUID(initial.evidence["result_revision_id"])
            closed = False
            admitted_meaning = None
            for seq, record in enumerate(records, 1):
                p = record["input"]
                request = RoundRequest.model_validate(p["request"])
                if (
                    p["contract"] != CONTRACT
                    or p["sequence"] != seq
                    or p["initial_hash"] != initial.input_hash
                    or p["catalog"] != self.pin
                    or p.get("reuse_version") not in {None, REUSE_VERSION}
                    or request.expected_revision_id != previous
                    or request.action == "retry_delivery"
                    or (request.action == "admit") != (seq == 1)
                ):
                    raise EnrichmentIntegrityError("ST-02 lineage or catalog mismatch")
                before = reader.get_revision(sid, previous, oid)
                meaning = SemanticProposal.model_validate(p["meaning"]) if p["meaning"] else None
                if meaning is not None and meaning.based_on_revision != before.revision_id:
                    # Invalid model proposals can be retained only for a no-write ordinary Send.
                    if request.action == "admit":
                        raise EnrichmentIntegrityError("Admission interpretation is stale")
                if request.action == "admit":
                    admitted_meaning = meaning
                question = (
                    _question(self.candidate, initial, before, closed, admitted_meaning)
                    if request.action == "admit"
                    else _current_question(
                        self.candidate, initial, before, records[: seq - 1], closed
                    )
                )
                decision = _decision(
                    self.candidate,
                    initial,
                    before,
                    question,
                    request,
                    meaning,
                    reuse=p.get("reuse_version") == REUSE_VERSION,
                )
                source_text = (
                    initial.evidence["request"]["original_text"]
                    if request.action == "admit"
                    else request.text
                )
                parsed = _parse(
                    request.text,
                    locale=initial.evidence["locale"],
                    dictionary=self.candidate.dictionary,
                )
                if (
                    p["source_text"] != source_text
                    or p["question"] != question
                    or p["parsed"] != (parsed.model_dump(mode="json") if parsed else None)
                ):
                    raise EnrichmentIntegrityError("ST-02 retained source/question/Parser mismatch")
                if p["decision"] != decision or request.question_id != (
                    question["id"] if question and request.action != "admit" else None
                ):
                    raise EnrichmentIntegrityError("ST-02 decision cannot be reproduced")
                revisions = _revisions(
                    before,
                    decision,
                    initial,
                    UUID(p["message_id"]),
                    datetime.fromisoformat(p["created_at"]),
                    initial_source,
                )
                actual_ids = p["revision_ids"]
                if len(revisions) != len(actual_ids):
                    raise EnrichmentIntegrityError("ST-02 revision count mismatch")
                parent = previous
                for expected, revision_id in zip(revisions, actual_ids, strict=True):
                    actual = reader.get_revision(sid, UUID(revision_id), oid)
                    if actual != expected.model_copy(
                        update={"revision_id": actual.revision_id, "parent_revision_id": parent}
                    ):
                        raise EnrichmentIntegrityError(
                            "ST-02 changed unrelated State or provenance"
                        )
                    parent = actual.revision_id
                if p["result_revision_id"] != str(parent):
                    raise EnrichmentIntegrityError("ST-02 result mismatch")
                previous, closed = parent, closed or decision["close"]
                if record["delivery"]:
                    delivery = record["delivery"]
                    if set(delivery) != {
                        "input_hash",
                        "context_hash",
                        "model_provenance",
                        "response",
                    }:
                        raise EnrichmentIntegrityError("Invalid delivery envelope")
                    RoundResponse.model_validate(delivery["response"])
                    provenance = delivery["model_provenance"]
                    if delivery["response"]["reply"]["origin"] == "model":
                        if provenance != p["model_runtime"]:
                            raise EnrichmentIntegrityError(
                                "Model delivery differs from admitted runtime"
                            )
                        if (
                            not isinstance(provenance, dict)
                            or set(provenance) != {"provider", "model", "prompt_version"}
                            or not all(
                                isinstance(v, str) and 0 < len(v) <= 200
                                for v in provenance.values()
                            )
                        ):
                            raise EnrichmentIntegrityError("Missing model provenance")
                    elif provenance is not None:
                        raise EnrichmentIntegrityError("Fallback cannot claim model provenance")
                    after = reader.get_revision(sid, previous, oid)
                    context = self._delivery_context(initial, after, record)
                    if (
                        delivery["input_hash"] != record["input_hash"]
                        or delivery["context_hash"] != evidence_hash(context.__dict__)
                        or delivery["response"]
                        != self._projection(
                            initial, after, records[:seq], closed, delivery["response"]["reply"]
                        )
                    ):
                        raise EnrichmentIntegrityError("ST-02 delivery binding mismatch")
                    delivery_question = _delivery_question(self.candidate, initial, after, p)
                    if delivery_question and delivery["response"]["reply"]["origin"] == "model":
                        self._validate_question(
                            delivery["response"]["reply"]["text"],
                            delivery_question,
                            initial.evidence["locale"],
                            after,
                            initial.evidence["knowledge_binding"],
                        )
                    else:
                        self._validate_reply(
                            delivery["response"]["reply"],
                            decision,
                            after,
                            initial.evidence["locale"],
                            initial.evidence["knowledge_binding"],
                        )
                elif seq != len(records):
                    raise EnrichmentIntegrityError("A pending delivery cannot have successors")
            revision = validate_design_revision(initial.current_revision)
            if revision.revision_id != previous:
                raise StaleRevisionError("State changed outside ST-02 lineage")
            return initial, revision, records, closed

    @property
    def pin(self):
        return dict(version=self.candidate.version, sha256=self.candidate.content_hash)

    def _display(self, value, locale):
        try:
            entry = self.candidate.dictionary[value] if isinstance(value, str) else None
        except KeyError:
            entry = None
        return {"display_value": getattr(entry.canonical_terms, locale)} if entry else {}

    def _projection(self, initial, revision, records, closed, reply=None, question_draft=None):
        question = _current_question(self.candidate, initial, revision, records, closed)
        if question:
            if question_draft is None:
                for record in reversed(records):
                    delivery = record["delivery"]
                    retained = delivery["response"]["question"] if delivery else None
                    if (
                        retained
                        and retained["id"] == question["id"]
                        and retained["origin"] == "model"
                    ):
                        question_draft = retained["text"]
                        break
            if question_draft:
                self._validate_question(
                    question_draft,
                    question,
                    initial.evidence["locale"],
                    revision,
                    initial.evidence["knowledge_binding"],
                )
        latest = records[-1] if records else None
        if reply is None and latest and latest["delivery"]:
            reply = latest["delivery"]["response"]["reply"]
        p = latest["input"] if latest else None
        locale = initial.evidence["locale"]
        return dict(
            schema_version="1.0.0",
            revision_id=str(revision.revision_id),
            locale=locale,
            saved_details=[
                dict(
                    target=e.concrete_target,
                    label=self.candidate.payload.get("labels", {})
                    .get(e.concrete_target, {})
                    .get(locale, e.concrete_target),
                    value=e.value,
                    **self._display(e.value, locale),
                )
                for e in project_revision(revision).specification_entries
                if e.origin == "explicit" and e.applicability == "value"
            ],
            question=dict(
                id=question["id"],
                target=question["target"],
                text=question_draft or question["text"],
                origin="model" if question_draft else "policy",
                options=[dict(id=o["option_id"], label=o["label"]) for o in question["options"]],
                can_skip=True,
            )
            if question
            else None,
            reply=reply,
            delivery_status="delivered" if reply else "pending" if latest else "none",
            request_id=p["request"]["request_id"] if p else None,
            outcome=p["decision"]["outcome"] if p else None,
            state_changed=p["decision"]["binding"] is not None if p else False,
            can_continue=True,
            action_blockers=[],
            catalog=self.pin,
            admission_status="admitted"
            if any(r["input"]["request"]["action"] == "admit" for r in records)
            else "required",
        )

    def get(self, sid, oid):
        initial, revision, records, closed = self._snapshot(sid, oid)
        return self._projection(initial, revision, records, closed)

    def replay(self, sid, oid, request):
        initial, revision, records, closed = self._snapshot(sid, oid)
        for r in records:
            if r["input"]["request"]["request_id"] == str(request.request_id):
                if request.action != "retry_delivery" and r["input"][
                    "request"
                ] != request.model_dump(mode="json"):
                    raise StaleRevisionError("Request identity has different input")
                return r["delivery"]["response"] if r["delivery"] else None
        return None

    def _delivery_context(self, initial, revision, record):
        p = record["input"]
        question = _delivery_question(self.candidate, initial, revision, p)
        parsed = _parse(
            p["request"]["text"],
            locale=initial.evidence["locale"],
            dictionary=self.candidate.dictionary,
        )
        return self._context(
            initial,
            revision,
            UUID(p["message_id"]),
            p["request"]["text"],
            dict(
                outcome="QUESTION" if question else p["decision"]["outcome"],
                saved_value=(p["decision"]["binding"] or {}).get("value"),
                active_question=question or p["question"],
                input_hash=record["input_hash"],
                model_runtime=p["model_runtime"],
                observations=[],
            ),
            parsed,
        )

    def _fallback(self, decision, locale):
        return {
            "APPLIED": ("Your choice was saved.", "Ваш выбор сохранён."),
            "CLARIFY": (
                "Which value do you mean? Nothing was changed.",
                "Какое значение вы имеете в виду? Ничего не изменено.",
            ),
            "SKIPPED": ("You can continue whenever you like.", "Можно продолжить в любое время."),
            "UNKNOWN": (
                "You can leave that detail undecided.",
                "Эту деталь можно пока не выбирать.",
            ),
            "NO_CHANGE": (
                "You can keep refining your design.",
                "Вы можете продолжить уточнять дизайн.",
            ),
        }[decision["outcome"]][locale == "ru"]

    def _validate_question(self, text, question, locale, revision, knowledge_binding=None):
        field = next(f for f in self.candidate.fields if f["target"] == question["target"])
        if (
            not isinstance(text, str)
            or len(text) > 2000
            or text.count("?") != 1
            or not text.strip().endswith("?")
            or re.search(r"[.!;\n]", text.rstrip().removesuffix("?"))
            or re.search(
                r"\d|saved|selected|confirmed|recommend|best|сохран|выбран|подтвержд|рекоменд|лучше",
                text,
                re.I,
            )
            or not any(_contains(text, term) for term in field["relevance_terms"][locale])
        ):
            raise ValueError("Ungrounded question wording")
        allowed = set(field["options"]) | {
            e.value
            for e in project_revision(revision).specification_entries
            if e.applicability == "value" and isinstance(e.value, str)
        }
        self._validate_domain_mentions(text, locale, allowed, knowledge_binding)

    def _validate_domain_mentions(self, text, locale, allowed, knowledge_binding=None):
        for entry in self.candidate.dictionary.values():
            if entry.domain_id not in allowed and any(
                _contains(text, term)
                for term in (
                    getattr(entry.canonical_terms, locale),
                    *getattr(entry.synonyms, locale),
                )
            ):
                raise ValueError("Uncommitted or unrelated domain value")
        # The first-turn reader verifies the pinned published KB2 identity. Recognition
        # rejects unsupported reply claims; it is not field/write authority.
        from .natural_turn import retained_runtime

        runtime = retained_runtime(self.service, knowledge_binding)
        if runtime.lexicon.uncommitted_mentions(text, locale, allowed):
            raise ValueError("Uncommitted published-domain mention")
        parsed = parse_full_message(text, locale=locale, dictionary=runtime.lexicon)
        if any(set(c.normalized_values) - allowed for c in parsed.candidates):
            raise ValueError("Uncommitted Knowledge-recognized value")

    def _validate_reply(self, reply, decision, revision, locale, knowledge_binding=None):
        if set(reply) != {"text", "origin"} or reply["origin"] not in {"model", "fallback"}:
            raise EnrichmentIntegrityError("Invalid ST-02 reply envelope")
        text = reply["text"]
        if reply["origin"] == "fallback":
            if text != self._fallback(decision, locale):
                raise EnrichmentIntegrityError("Unknown fallback")
            return
        if (
            not isinstance(text, str)
            or (locale == "en" and re.search(r"[\u0400-\u052F]", text))
            or (locale == "ru" and not re.search(r"[\u0400-\u052F]", text))
            or not text.strip()
            or len(text) > 2000
            or text.count("?") > 1
            or re.search(
                r"\d|\b(?:confirmed|confirm|generate|generated|visualization)\b|подтвержд|генерац|визуализ",
                text,
                re.I,
            )
        ):
            raise ValueError("Unapproved reply claim/action")
        if (
            re.search(r"\b(?:saved|selected|set)\b|сохран|выбран", text, re.I)
            and decision["outcome"] != "APPLIED"
        ):
            raise ValueError("False save claim")
        outcome = decision["outcome"]
        if outcome == "APPLIED":
            label = getattr(
                self.candidate.dictionary[decision["binding"]["value"]].canonical_terms, locale
            )
            # A value mention is not a positive acknowledgement of its committed value.
            # Keep this grammar bounded; rejected prose uses the labelled trusted fallback.
            unsafe = (
                r"\b(?:not|no|never|cannot|unsure|uncertain|maybe|perhaps|possibly|probably|"
                r"might|may|could|would|should|if|unless|seems?|apparently|failed|unable|will|hope)\b|"
                r"n['’]t\b|\b(?:не|нет|ни|если|возможно|может|могли|могла|мог|якобы|"
                r"кажется|наверное|вероятно|будет|будут|сомневаюсь)\b"
            )
            sentences = [part.strip() for part in re.split(r"[.!\n]", text) if part.strip()]
            save = (
                r"\b(?:saved|recorded)\b"
                if locale == "en"
                else r"\b(?:сохран[её]н[аоы]?|записан[аоы]?)\b"
            )
            interrogative = (
                r"^(?:was|were|is|are|did|do|does|has|have|can|why|what|whether)\b|"
                r"^(?:разве|неужели|ли)\b|\bли\b"
            )
            if (
                re.search(r"[?？]", text)
                or re.search(unsafe, text, re.I)
                or any(re.search(interrogative, sentence, re.I) for sentence in sentences)
                or not any(
                    _contains(sentence, label) and re.search(save, sentence, re.I)
                    for sentence in sentences
                )
            ):
                raise ValueError("Reply lacks an unambiguous positive saved-value acknowledgement")
        elif outcome in {"SKIPPED", "UNKNOWN", "NO_CHANGE"}:
            if re.search(
                r"[?？]|(?:^|[.!\n]\s*)(?:what|which|why|how|when|where|who|would|could|"
                r"do|does|did|is|are|can|какой|какую|какие|как|что|почему|когда|где|хотите)\b|"
                r"\b(?:choose|select|specify|tell me|let me know|please answer|"
                r"выберите|укажите|уточните|скажите|ответьте|расскажите)\b",
                text,
                re.I,
            ):
                raise ValueError("Closed optional round cannot prompt for another answer")
        elif outcome == "CLARIFY" and len(re.findall(r"[?？]", text)) != 1:
            raise ValueError("Clarification requires exactly one question")
        allowed = {
            e.value
            for e in project_revision(revision).specification_entries
            if isinstance(e.value, str)
        }
        self._validate_domain_mentions(text, locale, allowed, knowledge_binding)

    def post(self, sid, oid, request, model):
        initial, before, records, closed = self._snapshot(sid, oid)
        if request.action == "retry_delivery":
            retained = next(
                (
                    r
                    for r in records
                    if r["input"]["request"]["request_id"] == str(request.request_id)
                ),
                None,
            )
            if retained is None:
                from jewelai_persistence import NotFoundError

                raise NotFoundError("Retained clarification request not found")
            request = RoundRequest.model_validate(retained["input"]["request"])
        record = next(
            (r for r in records if r["input"]["request"]["request_id"] == str(request.request_id)),
            None,
        )
        created = False
        if record:
            if record["input"]["request"] != request.model_dump(mode="json"):
                raise StaleRevisionError("Request identity has different input")
            if record["delivery"]:
                return record["delivery"]["response"], False
        else:
            if request.action != "admit" and not records:
                raise StaleRevisionError("Admit the verified first Submit before the next turn")
            if request.action == "admit" and any(
                r["input"]["request"]["action"] == "admit" for r in records
            ):
                raise StaleRevisionError("Admission already exists; read the current projection")
            if records and not records[-1]["delivery"]:
                raise StaleRevisionError("Retry pending delivery before another turn")
            if request.expected_revision_id != before.revision_id:
                raise StaleRevisionError("Stale clarification revision")
            question = _current_question(self.candidate, initial, before, records, closed)
            if request.question_id != (
                question["id"] if question and request.action != "admit" else None
            ):
                raise StaleRevisionError("Stale clarification question")
            mid, now, meaning = uuid4(), self.service._clock(), None
            if request.action == "admit":
                mid = UUID(initial.evidence["message_id"])
                # Scoped ST-02 interpretation of retained source; no receipt backfill/reparse.
                context = self._context(
                    initial,
                    before,
                    mid,
                    initial.evidence["request"]["original_text"],
                    dict(admission=True, active_question=None, observations=[]),
                )
                # Interpretation-only guidance. Do not alter _context: it also rebuilds
                # retained reply context hashes, including historical admission receipts.
                from dataclasses import replace

                context = replace(
                    context,
                    safe_reply_options_json=json.dumps(
                        [
                            dict(
                                target=f["target"],
                                components=f["components"],
                                options=self.candidate.options(f, initial.evidence["locale"]),
                                applies_when=f["applies_when"],
                                relevance_terms=f["relevance_terms"][initial.evidence["locale"]],
                                eligible_missing=_eligible(before, f),
                            )
                            for f in self.candidate.fields
                        ]
                    ),
                )
                try:
                    meaning = SemanticProposal.model_validate(model.interpret(context))
                    if meaning.based_on_revision != before.revision_id:
                        raise ValueError("Stale admission interpretation")
                except Exception:
                    meaning = SemanticProposal(
                        based_on_revision=before.revision_id, intent="uncertain"
                    )
                question = _question(self.candidate, initial, before, closed, meaning)
            if request.action == "send" and request.text.strip() and model:
                context = self._context(
                    initial,
                    before,
                    mid,
                    request.text,
                    dict(
                        active_question=question,
                        observations=[],
                        **({"reuse_version": REUSE_VERSION} if question is None else {}),
                    ),
                )
                try:
                    meaning = SemanticProposal.model_validate(model.interpret(context))
                except Exception:
                    meaning = None
            reuse = request.action == "send" and question is None
            decision = _decision(
                self.candidate, initial, before, question, request, meaning, reuse=reuse
            )
            first_message = self.service.repository.get_message(
                sid, UUID(initial.evidence["message_id"]), oid
            )
            initial_source = MessageSource(
                message_id=str(first_message.message_id),
                recorded_at=first_message.created_at.replace(tzinfo=UTC)
                if first_message.created_at.tzinfo is None
                else first_message.created_at,
            )
            revisions = _revisions(before, decision, initial, mid, now, initial_source)
            after = revisions[-1] if revisions else before
            payload = dict(
                contract=CONTRACT,
                session_id=str(sid),
                organization_id=str(oid),
                design_id=str(before.design_id),
                initial_hash=initial.input_hash,
                catalog=self.pin,
                request=request.model_dump(mode="json"),
                sequence=len(records) + 1,
                message_id=str(mid),
                source_text=initial.evidence["request"]["original_text"]
                if request.action == "admit"
                else request.text,
                created_at=now.isoformat(),
                question=question,
                meaning=meaning.model_dump(mode="json") if meaning else None,
                model_runtime=_runtime(model),
                parsed=(
                    _parse(
                        request.text,
                        locale=initial.evidence["locale"],
                        dictionary=self.candidate.dictionary,
                    ).model_dump(mode="json")
                    if request.text.strip()
                    else None
                ),
                decision=decision,
                revision_ids=[str(r.revision_id) for r in revisions],
                result_revision_id=str(after.revision_id),
                **({"reuse_version": REUSE_VERSION} if reuse else {}),
            )
            try:
                created = storage.commit(
                    self.service.repository,
                    sid=sid,
                    oid=oid,
                    message=None
                    if request.action == "admit"
                    else MessageRow(
                        message_id=mid,
                        session_id=sid,
                        actor="user",
                        content=request.text,
                        created_at=now,
                    ),
                    payload=payload,
                    revisions=revisions,
                    verify=lambda repo: self._snapshot(sid, oid, repo),
                )
            except StaleRevisionError:
                response = self.replay(sid, oid, request)
                if response is not None:
                    return response, False
                raise
            initial, before, records, closed = self._snapshot(sid, oid)
            record = next(
                r for r in records if r["input"]["request"]["request_id"] == str(request.request_id)
            )
        if _runtime(model) != record["input"]["model_runtime"]:
            raise StaleRevisionError("Pending delivery requires its admitted model runtime")
        context = self._delivery_context(initial, before, record)
        decision = record["input"]["decision"]
        provenance, question_draft = None, None
        try:
            draft = model.draft_reply(context) if model else None
            if not isinstance(draft, UntrustedConversationDraft):
                raise ValueError("No valid model draft")
            reply = dict(text=draft.text, origin="model")
            delivery_question = _delivery_question(self.candidate, initial, before, record["input"])
            if delivery_question:
                self._validate_question(
                    draft.text,
                    delivery_question,
                    initial.evidence["locale"],
                    before,
                    initial.evidence["knowledge_binding"],
                )
                question_draft = draft.text
            else:
                self._validate_reply(
                    reply,
                    decision,
                    before,
                    initial.evidence["locale"],
                    initial.evidence["knowledge_binding"],
                )
            provenance = dict(
                provider=draft.provider, model=draft.model, prompt_version=draft.prompt_version
            )
            if provenance != record["input"]["model_runtime"]:
                raise ValueError("Draft identity differs from admitted runtime")
            if not all(isinstance(v, str) and 0 < len(v) <= 200 for v in provenance.values()):
                raise ValueError("Invalid model provenance")
        except Exception:
            provenance, question_draft = None, None
            reply = dict(
                text=self._fallback(decision, initial.evidence["locale"]), origin="fallback"
            )
        response = self._projection(initial, before, records, closed, reply, question_draft)
        delivery = dict(
            input_hash=record["input_hash"],
            context_hash=evidence_hash(context.__dict__),
            model_provenance=provenance,
            response=response,
        )
        RoundResponse.model_validate(response)
        try:
            storage.deliver(
                self.service.repository,
                sid=sid,
                oid=oid,
                request_id=request.request_id,
                input_hash=record["input_hash"],
                delivery=delivery,
                verify=lambda repo: self._snapshot(sid, oid, repo),
            )
        except SQLAlchemyError:
            # State/decision already committed. Expose no unretained reply; retry is durable.
            return self.get(sid, oid), created
        # Return the retained winner, never an uncommitted generated draft.
        return self.replay(sid, oid, request), created
