"""Native KB2 story HTTP support, without importing legacy test modules.

Protocol doubles remain untrusted model input. HTTP, State and Knowledge use
real application/storage boundaries on the supplied SQLite or PostgreSQL engine.
"""

import json
from contextlib import contextmanager
from uuid import UUID, uuid4

from conftest import (
    ROOT,
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTextUnderstandingProvider,
    FakeTokenVerifier,
    create_hierarchy,
)
from fastapi.testclient import TestClient
from jewelai_persistence import create_session_factory
from jewelai_persistence.models import ClarificationRoundTurnRow, MessageRow
from sqlalchemy import func, select

from jewelai_api import create_app
from jewelai_api.conversation_model import UntrustedConversationDraft
from jewelai_api.conversation_qwen import QwenConversationConfig
from jewelai_api.natural_turn import REPLY_VERSION
from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal, SourceSpan
from jewelai_api.settings import ArtifactVersions, RuntimeSettings


class Model:
    """Protocol fake: claims/proposals are verified by real SO/Matrix/storage."""

    def __init__(self, *, meaning="selection", reply=None):
        self.calls = []
        self.meaning = meaning
        self.reply = reply
        self.before_reply = None
        self.config = QwenConversationConfig(
            endpoint="http://127.0.0.1:8080/v1/chat/completions",
            model="qwen3-1.7b-q4_k_m",
            model_sha256="0" * 64,
            runtime_build="test-only-not-live",
        )

    def interpret(self, context):
        self.calls.append(("meaning", context))
        # Synthetic MODEL output based only on raw source/typed user input.
        # Never constructs output from the independent Parser's candidates.
        import re

        raw = context.original_text
        changes = []
        for pattern, target, value, owner in [
            (r"earrings|серьги", "jewelry_type", "earrings", "product"),
            (r"gold|золота|золото", "metal.material", "gold", "product_body"),
            (r"white|белого|белое", "metal.color", "white", "product_body"),
            (r"sapphires|сапфирами", "stone.material", "sapphire", "stone"),
            (r"two|двумя", "stone.count", 2, "stone"),
        ]:
            match = re.search(pattern, raw, re.I)
            if match:
                changes.append(
                    SemanticChange(
                        proposal_id=f"p{len(changes)}",
                        target=target,
                        value=value,
                        component=owner,
                        disposition="question" if self.meaning == "information" else self.meaning,
                        source=SourceSpan(start=match.start(), end=match.end(), text=match.group()),
                    )
                )
        for index, selected in enumerate(
            json.loads(context.semantic_evidence_json)["typed_selections"]
        ):
            changes = [c for c in changes if c.target != "jewelry_type"]
            changes.append(
                SemanticChange(
                    proposal_id="typed",
                    target="jewelry_type",
                    value=selected["value"],
                    component="product",
                    disposition="selection",
                    selection_index=index,
                )
            )
        return SemanticProposal(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="information" if self.meaning == "information" else "creation",
            changes=tuple(changes),
        )

    def draft_reply(self, context):
        self.calls.append(("reply", context))
        if self.before_reply:
            self.before_reply(context)
        state = json.loads(context.committed_revision_json)["design"]
        ru = context.locale == "ru"
        body = "Здравствуйте! Обсудим вашу идею." if ru else "Hello! Let's discuss your idea."
        if state.get("jewelry_type") and state["jewelry_type"].get("value") == "earrings":
            body = "Сохранены серьги." if ru else "Your earrings are saved."
            if state["metal"]["material"] and state["metal"]["material"].get("value") == "gold":
                body = (
                    "Сохранены серьги из белого золота."
                    if ru
                    else "Your white gold earrings are saved."
                )
        observations = json.loads(context.semantic_evidence_json)["observations"]
        if any(o["kind"] in {"stone", "count"} for o in observations):
            body += (
                " Как распределить упомянутые сапфиры: два на пару или на каждую серьгу?"
                if ru
                else " Are the two mentioned sapphires for the pair or for each earring?"
            )
        return UntrustedConversationDraft(
            text=self.reply or body,
            provider="qwen",
            model="qwen3-1.7b-q4_k_m",
            prompt_version=REPLY_VERSION,
        )


def prepare(client, app, locale, text, *, selected=None, transcript=None):
    org, _, session = create_hierarchy(client, locale=locale)
    sid, oid = UUID(session.json()["session_id"]), UUID(org)
    repo = app.state.prompt_enrichment_service.repository
    parent = repo.get_current_revision(sid, oid)
    request = dict(
        schema_version="2.0.0",
        turn_id=str(uuid4()),
        expected_revision_id=str(parent.revision_id),
        original_text=text,
        selections=[{"target": "jewelry_type", "value": selected}] if selected else [],
        transcript=transcript,
    )
    return sid, oid, parent, request


def post(client, sid, oid, request):
    return client.post(
        f"/v1/sessions/{sid}/prompt-enrichment/first-turn",
        headers={"X-Organization-ID": str(oid)},
        json=request,
    )


def get(client, sid, oid):
    return client.get(
        f"/v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0",
        headers={"X-Organization-ID": str(oid)},
    )


class ReplyModel:
    """Injected protocol double, never real provider evidence."""

    def __init__(self, candidate):
        self.candidate, self.calls, self.bad_reply = candidate, [], None
        self.bad_meaning = False

    def interpret(self, context):
        self.calls.append(("meaning", context))
        evidence = json.loads(context.semantic_evidence_json)
        field = next(
            f for f in self.candidate.fields if f["target"] == evidence["active_question"]["target"]
        )
        value = self.candidate.answer(field, context.original_text, context.locale)
        changes = ()
        if value:
            changes = (
                SemanticChange(
                    proposal_id="answer",
                    target=field["target"],
                    value=value,
                    component="product",
                    disposition="selection",
                    source=SourceSpan(
                        start=0, end=len(context.original_text), text=context.original_text
                    ),
                ),
            )
        return SemanticProposal(
            based_on_revision=uuid4()
            if self.bad_meaning
            else json.loads(context.committed_revision_json)["revision_id"],
            intent="creation",
            changes=changes,
        )

    def draft_reply(self, context):
        self.calls.append(("reply", context))
        evidence = json.loads(context.semantic_evidence_json)
        outcome, ru = evidence["outcome"], context.locale == "ru"
        if outcome == "QUESTION":
            text = evidence["active_question"]["text"]
        elif outcome == "APPLIED":
            label = getattr(
                self.candidate.dictionary[evidence["saved_value"]].canonical_terms, context.locale
            )
            text = (
                f"Ваш выбор: {label}; он сохранён." if ru else f"Your choice of {label} is saved."
            )
        elif outcome == "CLARIFY":
            text = "Какое значение вы имеете в виду?" if ru else "Which value do you mean?"
        else:
            text = (
                "Можно продолжить в любое время." if ru else "You can continue whenever you like."
            )
        return UntrustedConversationDraft(
            text=self.bad_reply or text,
            provider="test",
            model="injected-st02",
            prompt_version="jewelai.st02.reply/1.0.0",
        )


class ModelDouble(Model):
    def __init__(self, candidate, target=None, phrase=None, explicit=None):
        super().__init__()
        self.target, self.phrase, self.explicit = target, phrase, explicit
        self.answer = ReplyModel(candidate)
        self.transport_model = None

    def interpret(self, context):
        evidence = json.loads(context.semantic_evidence_json)
        if self.transport_model and json.loads(context.turn_binding_json).get(
            "contract", ""
        ).startswith("jewelai.st02."):
            return self.transport_model.interpret(context)
        if evidence.get("admission"):
            # Model receives the real retained first source and governed ST-02 data.
            if not self.target:
                return SemanticProposal(
                    based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
                    intent="creation",
                )
            start = context.original_text.index(self.phrase)
            return SemanticProposal(
                based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
                intent="creation",
                changes=(
                    SemanticChange(
                        proposal_id="admission",
                        target=self.target,
                        value=self.explicit or "unresolved",
                        component="product",
                        disposition="selection" if self.explicit else "uncertain",
                        source_phrase=context.original_text[start : start + len(self.phrase)],
                    ),
                ),
            )
        if "typed_selections" not in evidence:
            if evidence.get("active_question"):
                return self.answer.interpret(context)
            return SemanticProposal(
                based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
                intent="creation",
                changes=(),
            )
        return super().interpret(context)

    def draft_reply(self, context):
        if self.transport_model and json.loads(context.turn_binding_json).get(
            "contract", ""
        ).startswith("jewelai.st02."):
            return self.transport_model.draft_reply(context)
        if "outcome" in json.loads(context.semantic_evidence_json):
            return self.answer.draft_reply(context)
        return super().draft_reply(context)


@contextmanager
def client_for(engine, config, model, *, enabled=True, completion_registry=None, cutoff=None):
    app = create_app(
        RuntimeSettings(
            database_url="sqlite+pysqlite://",
            repository_root=ROOT,
            artifacts=ArtifactVersions(questions="2.0.0", rules="2.0.0"),
            prompt_enrichment=config,
            first_turn_knowledge_release_id="test-first-turn-kb2",
            st02_clarification_enabled=enabled,
            st02_clarification_sessions_created_from=cutoff,
        ),
        engine=engine,
        token_verifier=FakeTokenVerifier(),
        asset_access_signer=FakeAssetAccessSigner(),
        asset_object_store=FakePrivateObjectStore(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=FakeTextUnderstandingProvider(),
        conversation_model=model,
        completion_registry=completion_registry,
    )
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        yield client, app


def read(ctx):
    return ctx.client.get(
        f"/v1/sessions/{ctx.sid}/prompt-enrichment/clarification-round",
        headers={"X-Organization-ID": str(ctx.oid)},
    )


def command(ctx, *, action="send", text="", option_id=None, **overrides):
    view = read(ctx)
    assert view.status_code == 200, view.json()
    body = view.json()
    request = dict(
        schema_version="1.0.0",
        request_id=str(uuid4()),
        expected_revision_id=body["revision_id"],
        question_id=body["question"]["id"] if body["question"] and action != "admit" else None,
        action=action,
        text=text,
        option_id=option_id,
    )
    request.update(overrides)
    return request


def submit(ctx, request):
    return ctx.client.post(
        f"/v1/sessions/{ctx.sid}/prompt-enrichment/clarification-round",
        headers={"X-Organization-ID": str(ctx.oid)},
        json=request,
    )


def revision(ctx):
    return ctx.app.state.prompt_enrichment_service.repository.get_current_revision(ctx.sid, ctx.oid)


def counts(ctx):
    with create_session_factory(ctx.engine)() as db:
        return {
            cls.__tablename__: db.scalar(
                select(func.count()).select_from(cls).where(cls.session_id == ctx.sid)
            )
            for cls in (ClarificationRoundTurnRow, MessageRow)
        }
