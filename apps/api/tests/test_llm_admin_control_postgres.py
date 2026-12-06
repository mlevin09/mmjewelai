"""Actual additive migration/CAS/audit proof behind the existing CI disposable gate."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from conftest import ROOT
from jewelai_persistence.llm_control import ControlConflict
from jewelai_persistence.models import LlmActivationAuditRow, LlmEnvironmentRow
from kb2_postgres_support import engine as engine
from sqlalchemy import delete, inspect, select, text, update
from sqlalchemy.exc import DBAPIError
from test_llm_admin_control import setup
from test_llm_admin_control import (
    test_a_b_a_disable_cross_instance_leases_cas_failure_and_restart as _lifecycle,
)

pytestmark = pytest.mark.postgres


def test_llm_postgres_lifecycle_migration_and_immutable_audit(engine, tmp_path):
    graph = ScriptDirectory.from_config(Config(str(ROOT / "packages/persistence/alembic.ini")))
    # Prove that the current database includes 0025, not that 0025 is forever the head.
    heads = graph.get_heads()
    assert len(heads) == 1
    head = heads[0]
    assert graph.get_revision("0025_llm_control").down_revision == "0024_knowledge_kb_foundation"
    lineage = graph.iterate_revisions(head, "0024_knowledge_kb_foundation")
    assert "0025_llm_control" in {migration.revision for migration in lineage}
    with engine.connect() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert {"kb_release_seal", "kb_release_legacy", "llm_environment"} <= set(
            inspect(db).get_table_names()
        )
    _lifecycle(engine, tmp_path)
    a, c, d, f = setup(engine, tmp_path)
    for mutation in (
        update(LlmActivationAuditRow).values(failure="tamper"),
        delete(LlmActivationAuditRow),
    ):
        with pytest.raises(DBAPIError):
            with engine.begin() as db:
                db.execute(mutation)
    migration = (
        ScriptDirectory.from_config(Config(str(ROOT / "packages/persistence/alembic.ini")))
        .get_revision("0025_llm_control")
        .module
    )
    with engine.begin() as db:
        with Operations.context(MigrationContext.configure(db)):
            with pytest.raises(RuntimeError, match="retention"):
                migration.downgrade()
    with f() as db:
        assert db.scalar(select(LlmEnvironmentRow)).environment == "development"


def test_llm_postgres_competing_admins_and_network_outside_transaction(engine, tmp_path):
    a, c, d, f = setup(engine, tmp_path)
    revision = a.snapshot()["revision"]
    barrier = Barrier(2)

    def request(profile):
        barrier.wait(timeout=5)
        try:
            a.store.begin(profile, revision, a.hash, uuid4())
            return "accepted"
        except ControlConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(request, ("model-a", "model-b")))
    assert sorted(results) == ["accepted", "conflict"]
    original = d.start

    def start(config):
        with engine.begin() as db:
            assert db.scalar(select(LlmEnvironmentRow).with_for_update(nowait=True))
        original(config)

    d.start = start
    a.advance()
    assert not a.snapshot()["switching"]
    assert a.store.read()["serving"] in {"model-a", "model-b"}


def test_fixed_handoff_postgres_fences_rollback_and_uncertain_lease(engine):
    from datetime import timedelta

    from jewelai_persistence import create_session_factory
    from jewelai_persistence.llm_control import ControlUnavailable, LlmControlStore, now
    from jewelai_persistence.models import LlmInferenceLeaseRow

    from jewelai_api.llm_fixed import STARTUP_HASH

    factory = create_session_factory(engine)
    store = LlmControlStore(factory, "preprod")
    fixed_hash = "b" * 64
    operator = uuid4()
    initial = store.initialize(STARTUP_HASH)
    transition = uuid4()
    authorization = dict(
        revision=initial["revision"],
        source_hash=STARTUP_HASH,
        target_hash=fixed_hash,
        target_profile="pinned",
        operator=operator,
        transition_id=transition,
        credential_version="7",
    )
    barrier = Barrier(2)

    def competing_fence():
        barrier.wait(timeout=5)
        try:
            return store.begin_fixed_handoff(**authorization)
        except ControlConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(lambda _: competing_fence(), range(2)))
    [(revision, fence)] = [result for result in attempts if result is not None]
    assert fence == initial["fence"] + 1
    assert store.claim(STARTUP_HASH) is None
    for registry_hash in (STARTUP_HASH, fixed_hash):
        with pytest.raises(ControlUnavailable):
            with store.admission(registry_hash):
                pytest.fail("interrupted handoff admitted inference")

    completion = dict(
        revision=revision,
        fence=fence,
        transition_id=transition,
        target_hash=fixed_hash,
        target_profile="pinned",
        operator=operator,
        quiesced=True,
    )
    with pytest.raises(ControlConflict, match="stale_fixed_transition"):
        store.finish_fixed_handoff(**{**completion, "operator": uuid4()})
    assert store.read()["state"] == "switching"
    active = store.finish_fixed_handoff(**completion)

    with store.admission(fixed_hash, fixed_profile="pinned") as (profile, lease):
        assert profile == "pinned"
        assert store.valid(lease, fixed_hash)
        with pytest.raises(ControlUnavailable, match="fixed_inference_fenced"):
            with store.admission(fixed_hash, fixed_profile="pinned"):
                pytest.fail("a second lease was admitted")
        rollback_id = uuid4()
        rollback_revision, rollback_fence = store.begin_fixed_handoff(
            revision=active,
            source_hash=fixed_hash,
            target_hash=STARTUP_HASH,
            target_profile=None,
            operator=operator,
            transition_id=rollback_id,
        )
        assert rollback_fence == fence + 1
        assert not store.valid(lease, fixed_hash)
        rollback = dict(
            revision=rollback_revision,
            fence=rollback_fence,
            transition_id=rollback_id,
            target_hash=STARTUP_HASH,
            target_profile=None,
            operator=operator,
            quiesced=True,
        )
        with pytest.raises(ControlUnavailable, match="fixed_live_leases"):
            store.finish_fixed_handoff(**rollback)
        with factory.begin() as db:
            db.execute(
                update(LlmInferenceLeaseRow)
                .where(LlmInferenceLeaseRow.lease_id == lease)
                .values(expires_at=now() - timedelta(seconds=1))
            )
        with pytest.raises(ControlUnavailable, match="quiescence_unverified"):
            store.finish_fixed_handoff(**{**rollback, "quiesced": False})
        with factory() as db:
            assert db.get(LlmInferenceLeaseRow, lease) is not None
        store.finish_fixed_handoff(**rollback)

    row = store.read()
    assert (row["state"], row["registry_hash"], row["fence"]) == (
        "disabled",
        STARTUP_HASH,
        rollback_fence,
    )
    with factory() as db:
        observed = db.scalars(
            select(LlmActivationAuditRow.outcome)
            .where(LlmActivationAuditRow.environment == "preprod")
            .order_by(LlmActivationAuditRow.created_at)
        ).all()
    with pytest.raises(ControlConflict, match="fixed_credential_version_reused"):
        store.begin_fixed_handoff(
            **{**authorization, "revision": row["revision"], "transition_id": uuid4()}
        )
    assert observed == [
        "fixed_handoff_fenced",
        "fixed_ready",
        "fixed_handoff_fenced",
        "fixed_rollback",
    ]


def test_fixed_postgres_lost_ack_retains_fence_after_fallback(engine, monkeypatch, tmp_path):
    from test_llm_fixed import exercise_fixed_transport_settlement

    exercise_fixed_transport_settlement(engine, monkeypatch, tmp_path, lost=True)


def test_fixed_postgres_fence_recovery_is_exact_and_read_only(engine, monkeypatch, tmp_path):
    from test_llm_fixed import exercise_fixed_fence_recovery

    exercise_fixed_fence_recovery(engine, monkeypatch, tmp_path)


def test_fixed_postgres_fence_retires_drained_legacy_registry(engine, monkeypatch, tmp_path):
    from test_llm_fixed import exercise_retired_registry_fence

    exercise_retired_registry_fence(engine, monkeypatch, tmp_path)
