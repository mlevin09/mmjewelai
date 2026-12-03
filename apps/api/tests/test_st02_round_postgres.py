"""ST-02 migration proofs behind the unchanged independent disposable-PG gate."""

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from conftest import ROOT
from jewelai_persistence.models import ClarificationRoundTurnRow
from sqlalchemy import delete, update
from sqlalchemy.exc import DBAPIError
from test_generation_preparations_postgres import engine as engine
from test_st02_round import (
    admit,
    command,
    counts,
    read,
    revision,
    submit,
)
from test_st02_round import (
    candidate as candidate,
)
from test_st02_round import (
    config as config,
)
from test_st02_round import (
    start as start,
)
from test_st02_round import (
    test_pending_delivery_retry_after_reopen_never_reapplies as _pending,
)
from test_st02_round import (
    test_precommit_verification_fault_rolls_back_every_row as _atomic,
)

pytestmark = pytest.mark.postgres


def test_st02_actual_migration_immutable_delivery_and_retention(start, engine):
    ctx = start()
    q = admit(ctx)["question"]
    result = submit(ctx, command(ctx, option_id=q["options"][0]["id"]))
    assert result.status_code == 201, result.json()
    before, total = revision(ctx), counts(ctx)
    for mutation in (
        update(ClarificationRoundTurnRow)
        .where(ClarificationRoundTurnRow.session_id == ctx.sid)
        .values(payload_hash="0" * 64),
        update(ClarificationRoundTurnRow)
        .where(ClarificationRoundTurnRow.session_id == ctx.sid)
        .values(delivery_payload=None, delivery_hash=None),
        delete(ClarificationRoundTurnRow).where(ClarificationRoundTurnRow.session_id == ctx.sid),
    ):
        with pytest.raises(DBAPIError):
            with engine.begin() as db:
                db.execute(mutation)
    migration = (
        ScriptDirectory.from_config(Config(str(ROOT / "packages/persistence/alembic.ini")))
        .get_revision("0026_clarification_round")
        .module
    )
    with engine.begin() as db:
        with Operations.context(MigrationContext.configure(db)):
            with pytest.raises(RuntimeError, match="retention"):
                migration.downgrade()
    assert revision(ctx) == before and counts(ctx) == total
    assert read(ctx).json() == result.json()


def test_st02_transaction_and_retry_postgres(start, monkeypatch):
    _atomic(start, monkeypatch)
    _pending(start, monkeypatch, False)
