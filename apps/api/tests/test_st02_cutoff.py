"""ST-02-only activation boundary; real scoped session timestamps, no old writes."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import (
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTextUnderstandingProvider,
    FakeTokenVerifier,
)
from fastapi.testclient import TestClient
from test_st02_round import ROOT, counts, first_get, read, revision, submit
from test_st02_round import candidate as candidate
from test_st02_round import config as config
from test_st02_round import start as start

from jewelai_api import create_app
from jewelai_api.settings import ArtifactVersions, RuntimeSettings, _st02_sessions_created_from


@contextmanager
def gated(ctx, cutoff):
    app = create_app(
        RuntimeSettings(
            database_url="sqlite+pysqlite://",
            repository_root=ROOT,
            artifacts=ArtifactVersions(questions="2.0.0", rules="2.0.0"),
            prompt_enrichment=ctx.config,
            first_turn_knowledge_release_id="test-first-turn-kb2",
            environment="preprod",
            st02_clarification_enabled=True,
            st02_clarification_sessions_created_from=cutoff,
        ),
        engine=ctx.engine,
        token_verifier=FakeTokenVerifier(),
        asset_access_signer=FakeAssetAccessSigner(),
        asset_object_store=FakePrivateObjectStore(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=FakeTextUnderstandingProvider(),
        conversation_model=ctx.model,
    )
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        yield SimpleNamespace(**(vars(ctx) | dict(client=client, app=app)))


def test_old_session_hidden_before_round_read_write_replay_or_inference(start, monkeypatch):
    ctx = start()
    before, total = revision(ctx), counts(ctx)
    created = ctx.app.state.service.get_session(ctx.sid, ctx.oid).created_at
    created = created.replace(tzinfo=UTC) if created.tzinfo is None else created
    calls = len(ctx.model.answer.calls), len(ctx.model.calls)
    with gated(ctx, created + timedelta(microseconds=1)) as restricted:

        def forbidden(*args):
            pytest.fail("Old session reached clarification or provider admission")

        for name in ("get", "replay", "post"):
            monkeypatch.setattr(restricted.app.state.clarification_rounds, name, forbidden)
        assert read(restricted).status_code == 404
        for action in ("admit", "send", "skip", "retry_delivery"):
            request = dict(schema_version="1.0.0", request_id=str(uuid4()), action=action)
            if action != "retry_delivery":
                request.update(expected_revision_id=str(before.revision_id))
            assert submit(restricted, request).status_code == 404
        assert first_get(restricted.client, ctx.sid, ctx.oid).json() == ctx.first
    assert revision(ctx) == before and counts(ctx) == total
    assert calls == (len(ctx.model.answer.calls), len(ctx.model.calls))


@pytest.mark.parametrize("delta", [timedelta(0), timedelta(microseconds=-1)])
def test_boundary_and_new_session_still_admit_and_reload(start, delta):
    ctx = start()
    created = ctx.app.state.service.get_session(ctx.sid, ctx.oid).created_at
    created = created.replace(tzinfo=UTC) if created.tzinfo is None else created
    with gated(ctx, created + delta) as allowed:
        preview = read(allowed)
        assert preview.status_code == 200, preview.json()
        response = submit(
            allowed,
            dict(
                schema_version="1.0.0",
                request_id=str(uuid4()),
                expected_revision_id=preview.json()["revision_id"],
                action="admit",
            ),
        )
        assert response.status_code == 201, response.json()
        assert response.json()["question"] is not None
        assert read(allowed).json() == response.json()


@pytest.mark.parametrize(
    "value",
    ["", "2026-12-03", "2026-12-03T11:19:00", "2026-12-03T11:19:00+02:00", "2026-02-30T11:19:00Z"],
)
def test_cutoff_parser_rejects_missing_timezone_and_invalid_dates(value):
    with pytest.raises(ValueError):
        _st02_sessions_created_from(value)


def test_preprod_requires_cutoff_local_defaults_and_environment_binding(monkeypatch):
    with pytest.raises(ValueError, match="cutoff"):
        RuntimeSettings(environment="preprod", st02_clarification_enabled=True)
    assert (
        RuntimeSettings(st02_clarification_enabled=True).st02_clarification_sessions_created_from
        is None
    )
    cutoff = datetime(2026, 12, 3, 11, 19, tzinfo=UTC)
    assert _st02_sessions_created_from("2026-12-03T11:19:00Z") == cutoff
    monkeypatch.setenv("ST02_CLARIFICATION_SESSIONS_CREATED_FROM", "2026-12-03T11:19:00Z")
    settings = RuntimeSettings.from_environment(
        require_oidc=False, require_asset_signer=False, require_generation_publisher=False
    )
    assert settings.st02_clarification_sessions_created_from == cutoff
