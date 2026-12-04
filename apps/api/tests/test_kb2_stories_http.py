"""Real authenticated SQLite ST01→ST02 HTTP; injected model is local evidence only."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import ROOT
from kb2_http_support import (
    ModelDouble,
    client_for,
    command,
    counts,
    prepare,
    read,
    revision,
    submit,
)
from kb2_http_support import post as first_post
from kb2_story_fixtures import publish_story_fixture

from jewelai_api.clarification_policy import Candidate
from jewelai_api.conversation_model import UntrustedConversationDraft
from jewelai_api.natural_turn import REPLY_VERSION
from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2
from jewelai_api.settings import PromptEnrichmentRuntimeConfig


class StoryModel(ModelDouble):
    def interpret(self, context):
        if (
            json.loads(context.turn_binding_json).get("contract_version")
            != "jewelai.us01.first-turn/3.0.0"
        ):
            return super().interpret(context)
        raw = context.original_text
        ru = context.locale == "ru"
        changes = []
        for target, value, quote, component in (
            (
                "jewelry_type",
                "earrings" if ("earrings" in raw or "серьги" in raw) else "pendant",
                "серьги"
                if "серьги" in raw
                else "подвеска"
                if ru
                else "earrings"
                if "earrings" in raw
                else "pendant",
                "product",
            ),
            ("metal.material", "gold", "золота" if ru else "gold", "product_body"),
            ("metal.color", "white", "белого" if ru else "white", "product_body"),
        ):
            changes.append(
                SemanticChangeV2(
                    proposal_id=f"p{len(changes)}",
                    target=target,
                    value=value,
                    source_phrase=quote,
                    component=component,
                    disposition="selection",
                )
            )
        if self.target:
            changes.append(
                SemanticChangeV2(
                    proposal_id="detail",
                    target=self.target,
                    value=self.explicit or "unresolved",
                    source_phrase=self.phrase,
                    component="product",
                    disposition="selection" if self.explicit else "uncertain",
                )
            )
        return SemanticProposalV2(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="creation",
            changes=tuple(changes),
        )

    def draft_reply(self, context):
        if "outcome" in json.loads(context.semantic_evidence_json):
            draft = super().draft_reply(context)
            return UntrustedConversationDraft(
                text=draft.text,
                provider=self.config.provider,
                model=self.config.model,
                prompt_version=draft.prompt_version,
            )
        return UntrustedConversationDraft(
            text="Сохранены принятые детали."
            if context.locale == "ru"
            else "The accepted details were saved.",
            provider=self.config.provider,
            model=self.config.model,
            prompt_version=REPLY_VERSION,
        )


def start(client, app, engine, locale, index, model, *, explicit=False, relevant=True):
    candidate = Candidate.load(ROOT)
    field = candidate.fields[index]
    if index == 0:
        phrase = (
            ("винтовыми застёжками" if locale == "ru" else "screw backs")
            if explicit
            else ("легко надевать" if locale == "ru" else "easy to put on")
        )
        raw = (
            (
                f"Хочу серьги из белого золота с {phrase}."
                if explicit
                else f"Хочу серьги из белого золота, которые {phrase}."
            )
            if locale == "ru"
            else f"I want white gold earrings {'with' if explicit else 'that are'} {phrase}."
        )
        if explicit:
            raw += " На этом пока всё." if locale == "ru" else " That's all for now."
    else:
        phrase = (
            "как крепиться к цепочке" if locale == "ru" else "how it should attach to the chain"
        )
        raw = (
            "Хочу подвеска из белого золота. Не решил, " + phrase + "."
            if locale == "ru"
            else "I want a white gold pendant. I haven't decided " + phrase + "."
        )
    if not relevant:
        raw = (
            "Хочу серьги из белого золота. На этом пока всё."
            if locale == "ru"
            else "I want white gold earrings. That's all for now."
        )
    model.target = field["target"] if relevant else None
    model.phrase = phrase
    model.explicit = "screw_back" if explicit else None
    sid, oid, before, request = prepare(client, app, locale, raw)
    response = first_post(client, sid, oid, request)
    assert response.status_code == 201, response.text
    assert response.json()["delivered_reply"]["origin"] == "model"
    return SimpleNamespace(
        client=client,
        app=app,
        engine=engine,
        sid=sid,
        oid=oid,
        model=model,
        candidate=candidate,
        field=field,
        first=response.json(),
        before=before,
    )


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("index", [0, 1])
def test_kb2_first_turn_answer_skip_conflict_reload(engine, locale, index):
    publish_story_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = StoryModel(candidate)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (
        client,
        app,
    ):
        ctx = start(client, app, engine, locale, index, model)
        before = revision(ctx)
        view = read(ctx)
        assert view.status_code == 200, view.text
        assert view.json()["question"]["target"] == ctx.field["target"]
        assert counts(ctx)["message"] == 1
        admitted = submit(ctx, command(ctx, action="admit"))
        assert admitted.status_code == 201, admitted.text
        assert admitted.json()["question"]["origin"] == "model"
        option = admitted.json()["question"]["options"][0]
        draft = command(ctx, option_id=option["id"])
        assert revision(ctx) == before
        accepted = submit(ctx, draft)
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["outcome"] == "APPLIED"
        assert accepted.json()["question"] is None
        assert accepted.json()["reply"]["origin"] == "model"
        assert counts(ctx)["message"] == 2
        replay = submit(ctx, draft)
        assert replay.status_code == 200 and replay.json() == accepted.json()
        assert revision(ctx).design.metal == before.design.metal
        assert revision(ctx).design.stone_groups == before.design.stone_groups
        sid, oid = ctx.sid, ctx.oid
        retained = accepted.json()
        print(
            "KB2_STORY_HTTP_EVIDENCE",
            json.dumps(
                dict(
                    locale=locale,
                    index=index,
                    first=ctx.first,
                    before=before.model_dump(mode="json"),
                    admission=admitted.json(),
                    request=draft,
                    response=retained,
                    after=revision(ctx).model_dump(mode="json"),
                ),
                ensure_ascii=False,
            ),
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, app):
        response = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/clarification-round",
            headers={"X-Organization-ID": str(oid)},
        )
        assert response.status_code == 200, response.text
        assert response.json() == retained


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_skip_unknown_conflict_typed_equivalence_and_same_product_no_question(engine, locale):
    publish_story_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = StoryModel(candidate)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        for mode in ("skip", "unknown", "conflict", "typed", "no_followup", "specified"):
            ctx = start(
                client,
                app,
                engine,
                locale,
                0,
                model,
                explicit=mode == "specified",
                relevant=mode != "no_followup",
            )
            admitted = submit(ctx, command(ctx, action="admit"))
            assert admitted.status_code == 201, admitted.text
            before = revision(ctx)
            view = admitted.json()
            if mode in {"no_followup", "specified"}:
                assert view["question"] is None
                saved = {v["target"]: v["value"] for v in view["saved_details"]}
                assert saved.get(ctx.field["target"]) == (
                    "screw_back" if mode == "specified" else None
                )
                print(
                    "KB2_STORY_VARIANT",
                    json.dumps(
                        dict(locale=locale, mode=mode, first=ctx.first, admission=view),
                        ensure_ascii=False,
                    ),
                )
                continue
            old_id = view["question"]["id"]
            if mode == "skip":
                request = command(ctx, action="skip")
            elif mode == "unknown":
                request = command(ctx, text="Не знаю" if locale == "ru" else "I don't know")
            elif mode == "conflict":
                request = command(
                    ctx,
                    text=view["question"]["options"][1]["label"],
                    option_id=view["question"]["options"][0]["id"],
                )
            else:
                request = command(ctx, text=view["question"]["options"][0]["label"])
            response = submit(ctx, request)
            assert response.status_code == 201, response.text
            result = response.json()
            assert result["reply"]["origin"] == "model"
            assert result["action_blockers"] == [] and result["can_continue"]
            if mode == "typed":
                assert result["outcome"] == "APPLIED"
                assert {d["target"]: d["value"] for d in result["saved_details"]}[
                    ctx.field["target"]
                ] == "screw_back"
            else:
                assert revision(ctx) == before
                assert (
                    result["outcome"]
                    == {"skip": "SKIPPED", "unknown": "UNKNOWN", "conflict": "CLARIFY"}[mode]
                )
            if mode in {"skip", "unknown"}:
                assert result["question"] is None
                stale = submit(ctx, command(ctx, text="screw backs", question_id=old_id))
                assert stale.status_code == 409, stale.text
                thanks = submit(
                    ctx,
                    command(
                        ctx,
                        text="Спасибо, пока всё."
                        if locale == "ru"
                        else "Thanks, that's all for now.",
                    ),
                )
                assert thanks.status_code == 201, thanks.text
                assert thanks.json()["question"] is None
                assert revision(ctx) == before
            if mode == "conflict":
                bad = submit(ctx, command(ctx, option_id="not-approved"))
                assert bad.status_code in {400, 409, 422} or bad.json()["outcome"] == "CLARIFY"
                assert revision(ctx) == before
            print(
                "KB2_STORY_VARIANT",
                json.dumps(
                    dict(
                        locale=locale,
                        mode=mode,
                        first=ctx.first,
                        before=before.model_dump(mode="json"),
                        request=request,
                        response=result,
                        after=revision(ctx).model_dump(mode="json"),
                    ),
                    ensure_ascii=False,
                ),
            )


def test_kb2_pending_delivery_retry_and_atomic_failure(engine, monkeypatch):
    from jewelai_persistence import clarification_rounds as storage
    from sqlalchemy.exc import OperationalError

    publish_story_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = StoryModel(candidate)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        assert submit(ctx, command(ctx, action="admit")).status_code == 201
        before = revision(ctx)
        before_counts = counts(ctx)
        request = command(ctx, option_id=read(ctx).json()["question"]["options"][0]["id"])
        original = storage.deliver

        def fail(*args, **kwargs):
            raise OperationalError("synthetic delivery fault", {}, Exception("test"))

        monkeypatch.setattr(storage, "deliver", fail)
        pending = submit(ctx, request)
        assert pending.status_code == 202, pending.text
        after = revision(ctx)
        assert after != before
        assert counts(ctx)["message"] == before_counts["message"] + 1
        sid, oid = ctx.sid, ctx.oid
        monkeypatch.setattr(storage, "deliver", original)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), StoryModel(candidate)) as (
        client,
        app,
    ):
        url = f"/v1/sessions/{sid}/prompt-enrichment/clarification-round"
        headers = {"X-Organization-ID": str(oid)}
        view = client.get(url, headers=headers)
        assert view.status_code == 200, view.text
        assert (
            view.json()["delivery_status"] == "pending"
            and view.json()["request_id"] == request["request_id"]
        )
        recovered = client.post(
            url,
            headers=headers,
            json=dict(
                schema_version="1.0.0", action="retry_delivery", request_id=request["request_id"]
            ),
        )
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["delivery_status"] == "delivered"
        assert (
            app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid) == after
        )
        print(
            "KB2_PENDING_EVIDENCE",
            json.dumps(
                dict(request=request, pending=pending.json(), recovered=recovered.json()),
                ensure_ascii=False,
            ),
        )


@pytest.mark.parametrize("failure", ["knowledge_unavailable", "verification_fault"])
def test_kb2_first_turn_failure_is_atomic_no_fallback_or_provider_authority(
    engine, monkeypatch, failure
):
    from jewelai_persistence import create_session_factory
    from jewelai_persistence.models import (
        InitialConversationTurnRow,
        MessageRow,
        SpecificationRevisionRow,
    )
    from sqlalchemy import func, select

    import jewelai_api.natural_turn as natural
    from jewelai_api.first_turn_knowledge import FirstTurnKnowledge

    publish_story_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = StoryModel(candidate)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, before, request = prepare(client, app, "en", "I want white gold earrings.")

        def snapshot():
            with create_session_factory(engine)() as db:
                return {
                    table.__tablename__: db.scalar(
                        select(func.count()).select_from(table).where(table.session_id == sid)
                    )
                    for table in (MessageRow, InitialConversationTurnRow, SpecificationRevisionRow)
                }

        original = snapshot()
        if failure == "knowledge_unavailable":
            current = app.state.prompt_enrichment_service.first_turn_knowledge
            app.state.prompt_enrichment_service.first_turn_knowledge = FirstTurnKnowledge(
                current.api, "not-a-published-release"
            )
        else:

            def reject(*args, **kwargs):
                raise ValueError("synthetic final source verification fault")

            monkeypatch.setattr(natural, "read", reject)
        response = first_post(client, sid, oid, request)
        assert response.status_code in {409, 422, 500, 503}, response.text
        assert snapshot() == original
        assert (
            app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid) == before
        )
        if failure == "knowledge_unavailable":
            assert not model.calls
        print(
            "KB2_ATOMIC_FAILURE_EVIDENCE",
            json.dumps(
                dict(
                    failure=failure,
                    status=response.status_code,
                    response=response.json(),
                    before_counts=original,
                    after_counts=snapshot(),
                ),
                ensure_ascii=False,
            ),
        )


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_skip_finish_new_context_and_old_question_stays_stale(engine, locale):
    from test_st02_reuse import propose

    publish_story_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = StoryModel(candidate)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, locale, 0, model)
        before = revision(ctx)
        admitted = submit(ctx, command(ctx, action="admit")).json()
        old_question = admitted["question"]
        assert submit(ctx, command(ctx, action="skip")).status_code == 201
        finish = submit(ctx, command(ctx, text="That's all" if locale == "en" else "Пока всё"))
        assert finish.status_code == 201 and finish.json()["question"] is None
        assert revision(ctx) == before
        propose(ctx, ctx.field["target"], "unresolved", disposition="question")
        request = command(
            ctx,
            text="I want to decide the closure now."
            if locale == "en"
            else "Хочу выбрать застёжку.",
        )
        opened = submit(ctx, request)
        assert opened.status_code == 201, opened.text
        question = opened.json()["question"]
        assert question and question["id"] != old_question["id"]
        assert question["origin"] == "model" and revision(ctx) == before
        stale = command(ctx, question_id=old_question["id"], option_id=question["options"][0]["id"])
        assert submit(ctx, stale).status_code == 409
        answer = submit(ctx, command(ctx, option_id=question["options"][0]["id"]))
        assert answer.status_code == 201 and answer.json()["outcome"] == "APPLIED"
        assert answer.json()["question"] is None
        assert submit(ctx, request).json() == opened.json()
        sid, oid, retained = ctx.sid, ctx.oid, answer.json()
        print(
            "KB2_REUSE_EVIDENCE",
            json.dumps(
                dict(locale=locale, finish=finish.json(), opened=opened.json(), answer=retained),
                ensure_ascii=False,
            ),
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        assert read(SimpleNamespace(client=client, sid=sid, oid=oid)).json() == retained


def test_kb2_scope_cas_replay_and_rehashed_source_tamper(engine):
    from jewelai_domain.clarification_state import evidence_hash
    from jewelai_persistence import create_session_factory
    from jewelai_persistence.models import InitialConversationTurnRow
    from sqlalchemy import select

    publish_story_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        q = submit(ctx, command(ctx, action="admit")).json()["question"]
        request = command(ctx, option_id=q["options"][0]["id"])
        result = submit(ctx, request)
        assert result.status_code == 201, result.text
        after, total = revision(ctx), counts(ctx)
        assert submit(ctx, request).json() == result.json()
        assert submit(ctx, dict(request, text="different")).status_code == 409
        assert submit(ctx, dict(request, request_id=str(uuid4()))).status_code == 409
        path = f"/v1/sessions/{ctx.sid}/prompt-enrichment/clarification-round"
        assert client.get(path, headers={"X-Organization-ID": str(uuid4())}).status_code in {
            403,
            404,
        }
        client.headers.pop("Authorization")
        assert read(ctx).status_code == 401
        client.headers["Authorization"] = "Bearer test-owner-a"
        assert revision(ctx) == after and counts(ctx) == total
        with create_session_factory(engine).begin() as db:
            row = db.scalar(
                select(InitialConversationTurnRow).where(
                    InitialConversationTurnRow.session_id == ctx.sid
                )
            )
            payload = json.loads(json.dumps(row.input_payload))
            payload["candidate_outcomes"][0]["normalized_value"] = "ring"
            row.input_payload, row.input_hash = payload, evidence_hash(payload)
        response = read(ctx)
        assert response.status_code == 500, response.text
        assert revision(ctx) == after and counts(ctx) == total
        print(
            "KB2_TENANT_CAS_TAMPER_EVIDENCE",
            json.dumps(
                dict(response=response.json(), before_counts=total, after_counts=counts(ctx))
            ),
        )


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_unreviewed_recognition_guards_question_and_saved_reply_http(engine, locale):
    publish_story_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, locale, 0, model)
        before = revision(ctx)
        model.answer.bad_reply = (
            "Your silver earrings look great. What closure would you like?"
            if locale == "en"
            else "Серебро выглядит хорошо. Какую застёжку вы хотите?"
        )
        admitted = submit(ctx, command(ctx, action="admit"))
        assert admitted.status_code == 201, admitted.text
        q = admitted.json()["question"]
        assert q["origin"] == "policy" and admitted.json()["reply"]["origin"] == "fallback"
        assert revision(ctx) == before
        model.answer.bad_reply = (
            "Your silver earrings now have screw backs saved."
            if locale == "en"
            else "Серебро и винтовая застёжка сохранены."
        )
        accepted = submit(ctx, command(ctx, option_id=q["options"][0]["id"]))
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["outcome"] == "APPLIED"
        assert accepted.json()["reply"]["origin"] == "fallback"
        assert model.answer.bad_reply not in json.dumps(accepted.json(), ensure_ascii=False)
        assert revision(ctx).design.metal == before.design.metal
        assert read(ctx).json() == accepted.json()
        sid, oid, retained = ctx.sid, ctx.oid, accepted.json()
        print(
            "KB2_REPLY_GUARD_HTTP_EVIDENCE",
            json.dumps(
                dict(locale=locale, question=admitted.json(), reply=retained), ensure_ascii=False
            ),
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        assert read(SimpleNamespace(client=client, sid=sid, oid=oid)).json() == retained
