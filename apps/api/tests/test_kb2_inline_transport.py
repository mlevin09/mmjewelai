"""Atomic KB2 transport: real HTTP/storage with local identity/model doubles only."""

import json
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import ROOT
from jewelai_persistence import create_session_factory
from jewelai_persistence.models import EnrichmentCycleRow, MessageRow, SpecificationRevisionRow
from kb2_http_support import client_for, post, prepare
from sqlalchemy import func, select
from test_kb2_native_compat import (
    CenterModel,
    MultiStoneModel,
    native_view,
    publish_native_fixture,
    receipt_bytes,
)
from test_kb2_stories_http import StoryModel, start

from jewelai_api.clarification_policy import Candidate
from jewelai_api.settings import PromptEnrichmentRuntimeConfig


def counts(engine):
    with create_session_factory(engine)() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(cls))
            for cls in (MessageRow, EnrichmentCycleRow, SpecificationRevisionRow)
        )


def inline(view, content, **extra):
    return dict(
        schema_version="4.0.0",
        request_id=str(uuid4()),
        message_id=str(uuid4()),
        expected_head=view["current_frame"],
        source_mode="inline-content/1.0.0",
        content=content,
        **extra,
    )


def send(client, sid, oid, body, route="corrections"):
    return client.post(
        f"/v1/sessions/{sid}/prompt-enrichment/{route}",
        headers={"X-Organization-ID": str(oid)},
        json=body,
    )


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_inline_correction_lost_response_commits_once_and_reloads(engine, monkeypatch, locale):
    publish_native_fixture(engine)
    model = MultiStoneModel(Candidate.load(ROOT))
    raw = (
        "Хочу серьги; металл золото, белый, 18K. Камни: овал сапфирами, "
        "круглыми и грушевидными бриллиантами. Хочу легко надевать."
        if locale == "ru"
        else "I want 18K white gold earrings with oval sapphires, round brilliant-cut and "
        "pear-shaped diamonds that are easy to put on."
    )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, _, first = prepare(client, app, locale, raw)
        accepted = post(client, sid, oid, first)
        assert accepted.status_code == 201, accepted.text
        before = native_view(client, sid, oid)
        groups = before["revision"]["design"]["stone_groups"]
        assert len(groups) == 3
        old_receipts = receipt_bytes(engine, sid)
        previous = counts(engine)
        text = (
            "  Изменить металл на платина.  "
            if locale == "ru"
            else "  Change the metal to platinum.  "
        )
        body = inline(before, text)
        path = f"/v1/sessions/{sid}/prompt-enrichment/corrections"
        real_handle = client._transport.handle_request
        dropped = False

        def lose_first_response(request):
            nonlocal dropped
            response = real_handle(request)  # Real ASGI route and transaction, no response stub.
            if request.url.path == path and not dropped:
                assert response.status_code == 200
                assert counts(engine) == tuple(n + 1 for n in previous)
                dropped = True
                response.close()
                raise httpx.ReadError(
                    "Injected response loss after verified commit", request=request
                )
            return response

        monkeypatch.setattr(client._transport, "handle_request", lose_first_response)
        with pytest.raises(httpx.ReadError, match="verified commit"):
            send(client, sid, oid, body)
        assert dropped
        assert counts(engine) == tuple(n + 1 for n in previous)
        retried = send(client, sid, oid, body)
        assert retried.status_code == 200, retried.text
        result = retried.json()
        assert result["replayed"] and result["outcome"] == "APPLIED"
        assert counts(engine) == tuple(n + 1 for n in previous)
        retained = result["current_state"]
        assert retained["revision"]["design"]["stone_groups"] == groups
        assert retained["revision"]["design"]["metal"]["material"]["value"] == "platinum"
        for field in ("color", "purity"):
            assert (
                retained["revision"]["design"]["metal"][field]
                == before["revision"]["design"]["metal"][field]
            )
        with create_session_factory(engine)() as db:
            message = db.get(MessageRow, UUID(body["message_id"]))
            assert message.content == text and message.session_id == sid and message.actor == "user"
            event = db.get(EnrichmentCycleRow, UUID(result["committed_frame"]["native_cycle_id"]))
            assert event.result_payload["request"] == body
        assert receipt_bytes(engine, sid) == old_receipts
        print(
            "INLINE_RETRY_EVIDENCE",
            json.dumps(
                dict(
                    locale=locale,
                    request=body,
                    before=before,
                    response=result,
                    counts_before=previous,
                    counts_after=counts(engine),
                ),
                ensure_ascii=False,
            ),
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        assert native_view(client, sid, oid) == retained
        assert send(client, sid, oid, body).json()["replayed"]
        assert counts(engine) == tuple(n + 1 for n in previous)


def test_inline_rejections_and_transaction_failure_leave_no_orphan(engine, monkeypatch):
    from jewelai_api import kb2_continuation as native

    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        ctx = start(client, app, engine, "en", 0, model)
        before = native_view(client, ctx.sid, ctx.oid)
        other_sid, other_oid, _, _ = prepare(client, app, "en", "Other private context")
        existing = client.post(
            f"/sessions/{other_sid}/messages",
            headers={"X-Organization-ID": str(other_oid)},
            json={"content": "Other private source"},
        )
        saved = counts(engine)
        body = inline(before, "Change the metal to platinum.")
        assert send(client, ctx.sid, other_oid, body).status_code == 404
        stale = dict(body, expected_head=dict(body["expected_head"], history_root_sha256="0" * 64))
        assert send(client, ctx.sid, ctx.oid, stale).status_code == 409
        collision = dict(body, message_id=existing.json()["message_id"])
        conflict = send(client, ctx.sid, ctx.oid, collision)
        assert conflict.status_code == 409 and "Other private source" not in conflict.text
        assert counts(engine) == saved
        accepted = send(client, ctx.sid, ctx.oid, body)
        assert accepted.status_code == 200, accepted.text
        current = accepted.json()["current_state"]
        saved = counts(engine)
        assert (
            send(client, ctx.sid, ctx.oid, dict(body, content=body["content"] + " ")).status_code
            == 409
        )
        assert (
            send(
                client,
                ctx.sid,
                ctx.oid,
                dict(body, request_id=str(uuid4()), expected_head=current["current_frame"]),
            ).status_code
            == 409
        )
        assert counts(engine) == saved
        retry = inline(current, "Change the metal to gold.")
        real_append = native.storage.append

        failed_after_flush = []

        def fail_after_append(db, session, repo, payload, revision):
            real_append(db, session, repo, payload, revision)
            assert db.get(MessageRow, UUID(retry["message_id"])) is not None
            assert db.get(EnrichmentCycleRow, UUID(payload["cycle_id"])) is not None
            failed_after_flush.append(True)
            raise RuntimeError("Injected atomic append failure")

        with monkeypatch.context() as patch:
            patch.setattr(native.storage, "append", fail_after_append)
            failed = send(client, ctx.sid, ctx.oid, retry)
            assert failed.status_code == 500, failed.text
        assert failed_after_flush == [True]
        assert counts(engine) == saved
        assert native_view(client, ctx.sid, ctx.oid) == current
        recovered = send(client, ctx.sid, ctx.oid, retry)
        assert recovered.status_code == 200 and recovered.json()["outcome"] == "APPLIED", (
            recovered.text
        )
        assert counts(engine) == tuple(n + 1 for n in saved)


def test_inline_modes_share_source_and_preserve_legacy_receipt_bytes(engine):
    from jewelai_prompts.completion import CompletionRegistry

    publish_native_fixture(engine)
    model = StoryModel(Candidate.load(ROOT))
    policy = CompletionRegistry.model_validate_json(
        (ROOT / "data/completion/preprod-no-defaults-1.0.0.json").read_bytes()
    )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model, completion_registry=policy) as (
        client,
        app,
    ):
        ctx = start(client, app, engine, "en", 0, model)
        state = native_view(client, ctx.sid, ctx.oid)
        # A genuine pre-existing message_id-only record retains its exact old wire spelling.
        message = client.post(
            f"/sessions/{ctx.sid}/messages",
            headers={"X-Organization-ID": str(ctx.oid)},
            json={"content": "Change the metal to platinum."},
        )
        legacy = dict(
            schema_version="4.0.0",
            request_id=str(uuid4()),
            message_id=message.json()["message_id"],
            expected_head=state["current_frame"],
        )
        response = send(client, ctx.sid, ctx.oid, legacy)
        assert response.status_code == 200, response.text
        state = response.json()["current_state"]
        cycle_id = UUID(state["current_frame"]["native_cycle_id"])
        with create_session_factory(engine)() as db:
            row = db.get(EnrichmentCycleRow, cycle_id)
            old_payload = json.dumps(row.result_payload, sort_keys=True)
            old_hash = row.content_hash
            assert row.result_payload["request"] == legacy
        previous = counts(engine)
        admitted = send(
            client, ctx.sid, ctx.oid, inline(state, "Continue"), "continuation-admissions"
        )
        assert admitted.status_code == 201, admitted.text
        state = admitted.json()["current_state"]
        skipped = send(
            client,
            ctx.sid,
            ctx.oid,
            inline(state, "Skip", decision="SKIP", question_id=state["question"]["id"]),
            "clarification-answers",
        )
        assert skipped.status_code == 200, skipped.text
        state = skipped.json()["current_state"]
        assert state["question"] is None
        cause = state["resumable"][0]
        resumed = send(
            client,
            ctx.sid,
            ctx.oid,
            inline(state, "Resume", resume_kind=cause["resume_kind"], cause_id=cause["cause_id"]),
            f"clarifications/{cause['cause_id']}/resume",
        )
        assert resumed.status_code == 200, resumed.text
        state = resumed.json()["current_state"]
        question = state["question"]
        option = question["options"][0]
        answered = send(
            client,
            ctx.sid,
            ctx.oid,
            inline(
                state,
                option["label"],
                decision="SELECT_OPTION",
                question_id=question["id"],
                selected_option_id=option["id"],
            ),
            "clarification-answers",
        )
        assert answered.status_code == 200 and answered.json()["outcome"] == "APPLIED", (
            answered.text
        )
        retained = answered.json()["current_state"]
        assert counts(engine) == (previous[0] + 4, previous[1] + 4, previous[2] + 1)
        replay = send(client, ctx.sid, ctx.oid, legacy)
        assert replay.status_code == 200 and replay.json()["replayed"], replay.text
        with create_session_factory(engine)() as db:
            row = db.get(EnrichmentCycleRow, cycle_id)
            assert (
                row.content_hash == old_hash
                and json.dumps(row.result_payload, sort_keys=True) == old_payload
            )
        main_sid, main_oid = ctx.sid, ctx.oid
    with client_for(
        engine,
        PromptEnrichmentRuntimeConfig(),
        CenterModel(Candidate.load(ROOT)),
        completion_registry=policy,
    ) as (client, app):
        sid, oid, _, first = prepare(
            client, app, "en", "I want a white gold ring with an oval center stone."
        )
        assert post(client, sid, oid, first).status_code == 201
        before = native_view(client, sid, oid)
        previous = counts(engine)
        completed = send(client, sid, oid, inline(before, "NO", anything_else="NO"), "completions")
        assert completed.status_code == 200 and completed.json()["outcome"] == "FINAL", (
            completed.text
        )
        assert counts(engine) == (previous[0] + 1, previous[1] + 1, previous[2])
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None, completion_registry=policy) as (
        client,
        _,
    ):
        assert native_view(client, main_sid, main_oid) == retained
        current = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/completions/current",
            headers={"X-Organization-ID": str(oid)},
        )
        assert current.status_code == 200 and current.json()["status"] == "FINAL", current.text


@pytest.mark.parametrize("content", ["", "   ", "x" * 4001, 7])
def test_inline_source_uses_exact_bounded_text(content):
    from jewelai_domain.kb2_source import Kb2InlineSource

    with pytest.raises(ValueError):
        Kb2InlineSource(source_mode="inline-content/1.0.0", content=content)
