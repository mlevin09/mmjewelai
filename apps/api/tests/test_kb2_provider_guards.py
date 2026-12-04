"""Existing provider safety assertions with an actual KB2 context, never a live model."""

import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from conftest import ROOT
from test_kb2_source_guards import parent

from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from jewelai_api.conversation_profiles import (
    select_profile,
)
from jewelai_api.conversation_qwen import (
    ConversationProviderError,
    QwenConversationAdapter,
    QwenConversationConfig,
)
from jewelai_api.middleware import JsonLogFormatter, configure_json_logger
from jewelai_api.natural_turn import NaturalTurnRequest, _context
from jewelai_api.settings import _conversation_config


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


def profiles():
    return [
        dict(
            profile_id=key,
            engine="llama_cpp",
            approved=True,
            endpoint=f"http://127.0.0.1:{port}/v1/chat/completions",
            model=f"fixture-{key}",
            model_sha256=digit * 64,
            runtime_build=f"test-only-{key}",
            context_tokens=4096,
            temperature=temperature,
        )
        for key, port, digit, temperature in [
            ("model-a", 18081, "1", 0.0),
            ("model-b", 18082, "2", 0.2),
        ]
    ]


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


def config(model="gpt-4.1-mini-2025-04-14"):
    return OpenAIConversationConfig(profile_id="openai-mini", model=model)


def profile(model="gpt-4.1-mini-2025-04-14"):
    return {
        "engine": "openai",
        "approved": True,
        "profile_id": "openai-mini",
        "model": model,
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("model", "gpt-4.1-mini"),
        ("model", "gpt-4o-mini"),
        ("model", "gpt-4o-mini-2024-07-19"),
        ("model", "gpt-image-1"),
        ("endpoint", "https://attacker.invalid/v1/chat/completions"),
        ("auth_env", "OTHER_KEY"),
        ("auth_mode", "none"),
        ("model_sha256", "0" * 64),
        ("timeout_seconds", float("nan")),
        ("timeout_seconds", 60),
        ("max_tokens", True),
        ("profile_id", "disabled"),
    ],
)
def test_reject_unsupported_or_unbounded_configuration(field, value):
    with pytest.raises(ValueError):
        replace(config(), **{field: value})


@pytest.mark.parametrize(
    "kind", ["wrong-model", "truncated", "tool", "refusal", "oversized", "401", "302"]
)
def test_bad_provider_result_is_sanitized_and_not_retried(monkeypatch, context_inputs, kind):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    calls = []

    def respond(request):
        calls.append(request)
        body = answer({"intent": "creation", "changes": []}, model=config().model)
        if kind == "wrong-model":
            body["model"] = "other"
        elif kind == "truncated":
            body["choices"][0]["finish_reason"] = "length"
        elif kind == "tool":
            body["choices"][0]["message"]["tool_calls"] = [{"name": "unsafe"}]
        elif kind == "refusal":
            body["choices"][0]["message"]["content"] = None
        elif kind == "oversized":
            return httpx.Response(200, content=b"x" * 66000)
        elif kind in {"401", "302"}:
            return httpx.Response(int(kind), text="private upstream details")
        return httpx.Response(200, json=body)

    adapter = OpenAIConversationAdapter(
        config(), client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    context = build_conversation_context(**context_inputs, original_text="Hello", locale="en")
    with pytest.raises(ConversationProviderError) as error:
        adapter.interpret(context)
    assert "private" not in str(error.value) and len(calls) == 1


@pytest.mark.parametrize(
    "returned_model",
    [None, "gpt-4o-mini", "gpt-4o-mini-2024-07-19", "gpt-4.1-mini-2025-04-14", "other-provider"],
)
def test_gpt4o_mini_rejects_unpinned_or_substituted_identity(monkeypatch, caplog, returned_model):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    calls = []

    def respond(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url.path == "/v1/models/gpt-4o-mini"
            return httpx.Response(200, json={"id": "gpt-4o-mini"})
        assert json.loads(request.content)["model"] == "gpt-4o-mini"
        return httpx.Response(200, json=answer({"ok": True}, model=returned_model))

    adapter = OpenAIConversationAdapter(
        config("gpt-4o-mini-2024-07-18"),
        client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    with pytest.raises(ConversationProviderError) as error:
        adapter.probe()
    assert error.value.code == "invalid_output"
    assert len(calls) == 2  # One access check and one completion, never another model.
    assert "test-only-private" not in str(error.value) + caplog.text


@pytest.mark.parametrize("denied", [False, True])
def test_gpt4o_mini_logs_exact_identity_without_credentials_or_content(
    monkeypatch, caplog, context_inputs, denied
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    logger = configure_json_logger("jewelai.conversation")
    monkeypatch.setattr(logger, "handlers", [*logger.handlers, caplog.handler])
    context = build_conversation_context(
        **context_inputs, original_text="Private synthetic customer text", locale="en"
    )

    def respond(request):
        assert request.headers["authorization"] == "Bearer test-only-private"
        if denied:
            return httpx.Response(403, text="test-only-private upstream-private-body")
        return httpx.Response(
            200,
            json=answer({"intent": "uncertain", "changes": []}, model="gpt-4o-mini-2024-07-18"),
        )

    adapter = OpenAIConversationAdapter(
        config("gpt-4o-mini-2024-07-18"),
        client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    if denied:
        with pytest.raises(ConversationProviderError) as error:
            adapter.interpret(context)
        assert error.value.code == "upstream_permission"
    else:
        assert adapter.interpret(context).intent == "uncertain"
    records = [r for r in caplog.records if r.name == "jewelai.conversation"]
    assert len(records) == 1
    logged = JsonLogFormatter().format(records[0])
    assert json.loads(logged)["model"] == "gpt-4o-mini-2024-07-18"
    assert not any(
        private in logged
        for private in ("test-only-private", "upstream-private-body", context.original_text)
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown",
        "missing",
        "unapproved",
        "duplicate",
        "extra_secret",
        "remote_anonymous",
        "invalid_hash",
        "unknown_engine",
        "invalid_sampling",
        "stream",
        "retries",
        "empty_secret",
    ],
)
def test_profile_configuration_fails_closed(mutation):
    rows = deepcopy(profiles())
    active = "model-a"
    if mutation == "unknown":
        active = "absent"
    elif mutation == "missing":
        del rows[0]["runtime_build"]
    elif mutation == "unapproved":
        rows[0]["approved"] = False
    elif mutation == "duplicate":
        rows.append(rows[0])
    elif mutation == "extra_secret":
        rows[0]["api_key"] = "do-not-log"
    elif mutation == "remote_anonymous":
        rows[0]["endpoint"] = "http://10.0.0.2/v1/chat/completions"
    elif mutation == "invalid_hash":
        rows[0]["model_sha256"] = "unknown"
    elif mutation == "unknown_engine":
        rows[0]["engine"] = "made-up"
    elif mutation == "invalid_sampling":
        rows[0]["temperature"] = float("nan")
    elif mutation == "stream":
        rows[0]["stream"] = True
    elif mutation == "retries":
        rows[0]["max_attempts"] = 2
    elif mutation == "empty_secret":
        rows[0].update(
            endpoint="https://10.0.0.2/v1/chat/completions",
            auth_mode="bearer_env",
            auth_env="TEST_SECRET",
        )
    with pytest.raises(ValueError, match="Invalid, missing or unauthorized"):
        select_profile(json.dumps(rows), active, environment={})


def test_disabled_and_ambiguous_configuration(monkeypatch):
    monkeypatch.setenv("ST01_CONVERSATION_ACTIVE_PROFILE", "disabled")
    monkeypatch.setenv("ST01_CONVERSATION_PROVIDER", "qwen")
    monkeypatch.delenv("ST01_CONVERSATION_PROFILES_JSON", raising=False)
    assert _conversation_config() is None
    monkeypatch.setenv("ST01_CONVERSATION_ACTIVE_PROFILE", "model-a")
    monkeypatch.setenv("ST01_CONVERSATION_PROFILES_JSON", json.dumps(profiles()))
    with pytest.raises(ValueError, match="unambiguous"):
        _conversation_config()
    with pytest.raises(ValueError):
        select_profile('[{"profile_id":"a","profile_id":"b"}]', "a")


def test_read_only_registry_separates_config_from_health_and_never_acquires_secrets(monkeypatch):
    from jewelai_api.conversation_profiles import describe_registry

    rows = profiles()
    rows[1].update(
        approved=False,
        endpoint="https://10.0.0.2/v1/chat/completions",
        auth_mode="bearer_env",
        auth_env="ABSENT_SECRET",
    )
    monkeypatch.delenv("ABSENT_SECRET", raising=False)
    first = describe_registry(json.dumps(rows), "model-a")
    assert first == describe_registry(json.dumps(list(reversed(rows))), "model-a")
    assert first["selected_profile"] == "model-a" and first["serving_profile"] is None
    assert [p["status"] for p in first["profiles"]] == ["unknown", "unknown"]
    assert first["profiles"][1]["approved"] is False
    assert (
        first["configuration_sha256"]
        != describe_registry(json.dumps(rows), "disabled")["configuration_sha256"]
    )
    serialized = json.dumps(first)
    assert all(
        secret not in serialized
        for secret in ("10.0.0.2", "ABSENT_SECRET", "endpoint", "runtime_build")
    )
    for active in ("missing", "model-b"):
        with pytest.raises(ValueError):
            describe_registry(json.dumps(rows), active)
    assert describe_registry("[]", "disabled")["profiles"] == []
    rows[0]["model_sha256"] = "3" * 64
    assert (
        describe_registry(json.dumps(rows), "model-a")["configuration_sha256"]
        != first["configuration_sha256"]
    )


def qwen_config(**kwargs):
    return QwenConversationConfig(
        endpoint="http://127.0.0.1:8080/v1/chat/completions",
        model="qwen3-1.7b-q4_k_m",
        model_sha256="0" * 64,
        runtime_build="test-not-live",
        **kwargs,
    )


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "upstream_auth"),
        (403, "upstream_permission"),
        (404, "upstream_not_found"),
        (429, "upstream_rate_limited"),
        (500, "upstream_5xx"),
        (302, "upstream_other"),
    ],
)
def test_safe_status_single_attempt_no_body_or_redirect(context_inputs, status, code):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            status, text="private-provider-body", headers={"location": "https://example.com"}
        )

    model = QwenConversationAdapter(
        qwen_config(), client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    context = build_conversation_context(**context_inputs, original_text="Hello", locale="en")
    with pytest.raises(ConversationProviderError) as error:
        model.interpret(context)
    assert error.value.code == code
    assert "private-provider-body" not in str(error.value) and len(calls) == 1


@pytest.mark.parametrize(
    "error,code",
    [(httpx.ReadTimeout, "upstream_timeout"), (httpx.ConnectError, "upstream_connection")],
)
def test_network_failure_never_exposes_exception(context_inputs, error, code):

    def respond(request):
        raise error("sensitive details", request=request)

    model = QwenConversationAdapter(
        qwen_config(), client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    context = build_conversation_context(**context_inputs, original_text="Hello", locale="en")
    with pytest.raises(ConversationProviderError) as caught:
        model.interpret(context)
    assert caught.value.code == code and "sensitive" not in str(caught.value)


@pytest.mark.parametrize(
    "payload",
    [
        answer({}, finish="length"),
        answer({}, model="another-model"),
        answer({"write_state": True}),
        {"choices": []},
        {
            "model": "qwen3-1.7b-q4_k_m",
            "choices": [
                {"finish_reason": "stop", "message": {"content": "{}", "tool_calls": [{}]}}
            ],
        },
    ],
)
def test_incomplete_invalid_or_injected_output_fails_closed(context_inputs, payload):
    context = build_conversation_context(**context_inputs, original_text="Hello", locale="en")
    model = QwenConversationAdapter(
        qwen_config(),
        client=httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
        ),
    )
    with pytest.raises(ConversationProviderError):
        model.interpret(context)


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
