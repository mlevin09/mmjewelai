"""Directly affected source and lexical authority invariants; no model/provider calls."""

from uuid import uuid4

import pytest
from conftest import ROOT
from first_turn_kb_fixtures import PIN
from jewelai_domain.dictionary import load_domain_dictionary
from jewelai_domain.models import DesignRevision, MessageSource
from jewelai_parser import parse_full_message
from jewelai_persistence.knowledge_kb import KnowledgeApi
from kb2_story_fixtures import publish_story_fixture

from jewelai_api.first_turn_knowledge import FirstTurnKnowledge
from jewelai_api.kb2_runtime import Kb2Runtime, PublishedLexicon
from jewelai_api.natural_turn import transition
from jewelai_api.semantic_kb2 import (
    SemanticChangeV2,
    SemanticProposalV2,
    evaluate_input,
)


@pytest.fixture
def runtime(engine):
    factory = publish_story_fixture(engine)
    return Kb2Runtime.load(
        FirstTurnKnowledge(KnowledgeApi(factory, "semantic_orchestrator"), PIN),
        load_domain_dictionary(ROOT / "data/dictionary/v1.0.0.json"),
    )


def parent():
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    source = MessageSource(message_id=str(uuid4()), recorded_at=now)
    return DesignRevision(
        schema_version="1.0.0",
        design_id=uuid4(),
        revision_id=uuid4(),
        revision=1,
        created_at=now,
        event=dict(action="create", source=source, reason="test-only"),
        design={},
    )


@pytest.mark.parametrize(
    "text",
    [
        "No oval sapphires.",
        "Should I choose oval sapphires?",
        "Keep the oval sapphires.",
        "I want oval or round sapphires.",
    ],
)
def test_nonselected_group_anchor_cannot_authorize_affirmative_shape(runtime, text):
    before = parent()
    parsed = parse_full_message(text, locale="en", dictionary=runtime.lexicon)
    meaning = SemanticProposalV2(
        based_on_revision=before.revision_id,
        intent="creation",
        changes=(
            SemanticChangeV2(
                proposal_id="dishonest",
                target="stone.shape",
                value="oval",
                component="stone",
                disposition="selection",
                source_phrase="oval",
                group_sources=("oval", "sapphires"),
            ),
        ),
    )
    outcomes = evaluate_input(
        meaning, text=text, parsed=parsed, revision=before, runtime=runtime, locale="en"
    )
    design, decisions = transition(before, before.event.source, outcomes, runtime)
    assert not any(d.outcome == "SAVED" for d in decisions)
    assert design.stone_groups == ()


def test_unlocated_material_cannot_invent_center(runtime):
    before = parent()
    text = "I want sapphire."
    parsed = parse_full_message(text, locale="en", dictionary=runtime.lexicon)
    meaning = SemanticProposalV2(
        based_on_revision=before.revision_id,
        intent="creation",
        changes=(
            SemanticChangeV2(
                proposal_id="misallocated",
                target="center_stone.material",
                value="sapphire",
                component="center_stone",
                disposition="selection",
                source_phrase="sapphire",
            ),
        ),
    )
    results = evaluate_input(
        meaning, text=text, parsed=parsed, revision=before, runtime=runtime, locale="en"
    )
    assert results[0].reason == "explicit_location_missing"


def test_lexical_collision_and_review_state_do_not_gain_authority():
    base = load_domain_dictionary(ROOT / "data/dictionary/v1.0.0.json")

    def term(identity, status="curated"):
        return dict(
            entity_id=identity,
            entity_type="shape",
            term_revision_id=identity + "@1",
            term_id=identity,
            lang="en",
            text="round",
            is_preferred=True,
            review_status=status,
        )

    lexicon = PublishedLexicon(base, [term("one"), term("two")])
    assert lexicon.normalize("round", locale="en").outcome != "resolved"
    for status in ("unreviewed", "draft", "rejected"):
        assert (
            PublishedLexicon(base, [term("one", status)]).normalize("round", locale="en").outcome
            != "resolved"
        )
    from jewelai_domain.dictionary import DictionaryRegistry

    entry = base._bundle.entries[0]
    changed_entry = (
        entry.model_copy(update={"notes": "changed immutable lexical content"})
        if "notes" in type(entry).model_fields
        else entry.model_copy(
            update={
                "synonyms": entry.synonyms.model_copy(
                    update={"en": (*entry.synonyms.en, "test lexical content")}
                )
            }
        )
    )
    changed = DictionaryRegistry(
        base._bundle.model_copy(update={"entries": (changed_entry, *base._bundle.entries[1:])})
    )
    assert changed.artifact_version == base.artifact_version
    assert PublishedLexicon(base, []).content_hash != PublishedLexicon(changed, []).content_hash


def test_false_equivalence_is_explicit_review_required(runtime):
    outcome = runtime.qualify("karat", locale="en")
    assert outcome["outcome"] == "terminology_review_required"
    assert outcome["terms"]["false_equivalent_warnings"]


@pytest.mark.parametrize("locale,claim", [("en", "Saved silver."), ("ru", "Сохранено серебро.")])
def test_unreviewed_domain_recognition_rejects_reply_without_promoting_value(
    runtime, locale, claim
):
    from jewelai_api.conversation_model import UntrustedConversationDraft
    from jewelai_api.kb2_reply import REPLY_VERSION, check_reply
    from jewelai_api.semantic_kb2 import CandidateOutcome

    before = parent()
    assert runtime.lexicon.uncommitted_mentions(claim, locale, set())
    outcome = CandidateOutcome(
        proposal_id="saved",
        source=None,
        proposed_target="metal.material",
        canonical_target="metal.material",
        outcome="SAVED",
        reason="synthetic guard",
        qualification={},
    )
    with pytest.raises(ValueError):
        check_reply(
            UntrustedConversationDraft(
                text=claim, provider="test", model="test", prompt_version=REPLY_VERSION
            ),
            revision=before,
            runtime=runtime,
            locale=locale,
            outcomes=(outcome,),
            original_text="gold",
            model_runtime=dict(provider="test", model="test"),
        )


def test_unknown_shade_has_actual_published_lookup_not_implied_coverage(runtime):
    result = runtime.qualify(
        "deep cornflower-blue", locale="en", source_text="deep cornflower-blue"
    )
    assert result["lookup_performed"]
    assert result["outcome"] == "no_published_terminology"
    assert result["terminology_coverage"] == "no_published_term_coverage"
    assert not result["claim_lookup_performed"]
    assert result["claim_coverage"] == "not_looked_up"


def test_retired_first_turn_contract_is_rejected_before_any_history_or_knowledge_read():
    from jewelai_domain.retired_knowledge import RetiredKnowledgeContract

    from jewelai_api.natural_turn import _evaluate_record

    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError("Retired receipt attempted runtime lookup: " + name)

    with pytest.raises(RetiredKnowledgeContract):
        _evaluate_record(
            Forbidden(),
            Forbidden(),
            uuid4(),
            uuid4(),
            {"input": {"contract_version": "jewelai.us01.first-turn/2.0.0"}},
        )


def test_existing_typed_style_collection_has_no_three_field_cap(runtime):
    before = parent()
    text = "I want minimalist style."
    parsed = parse_full_message(text, locale="en", dictionary=runtime.lexicon)
    meaning = SemanticProposalV2(
        based_on_revision=before.revision_id,
        intent="creation",
        changes=(
            SemanticChangeV2(
                proposal_id="style",
                target="style",
                value=["minimalist"],
                component="product",
                disposition="selection",
                source_phrase="minimalist",
            ),
        ),
    )
    candidates = evaluate_input(
        meaning, text=text, parsed=parsed, revision=before, runtime=runtime, locale="en"
    )
    design, outcomes = transition(before, before.event.source, candidates, runtime)
    assert design.style.value == ("minimalist",)
    assert outcomes[0].outcome == "SAVED"
    assert outcomes[0].qualification["normalization_authority"] == "parser_typed_collection"


def test_group_quantity_without_explicit_scope_is_not_guessed(runtime):
    before = parent()
    text = "I want two oval sapphires."
    parsed = parse_full_message(text, locale="en", dictionary=runtime.lexicon)
    meaning = SemanticProposalV2(
        based_on_revision=before.revision_id,
        intent="creation",
        changes=(
            SemanticChangeV2(
                proposal_id="quantity",
                target="stone.count",
                value={"value": 2, "scope": "per_pair"},
                component="stone",
                disposition="selection",
                source_phrase="two",
                group_sources=("oval", "sapphires"),
            ),
        ),
    )
    candidates = evaluate_input(
        meaning, text=text, parsed=parsed, revision=before, runtime=runtime, locale="en"
    )
    design, outcomes = transition(before, before.event.source, candidates, runtime)
    assert design.stone_groups == ()
    assert not any(o.outcome == "SAVED" for o in outcomes)


def test_first_turn_draft_cannot_create_an_ungoverned_question(runtime):
    from jewelai_api.conversation_model import UntrustedConversationDraft
    from jewelai_api.kb2_reply import REPLY_VERSION, check_reply

    with pytest.raises(ValueError, match="governed clarification"):
        check_reply(
            UntrustedConversationDraft(
                text="What metal would you like?",
                provider="test",
                model="test",
                prompt_version=REPLY_VERSION,
            ),
            revision=parent(),
            runtime=runtime,
            locale="en",
            outcomes=(),
            original_text="gold",
            model_runtime=dict(provider="test", model="test"),
        )
