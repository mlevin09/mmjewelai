"""Narrow admission wire guidance; mocked transport is not live-model acceptance."""

import ast
import json
import subprocess
from copy import deepcopy
from types import MethodType

import httpx
import pytest
from jewelai_domain.models_v1_1 import validate_design_revision
from jewelai_persistence import create_session_factory
from jewelai_persistence.models import ClarificationRoundTurnRow
from sqlalchemy import select
from test_conversation_qwen import answer
from test_st02_round import ROOT, admit, read, revision, submit, trace
from test_st02_round import candidate as candidate
from test_st02_round import config as config
from test_st02_round import start as start

from jewelai_api import clarification_round
from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal

PARENT = "9401affa0d4a89da198ead2890011535eb02d658"


@pytest.mark.parametrize(
    "locale,index,quote",
    [("en", 0, "easy to put on"), ("ru", 1, "как она должна крепиться к цепочке")],
)
def test_admission_relevance_wire_http(start, locale, index, quote, monkeypatch):
    ctx = start(locale, index)
    before = revision(ctx)
    field = ctx.candidate.fields[index]
    seen = []

    def respond(request):
        payload = json.loads(request.content)
        data = json.loads(payload["messages"][1]["content"])
        evidence = data["clarification_round"]
        seen.append(payload)
        if evidence["admission"]:
            assert data["original_text"] == ctx.request["original_text"]
            active = next(f for f in evidence["field_data"] if f["target"] == field["target"])
            # Transport double exposes the missing-guidance boundary; no raw-text fallback.
            guided = active.get("relevance_terms") == field["relevance_terms"][locale]
            if guided:
                assert active["applies_when"] == field["applies_when"]
                assert active["eligible_missing"] is True
                assert 'value "unresolved"' in payload["messages"][0]["content"]
                assert "creation, information, greeting" in payload["messages"][0]["content"]
                assert "source_phrase" in payload["messages"][0]["content"]
            result = dict(
                intent="creation",
                changes=[
                    dict(
                        target=field["target"],
                        component=field["components"][0],
                        value="unresolved",
                        disposition="uncertain",
                        source_phrase=quote,
                    )
                ]
                if guided
                else [],
            )
        else:
            assert evidence["outcome"] == "QUESTION"
            # Retained delivery context keeps the historical target/component/options shape.
            assert all(
                set(f) == {"target", "components", "options"} for f in evidence["field_data"]
            )
            result = dict(text=field["question"][locale])
        return httpx.Response(200, json=answer(result, model="gpt-4o-mini-2024-07-18"))

    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-no-network-key")
    with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
        adapter = OpenAIConversationAdapter(
            OpenAIConversationConfig(profile_id="test-openai", model="gpt-4o-mini-2024-07-18"),
            client=transport,
        )
        ctx.model.transport_model, ctx.model.config = adapter, adapter.config
        response = admit(ctx)
        assert response["question"] is not None, response
        assert response["question"]["target"] == field["target"]
        assert response["question"]["origin"] == response["reply"]["origin"] == "model"
        assert response["outcome"] == "NO_CHANGE" and not response["state_changed"]
        assert revision(ctx) == before
        assert read(ctx).json() == response
        assert len(seen) == 2
        trace(
            "admission_guidance", wire=seen, response=response, before=before, after=revision(ctx)
        )


def test_admission_omission_and_source_guards(candidate):
    raw = json.loads(
        (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
    )
    raw["schema_version"] = "1.1.0"
    raw["design"]["jewelry_type"] = dict(
        availability="value",
        origin="explicit",
        value="earrings",
        confirmed=False,
        locked=False,
        source=raw["event"]["source"],
    )
    state = validate_design_revision(raw)
    before = state.model_dump(mode="json")
    text = "I want white gold earrings that are easy to put on."
    target = candidate.fields[0]["target"]
    variants = [
        (),
        (
            SemanticChange(
                proposal_id="wrong_field",
                target=candidate.fields[1]["target"],
                value="unresolved",
                component="product",
                disposition="uncertain",
                source_phrase="put on",
            ),
        ),
        (
            SemanticChange(
                proposal_id="unanchored",
                target=target,
                value="unresolved",
                component="product",
                disposition="question",
                source_phrase="not present",
            ),
        ),
        (
            SemanticChange(
                proposal_id="rejected",
                target=target,
                value="screw_back",
                component="product",
                disposition="rejected",
                source_phrase="put on",
            ),
        ),
    ]
    for changes in variants:
        meaning = SemanticProposal(
            based_on_revision=state.revision_id, intent="creation", changes=changes
        )
        assert candidate.select(state, meaning, text, "en") is None
    assert state.model_dump(mode="json") == before


@pytest.mark.parametrize("explicit", [False, True])
def test_known_no_followup_and_legacy_receipt(start, explicit, monkeypatch):
    ctx = start(explicit=explicit, relevant=explicit)
    before = revision(ctx)
    # Execute the real parent's admission method through the real route, then read/replay
    # with the new method. No fabricated receipt or direct insertion is used.
    source = subprocess.check_output(
        ["git", "show", PARENT + ":apps/api/src/jewelai_api/clarification_round.py"],
        cwd=ROOT,
        text=True,
    )
    tree = ast.parse(source)
    method = next(
        m
        for n in tree.body
        if isinstance(n, ast.ClassDef) and n.name == "ClarificationRounds"
        for m in n.body
        if isinstance(m, ast.FunctionDef) and m.name == "post"
    )
    namespace = dict(vars(clarification_round))
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), "retained-parent-post", "exec"),
        namespace,
    )
    service = ctx.app.state.clarification_rounds
    new_post = service.post
    monkeypatch.setattr(service, "post", MethodType(namespace["post"], service))
    from test_st02_round import command

    request = command(ctx, action="admit")
    result = submit(ctx, request)
    assert result.status_code == 201, result.json()
    body = result.json()
    assert body["question"] is None
    assert body["outcome"] == ("APPLIED" if explicit else "NO_CHANGE")
    if explicit:
        assert revision(ctx).design.construction.earring.back_or_closure.value == "screw_back"
    else:
        assert revision(ctx) == before
    factory = create_session_factory(ctx.engine)

    def retained():
        with factory() as db:
            row = db.scalar(
                select(ClarificationRoundTurnRow).where(
                    ClarificationRoundTurnRow.session_id == ctx.sid
                )
            )
            return deepcopy(
                (row.payload, row.payload_hash, row.delivery_payload, row.delivery_hash)
            )

    evidence = retained()
    monkeypatch.setattr(service, "post", new_post)
    calls = len(ctx.model.answer.calls)
    assert read(ctx).json() == body and submit(ctx, request).json() == body
    assert retained() == evidence and len(ctx.model.answer.calls) == calls
    trace("legacy_admission_unchanged", explicit=explicit, response=body, retained=evidence)

    # The new interpretation-only context must also preserve these current outcomes.
    current = start(explicit=explicit, relevant=explicit)
    current_before = revision(current)
    contexts = []
    native_interpret = current.model.interpret

    def interpret(context):
        contexts.append(context)
        return native_interpret(context)

    monkeypatch.setattr(current.model, "interpret", interpret)
    current_body = admit(current)
    assert current_body["outcome"] == body["outcome"]
    assert current_body["question"] is None
    assert all("relevance_terms" in f for f in json.loads(contexts[0].safe_reply_options_json))
    if explicit:
        assert revision(current).design.construction.earring.back_or_closure.value == "screw_back"
    else:
        assert revision(current) == current_before and not current_body["state_changed"]
    trace(
        "current_known_no_followup",
        explicit=explicit,
        response=current_body,
        before=current_before,
        after=revision(current),
    )
