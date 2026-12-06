import hashlib
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import certifi
import httpx
import pytest
from jewelai_persistence import create_session_factory
from jewelai_persistence.llm_control import ControlUnavailable, LlmControlStore
from llm_profile_fixtures import profiles

from jewelai_api.llm_admin import LlmAdminControl
from jewelai_api.llm_fixed import BEARER_ENV, STARTUP_HASH, FixedProfile
from jewelai_api.llm_fixed_release import ReleaseReceipt, execute


def configured_fixed(monkeypatch, tmp_path):
    registry = json.dumps(
        [
            {
                **profiles()[0],
                "endpoint": "https://10.90.0.61:8443/v1/chat/completions",
                "auth_mode": "bearer_env",
                "auth_env": BEARER_ENV,
            }
        ]
    )
    ca = tmp_path / "dedicated-ca.pem"
    cert = Path(certifi.where()).read_bytes().split(b"-----BEGIN CERTIFICATE-----", 1)[1]
    ca.write_bytes(
        b"-----BEGIN CERTIFICATE-----"
        + cert.split(b"-----END CERTIFICATE-----", 1)[0]
        + b"-----END CERTIFICATE-----\n"
    )
    raw = dict(
        profile_id="model-a",
        epoch=str(uuid4()),
        credential_version="7",
        host_sha256="a" * 64,
        ca_sha256=hashlib.sha256(ca.read_bytes()).hexdigest(),
    )
    monkeypatch.setenv("ST01_CONVERSATION_ACTIVE_PROFILE", "disabled")
    monkeypatch.setenv("ST01_QWEN_FIXED_BEARER", "synthetic-fixed-auth-only")
    monkeypatch.setenv("LLM_RUNTIME_CA_FILE", str(ca))
    monkeypatch.setenv("ST01_QWEN_FIXED_BEARER_VERSION", "7")
    return registry, raw, FixedProfile.load(registry, json.dumps(raw), environment="preprod")


def test_fixed_release_preflight_matches_runtime_numeric_bounds(monkeypatch, tmp_path):
    registry, raw, _ = configured_fixed(monkeypatch, tmp_path)
    root = Path(__file__).resolve().parents[3]
    spec = spec_from_file_location(
        "preprod_fixed_release_inputs",
        root / "infra/terraform/preprod/fixed_release_inputs.py",
    )
    preflight = module_from_spec(spec)
    spec.loader.exec_module(preflight)
    operators = ["00000000-0000-4000-8000-000000000001"]
    base = json.loads(registry)[0]
    cases = {
        "timeout_seconds": (0, 0.001, 240, 241, float("inf"), float("nan")),
        "reply_max_tokens": (10, 64, 512, 513),
        "top_p": (0, 0.8, 1, 2),
        "seed": (-1, 0, 2**31 - 1, 2**31),
        "max_tokens": (63, 64, 1024, 1025),
        "context_tokens": (255, 512, 513, 131072, 131073),
        "max_response_bytes": (1023, 1024, 65536, 65537),
        "temperature": (-0.1, 0, 2, 2.1),
        "min_p": (-0.1, 0, 1, 1.1),
        "top_k": (-1, 0, 1000, 1001),
        "presence_penalty": (-3, -2, 2, 3),
        "repeat_penalty": (0, 0.1, 2, 3),
        "stream": (False, True),
        "max_attempts": (1, 2),
    }
    for key, values in cases.items():
        for value in values:
            profile = {**base, key: value}
            inputs = {
                "llm_platform_operator_ids": operators,
                "fixed_qwen": {
                    "binding": raw,
                    "conversation": {"active_profile": "disabled", "profiles": [profile]},
                    "bearer_version": raw["credential_version"],
                    "ca_version": "1",
                    "release_receipt_pin_version": "2",
                    "release_operator_pin_version": "3",
                    "operator_allowlist_sha256": preflight.digest(preflight.canonical(operators)),
                },
            }
            try:
                FixedProfile.load(
                    json.dumps([profile]), json.dumps(raw), environment="preprod", runtime=False
                )
            except ValueError:
                with pytest.raises(ValueError):
                    preflight.validate(json.dumps(inputs))
            else:
                preflight.validate(json.dumps(inputs))


def test_fixed_requires_exact_binding_and_shared_selector(monkeypatch, tmp_path):
    registry, raw, fixed = configured_fixed(monkeypatch, tmp_path)
    assert fixed.config.profile_id == "model-a"
    assert fixed.tls_context().check_hostname
    wrong = {**raw, "ca_sha256": "0" * 64}
    with pytest.raises(ValueError, match="CA pin mismatch"):
        FixedProfile.load(registry, json.dumps(wrong), environment="preprod")
    with pytest.raises(ValueError, match="disabled preprod"):
        FixedProfile.load(registry, json.dumps(raw), environment="production")
    monkeypatch.setenv("ST01_QWEN_FIXED_BEARER_VERSION", "8")
    with pytest.raises(ValueError, match="pinned API credential"):
        FixedProfile.load(registry, json.dumps(raw), environment="preprod")


def test_fixed_cannot_switch_and_stale_authority_preserves_replay(engine, monkeypatch, tmp_path):
    registry, _, fixed = configured_fixed(monkeypatch, tmp_path)
    factory = create_session_factory(engine)
    store = LlmControlStore(factory, "preprod")
    store.initialize(STARTUP_HASH)
    before = store.read()
    admin = LlmAdminControl(factory, "preprod", registry, fixed=fixed)
    assert store.read() == before
    admin.advance()
    with pytest.raises(ControlUnavailable, match="no_switch_authority"):
        admin.activate("model-a", str(before["revision"]), uuid4())

    invoke_with_no_adapter = []
    receipt = {"reply": {"retained": True}, "input": {"model_runtime": {"model": "original"}}}
    service = SimpleNamespace(
        repository=SimpleNamespace(get_initial_conversation_turn=lambda *_: receipt),
    )
    ids = [uuid4(), uuid4(), uuid4()]
    assert (
        admin.run_turn(service, *ids, lambda *args: invoke_with_no_adapter.append(args[-1])) is None
    )
    assert invoke_with_no_adapter == [None]
    receipt["reply"] = None
    with pytest.raises(ControlUnavailable, match="inference_fenced"):
        admin.run_turn(
            service, *ids, lambda *_: pytest.fail("pending original runtime was bypassed")
        )
    assert receipt["input"]["model_runtime"] == {"model": "original"}
    assert store.read() == before


def test_protected_release_requires_api_transport_and_drain_evidence(engine, monkeypatch, tmp_path):
    _, _, fixed = configured_fixed(monkeypatch, tmp_path)
    store = LlmControlStore(create_session_factory(engine), "preprod")
    initial = store.initialize(STARTUP_HASH)
    fence = ReleaseReceipt(
        operation="activate",
        phase="fence",
        operator=uuid4(),
        revision=initial["revision"],
        transition=uuid4(),
        binding_sha256=fixed.binding_hash,
        host_sha256=fixed.host_sha256,
    )
    started = execute(store, fixed, fence)
    candidate = fence.model_copy(
        update={
            "phase": "finish",
            "revision": store.read()["revision"],
            "expected_fence": started["fence"],
        }
    )
    monkeypatch.setattr(
        FixedProfile, "verify_transport", lambda self: pytest.fail("unverified release reached VM")
    )
    with pytest.raises(ValueError, match="pending receipt evidence"):
        execute(store, fixed, candidate)
    assert store.read()["state"] == "switching"
    approved = candidate.model_copy(
        update={
            "physical_quiescence_verified": True,
            "prior_route_isolated": True,
            "pending_receipts_reviewed": True,
            "endpoint_policy_verified": True,
            "workload_transport_sha256": fixed.binding_hash,
        }
    )
    execute(store, fixed, approved)
    assert store.read()["state"] == "ready"


def test_fixed_transport_proof_uses_only_authenticated_model_metadata(monkeypatch, tmp_path):
    registry, raw, fixed = configured_fixed(monkeypatch, tmp_path)
    release_binding = FixedProfile.load(
        registry,
        json.dumps(raw),
        environment="preprod",
        runtime=False,
        environ={"ST01_CONVERSATION_ACTIVE_PROFILE": "disabled"},
    )
    assert release_binding.binding_hash == fixed.binding_hash
    with pytest.raises(ValueError, match="only to the API workload"):
        release_binding.tls_context()
    requests = []
    model_id = fixed.config.model

    def upstream(request):
        assert request.method == "GET" and request.url.path == "/v1/models"
        assert request.url.scheme == "https" and request.url.host == "10.90.0.61"
        requests.append(request.headers.get("authorization"))
        if requests[-1] is None:
            return httpx.Response(401)
        return httpx.Response(200, json={"data": [{"id": model_id}]})

    monkeypatch.setattr(
        FixedProfile, "client", lambda self: httpx.Client(transport=httpx.MockTransport(upstream))
    )
    fixed.verify_transport()
    assert len(requests) == 2 and requests[0] is None and requests[1].startswith("Bearer ")
    model_id = "mismatched"
    with pytest.raises(ControlUnavailable, match="fixed_serving_identity_mismatch"):
        fixed.verify_transport()


def exercise_fixed_transport_settlement(engine, monkeypatch, tmp_path, *, lost):
    from jewelai_persistence.models import LlmInferenceLeaseRow
    from sqlalchemy import select

    from jewelai_api.conversation_qwen import ConversationProviderError, QwenConversationAdapter

    registry, _, fixed = configured_fixed(monkeypatch, tmp_path)
    factory = create_session_factory(engine)
    store = LlmControlStore(factory, "preprod")
    operator, transition = uuid4(), uuid4()
    initial = store.initialize(STARTUP_HASH)
    rev, fence = store.begin_fixed_handoff(
        revision=initial["revision"],
        source_hash=STARTUP_HASH,
        target_hash=fixed.binding_hash,
        target_profile=fixed.config.profile_id,
        operator=operator,
        transition_id=transition,
        credential_version=fixed.credential_version,
    )
    store.finish_fixed_handoff(
        revision=rev,
        fence=fence,
        transition_id=transition,
        target_hash=fixed.binding_hash,
        target_profile=fixed.config.profile_id,
        operator=operator,
        quiesced=True,
    )
    sent = []

    def upstream(request):
        assert request.method == "POST"
        sent.append(request.url.path)
        if lost:
            raise httpx.ReadTimeout("lost nonstreaming acknowledgement", request=request)
        return httpx.Response(
            200,
            json={
                "model": fixed.config.model,
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            },
        )

    monkeypatch.setattr(
        FixedProfile, "client", lambda self: httpx.Client(transport=httpx.MockTransport(upstream))
    )
    monkeypatch.setattr(
        QwenConversationAdapter,
        "interpret",
        lambda self, context: self._send({"model": self.config.model, "stream": False}),
    )
    admin = LlmAdminControl(factory, "preprod", registry, fixed=fixed)
    service = SimpleNamespace(
        repository=SimpleNamespace(get_initial_conversation_turn=lambda *_: None)
    )

    def handle(_service, _sid, _oid, _request, model):
        if not lost:
            return model.interpret(None)
        # The real handler is allowed to consume the provider error and deliver fallback.
        with pytest.raises(ConversationProviderError) as timeout:
            model.interpret(None)
        assert timeout.value.code == "upstream_timeout"
        with pytest.raises(ConversationProviderError) as gated:
            model.interpret(None)
        assert gated.value.code == "runtime_fenced"
        return "retained fallback"

    result = admin.run_turn(service, uuid4(), uuid4(), object(), handle)
    with factory() as db:
        leases = db.scalars(select(LlmInferenceLeaseRow)).all()
        assert len(leases) == int(lost)
    assert sent == ["/v1/chat/completions"]
    if lost:
        assert result == "retained fallback"
        with pytest.raises(ControlUnavailable, match="fixed_inference_fenced"):
            admin.run_turn(service, uuid4(), uuid4(), object(), handle)
        with pytest.raises(ControlUnavailable, match="inference_fenced"):
            with store.admission(STARTUP_HASH):
                pytest.fail("stale admission accepted after the lost acknowledgement")
        assert len(sent) == 1
    else:
        assert result == {}


@pytest.mark.parametrize("lost", [False, True])
def test_fixed_transport_settlement(engine, monkeypatch, tmp_path, lost):
    exercise_fixed_transport_settlement(engine, monkeypatch, tmp_path, lost=lost)


def test_release_receipt_needs_independent_mounts_and_matching_actor(monkeypatch, tmp_path):
    from jewelai_api import llm_fixed_release

    approved_actor, other_actor = uuid4(), uuid4()
    receipt_pin, operator_pin = tmp_path / "receipt", tmp_path / "operators"
    monkeypatch.setattr(llm_fixed_release, "RECEIPT_PIN", receipt_pin)
    monkeypatch.setattr(llm_fixed_release, "OPERATORS_PIN", operator_pin)

    def make_receipt(actor):
        return (
            ReleaseReceipt(
                operation="activate",
                phase="fence",
                operator=actor,
                revision=uuid4(),
                transition=uuid4(),
                binding_sha256="a" * 64,
                host_sha256="b" * 64,
            )
            .model_dump_json()
            .encode()
        )

    def bind_operators(*operators):
        setting = json.dumps([str(actor) for actor in operators], separators=(",", ":"))
        monkeypatch.setenv("LLM_PLATFORM_OPERATOR_IDS_JSON", setting)
        return hashlib.sha256(setting.encode()).hexdigest()

    approved = make_receipt(approved_actor)
    impostor_receipt = make_receipt(other_actor)
    approved_digest = hashlib.sha256(approved).hexdigest()
    approved_operators = bind_operators(approved_actor)
    monkeypatch.setenv("LLM_FIXED_RELEASE_AUTHORIZATION_SHA256", approved_digest)
    with pytest.raises(ValueError, match="pin is unavailable"):
        llm_fixed_release.load_receipt(approved)

    receipt_pin.write_text(approved_digest)
    with pytest.raises(ValueError, match="pin is unavailable"):
        llm_fixed_release.load_receipt(approved)
    operator_pin.write_text(approved_operators + "\n")
    assert llm_fixed_release.load_receipt(approved).operator == approved_actor

    bind_operators(other_actor)
    monkeypatch.setenv(
        "LLM_FIXED_RELEASE_AUTHORIZATION_SHA256", hashlib.sha256(impostor_receipt).hexdigest()
    )
    with pytest.raises(ValueError, match="authorize the exact receipt"):
        llm_fixed_release.load_receipt(impostor_receipt)
    with pytest.raises(ValueError, match="independently protected pin"):
        llm_fixed_release.load_receipt(approved)
    bind_operators(approved_actor, other_actor)
    with pytest.raises(ValueError, match="independently protected pin"):
        llm_fixed_release.load_receipt(approved)

    bind_operators(approved_actor)
    receipt_pin.write_text(hashlib.sha256(impostor_receipt).hexdigest())
    with pytest.raises(ValueError, match="authenticated platform release actor required"):
        llm_fixed_release.load_receipt(impostor_receipt)


def test_release_rejects_database_endpoint_overrides():
    from jewelai_api.llm_fixed_release import DATABASE_SOCKET, canonical_database_url

    normal = f"postgresql+psycopg://jewelai_app:fixture@/jewelai?host={DATABASE_SOCKET}"
    assert canonical_database_url(normal) == normal
    for replacement in (
        normal.replace("mmjewellai-preprod", "mmjewellai-production"),
        normal.replace("@/jewelai", "@192.0.2.2/jewelai"),
        normal + "&options=unverified",
    ):
        with pytest.raises(ValueError, match="Canonical preprod Cloud SQL socket required"):
            canonical_database_url(replacement)


def exercise_fixed_fence_recovery(engine, monkeypatch, tmp_path):
    from jewelai_persistence.llm_control import ControlConflict
    from jewelai_persistence.models import LlmActivationAuditRow as Audit
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from jewelai_api import llm_fixed_release as release

    _, _, fixed = configured_fixed(monkeypatch, tmp_path)
    factory = create_session_factory(engine)
    store = LlmControlStore(factory, "preprod")
    operator = uuid4()
    initial = store.initialize(STARTUP_HASH)
    pin, operators = tmp_path / "fence-pin", tmp_path / "actor-pin"
    monkeypatch.setattr(release, "RECEIPT_PIN", pin)
    monkeypatch.setattr(release, "OPERATORS_PIN", operators)
    monkeypatch.setenv("LLM_PLATFORM_OPERATOR_IDS_JSON", json.dumps([str(operator)]))
    operators.write_text(hashlib.sha256(json.dumps([str(operator)]).encode()).hexdigest())

    def mount(receipt):
        payload = receipt.model_dump_json().encode()
        digest = hashlib.sha256(payload).hexdigest()
        pin.write_text(digest)
        return payload, digest

    def snapshot():
        with factory() as db:
            audit = db.scalars(select(Audit).order_by(Audit.audit_id)).all()
            return store.read(), [
                tuple(getattr(entry, col.name) for col in Audit.__table__.columns)
                for entry in audit
            ]

    def fence_and_recover(receipt):
        payload, digest = mount(receipt)
        execute(store, fixed, release.load_receipt(payload), receipt_sha256=digest)
        before = snapshot()
        recovered = execute(
            store, fixed, release.load_receipt(payload), receipt_sha256=digest, recover=True
        )
        assert recovered == {"revision": str(before[0]["revision"]), "fence": before[0]["fence"]}
        with pytest.raises(ValueError, match="authorize the exact receipt"):
            release.load_receipt(payload + b"\n")
        rewritten = payload + b"\n"
        rewritten_digest = hashlib.sha256(rewritten).hexdigest()
        pin.write_text(rewritten_digest)
        with pytest.raises(ControlConflict, match="unverified_fixed_acknowledgement"):
            execute(
                store,
                fixed,
                release.load_receipt(rewritten),
                receipt_sha256=rewritten_digest,
                recover=True,
            )
        for key, value in (
            ("revision", uuid4()),
            ("transition", uuid4()),
            ("operator", uuid4()),
            ("host_sha256", "f" * 64),
            ("binding_sha256", "f" * 64),
            ("expected_fence", 42),
        ):
            changed = receipt.model_copy(update={key: value})
            new_payload, new_digest = mount(changed)
            with pytest.raises((ControlConflict, ValueError)):
                execute(
                    store,
                    fixed,
                    release.load_receipt(new_payload),
                    receipt_sha256=new_digest,
                    recover=True,
                )
        _, wrong_digest = mount(receipt)
        assert wrong_digest == digest
        with pytest.raises(ControlConflict, match="credential_reservation"):
            store.recover_fixed_handoff(
                revision=receipt.revision,
                target_hash=fixed.binding_hash if receipt.operation == "activate" else STARTUP_HASH,
                target_profile=fixed.config.profile_id if receipt.operation == "activate" else None,
                operator=operator,
                transition_id=receipt.transition,
                credential_version="99",
                receipt_sha256=digest,
            )
        assert snapshot() == before
        return recovered, digest

    receipt = ReleaseReceipt(
        phase="fence",
        operation="activate",
        operator=operator,
        revision=initial["revision"],
        transition=uuid4(),
        binding_sha256=fixed.binding_hash,
        host_sha256=fixed.host_sha256,
    )
    ack, digest = fence_and_recover(receipt)
    completed = store.finish_fixed_handoff(
        revision=store.read()["revision"],
        fence=ack["fence"],
        transition_id=receipt.transition,
        target_hash=fixed.binding_hash,
        target_profile=fixed.config.profile_id,
        operator=operator,
        quiesced=True,
    )
    with pytest.raises(ControlConflict, match="stale_fixed_transition"):
        execute(store, fixed, receipt, receipt_sha256=digest, recover=True)
    rollback = receipt.model_copy(
        update={"operation": "rollback", "revision": completed, "transition": uuid4()}
    )
    after_activation = snapshot()
    # Neither a completed transition ID nor its exact audit identity can be attached to
    # another handoff. A conflicting insert rolls back both the authority and new audit.
    reused = rollback.model_copy(update={"transition": receipt.transition})
    reused_payload, reused_digest = mount(reused)
    with pytest.raises(ControlConflict, match="fixed_transition_reused"):
        execute(store, fixed, release.load_receipt(reused_payload), receipt_sha256=reused_digest)
    assert snapshot() == after_activation

    with pytest.raises(IntegrityError):
        store.begin_fixed_handoff(
            revision=rollback.revision,
            source_hash=fixed.binding_hash,
            target_hash=STARTUP_HASH,
            target_profile=None,
            operator=operator,
            transition_id=rollback.transition,
            receipt_sha256=digest,
        )
    assert snapshot() == after_activation
    fence_and_recover(rollback)
    with pytest.raises(ControlConflict, match="stale_fixed_transition"):
        execute(store, fixed, receipt, receipt_sha256=digest, recover=True)
    before = snapshot()
    with factory.begin() as db:
        row = db.get(Audit, store._fixed_receipt_ack(mount(rollback)[1]))
        db.add(
            Audit(
                **{
                    col.name: getattr(row, col.name)
                    for col in Audit.__table__.columns
                    if col.name != "audit_id"
                },
                audit_id=uuid4(),
            )
        )
    ambiguous = snapshot()
    assert len(ambiguous[1]) == len(before[1]) + 1
    with pytest.raises(ControlConflict, match="unverified_fixed_acknowledgement"):
        execute(store, fixed, rollback, receipt_sha256=mount(rollback)[1], recover=True)
    assert snapshot() == ambiguous


def test_fixed_fence_recovery_is_exact_and_read_only(engine, monkeypatch, tmp_path):
    exercise_fixed_fence_recovery(engine, monkeypatch, tmp_path)


def exercise_retired_registry_fence(engine, monkeypatch, tmp_path):
    from datetime import UTC, datetime, timedelta

    from jewelai_persistence.llm_control import ControlConflict
    from jewelai_persistence.models import LlmActivationAuditRow as Audit
    from jewelai_persistence.models import LlmInferenceLeaseRow as Lease
    from sqlalchemy import select

    _, _, fixed = configured_fixed(monkeypatch, tmp_path)
    factory = create_session_factory(engine)
    store = LlmControlStore(factory, "preprod")
    operator = uuid4()
    retired_hash = "d" * 64
    retired_profile = "retired-profile"
    first = store.initialize(retired_hash)
    store.begin(retired_profile, str(first["revision"]), retired_hash, operator)
    assert store.finish(store.claim(retired_hash), True)
    ready = store.read()
    receipt = ReleaseReceipt(
        phase="fence",
        operation="activate",
        operator=operator,
        revision=ready["revision"],
        transition=uuid4(),
        binding_sha256=fixed.binding_hash,
        host_sha256=fixed.host_sha256,
        retired_registry_sha256=retired_hash,
        retired_profile=retired_profile,
        prior_route_isolated=True,
        physical_quiescence_verified=True,
        pending_receipts_reviewed=True,
    )

    def run(exact, **kwargs):
        pin = hashlib.sha256(exact.model_dump_json().encode()).hexdigest()
        return execute(store, fixed, exact, receipt_sha256=pin, **kwargs)

    evidence_fields = (
        "prior_route_isolated",
        "physical_quiescence_verified",
        "pending_receipts_reviewed",
    )
    for missing in evidence_fields:
        with pytest.raises(ValueError, match="drain evidence required"):
            run(receipt.model_copy(update={missing: None}))
    with pytest.raises(ControlConflict, match="stale_fixed_authority"):
        run(receipt.model_copy(update={"retired_registry_sha256": "e" * 64}))
    with pytest.raises(ControlUnavailable, match="legacy_fixed_source_not_retired"):
        run(receipt.model_copy(update={"retired_profile": "another-profile"}))
    with pytest.raises(ControlConflict, match="stale_fixed_authority"):
        run(receipt.model_copy(update={"revision": uuid4()}))

    lease_id = uuid4()
    with factory.begin() as db:
        db.add(
            Lease(
                lease_id=lease_id,
                environment="preprod",
                profile_id=retired_profile,
                fence=ready["fence"],
                expires_at=datetime.now(UTC) - timedelta(seconds=5),
            )
        )
    with pytest.raises(ControlUnavailable, match="legacy_fixed_source_not_retired"):
        run(receipt)
    assert store.read() == ready
    with factory.begin() as db:
        db.delete(db.get(Lease, lease_id))

    fenced = run(receipt)
    assert fenced["fence"] == ready["fence"] + 1
    switching = store.read()
    assert switching["state"] == "switching"
    assert switching["serving"] == retired_profile
    assert switching["request_revision"] == ready["revision"]
    assert run(receipt, recover=True) == fenced
    changed = receipt.model_copy(update={"retired_registry_sha256": "e" * 64})
    with pytest.raises(ControlConflict, match="unverified_fixed_acknowledgement"):
        run(changed, recover=True)
    assert store.read() == switching

    finish = receipt.model_copy(
        update={
            "phase": "finish",
            "revision": switching["revision"],
            "expected_fence": fenced["fence"],
            "endpoint_policy_verified": True,
            "workload_transport_sha256": fixed.binding_hash,
        }
    )
    with pytest.raises(ValueError, match="drain evidence required"):
        run(finish)
    finish = finish.model_copy(update={"retired_registry_sha256": None, "retired_profile": None})
    with pytest.raises(ValueError, match="Independent transport"):
        run(finish.model_copy(update={"workload_transport_sha256": None}))
    run(finish)
    assert store.read()["serving"] == fixed.config.profile_id
    with factory() as db:
        records = db.scalars(select(Audit).where(Audit.revision == ready["revision"])).all()
        assert len(records) == 1 and records[0].outcome == "ready"


def test_fixed_fence_can_reconcile_exact_drained_legacy_registry(engine, monkeypatch, tmp_path):
    exercise_retired_registry_fence(engine, monkeypatch, tmp_path)
