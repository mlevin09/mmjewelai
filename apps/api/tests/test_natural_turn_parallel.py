"""Real primary+Parser parallelism and contradicted-gemstone tests."""

import json

import pytest
from test_first_turn import EN, RU
from test_natural_turn import Model, get, post, prepare, real_client
from test_professional_knowledge_http import real_config as real_config


def test_primary_interpreter_and_parser_run_independently_in_parallel(
    engine, real_config, monkeypatch
):
    from threading import Event

    from jewelai_api import natural_turn

    started, interpreted = Event(), Event()
    parse = natural_turn.parse_full_message

    def independent_parse(text, **kwargs):
        started.set()
        assert interpreted.wait(3), "Parser must not serialize the primary interpretation"
        return parse(text, **kwargs)

    model = Model()
    interpret = model.interpret

    def primary(context):
        assert started.wait(3), "Parser must start before waiting for model output"
        assert context.original_text == RU
        interpreted.set()
        return interpret(context)

    monkeypatch.setattr(natural_turn, "parse_full_message", independent_parse)
    model.interpret = primary
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, _, request = prepare(client, app, "ru", RU)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        assert get(client, sid, oid).json() == response.json()
        assert not legacy.calls


@pytest.mark.parametrize("locale,text", [("ru", RU), ("en", EN)])
def test_contradicted_gemstone_remains_uncommitted_through_reload(
    engine, real_config, locale, text
):
    model = Model()
    interpret = model.interpret

    def hallucinate(context):
        meaning = interpret(context)
        return meaning.model_copy(
            update={
                "changes": tuple(
                    c.model_copy(update={"value": "emerald"}) if c.target == "stone.material" else c
                    for c in meaning.changes
                )
            }
        )

    model.interpret = hallucinate
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, _, request = prepare(client, app, locale, text)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        decisions = body["evidence"]["arbitration"]
        assert decisions[3]["outcome"] == "CLARIFY"
        assert decisions[3]["reason"] == "interpreter_disagreement"
        assert "emerald" not in json.dumps(body["current_revision"])
        assert not legacy.calls
        assert post(client, sid, oid, request).json() == body
    with real_client(engine, real_config) as (client, _, _):
        assert get(client, sid, oid).json() == body
