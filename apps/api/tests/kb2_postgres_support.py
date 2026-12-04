"""Existing guarded PostgreSQL engine without unrelated legacy test imports.

The engine, migration checkpoint/retention, schema URL and generic client bodies
are copied unchanged. No DDL can precede verified_ci_postgres().
"""

import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from conftest import (
    NOW,
    ROOT,
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTextUnderstandingProvider,
    FakeTokenVerifier,
    create_hierarchy,
)
from disposable_postgres import verified_ci_postgres
from fastapi.testclient import TestClient
from jewelai_persistence import create_database_engine
from jewelai_persistence.models import GenerationCommandRow, GenerationPreparationRow
from sqlalchemy import MetaData, Table, select, text
from tests.current_roles import current_roles

from jewelai_api import create_app
from jewelai_api.settings import RuntimeSettings


def _client(engine, runtime=None, *, role_registry=None):
    text_provider = FakeTextUnderstandingProvider()
    application = create_app(
        RuntimeSettings(database_url="sqlite+pysqlite://", repository_root=ROOT),
        engine=engine,
        clock=lambda: NOW,
        token_verifier=FakeTokenVerifier(),
        asset_access_signer=FakeAssetAccessSigner(),
        asset_object_store=FakePrivateObjectStore(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=text_provider,
        prompt_enrichment_service=runtime,
        role_registry=role_registry,
    )
    client = TestClient(application)
    client.headers["Authorization"] = "Bearer test-owner-a"
    return client, text_provider


def seed_checkpoint_session(repository, scoped, row, revision, *, organization_id):
    """Seed the OLD schema with Core columns, never run new ORM against old columns.

    The current factory still creates the canonical source; this is test fixture
    serialization, not a historical application runtime or interpretation adapter.
    """
    with scoped.begin() as db:
        for name, value in (
            ("design_session", row),
            ("specification_revision", repository._revision_row(row.session_id, revision)),
        ):
            table = Table(name, MetaData(), autoload_with=db, resolve_fks=False)
            # Reflection exposes SQLite UUID columns as CHAR. Keep the existing
            # model bind processors for old columns, without selecting new ones.
            for column in table.c:
                column.type = value.__table__.c[column.name].type
            db.execute(table.insert().values(**{c.name: getattr(value, c.name) for c in table.c}))
    return row


@pytest.fixture
def engine(monkeypatch, capfd):
    if os.getenv("GITHUB_ACTIONS") != "true":
        pytest.skip(
            "NOT VERIFIED locally: B2 requires independently verified disposable PostgreSQL"
        )
    # No SQL DDL, migration, drop_all or fixture setup occurs until this succeeds.
    url = verified_ci_postgres()
    target = "head"
    expected_version = ScriptDirectory.from_config(
        Config(str(ROOT / "packages/persistence/alembic.ini"))
    ).get_current_head()
    control = create_database_engine(url)
    schema = "b2_" + uuid4().hex
    with control.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = _schema_url(url, schema)
    scoped = create_database_engine(scoped_url)
    monkeypatch.setenv("DATABASE_URL", scoped_url)
    cfg = Config(str(ROOT / "packages/persistence/alembic.ini"))
    try:
        command.upgrade(cfg, "0015_reference_verification")
        # Insert an actual old session/revision before the additive upgrade, retain exact bytes.
        client, _ = _client(scoped, role_registry=current_roles())
        with client:
            repository = client.app.state.service.repository
            with monkeypatch.context() as checkpoint:
                checkpoint.setattr(
                    repository,
                    "create_design_session",
                    lambda row, revision, **kw: seed_checkpoint_session(
                        repository, scoped, row, revision, **kw
                    ),
                )
                org, _, old_session = create_hierarchy(client)
            sid = old_session.json()["session_id"]
            before = old_session
        with scoped.connect() as db:
            old_bytes = db.scalar(text("SELECT snapshot::text FROM specification_revision LIMIT 1"))
        command.upgrade(cfg, target)
        if target == "head":
            command.check(cfg)
        command.current(cfg)
        # The current Roles guard now refuses first: the retained session references
        # RR-C25. Historical preparation downgrade guards have separate direct tests.
        retained = retention_snapshot(scoped)
        with pytest.raises(RuntimeError, match="Current Roles data requires reviewed retention"):
            command.downgrade(cfg, "0015_reference_verification")
        assert retention_snapshot(scoped) == retained
        if target == "head":
            command.check(cfg)
        with scoped.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == expected_version
            assert (
                db.scalar(text("SELECT snapshot::text FROM specification_revision LIMIT 1"))
                == old_bytes
            )
        client, _ = _client(scoped, role_registry=current_roles())
        with client:
            after = client.get(f"/sessions/{sid}", headers={"X-Organization-ID": org})
        assert after.status_code == 200 and after.json() == before.json()
        metadata_check = "PASS" if target == "head" else "deferred until test upgrades head"
        with capfd.disabled():
            print(
                "B2_DISPOSABLE_POSTGRES: container/cluster verified; "
                f"upgrade/current {expected_version} PASS; "
                f"head metadata check={metadata_check}; "
                "old revision bytes unchanged",
                flush=True,
            )
        yield scoped
    finally:
        scoped.dispose()
        # Only our validated, randomly named, newly created schema; never shared tables/databases.
        with control.begin() as db:
            db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        control.dispose()


def _schema_url(url, schema):
    # Only our generated ASCII identifier is used. Leave '=' unescaped to preserve the URL
    # through existing Alembic ConfigParser interpolation without altering shared env.py.
    assert schema.startswith("b2_") and len(schema) == 35
    assert all(c in "0123456789abcdef" for c in schema[3:])
    return url + "?options=-csearch_path=" + schema


def retention_snapshot(engine):
    """Exact retained bytes/hashes and schema objects; never print synthetic source payloads."""
    with engine.connect() as db:
        objects = tuple(
            db.execute(
                text("""
            SELECT 'relation', c.relname, c.relkind::text FROM pg_class c
              JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema()
            UNION ALL
            SELECT 'constraint', c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c
              JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname=current_schema()
            UNION ALL
            SELECT 'trigger', t.tgname, pg_get_triggerdef(t.oid) FROM pg_trigger t
              JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
              WHERE n.nspname=current_schema() AND NOT t.tgisinternal
            UNION ALL
            SELECT 'function', p.proname, pg_get_functiondef(p.oid) FROM pg_proc p
              JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=current_schema()
            ORDER BY 1,2,3
        """)
            )
        )
        rows = {
            model.__tablename__: tuple(
                dict(row)
                for row in db.execute(
                    select(model).order_by(*model.__table__.primary_key.columns)
                ).mappings()
            )
            for model in (GenerationPreparationRow, GenerationCommandRow)
        }
        return {
            "version": db.scalar(text("SELECT version_num FROM alembic_version")),
            "objects": objects,
            "rows": rows,
        }
