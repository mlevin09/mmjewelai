"""Changed KB2-native routes with real persisted HTTP; no billable provider."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import ROOT
from kb2_http_support import client_for, command, post, prepare, submit
from kb2_story_fixtures import publish_story_fixture
from test_kb2_stories_http import StoryModel, start

from jewelai_api.clarification_policy import Candidate
from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2
from jewelai_api.settings import PromptEnrichmentRuntimeConfig


def publish_native_fixture(engine):
    # TEST ONLY native-compat/1.0.0: KB2's seed uses бриллиант, whereas the
    # governed lexical canonical value diamond uses алмаз. No production claim
    # or release is changed; qualification still runs through a published release.
    return publish_story_fixture(
        engine,
        additional_terms=(("test.native-compat-1.0.0.diamond.ru", "gem.diamond", "ru", "алмаз"),),
    )


def test_kb2_native_corrects_saved_fact_and_reloads(engine):
    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        headers = {"X-Organization-ID": str(ctx.oid)}
        path = f"/v1/sessions/{ctx.sid}/prompt-enrichment"
        state = client.get(path + "/state?workflow_version=4.0.0", headers=headers)
        assert state.status_code == 200, state.text
        before = state.json()
        message = client.post(
            f"/sessions/{ctx.sid}/messages",
            headers=headers,
            json={"content": "Change the metal to platinum."},
        )
        assert message.status_code == 201, message.text
        command = dict(
            schema_version="4.0.0",
            request_id=str(uuid4()),
            message_id=message.json()["message_id"],
            expected_head=before["current_frame"],
        )
        response = client.post(path + "/corrections", headers=headers, json=command)
        assert response.status_code == 201 or response.status_code == 200, response.text
        result = response.json()
        assert result["outcome"] == "APPLIED", result
        assert (
            result["current_state"]["revision"]["design"]["metal"]["material"]["value"]
            == "platinum"
        )
        assert (
            result["current_state"]["revision"]["design"]["metal"]["color"]
            == before["revision"]["design"]["metal"]["color"]
        )
        assert client.post(path + "/corrections", headers=headers, json=command).json()["replayed"]
        # Generic applicability control: a formerly relevant root question cannot
        # survive a governed product correction for which that field does not apply.
        _, changed = send_native(
            client, ctx.sid, ctx.oid, result["current_state"], "Change the product to a ring."
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["outcome"] == "APPLIED", changed.text
        assert changed.json()["current_state"]["question"] is None
        sid, oid, retained = ctx.sid, ctx.oid, changed.json()["current_state"]
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        response = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/state?workflow_version=4.0.0",
            headers={"X-Organization-ID": str(oid)},
        )
        assert response.status_code == 200, response.text
        assert response.json() == retained


class MultiStoneModel(StoryModel):
    def interpret(self, context):
        if (
            json.loads(context.turn_binding_json).get("contract_version")
            != "jewelai.us01.first-turn/3.0.0"
        ):
            return super().interpret(context)
        ru = context.locale == "ru"
        changes = []

        def add(target, value, quote, component="product_body", group=(), disposition="selection"):
            changes.append(
                SemanticChangeV2(
                    proposal_id=f"p{len(changes)}",
                    target=target,
                    value=value,
                    source_phrase=quote,
                    component=component,
                    group_sources=group,
                    disposition=disposition,
                )
            )

        add("jewelry_type", "earrings", "серьги" if ru else "earrings", "product")
        add("metal.material", "gold", "золото" if ru else "gold")
        add("metal.color", "white", "белый" if ru else "white")
        add("metal.purity", {"value": 18.0, "unit": "karat"}, "18K")
        for material, noun, shape, modifier in (
            ("sapphire", "сапфирами" if ru else "sapphires", "oval", "овал" if ru else "oval"),
            (
                "diamond",
                "бриллиантами" if ru else "diamonds",
                "round",
                "круглыми" if ru else "round brilliant-cut",
            ),
            (
                "diamond",
                "бриллиантами" if ru else "diamonds",
                "pear",
                "грушевидными" if ru else "pear-shaped",
            ),
        ):
            group = (noun, modifier)
            add("stone.material", material, noun, "stone", group)
            add("stone.shape", shape, modifier, "stone", group)
        add(
            "construction.earring.back_or_closure",
            "unresolved",
            "легко надевать" if ru else "easy to put on",
            "product",
            disposition="uncertain",
        )
        return SemanticProposalV2(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="creation",
            changes=tuple(changes),
        )


def receipt_bytes(engine, sid):
    from jewelai_persistence import create_session_factory
    from jewelai_persistence.models import ClarificationRoundTurnRow, InitialConversationTurnRow
    from sqlalchemy import Text, cast, select

    with create_session_factory(engine)() as db:
        initial = tuple(
            db.execute(
                select(
                    cast(InitialConversationTurnRow.input_payload, Text),
                    cast(InitialConversationTurnRow.reply_payload, Text),
                    InitialConversationTurnRow.input_hash,
                    InitialConversationTurnRow.reply_hash,
                ).where(InitialConversationTurnRow.session_id == sid)
            ).one()
        )
        rounds = tuple(
            tuple(row)
            for row in db.execute(
                select(
                    cast(ClarificationRoundTurnRow.payload, Text),
                    cast(ClarificationRoundTurnRow.delivery_payload, Text),
                    ClarificationRoundTurnRow.payload_hash,
                    ClarificationRoundTurnRow.delivery_hash,
                )
                .where(ClarificationRoundTurnRow.session_id == sid)
                .order_by(ClarificationRoundTurnRow.sequence)
            )
        )
        return initial, rounds


def native_view(client, sid, oid):
    path = f"/v1/sessions/{sid}/prompt-enrichment"
    headers = {"X-Organization-ID": str(oid)}
    response = client.get(path + "/state?workflow_version=4.0.0", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def send_native(client, sid, oid, view, text, *, route="corrections", **extra):
    headers = {"X-Organization-ID": str(oid)}
    message = client.post(f"/sessions/{sid}/messages", headers=headers, json={"content": text})
    assert message.status_code == 201, message.text
    request = dict(
        schema_version="4.0.0",
        request_id=str(uuid4()),
        message_id=message.json()["message_id"],
        expected_head=view["current_frame"],
        **extra,
    )
    response = client.post(
        f"/v1/sessions/{sid}/prompt-enrichment/{route}", headers=headers, json=request
    )
    return request, response


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_native_multistone_round_correction_output_reload(engine, locale):
    publish_native_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = MultiStoneModel(candidate)
    raw = (
        (
            "Хочу серьги; металл золото, белый, 18K. Камни: овал сапфирами, "
            "круглыми и грушевидными бриллиантами. Хочу легко надевать."
        )
        if locale == "ru"
        else (
            "I want 18K white gold earrings with oval sapphires, round brilliant-cut and "
            "pear-shaped diamonds that are easy to put on."
        )
    )
    model.target = candidate.fields[0]["target"]
    model.phrase = "легко надевать" if locale == "ru" else "easy to put on"
    model.explicit = None
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, parent, request = prepare(client, app, locale, raw)
        first = post(client, sid, oid, request)
        assert first.status_code == 201, first.text
        first = first.json()
        ctx = SimpleNamespace(
            client=client,
            app=app,
            engine=engine,
            sid=sid,
            oid=oid,
            model=model,
            candidate=candidate,
        )
        groups = first["current_revision"]["design"]["stone_groups"]
        assert len(groups) == 3, first
        assert {
            (g["stones"]["material"]["value"], g["stones"]["shape"]["value"]) for g in groups
        } == {("sapphire", "oval"), ("diamond", "round"), ("diamond", "pear")}
        assert all(g["quantity"] is None for g in groups)
        admitted = submit(ctx, command(ctx, action="admit"))
        assert admitted.status_code == 201, admitted.text
        option = admitted.json()["question"]["options"][0]
        round_request = command(ctx, option_id=option["id"])
        answer = submit(ctx, round_request)
        assert answer.status_code == 201, answer.text
        assert answer.json()["outcome"] == "APPLIED", answer.text
        old_receipts = receipt_bytes(engine, sid)
        before = native_view(client, sid, oid)
        change = (
            "Изменить металл на платина." if locale == "ru" else "Change the metal to platinum."
        )
        correction, response = send_native(client, sid, oid, before, change)
        assert response.status_code == 200, response.text
        after = response.json()["current_state"]
        assert response.json()["outcome"] == "APPLIED", response.text
        assert after["revision"]["design"]["metal"]["material"]["value"] == "platinum"
        assert after["revision"]["design"]["stone_groups"] == groups
        assert (
            after["revision"]["design"]["metal"]["purity"]
            == before["revision"]["design"]["metal"]["purity"]
        )
        assert (
            after["revision"]["design"]["metal"]["color"]
            == before["revision"]["design"]["metal"]["color"]
        )
        assert after["question"] is None
        assert not any(
            o["canonical_target"] == candidate.fields[0]["target"] for o in after["unresolved"]
        )
        headers = {"X-Organization-ID": str(oid)}
        path = f"/v1/sessions/{sid}/prompt-enrichment"
        replay = client.post(path + "/corrections", headers=headers, json=correction)
        assert replay.status_code == 200 and replay.json()["replayed"], replay.text
        stale = dict(correction, request_id=str(uuid4()))
        assert client.post(path + "/corrections", headers=headers, json=stale).status_code == 409
        output = client.get(
            path + "/final-output?output_version=7.0.0",
            headers=dict(headers, **{"If-Match": after["current_frame"]["history_root_sha256"]}),
        )
        assert output.status_code == 200, output.text
        assert output.json()["canonical_revision"] == after["revision"]
        assert "platinum" in output.json()["prompt_text"]
        assert (
            len(
                [
                    d
                    for d in output.json()["specification"]
                    if d["target"].startswith("stone_groups.")
                ]
            )
            >= 6
        )
        assert client.get(path + "/clarification-round", headers=headers).status_code == 409
        assert submit(ctx, round_request).json() == answer.json()
        changed_round = dict(round_request, request_id=str(uuid4()))
        assert submit(ctx, changed_round).status_code == 409
        assert (
            client.get(path + "/first-turn?turn_version=2.0.0", headers=headers).json()["evidence"]
            == first["evidence"]
        )
        unauthorized = client.post(
            path + "/corrections",
            headers=dict(headers, Authorization="Bearer test-outsider"),
            json=correction,
        )
        assert unauthorized.status_code in {403, 404}, unauthorized.text
        assert receipt_bytes(engine, sid) == old_receipts
        retained = after
        print(
            "KB2_NATIVE_EVIDENCE",
            json.dumps(
                dict(
                    locale=locale,
                    raw=raw,
                    first=first,
                    round=answer.json(),
                    before=before,
                    command=correction,
                    response=response.json(),
                    output=output.json(),
                ),
                ensure_ascii=False,
            ),
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, app):
        assert native_view(client, sid, oid) == retained
        conversation = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/conversation",
            headers={"X-Organization-ID": str(oid)},
        )
        assert conversation.status_code == 200, conversation.text
        assert conversation.json()["revision"] == retained["revision"]


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_native_answer_conflict_skip_and_reload(engine, locale):
    publish_native_fixture(engine)
    candidate = Candidate.load(ROOT)
    model = StoryModel(candidate)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, locale, 0, model)
        sid, oid = ctx.sid, ctx.oid
        before = native_view(client, sid, oid)
        options = before["question"]["options"]
        # Typed and selected disagreement is a durable no-write clarification.
        request, response = send_native(
            client,
            sid,
            oid,
            before,
            options[1]["label"],
            route="clarification-answers",
            decision="SELECT_OPTION",
            selected_option_id=options[0]["id"],
            question_id=before["question"]["id"],
        )
        assert response.status_code == 200, response.text
        assert response.json()["outcome"] == "CLARIFY"
        conflict = response.json()["current_state"]
        assert conflict["revision"] == before["revision"]
        assert conflict["question"] is not None
        skip, response = send_native(
            client,
            sid,
            oid,
            conflict,
            "Пропустить" if locale == "ru" else "Skip",
            route="clarification-answers",
            decision="SKIP",
            question_id=conflict["question"]["id"],
        )
        assert response.status_code == 200, response.text
        assert response.json()["outcome"] == "SKIP"
        skipped = response.json()["current_state"]
        assert skipped["revision"] == before["revision"] and skipped["question"] is None
        _, response = send_native(
            client,
            sid,
            oid,
            skipped,
            "Спасибо, пока всё." if locale == "ru" else "Thanks, that's all.",
        )
        assert response.status_code == 200, response.text
        retained = response.json()["current_state"]
        assert retained["revision"] == before["revision"] and retained["question"] is None
        # Replay is decided before CAS, even after a later immutable turn.
        replay = client.post(
            f"/v1/sessions/{sid}/prompt-enrichment/clarification-answers",
            headers={"X-Organization-ID": str(oid)},
            json=skip,
        )
        assert replay.status_code == 200 and replay.json()["replayed"], replay.text
        assert replay.json()["current_state"] == skipped
        cause = retained["resumable"][0]
        _, resumed = send_native(
            client,
            sid,
            oid,
            retained,
            "Возобновить" if locale == "ru" else "Resume",
            route=f"clarifications/{cause['cause_id']}/resume",
            resume_kind=cause["resume_kind"],
            cause_id=cause["cause_id"],
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["outcome"] == "RESUMED"
        retained = resumed.json()["current_state"]
        assert retained["question"] is not None and retained["revision"] == before["revision"]
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        assert native_view(client, sid, oid) == retained


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_kb2_native_answer_selection_source_and_unknown(engine, locale):
    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, locale, 0, model)
        before = native_view(client, ctx.sid, ctx.oid)
        option = before["question"]["options"][0]
        _, response = send_native(
            client,
            ctx.sid,
            ctx.oid,
            before,
            option["label"],
            route="clarification-answers",
            decision="SELECT_OPTION",
            selected_option_id=option["id"],
            question_id=before["question"]["id"],
        )
        assert response.status_code == 200, response.text
        after = response.json()["current_state"]
        assert response.json()["outcome"] == "APPLIED", response.text
        assert (
            after["revision"]["design"]["construction"]["earring"]["back_or_closure"]["value"]
            == "screw_back"
        )
        assert after["revision"]["design"]["metal"] == before["revision"]["design"]["metal"]
        assert after["question"] is None
        ctx2 = start(client, app, engine, locale, 0, model)
        before2 = native_view(client, ctx2.sid, ctx2.oid)
        _, typed = send_native(
            client,
            ctx2.sid,
            ctx2.oid,
            before2,
            option["label"],
            route="clarification-answers",
            decision="SELECT_OPTION",
            question_id=before2["question"]["id"],
        )
        assert typed.status_code == 200, typed.text
        assert (
            typed.json()["current_state"]["revision"]["design"]["construction"]["earring"][
                "back_or_closure"
            ]["value"]
            == "screw_back"
        )
        ctx3 = start(client, app, engine, locale, 0, model)
        before3 = native_view(client, ctx3.sid, ctx3.oid)
        _, unknown = send_native(
            client,
            ctx3.sid,
            ctx3.oid,
            before3,
            "Не знаю" if locale == "ru" else "I don't know",
            route="clarification-answers",
            decision="SELECT_OPTION",
            question_id=before3["question"]["id"],
        )
        assert unknown.status_code == 200, unknown.text
        assert unknown.json()["outcome"] == "UNKNOWN", unknown.text
        assert unknown.json()["current_state"]["revision"] == before3["revision"]
        assert unknown.json()["current_state"]["question"] is None


class CenterModel(StoryModel):
    def interpret(self, context):
        if (
            json.loads(context.turn_binding_json).get("contract_version")
            != "jewelai.us01.first-turn/3.0.0"
        ):
            return super().interpret(context)
        return SemanticProposalV2(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="creation",
            changes=tuple(
                SemanticChangeV2(
                    proposal_id=f"p{i}",
                    target=target,
                    value=value,
                    source_phrase=quote,
                    component=component,
                    disposition="selection",
                )
                for i, (target, value, quote, component) in enumerate(
                    (
                        ("jewelry_type", "ring", "ring", "product"),
                        ("metal.material", "gold", "gold", "product_body"),
                        ("metal.color", "white", "white", "product_body"),
                        ("center_stone.shape", "oval", "oval", "center_stone"),
                    )
                )
            ),
        )


def test_kb2_native_keep_consent_retains_source_and_reloads(engine):
    publish_native_fixture(engine)
    model = CenterModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, _, request = prepare(
            client,
            app,
            "en",
            "I want a white gold ring with an oval center stone. Keep the center stone unchanged.",
        )
        first = post(client, sid, oid, request)
        assert first.status_code == 201, first.text
        before = native_view(client, sid, oid)
        assert before["protection"], before
        correction, result = send_native(
            client, sid, oid, before, "Change the center stone shape to round."
        )
        assert result.status_code == 200, result.text
        deferred = result.json()["current_state"]
        assert result.json()["outcome"] == "DEFERRED", result.text
        assert deferred["revision"] == before["revision"]
        offer = deferred["pending"][0]["offer_id"]
        request, accepted = send_native(
            client,
            sid,
            oid,
            deferred,
            "Yes",
            route="clarification-answers",
            decision="ACCEPT",
            offer_id=offer,
        )
        assert accepted.status_code == 200, accepted.text
        retained = accepted.json()["current_state"]
        assert accepted.json()["outcome"] == "APPLIED", accepted.text
        shape = retained["revision"]["design"]["center_stone"]["shape"]
        assert shape["value"] == "round"
        assert shape["source"]["message_id"] == correction["message_id"]
        assert retained["revision"]["design"]["metal"] == before["revision"]["design"]["metal"]
        assert retained["protection"] == before["protection"] and not retained["pending"]
        _, again = send_native(client, sid, oid, retained, "Change the center stone shape to pear.")
        assert again.status_code == 200 and again.json()["outcome"] == "DEFERRED", again.text
        retained = again.json()["current_state"]
        _, declined = send_native(
            client,
            sid,
            oid,
            retained,
            "No",
            route="clarification-answers",
            decision="REJECT",
            offer_id=retained["pending"][0]["offer_id"],
        )
        assert declined.status_code == 200, declined.text
        retained = declined.json()["current_state"]
        assert not retained["pending"]
        cause = retained["resumable"][0]
        _, resumed = send_native(
            client,
            sid,
            oid,
            retained,
            "Resume",
            route=f"clarifications/{cause['cause_id']}/resume",
            resume_kind=cause["resume_kind"],
            cause_id=cause["cause_id"],
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["outcome"] == "RESUMED"
        retained = resumed.json()["current_state"]
        assert retained["pending"][0]["value"] == "pear"
        assert retained["revision"]["design"]["center_stone"]["shape"]["value"] == "round"
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        assert native_view(client, sid, oid) == retained


def test_kb2_native_completion_uses_existing_policy_and_no_canonical_defaults(engine):
    from jewelai_prompts.completion import CompletionRegistry

    publish_native_fixture(engine)
    policy = CompletionRegistry.model_validate_json(
        (ROOT / "data/completion/preprod-no-defaults-1.0.0.json").read_bytes()
    )
    model = CenterModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model, completion_registry=policy) as (
        client,
        app,
    ):
        sid, oid, _, request = prepare(
            client, app, "en", "I want a white gold ring with an oval center stone."
        )
        first = post(client, sid, oid, request)
        assert first.status_code == 201, first.text
        before = native_view(client, sid, oid)
        assert before["capabilities"]["complete"]
        request, result = send_native(
            client, sid, oid, before, "NO", route="completions", anything_else="NO"
        )
        assert result.status_code == 200, result.text
        assert result.json()["outcome"] == "FINAL", result.text
        retained = result.json()["current_state"]
        assert retained["revision"] == before["revision"]
        path = f"/v1/sessions/{sid}/prompt-enrichment"
        headers = {"X-Organization-ID": str(oid)}
        current = client.get(path + "/completions/current", headers=headers)
        assert current.status_code == 200, current.text
        final = current.json()["final_output"]
        from jewelai_domain.kb2_source import Kb2Output

        with pytest.raises(ValueError, match="integrity mismatch"):
            Kb2Output.model_validate(dict(final, description="Invented output"))
        assert final["completion_policy"] == policy.model_dump(mode="json")
        assert final["completion_policy_sha256"] == policy.sha256
        assert final["canonical_revision"] == before["revision"] == final["effective_revision"]
        assert not final["assumptions"]
        assert set(final["omitted_targets"]) == {"center_stone.dimensions", "center_stone.setting"}
        assert client.post(path + "/completions", headers=headers, json=request).json()["replayed"]
        _, result = send_native(client, sid, oid, retained, "Change the metal to platinum.")
        assert result.status_code == 200 and result.json()["outcome"] == "APPLIED", result.text
        assert (
            client.get(path + "/completions/current", headers=headers).json()["status"] == "EDITING"
        )
        after = result.json()["current_state"]
        _, invalid = send_native(client, sid, oid, after, "Change the metal to gold or platinum.")
        assert invalid.status_code == 200, invalid.text
        assert invalid.json()["current_state"]["revision"] == after["revision"]
        assert invalid.json()["current_state"]["unresolved"]
        after = invalid.json()["current_state"]
        _, blocked = send_native(
            client, sid, oid, after, "NO", route="completions", anything_else="NO"
        )
        assert blocked.status_code == 409 and blocked.json()["error"] == "conflicting_evidence", (
            blocked.text
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None, completion_registry=policy) as (
        client,
        _,
    ):
        assert native_view(client, sid, oid) == after
        assert (
            client.get(path + "/completions/current", headers=headers).json()["status"] == "EDITING"
        )


def test_kb2_native_admission_fences_inflight_round_without_state_change(engine, monkeypatch):
    from jewelai_persistence import create_session_factory
    from jewelai_persistence.models import ClarificationRoundTurnRow, EnrichmentCycleRow
    from sqlalchemy import func, select

    from jewelai_api import clarification_round

    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        before = native_view(client, ctx.sid, ctx.oid)
        old = command(ctx, action="admit")
        real_commit = clarification_round.storage.commit
        calls = []

        def interleave(*args, **kwargs):
            _, response = send_native(
                client, ctx.sid, ctx.oid, before, "Continue", route="continuation-admissions"
            )
            assert response.status_code == 201, response.text
            assert response.json()["current_state"]["revision"] == before["revision"]
            calls.append(response.json())
            return real_commit(*args, **kwargs)

        monkeypatch.setattr(clarification_round.storage, "commit", interleave)
        response = submit(ctx, old)
        assert response.status_code == 409, response.text
        assert len(calls) == 1
        assert native_view(client, ctx.sid, ctx.oid)["revision"] == before["revision"]
        with create_session_factory(engine)() as db:
            assert db.scalar(select(func.count()).select_from(ClarificationRoundTurnRow)) == 0
            assert db.scalar(select(func.count()).select_from(EnrichmentCycleRow)) == 1


def test_kb2_native_matrix_preserves_lock_confirmation_and_reports_conflict(engine):
    from jewelai_api.kb2_continuation import correction, load

    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        service = app.state.prompt_enrichment_service
        with service.repository.read_enrichment_history(ctx.sid, ctx.oid) as repo:
            context = load(service, repo, ctx.sid, ctx.oid)
        before = context["revision"]
        r = client.post(
            f"/sessions/{ctx.sid}/messages",
            headers={"X-Organization-ID": str(ctx.oid)},
            json={"content": "Change the metal to platinum."},
        )
        from uuid import UUID

        message = service.repository.get_message(ctx.sid, UUID(r.json()["message_id"]), ctx.oid)
        for flag in ("locked", "confirmed"):
            metal = before.design.metal.model_copy(
                update={
                    "material": before.design.metal.material.model_copy(
                        update={flag: True, "confirmed": True}
                    )
                }
            )
            protected = before.model_copy(
                update={"design": before.design.model_copy(update={"metal": metal})}
            )
            design, _, outcomes, _, pending = correction(
                protected, message, context["runtime"], "en", ()
            )
            assert design == protected.design and not pending
            assert any(
                o.reason.startswith("matrix_") and o.outcome == "NO_COMMIT" for o in outcomes
            )
        assert native_view(client, ctx.sid, ctx.oid)["revision"] == before.model_dump(mode="json")


def test_kb2_native_tampered_source_rejects_without_partial_append(engine):
    from copy import deepcopy
    from uuid import UUID

    from jewelai_domain.clarification_state import evidence_hash
    from jewelai_persistence import create_session_factory
    from jewelai_persistence.models import EnrichmentCycleRow, SpecificationRevisionRow
    from sqlalchemy import func, select, text

    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        before = native_view(client, ctx.sid, ctx.oid)
        request, response = send_native(
            client, ctx.sid, ctx.oid, before, "Change the metal to platinum."
        )
        assert response.status_code == 200, response.text
        current = response.json()["current_state"]
        path = f"/v1/sessions/{ctx.sid}/prompt-enrichment"
        headers = {"X-Organization-ID": str(ctx.oid)}
        duplicate = '{"schema_version":"4.0.0",' + json.dumps(request)[1:]
        rejected = client.post(
            path + "/corrections",
            headers=dict(headers, **{"Content-Type": "application/json"}),
            content=duplicate,
        )
        assert rejected.status_code == 422, rejected.text
        changed = dict(request, message_id=str(uuid4()))
        assert client.post(path + "/corrections", headers=headers, json=changed).status_code == 409
        with create_session_factory(engine).begin() as db:
            original = tuple(
                db.execute(
                    text(
                        "SELECT input_payload, reply_payload, input_hash, reply_hash "
                        "FROM initial_conversation_turn"
                    )
                ).one()
            )
            revision_count = db.scalar(select(func.count()).select_from(SpecificationRevisionRow))
            row = db.get(EnrichmentCycleRow, UUID(current["current_frame"]["native_cycle_id"]))
            p = deepcopy(row.result_payload)
            p["source_message_sha256"] = "0" * 64
            p["content_hash"] = evidence_hash({k: v for k, v in p.items() if k != "content_hash"})
            row.result_payload = p
            row.content_hash = p["content_hash"]
        # Row hashes are coherent: the read must still verify the actual scoped source.
        broken = client.get(path + "/state?workflow_version=4.0.0", headers=headers)
        assert broken.status_code == 500 and broken.json()["error"] == "invalid_durable_history"
        _, broken = send_native(client, ctx.sid, ctx.oid, current, "Change the metal to gold.")
        assert broken.status_code == 500, broken.text
        with create_session_factory(engine)() as db:
            assert db.scalar(select(func.count()).select_from(EnrichmentCycleRow)) == 1
            assert (
                db.scalar(select(func.count()).select_from(SpecificationRevisionRow))
                == revision_count
            )
            assert (
                tuple(
                    db.execute(
                        text(
                            "SELECT input_payload, reply_payload, input_hash, reply_hash "
                            "FROM initial_conversation_turn"
                        )
                    ).one()
                )
                == original
            )
        assert (
            app.state.prompt_enrichment_service.repository.get_current_revision(
                ctx.sid, ctx.oid
            ).model_dump(mode="json")
            == current["revision"]
        )


def test_kb2_native_frame_requires_an_actual_cycle_for_nonzero_sequence():
    from jewelai_domain.kb2_source import Kb2Frame

    with pytest.raises(ValueError, match="actual native cycle"):
        Kb2Frame(
            first_turn_hash="0" * 64,
            round_hashes=(),
            revision_id=uuid4(),
            revision_sha256="0" * 64,
            native_cycle_id=None,
            sequence=1,
            history_root_sha256="0" * 64,
        )


def test_kb2_native_revalidates_retained_question_after_context_correction(engine):
    from jewelai_api.conversation_model import UntrustedConversationDraft

    publish_native_fixture(engine)

    class ContextModel(StoryModel):
        def draft_reply(self, context):
            original = super().draft_reply(context)
            if json.loads(context.semantic_evidence_json).get("outcome") == "QUESTION":
                return UntrustedConversationDraft(
                    text="What closure would you like for your gold earrings?",
                    provider=original.provider,
                    model=original.model,
                    prompt_version=original.prompt_version,
                )
            return original

    model = ContextModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        admitted = submit(ctx, command(ctx, action="admit"))
        assert admitted.status_code == 201, admitted.text
        assert admitted.json()["question"]["origin"] == "model"
        assert "gold" in admitted.json()["question"]["text"]
        old = receipt_bytes(engine, ctx.sid)
        before = native_view(client, ctx.sid, ctx.oid)
        _, response = send_native(client, ctx.sid, ctx.oid, before, "Change the metal to platinum.")
        assert response.status_code == 200, response.text
        question = response.json()["current_state"]["question"]
        assert question["origin"] == "policy" and "gold" not in question["text"]
        assert receipt_bytes(engine, ctx.sid) == old


def test_kb2_native_same_message_keep_prevents_disputed_write(engine):
    publish_native_fixture(engine)
    model = CenterModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, _, request = prepare(
            client, app, "en", "I want a white gold ring with an oval center stone."
        )
        assert post(client, sid, oid, request).status_code == 201
        before = native_view(client, sid, oid)
        assert not before["protection"]
        command, response = send_native(
            client,
            sid,
            oid,
            before,
            "Keep the center stone unchanged. Change the center stone shape to round.",
        )
        assert response.status_code == 200, response.text
        state = response.json()["current_state"]
        assert response.json()["outcome"] == "DEFERRED", response.text
        assert state["revision"] == before["revision"]
        assert state["pending"][0]["value"] == "round"
        assert state["protection"][0]["source"]["message_id"] == command["message_id"]
        assert state["pending"][0]["root_ids"] == [state["protection"][0]["id"]]
        # A later unrelated edit changes the frame, not the preservation source.
        _, unrelated = send_native(client, sid, oid, state, "Change the metal to platinum.")
        assert unrelated.status_code == 200, unrelated.text
        current = unrelated.json()["current_state"]
        _, accepted = send_native(
            client,
            sid,
            oid,
            current,
            "Yes",
            route="clarification-answers",
            decision="ACCEPT",
            offer_id=current["pending"][0]["offer_id"],
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["outcome"] == "APPLIED"
        after = accepted.json()["current_state"]
        assert after["revision"]["design"]["metal"]["material"]["value"] == "platinum"
        assert after["revision"]["design"]["center_stone"]["shape"]["value"] == "round"
        assert (
            after["revision"]["design"]["center_stone"]["shape"]["source"]["message_id"]
            == command["message_id"]
        )
        assert after["protection"] == state["protection"]


@pytest.mark.parametrize("gate", ["disabled", "cutoff"])
def test_kb2_native_missing_detail_routes_preserve_existing_feature_gate(engine, gate):
    from jewelai_persistence import create_session_factory
    from jewelai_persistence.models import EnrichmentCycleRow
    from sqlalchemy import func, select

    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        sid, oid = ctx.sid, ctx.oid
        before = native_view(client, sid, oid)
        question = before["question"]
        message = client.post(
            f"/sessions/{sid}/messages",
            headers={"X-Organization-ID": str(oid)},
            json={"content": question["options"][0]["label"]},
        )
        request = dict(
            schema_version="4.0.0",
            request_id=str(uuid4()),
            message_id=message.json()["message_id"],
            expected_head=before["current_frame"],
            decision="SELECT_OPTION",
            selected_option_id=question["options"][0]["id"],
            question_id=question["id"],
        )
    from datetime import UTC, datetime, timedelta

    cutoff = datetime.now(UTC) + timedelta(days=1) if gate == "cutoff" else None
    with client_for(
        engine, PromptEnrichmentRuntimeConfig(), None, enabled=gate != "disabled", cutoff=cutoff
    ) as (client, _):
        current = native_view(client, sid, oid)
        assert current["question"] is None and not current["capabilities"]["clarify"]
        assert current["revision"] == before["revision"]
        answer = client.post(
            f"/v1/sessions/{sid}/prompt-enrichment/clarification-answers",
            headers={"X-Organization-ID": str(oid)},
            json=request,
        )
        assert answer.status_code == (503 if gate == "disabled" else 404), answer.text
        with create_session_factory(engine)() as db:
            assert db.scalar(select(func.count()).select_from(EnrichmentCycleRow)) == 0
