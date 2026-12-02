"""US-01 professional prompt regression: source proof and no invented numbers."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_conversation_model import context_inputs as context_inputs
from test_professional_knowledge_http import real_config as real_config
from test_semantic_proposal import inputs

from jewelai_api.conversation_model import UntrustedConversationDraft
from jewelai_api.conversation_openai import refine_metal_sources
from jewelai_api.conversation_qwen import REPLY_VERSION
from jewelai_api.natural_turn import NaturalTurnRequest, checked_reply, source_evidence
from jewelai_api.semantic_proposal import SemanticChange, SemanticProposal, arbitrate

PROFESSIONAL_REQUEST = (
    "Design an elegant pair of 18K white gold earrings featuring oval-cut, "
    "deep cornflower-blue sapphires complemented by round brilliant-cut and "
    "pear-shaped diamonds. A contemporary interpretation of classic fine jewelry, "
    "with balanced proportions, refined composition, delicate prong settings and "
    "minimal visible metal. Ensure a structurally sound, manufacturable design. "
    "Photorealistic jewelry rendering, realistic gemstone optics, three-quarter view, "
    "clean white background."
)


def _proposal(
    args, text, product_phrase, metal_phrase, color_phrase, product="earrings", color="white"
):
    changes = tuple(
        SemanticChange(
            proposal_id=f"model_{idx}",
            target=target,
            value=value,
            component=component,
            disposition="selection",
            source_phrase=phrase,
        )
        for idx, (target, value, component, phrase) in enumerate(
            (
                ("jewelry_type", product, "product", product_phrase),
                ("metal.material", "gold", "product_body", metal_phrase),
                ("metal.color", color, "product_body", color_phrase),
                ("stone.material", "sapphire", "stone", "sapphires"),
            )
        )
    )
    return SemanticProposal(
        based_on_revision=args["revision"].revision_id, intent="creation", changes=changes
    )


@pytest.mark.parametrize(
    "prompt,product_quote,metal_quote,color",
    [
        (PROFESSIONAL_REQUEST, "pair of earrings", "18K white gold", "white"),
        (PROFESSIONAL_REQUEST, "pair of 18K white gold earrings", "18K white gold", "white"),
        (
            (
                "Create a refined pair of 14K yellow gold earrings with oval-cut "
                "sapphires and brilliant diamonds. Ensure delicate settings."
            ),
            "pair of earrings",
            "14K yellow gold",
            "yellow",
        ),
        (
            (
                "Design an elegant pair of 18K white gold earrings with round "
                "sapphires and polished details."
            ),
            "pair of earrings",
            "18K white gold",
            "white",
        ),
    ],
)
def test_professional_creation_preserves_explicit_core_facts(
    context_inputs, prompt, product_quote, metal_quote, color
):
    _, args = inputs(context_inputs, prompt)
    proposal = _proposal(args, prompt, product_quote, metal_quote, color, color=color)
    refined = refine_metal_sources(
        proposal, text=prompt, parsed=args["parsed"], runtime=args["runtime"], locale="en"
    )
    decisions = arbitrate(refined, **args)
    assert [d.outcome for d in decisions[:3]] == ["ACCEPT"] * 3, [
        (d.outcome, d.reason) for d in decisions
    ]
    assert decisions[3].outcome == "CLARIFY"
    assert args["revision"].design.jewelry_type is None
    assert all(
        d.source_span and prompt[d.source_span.start : d.source_span.end] == d.source_span.text
        for d in decisions[:3]
    )


@pytest.mark.parametrize(
    "prompt",
    [
        "Design a guide to 18K white gold earrings featuring sapphires.",
        "Design an overview of 18K white gold earrings featuring sapphires.",
        "Design an information article about 18K white gold earrings featuring sapphires.",
        "Design 18K white gold earrings or a ring with sapphires.",
    ],
)
def test_professional_source_does_not_turn_information_or_alternatives_into_selection(
    context_inputs, prompt
):
    _, args = inputs(context_inputs, prompt)
    proposal = _proposal(args, prompt, "earrings", "18K white gold", "white")
    proposal = refine_metal_sources(
        proposal, text=prompt, parsed=args["parsed"], runtime=args["runtime"], locale="en"
    )
    assert all(d.outcome != "ACCEPT" for d in arbitrate(proposal, **args))


def test_three_quarter_view_is_not_a_stone_count(context_inputs):
    _, args = inputs(context_inputs, PROFESSIONAL_REQUEST)
    runtime = args["runtime"]
    request = NaturalTurnRequest(
        schema_version="2.0.0",
        turn_id=uuid4(),
        expected_revision_id=args["revision"].revision_id,
        original_text=PROFESSIONAL_REQUEST,
    )
    observations = source_evidence(request, args["parsed"], runtime, "en")
    draft = UntrustedConversationDraft(
        text="How should the sapphires be arranged for the three-quarter view?",
        provider="qwen",
        model="test",
        prompt_version=REPLY_VERSION,
    )
    assert (
        checked_reply(
            draft,
            (),
            service=SimpleNamespace(artifacts=SimpleNamespace(dictionary=args["dictionary"])),
            revision=args["revision"],
            runtime=runtime,
            locale="en",
            observations=observations,
            new_delivery=True,
        )
        == draft
    )


def test_model_cannot_invent_spelled_out_sapphire_quantity(context_inputs):
    _, args = inputs(context_inputs, PROFESSIONAL_REQUEST)
    runtime = args["runtime"]
    locale = "en"
    request = NaturalTurnRequest(
        schema_version="2.0.0",
        turn_id=uuid4(),
        expected_revision_id=args["revision"].revision_id,
        original_text=PROFESSIONAL_REQUEST,
    )
    observations = source_evidence(request, args["parsed"], runtime, locale)
    assert not any(o.kind == "count" for o in observations)
    draft = UntrustedConversationDraft(
        text=("You mentioned two sapphires — are those for the pair or for each earring?"),
        provider="qwen",
        model="test",
        prompt_version=REPLY_VERSION,
    )
    with pytest.raises(ValueError, match="unchecked numeric facts"):
        checked_reply(
            draft,
            (),
            service=SimpleNamespace(artifacts=SimpleNamespace(dictionary=args["dictionary"])),
            revision=args["revision"],
            runtime=runtime,
            locale=locale,
            observations=observations,
            new_delivery=True,
        )


def test_openai_reply_guidance_is_determined_by_source_count_and_locale():
    from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig

    adapter = OpenAIConversationAdapter(
        OpenAIConversationConfig(
            profile_id="source-scoped",
            model="gpt-4o-mini-2024-07-18",
        )
    )
    try:
        common = {
            "locale": "en",
            "state": [{"target": "jewelry_type", "value": "earrings"}],
            "arbitration": {"source_only_details": [{"quote": "sapphires", "count": None}]},
        }
        no_count = adapter._payload("", common, phase="reply", schema={})["messages"][0]["content"]
        assert "No stone count is source-backed" in no_count
        assert "Reply entirely in English" in no_count
        assert "NEVER say that no design facts were saved" in no_count
        assert "quantity SCOPE, NOT placement" not in no_count
        counted = {
            **common,
            "locale": "ru",
            "arbitration": {"source_only_details": [{"quote": "двумя", "count": 2}]},
        }
        with_count = adapter._payload("", counted, phase="reply", schema={})["messages"][0][
            "content"
        ]
        assert "quantity SCOPE, NOT placement" in with_count
        assert "Reply entirely in Russian" in with_count
        assert "No stone count is source-backed" not in with_count
        assert "два сапфира" not in with_count.lower()
        empty = adapter._payload("", {**counted, "state": []}, phase="reply", schema={})[
            "messages"
        ][0]["content"]
        assert "The committed State is EMPTY" in empty
        assert "WITHOUT naming any uncommitted jewelry type" in empty
        assert "generic 'each part'" in empty
        assert "ONE short sentence acknowledging ONLY the saved" not in empty
        assert "Do NOT name earrings" in empty
    finally:
        adapter.close()


@pytest.mark.parametrize(
    ("candidate_reply", "valid"),
    [
        (
            "I understand you're considering a design with sapphires. "
            "You mentioned sapphires. How should the stones be arranged?",
            True,
        ),
        (
            "I understand you're considering a design with two sapphires. "
            "You mentioned sapphires. How should the stones be arranged?",
            False,
        ),
    ],
)
def test_conditional_source_discussion_does_not_commit_or_invent_stones(
    context_inputs, candidate_reply, valid
):
    _, args = inputs(context_inputs, PROFESSIONAL_REQUEST)
    request = NaturalTurnRequest(
        schema_version="2.0.0",
        turn_id=uuid4(),
        expected_revision_id=args["revision"].revision_id,
        original_text=PROFESSIONAL_REQUEST,
    )
    observations = source_evidence(request, args["parsed"], args["runtime"], "en")
    draft = UntrustedConversationDraft(
        text=candidate_reply,
        provider="qwen",
        model="test",
        prompt_version=REPLY_VERSION,
    )

    def validate():
        return checked_reply(
            draft,
            (),
            service=SimpleNamespace(artifacts=SimpleNamespace(dictionary=args["dictionary"])),
            revision=args["revision"],
            runtime=args["runtime"],
            locale="en",
            observations=observations,
            new_delivery=True,
        )

    if valid:
        assert validate() == draft
    else:
        with pytest.raises(ValueError, match="unchecked numeric facts"):
            validate()
