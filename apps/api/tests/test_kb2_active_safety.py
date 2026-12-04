"""Shipped KB2 permission and retired-source fences, not historical acceptance."""

import pytest
from conftest import ROOT
from first_turn_kb_fixtures import PIN
from jewelai_domain.kb_contract import KnowledgeKbError
from jewelai_domain.retired_knowledge import RetiredKnowledgeContract
from jewelai_persistence.knowledge_kb import KnowledgeApi
from kb2_http_support import client_for, post, prepare
from kb2_story_fixtures import publish_story_fixture
from test_kb2_cutover_invariants import session_snapshot
from test_kb2_stories_http import StoryModel

from jewelai_api.clarification_policy import Candidate
from jewelai_api.settings import PromptEnrichmentRuntimeConfig


def test_published_kb2_permissions_pin_and_product_state_are_separate(engine):
    factory = publish_story_fixture(engine)
    api = KnowledgeApi(factory, "semantic_orchestrator")
    release = api.get_release(PIN)
    assert release["available"] and release["checksum"]
    assert release["policy_revision_ids"] and release["validation_profile_revision_ids"]
    claims = api.get_claims("gem.corundum.ruby", "prompt", PIN)
    assert claims.claims
    assert all(
        c.release_id == PIN
        and c.status == "VERIFIED"
        and "prompt" in c.allowed_uses
        and c.evidence_revision_ids
        for c in claims.claims
    )
    denied = KnowledgeApi(factory, "unapproved-test-caller")
    with pytest.raises(KnowledgeKbError):
        denied.get_claims("gem.corundum.ruby", "prompt", PIN)
    with pytest.raises(KnowledgeKbError):
        api.get_claims("gem.corundum.ruby", "prompt", "missing-test-release")


def test_retired_source_rejects_after_generic_message_without_orphan_command(engine, monkeypatch):
    publish_story_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, _, first = prepare(client, app, "en", "I want earrings.")
        accepted = post(client, sid, oid, first)
        assert accepted.status_code == 201
        source = client.post(
            f"/sessions/{sid}/messages",
            headers={"X-Organization-ID": str(oid)},
            json={"content": "Change the metal to gold."},
        )
        assert source.status_code == 201
        repo = app.state.prompt_enrichment_service.repository
        revision = repo.get_current_revision(sid, oid)
        before = session_snapshot(engine, sid)

        def forbidden(*args, **kwargs):
            pytest.fail("Retired source attempted a Knowledge 1.x load")

        monkeypatch.setattr(app.state.prompt_enrichment_service, "_load_release", forbidden)
        response = client.post(
            f"/v1/sessions/{sid}/prompt-enrichment/corrections",
            headers={"X-Organization-ID": str(oid)},
            json=dict(
                expected_revision_id=str(revision.revision_id),
                message_id=source.json()["message_id"],
            ),
        )
        assert response.status_code == 410, response.text
        assert response.json()["detail"]["state_changed"] is False
        assert session_snapshot(engine, sid) == before
        # The generic Message is an explicit separate command; rejection must not
        # append a cycle/revision/extra Message or misreport a successful correction.
        with pytest.raises(RetiredKnowledgeContract):
            app.state.prompt_enrichment_service.build_preparation_source(repo, sid, oid)
        assert session_snapshot(engine, sid) == before
