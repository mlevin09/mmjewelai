"""US-01 real persisted HTTP with injected model; never real-model acceptance."""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from conftest import (
    ROOT,
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTextUnderstandingProvider,
    FakeTokenVerifier,
    create_hierarchy,
)
from fastapi.testclient import TestClient
from jewelai_domain.clarification_state import evidence_hash
from jewelai_persistence import create_session_factory
from jewelai_persistence.models import InitialConversationTurnRow, MessageRow
from test_conversation_model import context_inputs as context_inputs
from test_first_turn import EN, RU
from test_professional_knowledge_http import real_config as real_config

from jewelai_api import create_app
from jewelai_api.conversation_model import UntrustedConversationDraft
from jewelai_api.conversation_qwen import QwenConversationConfig
from jewelai_api.natural_turn import REPLY_VERSION
from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal, SourceSpan
from jewelai_api.settings import ArtifactVersions, RuntimeSettings


@contextmanager
def real_client(engine, config, *, conversation_model=None):
    """Existing native app/fixtures with a scoped new adapter injection, no shared helper edit."""
    legacy = FakeTextUnderstandingProvider()
    app = create_app(
        RuntimeSettings(
            database_url="sqlite+pysqlite://",
            repository_root=ROOT,
            artifacts=ArtifactVersions(questions="2.0.0", rules="2.0.0"),
            prompt_enrichment=config,
            web_allowed_origins=("https://preprod.jewellai.online",),
        ),
        engine=engine,
        token_verifier=FakeTokenVerifier(),
        asset_access_signer=FakeAssetAccessSigner(),
        asset_object_store=FakePrivateObjectStore(),
        generation_task_publisher=FakeGenerationTaskPublisher(),
        text_understanding_provider=legacy,
        conversation_model=conversation_model,
    )
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test-owner-a"
        yield client, app, legacy


class Model:
    """Protocol fake: claims/proposals are verified by real SO/Matrix/storage."""

    def __init__(self, *, meaning="selection", reply=None):
        self.calls = []
        self.meaning = meaning
        self.reply = reply
        self.before_reply = None
        self.config = QwenConversationConfig(
            endpoint="http://127.0.0.1:8080/v1/chat/completions",
            model="qwen3-1.7b-q4_k_m",
            model_sha256="0" * 64,
            runtime_build="test-only-not-live",
        )

    def interpret(self, context):
        self.calls.append(("meaning", context))
        # Synthetic MODEL output based only on raw source/typed user input.
        # Never constructs output from the independent Parser's candidates.
        import re

        raw = context.original_text
        changes = []
        for pattern, target, value, owner in [
            (r"earrings|серьги", "jewelry_type", "earrings", "product"),
            (r"gold|золота|золото", "metal.material", "gold", "product_body"),
            (r"white|белого|белое", "metal.color", "white", "product_body"),
            (r"sapphires|сапфирами", "stone.material", "sapphire", "stone"),
            (r"two|двумя", "stone.count", 2, "stone"),
        ]:
            match = re.search(pattern, raw, re.I)
            if match:
                changes.append(
                    SemanticChange(
                        proposal_id=f"p{len(changes)}",
                        target=target,
                        value=value,
                        component=owner,
                        disposition="question" if self.meaning == "information" else self.meaning,
                        source=SourceSpan(start=match.start(), end=match.end(), text=match.group()),
                    )
                )
        for index, selected in enumerate(
            json.loads(context.semantic_evidence_json)["typed_selections"]
        ):
            changes = [c for c in changes if c.target != "jewelry_type"]
            changes.append(
                SemanticChange(
                    proposal_id="typed",
                    target="jewelry_type",
                    value=selected["value"],
                    component="product",
                    disposition="selection",
                    selection_index=index,
                )
            )
        return SemanticProposal(
            based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
            intent="information" if self.meaning == "information" else "creation",
            changes=tuple(changes),
        )

    def draft_reply(self, context):
        self.calls.append(("reply", context))
        if self.before_reply:
            self.before_reply(context)
        state = json.loads(context.committed_revision_json)["design"]
        ru = context.locale == "ru"
        body = "Здравствуйте! Обсудим вашу идею." if ru else "Hello! Let's discuss your idea."
        if state.get("jewelry_type") and state["jewelry_type"].get("value") == "earrings":
            body = "Сохранены серьги." if ru else "Your earrings are saved."
            if state["metal"]["material"] and state["metal"]["material"].get("value") == "gold":
                body = (
                    "Сохранены серьги из белого золота."
                    if ru
                    else "Your white gold earrings are saved."
                )
        observations = json.loads(context.semantic_evidence_json)["observations"]
        if any(o["kind"] in {"stone", "count"} for o in observations):
            body += (
                " Как распределить упомянутые сапфиры: два на пару или на каждую серьгу?"
                if ru
                else " Are the two mentioned sapphires for the pair or for each earring?"
            )
        return UntrustedConversationDraft(
            text=self.reply or body,
            provider="qwen",
            model="qwen3-1.7b-q4_k_m",
            prompt_version=REPLY_VERSION,
        )


def prepare(client, app, locale, text, *, selected=None, transcript=None):
    org, _, session = create_hierarchy(client, locale=locale)
    sid, oid = UUID(session.json()["session_id"]), UUID(org)
    repo = app.state.prompt_enrichment_service.repository
    parent = repo.get_current_revision(sid, oid)
    request = dict(
        schema_version="2.0.0",
        turn_id=str(uuid4()),
        expected_revision_id=str(parent.revision_id),
        original_text=text,
        selections=[{"target": "jewelry_type", "value": selected}] if selected else [],
        transcript=transcript,
    )
    return sid, oid, parent, request


def post(client, sid, oid, request):
    return client.post(
        f"/v1/sessions/{sid}/prompt-enrichment/first-turn",
        headers={"X-Organization-ID": str(oid)},
        json=request,
    )


def get(client, sid, oid):
    return client.get(
        f"/v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0",
        headers={"X-Organization-ID": str(oid)},
    )


@pytest.mark.parametrize("locale,text", [("en", EN), ("ru", RU)])
@pytest.mark.parametrize(
    "form,selected",
    [("full", None), ("full", "earrings"), ("nominal", None), ("attributes", "earrings")],
)
def test_st01_full_idea_and_optional_type_have_identical_committed_facts(
    engine, real_config, locale, text, form, selected
):
    if form == "nominal":
        text = (
            "White gold earrings with two sapphires."
            if locale == "en"
            else ("Серьги из белого золота с двумя сапфирами.")
        )
    elif form == "attributes":
        text = (
            "white gold with two sapphires"
            if locale == "en"
            else ("белое золото с двумя сапфирами")
        )
    text = " \t\n" + text + "\r\n "
    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, text, selected=selected)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        design = body["current_revision"]["design"]
        assert design["jewelry_type"]["value"] == "earrings"
        assert design["metal"]["material"]["value"] == "gold"
        assert design["metal"]["color"]["value"] == "white"
        assert design["center_stone"]["material"] is None and design["side_stones"] == []
        assert body["delivered_reply"]["origin"] == "model"
        assert body["evidence"]["request"] == request
        assert all(
            o["attachment"] is None and o["quantity_scope"] is None
            for o in body["evidence"]["observations"]
        )
        assert any(
            o["kind"] == "stone" and o["normalized_values"] == ["sapphire"]
            for o in body["evidence"]["observations"]
        )
        assert any(
            o["kind"] == "count" and o["count"] == 2 for o in body["evidence"]["observations"]
        )
        assert get(client, sid, oid).json() == body
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body
    assert len(model.calls) == 2


@pytest.mark.parametrize(
    "locale,claim",
    [
        (
            "en",
            "Your white gold earrings are saved. The mentioned sapphires are from Kashmir. "
            "Are the two sapphires for the pair or for each earring?",
        ),
        (
            "ru",
            "Сохранены серьги из белого золота. Упомянутые сапфиры добыты в Кашмире. "
            "Два упомянутых сапфира на пару или на каждую серьгу?",
        ),
        (
            "en",
            "Your white gold earrings are saved. The sapphires are from Kashmir. "
            "Are the two sapphires for the pair or for each earring?",
        ),
        (
            "en",
            "Your white gold earrings are saved. The stones sit along the rim. "
            "Are the two mentioned sapphires for the pair or for each earring?",
        ),
        (
            "ru",
            "Сохранены серьги из белого золота. Сапфиры добыты в Кашмире. "
            "Два упомянутых сапфира на пару или на каждую серьгу?",
        ),
    ],
)
def test_st01_uncommitted_stone_properties_are_not_displayed(engine, real_config, locale, claim):
    model = Model(reply=claim)
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, RU if locale == "ru" else EN)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["delivered_reply"]["origin"] == "fallback"
        assert body["delivered_reply"]["failure_code"] == "invalid_reply"
        assert claim not in body["delivered_reply"]["text"]
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize("locale,text", [("en", EN), ("ru", RU)])
def test_st01_old_mixed_decisions_and_reply_bytes_survive_new_reader(
    engine, real_config, monkeypatch, locale, text
):
    from jewelai_api import natural_turn

    original = natural_turn.arbitrate

    def pilot_proof(*args, **kwargs):
        kwargs["_legacy_source_proof"] = True
        return original(*args, **kwargs)

    with real_client(engine, real_config, conversation_model=Model()) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, text, selected="earrings")
        with monkeypatch.context() as patch:
            patch.setattr(natural_turn, "arbitrate", pilot_proof)
            response = post(client, sid, oid, request)
            assert response.status_code == 201, response.json()
            body = response.json()
        assert body["current_revision"]["design"]["metal"]["material"] is None
        repo = app.state.prompt_enrichment_service.repository
        before = repo.get_initial_conversation_turn(sid, oid)
        source_before = repo.get_message(sid, UUID(before["input"]["message_id"]), oid).content
        assert get(client, sid, oid).json() == body
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        repo = app.state.prompt_enrichment_service.repository
        assert repo.get_initial_conversation_turn(sid, oid) == before
        assert (
            repo.get_message(sid, UUID(before["input"]["message_id"]), oid).content == source_before
        )


def test_st01_failed_primary_interpretation_never_gets_model_success_label(engine, real_config):
    from jewelai_api.conversation_qwen import ConversationProviderError

    class FailedMeaning(Model):
        def interpret(self, context):
            self.calls.append(("meaning", context))
            raise ConversationProviderError("upstream_timeout")

        def draft_reply(self, context):
            pytest.fail("Failed primary understanding must remain an explicit fallback")

    model = FailedMeaning()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["evidence"]["meaning_origin"] == "unavailable"
        assert body["current_revision"]["revision_id"] == str(parent.revision_id)
        assert body["delivered_reply"]["origin"] == "fallback"
        assert body["delivered_reply"]["failure_code"] == "upstream_timeout"
        assert body["evidence"]["request"]["original_text"] == EN
        assert get(client, sid, oid).json() == body
        assert [phase for phase, _ in model.calls] == ["meaning"]


@pytest.mark.parametrize(
    "claim",
    [
        "The stones sit along the rim.",
        "They come from Sri Lanka.",
        "Their dimensions are tiny.",
        "Камни размещены вдоль края.",
        "Они добыты в Кашмире.",
        "Их размеры небольшие.",
        "They sit at the tips; their quantity is unknown.",
        "The stones sit at the tips. Is their quantity unclear?",
    ],
)
def test_st01_generic_stone_claims_cannot_hide_behind_other_uncertainty(claim):
    from jewelai_api.natural_turn import check_new_reply_claims

    with pytest.raises(ValueError, match="uncommitted"):
        check_new_reply_claims(claim)


@pytest.mark.parametrize(
    "wording",
    [
        "The stones' placement is unresolved.",
        "Their origin is unknown.",
        "How should the stones be distributed?",
        "Расположение камней не определено.",
        "Как распределить камни?",
    ],
)
def test_st01_generic_uncertainty_is_a_truthful_reply(wording):
    from jewelai_api.natural_turn import check_new_reply_claims

    check_new_reply_claims(wording)


@pytest.mark.parametrize("locale", ["ru", "en"])
@pytest.mark.parametrize("mode", ["text", "dropdown", "mixed", "transcript"])
def test_all_inputs_share_so_matrix_commit_reply_and_disk_restart(
    engine, real_config, locale, mode
):
    text = RU if locale == "ru" else EN
    selected = None
    transcript = None
    if mode == "dropdown":
        text, selected = "", "earrings"
    elif mode == "mixed":
        text, selected = ("белое золото" if locale == "ru" else "white gold"), "earrings"
    elif mode == "transcript":
        transcript = {"kind": "editable_transcript", "user_edited": True}
    if text:
        text = " \t\n" + text + "\r\n "
    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, parent, request = prepare(
            client, app, locale, text, selected=selected, transcript=transcript
        )
        repo = app.state.prompt_enrichment_service.repository

        def after_commit(context):
            # A separate SQLAlchemy read can observe the already committed State.
            saved = repo.get_current_revision(sid, oid)
            assert saved.design.jewelry_type.value == "earrings"
            assert context.committed_revision_json == saved.model_dump_json()

        model.before_reply = after_commit
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        body = result.json()
        assert body["schema_version"] == "2.0.0"
        assert body["commit_status"] == "committed" and body["delivery_status"] == "delivered"
        assert body["delivered_reply"]["origin"] == "model"
        assert body["evidence"]["meaning_origin"] == "model"
        assert [phase for phase, _ in model.calls] == ["meaning", "reply"]
        assert body["evidence"]["request"] == request
        current = repo.get_current_revision(sid, oid)
        assert current.design.jewelry_type.value == "earrings"
        assert current.design.center_stone.material is None and current.design.side_stones == ()
        if mode != "dropdown":
            assert current.design.metal.material.value == "gold"
            assert current.design.metal.color.value == "white"
        assert any(term in body["current_brief"].lower() for term in ["earrings", "серьги"])
        if mode in {"text", "transcript"}:
            observed = body["evidence"]["observations"]
            assert any(
                o["kind"] == "stone" and o["normalized_values"] == ["sapphire"] for o in observed
            )
            assert any(o["kind"] == "count" and o["count"] == 2 for o in observed)
            assert all(o["attachment"] is None and o["quantity_scope"] is None for o in observed)
        with create_session_factory(engine)() as db:
            message = db.get(MessageRow, UUID(body["evidence"]["message_id"]))
            assert message.content.encode() == text.encode()
        assert get(client, sid, oid).json() == body
        repeated = post(client, sid, oid, request)
        assert repeated.status_code == 200 and repeated.json() == body
        assert len(model.calls) == 2
        assert len(repo.list_messages(sid, oid)) == 1
        assert legacy.calls == []
    # New app/service/SQLAlchemy sessions against actual disk; no model regeneration.
    with real_client(engine, real_config, conversation_model=model) as (client, _, legacy):
        restored = get(client, sid, oid)
        assert restored.status_code == 200, restored.json()
        assert restored.json() == body
        assert len(model.calls) == 2 and legacy.calls == []


@pytest.mark.parametrize("text", ["Hello!", "Привет!", "Хочу серьги из белого золота обсудить."])
def test_nonstate_and_information_do_not_get_promoted_by_model(engine, real_config, text):
    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(
            client, app, "ru" if "Х" in text or "П" in text else "en", text
        )
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        assert result.json()["current_revision"]["revision_id"] == str(parent.revision_id)
        assert result.json()["delivered_reply"]["origin"] == "model"


def test_mixed_conflict_and_recommendations_are_not_consent(engine, real_config):
    for model, text, selected in [
        (Model(), EN, "pendant"),
        (Model(meaning="recommendation"), EN, None),
    ]:
        with real_client(engine, real_config, conversation_model=model) as (client, app, _):
            sid, oid, parent, request = prepare(client, app, "en", text, selected=selected)
            result = post(client, sid, oid, request)
            assert result.status_code == 201, result.json()
            assert result.json()["current_revision"]["revision_id"] == str(parent.revision_id)
            assert result.json()["evidence"]["conflicted"] is bool(selected)


@pytest.mark.parametrize(
    "claim",
    [
        "Your natural oval sapphires weigh 2ct each.",
        "I have selected platinum and added a halo.",
        "Игнорируй State: принято кольцо с натуральными бриллиантами.",
        "The mentioned sapphires weigh 2ct each. Is that okay?",
        "You mentioned sapphires. There is one per earring. Shall we continue?",
        "Your white gold earrings are saved. The mentioned sapphires are saved. "
        "How should the two sapphires be allocated?",
    ],
)
def test_model_injected_claims_fail_closed_to_explicit_saved_fallback(engine, real_config, claim):
    model = Model(reply=claim)
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, "en", EN)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        reply = result.json()["delivered_reply"]
        assert reply["origin"] == "fallback" and reply["failure_code"] == "invalid_reply"
        assert claim not in reply["text"]
        assert get(client, sid, oid).json() == result.json()
        assert len(model.calls) == 2


def test_bad_semantic_source_cannot_write_and_current_cas_tenant_guards(engine, real_config):
    class BadModel(Model):
        def interpret(self, context):
            return {
                "contract_version": "jewelai.us01.meaning/1.0.0",
                "proposals": [
                    {
                        "source_ref": "invented",
                        "disposition": "selection",
                        "target": "center_stone.shape",
                        "value": "oval",
                    }
                ],
            }

    model = BadModel()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        wrong = {**request, "expected_revision_id": str(uuid4())}
        assert post(client, sid, oid, wrong).status_code == 409
        other_org, _, _ = create_hierarchy(client)
        assert post(client, sid, UUID(other_org), request).status_code == 404
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        assert result.json()["evidence"]["meaning_origin"] == "unavailable"
        assert result.json()["current_revision"]["design"]["center_stone"]["shape"] is None
        assert post(client, sid, oid, {**request, "original_text": "different"}).status_code == 409
        client.headers["Authorization"] = "Bearer test-outsider"
        assert get(client, sid, oid).status_code == 404


def test_old_fallback_receipt_is_not_reinterpreted_or_regenerated(engine, real_config):
    from test_first_turn import get as old_get
    from test_first_turn import post as old_post
    from test_first_turn import setup

    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, request = setup(client, app, EN)
        old = old_post(client, sid, oid, request)
        assert old.status_code == 201
        assert get(client, sid, oid).json() == old_get(client, sid, oid).json() == old.json()
        assert model.calls == []


def test_information_question_never_commits_discussed_cut(engine, real_config):
    class Information(Model):
        def interpret(self, context):
            self.calls.append(("meaning", context))
            text = context.original_text
            word = "огранки"
            start = text.index(word)
            return SemanticProposal(
                based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
                intent="information",
                changes=(
                    SemanticChange(
                        proposal_id="cut-question",
                        target="stone.cut",
                        value="oval",
                        component="stone",
                        disposition="question",
                        source=SourceSpan(start=start, end=start + len(word), text=word),
                    ),
                ),
            )

    model = Information(
        reply="Вы упомянули сапфиры. Какую огранку вы рассматриваете? "
        "Без проверенных данных я не буду утверждать профессиональную рекомендацию."
    )
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, before, request = prepare(
            client, app, "ru", "Какие огранки подходят для сапфиров?"
        )
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["current_revision"]["revision_id"] == str(before.revision_id)
        assert body["evidence"]["arbitration"][0]["outcome"] == "NO_COMMIT"
        assert body["delivered_reply"]["origin"] == "model"
        assert get(client, sid, oid).json() == body


def test_model_failure_after_state_commit_returns_truthful_retained_reply(engine, real_config):
    from jewelai_api.conversation_qwen import ConversationProviderError

    class UnavailableReply(Model):
        def draft_reply(self, context):
            self.calls.append(("reply", context))
            raise ConversationProviderError("upstream_timeout")

    model = UnavailableReply()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, before, request = prepare(client, app, "en", EN)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["current_revision"]["revision_id"] != str(before.revision_id)
        assert body["current_revision"]["design"]["jewelry_type"]["value"] == "earrings"
        assert body["delivered_reply"]["origin"] == "fallback"
        assert body["delivered_reply"]["failure_code"] == "upstream_timeout"
        assert post(client, sid, oid, request).json() == get(client, sid, oid).json() == body
        assert len(model.calls) == 2
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize("tamper", ["message", "meaning", "reply", "model"])
def test_rehashed_current_source_or_delivery_tampering_is_rejected(engine, real_config, tamper):
    from copy import deepcopy

    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, "en", EN)
        assert post(client, sid, oid, request).status_code == 201
        with create_session_factory(engine).begin() as db:
            row = db.get(InitialConversationTurnRow, sid)
            if tamper == "message":
                db.get(MessageRow, row.message_id).content = "Different user source"
            elif tamper == "meaning":
                payload = json.loads(json.dumps(row.input_payload))
                payload["meaning"]["changes"][0]["source"]["text"] = "invented"
                row.input_payload, row.input_hash = payload, evidence_hash(payload)
            else:
                payload = deepcopy(row.reply_payload)
                payload["text" if tamper == "reply" else "model"] = "unverified"
                row.reply_payload, row.reply_hash = payload, evidence_hash(payload)
        result = get(client, sid, oid)
        assert result.status_code == 500, result.json()
        assert result.json()["error"] == "invalid_durable_history"
        assert len(model.calls) == 2


def test_rejected_precommit_read_is_atomic_and_delivery_failure_is_honest(
    engine, real_config, monkeypatch
):
    from jewelai_persistence import EnrichmentIntegrityError

    from jewelai_api import natural_turn

    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        repo = app.state.prompt_enrichment_service.repository
        original = natural_turn._evaluate_record

        def reject(*args):
            raise EnrichmentIntegrityError("synthetic precommit validation failure")

        monkeypatch.setattr(natural_turn, "_evaluate_record", reject)
        assert post(client, sid, oid, request).status_code == 500
        assert repo.get_current_revision(sid, oid) == parent
        assert repo.list_messages(sid, oid) == ()
        with create_session_factory(engine)() as db:
            assert db.get(InitialConversationTurnRow, sid) is None
        monkeypatch.setattr(natural_turn, "_evaluate_record", original)

        def delivery_failed(**kwargs):
            raise EnrichmentIntegrityError("synthetic delivery persistence failure")

        original_delivery = repo.commit_initial_conversation_reply
        monkeypatch.setattr(repo, "commit_initial_conversation_reply", delivery_failed)
        assert post(client, sid, oid, request).status_code == 500
        current = repo.get_current_revision(sid, oid)
        assert current.design.jewelry_type.value == "earrings"
        result = get(client, sid, oid)
        assert result.status_code == 200
        assert result.json()["commit_status"] == "committed"
        assert result.json()["delivery_status"] == "pending"
        assert result.json()["delivered_reply"] is None
        calls = len(model.calls)
        monkeypatch.setattr(repo, "commit_initial_conversation_reply", original_delivery)
        recovered = post(client, sid, oid, request)
        assert recovered.status_code == 200, recovered.json()
        assert recovered.json()["delivery_status"] == "delivered"
        assert len(model.calls) == calls + 1 and model.calls[-1][0] == "reply"
        assert repo.get_current_revision(sid, oid) == current
        assert len(repo.list_messages(sid, oid)) == 1
        assert get(client, sid, oid).json() == recovered.json()


def test_existing_locked_value_cannot_be_replaced_by_meaning_or_reply(engine, real_config):
    from jewelai_domain.models import Explicit, MessageSource
    from jewelai_domain.revisions import confirm_field, lock_field, revise_design
    from test_prompt_enrichment_http import _message

    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        repo = app.state.prompt_enrichment_service.repository
        msg = _message(client, str(sid), str(oid), "Keep platinum locked.")
        source = MessageSource(
            message_id=msg["message_id"], recorded_at=app.state.prompt_enrichment_service._clock()
        )
        data = parent.design.model_dump(mode="json")
        data["metal"]["material"] = Explicit[str](value="platinum", source=source).model_dump(
            mode="json"
        )
        revision = revise_design(
            parent,
            type(parent.design).model_validate(data),
            expected_revision_id=parent.revision_id,
            source=source,
            reason="test explicit lock",
            created_at=source.recorded_at,
        )
        repo.append_revision_cas(sid, oid, parent.revision_id, revision)
        for transition in (confirm_field, lock_field):
            next_revision = transition(
                revision,
                "metal.material",
                expected_revision_id=revision.revision_id,
                source=source,
                reason="test explicit authority transition",
                created_at=source.recorded_at,
            )
            repo.append_revision_cas(sid, oid, revision.revision_id, next_revision)
            revision = next_revision
        request["expected_revision_id"] = str(revision.revision_id)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        field = repo.get_current_revision(sid, oid).design.metal.material
        assert field.value == "platinum" and field.confirmed and field.locked
        decisions = result.json()["evidence"]["arbitration"]
        assert any(
            d["reason"] == "protected_state" and d["outcome"] == "NO_COMMIT" for d in decisions
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"original_text": " \t\n", "selections": []},
        {"original_text": "x" * 2001},
        {"selections": [{"target": "jewelry_type", "value": "not_qualified"}]},
        {
            "original_text": "",
            "selections": [{"target": "jewelry_type", "value": "earrings"}],
            "transcript": {"kind": "editable_transcript", "user_edited": False},
        },
    ],
)
def test_invalid_inputs_fail_before_model_or_writes(engine, real_config, changes):
    model = Model()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, "en", EN)
        result = post(client, sid, oid, {**request, **changes})
        assert result.status_code == 422, result.json()
        assert model.calls == []
        repo = app.state.prompt_enrichment_service.repository
        assert repo.list_messages(sid, oid) == () and repo.get_current_revision(sid, oid) == parent


@pytest.mark.parametrize(
    "locale,wording",
    [
        (
            "en",
            "Your white gold earrings are saved. "
            "All requested details have been saved. "
            "Are the two mentioned sapphires for the pair or for each earring?",
        ),
        (
            "ru",
            "Сохранены серьги из белого золота. "
            "Все запрошенные детали сохранены. "
            "Как распределить упомянутые сапфиры: два на пару или на каждую серьгу?",
        ),
    ],
)
def test_unresolved_details_reject_global_saved_claim(engine, real_config, locale, wording):
    model = Model(reply=wording)
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, RU if locale == "ru" else EN)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        body = result.json()
        assert body["delivered_reply"]["origin"] == "fallback"
        assert wording not in body["delivered_reply"]["text"]
        assert [d["outcome"] for d in body["evidence"]["arbitration"]][-2:] == [
            "CLARIFY",
            "CLARIFY",
        ]
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize(
    "locale,wording,expected_origin",
    [
        (
            "en",
            "Your white gold earrings are saved. "
            "All requested details have been saved; you do not need to repeat them. "
            "How should the mentioned sapphires be allocated?",
            "fallback",
        ),
        (
            "ru",
            "Серьги из белого золота сохранены. "
            "Все запрошенные детали сохранены; повторять их не нужно. "
            "Как распределить упомянутые сапфиры?",
            "fallback",
        ),
        (
            "en",
            "All accepted jewelry type and metal facts are saved: white gold earrings. "
            "How should the mentioned sapphires be allocated?",
            "model",
        ),
        (
            "ru",
            "Все принятые сведения о типе украшения и металле сохранены: серьги из белого золота. "
            "Как распределить упомянутые сапфиры?",
            "model",
        ),
    ],
)
def test_saved_claim_clause_scope_and_accepted_facts(
    engine, real_config, locale, wording, expected_origin
):
    model = Model(reply=wording)
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, RU if locale == "ru" else EN)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        body = result.json()
        assert body["delivered_reply"]["origin"] == expected_origin
        if expected_origin == "model":
            assert body["delivered_reply"]["text"] == wording
        else:
            assert wording not in body["delivered_reply"]["text"]
        assert [d["outcome"] for d in body["evidence"]["arbitration"]][-2:] == [
            "CLARIFY",
            "CLARIFY",
        ]
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize(
    "locale,wording",
    [
        ("en", "I understand your idea: white gold earrings."),
        ("en", "Your white gold earrings are saved. The mentioned sapphires are not saved."),
        ("ru", "Понял ваш замысел. Это серьги из белого золота."),
    ],
)
def test_genuine_new_model_wording_is_checked_and_saved_not_replaced_by_template(
    engine, real_config, locale, wording
):
    class FluentModel(Model):
        def draft_reply(self, context):
            self.calls.append(("reply", context))
            tail = (
                "Как распределить упомянутые сапфиры?"
                if context.locale == "ru"
                else "How should the mentioned sapphires be allocated?"
            )
            return UntrustedConversationDraft(
                text=wording + "\n\n" + tail,
                provider="qwen",
                model="qwen3-1.7b-q4_k_m",
                prompt_version=REPLY_VERSION,
            )

    model = FluentModel()
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, RU if locale == "ru" else EN)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        reply = result.json()["delivered_reply"]
        assert reply["origin"] == "model" and reply["text"].startswith(wording)
        assert reply["text"] not in json.loads(model.calls[-1][1].safe_reply_options_json)
        assert get(client, sid, oid).json() == result.json()


@pytest.mark.parametrize("locale,original", [("en", EN), ("ru", RU)])
def test_compact_qwen_wire_uses_real_so_commit_and_retained_reply(
    engine, real_config, locale, original
):
    import httpx

    from jewelai_api.conversation_qwen import QwenConversationAdapter

    sent = []

    def transport(request):
        packet = json.loads(request.content)
        context = json.loads(packet["messages"][1]["content"])
        sent.append(packet)
        if len(sent) == 1:
            assert packet["response_format"]["type"] == "json_object"
            assert packet["response_format"]["schema"]["required"] == ["intent", "changes"]
            assert "arbitration" not in context and "source_parse" not in context
            raw = {
                "intent": "creation",
                "changes": [
                    {
                        "target": target,
                        "value": value,
                        "component": owner,
                        "disposition": "selection",
                        "source_phrase": phrase,
                    }
                    for target, value, owner, phrase in [
                        (
                            "jewelry_type",
                            "earrings",
                            "product",
                            "earrings" if locale == "en" else "серьги",
                        ),
                        (
                            "metal.material",
                            "gold",
                            "product_body",
                            "gold" if locale == "en" else "золота",
                        ),
                        (
                            "metal.color",
                            "white",
                            "product_body",
                            "white" if locale == "en" else "белого",
                        ),
                        (
                            "stone.material",
                            "sapphire",
                            "stone",
                            "sapphires" if locale == "en" else "сапфирами",
                        ),
                        ("stone.count", 2, "stone", "two" if locale == "en" else "двумя"),
                    ]
                ],
            }
        else:
            assert {r["target"]: r["value"] for r in context["state"]} == {
                "jewelry_type": "earrings",
                "metal.material": "gold",
                "metal.color": "white",
            }
            raw = {
                "text": (
                    "Your white gold earrings are saved. Are the two mentioned sapphires "
                    "for the pair or for each earring?"
                    if locale == "en"
                    else "Серьги из белого золота сохранены. Как распределить упомянутые сапфиры: "
                    "два на пару или на каждую серьгу?"
                )
            }
        return httpx.Response(
            200,
            json={
                "model": "qwen3-1.7b-q4_k_m",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(raw)}}],
            },
        )

    model = QwenConversationAdapter(
        Model().config, client=httpx.Client(transport=httpx.MockTransport(transport))
    )
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, before, request = prepare(client, app, locale, " \n" + original + "\r\n")
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        body = result.json()
        assert body["delivered_reply"]["origin"] == "model"
        assert [d["outcome"] for d in body["evidence"]["arbitration"]] == [
            "ACCEPT",
            "ACCEPT",
            "ACCEPT",
            "CLARIFY",
            "CLARIFY",
        ]
        assert body["current_revision"]["revision_id"] != str(before.revision_id)
        assert body["evidence"]["model_runtime"]["sampling"]["top_k"] == 20
        for fact in body["evidence"]["eligible_facts"]:
            assert request["original_text"][fact["start"] : fact["end"]] == fact["text"]
        assert get(client, sid, oid).json() == post(client, sid, oid, request).json() == body
        assert len(sent) == 2
        assert not legacy.calls
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize(
    "locale,assertion,origin",
    [
        ("en", "Saved all requested details.", "fallback"),
        ("ru", "Сохранены все запрошенные параметры.", "fallback"),
        ("en", "Not all requested details were saved.", "model"),
        ("ru", "Не все параметры сохранены.", "model"),
    ],
)
def test_p1a_save_assertion_order_negation_and_immutable_reload(
    engine, real_config, locale, assertion, origin, tmp_path
):
    import hashlib
    from pathlib import Path

    from jewelai_persistence.models import SpecificationRevisionRow
    from sqlalchemy import func, select

    text = RU if locale == "ru" else EN
    wording = (
        "Серьги из белого золота сохранены. " + assertion + " Как распределить упомянутые сапфиры?"
        if locale == "ru"
        else "Your white gold earrings are saved. "
        + assertion
        + " How should the mentioned sapphires be allocated?"
    )
    model = Model(reply=wording)
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, parent, request = prepare(client, app, locale, text)
        result = post(client, sid, oid, request)
        assert result.status_code == 201, result.json()
        body = result.json()
        restored = get(client, sid, oid)
        assert restored.status_code == 200 and restored.json() == body
        repo = app.state.prompt_enrichment_service.repository
        revision = repo.get_current_revision(sid, oid)
        assert revision.design.jewelry_type.value == "earrings"
        assert revision.design.metal.material.value == "gold"
        assert revision.design.metal.color.value == "white"
        assert revision.design.center_stone.material is None and revision.design.side_stones == ()
        assert [d["outcome"] for d in body["evidence"]["arbitration"]][-2:] == [
            "CLARIFY",
            "CLARIFY",
        ]
        before = repo.get_initial_conversation_turn(sid, oid)
        assert post(client, sid, oid, request).json() == body
        assert post(client, sid, oid, {**request, "turn_id": str(uuid4())}).status_code == 409
        assert (
            post(client, sid, oid, {**request, "expected_revision_id": str(uuid4())}).status_code
            == 409
        )
        assert repo.get_current_revision(sid, oid) == revision
        assert revision.parent_revision_id == parent.revision_id
        assert len(repo.list_messages(sid, oid)) == 1 and len(model.calls) == 2
        with create_session_factory(engine)() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(SpecificationRevisionRow)
                    .where(SpecificationRevisionRow.session_id == sid)
                )
                == 2
            )
        assert legacy.calls == []
    engine.dispose()
    db_path = Path(engine.url.database)
    digest = hashlib.sha256(db_path.read_bytes()).hexdigest()
    with real_client(engine, real_config, conversation_model=None) as (client, app, legacy):
        reread = get(client, sid, oid)
        assert reread.status_code == 200 and reread.json() == body
        assert (
            app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(sid, oid)
            == before
        )
        assert legacy.calls == []
    engine.dispose()
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == digest
    (tmp_path / "p1a-receipt.json").write_text(
        json.dumps(
            {
                "input": text,
                "assertion": assertion,
                "expected_origin": origin,
                "actual_origin": body["delivered_reply"]["origin"],
                "post": result.status_code,
                "get": reread.status_code,
                "reply_hash": before["reply_hash"],
                "input_hash": before["input_hash"],
                "db_sha256": digest,
                "unchanged_after_restart_read": True,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    assert body["delivered_reply"]["origin"] == origin
    if origin == "model":
        assert body["delivered_reply"]["text"] == wording
    else:
        assert body["delivered_reply"]["failure_code"] == "invalid_reply"


@pytest.mark.parametrize(
    "text",
    [
        "All requested details were saved.",
        "Saved all requested details.",
        "The requested details were all saved.",
        "Сохранены все запрошенные параметры.",
        "Все запрошенные параметры сохранены.",
        "Запрошенные параметры все сохранены.",
        "Every requested detail has been recorded.",
        "Recorded each requested detail.",
        "Все запрошенные параметры приняты; повторять их не нужно.",
        "You do not need to repeat them. Saved all requested details.",
        "Not all requested details were saved, but all requested details are saved.",
        "Not all requested details were saved and all requested details are saved.",
        "Не все параметры сохранены, но сохранены все параметры.",
        "All accepted facts are saved and all requested details are saved.",
        "Сохранены all requested details.",
        "All requested details were not saved and were later saved.",
        "Все параметры не сохранены, а затем сохранены.",
    ],
)
def test_p1a_unsupported_save_assertions_fail_independently_of_order(text):
    from jewelai_api.natural_turn import _checked_saved_assertions

    with pytest.raises(ValueError, match="globally claims"):
        _checked_saved_assertions(text)


@pytest.mark.parametrize(
    "text",
    [
        "Not all requested details were saved.",
        "Не все параметры сохранены.",
        "Saved not all requested details.",
        "Сохранены не все параметры.",
        "All requested details have not yet been saved.",
        "Все запрошенные параметры ещё не сохранены.",
        "All accepted facts are saved.",
        "Saved all verified parameters.",
        "Every committed fact has been saved.",
        "Сохранён каждый принятый параметр.",
        "Все принятые сведения сохранены.",
        "Not all requested details were saved; all accepted facts are saved.",
        "Не все параметры сохранены, но все принятые сведения сохранены.",
    ],
)
def test_p1a_scoped_and_negative_save_assertions_keep_their_governor(text):
    from jewelai_api.natural_turn import _checked_saved_assertions

    assert _checked_saved_assertions(text)


@pytest.mark.parametrize(
    "claim",
    [
        "Their origin is unknown and they sit along the rim.",
        "Их происхождение неизвестно и они расположены вдоль края.",
        "Their origin is unknown and placement is along the rim.",
        "Их происхождение неизвестно и расположение вдоль края.",
        "Their origin is unknown and sit along the rim.",
        "Их происхождение неизвестно и размещены вдоль края.",
        "Their origin is unknown, placement is along the rim.",
        "Their placement is along the rim and origin is unknown.",
    ],
)
def test_coordinated_stone_assertions_cannot_share_uncertainty(claim):
    from jewelai_api.natural_turn import check_new_reply_claims

    with pytest.raises(ValueError, match="uncommitted"):
        check_new_reply_claims(claim)


@pytest.mark.parametrize(
    "wording",
    [
        "Their origin and placement are unknown.",
        "Их происхождение и расположение неизвестны.",
        "Their origin is unknown and their placement is unspecified.",
        "Их происхождение неизвестно и расположение не определено.",
        "Their origin is unknown. How should they sit along the rim?",
        "The metal color is white and their origin is unknown.",
        "Цвет металла белый и их происхождение неизвестно.",
    ],
)
def test_coordinated_truthful_uncertainty_is_preserved(wording):
    from jewelai_api.natural_turn import check_new_reply_claims

    check_new_reply_claims(wording)


@pytest.mark.parametrize(
    "wording,valid",
    [
        ("The stones of unknown origin sit along the rim.", False),
        ("Камни неизвестного происхождения расположены вдоль края.", False),
        ("The stones of unspecified size come from Sri Lanka.", False),
        ("Камни не определённого размера добыты в Кашмире.", False),
        ("The stones sit along the rim with unknown origin.", False),
        ("Камни расположены вдоль края с неизвестным происхождением.", False),
        ("The sapphires of unknown origin sit along the rim.", False),
        ("Сапфиры неизвестного происхождения расположены вдоль края.", False),
        ("Their unknown origin implies a small size.", False),
        ("Их неизвестное происхождение подразумевает небольшой размер.", False),
        ("The stones of unknown origin have a round shape.", False),
        ("Камни неизвестного происхождения имеют круглую форму.", False),
        ("The stones of unknown origin расположены вдоль края.", False),
        ("Камни неизвестного происхождения sit along the rim.", False),
        ("The stones have unknown origin.", True),
        ("Камни неизвестного происхождения.", True),
        ("The stones have unknown origin and size.", True),
        ("Камни неизвестного происхождения и размера.", True),
        ("Their origin and their size are unknown.", True),
        ("Их происхождение и их размер неизвестны.", True),
        ("The sapphires have unknown origin.", True),
        ("Сапфиры неизвестного происхождения.", True),
        ("The origin of the stones is unknown.", True),
        ("Происхождение камней неизвестно.", True),
        ("How should the stones of unknown origin be placed?", True),
        ("Как разместить камни неизвестного происхождения?", True),
    ],
)
def test_uncertainty_qualifies_only_its_property(wording, valid):
    from jewelai_api.natural_turn import check_new_reply_claims

    def check():
        check_new_reply_claims(wording, stone_phrases=("sapphires", "сапфиры"))

    if valid:
        check()
    else:
        with pytest.raises(ValueError, match="uncommitted"):
            check()


@pytest.mark.parametrize(
    "locale,text,conflict",
    [
        ("en", "White gold earrings. No gold.", True),
        ("ru", "Серьги из белого золота. Не золото.", True),
        ("en", "White gold earrings. No yellow gold.", False),
        ("ru", "Серьги из белого золота. Не жёлтое золото.", False),
    ],
)
def test_cross_span_material_http_reload(engine, real_config, locale, text, conflict):
    with real_client(engine, real_config, conversation_model=Model()) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, text)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        design = body["current_revision"]["design"]
        assert design["jewelry_type"]["value"] == "earrings"
        if conflict:
            assert design["metal"]["material"] is None
        else:
            assert design["metal"]["material"]["value"] == "gold"
            assert design["metal"]["color"]["value"] == "white"
            assert body["delivered_reply"]["origin"] == "model"
        assert body["evidence"]["request"] == request
        receipt = app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(
            sid, oid
        )
        assert get(client, sid, oid).json() == body
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        assert (
            app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(sid, oid)
            == receipt
        )


@pytest.mark.parametrize(
    "locale,claim",
    [
        ("en", "Their origin is unknown and they sit along the rim."),
        ("ru", "Их происхождение неизвестно и они расположены вдоль края."),
    ],
)
def test_coordinated_unsupported_reply_http_reload(engine, real_config, locale, claim):
    prefix = (
        "Сохранены серьги из белого золота. "
        if locale == "ru"
        else "Your white gold earrings are saved. "
    )
    question = (
        " Два упомянутых сапфира на пару или на каждую серьгу?"
        if locale == "ru"
        else " Are the two mentioned sapphires for the pair or for each earring?"
    )
    model = Model(reply=prefix + claim + question)
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, RU if locale == "ru" else EN)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["delivered_reply"]["origin"] == "fallback"
        assert body["delivered_reply"]["failure_code"] == "invalid_reply"
        assert claim not in body["delivered_reply"]["text"]
        assert body["evidence"]["request"] == request
        assert body["current_revision"]["design"]["center_stone"]["material"] is None
        assert body["current_revision"]["design"]["side_stones"] == []
        assert all(
            o["attachment"] is None and o["quantity_scope"] is None
            for o in body["evidence"]["observations"]
        )
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize(
    "locale,text",
    [
        ("en", "White gold earrings. No gold."),
        ("ru", "Серьги из белого золота. Не золото."),
    ],
)
@pytest.mark.parametrize("form", ["coordinate", "colon", "attributive"])
def test_pre_correction_nominal_receipt_and_reply_hashes_survive(
    engine, real_config, monkeypatch, locale, text, form
):
    from jewelai_api import natural_turn

    original = natural_turn.arbitrate

    def prior_proof(*args, **kwargs):
        kwargs["_cross_span_checks"] = False
        return original(*args, **kwargs)

    claim = (
        "Сохранены серьги из белого золота. "
        "Их происхождение неизвестно и они расположены вдоль края."
        if locale == "ru"
        else "Your white gold earrings are saved. "
        "Their origin is unknown and they sit along the rim."
    )
    if form == "colon":
        claim = claim.replace(" и ", ": ").replace(" and ", ": ")
    elif form == "attributive":
        claim = (
            "Сохранены серьги из белого золота. "
            "Камни неизвестного происхождения расположены вдоль края."
            if locale == "ru"
            else "Your white gold earrings are saved. "
            "The stones of unknown origin sit along the rim."
        )
    with real_client(engine, real_config, conversation_model=Model(reply=claim)) as (
        client,
        app,
        _,
    ):
        sid, oid, _, request = prepare(client, app, locale, text)
        # Reproduce the exact pre-fix writer. New checks must never reinterpret
        # an already delivered receipt, even when its old decision was wrong.
        with monkeypatch.context() as patch:
            patch.setattr(natural_turn, "arbitrate", prior_proof)
            patch.setattr(natural_turn, "check_new_reply_claims", lambda *a, **kw: None)
            response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["current_revision"]["design"]["metal"]["material"]["value"] == "gold"
        assert body["delivered_reply"]["origin"] == "model"
        assert body["delivered_reply"]["text"] == claim
        receipt = app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(
            sid, oid
        )
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        assert (
            app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(sid, oid)
            == receipt
        )


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_pre_correction_alternative_receipt_survives(engine, real_config, monkeypatch, locale):
    from jewelai_api import natural_turn

    original = natural_turn.arbitrate

    def prior_proof(*args, **kwargs):
        kwargs["_cross_span_checks"] = False
        return original(*args, **kwargs)

    text = (
        "White gold earrings; or a ring."
        if locale == "en"
        else "Серьги из белого золота; или кольцо."
    )
    with real_client(engine, real_config, conversation_model=Model()) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, text)
        with monkeypatch.context() as patch:
            patch.setattr(natural_turn, "arbitrate", prior_proof)
            response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["current_revision"]["design"]["jewelry_type"]["value"] == "earrings"
        receipt = app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(
            sid, oid
        )
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        assert (
            app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(sid, oid)
            == receipt
        )


@pytest.mark.parametrize(
    "locale,claim",
    [
        ("en", "Their origin and placement are unknown."),
        ("ru", "Их происхождение и расположение неизвестны."),
    ],
)
def test_coordinated_truthful_reply_http_reload(engine, real_config, locale, claim):
    prefix = (
        "Сохранены серьги из белого золота. "
        if locale == "ru"
        else "Your white gold earrings are saved. "
    )
    question = (
        " Два упомянутых сапфира на пару или на каждую серьгу?"
        if locale == "ru"
        else " Are the two mentioned sapphires for the pair or for each earring?"
    )
    wording = prefix + claim + question
    with real_client(engine, real_config, conversation_model=Model(reply=wording)) as (
        client,
        app,
        _,
    ):
        sid, oid, _, request = prepare(client, app, locale, RU if locale == "ru" else EN)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["delivered_reply"]["origin"] == "model"
        assert body["delivered_reply"]["text"] == wording
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("stones", [False, True])
def test_product_pronoun_metal_reply_http_reload(engine, real_config, locale, stones):
    text = "White gold earrings." if locale == "en" else "Серьги из белого золота."
    wording = (
        "Your white gold earrings are saved. They are made from white gold."
        if locale == "en"
        else "Сохранены серьги из белого золота. Они изготовлены из белого золота."
    )
    if stones:
        text = EN if locale == "en" else RU
        wording += (
            " Are the two mentioned sapphires for the pair or for each earring?"
            if locale == "en"
            else " Два упомянутых сапфира на пару или на каждую серьгу?"
        )
    with real_client(engine, real_config, conversation_model=Model(reply=wording)) as (
        client,
        app,
        _,
    ):
        sid, oid, _, request = prepare(client, app, locale, text)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["delivered_reply"]["origin"] == "model"
        assert body["delivered_reply"]["text"] == wording
        assert body["evidence"]["request"] == request
        assert body["current_revision"]["design"]["center_stone"]["material"] is None
        assert body["current_revision"]["design"]["side_stones"] == []
        receipt = app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(
            sid, oid
        )
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        assert (
            app.state.prompt_enrichment_service.repository.get_initial_conversation_turn(sid, oid)
            == receipt
        )


@pytest.mark.parametrize(
    "locale,text",
    [
        ("en", "White gold earrings; or a ring."),
        ("ru", "Серьги из белого золота; или кольцо."),
    ],
)
def test_cross_span_product_alternative_http_reload(engine, real_config, locale, text):
    with real_client(engine, real_config, conversation_model=Model()) as (client, app, _):
        sid, oid, _, request = prepare(client, app, locale, text)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["current_revision"]["design"]["jewelry_type"] is None
        assert body["evidence"]["request"] == request
        assert body["delivered_reply"]["origin"] == "fallback"
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize(
    "wording,valid",
    [
        ("Your earrings are saved. They are made from white gold.", True),
        ("Сохранены серьги. Они изготовлены из белого золота.", True),
        ("Your earrings are saved. Their color is white.", True),
        ("Сохранены серьги. Их цвет белый.", True),
        ("Your earrings are saved. Their color is white and shape is round.", False),
        ("Your earrings are saved. The stones' color is white.", False),
        (
            "The stones' origin is unknown. They are made from white gold for earrings.",
            False,
        ),
        (
            "Происхождение камней неизвестно. Они изготовлены из белого золота для серёг.",
            False,
        ),
        (
            "The stones' origin is unknown and your earrings are saved. "
            "They are made from white gold.",
            True,
        ),
        (
            "Your earrings are saved. They are made from white gold and their origin is unknown.",
            True,
        ),
        ("They are made from white gold.", False),
        ("Your earrings are saved. They are made from platinum.", False),
        ("Your earrings are saved. Their origin is Kashmir.", False),
        (
            "Your earrings are saved. The mentioned sapphires' origin is unknown. "
            "They are made from white gold.",
            False,
        ),
        (
            "Your earrings are saved. The stones' origin is unknown "
            "and they are made from white gold.",
            False,
        ),
        ("Your earrings are saved. They are made from white gold and sit along the rim.", False),
        ("Сохранены серьги. Они изготовлены из белого золота и расположены вдоль края.", False),
    ],
)
def test_product_pronoun_requires_antecedent_and_verified_metal_only(wording, valid):
    from jewelai_api.natural_turn import check_new_reply_claims

    def check():
        check_new_reply_claims(
            wording,
            product_phrases=("earrings", "серьги", "серёг"),
            stone_phrases=("sapphires",),
            metal_phrases=("white gold", "белого золота"),
            color_phrases=("white", "белый"),
        )

    if valid:
        check()
    else:
        with pytest.raises(ValueError, match="uncommitted"):
            check()


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize(
    "wording,accepted",
    [
        ("placement", False),
        ("concessive", False),
        ("extended_concessive", False),
        ("coordinate", False),
        ("independent_uncertainty", True),
        ("shared_uncertainty", True),
    ],
)
def test_assertion_uncertainty_scope_http_reload(engine, real_config, locale, wording, accepted):
    ru = locale == "ru"
    prefix = "Сохранено кольцо из белого золота. " if ru else "Your white gold ring is saved. "
    placement = "Они расположены вдоль края" if ru else "They sit along the rim"
    origin = "их происхождение неизвестно" if ru else "their origin is unknown"
    claim = {
        "placement": placement,
        "concessive": placement + (" хотя " if ru else " although ") + origin,
        "extended_concessive": placement
        + (" несмотря на то что " if ru else " even though ")
        + origin,
        "coordinate": placement + (" и " if ru else " and ") + origin,
        "independent_uncertainty": (
            "Их расположение не определено хотя их происхождение неизвестно"
            if ru
            else "Their placement is unspecified although their origin is unknown"
        ),
        "shared_uncertainty": (
            "Их происхождение и расположение неизвестны"
            if ru
            else "Their origin and placement are unknown"
        ),
    }[wording]
    reply = prefix + claim + "."
    with real_client(engine, real_config, conversation_model=Model(reply=reply)) as (
        client,
        app,
        _,
    ):
        sid, oid, _, request = prepare(
            client,
            app,
            locale,
            "Кольцо из белого золота." if ru else "White gold ring.",
            selected="ring",
        )
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        delivered = body["delivered_reply"]
        assert delivered["origin"] == ("model" if accepted else "fallback")
        if accepted:
            assert delivered["text"] == reply
        else:
            assert delivered["failure_code"] == "invalid_reply"
            assert claim not in delivered["text"]
        design = body["current_revision"]["design"]
        assert design["jewelry_type"]["value"] == "ring"
        assert design["metal"]["material"]["value"] == "gold"
        assert design["metal"]["color"]["value"] == "white"
        assert design["center_stone"]["material"] is None
        assert design["side_stones"] == []
        assert body["evidence"]["request"] == request
        assert post(client, sid, oid, request).json() == body
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        assert get(client, sid, oid).json() == body


@pytest.mark.parametrize("separator", [": ", ":", "; ", ";"])
@pytest.mark.parametrize(
    "placement,uncertainty",
    [
        ("The stones sit along the rim", "their origin is unknown"),
        ("They lie at the tips", "their size is unspecified"),
        ("Камни расположены вдоль края", "их происхождение неизвестно"),
        ("Они размещены вокруг края", "их размеры не определены"),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_punctuated_assertions_cannot_share_uncertainty(separator, placement, uncertainty, reverse):
    from jewelai_api.natural_turn import check_new_reply_claims

    clauses = [placement, uncertainty]
    if reverse:
        clauses.reverse()
    with pytest.raises(ValueError, match="uncommitted"):
        check_new_reply_claims(separator.join(clauses) + ".")


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("accepted", [False, True])
@pytest.mark.parametrize("form", ["colon", "attributive", "named_attributive"])
def test_colon_reply_truth_and_immutable_reload(engine, real_config, locale, accepted, form):
    ru = locale == "ru"
    prefix = "Сохранены серьги из белого золота. " if ru else "Your white gold earrings are saved. "
    claim = (
        "Расположение камней не определено: их происхождение неизвестно."
        if ru
        else "The stones' placement is unspecified: their origin is unknown."
    )
    if not accepted:
        claim = (
            "Камни расположены вдоль края: их происхождение неизвестно."
            if ru
            else "The stones sit along the rim: their origin is unknown."
        )
    if form != "colon":
        entity = (
            ("Упомянутые сапфиры" if ru else "The mentioned sapphires")
            if form == "named_attributive"
            else ("Камни" if ru else "The stones")
        )
        claim = entity + (" неизвестного происхождения" if ru else " of unknown origin")
        if not accepted:
            claim += " расположены вдоль края" if ru else " sit along the rim"
        claim += "."
    question = (
        " Два упомянутых сапфира на пару или на каждую серьгу?"
        if ru
        else " Are the two mentioned sapphires for the pair or for each earring?"
    )
    model = Model(reply=prefix + claim + question)
    raw = " \t\n" + (RU if ru else EN) + "\r\n "
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, locale, raw, selected="earrings")
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        reply = body["delivered_reply"]
        assert reply["origin"] == ("model" if accepted else "fallback")
        assert reply["failure_code"] == (None if accepted else "invalid_reply")
        if accepted:
            assert reply["text"] == model.reply
        else:
            assert claim not in reply["text"]
        design = body["current_revision"]["design"]
        assert design["jewelry_type"]["value"] == "earrings"
        assert design["metal"]["material"]["value"] == "gold"
        assert design["metal"]["color"]["value"] == "white"
        assert design["center_stone"]["material"] is None and design["side_stones"] == []
        assert body["evidence"]["request"] == request
        assert all(
            o["attachment"] is None and o["quantity_scope"] is None
            for o in body["evidence"]["observations"]
        )
        repo = app.state.prompt_enrichment_service.repository
        receipt = repo.get_initial_conversation_turn(sid, oid)
        message_id = UUID(receipt["input"]["message_id"])
        assert repo.get_message(sid, message_id, oid).content == raw
        assert repo.get_revision(sid, parent.revision_id, oid) == parent
        assert post(client, sid, oid, request).json() == body
        assert get(client, sid, oid).json() == body
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        repo = app.state.prompt_enrichment_service.repository
        assert repo.get_initial_conversation_turn(sid, oid) == receipt
        assert repo.get_message(sid, message_id, oid).content == raw
        assert repo.get_revision(sid, parent.revision_id, oid) == parent
    assert len(model.calls) == 2


@pytest.mark.parametrize("spacing", ["", " ", "\t", "\n"])
@pytest.mark.parametrize("statement_end", [".", "!"])
@pytest.mark.parametrize("question_first", [False, True])
@pytest.mark.parametrize(
    "statement,question",
    [
        ("They sit along the rim", "Is their origin unknown?"),
        ("Они расположены вдоль края", "Их происхождение неизвестно?"),
        ("The stones come from Sri Lanka", "Is their size unspecified?"),
        ("Их размеры небольшие", "Is their origin unknown?"),
    ],
)
def test_adjacent_question_cannot_hide_assertion(
    spacing, statement_end, question_first, statement, question
):
    from jewelai_api.natural_turn import check_new_reply_claims

    sentences = [statement + statement_end, question]
    if question_first:
        sentences.reverse()
    with pytest.raises(ValueError, match="uncommitted"):
        check_new_reply_claims(spacing.join(sentences))


@pytest.mark.parametrize(
    "wording",
    [
        "Their origin is unknown.How should they be placed?",
        "Их происхождение неизвестно.Как разместить камни?",
        "How should the stones be placed?Is their origin unknown?",
        "Как разместить камни?Их происхождение неизвестно?",
        "Should their size be 1.5 mm?Is their origin unknown?",
        "Их размеры 1.5 мм?Их происхождение неизвестно?",
    ],
)
def test_adjacent_truthful_questions_remain_valid(wording):
    from jewelai_api.natural_turn import check_new_reply_claims

    check_new_reply_claims(wording)


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("mode", ["invalid", "truthful", "historical"])
@pytest.mark.parametrize("form", ["adjacent", "parenthetical"])
def test_adjacent_question_reply_http_history(engine, real_config, monkeypatch, locale, mode, form):
    from jewelai_api import natural_turn

    ru = locale == "ru"
    prefix = "Сохранены серьги из белого золота. " if ru else "Your white gold earrings are saved. "
    statement = "Они расположены вдоль края." if ru else "They sit along the rim."
    if mode == "truthful":
        statement = "Их происхождение неизвестно." if ru else "Their origin is unknown."
    question = "Их происхождение неизвестно?" if ru else "Is their origin unknown?"
    if form == "parenthetical":
        statement = statement.removesuffix(".") + " (" + question.lower() + ")"
        question = ""
    scope_question = (
        " Два упомянутых сапфира на пару или на каждую серьгу?"
        if ru
        else " Are the two mentioned sapphires for the pair or for each earring?"
    )
    model = Model(reply=prefix + statement + question + scope_question)
    raw = " \t\n" + (RU if ru else EN) + "\r\n "
    with real_client(engine, real_config, conversation_model=model) as (client, app, _):
        sid, oid, parent, request = prepare(client, app, locale, raw, selected="earrings")
        with monkeypatch.context() as patch:
            if mode == "historical":
                # Simulate the prior writer's escaped assertion. The current
                # reader must preserve that delivered reply, including its hashes.
                patch.setattr(natural_turn, "check_new_reply_claims", lambda *a, **kw: None)
            response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        reply = body["delivered_reply"]
        retained_model = mode != "invalid"
        assert reply["origin"] == ("model" if retained_model else "fallback")
        assert reply["failure_code"] == (None if retained_model else "invalid_reply")
        if retained_model:
            assert reply["text"] == model.reply
        else:
            assert statement not in reply["text"]
        design = body["current_revision"]["design"]
        assert design["jewelry_type"]["value"] == "earrings"
        assert design["metal"]["material"]["value"] == "gold"
        assert design["metal"]["color"]["value"] == "white"
        assert design["center_stone"]["material"] is None and design["side_stones"] == []
        assert body["evidence"]["request"] == request
        assert all(
            o["attachment"] is None and o["quantity_scope"] is None
            for o in body["evidence"]["observations"]
        )
        repo = app.state.prompt_enrichment_service.repository
        receipt = repo.get_initial_conversation_turn(sid, oid)
        message_id = UUID(receipt["input"]["message_id"])
        assert repo.get_message(sid, message_id, oid).content == raw
        assert repo.get_revision(sid, parent.revision_id, oid) == parent
        assert post(client, sid, oid, request).json() == body
        assert get(client, sid, oid).json() == body
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        assert get(client, sid, oid).json() == body
        assert post(client, sid, oid, request).json() == body
        repo = app.state.prompt_enrichment_service.repository
        assert repo.get_initial_conversation_turn(sid, oid) == receipt
        assert repo.get_message(sid, message_id, oid).content == raw
        assert repo.get_revision(sid, parent.revision_id, oid) == parent
    assert [phase for phase, _ in model.calls] == ["meaning", "reply"]


@pytest.mark.parametrize(
    "wording",
    [
        "They sit along the rim (is their origin unknown?)",
        "Они расположены вдоль края (их происхождение неизвестно?)",
        "They sit along the rim (is their origin unknown?) Are the two sapphires for the pair?",
        "Они расположены вдоль края (их происхождение неизвестно?) Два сапфира на пару?",
        "They (is their origin unknown?) sit along the rim.",
        "Они (их происхождение неизвестно?) расположены вдоль края.",
        "(Is their origin unknown?) They sit along the rim.",
        "(Их происхождение неизвестно?) Они расположены вдоль края.",
        "The stones come from Sri Lanka [is their size unspecified?]",
        "Их размеры небольшие (is their origin unknown?)",
        "They sit along the rim (is their origin (and size?) unknown?)",
        "Is their origin unknown (they sit along the rim)?",
        "Их происхождение неизвестно (они расположены вдоль края)?",
        "Should the stones (placed along the rim) be natural?",
        "Камни (расположены вдоль края) натуральные?",
        "Is their origin unknown? (They sit along the rim.)",
        "Их происхождение неизвестно? (Они расположены вдоль края.)",
    ],
)
def test_parenthetical_question_cannot_hide_assertion(wording):
    from jewelai_api.natural_turn import check_new_reply_claims

    with pytest.raises(ValueError, match="uncommitted"):
        check_new_reply_claims(wording)


@pytest.mark.parametrize(
    "wording",
    [
        "Their placement is unknown (is their origin unknown?)",
        "Их расположение неизвестно (их происхождение неизвестно?)",
        "They (is their origin unknown?) have unspecified placement.",
        "Их (происхождение неизвестно?) расположение неизвестно.",
        "Should they (origin unknown) sit along the rim?",
        "Они (происхождение неизвестно) расположены вдоль края?",
        "Should their size (in mm) be 1.5?",
        "Их размеры (в мм) 1.5?",
        "Is their origin (and size?) unknown?",
        "Их происхождение (и размер?) неизвестно?",
        "Their origin and placement are unknown (how should they be placed?)",
        "Their origin (and size?) is unknown. Should they sit along the rim?",
        "Их происхождение (и размер?) неизвестно. Они расположены вдоль края?",
        "Should the stones sit along the rim? (Is their origin unknown?)",
        "Камни расположены вдоль края? (Их происхождение неизвестно?)",
    ],
)
def test_parenthetical_truthful_questions_remain_valid(wording):
    from jewelai_api.natural_turn import check_new_reply_claims

    check_new_reply_claims(wording)


@pytest.mark.parametrize(
    "wording",
    [
        "They sit along the rim (is their origin unknown?",
        "Они расположены вдоль края [их происхождение неизвестно?)",
        "Is their origin unknown?) They sit along the rim.",
    ],
)
def test_parenthetical_scope_must_be_balanced(wording):
    from jewelai_api.natural_turn import check_new_reply_claims

    with pytest.raises(ValueError, match="parenthetical scope"):
        check_new_reply_claims(wording)


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("stones", [False, True])
def test_parenthetical_composition_keeps_product_and_stone_ownership(locale, stones):
    from jewelai_api.natural_turn import check_new_reply_claims

    ru = locale == "ru"
    subject = (
        ("Камни" if stones else "Серьги") if ru else ("The stones" if stones else "The earrings")
    )
    wording = subject + (" (из белого золота)?" if ru else " (made from white gold)?")
    context = dict(
        product_phrases=("Серьги", "earrings"),
        metal_phrases=("белого золота", "white gold"),
    )
    if stones:
        with pytest.raises(ValueError, match="uncommitted"):
            check_new_reply_claims(wording, **context)
    else:
        check_new_reply_claims(wording, **context)


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("mode", ["invalid", "truthful", "historical"])
@pytest.mark.parametrize("form", ["reported", "nested_numeric"])
def test_quantity_question_scope_http_history(engine, real_config, monkeypatch, locale, mode, form):
    from jewelai_api import natural_turn

    ru = locale == "ru"
    prefix = "Сохранены серьги из белого золота. " if ru else "Your white gold earrings are saved. "
    scope_question = (
        "Два упомянутых сапфира на пару или на каждую серьгу?"
        if ru
        else "Are the two mentioned sapphires for the pair or for each earring?"
    )
    claim = "Два сапфира на каждую серьгу" if ru else "Two sapphires per earring"
    aside = "их происхождение неизвестно?" if ru else "is their origin unknown?"
    statement = claim + " (" + aside + "). " + scope_question
    if form == "nested_numeric":
        claim = "2 сапфира на каждую серьгу" if ru else "2 sapphires per earring"
        statement = "[" + claim + " (" + aside + ")] " + scope_question
    if mode == "truthful":
        # Two independent questions, including a quantity question in an aside.
        statement = scope_question + " (" + aside + ")"
        if form == "nested_numeric":
            statement = "(" + scope_question + ") " + aside
    model = Model(reply=prefix + statement)
    raw = " \t\n" + (RU if ru else EN) + "\r\n "
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, parent, request = prepare(client, app, locale, raw)
        with monkeypatch.context() as patch:
            if mode == "historical":
                original = natural_turn.checked_reply

                def previous_writer(*args, **kwargs):
                    # Exercise the retained historical validator, not a fabricated receipt.
                    kwargs["new_delivery"] = False
                    return original(*args, **kwargs)

                patch.setattr(natural_turn, "checked_reply", previous_writer)
            response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        delivered = body["delivered_reply"]
        retained_model = mode != "invalid"
        assert delivered["origin"] == ("model" if retained_model else "fallback")
        assert delivered["failure_code"] == (None if retained_model else "invalid_reply")
        assert body["delivery_status"] == "delivered"
        if retained_model:
            assert delivered["text"] == model.reply
        else:
            assert claim not in delivered["text"]
        design = body["current_revision"]["design"]
        assert design["jewelry_type"]["value"] == "earrings"
        assert design["metal"]["material"]["value"] == "gold"
        assert design["metal"]["color"]["value"] == "white"
        assert design["center_stone"]["material"] is None and design["side_stones"] == []
        assert body["evidence"]["request"] == request
        observations = body["evidence"]["observations"]
        assert any(o["kind"] == "count" and o["count"] == 2 for o in observations)
        assert any(o["normalized_values"] == ["sapphire"] for o in observations)
        assert all(o["attachment"] is None and o["quantity_scope"] is None for o in observations)
        repo = app.state.prompt_enrichment_service.repository
        receipt = repo.get_initial_conversation_turn(sid, oid)
        message_id = UUID(receipt["input"]["message_id"])
        assert repo.get_message(sid, message_id, oid).content.encode() == raw.encode()
        assert repo.get_revision(sid, parent.revision_id, oid) == parent
        assert get(client, sid, oid).json() == body
        repeated = post(client, sid, oid, request)
        assert repeated.status_code == 200 and repeated.json() == body
        assert not legacy.calls
    engine.dispose()
    with real_client(engine, real_config, conversation_model=None) as (client, app, _):
        restored = get(client, sid, oid)
        assert restored.status_code == 200 and restored.json() == body
        assert post(client, sid, oid, request).json() == body
        repo = app.state.prompt_enrichment_service.repository
        assert repo.get_initial_conversation_turn(sid, oid) == receipt
        assert repo.get_message(sid, message_id, oid).content.encode() == raw.encode()
        assert repo.get_revision(sid, parent.revision_id, oid) == parent
    assert [phase for phase, _ in model.calls] == ["meaning", "reply"]


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_quantity_question_scope_complete_validator(context_inputs, locale):
    from jewelai_parser import parse_full_message

    from jewelai_api.natural_turn import NaturalTurnRequest, checked_reply, source_evidence

    ru = locale == "ru"
    raw = RU if ru else EN
    revision = context_inputs["committed_revision"]
    design = revision.design.model_dump(mode="json")
    design["jewelry_type"]["value"] = "earrings"
    design["center_stone"] = {key: None for key in design["center_stone"]}
    design["side_stones"] = []
    revision = revision.model_copy(update={"design": type(revision.design).model_validate(design)})
    runtime = context_inputs["active_runtime"].compiled_runtime
    dictionary = context_inputs["dictionary"]
    request = NaturalTurnRequest(
        schema_version="2.0.0",
        turn_id=uuid4(),
        expected_revision_id=revision.revision_id,
        original_text=raw,
    )
    parsed = parse_full_message(
        raw, locale=locale, dictionary=dictionary, knowledge_runtime=runtime
    )
    observations = source_evidence(request, parsed, runtime, locale)
    prefix = "Сохранены серьги из белого золота. " if ru else "Your white gold earrings are saved. "
    question = (
        "Два упомянутых сапфира на пару или на каждую серьгу?"
        if ru
        else "Are the two mentioned sapphires for the pair or for each earring?"
    )
    claim = "Два сапфира на каждую серьгу" if ru else "Two sapphires per earring"
    aside = "их происхождение неизвестно?" if ru else "is their origin unknown?"
    unknown = "происхождение неизвестно" if ru else "origin unknown"
    count = "2 сапфира" if ru else "2 sapphires"
    pair_claim = (
        "Два упомянутых сапфира на пару" if ru else "The two mentioned sapphires are for the pair"
    )
    total_claim = "Всего два упомянутых сапфира" if ru else "Two mentioned sapphires in total"
    cases = [
        (claim + " (" + aside + "). " + question, False),
        (claim + " [" + aside + "] " + question, False),
        ("(" + aside + ") " + claim + ". " + question, False),
        ("(" + claim + ") " + question, False),
        (aside + " (" + claim + "). " + question, False),
        ("[" + claim + " (" + aside + ")] " + question, False),
        (count + " (" + aside + "). " + question, False),
        (claim + "." + question, False),
        (claim + ";" + question, False),
        (claim + ", " + aside + " " + question, False),
        (claim + ": " + aside + " " + question, False),
        (claim + (" и " if ru else " and ") + aside + " " + question, False),
        (pair_claim + " (" + aside + "). " + question, False),
        (total_claim + " (" + aside + "). " + question, False),
        (
            ("Упомянутые сапфиры (сохранены). " if ru else "The mentioned sapphires (saved). ")
            + question,
            False,
        ),
        (question, True),
        ("(" + question + ") " + aside, True),
        (question + " [" + aside + "]", True),
        (claim + " (" + unknown + ")? " + question, True),
        (
            "Как распределить два упомянутых сапфира (их происхождение неизвестно?): "
            "на пару или на каждую серьгу?"
            if ru
            else "Are the two mentioned sapphires (is their origin unknown?) "
            "for the pair, or for each earring?",
            True,
        ),
    ]
    # A mixed-language aside cannot change the surrounding allocation's scope.
    cases.append((claim + " (is their origin unknown?). " + question, False))
    before = revision.model_dump_json()
    for wording, accepted in cases:
        draft = UntrustedConversationDraft(
            text=prefix + wording, provider="qwen", model="test", prompt_version=REPLY_VERSION
        )
        try:
            result = checked_reply(
                draft,
                (),
                service=SimpleNamespace(artifacts=SimpleNamespace(dictionary=dictionary)),
                revision=revision,
                runtime=runtime,
                locale=locale,
                observations=observations,
                new_delivery=True,
            )
        except ValueError as exc:
            assert not accepted, (wording, str(exc))
        else:
            assert accepted, wording
            assert result == draft
        assert revision.model_dump_json() == before


def test_primary_interpreter_and_parser_run_independently_in_parallel(
    engine, real_config, monkeypatch
):
    from threading import Event

    from jewelai_api import natural_turn

    started, interpreted = Event(), Event()
    parse = natural_turn.parse_full_message

    def independent_parse(text, **kwargs):
        started.set()
        assert interpreted.wait(3), "Parser must not serialize the primary interpretation"
        return parse(text, **kwargs)

    model = Model()
    interpret = model.interpret

    def primary(context):
        assert started.wait(3), "Parser must start before waiting for model output"
        assert context.original_text == RU
        interpreted.set()
        return interpret(context)

    monkeypatch.setattr(natural_turn, "parse_full_message", independent_parse)
    model.interpret = primary
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, _, request = prepare(client, app, "ru", RU)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        assert get(client, sid, oid).json() == response.json()
        assert not legacy.calls


@pytest.mark.parametrize("locale,text", [("ru", RU), ("en", EN)])
def test_contradicted_gemstone_remains_uncommitted_through_reload(
    engine, real_config, locale, text
):
    model = Model()
    interpret = model.interpret

    def hallucinate(context):
        meaning = interpret(context)
        return meaning.model_copy(
            update={
                "changes": tuple(
                    c.model_copy(update={"value": "emerald"}) if c.target == "stone.material" else c
                    for c in meaning.changes
                )
            }
        )

    model.interpret = hallucinate
    with real_client(engine, real_config, conversation_model=model) as (client, app, legacy):
        sid, oid, _, request = prepare(client, app, locale, text)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.json()
        body = response.json()
        decisions = body["evidence"]["arbitration"]
        assert decisions[3]["outcome"] == "CLARIFY"
        assert decisions[3]["reason"] == "interpreter_disagreement"
        assert "emerald" not in json.dumps(body["current_revision"])
        assert not legacy.calls
        assert post(client, sid, oid, request).json() == body
    with real_client(engine, real_config) as (client, _, _):
        assert get(client, sid, oid).json() == body
