"""Mock transport contracts only; these results cannot qualify a live provider."""

import json
from dataclasses import asdict, replace
from uuid import uuid4

import httpx
import pytest
from first_turn_kb_fixtures import PIN, publish_source_fixture
from jewelai_domain.kb_contract import KnowledgeKbError
from jewelai_persistence import create_session_factory
from jewelai_persistence.knowledge_kb import KnowledgeApi
from test_conversation_model import context_inputs as context_inputs
from test_conversation_profiles import profiles
from test_conversation_qwen import answer
from test_llm_admin_control import Driver
from test_natural_turn import Model, get, post, prepare, real_client
from test_professional_knowledge_http import real_config as real_config

from jewelai_api.conversation_model import build_conversation_context
from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from jewelai_api.conversation_profiles import (
    compose_conversation_model,
    describe_registry,
    select_profile,
)
from jewelai_api.conversation_qwen import ConversationProviderError
from jewelai_api.first_turn_knowledge import FirstTurnKnowledge
from jewelai_api.llm_admin import LeasedModel, LlmAdminControl
from jewelai_api.llm_controller import ManagedRuntimeController
from jewelai_api.middleware import JsonLogFormatter, configure_json_logger
from jewelai_api.settings import _conversation_config

MODEL_CASES = [
    ("gpt-4.1-mini-2025-04-14", "gpt-4.1-mini-2025-04-14"),
    ("gpt-4.1-2025-04-14", "gpt-4.1-2025-04-14"),
    ("gpt-4o-mini-2024-07-18", "gpt-4o-mini"),
]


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


@pytest.mark.parametrize("model,request_model", MODEL_CASES)
def test_registry_reuses_selection_and_never_contains_secret(monkeypatch, model, request_model):
    raw = json.dumps([profile(model), *profiles()])
    with pytest.raises(ValueError):
        select_profile(raw, "openai-mini", environment={})
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    selected = select_profile(raw, "openai-mini")
    assert selected == config(model)
    monkeypatch.setenv("ST01_CONVERSATION_PROFILES_JSON", raw)
    monkeypatch.setenv("ST01_CONVERSATION_ACTIVE_PROFILE", "openai-mini")
    monkeypatch.delenv("ST01_CONVERSATION_PROVIDER", raising=False)
    assert _conversation_config() == selected
    description = describe_registry(raw, "openai-mini")
    assert description["serving_profile"] is None
    assert next(p for p in description["profiles"] if p["provider"] == "openai")["model"] == model
    assert "test-only-private" not in json.dumps(asdict(selected))
    assert "test-only-private" not in json.dumps(description)
    with pytest.raises(ValueError):
        select_profile(json.dumps([{**profile(model), "approved": False}]), "openai-mini")
    adapter = compose_conversation_model(selected)
    assert isinstance(adapter, OpenAIConversationAdapter)
    adapter.close()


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


@pytest.mark.parametrize("locale", ["ru", "en"])
@pytest.mark.parametrize("model,request_model", MODEL_CASES)
@pytest.mark.parametrize("negative,adversarial", [(False, False), (True, False), (False, True)])
def test_openai_wire_through_so_matrix_commit_reply_and_reload(
    engine, real_config, monkeypatch, caplog, locale, negative, adversarial, model, request_model
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    text = (
        "Хочу элегантные серьги из белого золота с двумя сапфирами"
        if locale == "ru"
        else "I want elegant white gold earrings with two sapphires"
    )
    if negative:
        text = (
            "Подойдут ли серьги из белого золота с двумя сапфирами?"
            if locale == "ru"
            else "Would white gold earrings with two sapphires work?"
        )
    calls = []
    fake = Model(meaning="information" if negative else "selection")

    # Capture the normal context for a deterministic protocol test, never a live benchmark.
    class Adapter(OpenAIConversationAdapter):
        def _request(self, system, context, **kwargs):
            self.context = context
            return super()._request(system, context, **kwargs)

    def respond(request):
        wire = json.loads(request.content)
        calls.append(wire)
        assert wire["model"] == request_model and wire["store"] is False
        assert request.headers["authorization"] == "Bearer test-only-private"
        assert not any(k.startswith("x-jewelai") for k in request.headers)
        assert "top_k" not in wire and "chat_template_kwargs" not in wire
        data = json.loads(wire["messages"][1]["content"])
        if len(calls) == 1:
            assert "arbitration" not in data and "parsed" not in data
            meaning = fake.interpret(adapter.context).model_dump(mode="json")
            changes = []
            for c in meaning["changes"]:
                c["source_phrase"] = c.pop("source")["text"]
                c.pop("proposal_id")
                if adversarial and c["target"] in {"jewelry_type", "stone.material"}:
                    c["value"] = "ring" if c["target"] == "jewelry_type" else "emerald"
                changes.append(c)
            body = {"intent": meaning["intent"], "changes": changes}
        else:
            body = {"text": fake.draft_reply(adapter.context).text}
        return httpx.Response(200, json=answer(body, model=model))

    adapter = Adapter(config(model), client=httpx.Client(transport=httpx.MockTransport(respond)))
    with real_client(engine, real_config, conversation_model=adapter) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, locale, text)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        receipt = result.json()
        if not adversarial:
            import runpy

            from conftest import ROOT

            assessor = runpy.run_path(str(ROOT / "tools/benchmarks/st01_live.py"))["assess"]
            assessed = assessor(receipt, not negative)
            assert all(assessed["checks"].values()), assessed["checks"]
        state = receipt["current_revision"]["design"]
        assert state["center_stone"]["material"] is None and not state["side_stones"]
        if negative:
            assert receipt["current_revision"] == parent.model_dump(mode="json")
        elif not adversarial:
            assert state["jewelry_type"]["value"] == "earrings"
            assert state["metal"]["material"]["value"] == "gold"
            assert state["metal"]["color"]["value"] == "white"
            assert receipt["delivered_reply"]["origin"] == "model"
        else:
            assert state["jewelry_type"] is None
        assert get(client, sid, oid).json() == receipt
        assert post(client, sid, oid, request).json() == receipt
        assert receipt["evidence"]["model_runtime"]["sampling"]["profile"] == "openai-mini"
        runtime = receipt["evidence"]["model_runtime"]
        assert runtime["model"] == model and runtime["provider"] == "openai"
        if adversarial:
            assert receipt["delivered_reply"]["origin"] == "fallback"
            assert receipt["delivered_reply"]["model"] is None
            assert receipt["delivered_reply"]["provider"] is None
        else:
            assert receipt["delivered_reply"]["model"] == model
            assert receipt["delivered_reply"]["provider"] == "openai"
        assert runtime["model_sha256"] is None
        assert runtime["runtime_build"] == "openai-chat-completions/1"
        if not negative and not adversarial:
            changes = {c["target"]: c for c in receipt["evidence"]["meaning"]["changes"]}
            assert changes["stone.material"]["value"] == "sapphire"
            assert changes["stone.count"]["value"] == 2
            assert changes["stone.count"]["quantity_scope"] is None
        assert "test-only-private" not in json.dumps(receipt)
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == receipt
    # An invalid factual draft gets exactly one validated rewrite; the same
    # adversarial fake remains invalid and must still deliver honest fallback.
    assert len(calls) == (3 if adversarial else 2)
    assert "test-only-private" not in caplog.text


class ManagedDouble:
    fail = False

    def __init__(self, cfg):
        self.config = cfg

    def verify_access(self):
        if self.fail:
            raise ConversationProviderError("model_access_unverified")

    probe = verify_access

    def close(self):
        pass


def test_external_control_drain_cas_restart_failure_and_local_exclusivity(
    engine, tmp_path, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    raw = json.dumps([profile(), *profiles()])
    factory = create_session_factory(engine)
    driver = Driver()
    controller = ManagedRuntimeController(
        raw, driver, tmp_path / "controller.json", environment="development"
    )
    admin = LlmAdminControl(factory, "development", raw, controller, model_factory=ManagedDouble)
    owner = uuid4()
    a = admin.activate("model-a", admin.snapshot()["revision"], owner)
    with admin.store.admission(admin.hash) as (_, lease):
        pending = admin.activate("openai-mini", a["revision"], owner)
        assert pending["switching"] and not admin.store.valid(lease, admin.hash)
    admin.advance()
    b = admin.snapshot()
    assert b["serving_provider"] == "openai" and driver.active is None
    restarted = LlmAdminControl(
        factory, "development", raw, controller, model_factory=ManagedDouble
    )
    assert restarted.snapshot() == b
    with admin.store.admission(admin.hash) as (_, lease):
        leased = LeasedModel(ManagedDouble(config()), admin.store, lease, admin.hash, controller)
        assert leased._verified()
        driver.active = {"profile_id": "rogue-local"}
        assert not leased._verified()
        driver.active = None
    admin.activate("model-a", b["revision"], owner)
    ManagedDouble.fail = True
    try:
        failed = admin.activate("openai-mini", admin.snapshot()["revision"], owner)
        assert failed["serving_profile"] is None and failed["active_profile"] == "disabled"
    finally:
        ManagedDouble.fail = False


@pytest.mark.parametrize("model,request_model", MODEL_CASES)
def test_external_only_control_needs_no_host_controller(engine, monkeypatch, model, request_model):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    calls = []

    def respond(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url.path == "/v1/models/" + request_model
            return httpx.Response(200, json={"id": request_model})
        assert json.loads(request.content)["model"] == request_model
        return httpx.Response(200, json=answer({"ok": True}, model=model))

    def factory(cfg):
        return OpenAIConversationAdapter(
            cfg, client=httpx.Client(transport=httpx.MockTransport(respond))
        )

    raw = json.dumps([profile(model)])
    control = LlmAdminControl(create_session_factory(engine), "test", raw, model_factory=factory)
    active = control.activate("openai-mini", control.snapshot()["revision"], uuid4())
    assert active["selected_model"] == active["serving_model"] == model
    assert active["verification"] == "vendor_model_access_and_activation_probe"
    restarted = LlmAdminControl(create_session_factory(engine), "test", raw, model_factory=factory)
    assert restarted.snapshot() == active
    assert sum(request.method == "POST" for request in calls) == 1
    assert "test-only-private" not in json.dumps(active)
    assert control.activate("disabled", active["revision"], uuid4())["serving_profile"] is None


def test_kb2_diagnostics_pin_and_checksum(engine):
    publish_source_fixture(engine)
    knowledge = FirstTurnKnowledge(
        KnowledgeApi(create_session_factory(engine), "semantic_orchestrator"), PIN
    )
    observed = knowledge.diagnostics()
    assert observed["verified_release_id"] == PIN
    assert observed["verified_checksum"] and observed["policy_revision_ids"]
    bad = replace(knowledge, expected_checksum="0" * 64)
    assert bad.diagnostics()["status"] == "unverified"
    with pytest.raises(KnowledgeKbError):
        bad.require_published()


@pytest.mark.parametrize("failure", [None, "denied", "identity", "probe"])
@pytest.mark.parametrize("model,request_model", MODEL_CASES)
def test_activation_probe_uses_exact_model_and_no_customer_context(
    monkeypatch, failure, model, request_model
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    calls = []

    def respond(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url.path == "/v1/models/" + request_model
            if failure == "denied":
                return httpx.Response(403, text="private vendor diagnostic")
            return httpx.Response(
                200, json={"id": "wrong" if failure == "identity" else request_model}
            )
        wire = json.loads(request.content)
        assert wire["model"] == request_model
        assert wire["max_completion_tokens"] == 64 and wire["store"] is False
        assert json.loads(wire["messages"][1]["content"]) == {}
        return httpx.Response(200, json=answer({"ok": failure != "probe"}, model=model))

    adapter = OpenAIConversationAdapter(
        config(model), client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    if failure:
        with pytest.raises(ConversationProviderError):
            adapter.probe()
    else:
        adapter.probe()
    assert len(calls) == (1 if failure in {"denied", "identity"} else 2)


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


def test_status_never_promotes_configuration_when_credentials_or_probe_disappear(
    engine, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    raw = json.dumps([profile()])
    admin = LlmAdminControl(
        create_session_factory(engine), "test", raw, model_factory=ManagedDouble
    )
    admin.activate("openai-mini", admin.snapshot()["revision"], uuid4())
    # Use the real transport credential check with zero HTTP calls.
    monkeypatch.delenv("OPENAI_API_KEY")
    admin.model_factory = OpenAIConversationAdapter
    snapshot = admin.snapshot()
    assert snapshot["selected_model"] == config().model
    assert snapshot["serving_model"] is None and snapshot["verification"] == "unverified"
