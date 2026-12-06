"""Real local persistence and controller effects; no shared VM/provider operations."""

import json
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from first_turn_kb_fixtures import PIN, publish_source_fixture
from jewelai_persistence import create_session_factory
from jewelai_persistence.llm_control import ControlConflict, ControlUnavailable, now
from jewelai_persistence.models import (
    LlmActivationAuditRow,
    LlmInferenceLeaseRow,
)
from llm_profile_fixtures import profiles
from sqlalchemy import select

from jewelai_api.conversation_qwen import ConversationProviderError
from jewelai_api.llm_admin import LeasedModel, LlmAdminControl
from jewelai_api.llm_controller import (
    ControllerUnavailable,
    ManagedRuntimeController,
    expected_identity,
)


class Driver:
    def __init__(self):
        self.active = None
        self.events = []
        self.fail = False

    def stop_all(self):
        self.events.append("stop")
        self.active = None
        return True

    def start(self, config):
        assert self.active is None
        self.events.append(config.profile_id)
        if self.fail:
            raise RuntimeError("private provider message")
        self.active = expected_identity(config)

    def inspect(self):
        return self.active or dict(profile_id=None, exclusive=True, quiesced=True)


def setup(engine, tmp_path):
    raw = json.dumps(profiles())
    driver = Driver()
    controller = ManagedRuntimeController(
        raw, driver, tmp_path / "slot.json", environment="development"
    )
    factory = create_session_factory(engine)
    return LlmAdminControl(factory, "development", raw, controller), controller, driver, factory


def test_a_b_a_disable_cross_instance_leases_cas_failure_and_restart(engine, tmp_path):
    a, c, d, f = setup(engine, tmp_path)
    b = LlmAdminControl(f, "development", a.registry, c)
    operator = uuid4()
    initial = a.snapshot()
    assert initial["active_profile"] == "disabled"
    first = a.activate("model-a", initial["revision"], operator)
    assert first["active_profile"] == "model-a"
    assert b.snapshot() == first
    with a.store.admission(a.hash) as (profile, lease):
        assert profile == "model-a" and a.store.valid(lease, a.hash)
        pending = b.activate("model-b", first["revision"], operator)
        assert pending["switching"] and d.events == ["stop", "model-a"]
        assert not a.store.valid(lease, a.hash)
        with pytest.raises(ControlUnavailable):
            with b.store.admission(b.hash):
                pass
        assert b.activate("model-b", first["revision"], operator)["switching"]
        with pytest.raises(ControlConflict):
            b.activate("model-b", str(uuid4()), operator)
        with pytest.raises(ControlConflict):
            a.activate("model-a", pending["revision"], uuid4())
    a.advance()
    second = b.snapshot()
    assert second["active_profile"] == "model-b"
    assert d.events == ["stop", "model-a", "stop", "model-b"]
    with pytest.raises(ControlConflict):
        a.activate("model-a", first["revision"], operator)
    third = b.activate("model-a", second["revision"], operator)
    assert third["active_profile"] == "model-a"
    assert a.activate("disabled", third["revision"], operator)["active_profile"] == "disabled"
    count = len(d.events)
    with pytest.raises(ValueError):
        a.activate("unknown", a.snapshot()["revision"], operator)
    assert len(d.events) == count
    d.fail = True
    failed = a.activate("model-b", a.snapshot()["revision"], operator)
    assert not failed["switching"] and failed["active_profile"] == "disabled" and d.active is None
    assert a.store.read()["state"] == "failed"
    # Restart does not automatically retry a known failed load; fresh CAS is required.
    d.fail = False
    restarted = LlmAdminControl(f, "development", a.registry, c)
    count = len(d.events)
    restarted.advance()
    assert len(d.events) == count
    restarted.activate("model-b", failed["revision"], operator)
    assert restarted.snapshot()["active_profile"] == "model-b"
    with f() as db:
        assert len(db.scalars(select(LlmActivationAuditRow)).all()) >= 8
    stale = LlmAdminControl(
        f, "development", json.dumps([{**p, "temperature": 0.5} for p in profiles()]), c
    )
    with pytest.raises(ControlUnavailable):
        with stale.store.admission(stale.hash):
            pass
    with pytest.raises(ControlUnavailable, match="registry_mismatch"):
        stale.activate("model-a", restarted.snapshot()["revision"], operator)


def test_controller_fence_identity_and_expired_lease_are_not_quiescence(engine, tmp_path):
    a, c, d, f = setup(engine, tmp_path)
    operator = uuid4()
    ready = a.activate("model-a", a.snapshot()["revision"], operator)
    with a.store.admission(a.hash) as (_, lease):
        with f.begin() as db:
            db.get(LlmInferenceLeaseRow, lease).expires_at = now() - timedelta(seconds=1)
        assert not a.store.valid(lease, a.hash)
        d.stop_all = lambda: False
        failed = a.activate("model-b", ready["revision"], operator)
        assert failed["switching"] and d.active["profile_id"] == "model-a"
        assert "model-b" not in d.events
    with pytest.raises(ControllerUnavailable):
        c.apply("wrong", 1, str(uuid4()), "model-b", a.hash)
    with pytest.raises(ControllerUnavailable):
        c.apply("development", 1, str(uuid4()), "model-a", a.hash)


def test_lease_rejects_result_when_switch_begins_during_inference(engine, tmp_path):
    a, c, d, f = setup(engine, tmp_path)
    operator = uuid4()
    ready = a.activate("model-a", a.snapshot()["revision"], operator)

    class Model:
        config = object()

        def interpret(self, context):
            a.activate("model-b", ready["revision"], operator)
            return "untrusted late result"

    with a.store.admission(a.hash) as (_, lease):
        model = LeasedModel(Model(), a.store, lease, a.hash)
        with pytest.raises(ConversationProviderError, match="unavailable"):
            model.interpret(None)
    a.advance()
    assert a.snapshot()["active_profile"] == "model-b"


def test_admin_auth_http_configured_restart(engine, tmp_path):
    # Existing auth/repository fixtures; grant only an actual principal UUID.
    from conftest import (
        ROOT,
        FakeAssetAccessSigner,
        FakeGenerationTaskPublisher,
        FakePrivateObjectStore,
        FakeTextUnderstandingProvider,
        FakeTokenVerifier,
    )
    from fastapi.testclient import TestClient

    from jewelai_api import create_app
    from jewelai_api.settings import (
        ArtifactVersions,
        PromptEnrichmentRuntimeConfig,
        RuntimeSettings,
    )

    publish_source_fixture(engine)
    raw = json.dumps(profiles())
    d = Driver()
    c = ManagedRuntimeController(raw, d, tmp_path / "http.json", environment="development")
    settings = RuntimeSettings(
        repository_root=ROOT,
        artifacts=ArtifactVersions(questions="2.0.0", rules="2.0.0"),
        prompt_enrichment=PromptEnrichmentRuntimeConfig(),
        first_turn_knowledge_release_id=PIN,
        llm_control_enabled=True,
        llm_registry_json=raw,
    )

    def build(ids=()):
        return create_app(
            replace(settings, platform_operator_ids=ids),
            engine=engine,
            token_verifier=FakeTokenVerifier(),
            asset_object_store=FakePrivateObjectStore(),
            asset_access_signer=FakeAssetAccessSigner(),
            generation_task_publisher=FakeGenerationTaskPublisher(),
            text_understanding_provider=FakeTextUnderstandingProvider(),
            llm_runtime_controller=c,
        )

    with TestClient(build()) as client:
        assert client.get("/v1/admin/llm").status_code == 401
        assert client.get("/v1/admin/runtime").status_code == 401
        client.headers["Authorization"] = "Bearer test-owner-a"
        # Existing tenant owner creation never grants platform authority.
        assert client.post("/organizations", json={"name": "Tenant owner"}).status_code == 201
        assert client.get("/v1/admin/llm").status_code == 403
        assert client.get("/v1/admin/runtime").status_code == 403
        assert (
            client.post(
                "/v1/admin/llm/activate",
                json={"profile_id": "model-a", "expected_revision": str(uuid4())},
            ).status_code
            == 403
        )
        with create_session_factory(engine)() as db:
            from jewelai_persistence.models import AuthPrincipalRow

            principal = db.scalar(
                select(AuthPrincipalRow).where(AuthPrincipalRow.subject == "owner-a")
            ).principal_id
    # Unknown configured UUIDs and every tenant role remain unauthorized.
    from jewelai_persistence.models import OrganizationMembershipRow

    with TestClient(build((uuid4(),))) as denied:
        denied.headers["Authorization"] = "Bearer test-owner-a"
        for role in ("owner", "admin", "member"):
            with create_session_factory(engine).begin() as db:
                member = db.scalar(
                    select(OrganizationMembershipRow).where(
                        OrganizationMembershipRow.principal_id == principal
                    )
                )
                member.role = role
            assert denied.get("/v1/admin/llm").status_code == 403
            assert denied.get("/v1/admin/runtime").status_code == 403
        denied.headers["Authorization"] = "Bearer invalid"
        assert denied.get("/v1/admin/llm").status_code == 401
    with create_session_factory(engine).begin() as db:
        db.scalar(
            select(OrganizationMembershipRow).where(
                OrganizationMembershipRow.principal_id == principal
            )
        ).role = "owner"
    from jewelai_persistence.llm_control import ControlUnavailable, LlmControlStore

    from jewelai_api.llm_fixed import STARTUP_HASH

    observer_store = LlmControlStore(create_session_factory(engine), "preprod")
    observer_settings = replace(
        settings,
        environment="preprod",
        llm_registry_json="[]",
        preprod_authority_observer_id=principal,
    )
    observation_app = create_app(
        observer_settings,
        engine=engine,
        token_verifier=FakeTokenVerifier(),
        asset_object_store=FakePrivateObjectStore(),
        asset_access_signer=FakeAssetAccessSigner(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=FakeTextUnderstandingProvider(),
    )
    with TestClient(observation_app) as observation:
        assert observation.get("/v1/admin/llm").status_code == 401
        observation.headers["Authorization"] = "Bearer test-owner-b"
        assert observation.get("/v1/admin/llm").status_code == 403
        observation.headers["Authorization"] = "Bearer test-owner-a"
        assert observation.get("/v1/admin/llm").status_code == 503
        with pytest.raises(ControlUnavailable, match="control_uninitialized"):
            observer_store.read()
        initial = observer_store.initialize(STARTUP_HASH)  # Existing authority fixture.
        readback = observation.get("/v1/admin/llm")
        assert readback.status_code == 200, readback.text
        assert readback.json()["active_profile"] == "disabled"
        assert readback.json()["revision"] == str(initial["revision"])
        assert observation.get("/v1/admin/runtime").status_code == 403
        assert (
            observation.post(
                "/v1/admin/llm/activate",
                json={"profile_id": "disabled", "expected_revision": readback.json()["revision"]},
            ).status_code
            == 403
        )
        assert observation.get("/v1/admin/llm").json()["revision"] == readback.json()["revision"]
        assert observer_store.read() == initial
    with pytest.raises(ValueError, match="disabled preprod"):
        replace(observer_settings, environment="production")
    with pytest.raises(ValueError, match="disabled preprod"):
        replace(observer_settings, llm_registry_json=raw)
    app = build((principal,))
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        snapshot = client.get("/v1/admin/llm").json()
        assert snapshot["active_profile"] == "disabled"
        metadata_response = client.get("/v1/admin/runtime")
        assert metadata_response.status_code == 200
        assert metadata_response.headers["Cache-Control"] == "no-store, private"
        metadata = metadata_response.json()
        assert metadata["fixed_qwen_transport"] == "not_configured"
        assert "X-JewelAI-Fixed-Transport" not in metadata_response.headers
        assert metadata["knowledge"]["verified_release_id"] == PIN
        assert metadata["knowledge"]["verified_checksum"]
        assert metadata["llm"]["serving_profile"] is None
        assert metadata["llm"]["verification"] == "unverified"
        assert "auth_env" not in metadata_response.text and "endpoint" not in metadata_response.text

        response = client.post(
            "/v1/admin/llm/activate",
            json={"profile_id": "model-a", "expected_revision": snapshot["revision"]},
        )
        assert response.status_code == 200, response.text
        assert response.json()["active_profile"] == "model-a"
        assert "endpoint" not in response.text and "model_sha256" not in response.text
        assert (
            client.post(
                "/v1/admin/llm/activate",
                json={"profile_id": "model-b", "expected_revision": snapshot["revision"]},
            ).status_code
            == 409
        )

        # State/meaning acceptance is separately owned by current KB2/real-Qwen
        # journeys; platform authority/CAS and physical selection remain tested here.
    with TestClient(build((principal,))) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        assert client.get("/v1/admin/llm").json()["active_profile"] == "model-a"


def test_restart_reconciles_lost_finish_without_reloading_runtime(engine, tmp_path):
    a, c, d, f = setup(engine, tmp_path)
    operator = uuid4()
    revision = a.snapshot()["revision"]
    a.store.begin("model-a", revision, a.hash, operator)
    transition = a.store.claim(a.hash)
    c.apply("development", transition["fence"], str(transition["transition_id"]), "model-a", a.hash)
    events = list(d.events)
    with f.begin() as db:
        from jewelai_persistence.models import LlmEnvironmentRow

        db.get(LlmEnvironmentRow, "development").claim_until = now() - timedelta(seconds=1)
    restarted = LlmAdminControl(f, "development", a.registry, c)
    restarted.advance()
    assert restarted.snapshot()["active_profile"] == "model-a"
    assert d.events == events
    assert not a.store.finish(transition, True)  # Lost claimant cannot overwrite newer state.


def test_unconfigured_storage_and_startup_instance_cannot_bypass_control(engine, tmp_path):
    from jewelai_persistence import NotFoundError
    from sqlalchemy import inspect

    from jewelai_api.llm_admin import guard_startup_model

    a, c, d, f = setup(engine, tmp_path)

    class Repository:
        def get_initial_conversation_turn(self, *args):
            raise NotFoundError("missing")

    class Service:
        repository = Repository()

    with pytest.raises(ControlUnavailable, match="startup_model_fenced"):
        guard_startup_model(f, "development", Service(), uuid4(), uuid4())
    other = LlmAdminControl(f, "development", a.registry)
    with pytest.raises(ControlUnavailable):
        other.activate("model-a", other.snapshot()["revision"], uuid4())
    a.available = False
    assert not a.configured()
    with pytest.raises(ControlUnavailable):
        a.snapshot()
    assert inspect(engine).has_table("llm_environment")
    from jewelai_persistence import create_database_engine

    empty = create_database_engine("sqlite+pysqlite:///" + str(tmp_path / "unmigrated.sqlite"))
    try:
        missing = LlmAdminControl(create_session_factory(empty), "development", a.registry, c)
        assert not missing.available and not missing.configured()
        with pytest.raises(ControlUnavailable):
            missing.snapshot()
    finally:
        empty.dispose()


def test_controller_rejects_untrusted_origins_and_pins_and_bounds_config(
    engine, tmp_path, monkeypatch
):
    from jewelai_api.llm_controller import HttpsRuntimeController
    from jewelai_api.settings import RuntimeSettings

    for origin in (
        "http://10.0.0.2",
        "https://169.254.169.254",
        "https://0.0.0.0",
        "https://example.com",
        "https://10.0.0.2/?secret=x",
    ):
        with pytest.raises(ValueError):
            HttpsRuntimeController(origin, origin)
    for ids in (("not-a-uuid",), (str(uuid4()),)):
        with pytest.raises(ValueError):
            RuntimeSettings(platform_operator_ids=ids)
    from jewelai_api.settings import _platform_operator_ids

    for value in ("{}", '["invalid"]', "[1]", "null"):
        monkeypatch.setenv("LLM_PLATFORM_OPERATOR_IDS_JSON", value)
        with pytest.raises(ValueError):
            _platform_operator_ids()
    monkeypatch.setenv("LLM_PLATFORM_OPERATOR_IDS_JSON", "[]")
    assert _platform_operator_ids() == ()
    a, c, d, _ = setup(engine, tmp_path)
    with pytest.raises(ControllerUnavailable):
        c.apply("development", 1, str(uuid4()), "model-a", "0" * 64)
    assert d.events == []


def test_private_controller_auth_profile_only_and_bounded_failure(engine, tmp_path, monkeypatch):
    import httpx
    from fastapi.testclient import TestClient

    from jewelai_api.llm_controller import ControllerLoadFailed, HttpsRuntimeController
    from jewelai_api.llm_controller_app import create_controller_app

    a, c, d, _ = setup(engine, tmp_path)
    audience = "https://10.0.0.2:8443"
    private = create_controller_app(
        c,
        audience=audience,
        caller_subjects={"fixture-workload"},
        verify_token=lambda token: {"sub": token},
    )
    command = dict(
        environment="development",
        fence=1,
        transition_id=str(uuid4()),
        profile_id="model-a",
        registry_hash=a.hash,
    )
    with TestClient(private) as client:
        assert client.get("/internal/llm/status").status_code == 401
        assert (
            client.get(
                "/internal/llm/status", headers={"Authorization": "Bearer other"}
            ).status_code
            == 403
        )
        client.headers["Authorization"] = "Bearer fixture-workload"
        assert (
            client.post(
                "/internal/llm/activate", json={**command, "shell": "not-allowed"}
            ).status_code
            == 422
        )
        assert d.events == []
        assert client.post("/internal/llm/activate", json=command).json() == expected_identity(
            c.registry["model-a"][0]
        )
        d.fail = True
        failed = client.post(
            "/internal/llm/activate",
            json={**command, "fence": 2, "transition_id": str(uuid4()), "profile_id": "model-b"},
        )
        assert failed.status_code == 503
        assert failed.json() == {"error": "model_load_failed", "stopped": True}
        assert "private provider message" not in failed.text
    monkeypatch.setattr("google.oauth2.id_token.fetch_id_token", lambda *args: "fixture-workload")

    def response(request):
        assert request.headers["Authorization"] == "Bearer fixture-workload"
        assert set(json.loads(request.content)) == set(command)
        return httpx.Response(503, json={"error": "model_load_failed", "stopped": True})

    remote = HttpsRuntimeController(
        audience, audience, client=httpx.Client(transport=httpx.MockTransport(response))
    )
    with pytest.raises(ControllerLoadFailed):
        remote.apply(**{**command, "registry_hash": a.hash})


@pytest.mark.parametrize(
    ("probe", "status", "expected_requests"),
    [
        ("exact-model", "verified", [False, True]),
        ("different-model", "unverified", [False, True]),
        ("anonymous-models-allowed", "unverified", [False]),
        ("connection-lost", "unverified", [False, True]),
    ],
)
def test_fixed_runtime_metadata(engine, monkeypatch, tmp_path, probe, status, expected_requests):
    from uuid import UUID

    import httpx
    from conftest import (
        ROOT,
        FakeAssetAccessSigner,
        FakeGenerationTaskPublisher,
        FakePrivateObjectStore,
        FakeTextUnderstandingProvider,
        FakeTokenVerifier,
    )
    from fastapi.testclient import TestClient
    from jewelai_persistence.llm_control import LlmControlStore
    from test_llm_fixed import configured_fixed

    from jewelai_api import create_app
    from jewelai_api.llm_fixed import STARTUP_HASH, FixedProfile
    from jewelai_api.settings import RuntimeSettings

    settings = RuntimeSettings(repository_root=ROOT)

    def build(config):
        return create_app(
            config,
            engine=engine,
            token_verifier=FakeTokenVerifier(),
            asset_object_store=FakePrivateObjectStore(),
            asset_access_signer=FakeAssetAccessSigner(),
            generation_task_publisher=FakeGenerationTaskPublisher(),
            text_understanding_provider=FakeTextUnderstandingProvider(),
        )

    operator = {"Authorization": "Bearer test-review-operator"}
    with TestClient(build(settings)) as client:
        identity = client.get("/me", headers=operator)
        assert identity.status_code == 200
        principal = UUID(identity.json()["principal_id"])

    registry, binding, fixed = configured_fixed(monkeypatch, tmp_path)
    monkeypatch.setenv("LLM_FIXED_PROFILE_JSON", json.dumps(binding))
    fixed_settings = replace(
        settings,
        environment="preprod",
        llm_control_enabled=True,
        llm_registry_json=registry,
        platform_operator_ids=(principal,),
    )
    metadata_calls = []

    def models(request):
        assert request.method == "GET"
        assert str(request.url) == "https://10.90.0.61:8443/v1/models"
        authenticated = "authorization" in request.headers
        metadata_calls.append(authenticated)
        if not authenticated:
            return httpx.Response(200 if probe == "anonymous-models-allowed" else 401)
        assert request.headers["authorization"] == "Bearer synthetic-fixed-auth-only"
        if probe == "connection-lost":
            raise httpx.ConnectError("synthetic transport failure", request=request)
        model = fixed.config.model if probe == "exact-model" else "different-model"
        return httpx.Response(200, json={"data": [{"id": model}]})

    monkeypatch.setattr(
        FixedProfile, "client", lambda self: httpx.Client(transport=httpx.MockTransport(models))
    )
    store = LlmControlStore(create_session_factory(engine), "preprod")
    before = store.initialize(STARTUP_HASH)
    with TestClient(build(fixed_settings)) as client:
        assert client.get("/v1/admin/llm", headers=operator).status_code == 200
        assert client.get("/v1/admin/runtime").status_code == 401
        assert (
            client.get(
                "/v1/admin/runtime", headers={"Authorization": "Bearer test-ordinary-member"}
            ).status_code
            == 403
        )
        assert metadata_calls == []

        response = client.get("/v1/admin/runtime", headers=operator)
        assert response.status_code == 200
        assert response.json()["fixed_qwen_transport"] == status
        binding_header = fixed.binding_hash if status == "verified" else "unverified"
        assert response.headers["X-JewelAI-Fixed-Transport"] == binding_header
        assert response.headers["Cache-Control"] == "no-store, private"
        assert fixed.binding_hash not in response.text
        assert str(principal) not in response.text
        assert "synthetic-fixed-auth-only" not in response.text
        assert metadata_calls == expected_requests
    assert store.read() == before
