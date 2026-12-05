"""Cutoff admission invariants only. No model answers or parameter acceptance."""

from uuid import uuid4

from conftest import (
    ROOT,
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTokenVerifier,
    create_hierarchy,
)
from fastapi.testclient import TestClient
from jewelai_persistence import create_session_factory
from jewelai_persistence.models import (
    IterativeEditRow,
    MessageRow,
    SpecificationRevisionRow,
)
from sqlalchemy import func, select

from jewelai_api import create_app
from jewelai_api.settings import RuntimeSettings


def test_pre_enrichment_routes_have_no_message_or_inference_side_effect(engine):
    # An object with no model method is an execution canary, not a model answer.
    app = create_app(
        RuntimeSettings(repository_root=ROOT),
        engine=engine,
        token_verifier=FakeTokenVerifier(),
        asset_access_signer=FakeAssetAccessSigner(),
        asset_object_store=FakePrivateObjectStore(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=object(),
    )
    factory = create_session_factory(engine)

    def counts():
        with factory() as db:
            return tuple(
                db.scalar(select(func.count()).select_from(row))
                for row in (
                    MessageRow,
                    SpecificationRevisionRow,
                    IterativeEditRow,
                )
            )

    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        oid, _, session = create_hierarchy(client)
        sid = session.json()["session_id"]
        before = counts()
        request = dict(
            expected_revision_id=session.json()["current_revision_id"], content="raw input"
        )
        headers = {"X-Organization-ID": oid}
        response = client.post(f"/sessions/{sid}/text-intake", json=request, headers=headers)
        assert response.status_code == 410, response.text
        assert response.json()["detail"]["code"] == "retired_knowledge_contract"
        assert counts() == before
        response = client.post(f"/sessions/{sid}/iterative-edits", json=request, headers=headers)
        assert response.status_code == 409, response.text
        assert counts() == before
        stale = client.post(
            f"/sessions/{sid}/text-intake",
            json=dict(request, expected_revision_id=str(uuid4())),
            headers=headers,
        )
        assert stale.status_code == 409
        # Existing revision reader and tenant boundary remain in force.
        assert client.get(f"/sessions/{sid}/revisions", headers=headers).status_code == 200
        client.headers["Authorization"] = "Bearer test-other-user"
        assert (
            client.post(f"/sessions/{sid}/text-intake", json=request, headers=headers).status_code
            == 404
        )
        assert counts() == before
