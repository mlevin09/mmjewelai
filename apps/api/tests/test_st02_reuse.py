"""Bounded repeated ST-02 interaction; actual authenticated HTTP and local SQL."""

import json
from types import SimpleNamespace

import pytest
from test_st02_round import (
    admit,
    client_for,
    command,
    counts,
    read,
    revision,
    submit,
    trace,
)
from test_st02_round import (
    candidate as candidate,
)
from test_st02_round import (
    config as config,
)
from test_st02_round import (
    start as start,
)

from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal


def propose(ctx, target, value, *, disposition="selection", phrase=None, component="product"):
    """Untrusted model proposal; source/eligibility still validated by the real service."""
    previous = ctx.model.interpret

    def interpret(context):
        evidence = json.loads(context.semantic_evidence_json)
        if evidence.get("active_question") or evidence.get("admission"):
            return previous(context)
        return SemanticProposal(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="creation",
            changes=(
                SemanticChange(
                    proposal_id="new-context",
                    target=target,
                    value=value,
                    component=component,
                    disposition=disposition,
                    source_phrase=phrase or context.original_text,
                ),
            ),
        )

    ctx.model.interpret = interpret


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("index", [0, 1])
def test_closed_round_new_explicit_value_http(start, candidate, locale, index):
    ctx = start(locale, index)
    initial = admit(ctx)
    before = revision(ctx)
    skipped = submit(ctx, command(ctx, action="skip"))
    assert skipped.status_code == 201, skipped.json()
    finish_request = command(ctx, text="That's all" if locale == "en" else "Пока всё")
    finished = submit(ctx, finish_request)
    assert finished.status_code == 201, finished.json()
    assert finished.json()["question"] is None and revision(ctx) == before
    field = candidate.fields[index]
    value = field["options"][0]
    text = getattr(candidate.dictionary[value].canonical_terms, locale)
    propose(ctx, field["target"], value)
    request = command(ctx, text=text)
    count_before = counts(ctx)
    response = submit(ctx, request)
    assert response.status_code == 201, response.json()
    body, after = response.json(), revision(ctx)
    trace(
        "closed_new_value",
        initial=initial,
        finish=finished.json(),
        request=request,
        response=body,
        before=before,
        after=after,
    )
    assert body["outcome"] == "APPLIED", body
    assert body["state_changed"] and body["question"] is None
    assert any(
        d["target"] == field["target"] and d["value"] == value for d in body["saved_details"]
    )
    assert after.design.jewelry_type == before.design.jewelry_type
    assert counts(ctx) == {key: count + 1 for key, count in count_before.items()}
    assert read(ctx).json() == body and submit(ctx, request).json() == body
    assert submit(ctx, finish_request).json() == finished.json()
    with client_for(ctx.engine, ctx.config, None) as (client, _):
        assert read(SimpleNamespace(client=client, sid=ctx.sid, oid=ctx.oid)).json() == body


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("index", [0, 1])
def test_closed_round_fresh_question_answer_and_stale_id_http(start, candidate, locale, index):
    from jewelai_domain.models_v1_1 import DesignV1_1

    ctx = start(locale, index, protected=(locale == "en" and index == 0))
    admitted = admit(ctx)
    old_question = admitted["question"]
    before = revision(ctx)
    closing = (
        command(ctx, action="skip")
        if index == 0
        else command(ctx, text="I don't know" if locale == "en" else "Не знаю")
    )
    closed = submit(ctx, closing)
    assert closed.status_code == 201 and closed.json()["question"] is None
    field = candidate.fields[index]
    text = (
        (
            "I want to decide the closure now."
            if index == 0
            else "How should it attach to the chain?"
        )
        if locale == "en"
        else ("Хочу выбрать застёжку." if index == 0 else "Как она должна крепиться к цепочке?")
    )
    propose(ctx, field["target"], "unresolved", disposition="question")
    request = command(ctx, text=text)
    assert request["question_id"] is None
    response = submit(ctx, request)
    assert response.status_code == 201, response.json()
    opened = response.json()
    question = opened["question"]
    assert question and question["target"] == field["target"], opened
    assert question["id"] != old_question["id"]
    assert question["origin"] == "model" and opened["reply"]["text"] == question["text"]
    assert opened["outcome"] == "NO_CHANGE" and not opened["state_changed"]
    assert revision(ctx) == before and opened["revision_id"] == admitted["revision_id"]
    assert read(ctx).json() == opened and submit(ctx, request).json() == opened
    with client_for(ctx.engine, ctx.config, None) as (client, _):
        assert read(SimpleNamespace(client=client, sid=ctx.sid, oid=ctx.oid)).json() == opened
    count_before = counts(ctx)
    stale = command(ctx, option_id=question["options"][0]["id"], question_id=old_question["id"])
    assert submit(ctx, stale).status_code == 409
    assert counts(ctx) == count_before and revision(ctx) == before
    answer_request = command(ctx, option_id=question["options"][0]["id"])
    answered = submit(ctx, answer_request)
    assert answered.status_code == 201, answered.json()
    body, after = answered.json(), revision(ctx)
    assert body["outcome"] == "APPLIED" and body["question"] is None
    expected = DesignV1_1.model_validate(before.design.model_dump()).model_dump(mode="json")
    actual = after.design.model_dump(mode="json")
    expected_parent, actual_parent = expected, actual
    path = field["target"].split(".")
    for part in path[:-1]:
        expected_parent, actual_parent = expected_parent[part], actual_parent[part]
    expected_parent[path[-1]] = actual_parent[path[-1]]
    assert expected == actual  # Every preexisting fact, flag and provenance survives.
    finish = submit(
        ctx, command(ctx, text="Thanks, that's all" if locale == "en" else "Спасибо, пока всё")
    )
    assert finish.status_code == 201 and finish.json()["question"] is None
    assert revision(ctx) == after
    assert submit(ctx, request).json() == opened  # Old response retains its historical revision.
    trace(
        "fresh_context_question",
        closing=closed.json(),
        input=request,
        question=opened,
        stale_request=stale,
        answer_request=answer_request,
        response=body,
        before=before,
        after=after,
        finish=finish.json(),
    )


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_closed_round_rejected_new_inputs_never_write_http(start, candidate, locale):
    ctx = start(locale)
    initial = admit(ctx)
    assert submit(ctx, command(ctx, action="skip")).status_code == 201
    before = revision(ctx)
    field = candidate.fields[0]
    propose(
        ctx,
        field["target"],
        "screw_back",
        phrase="screw backs" if locale == "en" else "винтовая застёжка",
    )
    inputs = (
        ["not screw backs", "screw backs or friction backs", "magnetic backs"]
        if locale == "en"
        else ["не винтовая застёжка", "винтовая застёжка или пусеты", "магнитная застёжка"]
    )
    for text in inputs:
        request = command(ctx, text=text)
        response = submit(ctx, request)
        assert response.status_code == 201, response.json()
        assert response.json()["outcome"] == "CLARIFY"
        assert response.json()["question"] is None and not response.json()["state_changed"]
        assert revision(ctx) == before
        trace(
            "new_context_no_write",
            request=request,
            response=response.json(),
            before=before,
            after=revision(ctx),
        )
    # A retired option is not a new explicit human choice without its active question.
    response = submit(ctx, command(ctx, option_id=initial["question"]["options"][0]["id"]))
    assert response.status_code == 201 and response.json()["outcome"] == "CLARIFY"
    assert revision(ctx) == before
    # Inapplicable existing field and wrong component cannot acquire write authority.
    propose(ctx, candidate.fields[1]["target"], "bail")
    response = submit(ctx, command(ctx, text="bail" if locale == "en" else "ушко"))
    assert response.status_code == 201 and not response.json()["state_changed"]
    assert revision(ctx) == before
    assert read(ctx).json() == response.json()


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_closed_round_does_not_change_known_field_http(start, candidate, locale):
    ctx = start(locale, explicit=True)
    body = admit(ctx)
    assert body["question"] is None and body["outcome"] == "APPLIED"
    before = revision(ctx)
    field = candidate.fields[0]
    propose(ctx, field["target"], "friction_back")
    request = command(
        ctx, text=getattr(candidate.dictionary["friction_back"].canonical_terms, locale)
    )
    result = submit(ctx, request)
    assert result.status_code == 201 and result.json()["outcome"] == "CLARIFY"
    assert revision(ctx) == before and result.json()["question"] is None
    propose(ctx, field["target"], "unresolved", disposition="question")
    result = submit(
        ctx, command(ctx, text="Which closure?" if locale == "en" else "Какая застёжка?")
    )
    assert result.status_code == 201 and result.json()["question"] is None
    assert revision(ctx) == before


@pytest.mark.parametrize("provider", ["qwen", "openai"])
def test_reuse_adapter_reads_new_source_and_governed_field_data(start, provider, monkeypatch):
    import httpx
    from test_conversation_qwen import answer
    from test_conversation_qwen import config as qwen_config

    from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
    from jewelai_api.conversation_qwen import QwenConversationAdapter

    ctx = start()
    admit(ctx)
    assert submit(ctx, command(ctx, action="skip")).status_code == 201
    seen = []

    def respond(request):
        payload = json.loads(request.content)
        data = json.loads(payload["messages"][1]["content"])
        info = data["clarification_round"]
        seen.append(dict(system=payload["messages"][0]["content"], data=data))
        if info["outcome"] == "APPLIED":
            result = {"text": "Your choice of screw backs is saved."}
        else:
            assert info["active_question"] is None and not info["admission"]
            assert info["reuse_version"] == "jewelai.st02.reuse/1.0.0"
            assert data["original_text"] == "screw backs"
            assert "NEW explicitly stated" in payload["messages"][0]["content"]
            field = next(
                f
                for f in info["field_data"]
                if any(o["value"] == "screw_back" for o in f["options"])
            )
            result = dict(
                intent="creation",
                changes=[
                    dict(
                        target=field["target"],
                        value="screw_back",
                        component=field["components"][0],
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

    with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
        if provider == "openai":
            monkeypatch.setenv("OPENAI_API_KEY", "synthetic-no-network-key")
            adapter = OpenAIConversationAdapter(
                OpenAIConversationConfig(profile_id="test-openai", model="gpt-4o-mini-2024-07-18"),
                client=transport,
            )
        else:
            adapter = QwenConversationAdapter(qwen_config(), client=transport)
        ctx.model.transport_model, ctx.model.config = adapter, adapter.config
        request = command(ctx, text="screw backs")
        response = submit(ctx, request)
        assert response.status_code == 201, response.json()
        assert response.json()["outcome"] == "APPLIED"
        assert response.json()["reply"]["origin"] == "model" and len(seen) == 2
        assert submit(ctx, request).json() == response.json() and len(seen) == 2
        trace(
            "reuse_actual_adapter_mock_transport",
            provider=provider,
            wire=seen,
            response=response.json(),
            state=revision(ctx),
        )
