"""Actual migration/HTTP story proof only behind the unchanged disposable PG gate."""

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


@pytest.mark.parametrize("journey", ["mixed_stones", "clarification_round"])
def test_kb2_published_postgres_story_and_round(monkeypatch, journey):
    if os.getenv("GITHUB_ACTIONS") != "true":
        pytest.skip("NOT VERIFIED locally: independently verified disposable PostgreSQL required")
    url = verified_ci_postgres()  # Actual container + cluster identity before any DDL.
    control = create_database_engine(url)
    schema = "st12_" + uuid4().hex
    with control.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = url + "?options=-csearch_path=" + schema
    engine = create_database_engine(scoped_url)
    monkeypatch.setenv("DATABASE_URL", scoped_url)
    try:
        command.upgrade(Config(str(ROOT / "packages/persistence/alembic.ini")), "head")
        if journey == "mixed_stones":
            from test_kb2_input_runtime import (
                test_original_mixed_stones_real_http_keeps_three_neutral_groups,
            )

            test_original_mixed_stones_real_http_keeps_three_neutral_groups(engine)
        else:
            from test_kb2_stories_http import test_kb2_first_turn_answer_skip_conflict_reload

            test_kb2_first_turn_answer_skip_conflict_reload(engine, "en", 0)
    finally:
        engine.dispose()
        with control.begin() as db:
            db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        control.dispose()
