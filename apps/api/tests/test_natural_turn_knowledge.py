"""Actual HTTP/SQL first-turn evidence; model calls are injected, never live acceptance."""

import json

import pytest
from first_turn_kb_fixtures import PIN, publish_source_fixture
from jewelai_persistence import create_session_factory
from jewelai_persistence.knowledge_kb import KbAdmin
from jewelai_persistence.models import InitialConversationTurnRow, MessageRow
from sqlalchemy import event, func, select
from test_natural_turn import EN, RU, Model, get, post, prepare, real_client
from test_professional_knowledge_http import real_config as real_config


@pytest.mark.parametrize("locale,text", [("en", EN), ("ru", RU)])
def test_published_kb2_is_read_by_actual_first_turn(engine, real_config, monkeypatch, locale, text):
    from jewelai_api.first_turn_knowledge import FirstTurnKnowledge

    publish_source_fixture(engine)
    queries = []
    reads = []
    recording = False
    original = FirstTurnKnowledge.validate_sources

    def capture(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        reads.append(result)
        return result

    monkeypatch.setattr(FirstTurnKnowledge, "validate_sources", capture)

    def trace(_conn, _cursor, statement, _parameters, _context, _many):
        if "kb_" in statement:
            if recording and engine.dialect.name == "postgresql":
                assert _conn.exec_driver_sql("SHOW transaction_read_only").scalar() == "on"
            queries.append(statement)

    model = Model()
    event.listen(engine, "before_cursor_execute", trace)
    try:
        with real_client(engine, real_config, conversation_model=model) as (client, app, _):
            sid, oid, _, request = prepare(client, app, locale, text)
            queries.clear()
            recording = True
            response = post(client, sid, oid, request)
            body = response.json()
            print(
                "FIRST_TURN_KB2_HTTP",
                json.dumps(
                    {
                        "database": engine.dialect.name,
                        "locale": locale,
                        "status": response.status_code,
                        "kb2_queries": len(queries),
                        "reply": body.get("delivered_reply"),
                        "state": body.get("current_revision", {}).get("design"),
                    },
                    ensure_ascii=False,
                ),
            )
            assert response.status_code == 201, body
            assert queries, "Production first turn never queried KB2"
            assert any("kb_term_revision" in q for q in queries)
            assert any("kb_claim_revision" in q for q in queries)
            assert all(q.lstrip().upper().startswith("SELECT") for q in queries)
            assert len(reads) == 1
            release, sources = reads[0]
            assert release["release_id"] == PIN
            sapphire = next(s for s in sources if s.outcome == "qualified_read")
            assert {t.entity_id for t in sapphire.terms.candidates} == {"gem.corundum.sapphire"}
            assert sapphire.claims.claims
            assert all(
                c.status == "VERIFIED"
                and c.evidence_revision_ids
                and c.release_id == PIN
                and "prompt" in c.allowed_uses
                for c in sapphire.claims.claims
            )
            print(
                "FIRST_TURN_KB2_QUERY",
                json.dumps(
                    {
                        "database": engine.dialect.name,
                        "locale": locale,
                        "release_id": release["release_id"],
                        "checksum": release["checksum"],
                        "policy_revision_ids": release["policy_revision_ids"],
                        "outcomes": [s.outcome for s in sources],
                        "claim_ids": [c.claim_id for c in sapphire.claims.claims],
                        "evidence_ids": sorted(
                            {e for c in sapphire.claims.claims for e in c.evidence_revision_ids}
                        ),
                        "sql_tables": sorted(
                            {
                                token
                                for q in queries
                                for token in q.split()
                                if token.startswith("kb_") and "." not in token
                            }
                        ),
                    },
                    ensure_ascii=False,
                ),
            )
            assert body["delivered_reply"]["origin"] == "model"
            state = body["current_revision"]["design"]
            assert state["jewelry_type"]["value"] == "earrings"
            assert state["metal"]["material"]["value"] == "gold"
            assert state["metal"]["color"]["value"] == "white"
            assert state["center_stone"]["material"] is None and state["side_stones"] == []
            queries.clear()
            assert get(client, sid, oid).json() == body
            assert post(client, sid, oid, request).json() == body
            assert not queries  # Historical replay never rebinds current Knowledge.
        with real_client(engine, real_config, knowledge_release_id=None) as (client, _, _):
            assert get(client, sid, oid).json() == body
            assert post(client, sid, oid, request).json() == body
            assert not queries and len(reads) == 1
    finally:
        event.remove(engine, "before_cursor_execute", trace)


@pytest.mark.parametrize("pin", [None, "unpublished"])
def test_missing_or_unpublished_kb2_fails_before_model_or_writes(engine, real_config, pin):
    publish_source_fixture(engine, publish=False)
    model = Model()
    with real_client(engine, real_config, conversation_model=model, knowledge_release_id=pin) as (
        client,
        app,
        _,
    ):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        response = post(client, sid, oid, request)
        print(
            "FIRST_TURN_KB2_NEGATIVE",
            json.dumps(
                {
                    "database": engine.dialect.name,
                    "pin": pin,
                    "status": response.status_code,
                    "body": response.json(),
                    "model_calls": len(model.calls),
                }
            ),
        )
        assert response.status_code == 503, response.json()
        assert model.calls == []
        assert_no_turn_writes(app, sid, oid, parent)


def assert_no_turn_writes(app, sid, oid, parent):
    repo = app.state.prompt_enrichment_service.repository
    assert repo.get_current_revision(sid, oid) == parent
    with create_session_factory(app.state.engine)() as db:
        for table in (InitialConversationTurnRow, MessageRow):
            assert (
                db.scalar(select(func.count()).select_from(table).where(table.session_id == sid))
                == 0
            )


def test_release_retired_during_interpretation_cannot_commit(engine, real_config):
    publish_source_fixture(engine)
    model = Model()
    original = model.interpret

    def retire(context):
        with create_session_factory(engine).begin() as db:
            KbAdmin(db, "test-first-turn").retire(PIN, "test unavailable after initial check")
        return original(context)

    model.interpret = retire
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "ru", RU)
        assert post(client, sid, oid, request).status_code == 503
        assert len(model.calls) == 1
        assert_no_turn_writes(app, sid, oid, parent)


def test_knowledge_permission_failure_cannot_fall_back_to_kb1(engine, real_config):
    publish_source_fixture(engine)
    with create_session_factory(engine).begin() as db:
        KbAdmin(db, "test-first-turn").register_caller(
            "semantic_orchestrator", "test permission removed", ["release_metadata", "resolve"]
        )
    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        assert post(client, sid, oid, request).status_code == 503
        assert len(model.calls) == 1  # No delivery after purpose=prompt is denied.
        assert_no_turn_writes(app, sid, oid, parent)


def test_published_release_without_qualification_is_not_usable(engine, real_config):
    # Publication of an empty composition does not qualify it for first-turn prompt use.
    factory = publish_source_fixture(engine)
    with factory.begin() as db:
        KbAdmin(db, "test-first-turn").publish(
            "empty-release", "no claims or qualification", base_release_id=None
        )
    model = Model()
    with real_client(
        engine, real_config, conversation_model=model, knowledge_release_id="empty-release"
    ) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        assert post(client, sid, oid, request).status_code == 503
        assert not model.calls
        assert_no_turn_writes(app, sid, oid, parent)


@pytest.mark.parametrize("pin", ["active", "", " x", "x ", "x" * 81])
def test_first_turn_pin_is_explicit(pin):
    from jewelai_api.settings import RuntimeSettings

    with pytest.raises(ValueError, match="explicit published release"):
        RuntimeSettings(first_turn_knowledge_release_id=pin)
