"""Changed compatibility storage paths behind the existing disposable PG gate."""

import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from conftest import ROOT
from disposable_postgres import verified_ci_postgres
from jewelai_persistence import create_database_engine
from sqlalchemy import text

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("journey", ["correct_reload", "keep_release", "completion"])
def test_kb2_native_postgres(monkeypatch, journey):
    if os.getenv("GITHUB_ACTIONS") != "true":
        pytest.skip("NOT VERIFIED locally: independently verified disposable PostgreSQL required")
    url = verified_ci_postgres()
    control = create_database_engine(url)
    schema = "st12_native_" + uuid4().hex
    with control.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = url + "?options=-csearch_path=" + schema
    engine = create_database_engine(scoped_url)
    monkeypatch.setenv("DATABASE_URL", scoped_url)
    try:
        command.upgrade(Config(str(ROOT / "packages/persistence/alembic.ini")), "head")
        from test_kb2_native_compat import (
            test_kb2_native_completion_uses_existing_policy_and_no_canonical_defaults,
            test_kb2_native_keep_consent_retains_source_and_reloads,
            test_kb2_native_multistone_round_correction_output_reload,
        )

        if journey == "correct_reload":
            test_kb2_native_multistone_round_correction_output_reload(engine, "en")
        elif journey == "keep_release":
            test_kb2_native_keep_consent_retains_source_and_reloads(engine)
        else:
            test_kb2_native_completion_uses_existing_policy_and_no_canonical_defaults(engine)
    finally:
        engine.dispose()
        with control.begin() as db:
            db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        control.dispose()
