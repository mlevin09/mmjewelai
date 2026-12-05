"""US-01 professional prompt regression: source proof and no invented numbers."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from jewelai_domain.retired_knowledge import retired_knowledge as refine_metal_sources
from test_conversation_model import context_inputs as context_inputs
from test_professional_knowledge_http import real_config as real_config
from test_semantic_proposal import inputs

from jewelai_api.conversation_model import UntrustedConversationDraft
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


@pytest.mark.parametrize("locale", ["ru", "en"])
@pytest.mark.parametrize("safe", [True, False])
def test_reported_product_composition_keeps_stone_claims_separate(context_inputs, locale, safe):
    ru = locale == "ru"
    raw = (
        "Подойдут ли серьги из белого золота с двумя сапфирами?"
        if ru
        else "Would white gold earrings with two sapphires work?"
    )
    _, args = inputs(context_inputs, raw, locale)
    revision = args["revision"]
    revision = revision.model_copy(update={"design": type(revision.design)()})
    request = NaturalTurnRequest(
        schema_version="2.0.0",
        turn_id=uuid4(),
        expected_revision_id=revision.revision_id,
        original_text=raw,
    )
    observations = source_evidence(request, args["parsed"], args["runtime"], locale)
    question = (
        " Это количество относится на пару или на каждую серьгу?"
        if ru
        else " Is that quantity for the pair or for each earring?"
    )
    reported = (
        "Вы упомянули серьги из белого золота с двумя сапфирами."
        if ru
        else "You mentioned earrings made from white gold with two sapphires."
    )
    replies = (
        [
            reported,
            reported.replace("упомянули", "спросили про")
            if ru
            else reported.replace("mentioned", "asked about"),
        ]
        if safe
        else [
            reported.replace("упомянули", "сохранили")
            if ru
            else reported.replace("mentioned", "saved"),
            reported.replace("белого золота", "платины")
            if ru
            else reported.replace("white gold", "platinum"),
            reported.replace("двумя", "тремя") if ru else reported.replace("two", "three"),
            reported
            + (" Сапфиры из белого золота." if ru else "The sapphires are made from white gold."),
            reported + (" Их происхождение из Шри-Ланки." if ru else "They come from Sri Lanka."),
            reported + (" Они расположены вдоль края." if ru else "They sit along the rim."),
            reported[:-1] + (", расположены вдоль края." if ru else ", placed along the rim."),
            reported + (" Два сапфира на каждую серьгу." if ru else "Two sapphires per earring."),
            reported
            + (
                " Все параметры подтверждены и заблокированы."
                if ru
                else "All facts are confirmed and locked."
            ),
            # A product named after a property cannot own the earlier stone composition.
            "Вы упомянули сапфиры из белого золота для серёг."
            if ru
            else "You mentioned sapphires made from white gold for earrings.",
        ]
    )
    before = revision.model_dump_json()
    for reply in replies:
        draft = UntrustedConversationDraft(
            text=reply + question, provider="qwen", model="test", prompt_version=REPLY_VERSION
        )
        checks = dict(
            service=SimpleNamespace(artifacts=SimpleNamespace(dictionary=args["dictionary"])),
            revision=revision,
            runtime=args["runtime"],
            locale=locale,
            observations=observations,
            new_delivery=True,
        )
        if safe:
            assert checked_reply(draft, (), **checks) == draft
        else:
            with pytest.raises(ValueError):
                checked_reply(draft, (), **checks)
        assert revision.model_dump_json() == before


@pytest.mark.parametrize(
    "reply",
    [
        (
            "Вы задали вопрос о сочетании с двумя камнями. "
            "Вы упомянули два сапфира. "
            "Как вы предпочли бы использовать их: в паре или в каждой части?"
        ),
        (
            "You asked about using two stones. You mentioned two sapphires. "
            "Should the two be for the pair or each earring?"
        ),
    ],
)
def test_source_backed_generic_stone_mention_is_not_an_invented_property(reply):
    from jewelai_api.natural_turn import check_new_reply_claims

    check_new_reply_claims(reply, source_has_stone=True)
    with pytest.raises(ValueError, match="uncommitted generic stone property"):
        check_new_reply_claims(reply, source_has_stone=False)
    with pytest.raises(ValueError, match="uncommitted generic stone property"):
        check_new_reply_claims(
            "Камни из Африки." if "камнями" in reply else "Stones from Africa.",
            source_has_stone=True,
        )
