"""Unchanged round guards and cutoff invariants on shipped KB2 test support.

Historical modules remain intact; copied assertion bodies retain all parameters.
"""

import json
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import (
    ROOT,
    FakeAssetAccessSigner,
    FakeGenerationTaskPublisher,
    FakePrivateObjectStore,
    FakeTextUnderstandingProvider,
    FakeTokenVerifier,
)
from fastapi.testclient import TestClient
from kb2_http_support import client_for, counts, read, revision, submit
from kb2_http_support import get as first_get
from kb2_story_fixtures import publish_story_fixture
from test_kb2_stories_http import StoryModel
from test_kb2_stories_http import start as source_start

from jewelai_api import create_app
from jewelai_api.clarification_policy import Candidate
from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal, SourceSpan
from jewelai_api.settings import (
    ArtifactVersions,
    PromptEnrichmentRuntimeConfig,
    RuntimeSettings,
    _st02_sessions_created_from,
)


@pytest.fixture(scope="module")
def candidate():
    return Candidate.load(ROOT)


@pytest.fixture
def start(engine, candidate):
    publish_story_fixture(engine)
    with ExitStack() as contexts:

        def create():
            config = PromptEnrichmentRuntimeConfig()
            model = StoryModel(candidate)
            client, app = contexts.enter_context(client_for(engine, config, model))
            ctx = source_start(client, app, engine, "en", 0, model)
            ctx.config = config
            return ctx

        yield create


def test_generic_selector_existing_field_priority_and_protection(candidate):
    """Negative/control reuse of existing field data; no new production behavior."""
    from jewelai_domain.models_v1_1 import validate_design_revision

    rules = json.loads((ROOT / "data/rules/v2.0.0.json").read_text())["rules"]
    questions = json.loads((ROOT / "data/questions/v2.0.0.json").read_text())["entries"]
    payload = candidate.payload
    for rid in ("ask_metal_color", "ask_center_stone_shape"):
        rule = next(r for r in rules if r["rule_id"] == rid)
        question = next(q for q in questions if q["question_id"] == rule["action"]["question_id"])
        payload["fields"].append(
            dict(
                rule_id=rid,
                rule_version=rule["rule_version"],
                question_id=question["question_id"],
                target=question["target"],
                components=["product_body" if rid == "ask_metal_color" else "center_stone"],
                applies_when={},
                priority=rule["priority"],
                priority_source=f"data/rules/v2.0.0.json#{rid}",
                required_for_actions=[],
                options=[question["examples"][0]["dictionary_id"]],
                category=question["answer_contract"]["dictionary_category"],
                relevance_terms={"en": [question["target"].split(".")[-1]], "ru": ["уточнение"]},
                question=question["wording"],
            )
        )
    control = Candidate(
        payload, ROOT / "data/dictionary/v1.0.0.json", {f["target"] for f in payload["fields"]}
    )
    raw = json.loads(
        (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
    )
    raw["schema_version"] = "1.1.0"
    revision = validate_design_revision(raw)
    text = "color shape"
    meaning = SemanticProposal(
        based_on_revision=revision.revision_id,
        intent="uncertain",
        changes=(
            SemanticChange(
                proposal_id="color",
                target="metal.color",
                value="unresolved",
                component="product_body",
                disposition="uncertain",
                source=SourceSpan(start=0, end=5, text="color"),
            ),
            SemanticChange(
                proposal_id="shape",
                target="center_stone.shape",
                value="unresolved",
                component="center_stone",
                disposition="uncertain",
                source=SourceSpan(start=6, end=11, text="shape"),
            ),
        ),
    )
    chosen = control.select(revision, meaning, text, "en")
    assert chosen["rule_id"] == "ask_center_stone_shape"  # actual 900 > actual 600
    assert chosen["target"] == "center_stone.shape"
    # Target alone and stale/unverifiable source never create a question.
    assert control.select(revision, meaning, "other words", "en") is None
    raw["design"]["center_stone"]["shape"] = dict(
        availability="value",
        value="oval",
        origin="explicit",
        confirmed=True,
        locked=True,
        source=raw["event"]["source"],
    )
    protected = validate_design_revision(raw)
    assert control.select(protected, meaning, text, "en")["target"] == "metal.color"
    raw["design"]["metal"]["color"] = dict(
        availability="value",
        value="white",
        origin="explicit",
        confirmed=True,
        locked=True,
        source=raw["event"]["source"],
    )
    known = validate_design_revision(raw)
    assert control.select(known, meaning, text, "en") is None
    assert candidate.payload != payload  # Candidate edits cannot change an existing pin.
    trace(
        "generic_control",
        source_rules=[
            r for r in rules if r["rule_id"] in ("ask_metal_color", "ask_center_stone_shape")
        ],
        initial=revision,
        selected=chosen,
        protected=protected,
        known=known,
    )


@pytest.mark.parametrize(
    "locale,text,accepted",
    [
        ("en", "Your screw backs were not saved.", False),
        ("en", "Your screw backs might be saved.", False),
        ("en", "If you agree, screw backs are saved.", False),
        ("en", "Were your screw backs saved?", False),
        ("en", "Your screw backs are saved?", False),
        ("en", "Your screw backs. Something was saved.", False),
        ("en", "Your screw backs are saved.", True),
        ("en", "I saved your screw backs.", True),
        ("ru", "Винтовая застёжка не сохранена.", False),
        ("ru", "Возможно, винтовая застёжка сохранена.", False),
        ("ru", "Если вы согласны, винтовая застёжка сохранена.", False),
        ("ru", "Винтовая застёжка сохранена?", False),
        ("ru", "Сохранена ли винтовая застёжка.", False),
        ("ru", "Винтовая застёжка. Выбор сохранён.", False),
        ("ru", "Винтовая застёжка сохранена.", True),
        ("ru", "Ваш выбор: винтовая застёжка; он сохранён.", True),
    ],
)
def test_positive_commit_acknowledgement_guard(candidate, monkeypatch, locale, text, accepted):
    from jewelai_api.clarification_round import ClarificationRounds

    rounds = ClarificationRounds(None, candidate)
    monkeypatch.setattr(rounds, "_validate_domain_mentions", lambda *args: None)
    raw = json.loads(
        (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
    )
    from jewelai_domain.models_v1_1 import validate_design_revision

    rev = validate_design_revision(raw)
    decision = dict(outcome="APPLIED", binding=dict(value="screw_back"))
    if accepted:
        rounds._validate_reply(dict(text=text, origin="model"), decision, rev, locale)
    else:
        with pytest.raises(ValueError):
            rounds._validate_reply(dict(text=text, origin="model"), decision, rev, locale)


@pytest.mark.parametrize("outcome", ["SKIPPED", "UNKNOWN", "NO_CHANGE", "CLARIFY"])
@pytest.mark.parametrize(
    "locale,text,is_question",
    [
        ("en", "What closure would you like?", True),
        ("ru", "Какую застёжку вы хотите?", True),
        ("en", "You can continue whenever you like.", False),
        ("ru", "Можно продолжить в любое время.", False),
    ],
)
def test_closed_round_question_guard(candidate, monkeypatch, outcome, locale, text, is_question):
    from jewelai_domain.models_v1_1 import validate_design_revision

    from jewelai_api.clarification_round import ClarificationRounds

    rounds = ClarificationRounds(None, candidate)
    monkeypatch.setattr(rounds, "_validate_domain_mentions", lambda *args: None)
    rev = validate_design_revision(
        json.loads(
            (ROOT / "specs/jewelry-design-schema/fixtures/valid/empty-intake.json").read_text()
        )
    )
    accepted = is_question == (outcome == "CLARIFY")
    if accepted:
        rounds._validate_reply(dict(text=text, origin="model"), dict(outcome=outcome), rev, locale)
    else:
        with pytest.raises(ValueError):
            rounds._validate_reply(
                dict(text=text, origin="model"), dict(outcome=outcome), rev, locale
            )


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


def trace(case, **values):
    print(
        "ST02_DURABLE_EVIDENCE "
        + json.dumps(
            dict(case=case, **values),
            ensure_ascii=False,
            default=lambda v: v.model_dump(mode="json") if hasattr(v, "model_dump") else str(v),
        )
    )
