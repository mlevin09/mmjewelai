"""Authenticated real first-turn -> durable ST-02 HTTP; no live model or shared DB."""

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import (
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTextUnderstandingProvider,
    FakeTokenVerifier,
)
from fastapi.testclient import TestClient
from first_turn_kb_fixtures import publish_source_fixture
from jewelai_domain.models_v1_1 import DesignV1_1
from jewelai_persistence import create_session_factory
from jewelai_persistence.models import (
    ClarificationRoundTurnRow,
    MessageRow,
)
from sqlalchemy import func, select
from test_natural_turn import Model, prepare
from test_natural_turn import get as first_get
from test_natural_turn import post as first_post
from test_professional_knowledge_http import real_config as source_config

from jewelai_api import create_app
from jewelai_api.clarification_policy import Candidate
from jewelai_api.conversation_model import UntrustedConversationDraft
from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal, SourceSpan
from jewelai_api.settings import ArtifactVersions, RuntimeSettings

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def config(tmp_path_factory):
    return source_config.__wrapped__(tmp_path_factory.mktemp("st02-durable-artifacts"))


@pytest.fixture(scope="module")
def candidate():
    return Candidate.load(ROOT)


def trace(case, **values):
    print(
        "ST02_DURABLE_EVIDENCE "
        + json.dumps(
            dict(case=case, **values),
            ensure_ascii=False,
            default=lambda v: v.model_dump(mode="json") if hasattr(v, "model_dump") else str(v),
        )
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
def client_for(engine, config, model, *, enabled=True):
    app = create_app(
        RuntimeSettings(
            database_url="sqlite+pysqlite://",
            repository_root=ROOT,
            artifacts=ArtifactVersions(questions="2.0.0", rules="2.0.0"),
            prompt_enrichment=config,
            first_turn_knowledge_release_id="test-first-turn-kb2",
            st02_clarification_enabled=enabled,
        ),
        engine=engine,
        token_verifier=FakeTokenVerifier(),
        asset_access_signer=FakeAssetAccessSigner(),
        asset_object_store=FakePrivateObjectStore(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=FakeTextUnderstandingProvider(),
        conversation_model=model,
    )
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        yield client, app


@pytest.fixture
def start(engine, config, candidate):
    publish_source_fixture(engine)
    contexts = []

    def create(
        locale="en", index=0, *, relevant=True, explicit=False, raw_override=None, protected=False
    ):
        field = candidate.fields[index]
        product = field["applies_when"]["jewelry_type"]
        if index == 0:
            raw = (
                "I want white gold earrings that are easy to put on."
                if locale == "en"
                else "Хочу серьги из белого золота, которые легко надевать."
            )
            phrase = "put on" if locale == "en" else "надевать"
            if explicit:
                raw = (
                    "I want white gold earrings with screw backs. That's all for now."
                    if locale == "en"
                    else "Хочу серьги из белого золота с винтовыми застёжками. Пока всё."
                )
                phrase = "screw backs" if locale == "en" else "винтовыми застёжками"
        else:
            raw = (
                "I want a white gold pendant. I haven't decided how it should attach to the chain."
                if locale == "en"
                else "Хочу подвеску из белого золота. "
                "Пока не решила, как она должна крепиться к цепочке."
            )
            phrase = "attach" if locale == "en" else "крепиться"
        if not relevant:
            raw = (
                "I want white gold earrings." if locale == "en" else "Хочу серьги из белого золота."
            )
        if raw_override:
            raw = raw_override
        model = ModelDouble(
            candidate,
            field["target"] if relevant else None,
            phrase if relevant else None,
            "screw_back" if explicit else None,
        )
        cm = client_for(engine, config, model)
        client, app = cm.__enter__()
        contexts.append(cm)
        sid, oid, parent, request = prepare(client, app, locale, raw, selected=product)
        if protected:
            from jewelai_domain.models import Explicit, MessageSource
            from jewelai_domain.revisions import confirm_field, lock_field, revise_design
            from test_prompt_enrichment_http import _message

            repo = app.state.prompt_enrichment_service.repository
            message = _message(client, str(sid), str(oid), "Keep platinum locked.")
            source = MessageSource(
                message_id=message["message_id"],
                recorded_at=app.state.prompt_enrichment_service._clock(),
            )
            data = parent.design.model_dump(mode="json")
            data["metal"]["material"] = Explicit[str](value="platinum", source=source).model_dump(
                mode="json"
            )
            current = revise_design(
                parent,
                data,
                expected_revision_id=parent.revision_id,
                source=source,
                reason="test explicit authority",
                created_at=source.recorded_at,
            )
            repo.append_revision_cas(sid, oid, parent.revision_id, current)
            for transition in (confirm_field, lock_field):
                next_revision = transition(
                    current,
                    "metal.material",
                    expected_revision_id=current.revision_id,
                    source=source,
                    reason="test explicit authority",
                    created_at=source.recorded_at,
                )
                repo.append_revision_cas(sid, oid, current.revision_id, next_revision)
                current = next_revision
            request["expected_revision_id"] = str(current.revision_id)
        response = first_post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        first = response.json()
        model.config = SimpleNamespace(provider="test", model="injected-st02")
        assert first["delivery_status"] == "delivered"
        assert first["current_revision"]["schema_version"] == "1.0.0"
        ctx = SimpleNamespace(
            client=client,
            app=app,
            sid=sid,
            oid=oid,
            first=first,
            request=request,
            model=model,
            engine=engine,
            config=config,
            candidate=candidate,
        )
        trace("first_turn", request=request, response=first)
        return ctx

    yield create
    for cm in reversed(contexts):
        cm.__exit__(None, None, None)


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


def admit(ctx):
    request = command(ctx, action="admit")
    response = submit(ctx, request)
    assert response.status_code == 201, response.json()
    return response.json()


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


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.st02_short
def test_relevance_no_followup_and_original_explicit_admission(start, locale):
    active = start(locale)
    before = revision(active)
    baseline = counts(active)
    get = read(active)
    assert get.status_code == 200, get.json()
    assert get.json()["question"] is None  # ST-01 does not need to emit ST-02 targets.
    assert counts(active) == baseline and revision(active) == before
    assert active.model.answer.calls == []
    response = admit(active)
    assert response["question"]["origin"] == "model" and response["reply"]["origin"] == "model"
    assert response["revision_id"] == str(before.revision_id) and not response["state_changed"]
    assert read(active).json() == response
    assert first_get(active.client, active.sid, active.oid).json() == active.first
    irrelevant = start(locale, relevant=False)
    assert admit(irrelevant)["question"] is None
    explicit = start(locale, explicit=True)
    preview = read(explicit).json()
    assert preview["question"] is None
    assert all(
        e["target"] != "construction.earring.back_or_closure" for e in preview["saved_details"]
    )
    admitted = admit(explicit)
    saved = revision(explicit)
    assert saved.design.construction.earring.back_or_closure.value == "screw_back"
    assert admitted["state_changed"] and admitted["question"] is None
    assert saved.schema_version == "1.1.0"
    assert (
        saved.design.construction.earring.back_or_closure.source == saved.design.jewelry_type.source
    )
    detail = next(
        d
        for d in admitted["saved_details"]
        if d["target"] == "construction.earring.back_or_closure"
    )
    assert detail["value"] == "screw_back" and detail["display_value"] == (
        "screw backs" if locale == "en" else "винтовая застёжка"
    )
    assert counts(explicit)["message"] == 1  # admission is not an additional user Send
    assert saved.design.jewelry_type == before.design.jewelry_type.model_copy(
        update={"source": saved.design.jewelry_type.source}
    )
    trace("AC1_AC2_admission", before=preview, after=admitted, state=saved)


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("index", [0, 1])
def test_typed_selection_equivalence_durable_reload(start, locale, index):
    selected = start(locale, index)
    typed = start(locale, index)
    before = revision(selected)
    a = admit(selected)
    b = admit(typed)
    option = a["question"]["options"][0]
    request = command(selected, option_id=option["id"])
    unchanged = revision(selected)
    assert unchanged == before  # selection itself has no server write
    response = submit(selected, request)
    assert response.status_code == 201, response.json()
    out = response.json()
    assert (
        out["outcome"] == "APPLIED"
        and out["question"] is None
        and out["reply"]["origin"] == "model"
    )
    t = submit(typed, command(typed, text=b["question"]["options"][0]["label"]))
    assert t.status_code == 201, t.json()
    assert t.json()["outcome"] == "APPLIED"
    after = revision(selected)
    other = revision(typed)
    target = selected.candidate.fields[index]["target"]

    def leaf(rev):
        d = rev.design.model_dump(mode="json")
        for part in target.split("."):
            d = d[part]
        return d

    assert leaf(after)["value"] == leaf(other)["value"]
    assert (
        after.design.metal.model_dump()
        == DesignV1_1.model_validate(before.design.model_dump()).metal.model_dump()
        and after.design.jewelry_type == before.design.jewelry_type
    )
    assert (
        after.revision == before.revision + 2
    )  # exact upgrade + one field edit, one submitted answer
    assert submit(selected, request).json() == out
    initial_record = first_get(selected.client, selected.sid, selected.oid).json()
    assert (
        initial_record["evidence"] == selected.first["evidence"]
        and initial_record["delivered_reply"] == selected.first["delivered_reply"]
    )
    with client_for(selected.engine, selected.config, None) as (client, app):
        recovered = read(SimpleNamespace(client=client, sid=selected.sid, oid=selected.oid))
        assert recovered.status_code == 200, recovered.json()
        assert recovered.json() == out
    trace(
        "AC3_AC5_reload",
        request=request,
        before=before,
        after=after,
        response=out,
        counts=counts(selected),
    )


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.st02_short
def test_skip_unknown_no_repeat_and_conflict_no_write(start, locale):
    for unknown in (False, True):
        ctx = start(locale)
        admit(ctx)
        before = revision(ctx)
        request = command(
            ctx,
            action="send" if unknown else "skip",
            text=("не знаю" if locale == "ru" else "I don't know") if unknown else "",
        )
        response = submit(ctx, request)
        assert response.status_code == 201, response.json()
        out = response.json()
        assert out["outcome"] == ("UNKNOWN" if unknown else "SKIPPED") and not out["question"]
        assert revision(ctx) == before
        thanks = submit(
            ctx,
            command(
                ctx, text="Спасибо, пока всё." if locale == "ru" else "Thanks, that's all for now."
            ),
        )
        assert thanks.status_code == 201, thanks.json()
        assert thanks.json()["question"] is None and not thanks.json()["action_blockers"]
        with client_for(ctx.engine, ctx.config, None) as (client, _):
            assert (
                read(SimpleNamespace(client=client, sid=ctx.sid, oid=ctx.oid)).json()
                == thanks.json()
            )
        trace("AC4_AC6", request=request, response=out, after=revision(ctx))
    ctx = start(locale)
    q = admit(ctx)["question"]
    before = revision(ctx)
    invalids = [
        dict(option_id="unapproved"),
        dict(
            text="screw backs and change metal to platinum"
            if locale == "en"
            else "винтовая застёжка и замените металл на платину"
        ),
        dict(option_id=q["options"][0]["id"], text=q["options"][1]["label"]),
        dict(text="not screw backs" if locale == "en" else "не винтовая застёжка"),
        dict(option_id=q["options"][0]["id"], text="I don't know" if locale == "en" else "не знаю"),
    ]
    for kwargs in invalids:
        request = command(ctx, **kwargs)
        response = submit(ctx, request)
        assert response.status_code == 201, response.json()
        assert response.json()["outcome"] == "CLARIFY" and response.json()["question"] is not None
        assert revision(ctx) == before
        trace(
            "AC5_no_write",
            request=request,
            response=response.json(),
            before=before,
            after=revision(ctx),
        )


@pytest.mark.st02_short
def test_replay_cas_scope_and_validation_no_partial_write(start):
    ctx = start()
    q = admit(ctx)["question"]
    request = command(ctx, option_id=q["options"][0]["id"])
    result = submit(ctx, request)
    assert result.status_code == 201, result.json()
    total = counts(ctx)
    calls = len(ctx.model.answer.calls)
    assert (
        submit(ctx, request).json() == result.json()
        and counts(ctx) == total
        and len(ctx.model.answer.calls) == calls
    )
    assert submit(ctx, dict(request, text="different")).status_code == 409
    assert submit(ctx, dict(request, request_id=str(uuid4()))).status_code == 409
    assert submit(ctx, dict(request, schema_version="2.0.0")).status_code == 422
    path = f"/v1/sessions/{ctx.sid}/prompt-enrichment/clarification-round"
    assert ctx.client.get(path, headers={"X-Organization-ID": str(uuid4())}).status_code in (
        403,
        404,
    )
    ctx.client.headers.pop("Authorization")
    assert read(ctx).status_code == 401
    ctx.client.headers["Authorization"] = "Bearer test-owner-a"
    assert counts(ctx) == total
    trace("CAS_scope_replay", request=request, response=result.json(), counts=total)


@pytest.mark.st02_short
def test_generic_selector_existing_field_priority_and_protection(candidate):
    """Negative/control reuse of existing field data; no new production behavior."""
    from jewelai_domain.models_v1_1 import validate_design_revision

    rules = json.loads((ROOT / "data/rules/v2.0.0.json").read_text())["rules"]
    questions = json.loads((ROOT / "data/questions/v2.0.0.json").read_text())["entries"]
    payload = candidate.payload
    for rid in ("ask_metal_color", "ask_center_stone_shape"):
        rule = next(r for r in rules if r["rule_id"] == rid)
        question = next(q for q in questions if q["question_id"] == rule["action"]["question_id"])
        payload["fields"].append(
            dict(
                rule_id=rid,
                rule_version=rule["rule_version"],
                question_id=question["question_id"],
                target=question["target"],
                components=["product_body" if rid == "ask_metal_color" else "center_stone"],
                applies_when={},
                priority=rule["priority"],
                priority_source=f"data/rules/v2.0.0.json#{rid}",
                required_for_actions=[],
                options=[question["examples"][0]["dictionary_id"]],
                category=question["answer_contract"]["dictionary_category"],
                relevance_terms={"en": [question["target"].split(".")[-1]], "ru": ["уточнение"]},
                question=question["wording"],
            )
        )
    control = Candidate(
        payload, ROOT / "data/dictionary/v1.0.0.json", {f["target"] for f in payload["fields"]}
    )
    raw = json.loads(
        (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
    )
    raw["schema_version"] = "1.1.0"
    revision = validate_design_revision(raw)
    text = "color shape"
    meaning = SemanticProposal(
        based_on_revision=revision.revision_id,
        intent="uncertain",
        changes=(
            SemanticChange(
                proposal_id="color",
                target="metal.color",
                value="unresolved",
                component="product_body",
                disposition="uncertain",
                source=SourceSpan(start=0, end=5, text="color"),
            ),
            SemanticChange(
                proposal_id="shape",
                target="center_stone.shape",
                value="unresolved",
                component="center_stone",
                disposition="uncertain",
                source=SourceSpan(start=6, end=11, text="shape"),
            ),
        ),
    )
    chosen = control.select(revision, meaning, text, "en")
    assert chosen["rule_id"] == "ask_center_stone_shape"  # actual 900 > actual 600
    assert chosen["target"] == "center_stone.shape"
    # Target alone and stale/unverifiable source never create a question.
    assert control.select(revision, meaning, "other words", "en") is None
    raw["design"]["center_stone"]["shape"] = dict(
        availability="value",
        value="oval",
        origin="explicit",
        confirmed=True,
        locked=True,
        source=raw["event"]["source"],
    )
    protected = validate_design_revision(raw)
    assert control.select(protected, meaning, text, "en")["target"] == "metal.color"
    raw["design"]["metal"]["color"] = dict(
        availability="value",
        value="white",
        origin="explicit",
        confirmed=True,
        locked=True,
        source=raw["event"]["source"],
    )
    known = validate_design_revision(raw)
    assert control.select(known, meaning, text, "en") is None
    assert candidate.payload != payload  # Candidate edits cannot change an existing pin.
    trace(
        "generic_control",
        source_rules=[
            r for r in rules if r["rule_id"] in ("ask_metal_color", "ask_center_stone_shape")
        ],
        initial=revision,
        selected=chosen,
        protected=protected,
        known=known,
    )


@pytest.mark.parametrize("admission", [False, True])
def test_pending_delivery_retry_after_reopen_never_reapplies(start, monkeypatch, admission):
    from jewelai_persistence import clarification_rounds as storage
    from sqlalchemy.exc import OperationalError

    ctx = start(explicit=admission)
    if not admission:
        admit(ctx)
    request = (
        command(ctx, action="admit")
        if admission
        else command(ctx, option_id=read(ctx).json()["question"]["options"][0]["id"])
    )
    original = storage.deliver

    def unavailable(*args, **kwargs):
        raise OperationalError("synthetic unavailable", {}, Exception("synthetic"))

    monkeypatch.setattr(storage, "deliver", unavailable)
    response = submit(ctx, request)
    assert response.status_code == 202, response.json()
    pending = response.json()
    assert pending["delivery_status"] == "pending" and pending["reply"] is None
    assert pending["admission_status"] == "admitted"
    state, total = revision(ctx), counts(ctx)
    assert state.schema_version == "1.1.0" and pending["state_changed"]
    assert submit(ctx, command(ctx, text="thanks")).status_code == 409
    monkeypatch.setattr(storage, "deliver", original)
    fresh_model = ModelDouble(ctx.candidate)
    fresh_model.config = SimpleNamespace(provider="test", model="injected-st02")
    with client_for(ctx.engine, ctx.config, fresh_model) as (client, _):
        reopened = SimpleNamespace(client=client, sid=ctx.sid, oid=ctx.oid)
        assert read(reopened).json() == pending
        retry = dict(
            schema_version="1.0.0", request_id=pending["request_id"], action="retry_delivery"
        )
        delivered = submit(reopened, retry)
        assert delivered.status_code == 200, delivered.json()
        assert delivered.json()["delivery_status"] == "delivered"
        assert delivered.json()["reply"]["origin"] == "model"
        assert [c[0] for c in fresh_model.answer.calls] == ["reply"]
        assert submit(reopened, retry).json() == delivered.json()
        assert submit(reopened, dict(retry, request_id=str(uuid4()))).status_code == 404
        assert submit(reopened, dict(retry, text="screw backs")).status_code == 422
        assert read(reopened).json() == delivered.json()
    assert revision(ctx) == state and counts(ctx) == total
    trace(
        "pending_retry_delivery",
        pending=pending,
        recovered=delivered.json(),
        state=state,
        counts=total,
    )


def test_precommit_verification_fault_rolls_back_every_row(start, monkeypatch):
    from jewelai_persistence import EnrichmentIntegrityError
    from jewelai_persistence import clarification_rounds as storage

    ctx = start()
    q = admit(ctx)["question"]
    before, total = revision(ctx), counts(ctx)
    request = command(ctx, option_id=q["options"][0]["id"])
    commit = storage.commit

    def fail(*args, **kwargs):
        def reject(repo):
            raise EnrichmentIntegrityError("synthetic staged proof failure")

        return commit(*args, **dict(kwargs, verify=reject))

    monkeypatch.setattr(storage, "commit", fail)
    response = submit(ctx, request)
    assert response.status_code == 500, response.json()
    assert revision(ctx) == before and counts(ctx) == total
    monkeypatch.setattr(storage, "commit", commit)
    assert submit(ctx, request).status_code == 201
    trace("atomic_rollback", failure=response.json(), before=before, counts_before=total)


@pytest.mark.parametrize("change", ["question", "decision", "reply", "provenance"])
def test_rehashed_tampering_is_rejected(start, change):
    from jewelai_domain.clarification_state import evidence_hash

    ctx = start()
    admit(ctx)
    with create_session_factory(ctx.engine).begin() as db:
        row = db.scalar(
            select(ClarificationRoundTurnRow).where(ClarificationRoundTurnRow.session_id == ctx.sid)
        )
        if change in {"question", "decision"}:
            p = json.loads(json.dumps(row.payload))
            if change == "question":
                p["question"]["options"][0]["value"] = "invented"
            else:
                p["decision"]["close"] = True
            row.payload, row.payload_hash = p, evidence_hash(p)
        else:
            p = json.loads(json.dumps(row.delivery_payload))
            if change == "reply":
                p["response"]["reply"]["text"] = (
                    "I saved your platinum and generated visualization."
                )
            else:
                p["model_provenance"] = None
            row.delivery_payload, row.delivery_hash = p, evidence_hash(p)
    response = read(ctx)
    assert response.status_code == 500, response.json()
    assert response.json()["error"] == "invalid_durable_history"


def test_untrusted_meaning_and_reply_never_authorize_state(start):
    ctx = start()
    admit(ctx)
    before = revision(ctx)
    ctx.model.answer.bad_meaning = True
    ctx.model.answer.bad_reply = "I saved platinum and confirmed the design."
    response = submit(ctx, command(ctx, text="screw backs"))
    assert response.status_code == 201, response.json()
    assert (
        response.json()["outcome"] == "CLARIFY" and response.json()["reply"]["origin"] == "fallback"
    )
    assert revision(ctx) == before
    assert read(ctx).json() == response.json()


@pytest.mark.parametrize(
    "locale,raw",
    [
        ("en", "I want white gold earrings with screw backs or friction backs."),
        ("en", "I want white gold earrings. Should I choose screw backs?"),
        ("en", "I want white gold earrings with screw backs. I do not want screw backs."),
        ("ru", "Хочу серьги из белого золота с винтовыми застёжками или застёжками-бабочками."),
        ("ru", "Хочу серьги из белого золота. Может с винтовыми застёжками?"),
    ],
)
def test_clipped_initial_selection_is_not_admitted(start, locale, raw):
    ctx = start(locale, explicit=True, raw_override=raw)
    before = revision(ctx)
    response = admit(ctx)
    assert not response["state_changed"]
    assert revision(ctx) == before
    assert all(
        d["target"] != "construction.earring.back_or_closure" for d in response["saved_details"]
    )
    trace(
        "source_admission_no_write",
        request=ctx.request,
        response=response,
        before=before,
        after=revision(ctx),
    )


def test_disabled_api_and_startup_model_fence(start):
    from jewelai_persistence.llm_control import ControlUnavailable
    from jewelai_persistence.models import LlmEnvironmentRow

    from jewelai_api.llm_admin import guard_clarification_startup_model

    ctx = start()
    with client_for(ctx.engine, ctx.config, ctx.model, enabled=False) as (client, _):
        assert read(SimpleNamespace(client=client, sid=ctx.sid, oid=ctx.oid)).status_code == 503
    # A retained ST-01 reply does not exempt a NEW ST-02 call from control admission.
    from unittest.mock import MagicMock

    factory = MagicMock()
    db = factory.return_value.__enter__.return_value
    db.get.return_value = object()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("sqlalchemy.inspect", lambda _: SimpleNamespace(has_table=lambda _: True))
        with pytest.raises(ControlUnavailable, match="startup_model_fenced"):
            guard_clarification_startup_model(factory, "development")
    db.get.assert_called_once_with(LlmEnvironmentRow, "development")


@pytest.mark.parametrize("provider", ["qwen", "openai"])
def test_actual_adapter_wire_first_source_then_answer_http(start, provider, monkeypatch):
    import httpx
    from test_conversation_qwen import answer
    from test_conversation_qwen import config as qwen_config

    from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
    from jewelai_api.conversation_qwen import QwenConversationAdapter

    ctx = start()
    seen = []

    def respond(request):
        payload = json.loads(request.content)
        data = json.loads(payload["messages"][1]["content"])
        context = data["clarification_round"]
        seen.append(data)
        if context["admission"]:
            assert data["original_text"] == ctx.request["original_text"]
            result = dict(
                intent="creation",
                changes=[
                    dict(
                        target="construction.earring.back_or_closure",
                        value="unresolved",
                        component="product",
                        disposition="uncertain",
                        source_phrase="put on",
                    )
                ],
            )
        elif context["outcome"] == "QUESTION":
            result = {"text": "What closure would you like for this design?"}
        elif context["outcome"] == "APPLIED":
            result = {"text": "Your choice of screw backs is saved."}
        else:
            assert data["original_text"] == "screw backs"
            result = dict(
                intent="creation",
                changes=[
                    dict(
                        target=context["active_question"]["target"],
                        value="screw_back",
                        component="product",
                        disposition="selection",
                        source_phrase="screw backs",
                    )
                ],
            )
        return httpx.Response(
            200,
            json=answer(
                result,
                model="gpt-4o-mini-2024-07-18" if provider == "openai" else "qwen3-1.7b-q4_k_m",
            ),
        )

    transport = httpx.Client(transport=httpx.MockTransport(respond))
    if provider == "openai":
        monkeypatch.setenv("OPENAI_API_KEY", "synthetic-no-network-key")
        adapter = OpenAIConversationAdapter(
            OpenAIConversationConfig(profile_id="test-openai", model="gpt-4o-mini-2024-07-18"),
            client=transport,
        )
    else:
        adapter = QwenConversationAdapter(qwen_config(), client=transport)
    ctx.model.transport_model = adapter
    ctx.model.config = adapter.config
    try:
        admission = admit(ctx)
        assert admission["question"]["origin"] == "model"
        response = submit(ctx, command(ctx, text="screw backs"))
        assert response.status_code == 201, response.json()
        assert (
            response.json()["outcome"] == "APPLIED"
            and response.json()["reply"]["origin"] == "model"
        )
        assert len(seen) == 4
        assert all(d["clarification_round"]["field_data"] for d in seen)
        assert read(ctx).json() == response.json()
        with create_session_factory(ctx.engine)() as db:
            rows = list(
                db.scalars(
                    select(ClarificationRoundTurnRow).where(
                        ClarificationRoundTurnRow.session_id == ctx.sid
                    )
                )
            )
            assert all(
                r.delivery_payload["model_provenance"]["prompt_version"]
                == "jewelai.st02.reply/1.0.0"
                for r in rows
            )
        trace(
            "adapter_mock_transport",
            provider=provider,
            wire=seen,
            response=response.json(),
            state=revision(ctx),
        )
    finally:
        transport.close()


def test_new_call_is_fenced_but_delivered_replay_needs_no_model(start, monkeypatch):
    from jewelai_persistence.llm_control import ControlUnavailable

    from jewelai_api import llm_admin

    ctx = start()
    request = command(ctx, action="admit")
    response = submit(ctx, request)
    assert response.status_code == 201
    total, before = counts(ctx), revision(ctx)

    def fenced(*args):
        raise ControlUnavailable("synthetic transition fence")

    monkeypatch.setattr(llm_admin, "guard_clarification_startup_model", fenced)
    assert submit(ctx, request).json() == response.json()
    assert submit(ctx, command(ctx, text="screw backs")).status_code == 503
    assert counts(ctx) == total and revision(ctx) == before


def test_locked_confirmed_fact_and_unrelated_design_survive_one_answer(start):
    ctx = start(protected=True)
    before = revision(ctx)
    q = admit(ctx)["question"]
    response = submit(ctx, command(ctx, option_id=q["options"][0]["id"]))
    assert response.status_code == 201, response.json()
    after = revision(ctx)
    assert after.design.metal.material == before.design.metal.material
    assert after.design.metal.material.value == "platinum"
    assert after.design.metal.material.confirmed and after.design.metal.material.locked
    expected = DesignV1_1.model_validate(before.design.model_dump()).model_dump(mode="json")
    actual = after.design.model_dump(mode="json")
    actual["construction"]["earring"]["back_or_closure"] = None
    assert actual == expected
    trace("preserved_authority", before=before, after=after, response=response.json())


@pytest.mark.parametrize(
    "locale,text",
    [
        ("en", "Your silver earrings look great. What closure would you like?"),
        ("ru", "Серебро выглядит хорошо. Какую застёжку вы хотите?"),
        ("en", "What closure would you like for silver earrings?"),
        ("ru", "Какую застёжку вы хотите, если металл — серебро?"),
        ("en", "Your design has an invented detail. What closure would you like?"),
    ],
)
def test_question_cannot_introduce_uncommitted_domain_claims(start, locale, text):
    ctx = start(locale)
    before = revision(ctx)
    ctx.model.answer.bad_reply = text
    response = admit(ctx)
    assert response["question"]["origin"] == "policy"
    assert response["reply"]["origin"] == "fallback"
    assert text not in json.dumps(response, ensure_ascii=False)
    assert revision(ctx) == before and read(ctx).json() == response
    trace("question_claim_guard", rejected_draft=text, response=response, state=before)


@pytest.mark.parametrize(
    "locale,text",
    [
        ("en", "Your silver earrings now have screw backs saved."),
        ("ru", "Серебро и винтовая застёжка сохранены."),
    ],
)
def test_applied_reply_cannot_invent_knowledge_only_value(start, locale, text):
    ctx = start(locale)
    before = revision(ctx)
    q = admit(ctx)["question"]
    ctx.model.answer.bad_reply = text
    response = submit(ctx, command(ctx, option_id=q["options"][0]["id"]))
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["outcome"] == "APPLIED" and body["reply"]["origin"] == "fallback"
    assert text not in json.dumps(body, ensure_ascii=False)
    after = revision(ctx)
    assert after.design.construction.earring.back_or_closure.value == "screw_back"
    assert after.design.metal.material == before.design.metal.material
    assert after.design.metal.color == before.design.metal.color
    assert read(ctx).json() == body
    trace(
        "applied_reply_claim_guard",
        rejected_draft=text,
        request=ctx.request,
        response=body,
        before=before,
        after=after,
    )


@pytest.mark.parametrize(
    "locale,text,accepted",
    [
        ("en", "Your screw backs were not saved.", False),
        ("en", "Your screw backs might be saved.", False),
        ("en", "If you agree, screw backs are saved.", False),
        ("en", "Were your screw backs saved?", False),
        ("en", "Your screw backs are saved?", False),
        ("en", "Your screw backs. Something was saved.", False),
        ("en", "Your screw backs are saved.", True),
        ("en", "I saved your screw backs.", True),
        ("ru", "Винтовая застёжка не сохранена.", False),
        ("ru", "Возможно, винтовая застёжка сохранена.", False),
        ("ru", "Если вы согласны, винтовая застёжка сохранена.", False),
        ("ru", "Винтовая застёжка сохранена?", False),
        ("ru", "Сохранена ли винтовая застёжка.", False),
        ("ru", "Винтовая застёжка. Выбор сохранён.", False),
        ("ru", "Винтовая застёжка сохранена.", True),
        ("ru", "Ваш выбор: винтовая застёжка; он сохранён.", True),
    ],
)
def test_positive_commit_acknowledgement_guard(candidate, monkeypatch, locale, text, accepted):
    from jewelai_api.clarification_round import ClarificationRounds

    rounds = ClarificationRounds(None, candidate)
    monkeypatch.setattr(rounds, "_validate_domain_mentions", lambda *args: None)
    raw = json.loads(
        (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
    )
    from jewelai_domain.models_v1_1 import validate_design_revision

    rev = validate_design_revision(raw)
    decision = dict(outcome="APPLIED", binding=dict(value="screw_back"))
    if accepted:
        rounds._validate_reply(dict(text=text, origin="model"), decision, rev, locale)
    else:
        with pytest.raises(ValueError):
            rounds._validate_reply(dict(text=text, origin="model"), decision, rev, locale)


@pytest.mark.parametrize("outcome", ["SKIPPED", "UNKNOWN", "NO_CHANGE", "CLARIFY"])
@pytest.mark.parametrize(
    "locale,text,is_question",
    [
        ("en", "What closure would you like?", True),
        ("ru", "Какую застёжку вы хотите?", True),
        ("en", "You can continue whenever you like.", False),
        ("ru", "Можно продолжить в любое время.", False),
    ],
)
def test_closed_round_question_guard(candidate, monkeypatch, outcome, locale, text, is_question):
    from jewelai_domain.models_v1_1 import validate_design_revision

    from jewelai_api.clarification_round import ClarificationRounds

    rounds = ClarificationRounds(None, candidate)
    monkeypatch.setattr(rounds, "_validate_domain_mentions", lambda *args: None)
    rev = validate_design_revision(
        json.loads(
            (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
        )
    )
    accepted = is_question == (outcome == "CLARIFY")
    if accepted:
        rounds._validate_reply(dict(text=text, origin="model"), dict(outcome=outcome), rev, locale)
    else:
        with pytest.raises(ValueError):
            rounds._validate_reply(
                dict(text=text, origin="model"), dict(outcome=outcome), rev, locale
            )


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("action", ["send", "skip"])
def test_reply_outcome_truth_http(start, locale, action):
    ctx = start(locale)
    q = admit(ctx)["question"]
    before = revision(ctx)
    ctx.model.answer.bad_reply = (
        (
            "Your screw backs were not saved."
            if locale == "en"
            else "Винтовая застёжка не сохранена."
        )
        if action == "send"
        else ("What closure would you like?" if locale == "en" else "Какую застёжку вы хотите?")
    )
    request = command(
        ctx, action=action, option_id=q["options"][0]["id"] if action == "send" else None
    )
    response = submit(ctx, request)
    assert response.status_code == 201, response.json()
    body, after = response.json(), revision(ctx)
    assert body["reply"]["origin"] == "fallback" and body["question"] is None
    if action == "send":
        assert body["outcome"] == "APPLIED"
        assert after.design.construction.earring.back_or_closure.value == "screw_back"
        assert after.design.jewelry_type == before.design.jewelry_type
    else:
        assert body["outcome"] == "SKIPPED" and after == before
    assert read(ctx).json() == body and submit(ctx, request).json() == body
    with client_for(ctx.engine, ctx.config, None) as (client, _):
        assert read(SimpleNamespace(client=client, sid=ctx.sid, oid=ctx.oid)).json() == body
    trace(
        "outcome_truth_reply",
        request=request,
        response=body,
        before=before,
        after=after,
        rejected_draft=ctx.model.answer.bad_reply,
    )
