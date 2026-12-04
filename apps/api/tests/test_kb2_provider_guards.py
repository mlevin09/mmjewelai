"""Current KB2 provider boundary; historical configuration matrices stay unchanged.

MockTransport is local protocol evidence, never real provider acceptance.
"""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from conftest import ROOT
from test_kb2_source_guards import parent

from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from jewelai_api.conversation_qwen import (
    ConversationProviderError,
    QwenConversationAdapter,
    QwenConversationConfig,
)
from jewelai_api.middleware import JsonLogFormatter, configure_json_logger
from jewelai_api.natural_turn import NaturalTurnRequest, _context


@pytest.fixture(scope="module")
def runtime(tmp_path_factory):
    from first_turn_kb_fixtures import PIN
    from jewelai_domain.clarification_state import evidence_hash
    from jewelai_domain.dictionary import load_domain_dictionary
    from jewelai_persistence import Base, create_database_engine
    from jewelai_persistence.knowledge_kb import KnowledgeApi
    from jewelai_persistence.models import SpecificationRevisionRow
    from kb2_story_fixtures import publish_story_fixture
    from sqlalchemy import func, select

    from jewelai_api.first_turn_knowledge import FirstTurnKnowledge
    from jewelai_api.kb2_runtime import Kb2Runtime

    # Pure provider guards share one immutable published lexical source. Each
    # context still has its own request/message/revision. Real HTTP below uses
    # separate per-test engines; no session or State is shared between journeys.
    database = tmp_path_factory.mktemp("kb2-provider-source") / "source.sqlite"
    engine = create_database_engine("sqlite+pysqlite:///" + str(database))
    Base.metadata.create_all(engine)
    factory = publish_story_fixture(engine)
    api = KnowledgeApi(factory, "semantic_orchestrator")
    before = evidence_hash(api.read_terminology(PIN))
    try:
        yield Kb2Runtime.load(
            FirstTurnKnowledge(api, PIN),
            load_domain_dictionary(ROOT / "data/dictionary/v1.0.0.json"),
        )
        assert evidence_hash(api.read_terminology(PIN)) == before
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(SpecificationRevisionRow)) == 0
    finally:
        engine.dispose()


@pytest.fixture
def context_inputs(runtime):
    return dict(runtime=runtime, committed_revision=parent())


def build_conversation_context(*, runtime, committed_revision, original_text, locale):
    return _context(
        SimpleNamespace(locale=locale, role_id="RR-C25"),
        uuid4(),
        NaturalTurnRequest(
            schema_version="2.0.0",
            turn_id=uuid4(),
            expected_revision_id=committed_revision.revision_id,
            original_text=original_text,
        ),
        committed_revision,
        runtime,
    )


def answer(payload, *, finish="stop", model="qwen3-1.7b-q4_k_m"):
    return {
        "model": model,
        "choices": [
            {
                "finish_reason": finish,
                "message": {"content": json.dumps(payload, ensure_ascii=False)},
            }
        ],
    }


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_pending_reply_retains_runtime_identity_across_reload(engine, monkeypatch, locale):
    from kb2_http_support import client_for, get, post, prepare
    from kb2_story_fixtures import publish_story_fixture
    from test_kb2_cutover_invariants import session_snapshot

    from jewelai_api.settings import PromptEnrichmentRuntimeConfig

    publish_story_fixture(engine)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-private-no-network")
    seen = {"a": [], "b": []}
    raw = "Хочу серьги." if locale == "ru" else "I want earrings."
    quote = "серьги" if locale == "ru" else "earrings"

    def adapter(key, model):
        def respond(request):
            data = json.loads(json.loads(request.content)["messages"][1]["content"])
            seen[key].append(data)
            if "candidate_outcomes" in data:
                value = {
                    "text": "Сохранены серьги." if locale == "ru" else "Your earrings are saved."
                }
            else:
                assert data["original_text"] == raw and "source_parse" not in data
                value = {
                    "intent": "creation",
                    "changes": [
                        {
                            "target": "jewelry_type",
                            "value": "earrings",
                            "component": "product",
                            "disposition": "selection",
                            "source_phrase": quote,
                        }
                    ],
                }
            if json.loads(request.content)["response_format"]["type"] == "json_schema":
                from jewelai_api.semantic_kb2 import SemanticChangeV2

                changes = []
                for index, change in enumerate(value["changes"]):
                    encoded = SemanticChangeV2(proposal_id=f"fixture_{index}", **change).model_dump(
                        mode="json", exclude={"proposal_id", "source"}
                    )
                    encoded["value_json"] = json.dumps(encoded.pop("value"))
                    changes.append(encoded)
                value = dict(value, changes=changes)
            return httpx.Response(200, json=answer(value, model=model))

        return OpenAIConversationAdapter(
            OpenAIConversationConfig(profile_id=key, model=model),
            client=httpx.Client(transport=httpx.MockTransport(respond)),
        )

    a = adapter("a", "gpt-4o-mini-2024-07-18")
    b = adapter("b", "gpt-4.1-mini-2025-04-14")
    with client_for(engine, PromptEnrichmentRuntimeConfig(), a) as (client, app):
        sid, oid, _, request = prepare(client, app, locale, raw)
        repo = app.state.prompt_enrichment_service.repository

        def unavailable(**kwargs):
            raise RuntimeError("Injected reply storage interruption after actual State commit")

        with monkeypatch.context() as patch:
            patch.setattr(repo, "commit_initial_conversation_reply", unavailable)
            failed = post(client, sid, oid, request)
            assert failed.status_code == 500, failed.text
        pending = get(client, sid, oid)
        assert pending.status_code == 200 and pending.json()["delivery_status"] == "pending"
        revision = repo.get_current_revision(sid, oid)
        assert revision.design.jewelry_type.value == "earrings"
        before = session_snapshot(engine, sid)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), b) as (client, _):
        wrong = post(client, sid, oid, request)
        assert wrong.status_code == 409, wrong.text
        assert session_snapshot(engine, sid) == before and not seen["b"]
    with client_for(engine, PromptEnrichmentRuntimeConfig(), a) as (client, app):
        delivered = post(client, sid, oid, request)
        assert delivered.status_code == 200, delivered.text
        assert delivered.json()["delivery_status"] == "delivered"
        assert delivered.json()["delivered_reply"]["origin"] == "model"
        assert (
            app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid)
            == revision
        )
        saved = session_snapshot(engine, sid)
        assert post(client, sid, oid, request).json() == delivered.json()
        assert session_snapshot(engine, sid) == saved
        assert len(seen["a"]) == 3  # Meaning once, failed storage reply, recovered reply.
    a.close()
    b.close()


@pytest.mark.parametrize("provider", ["openai", "qwen"])
def test_kb2_provider_rejects_untrusted_output_without_retry_or_state_authority(
    context_inputs, provider, monkeypatch, caplog
):
    """One changed wire boundary: identity, complete DTO, single call, no writes/leaks."""
    secret = "synthetic-private-never-log"
    if provider == "openai":
        monkeypatch.setenv("OPENAI_API_KEY", secret)
        config = OpenAIConversationConfig(profile_id="kb2-test", model="gpt-4o-mini-2024-07-18")
        adapter = OpenAIConversationAdapter
    else:
        config = QwenConversationConfig(
            endpoint="http://127.0.0.1:8080/v1/chat/completions",
            model="qwen3-1.7b-q4_k_m",
            model_sha256="0" * 64,
            runtime_build="test-only",
        )
        adapter = QwenConversationAdapter
    context = build_conversation_context(
        **context_inputs, original_text="Private synthetic customer text", locale="en"
    )
    logger = configure_json_logger("jewelai.conversation")
    monkeypatch.setattr(logger, "handlers", [*logger.handlers, caplog.handler])
    before = context_inputs["committed_revision"].model_dump_json()
    # These are distinct invalid outcomes of the modified KB2 wire, not an
    # inherited endpoint/profile/credential configuration corpus.
    for failure in ("identity", "truncated", "tool", "invalid_dto", "permission"):
        caplog.clear()
        calls = []

        def respond(request, *, calls=calls, failure=failure):
            calls.append(request)
            wire = json.loads(request.content)
            data = json.loads(wire["messages"][1]["content"])
            assert data["input_contract"] == "jewelai.us01.first-turn/3.0.0"
            assert data["original_text"] == context.original_text and "source_parse" not in data
            if failure == "permission":
                return httpx.Response(403, text=secret)
            payload = answer({"intent": "uncertain", "changes": []}, model=config.model)
            if failure == "identity":
                payload["model"] = "unapproved-model"
            elif failure == "truncated":
                payload["choices"][0]["finish_reason"] = "length"
            elif failure == "tool":
                payload["choices"][0]["message"]["tool_calls"] = [{"name": "unsafe"}]
            elif failure == "invalid_dto":
                payload["choices"][0]["message"]["content"] = '{"write_state":true}'
            return httpx.Response(200, json=payload)

        model = adapter(config, client=httpx.Client(transport=httpx.MockTransport(respond)))
        try:
            with pytest.raises(ConversationProviderError) as caught:
                model.interpret(context)
            assert len(calls) == 1 and secret not in str(caught.value)
            records = [record for record in caplog.records if record.name == "jewelai.conversation"]
            assert len(records) == 1
            logged = JsonLogFormatter().format(records[0])
            assert json.loads(logged)["model"] == config.model
            assert secret not in logged and context.original_text not in logged
            assert context_inputs["committed_revision"].model_dump_json() == before
        finally:
            model.close()
