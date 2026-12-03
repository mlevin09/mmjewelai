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
from sqlalchemy import delete, inspect, select, text, update
from sqlalchemy.exc import DBAPIError
from test_generation_preparations_postgres import engine as engine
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
