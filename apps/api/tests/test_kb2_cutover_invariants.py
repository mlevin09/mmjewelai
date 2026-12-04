"""Current-surface cutover invariants; historical L/F tests remain unchanged.

Synthetic published lexical fixture, local identity/model doubles, actual HTTP/DB.
This supplements rather than certifies equivalence to historical L/F plan policy.
"""

import json
import subprocess
import sys

import pytest
from conftest import ROOT
from jewelai_domain.dictionary import load_domain_dictionary
from jewelai_persistence import Base, create_session_factory
from jewelai_persistence.knowledge_kb import KbAdmin
from kb2_http_support import client_for, post, prepare
from sqlalchemy import JSON, Text, cast, event, select
from test_kb2_inline_transport import inline, send
from test_kb2_native_compat import CenterModel, native_view, publish_native_fixture, receipt_bytes

from jewelai_api.clarification_policy import Candidate
from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2
from jewelai_api.settings import PromptEnrichmentRuntimeConfig


def session_snapshot(engine, sid):
    """Every session-owned table, including pins/plans/receipts and session head."""
    result = {}
    with engine.connect() as db:
        for name, table in Base.metadata.tables.items():
            if "session_id" in table.c:
                columns = [
                    cast(column, Text).label(column.name)
                    if isinstance(column.type, JSON)
                    else column
                    for column in table.c
                ]
                rows = db.execute(select(*columns).where(table.c.session_id == sid)).mappings()
                result[name] = sorted(
                    json.dumps(dict(row), sort_keys=True, default=str) for row in rows
                )
    return result


def restart_in_child(engine, sid, oid, retained, before, *, native):
    """New interpreter opens the same DB without a model or legacy source package."""
    from pathlib import Path

    script = """
import json, sys
from uuid import UUID

# pytest adjusts its own sys.path, not the fresh interpreter's.
sys.path.insert(0, sys.argv[1])
from jewelai_persistence import create_database_engine
from kb2_http_support import client_for
from test_kb2_cutover_invariants import session_snapshot
from test_kb2_native_compat import native_view
from jewelai_api.settings import PromptEnrichmentRuntimeConfig
x=json.load(sys.stdin)
engine=create_database_engine(x['url'])
sid,oid=UUID(x['sid']),UUID(x['oid'])
assert session_snapshot(engine,sid)==x['before']
with client_for(engine,PromptEnrichmentRuntimeConfig(),None) as (client,app):
    state=(native_view(client,sid,oid) if x['native'] else
        app.state.prompt_enrichment_service.repository.get_current_revision(sid,oid).model_dump(mode='json'))
    assert state==x['retained']
assert session_snapshot(engine,sid)==x['before']
engine.dispose()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(Path(__file__).resolve().parent)],
        capture_output=True,
        text=True,
        input=json.dumps(
            dict(
                url=str(engine.url),
                sid=str(sid),
                oid=str(oid),
                retained=retained if native else retained.model_dump(mode="json"),
                before=before,
                native=native,
            )
        ),
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("boundary", ["first_turn", "correction"])
def test_kb2_staged_failure_rolls_back_all_session_rows_and_source(engine, monkeypatch, boundary):
    import jewelai_api.kb2_continuation as native

    publish_native_fixture(engine)
    model = CenterModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, _, first = prepare(
            client, app, "en", "I want a white gold ring with an oval center stone."
        )
        repo = app.state.prompt_enrichment_service.repository
        if boundary == "correction":
            assert post(client, sid, oid, first).status_code == 201
            retained = native_view(client, sid, oid)
            receipts = receipt_bytes(engine, sid)
            body = inline(retained, "Change the metal to platinum.")
        else:
            retained = repo.get_current_revision(sid, oid)
        before = session_snapshot(engine, sid)
        staged = set()

        def inserted(_conn, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith("INSERT INTO "):
                staged.add(statement.split()[2].strip('"'))

        event.listen(engine, "before_cursor_execute", inserted)
        try:
            with monkeypatch.context() as patch:
                if boundary == "first_turn":
                    original = repo.commit_initial_conversation_turn

                    def rejected(**kwargs):
                        verify = kwargs["verify"]

                        def reject_after_verification(reader):
                            verify(reader)
                            raise ValueError(
                                "Injected final snapshot rejection after staged source"
                            )

                        return original(**dict(kwargs, verify=reject_after_verification))

                    patch.setattr(repo, "commit_initial_conversation_turn", rejected)
                    failed = post(client, sid, oid, first)
                else:
                    original = native.Kb2CommandResponse

                    def rejected(**kwargs):
                        original(**kwargs)  # Actual final response validation after append/load.
                        raise ValueError("Injected final snapshot rejection after staged source")

                    patch.setattr(native, "Kb2CommandResponse", rejected)
                    failed = send(client, sid, oid, body)
                assert failed.status_code >= 400, failed.text
        finally:
            event.remove(engine, "before_cursor_execute", inserted)
        expected = {"message", "specification_revision"}
        expected.add(
            "initial_conversation_turn" if boundary == "first_turn" else "enrichment_cycle"
        )
        assert expected <= staged, staged
        assert session_snapshot(engine, sid) == before
        if boundary == "correction":
            assert receipt_bytes(engine, sid) == receipts
            assert native_view(client, sid, oid) == retained
            stale = dict(
                body, expected_head=dict(body["expected_head"], history_root_sha256="0" * 64)
            )
            assert send(client, sid, oid, stale).status_code == 409
            assert session_snapshot(engine, sid) == before
    # Reopen the actual persisted session with no model; a read cannot repair leakage.
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, app):
        assert session_snapshot(engine, sid) == before
        if boundary == "correction":
            assert native_view(client, sid, oid) == retained
        else:
            assert (
                app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid)
                == retained
            )

    restart_in_child(engine, sid, oid, retained, before, native=boundary == "correction")


class RussianCenterModel(CenterModel):
    def interpret(self, context):
        if (
            json.loads(context.turn_binding_json).get("contract_version")
            != "jewelai.us01.first-turn/3.0.0"
        ):
            return super().interpret(context)
        data = (
            ("jewelry_type", "ring", "Кольцо", "product"),
            ("metal.material", "gold", "золота", "product_body"),
            ("metal.color", "white", "белого", "product_body"),
            ("center_stone.material", "diamond", "алмаз", "center_stone"),
            ("center_stone.shape", "oval", "Овальный", "center_stone"),
            ("center_stone.setting", "prong_setting", "крапановой закрепке", "center_stone"),
            (
                "center_stone.dimensions",
                {
                    "length": {"value": 8, "unit": "mm"},
                    "width": {"value": 6, "unit": "mm"},
                    "depth": {"value": 4, "unit": "mm"},
                },
                "8 x 6 x 4 мм",
                "center_stone",
            ),
        )
        return SemanticProposalV2(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="creation",
            changes=tuple(
                SemanticChangeV2(
                    proposal_id=f"p{i}",
                    target=target,
                    value=value,
                    source_phrase=phrase,
                    component=component,
                    disposition="selection",
                )
                for i, (target, value, phrase, component) in enumerate(data)
            ),
        )


@pytest.mark.parametrize(
    "published_inflections", [False, True], ids=["canonical-only", "published-inflections"]
)
def test_kb2_original_j7_ru_correction_dimensions_output_and_reload(
    engine, monkeypatch, published_inflections
):
    """Original RU input; test-published canonical vocabulary is not live coverage."""
    import jewelai_parser.full_message as parser
    from first_turn_kb_fixtures import PIN, publish_source_fixture
    from jewelai_prompts.completion import CompletionRegistry

    import jewelai_api.kb2_continuation as native
    import jewelai_api.natural_turn as initial

    # Versioned test-only lexical variant rooted in the existing Dictionary, not
    # professional claims or a production catalog release. Includes no new values.
    factory = publish_source_fixture(engine, publish=False)
    dictionary = load_domain_dictionary(ROOT / "data/dictionary/v1.0.0.json")
    with factory.begin() as db:
        admin = KbAdmin(db, "test-cutover-invariants-1.0.0")
        for value, kind in (
            ("ring", "product_type"),
            ("gold", "metal"),
            ("white", "metal_color"),
            ("platinum", "metal"),
            ("diamond", "mineral"),
            ("oval", "shape"),
            ("prong_setting", "setting"),
        ):
            entry = dictionary[value]
            entity = {
                "diamond": "gem.diamond",
                "gold": "metal.gold",
                "platinum": "metal.platinum",
            }.get(value, "test.cutover-invariant." + value)
            admin.ensure_entity(
                entity,
                kind,
                parent_id=None,
                label_en=entry.canonical_terms.en,
                label_ru=entry.canonical_terms.ru,
            )
            for lang in ("en", "ru"):
                term = entity + "." + lang
                admin.draft_artifact(
                    "term",
                    term + "@1",
                    "TEST ONLY dictionary lexical fixture",
                    term_id=term,
                    entity_id=entity,
                    lang=lang,
                    text=getattr(entry.canonical_terms, lang),
                    kind="name",
                    is_preferred=True,
                    review_status="curated",
                    review_note="TEST ONLY, Dictionary lexical terms",
                )
        if published_inflections:
            # Exact original J7 source forms in an explicitly published TEST
            # variant. They are lexical test inputs, never production approval.
            for value, text in (
                ("gold", "золота"),
                ("white", "белого"),
                ("oval", "овальный"),
                ("prong_setting", "крапановой закрепке"),
                ("platinum", "платины"),
            ):
                entity = {"gold": "metal.gold", "platinum": "metal.platinum"}.get(
                    value, "test.cutover-invariant." + value
                )
                term = "test.cutover-invariant.inflection." + value
                admin.draft_artifact(
                    "term",
                    term + "@1",
                    "TEST ONLY original RU J7 source forms",
                    term_id=term,
                    entity_id=entity,
                    lang="ru",
                    text=text,
                    kind="synonym",
                    is_preferred=False,
                    review_status="curated",
                    review_note="TEST ONLY cutover-invariants/1.0.0; original F05 J7 fixture",
                )
        admin.publish(PIN, "TEST ONLY cutover-invariants/1.0.0; no professional claims")
    assert initial.parse_full_message is native.parse_full_message is parser.parse_full_message
    parsed_sources = []
    original = parser._lexical_candidates

    def observe(text, *args, **kwargs):
        parsed_sources.append(text)
        return original(text, *args, **kwargs)

    monkeypatch.setattr(parser, "_lexical_candidates", observe)
    model = RussianCenterModel(Candidate.load(ROOT))
    policy = CompletionRegistry.model_validate_json(
        (ROOT / "data/completion/preprod-no-defaults-1.0.0.json").read_bytes()
    )
    raw = (
        "Кольцо из белого золота. Овальный центральный алмаз в крапановой закрепке. "
        "Центральный камень 8 x 6 x 4 мм."
    )
    correction = "Кольцо из платины."
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model, completion_registry=policy) as (
        client,
        app,
    ):
        sid, oid, _, first = prepare(client, app, "ru", raw)
        accepted = post(client, sid, oid, first)
        assert accepted.status_code == 201, accepted.text
        before = native_view(client, sid, oid)
        design = before["revision"]["design"]
        center = design["center_stone"]
        if not published_inflections:
            # Canonical qualification is not authority for an unqualified source
            # spelling. Keep this negative boundary, rather than rewriting raw RU.
            with create_session_factory(engine)() as db:
                from jewelai_persistence.models import InitialConversationTurnRow

                outcomes = db.get(InitialConversationTurnRow, sid).input_payload[
                    "candidate_outcomes"
                ]
            gold = next(o for o in outcomes if o["proposed_target"] == "metal.material")
            assert gold["outcome"] == "UNRESOLVED" and gold["reason"] == "source_value_unresolved"
            assert gold["qualification"]["outcome"] == "reviewed_user_normalization"
            assert design["metal"]["material"] is None and design["metal"]["color"] is None
            assert center["shape"] is None and center["setting"] is None
            assert center["material"]["value"] == "diamond"
            assert [
                center["dimensions"]["value"][k]["value"] for k in ("length", "width", "depth")
            ] == [
                8,
                6,
                4,
            ]
            return
        assert design["metal"]["material"] is not None, accepted.text
        assert design["metal"]["material"]["value"] == "gold", accepted.text
        assert design["metal"]["color"]["value"] == "white", accepted.text
        for key, value in (
            ("material", "diamond"),
            ("shape", "oval"),
            ("setting", "prong_setting"),
        ):
            assert center[key]["value"] == value, accepted.text
        assert [
            center["dimensions"]["value"][k]["value"] for k in ("length", "width", "depth")
        ] == [8, 6, 4]
        receipts = receipt_bytes(engine, sid)
        changed = send(client, sid, oid, inline(before, correction))
        assert changed.status_code == 200 and changed.json()["outcome"] == "APPLIED", changed.text
        retained = changed.json()["current_state"]
        assert retained["revision"]["design"]["metal"]["material"]["value"] == "platinum"
        assert retained["revision"]["design"]["center_stone"] == center
        assert raw in parsed_sources and correction in parsed_sources
        headers = {"X-Organization-ID": str(oid)}
        path = f"/v1/sessions/{sid}/prompt-enrichment"
        output = client.get(
            path + "/final-output?output_version=7.0.0",
            headers=dict(headers, **{"If-Match": retained["current_frame"]["history_root_sha256"]}),
        )
        assert output.status_code == 200, output.text
        assert output.json()["canonical_revision"] == retained["revision"]
        assert "platinum" in output.json()["prompt_text"]
        assert receipt_bytes(engine, sid) == receipts
        persisted = session_snapshot(engine, sid)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None, completion_registry=policy) as (
        client,
        _,
    ):
        assert native_view(client, sid, oid) == retained
        assert (
            client.get(
                path + "/final-output?output_version=7.0.0",
                headers=dict(
                    headers, **{"If-Match": retained["current_frame"]["history_root_sha256"]}
                ),
            ).json()
            == output.json()
        )
        assert session_snapshot(engine, sid) == persisted
