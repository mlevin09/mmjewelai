"""Host OS/llama doubles; real file attestation, HTTP, fencing and persistence.

These tests do not certify a Linux unit, live Qwen, Google IAM or preprod network.
"""

import hashlib
import json
import os
import shutil
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_conversation_profiles import profiles
from test_professional_knowledge_http import real_config as real_config

from jewelai_api.conversation_profiles import _load_registry
from jewelai_api.llm_controller import (
    ControllerUnavailable,
    ManagedRuntimeController,
    expected_identity,
)
from jewelai_api.llm_host import STOPPED, HostProfile, SystemdRuntimeDriver
from jewelai_api.llm_host_app import create_inference_app

ORIGIN = "https://10.0.0.2"


@pytest.fixture
def host(tmp_path):
    binary, model = tmp_path / "llama-server", tmp_path / "model.gguf"
    binary.write_bytes(b"test-only binary")
    model.write_bytes(b"test-only weights")
    row = profiles()[0]
    row.update(
        endpoint=ORIGIN + "/v1/chat/completions",
        auth_mode="google_id_token",
        audience=ORIGIN,
        model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
        runtime_build="b12110",
    )
    raw = json.dumps([row])
    config = _load_registry(raw)["model-a"][0]
    p = dict(
        unit="jewelai-llm-lab.service",
        executable=str(binary),
        model_path=str(model),
        runtime_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        argv=[
            str(binary),
            "--model",
            str(model),
            "--alias",
            config.model,
            "--ctx-size",
            str(config.context_tokens),
            "--parallel",
            "1",
            "--host",
            "127.0.0.1",
            "--port",
            "8080",
            "--threads",
            "2",
        ],
    )
    proc, cgroups = tmp_path / "proc", tmp_path / "cgroup"
    (proc / "self").mkdir(parents=True)
    (proc / "net").mkdir()
    (proc / "net/tcp").write_text("header\n")
    (proc / "net/tcp6").write_text("header\n")
    group = cgroups / "system.slice" / p["unit"]
    group.mkdir(parents=True)
    events, requests = [], []
    state = {"active": False, "stop_lies": False, "reply_model": config.model, "build": "12110"}

    def worker(pid):
        directory = proc / str(pid)
        directory.mkdir()
        (directory / "comm").write_text("llama-server\n")
        (directory / "exe").symlink_to(binary)
        (directory / "fd").mkdir()
        (directory / "fd/3").symlink_to("socket:[555]")
        (directory / "cmdline").write_bytes("\0".join(p["argv"]).encode() + b"\0")
        stat = model.stat()
        device = f"{os.major(stat.st_dev):02x}:{os.minor(stat.st_dev):02x}"
        (directory / "maps").write_text(f"0000-1000 r--p 0 {device} {stat.st_ino} {model}\n")

    def runner(argv, **kwargs):
        if argv == [str(binary), "--version"]:
            assert kwargs["timeout"] == 5
            return SimpleNamespace(
                stdout="version: 0.9.0-dev (build " + state["build"] + ")", stderr=""
            )
        assert argv[0] == "/usr/bin/systemctl" and kwargs["timeout"] == 15
        events.append(argv[1])
        if argv[1] == "show":
            return SimpleNamespace(
                stdout="\n".join(
                    [
                        "LoadState=loaded",
                        "ActiveState=" + ("active" if state["active"] else "inactive"),
                        "SubState=" + ("running" if state["active"] else "dead"),
                        "MainPID=" + ("321" if state["active"] else "0"),
                        "ControlGroup=" + ("/system.slice/" + p["unit"] if state["active"] else ""),
                    ]
                )
            )
        if argv[1] == "start":
            worker(321)
            (proc / "net/tcp").write_text(
                "header\n0: 0100007F:1F90 00000000:0000 0A 0 0 0 0 0 555\n"
            )
            (group / "cgroup.procs").write_text("321\n")
            state["active"] = True
        if argv[1] == "stop" and not state["stop_lies"]:
            shutil.rmtree(proc / "321", ignore_errors=True)
            (group / "cgroup.procs").write_text("")
            state["active"] = False
            (proc / "net/tcp").write_text("header\n")
        return SimpleNamespace(stdout="")

    def upstream(request):
        requests.append(request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": config.model}]})
        return httpx.Response(200, json={"model": state["reply_model"], "choices": []})

    driver = SystemdRuntimeDriver(
        _load_registry(raw),
        {"model-a": p},
        runner=runner,
        client=httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    driver.proc, driver.cgroups = proc, cgroups
    controller = ManagedRuntimeController(
        raw, driver, tmp_path / "ledger.json", environment="preprod"
    )
    return SimpleNamespace(
        driver=driver,
        controller=controller,
        config=config,
        raw=raw,
        profile=p,
        proc=proc,
        group=group,
        worker=worker,
        binary=binary,
        model=model,
        state=state,
        events=events,
        requests=requests,
    )


def activate(host, fence=1, profile="model-a"):
    return host.controller.apply(
        "preprod", fence, str(uuid4()), profile, host.controller.registry_hash
    )


def packet(config):
    return dict(
        model=config.model,
        messages=[{"role": "user", "content": "synthetic"}],
        max_tokens=config.max_tokens,
        stream=False,
        chat_template_kwargs={"enable_thinking": False},
        response_format={"type": "json_object"},
        **config.sampling_parameters(),
    )


def headers(host, fence=1):
    return {
        "Authorization": "Bearer inference",
        "X-JewelAI-Environment": "preprod",
        "X-JewelAI-Fence": str(fence),
        "X-JewelAI-Profile": "model-a",
        "X-JewelAI-Registry": host.controller.registry_hash,
    }


def gateway(host):
    return TestClient(
        create_inference_app(
            host.controller,
            audience=ORIGIN,
            caller_subjects={"123"},
            verify_token=lambda token: {
                "aud": ORIGIN if token == "inference" else ORIGIN + ":8443",
                "sub": "123",
            },
        )
    )


def test_host_start_attests_real_bytes_and_disable_rechecks_physical_stop(host):
    assert host.driver.inspect() == STOPPED
    assert activate(host) == expected_identity(host.config)
    assert "start" in host.events
    host.state["stop_lies"] = True
    with pytest.raises(ControllerUnavailable):
        activate(host, 2, None)
    with gateway(host) as client:
        assert client.get("/health", headers=headers(host)).status_code == 503
        assert (
            client.post(
                "/v1/chat/completions", headers=headers(host), json=packet(host.config)
            ).status_code
            == 503
        )
    host.state["stop_lies"] = False
    assert activate(host, 3, None) == STOPPED


@pytest.mark.parametrize(
    "mutation", ["model", "binary", "argv", "mapped_inode", "rogue", "child", "socket", "build"]
)
def test_host_does_not_advertise_a_profile_from_config_alone(host, mutation):
    activate(host)
    if mutation == "model":
        host.model.write_bytes(b"changed weights")
    elif mutation == "binary":
        host.binary.write_bytes(b"changed binary")
    elif mutation == "argv":
        (host.proc / "321/cmdline").write_bytes(b"unverified process\0")
    elif mutation == "mapped_inode":
        (host.proc / "321/maps").write_text("")
    elif mutation == "rogue":
        host.worker(322)
    elif mutation == "socket":
        (host.proc / "321/fd/3").unlink()
    elif mutation == "build":
        host.driver._builds.clear()
        host.state["build"] = "999"
    else:
        child = host.group / "child"
        child.mkdir()
        (child / "cgroup.procs").write_text("999\n")
    with pytest.raises(ControllerUnavailable):
        host.driver.inspect()


def test_host_command_failure_is_bounded_and_unknown_workers_are_not_killed(host):
    host.worker(322)
    with pytest.raises(ControllerUnavailable):
        activate(host)
    assert "start" not in host.events and (host.proc / "322").exists()

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("systemctl", 15)

    host.driver.runner = timeout
    with pytest.raises(ControllerUnavailable, match="host_command_failed"):
        host.driver.stop_all()


@pytest.mark.parametrize(
    "extra", [["--host", "0.0.0.0"], ["-m", "/untrusted"], ["--parallel", "2"]]
)
def test_manifest_rejects_override_arguments(host, extra):
    with pytest.raises(ValueError):
        HostProfile.model_validate(
            {**host.profile, "argv": host.profile["argv"] + extra}
        ).validate_config(host.config)


def test_authenticated_gateway_pins_sampling_fence_and_separate_audience(host):
    for subjects in ("123", {}, [], [""], [True]):
        with pytest.raises(ValueError, match="workload subjects"):
            create_inference_app(host.controller, audience=ORIGIN, caller_subjects=subjects)
    with gateway(host) as client:
        assert client.get("/health").status_code == 401
        assert (
            client.get("/health", headers={"Authorization": "Bearer controller"}).status_code == 403
        )
        assert client.get("/health", headers=headers(host)).status_code == 503
        activate(host)
        assert client.get("/health", headers=headers(host)).status_code == 200
        payload = packet(host.config)
        assert (
            client.post("/v1/chat/completions", headers=headers(host), json=payload).status_code
            == 200
        )
        for changed in [
            {"model": "other"},
            {"stream": True},
            {"temperature": 0.9},
            {"max_tokens": 4096},
        ]:
            assert (
                client.post(
                    "/v1/chat/completions", headers=headers(host), json={**payload, **changed}
                ).status_code
                == 503
            )
        # A→disabled→A must not resurrect the earlier A capability.
        activate(host, 2, None)
        assert client.get("/health", headers=headers(host)).status_code == 503
        activate(host, 3)
        assert (
            client.post("/v1/chat/completions", headers=headers(host), json=payload).status_code
            == 503
        )
        assert (
            client.post("/v1/chat/completions", headers=headers(host, 3), json=payload).status_code
            == 200
        )
        host.state["reply_model"] = "wrong-model"
        assert (
            client.post("/v1/chat/completions", headers=headers(host, 3), json=payload).status_code
            == 503
        )


def test_cross_process_lock_does_not_switch_during_physical_inference(host):
    from threading import Event, Thread

    activate(host)
    entered, release = Event(), Event()
    errors = []

    def slow(config, payload):
        entered.set()
        assert release.wait(3)
        return json.dumps({"model": config.model}).encode()

    host.driver.infer = slow

    def inference():
        try:
            host.controller.infer(
                dict(
                    environment="preprod",
                    fence=1,
                    profile_id="model-a",
                    registry_hash=host.controller.registry_hash,
                ),
                packet(host.config),
            )
        except Exception as exc:
            errors.append(exc)

    thread = Thread(target=inference)
    thread.start()
    assert entered.wait(3)
    other = ManagedRuntimeController(
        host.raw, host.driver, host.controller.path, environment="preprod"
    )
    try:
        with pytest.raises(ControllerUnavailable, match="runtime_busy"):
            other.apply("preprod", 2, str(uuid4()), None, other.registry_hash)
    finally:
        release.set()
        thread.join(3)
    assert not errors and not thread.is_alive()
    assert other.apply("preprod", 2, str(uuid4()), None, other.registry_hash) == STOPPED


def test_offline_workload_signature_audience_expiry_and_issuer(tmp_path, monkeypatch):
    import time

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.auth import crypt, jwt

    from jewelai_api.llm_host_app import host_token_verifier

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    certs = tmp_path / "certs.json"
    certs.write_text(json.dumps({"test-key": public}))
    monkeypatch.setenv("LLM_GOOGLE_CERTS_FILE", str(certs))
    verify = host_token_verifier(ORIGIN)
    signer = crypt.RSASigner.from_string(private, key_id="test-key")
    claims = dict(
        iss="https://accounts.google.com",
        sub="123",
        aud=ORIGIN,
        iat=int(time.time()) - 10,
        exp=int(time.time()) + 60,
    )
    assert verify(jwt.encode(signer, claims))["sub"] == "123"
    for changed in [{"aud": ORIGIN + ":8443"}, {"iss": "https://evil.test"}, {"exp": 1}]:
        with pytest.raises(ValueError):
            verify(jwt.encode(signer, {**claims, **changed}))


def test_executable_factories_compose_without_activating_and_separate_routes(
    host, monkeypatch, tmp_path
):
    from jewelai_api import llm_host_app

    manifest = tmp_path / "host.json"
    manifest.write_text(json.dumps({"model-a": host.profile}))
    for key, value in {
        "ST01_CONVERSATION_PROFILES_JSON": host.raw,
        "LLM_HOST_MANIFEST": str(manifest),
        "LLM_HOST_LEDGER": str(host.controller.path),
        "LLM_ENVIRONMENT": "preprod",
        "LLM_CONTROLLER_ENDPOINT": ORIGIN + ":8443",
        "LLM_INFERENCE_ORIGIN": ORIGIN,
        "LLM_CONTROLLER_CALLER_SUBJECTS_JSON": '["123"]',
        "LLM_INFERENCE_CALLER_SUBJECTS_JSON": '["123"]',
    }.items():
        monkeypatch.setenv(key, value)
    # Only OS transport and token verification are doubles; factories/registry/ledger are real.
    monkeypatch.setattr(llm_host_app, "SystemdRuntimeDriver", lambda *args: host.driver)

    def verifier(audience):
        def verify(token):
            if token != audience:
                raise ValueError("wrong audience")
            return {"sub": "123", "aud": audience}

        return verify

    monkeypatch.setattr(llm_host_app, "host_token_verifier", verifier)
    with (
        TestClient(llm_host_app.create_host_controller()) as control,
        TestClient(llm_host_app.create_host_inference()) as inference,
    ):
        assert "start" not in host.events
        assert (
            control.get(
                "/internal/llm/status", headers={"Authorization": "Bearer " + ORIGIN}
            ).status_code
            == 401
        )
        control.headers["Authorization"] = "Bearer " + ORIGIN + ":8443"
        assert control.get("/internal/llm/status").json() == STOPPED
        result = control.post(
            "/internal/llm/activate",
            json=dict(
                environment="preprod",
                fence=1,
                transition_id=str(uuid4()),
                profile_id="model-a",
                registry_hash=host.controller.registry_hash,
            ),
        )
        assert result.status_code == 200 and result.json() == expected_identity(host.config)
        assert (
            inference.get("/health", headers={"Authorization": "Bearer " + ORIGIN}).status_code
            == 200
        )
        assert inference.get("/internal/llm/status").status_code == 404
        assert control.post("/v1/chat/completions").status_code == 404
    monkeypatch.setenv("LLM_CONTROLLER_ENDPOINT", ORIGIN)
    with pytest.raises(ValueError, match="separate TLS audiences"):
        llm_host_app.create_host_controller()


@pytest.mark.parametrize(
    "locale,contradiction", [("ru", False), ("en", False), ("ru", True), ("en", True)]
)
def test_controlled_gateway_first_turn_truthful_state_reply_and_reload(
    host,
    engine,
    real_config,
    monkeypatch,
    tmp_path,
    locale,
    contradiction,
):
    from conftest import (
        ROOT,
        FakeAssetAccessSigner,
        FakeGenerationTaskPublisher,
        FakePrivateObjectStore,
        FakeTextUnderstandingProvider,
        FakeTokenVerifier,
    )
    from first_turn_kb_fixtures import PIN, publish_source_fixture
    from test_natural_turn import get, post, prepare

    from jewelai_api import create_app
    from jewelai_api.conversation_profiles import ADAPTERS
    from jewelai_api.conversation_qwen import QwenConversationAdapter
    from jewelai_api.settings import ArtifactVersions, RuntimeSettings

    publish_source_fixture(engine)
    original = (
        "Хочу серьги из белого золота с двумя сапфирами"
        if locale == "ru"
        else "I want white gold earrings with two sapphires"
    )
    calls = []

    def upstream(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": host.config.model}]})
        payload = json.loads(request.content)
        context = json.loads(payload["messages"][1]["content"])
        assert context["original_text"] == original
        calls.append(payload)
        if "arbitration" not in context:
            assert "source_parse" not in context
            raw = {
                "intent": "creation",
                "changes": [
                    dict(
                        target=target,
                        value=value,
                        component=component,
                        disposition="selection",
                        source_phrase=quote,
                    )
                    for target, value, component, quote in [
                        (
                            "jewelry_type",
                            "earrings",
                            "product",
                            "серьги" if locale == "ru" else "earrings",
                        ),
                        (
                            "metal.material",
                            "gold",
                            "product_body",
                            "золота" if locale == "ru" else "gold",
                        ),
                        (
                            "metal.color",
                            "white",
                            "product_body",
                            "белого" if locale == "ru" else "white",
                        ),
                        (
                            "stone.material",
                            "emerald" if contradiction else "sapphire",
                            "stone",
                            "сапфирами" if locale == "ru" else "sapphires",
                        ),
                        ("stone.count", 2, "stone", "двумя" if locale == "ru" else "two"),
                    ]
                ],
            }
        else:
            raw = {
                "text": (
                    "Saved emerald earrings."
                    if contradiction
                    else "Серьги из белого золота сохранены. Как распределить упомянутые сапфиры: "
                    "два на пару или на каждую серьгу?"
                    if locale == "ru"
                    else "Your white gold earrings are saved. Are the two mentioned sapphires "
                    "for the pair or for each earring?"
                )
            }
        return httpx.Response(
            200,
            json={
                "model": host.config.model,
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(raw)}}],
            },
        )

    host.driver.client = httpx.Client(transport=httpx.MockTransport(upstream))
    legacy = FakeTextUnderstandingProvider()

    def build():
        return create_app(
            RuntimeSettings(
                repository_root=ROOT,
                environment="preprod",
                artifacts=ArtifactVersions(questions="2.0.0", rules="2.0.0"),
                prompt_enrichment=real_config,
                first_turn_knowledge_release_id=PIN,
                llm_control_enabled=True,
                llm_registry_json=host.raw,
            ),
            engine=engine,
            token_verifier=FakeTokenVerifier(),
            asset_access_signer=FakeAssetAccessSigner(),
            asset_object_store=FakePrivateObjectStore(),
            generation_task_publisher=FakeGenerationTaskPublisher(),
            text_understanding_provider=legacy,
            llm_runtime_controller=host.controller,
        )

    with gateway(host) as inference:

        def transport(request):
            result = inference.post(
                request.url.path, headers=dict(request.headers), content=request.content
            )
            return httpx.Response(result.status_code, content=result.content)

        def adapter(config):
            return QwenConversationAdapter(
                config, client=httpx.Client(transport=httpx.MockTransport(transport))
            )

        monkeypatch.setitem(ADAPTERS, "llama_cpp", adapter)
        monkeypatch.setattr(
            QwenConversationAdapter, "_headers", lambda self: {"Authorization": "Bearer inference"}
        )
        app = build()
        with TestClient(app) as client:
            client.headers["Authorization"] = "Bearer test-owner-a"
            control = app.state.llm_control
            assert control.snapshot()["active_profile"] == "disabled"
            sid0, oid0, before0, request0 = prepare(client, app, locale, original)
            disabled = post(client, sid0, oid0, request0)
            assert disabled.status_code == 201
            assert disabled.json()["delivered_reply"]["origin"] == "fallback"
            assert disabled.json()["evidence"]["meaning_origin"] == "unavailable"
            assert not calls
            ready = control.activate("model-a", control.snapshot()["revision"], uuid4())
            assert ready["profiles"][0]["status"] == "running"
            sid, oid, before, request = prepare(client, app, locale, original)
            response = post(client, sid, oid, request)
            assert response.status_code == 201, response.json()
            body = response.json()
            design = body["current_revision"]["design"]
            assert design["metal"]["color"]["value"] == "white"
            assert design["metal"]["material"]["value"] == "gold"
            assert "emerald" not in json.dumps(design)
            assert "emerald" not in body["delivered_reply"]["text"].lower()
            assert body["delivered_reply"]["origin"] == ("fallback" if contradiction else "model")
            if contradiction:
                assert body["evidence"]["arbitration"][3]["reason"] == "interpreter_disagreement"
            assert get(client, sid, oid).json() == body
            assert post(client, sid, oid, request).json() == body
            assert len(calls) == 2 and not legacy.calls
            control.activate("disabled", ready["revision"], uuid4())
            assert host.driver.inspect() == STOPPED
        with TestClient(build()) as client:
            client.headers["Authorization"] = "Bearer test-owner-a"
            restored = get(client, sid, oid)
            assert restored.status_code == 200 and restored.json() == body
            assert len(calls) == 2
        (tmp_path / f"http-{locale}-{contradiction}.json").write_text(
            json.dumps(
                {
                    "kind": "local HTTP with OS/model/auth/Knowledge fixtures; NOT LIVE",
                    "disabled_status": disabled.status_code,
                    "post_status": response.status_code,
                    "reload_status": restored.status_code,
                    "body": body,
                },
                ensure_ascii=False,
                indent=2,
            )
        )


def test_shared_registry_keeps_exact_local_manifest_and_rejects_vendor_lifecycle(host, tmp_path):
    from test_conversation_openai import profile

    raw = json.dumps([*json.loads(host.raw), profile()])
    driver = SystemdRuntimeDriver(
        _load_registry(raw),
        {"model-a": host.profile},
        runner=host.driver.runner,
        client=host.driver.client,
    )
    driver.proc, driver.cgroups = host.driver.proc, host.driver.cgroups
    controller = ManagedRuntimeController(
        raw, driver, tmp_path / "mixed.json", environment="preprod"
    )
    assert set(driver.registry) == {"model-a"}
    with pytest.raises(ControllerUnavailable, match="unapproved_profile"):
        controller.apply("preprod", 1, str(uuid4()), "openai-mini", controller.registry_hash)
    assert not host.events
    assert controller.apply(
        "preprod", 2, str(uuid4()), "model-a", controller.registry_hash
    ) == expected_identity(host.config)
    assert controller.apply("preprod", 3, str(uuid4()), None, controller.registry_hash) == STOPPED
