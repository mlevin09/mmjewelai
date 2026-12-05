"""Retired external text: current denial/history checks, never provider quality."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from jewelai_persistence import create_session_factory
from jewelai_persistence.llm_control import ControlUnavailable, LlmControlStore
from jewelai_persistence.models import (
    LlmActivationAuditRow,
    LlmEnvironmentRow,
)
from sqlalchemy import select

from jewelai_api.conversation_profiles import compose_conversation_model, select_profile
from jewelai_api.llm_admin import LlmAdminControl
from jewelai_api.settings import RuntimeSettings, _conversation_config


def test_external_profiles_rejected_before_client_composition(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("External text config must not construct a client")

    monkeypatch.setattr("httpx.Client", forbidden)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-unused")
    for engine in ("openai", "google"):
        raw = json.dumps(
            [
                dict(
                    engine=engine,
                    profile_id="external",
                    approved=True,
                    model="gpt-4o-mini-2024-07-18",
                )
            ]
        )
        for active in ("external", "disabled"):
            with pytest.raises(ValueError):
                select_profile(raw, active)
        monkeypatch.setenv("ST01_CONVERSATION_PROFILES_JSON", raw)
        monkeypatch.setenv("ST01_CONVERSATION_ACTIVE_PROFILE", "external")
        with pytest.raises(ValueError):
            _conversation_config()
        with pytest.raises(ValueError):
            compose_conversation_model(SimpleNamespace(provider=engine))
        with pytest.raises(ValueError):
            RuntimeSettings(conversation=SimpleNamespace(provider=engine))


def test_retired_external_control_history_is_read_only_and_cannot_admit(engine):
    factory = create_session_factory(engine)
    store = LlmControlStore(factory, "development")
    old_hash = "a" * 64
    row = store.initialize(old_hash)
    store.begin("retired-openai", str(row["revision"]), old_hash, uuid4())
    transition = store.claim(old_hash)
    store.finish(transition, True)

    def snapshot():
        with factory() as db:
            return [
                [
                    {c.name: str(getattr(row, c.name)) for c in table.__table__.columns}
                    for row in db.scalars(select(table)).all()
                ]
                for table in (LlmEnvironmentRow, LlmActivationAuditRow)
            ]

    before = snapshot()
    control = LlmAdminControl(factory, "development", "[]")
    observed = control.snapshot()
    assert observed["active_profile"] == "retired-openai"
    assert observed["serving_profile"] is None and observed["profiles"] == []
    assert not control.configured()
    with pytest.raises(ControlUnavailable):
        with control.store.admission(control.hash):
            pytest.fail("Retired external selection must not admit inference")
    assert snapshot() == before
